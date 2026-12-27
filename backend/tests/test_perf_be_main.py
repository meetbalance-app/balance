"""Performance-fix regression tests: retention prune jobs + planner pragmas.

Locks in the three plumbing changes from the retention/PRAGMA-optimize fix:

1. `_scheduled_prune_assistant_history` deletes only conversations older than the
   retention cutoff and cascades to their messages, while keeping recent ones.
2. `_scheduled_prune_account_balance_snapshots` down-samples only rows older than
   2 years to one-per-(account, month), keeping every row within the 2-year window
   that the balance-trend read path can request (`?days=` capped at 730).
3. The `analysis_limit` and `PRAGMA optimize` statements are valid no-ops that do
   not error and do not change query results (the planner only chooses plans).

The jobs use ``app.core.database.AsyncSessionLocal``; we point that (and the
module-level binding in ``app.main``) at the in-memory test engine so the jobs
operate on the same database the test seeded.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import main as app_main
from app.core import database as app_database
from app.core.timezone import now_local, today_local
from app.models.account import Account
from app.models.account_balance_snapshot import AccountBalanceSnapshot
from app.models.assistant import AssistantConversation, AssistantMessage


@pytest.fixture
def _use_test_session(monkeypatch, db_session: AsyncSession):
    """Make the scheduled jobs run against the in-memory test database.

    The jobs open their own session via ``AsyncSessionLocal`` (module-level in
    ``app.main`` and re-imported from ``app.core.database``). The in-memory test DB
    is a single shared connection, so we override both bindings with a factory that
    yields the very same ``db_session`` (commit/rollback inside the job operate on
    the test DB; the fixture's outer rollback still isolates the test).
    """

    class _SessionCtx:
        async def __aenter__(self) -> AsyncSession:
            return db_session

        async def __aexit__(self, *exc) -> None:
            # Do not close the shared test session; the db_session fixture owns it.
            return None

    def _make() -> _SessionCtx:
        return _SessionCtx()

    monkeypatch.setattr(app_main, "AsyncSessionLocal", _make)
    monkeypatch.setattr(app_database, "AsyncSessionLocal", _make)


async def _seed_conversation(
    db: AsyncSession, conv_id: str, updated_at: datetime, n_messages: int
) -> None:
    db.add(
        AssistantConversation(
            id=conv_id, title=conv_id, created_at=updated_at, updated_at=updated_at
        )
    )
    for i in range(n_messages):
        db.add(
            AssistantMessage(
                id=f"{conv_id}-m{i}",
                conversation_id=conv_id,
                role="user",
                content="hi",
                created_at=updated_at,
            )
        )


@pytest.mark.asyncio
async def test_prune_assistant_history_drops_old_keeps_recent_and_cascades(
    db_session: AsyncSession, _use_test_session
) -> None:
    now = now_local().replace(tzinfo=None)
    # Retention default is 180 days.
    await _seed_conversation(db_session, "old", now - timedelta(days=400), 3)
    await _seed_conversation(db_session, "recent", now - timedelta(days=10), 2)
    await db_session.commit()

    await app_main._scheduled_prune_assistant_history()

    conv_ids = set(
        (await db_session.execute(select(AssistantConversation.id))).scalars().all()
    )
    assert conv_ids == {"recent"}

    # Messages of the deleted conversation are gone (ondelete=CASCADE); recent kept.
    msg_count = (
        await db_session.execute(select(func.count()).select_from(AssistantMessage))
    ).scalar_one()
    assert msg_count == 2


@pytest.mark.asyncio
async def test_prune_assistant_history_disabled_when_retention_zero(
    db_session: AsyncSession, _use_test_session, monkeypatch
) -> None:
    from app.core.config import get_settings

    cfg = get_settings()
    monkeypatch.setattr(cfg, "ASSISTANT_HISTORY_RETENTION_DAYS", 0)

    now = now_local().replace(tzinfo=None)
    await _seed_conversation(db_session, "ancient", now - timedelta(days=5000), 1)
    await db_session.commit()

    await app_main._scheduled_prune_assistant_history()

    conv_count = (
        await db_session.execute(select(func.count()).select_from(AssistantConversation))
    ).scalar_one()
    assert conv_count == 1  # 0 = off keeps everything


@pytest.mark.asyncio
async def test_prune_account_balance_snapshots_downsamples_only_beyond_two_years(
    db_session: AsyncSession, _use_test_session
) -> None:
    db_session.add(Account(id="acc1", name="Acc 1", iban="NL00BANK0000000001"))
    await db_session.flush()

    today = today_local()
    old_anchor = today - timedelta(days=2 * 365 + 400)  # well beyond the 2-year cutoff

    # Three snapshots within the SAME old month -> only the latest should survive.
    same_month = old_anchor.replace(day=1)
    for offset in (0, 5, 10):
        db_session.add(
            AccountBalanceSnapshot(
                account_id="acc1",
                snapshot_date=same_month + timedelta(days=offset),
                balance=100.0 + offset,
            )
        )
    latest_old_date = same_month + timedelta(days=10)

    # A recent snapshot (within 2 years) must be untouched.
    recent_date = today - timedelta(days=30)
    db_session.add(
        AccountBalanceSnapshot(
            account_id="acc1", snapshot_date=recent_date, balance=999.0
        )
    )
    await db_session.commit()

    await app_main._scheduled_prune_account_balance_snapshots()

    remaining = (
        await db_session.execute(
            select(AccountBalanceSnapshot.snapshot_date, AccountBalanceSnapshot.balance)
            .order_by(AccountBalanceSnapshot.snapshot_date)
        )
    ).all()
    dates = [r[0] for r in remaining]

    # Old month collapsed to its latest row; recent row preserved.
    assert dates == [latest_old_date, recent_date]
    # The surviving old row is the latest (balance 110.0), not an earlier one.
    by_date = dict(remaining)
    assert by_date[latest_old_date] == 110.0
    assert by_date[recent_date] == 999.0


@pytest.mark.asyncio
async def test_account_balance_prune_keeps_per_account_months(
    db_session: AsyncSession, _use_test_session
) -> None:
    """Down-sampling is bucketed per (account, month): two accounts in the same old
    month keep one row EACH (regression against a single-series bucket key)."""
    db_session.add(Account(id="a", name="A", iban="NL00BANK0000000010"))
    db_session.add(Account(id="b", name="B", iban="NL00BANK0000000011"))
    await db_session.flush()

    today = today_local()
    old_month = (today - timedelta(days=2 * 365 + 400)).replace(day=1)
    for acc in ("a", "b"):
        for offset in (0, 7):
            db_session.add(
                AccountBalanceSnapshot(
                    account_id=acc,
                    snapshot_date=old_month + timedelta(days=offset),
                    balance=1.0,
                )
            )
    await db_session.commit()

    await app_main._scheduled_prune_account_balance_snapshots()

    counts = dict(
        (
            await db_session.execute(
                select(
                    AccountBalanceSnapshot.account_id,
                    func.count(),
                ).group_by(AccountBalanceSnapshot.account_id)
            )
        ).all()
    )
    assert counts == {"a": 1, "b": 1}


@pytest.mark.asyncio
async def test_planner_pragmas_are_noops_and_do_not_change_results(
    db_session: AsyncSession,
) -> None:
    """`PRAGMA analysis_limit` + `PRAGMA optimize` must run cleanly and leave query
    results identical — they only influence which plan the planner picks."""
    from sqlalchemy import text

    db_session.add(Account(id="p1", name="P1", iban="NL00BANK0000000099"))
    await db_session.commit()

    before = (
        await db_session.execute(select(func.count()).select_from(Account))
    ).scalar_one()

    await db_session.execute(text("PRAGMA analysis_limit = 400"))
    await db_session.execute(text("ANALYZE"))
    await db_session.execute(text("PRAGMA optimize"))

    after = (
        await db_session.execute(select(func.count()).select_from(Account))
    ).scalar_one()
    assert after == before
