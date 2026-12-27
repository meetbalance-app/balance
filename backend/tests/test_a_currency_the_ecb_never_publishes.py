"""A currency the ECB never publishes stops only the figures that fold it (#1626).

Both persisted writes refused on `fx_health.currencies_valued_without_a_rate`, which reads every row
of every account, closed ones and old bookings included. A code the ECB does not publish (AED, VND,
TWD) never gets a rate from the daily refresh, so one such row stopped the net-worth history from
that night on and, because months close in order, every month close after it. Measured before the
change: one dirham row on an inactive account, zero snapshots written.

Each write now refuses on the rows its own figure folds. The way out for an unpublished code is one
the reader already has: deactivate the account, or leave the booking out of the totals.
"""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.net_worth_snapshot import NetWorthSnapshot
from app.models.transaction import Transaction
from app.services.budget_envelopes import close_month, record_month_plan
from app.services.fx_health import currencies_valued_without_a_rate
from app.services.sync_service import record_net_worth_snapshot


def _payment_account() -> Account:
    return Account(
        id="acc_1626", iban="NL16TEST0000001626", name="Payment account", balance=1000.0,
        currency="EUR", is_active=True, is_manual=False, is_own_account=True,
    )


def _booking(tid: str, day: date, amount: float, currency: str, category_id: str) -> Transaction:
    """A spend on the euro payment account, in whatever currency the bank booked it."""
    return Transaction(
        id=f"txn_1626_{tid}", account_id="acc_1626", booking_date=day, value_date=day,
        amount=-amount, currency=currency, category_id=category_id,
    )


async def _groceries(db: AsyncSession, month_key: str) -> BudgetEnvelope:
    return (
        await db.execute(
            select(BudgetEnvelope).where(
                BudgetEnvelope.month_key == month_key,
                BudgetEnvelope.category_id == "cat_groceries",
            )
        )
    ).scalar_one()


@pytest.mark.asyncio
async def test_a_closed_account_and_a_purchase_abroad_do_not_stop_the_history(
    db_session: AsyncSession,
) -> None:
    """The traveller: a closed dirham account, and one purchase in dong on the euro account. Net
    worth folds neither, so neither may stop the day's reading of it."""
    db_session.add(_payment_account())
    db_session.add(
        Account(
            id="acc_1626_aed", iban="NL16TEST0000001627", name="Dubai", balance=0.0,
            currency="AED", is_active=False,
        )
    )
    await db_session.flush()
    db_session.add(_booking("vnd", date(2026, 3, 4), 250_000.0, "VND", "cat_travel"))
    await db_session.commit()
    # Still stated once, globally: the cash-flow figures that fold the dong purchase are withheld.
    assert await currencies_valued_without_a_rate(db_session) == {"AED", "VND"}

    await record_net_worth_snapshot(db_session)
    await db_session.commit()

    rows = (await db_session.execute(select(NetWorthSnapshot))).scalars().all()
    assert len(rows) == 1, "a currency net worth does not fold stopped the day's reading"
    assert rows[0].total_balance == pytest.approx(1000.0, abs=MONEY_EPSILON)


@pytest.mark.asyncio
async def test_a_booking_outside_the_budgeted_envelopes_does_not_stop_the_close(
    db_session: AsyncSession,
) -> None:
    """A dirham booking in January under Travel, which carries no budget: the close converts no
    part of it, so January closes, and Groceries keeps the euro spend it did have."""
    db_session.add(_payment_account())
    await db_session.flush()
    db_session.add(_booking("groceries", date(2026, 1, 11), 100.0, "EUR", "cat_groceries"))
    db_session.add(_booking("aed_travel", date(2026, 1, 15), 80.0, "AED", "cat_travel"))
    # January's plan, as its recording writes it once the month has ended: the close writes none.
    await record_month_plan(db_session, "2026-01")
    await db_session.commit()

    await close_month(db_session, month_key="2026-01", carry_deficit=True)

    groceries = await _groceries(db_session, "2026-01")
    assert groceries.status == "closed"
    assert groceries.spent_amount == pytest.approx(100.0, abs=MONEY_EPSILON)


@pytest.mark.asyncio
async def test_a_booking_in_a_budgeted_envelope_still_refuses_and_leaving_it_out_lifts_it(
    db_session: AsyncSession,
) -> None:
    """The half that must not move: a dirham spend under Groceries makes that envelope's January
    unanswerable, and closing would carry a guess into February. For a code no refresh will ever
    bring, the way out is leaving the booking out of the totals: it then spends no envelope."""
    db_session.add(_payment_account())
    await db_session.flush()
    aed = _booking("aed_groceries", date(2026, 1, 15), 80.0, "AED", "cat_groceries")
    db_session.add(aed)
    await record_month_plan(db_session, "2026-01")
    await db_session.commit()

    with pytest.raises(ValueError, match="No rate from AED into EUR; month not closed"):
        await close_month(db_session, month_key="2026-01", carry_deficit=True)
    assert (await _groceries(db_session, "2026-01")).status == "open"

    aed.excluded_from_reports = True
    await db_session.commit()

    await close_month(db_session, month_key="2026-01", carry_deficit=True)
    assert (await _groceries(db_session, "2026-01")).status == "closed"
