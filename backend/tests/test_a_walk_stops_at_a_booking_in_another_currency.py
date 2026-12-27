"""The sparkline's walk back stops at a booking in another currency (#1559).

`backfill_account_balance_snapshots` rebuilds each day backwards from today's balance. A booking in
another currency than the account's was taken off raw, twenty dollars as twenty euros, and every
day before it inherited the error. What it moved in the account's own currency was the bank's rate
of its day, which is not on file, so its day is the last one written. The net-worth history and the
transaction list's running balance stop at the same booking (`test_net_worth_history.py`,
`test_transaction_list_running_balance.py`).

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
from app.services.sync_service import backfill_account_balance_snapshots


async def _snapshots(session: AsyncSession, account_id: str) -> dict[date, float]:
    rows = await session.execute(
        select(AccountBalanceSnapshot.snapshot_date, AccountBalanceSnapshot.balance).where(
            AccountBalanceSnapshot.account_id == account_id
        )
    )
    return dict(rows.tuples().all())


@pytest.mark.asyncio
async def test_the_backfill_writes_no_day_beyond_a_booking_in_another_currency(
    db_session: AsyncSession,
) -> None:
    """A euro account with a dollar booking six days ago: today back to that day are written, each
    euro booking after it walked back, and nothing before it."""
    today = today_local()
    foreign = today - timedelta(days=6)
    db_session.add(
        Account(
            id="acc_fx_walk",
            iban="NL00FXWK0000001559",
            name="Current",
            balance=1_000.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
        )
    )
    db_session.add_all(
        [
            Transaction(id="fx_walk_a", account_id="acc_fx_walk",
                        booking_date=today - timedelta(days=2), amount=100.0, currency="EUR"),
            Transaction(id="fx_walk_b", account_id="acc_fx_walk", booking_date=foreign,
                        amount=-20.0, currency="USD"),
            Transaction(id="fx_walk_c", account_id="acc_fx_walk",
                        booking_date=today - timedelta(days=8), amount=50.0, currency="EUR"),
        ]
    )
    await db_session.flush()

    created = await backfill_account_balance_snapshots(
        db_session, account_ids=["acc_fx_walk"], days=10
    )
    await db_session.flush()

    snapshots = await _snapshots(db_session, "acc_fx_walk")
    assert sorted(snapshots) == [foreign + timedelta(days=n) for n in range(7)]
    assert created == 7
    assert snapshots[today] == pytest.approx(1_000.0, abs=MONEY_EPSILON)
    assert snapshots[today - timedelta(days=2)] == pytest.approx(1_000.0, abs=MONEY_EPSILON)
    assert snapshots[today - timedelta(days=3)] == pytest.approx(900.0, abs=MONEY_EPSILON)
    assert snapshots[foreign] == pytest.approx(900.0, abs=MONEY_EPSILON)
