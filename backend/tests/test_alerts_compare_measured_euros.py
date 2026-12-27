"""Budget and balance alerts compare what was measured, in euros (#1709).

Three alerts compared an amount that was not measured, or not in euros, with a euro threshold. A
spend no rate converts is not-a-number, `nan < 90` is False, and the overrun fired every day
("nan% of budget spent"). The pace alert added the planned charges it could price and read that as
all of them. The low-balance alert set an account's balance in its own currency against a threshold
in euros, so 30,000 HUF (about EUR 75) stood above EUR 100. "XYZ" and "AED" are currencies no test
database holds a rate for. Every calendar day is derived from `today_local()`.
"""
from __future__ import annotations

import math
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.core.timezone import today_local
from app.models.account import Account
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.schemas.dashboard import Alert
from app.schemas.money import money_number
from app.services import alerts, budget_planned
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency

pytestmark = pytest.mark.asyncio


async def test_a_budget_with_a_spend_no_rate_converts_raises_no_overrun(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """Two envelopes of 500: Travel holds one payment in a currency without a rate, Food 480 in
    the base. Travel's spend is unknown, so it is not over; Food is at 96 %, the control."""
    base = str(base_currency)
    db_session.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    for category in (await db_session.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    today = today_local()
    db_session.add_all([
        Category(id="cat_1709_travel", name="Travel 1709", monthly_budget=500.0),
        Category(id="cat_1709_food", name="Food 1709", monthly_budget=500.0),
        Account(id="acc_1709", iban="NL00TEST0000001709", name="Current", balance=1000.0,
                currency=base, is_active=True, is_manual=False, is_own_account=True),
    ])
    await db_session.flush()
    db_session.add_all([
        Transaction(id="txn_1709_travel", account_id="acc_1709", booking_date=today,
                    amount=-40.0, currency="XYZ", category_id="cat_1709_travel"),
        Transaction(id="txn_1709_food", account_id="acc_1709", booking_date=today,
                    amount=-480.0, currency=base, category_id="cat_1709_food"),
    ])
    await db_session.commit()

    found = await alerts.detect_alerts(db_session, low_balance_threshold=0.0, reference=today)

    overruns = {a.category_id: a for a in found if a.kind == "budget_overrun"}
    assert "cat_1709_travel" not in overruns, f"an unknown spend was over: {overruns}"
    assert overruns["cat_1709_food"].pct == pytest.approx(96.0)


def _pace(planned: tuple[tuple[str, float], ...], base: str) -> list[Alert]:
    """The pace pass over one envelope of 100 with 60 spent and ``planned`` still to come."""
    today = today_local()
    hundred, sixty = Money(Decimal(100), base), Money(Decimal(60), base)
    row = alerts._BudgetSpendRow("cat_1709_gym", "Gym 1709", hundred, sixty, sixty)
    charges = tuple(
        (today, name, Money(Decimal(repr(amount)), base) if math.isfinite(amount) else None)
        for name, amount in planned
    )
    plan = budget_planned._envelope_charges(charges, base)
    return alerts._budget_pace_alerts([row], {"cat_1709_gym": hundred}, {"cat_1709_gym": plan})


@pytest.mark.parametrize("base", ["EUR", "USD"])
async def test_the_pace_alert_does_not_read_a_partly_priced_plan_as_the_whole(
    monkeypatch: pytest.MonkeyPatch, base: str
) -> None:
    """Budget 100, spent 60, still planned 20 and 50 AED. The alert added the 20 and read 80 %;
    where the month lands is unknown. The line is lowered to 75 % so a reading of 80 % shows.
    Since #1984 the 80 % is said as the least it lands at, the projection withheld; the control,
    with the 20 alone planned, still projects 80."""
    monkeypatch.setattr(alerts, "_PACE_PROJECTED_PCT", 75.0)

    (part,) = _pace((("Gym", 20.0), ("Dubai trip", math.nan)), base)
    assert (part.pct, part.amount) == (pytest.approx(80.0), None)
    (control,) = _pace((("Gym", 20.0),), base)
    assert control.pct == pytest.approx(80.0)
    assert money_number(control.amount) == pytest.approx(80.0)


async def test_a_huf_account_under_a_threshold_of_100_euro_is_low(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """30,000 HUF at 0.0025 is EUR 75, under a threshold of EUR 100; 50,000 HUF is EUR 125, the
    control. The balance in forints stood above 100 and nothing was said. With USD as the base the
    threshold is 100 dollars: 75 euros is 93.75 of them, still under; 125 euros is 156.25."""
    db_session.add(ExchangeRate(currency="HUF", rate=0.0025, source="test"))
    db_session.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db_session.add_all([
        Account(id=f"acc_1709_{name}", iban=f"HU00TEST{balance:08d}", name=f"Forint {name}",
                balance=float(balance), currency="HUF", is_active=True, is_manual=False,
                is_own_account=True, low_balance_threshold=100.0)
        for name, balance in (("low", 30000), ("fine", 50000))
    ])
    await db_session.commit()

    found = await alerts.detect_alerts(
        db_session, low_balance_threshold=0.0, reference=today_local()
    )

    low = {a.account_id: a for a in found if a.kind == "low_balance"}
    assert set(low) == {"acc_1709_low"}
    assert low["acc_1709_low"].base_currency == str(base_currency)
    assert money_number(low["acc_1709_low"].amount) == pytest.approx(base_currency.of(75.0)), (
        "the alert names the balance in the base"
    )
    assert money_number(low["acc_1709_low"].limit) == pytest.approx(100.0)
