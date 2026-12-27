"""The durable half of the sync status line (#1296): what the ledger remembers, read back."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import now_utc
from app.models.account import Account
from app.models.enable_banking_session import EnableBankingSession
from app.services.activity_log import prune, record
from app.services.sync_history import durable_sync_history, last_success_at


def _account(id_: str, stamp: datetime | None) -> Account:
    return Account(id=id_, iban=f"NL91ABNA04171643{id_[-2:]}", name=id_, balance=0.0, currency="EUR",
                   is_active=True, is_manual=False, is_own_account=True, last_synced=stamp)


@pytest.mark.asyncio
async def test_a_seeded_ledger_knows_no_sync(db_session: AsyncSession) -> None:
    db_session.add(_account("acc_s_10", datetime(2026, 8, 19, 8, 50)))
    await db_session.commit()
    out = await durable_sync_history(db_session)
    assert out == {"last_success_at": None, "last_attempt_failed_at": None, "last_attempt_error": None}


@pytest.mark.asyncio
async def test_the_ledger_stamp_is_a_floor_once_a_bank_was_linked(db_session: AsyncSession) -> None:
    db_session.add(EnableBankingSession(session_id="sess_floor", aspsp_name="Bank", authorized=True))
    db_session.add(_account("acc_s_11", datetime(2026, 9, 15, 14, 28)))
    await db_session.commit()
    assert (await durable_sync_history(db_session))["last_success_at"] == datetime(2026, 9, 15, 14, 28, tzinfo=UTC)


@pytest.mark.asyncio
async def test_a_round_that_fetched_nothing_is_not_a_success_and_a_failure_after_it_shows(db_session: AsyncSession) -> None:
    record(db_session, kind="sync", event="sync.ran",
           detail={"scheduled": True, "accounts": 2, "transactions": 40, "error": None},
           occurred_at=datetime(2026, 9, 20, 6, 0))
    record(db_session, kind="sync", event="sync.ran",
           detail={"scheduled": True, "accounts": 0, "transactions": 0, "error": None},
           occurred_at=datetime(2026, 9, 21, 6, 0))            # nothing linked: not a sync
    await db_session.commit()
    out = await durable_sync_history(db_session)
    assert out["last_success_at"] == datetime(2026, 9, 20, 6, 0, tzinfo=UTC)
    assert out["last_attempt_failed_at"] is None

    record(db_session, kind="sync", event="sync.failed",
           detail={"scheduled": True, "error": "Enable Banking error during sync: 502"}, failed=True,
           occurred_at=datetime(2026, 9, 22, 6, 0))
    await db_session.commit()
    out = await durable_sync_history(db_session)
    assert out["last_success_at"] == datetime(2026, 9, 20, 6, 0, tzinfo=UTC)      # the date did not move forward
    assert out["last_attempt_failed_at"] == datetime(2026, 9, 22, 6, 0, tzinfo=UTC)
    assert out["last_attempt_error"] == "Enable Banking error during sync: 502"

    record(db_session, kind="sync", event="sync.ran",
           detail={"scheduled": False, "accounts": 1, "transactions": 3, "error": None},
           occurred_at=datetime(2026, 9, 22, 7, 0))
    await db_session.commit()
    out = await durable_sync_history(db_session)
    assert out["last_success_at"] == datetime(2026, 9, 22, 7, 0, tzinfo=UTC)
    assert out["last_attempt_failed_at"] is None                      # a success after it clears it


# ── #1296, reopened: one answer, marked as UTC, found and kept ──────────────────────────────────


def _round(db: AsyncSession, at: datetime, *, accounts: int = 2) -> None:
    record(db, kind="sync", event="sync.ran",
           detail={"scheduled": True, "accounts": accounts, "transactions": 5, "error": None}, occurred_at=at)


def _gauge(body: str) -> float | None:
    for line in body.splitlines():
        if line.startswith("balance_bank_sync_last_success_timestamp "):
            return float(line.split()[1])
    return None


@pytest.mark.asyncio
async def test_status_health_and_the_gauge_read_one_answer_marked_as_utc(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only a logged round is seeded, and the three readers must name the same moment with an
    offset. Unmarked, the browser read the naive UTC column as local time and "Last" stood two
    hours behind in the Dutch summer; and the gauge read `MAX(last_synced)` while `/health` read
    the process's own stamp — the two decoys below are where each of them used to look."""
    from app.services import sync_service

    at = datetime(2026, 9, 20, 6, 0)
    _round(db_session, at)
    db_session.add(_account("acc_s_20", datetime(2026, 9, 23, 9, 0)))  # a stamp no bank session backs
    await db_session.commit()
    monkeypatch.setattr(sync_service, "_last_sync_at", datetime(2020, 1, 1, tzinfo=UTC))

    expected = at.replace(tzinfo=UTC)
    status = (await client.get("/api/v1/sync/status")).json()
    marked = datetime.fromisoformat(status["last_success_at"])
    assert marked.utcoffset() == timedelta(0), status["last_success_at"]
    assert marked == expected
    health = (await client.get("/health")).json()
    assert datetime.fromisoformat(health["sync"]["last_sync_at"]) == expected
    assert _gauge((await client.get("/metrics")).text) == expected.timestamp()


@pytest.mark.asyncio
async def test_a_failure_stays_beside_the_date_behind_a_round_that_did_nothing(db_session: AsyncSession) -> None:
    """The newest row used to decide alone, so a round after the failure that fetched nothing —
    the scheduled round that found a manual one running wrote exactly that — hid it, and "Last"
    stood on its own as though all was well."""
    _round(db_session, datetime(2026, 9, 20, 6, 0))
    record(db_session, kind="sync", event="sync.failed",
           detail={"scheduled": True, "error": "Enable Banking error during sync: 502"}, failed=True,
           occurred_at=datetime(2026, 9, 21, 6, 0))
    _round(db_session, datetime(2026, 9, 21, 6, 1), accounts=0)
    await db_session.commit()
    out = await durable_sync_history(db_session)
    assert out["last_success_at"] == datetime(2026, 9, 20, 6, 0, tzinfo=UTC)
    assert out["last_attempt_failed_at"] == datetime(2026, 9, 21, 6, 0, tzinfo=UTC)
    assert out["last_attempt_error"] == "Enable Banking error during sync: 502"


@pytest.mark.asyncio
async def test_the_last_success_is_found_behind_any_number_of_failed_rounds(db_session: AsyncSession) -> None:
    """The newest two hundred sync rows were walked, so a success behind two hundred failures —
    seven weeks of them at the default interval — was not found and "Last" said never."""
    _round(db_session, datetime(2026, 7, 1, 6, 0))
    for i in range(250):
        record(db_session, kind="sync", event="sync.failed", detail={"scheduled": True, "error": "502"},
               failed=True, occurred_at=datetime(2026, 7, 2, 6, 0) + timedelta(hours=6 * i))
    await db_session.commit()
    assert await last_success_at(db_session) == datetime(2026, 7, 1, 6, 0, tzinfo=UTC)


@pytest.mark.asyncio
async def test_the_last_success_outlives_the_prune_and_the_disconnect(db_session: AsyncSession) -> None:
    """Thirty days without a success pruned every `sync.ran`, and a disconnect deletes the session
    that let the accounts' stamps stand in — "Last" fell back to "No sync on record yet" about a
    bank that had synced for months. The prune now keeps the newest success."""
    newest = now_utc() - timedelta(days=60)
    _round(db_session, newest - timedelta(days=1))  # an older success: goes
    _round(db_session, newest)  # the newest success: stays
    record(db_session, kind="sync", event="sync.failed", detail={"scheduled": True, "error": "consent lapsed"},
           failed=True, occurred_at=newest + timedelta(days=1))  # goes
    db_session.add(EnableBankingSession(session_id="sess_gone", aspsp_name="Bank", authorized=True))
    await db_session.commit()

    assert await prune(db_session, retention_days=30) == 2
    await db_session.execute(delete(EnableBankingSession))  # the disconnect
    await db_session.commit()
    assert await last_success_at(db_session) == newest.replace(tzinfo=UTC)
