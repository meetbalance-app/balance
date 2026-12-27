"""A planned bill no rate prices is said or refused, never left out in silence (#1984).

WHAT WAS WRONG. `PlannedCharges.total_in_base` adds up the charges that have a price, and a charge
in a currency with no rate into the base has none (#1581). The board row says so with its dash
(#1781), but two readers took the part for the whole without a word: *To their target* funded the
priced bills and called the month finished, and the pace alert, which since #1709 no longer reads
the part, fell silent even where the priced bills alone already land past its line.

WHAT THESE PIN. Filling to target leaves an envelope whose plan it cannot measure where it stands,
as it does an envelope whose balance is withheld. The pace alert warns where the priced bills alone
land past the line, since an unpriced bill only adds to them: its percentage is then the least the
month comes to, and its projected amount is withheld (`amount` null).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
import time_machine
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.alerts import detect_alerts
from app.services.budget_envelopes import plan_auto_assign
from app.services.budget_planned import planned_for_month
from app.services.recurring_expenses import invalidate_recurring_cache

pytestmark = pytest.mark.asyncio

_ENVELOPE = "cat_fixed_1984"
_TODAY = date(2026, 6, 5)


async def _seed(db: AsyncSession, *, budget: float, premium: float, spent: float = 0.0) -> None:
    """A budgeted *Fixed costs 1984*, a premium in the base on the 10th and a fee in "XYZ" (a code
    no test database holds a rate for) on the 12th, both February to May 2026: in June both are
    still to come, the fee without a price. ``spent`` is booked in the base on 2 June."""
    db.add(
        Account(
            id="acc_1984", iban="NL91SPNR19840001", name="Payment account",
            balance=0.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db.add(Category(id=_ENVELOPE, name="Fixed costs 1984", monthly_budget=budget))
    await db.flush()
    for month in (2, 3, 4, 5):
        for name, amount, currency, day in (
            ("Insurer East", premium, "EUR", 10),
            ("Overseas registry", 30.0, "XYZ", 12),
        ):
            on = date(2026, month, day)
            db.add(
                Transaction(
                    id=f"txn_1984_{currency}_{month}", account_id="acc_1984",
                    booking_date=on, value_date=on, amount=-amount, currency=currency,
                    category_id=_ENVELOPE, counterparty_name=name, is_internal_transfer=False,
                )
            )
    if spent:
        db.add(
            Transaction(
                id="txn_1984_june", account_id="acc_1984", booking_date=date(2026, 6, 2),
                value_date=date(2026, 6, 2), amount=-spent, currency="EUR",
                category_id=_ENVELOPE, counterparty_name="Locksmith", is_internal_transfer=False,
            )
        )
    await db.commit()
    invalidate_recurring_cache()


@time_machine.travel("2026-06-05 12:00:00", tick=False)
async def test_the_seed_plans_a_priced_and_an_unpriced_bill(db_session: AsyncSession) -> None:
    """The ground the two below stand on: two bills still to come, one of them without a price."""
    await _seed(db_session, budget=100.0, premium=120.0)

    planned = (
        await planned_for_month(db_session, month_key="2026-06", category_ids=[_ENVELOPE], today=_TODAY)
    )[_ENVELOPE]

    assert planned.count == 2
    assert planned.total_in_base == Money(Decimal(120), "EUR")
    assert [amount is None for _on, _name, amount in planned.charges_in_base] == [False, True]


@time_machine.travel("2026-06-05 12:00:00", tick=False)
async def test_filling_to_target_leaves_an_envelope_it_cannot_measure_where_it_stands(
    db_session: AsyncSession,
) -> None:
    """Fixed costs holds 100 with 120 priced and a fee without a price still to come. Filling the
    month asked 20 and called it finished; what the fee needs is unknown, so it asks nothing."""
    await _seed(db_session, budget=100.0, premium=120.0)

    plan = await plan_auto_assign(
        db_session, month_key="2026-06", strategy="toTarget", category_ids=[_ENVELOPE]
    )

    assert plan.wanted == Money(Decimal(0), "EUR")
    assert plan.eligible_count == 0


@time_machine.travel("2026-06-05 12:00:00", tick=False)
async def test_the_pace_alert_warns_when_the_priced_bills_alone_cross_the_line(
    db_session: AsyncSession,
) -> None:
    """Budget 100, 20 spent, a premium of 95 and the fee still to come: the priced part alone lands
    at 115 %, past the 110 % line, and the fee can only add to it. It warns, at least 115 %, and
    withholds the projected amount it cannot state."""
    await _seed(db_session, budget=100.0, premium=95.0, spent=20.0)

    found = await detect_alerts(db_session, low_balance_threshold=0.0, reference=_TODAY)
    pace = [alert for alert in found if alert.kind == "budget_pace"]

    assert [alert.category_id for alert in pace] == [_ENVELOPE]
    assert pace[0].pct == pytest.approx(115.0)
    assert pace[0].amount is None


@time_machine.travel("2026-06-05 12:00:00", tick=False)
async def test_the_pace_alert_stays_silent_where_the_priced_bills_stay_under_the_line(
    db_session: AsyncSession,
) -> None:
    """The control: 20 spent and a premium of 60 land at 80 % before the fee. Where the month
    lands is unknown, and an alert would be a guess: the row's dash says what is known (#1781)."""
    await _seed(db_session, budget=100.0, premium=60.0, spent=20.0)

    found = await detect_alerts(db_session, low_balance_threshold=0.0, reference=_TODAY)

    assert [alert for alert in found if alert.kind == "budget_pace"] == []
