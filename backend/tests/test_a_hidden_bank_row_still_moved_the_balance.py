"""A bank row the reader hid still moved the bank's balance (#1345).

"Hide this row" makes a row its own survivor (#1234). On a hand-kept account hiding reverses what
the row moved; on a linked account the bank booked it and the bank's balance still holds it. The
walks read every hidden row as "never moved a balance", so, measured: balance 1000 today, bookings
-100 five days ago and -50 three days ago (hidden) — the balance four days ago read 1000 where 1050
is right. A copy merged into another row, a hidden hand-kept row and a row of an undone import still
do not count.

A statement row the reader hid by hand counts like a synced one (#1574). The exception was every
hidden row that came from an import, so hiding one statement row shifted every walk before it by its
amount; only a row an UNDONE import hid is left out now.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.import_run import ImportRun
from app.models.transaction import Transaction
from app.services import budget_rollover

pytestmark = pytest.mark.asyncio


async def _seed(db: AsyncSession, *, manual: bool = False) -> None:
    today = today_local()
    db.add(Account(id="acc_1345", iban="NL00HIDW0000013451", name="Current", balance=1000.0, currency="EUR",
                   is_active=True, is_manual=manual, is_own_account=True, manual_account_kind="checking",
                   balance_source="user" if manual else "provider"))
    await db.flush()
    db.add_all([
        Transaction(id="t_1345_a", account_id="acc_1345", booking_date=today - timedelta(days=5), amount=-100.0,
                    currency="EUR"),
        Transaction(id="t_1345_b", account_id="acc_1345", booking_date=today - timedelta(days=3), amount=-50.0,
                    currency="EUR", duplicate_of_id="t_1345_b"),
    ])
    await db.flush()


async def test_a_past_balance_counts_a_hidden_bank_row(db_session: AsyncSession) -> None:
    await _seed(db_session)
    money = await budget_rollover.budget_money_as_of(db_session, on=today_local() - timedelta(days=4))
    assert float(money.total.amount) == pytest.approx(1050.0)


async def test_a_hidden_row_on_a_hand_kept_account_still_does_not_count(db_session: AsyncSession) -> None:
    await _seed(db_session, manual=True)
    money = await budget_rollover.budget_money_as_of(db_session, on=today_local() - timedelta(days=4))
    assert float(money.total.amount) == pytest.approx(1000.0)


async def test_a_copy_merged_into_another_row_does_not_count(db_session: AsyncSession) -> None:
    await _seed(db_session)
    row = await db_session.get(Transaction, "t_1345_b")
    assert row is not None
    row.duplicate_of_id = "t_1345_a"
    await db_session.flush()
    money = await budget_rollover.budget_money_as_of(db_session, on=today_local() - timedelta(days=4))
    assert float(money.total.amount) == pytest.approx(1000.0)


async def test_the_reconcile_sum_counts_a_hidden_bank_row(db_session: AsyncSession) -> None:
    from app.api.v1.endpoints.accounts import _derived_balance

    await _seed(db_session)
    total, count = await _derived_balance(db_session, "acc_1345")
    assert float(total.amount) == pytest.approx(-150.0)
    assert count == 2


async def test_the_snapshot_backfill_counts_a_hidden_bank_row(db_session: AsyncSession) -> None:
    """The third walk (#1345, the owner's approval of 24 September): the sync's snapshot backfill."""
    from sqlalchemy import select

    from app.models.account_balance_snapshot import AccountBalanceSnapshot
    from app.services.sync_service import backfill_account_balance_snapshots

    await _seed(db_session)
    await backfill_account_balance_snapshots(db_session, account_ids=["acc_1345"], days=10)
    await db_session.flush()
    day = today_local() - timedelta(days=4)
    snapshot = (
        await db_session.execute(
            select(AccountBalanceSnapshot.balance).where(
                AccountBalanceSnapshot.account_id == "acc_1345", AccountBalanceSnapshot.snapshot_date == day
            )
        )
    ).scalar_one()
    assert snapshot == pytest.approx(1050.0)


async def _from_a_statement(db: AsyncSession, *, undone: bool) -> None:
    """The hidden row came from a statement import; `undone` says an undo of that import hid it."""
    db.add(ImportRun(id="run_1574", created_at=datetime(2026, 9, 1, 9, 0), filename="statement.csv",
                     account_id="acc_1345", source_format="csv", imported=1,
                     undone_at=datetime(2026, 9, 1, 9, 5) if undone else None))
    await db.flush()
    row = await db.get(Transaction, "t_1345_b")
    assert row is not None
    row.import_run_id = "run_1574"
    await db.flush()


async def test_a_statement_row_the_reader_hid_still_counts(db_session: AsyncSession) -> None:
    """#1574: hidden by hand, from an import that still stands. Every hidden imported row used to be
    left out, so the balance four days ago read 1000 here where 1050 is right."""
    await _seed(db_session)
    await _from_a_statement(db_session, undone=False)
    money = await budget_rollover.budget_money_as_of(db_session, on=today_local() - timedelta(days=4))
    assert float(money.total.amount) == pytest.approx(1050.0)


async def test_a_row_an_undone_import_hid_still_does_not_count(db_session: AsyncSession) -> None:
    """The one exception that stays (#1574): an undone import was never in the bank's figure."""
    await _seed(db_session)
    await _from_a_statement(db_session, undone=True)
    money = await budget_rollover.budget_money_as_of(db_session, on=today_local() - timedelta(days=4))
    assert float(money.total.amount) == pytest.approx(1000.0)
