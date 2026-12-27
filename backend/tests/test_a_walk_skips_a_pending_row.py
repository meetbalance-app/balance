"""A walk back from a booked balance skips a row the bank has not booked (#1743, point 1).

The balance the sync stores is the bank's booked balance first (#1612), and a row the bank lists as
pending (`PDNG`) or as an amount on hold (`HOLD`) is not in it. `duplicate_pairs.moved_its_balance`
read no status, so every walk back took such a row off the booked balance as if it had moved it.
The issue's example: booked balance 1000, a booking of -200 eleven days ago, a pending -50 today.
Net worth six days back read 1050 where 1000 is right, and the budget money sixteen days back 1250
where 1200 is right.

Money stays Float (ADR-0003): every comparison of a figure is within `MONEY_EPSILON`.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.core.timezone import today_local
from app.models.account import Account
from app.models.account_balance_snapshot import AccountBalanceSnapshot
from app.models.transaction import Transaction
from app.services import budget_rollover, net_worth_history
from app.services.net_worth_history import NetWorthDay

pytestmark = pytest.mark.asyncio


def _value(day: NetWorthDay) -> float | None:
    """The day's exact figure as a number, None where it is withheld (#1849)."""
    return None if day.figure is None else float(day.figure.amount)

ACCOUNT = "acc_1743_pending"


async def _ledger(db: AsyncSession, *, status: str = "PDNG", lapsed: bool = False) -> date:
    """Booked balance 1000; -200 booked eleven days ago; -50 with `status` today, which the sync
    hid as its own survivor when `lapsed` (the bank stopped listing it, #1606)."""
    today = today_local()
    db.add(Account(id=ACCOUNT, iban="NL00PNDG0000017431", name="Current", balance=1000.0,
                   currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                   manual_account_kind="checking", balance_source="provider"))
    await db.flush()
    db.add_all([
        Transaction(id="t_1743_booked", account_id=ACCOUNT, booking_date=today - timedelta(days=11),
                    amount=-200.0, currency="EUR", raw_payload={"status": "BOOK"}),
        Transaction(id="t_1743_pending", account_id=ACCOUNT, booking_date=today, amount=-50.0,
                    currency="EUR", raw_payload={"status": status},
                    duplicate_of_id="t_1743_pending" if lapsed else None),
    ])
    await db.flush()
    return today


async def test_net_worth_six_days_back_is_the_booked_balance(db_session: AsyncSession) -> None:
    today = await _ledger(db_session)
    day = await net_worth_history.net_worth_on(db_session, today - timedelta(days=6))
    assert day.computed
    assert _value(day) == pytest.approx(1000.0, abs=MONEY_EPSILON)


async def test_the_budget_money_sixteen_days_back_leaves_the_pending_row_out(
    db_session: AsyncSession,
) -> None:
    today = await _ledger(db_session)
    money = await budget_rollover.budget_money_as_of(
        db_session, on=today - timedelta(days=16)
    )
    assert float(money.total.amount) == pytest.approx(1200.0, abs=MONEY_EPSILON)


@pytest.mark.parametrize(("status", "lapsed"), [("HOLD", False), ("hold", False), ("PDNG", True)])
async def test_an_amount_on_hold_and_a_lapsed_pending_row_move_nothing_either(
    db_session: AsyncSession, status: str, lapsed: bool
) -> None:
    """A hold is not booked either, in any case of spelling; and a pending row the sync hid as its
    own survivor moved no money the bank booked (#1606), whatever the rule for a hidden bank row."""
    today = await _ledger(db_session, status=status, lapsed=lapsed)
    money = await budget_rollover.budget_money_as_of(
        db_session, on=today - timedelta(days=1)
    )
    assert float(money.total.amount) == pytest.approx(1000.0, abs=MONEY_EPSILON)


async def test_the_sparkline_backfill_and_the_reconcile_sum_leave_it_out(
    db_session: AsyncSession,
) -> None:
    """The two other readers of the predicate: yesterday's backfilled balance, and the sum the
    reconcile compares the stored balance with."""
    from app.api.v1.endpoints.accounts import _derived_balance
    from app.services.sync_service import backfill_account_balance_snapshots

    today = await _ledger(db_session)
    # Before the backfill: once a linked account has a snapshot, the reconcile starts from its first
    # one (#2825, FUNC-4) and adds only the rows after it, so the sum of every row is read here.
    total, count = await _derived_balance(db_session, ACCOUNT)
    await backfill_account_balance_snapshots(db_session, account_ids=[ACCOUNT], days=3)
    await db_session.flush()
    yesterday = (
        await db_session.execute(
            select(AccountBalanceSnapshot.balance).where(
                AccountBalanceSnapshot.account_id == ACCOUNT,
                AccountBalanceSnapshot.snapshot_date == today - timedelta(days=1),
            )
        )
    ).scalar_one()

    assert yesterday == pytest.approx(1000.0, abs=MONEY_EPSILON)
    assert float(total.amount) == pytest.approx(-200.0, abs=MONEY_EPSILON)
    assert count == 1


async def test_a_booked_row_still_moves_it(db_session: AsyncSession) -> None:
    """The control: the same row booked is taken off, so the tests above measure the status."""
    today = await _ledger(db_session, status="BOOK")
    day = await net_worth_history.net_worth_on(db_session, today - timedelta(days=6))
    assert _value(day) == pytest.approx(1050.0, abs=MONEY_EPSILON)
