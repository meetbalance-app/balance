"""The month's last two days keep the bills still due and the pay still to come (#2007).

WHAT WAS WRONG. From the day before the month's last day, `build_forecast_in_base` took the month as
it stood: the projection was what had already booked, so a bill still due and the pay still to come
left it while the card listed the same bill. An insurance of 50 due on 30 September: the month-end
balance read 2,070.50 on the 28th and 2,150 on the 29th. A salary of 3,000 on the last day: on the
29th an expected income of 0 and a month end of 500, not about 3,500. The copilot's
`forecast_month` reads the same projection (`build_month_forecast`).

WHAT HOLDS NOW. Those two days leave out only the discretionary baseline's share of the days left;
the bills still due, the paydays still to come and the income baseline stay, on the day before the
last and on the last day itself.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.forecast import MonthlyCashflowInBase, build_forecast_in_base
from app.services.recurring_expenses import invalidate_recurring_cache
from app.services.recurring_income import IncomeFigures, RecurringIncomeGroup

_BASES = ("EUR", "USD")
#: The day before September's last day, and the last day: the two days the month counted as done.
_LAST_TWO_DAYS = (date(2026, 9, 29), date(2026, 9, 30))


def _m(amount: str, base: str) -> Money:
    return Money(Decimal(amount), base)


@pytest.mark.parametrize("base", _BASES)
@pytest.mark.parametrize("today", _LAST_TWO_DAYS, ids=["the day before the last", "the last day"])
def test_a_bill_and_a_monthly_salary_due_on_the_last_day_stay_in_the_projection(
    base: str, today: date
) -> None:
    """Three months of a salary of 3,000 and spending of 2,000, an insurance of 50 among it. The
    salary and the insurance are both due on the 30th and neither has booked: income is the usual
    month, expenses what is out plus the insurance and nothing of the discretionary baseline."""
    res = build_forecast_in_base(
        base=base,
        reference=today,
        history=[MonthlyCashflowInBase(2026, m, _m("3000", base), _m("2000", base)) for m in (6, 7, 8)],
        current_income=_m("0", base),
        current_expenses=_m("1500", base),
        current_net_worth=_m("500", base),
        upcoming_fixed=_m("50", base),
        monthly_recurring=_m("50", base),
    )

    assert res.projected_income == _m("3000", base), "the salary due on the last day left the month"
    # 1,500 out plus the insurance; 1,950 × 1/30 = 65 would be the discretionary share on the 29th.
    assert res.projected_expenses == _m("1550", base), "the insurance due on the last day left the month"
    assert res.expected_income_remaining == _m("3000", base)
    assert res.expected_expenses_remaining == _m("50", base)
    assert res.expected_net_remaining == _m("2950", base)
    assert res.projected_net_worth == _m("3450", base)


def _paid_every_two_weeks(base: str) -> RecurringIncomeGroup:
    """A pay every two weeks, in on 2 and 16 September: its third payday this month is the 30th."""
    pay = _m("1234.56", base)
    return RecurringIncomeGroup(
        key_kind="name",
        key_value="acme payroll",
        label="Acme Payroll",
        counterparty_iban=None,
        category_id="cat_salary",
        category_name="Salary",
        cadence="biweekly",
        occurrences=26,
        first_date=date(2025, 9, 17),
        last_date=date(2026, 9, 16),
        next_expected_date=date(2026, 9, 30),
        is_active=True,
        confidence=1.0,
        figures=IncomeFigures(average=pay, last=pay, monthly_equivalent=pay, annual=pay),
    )


@pytest.mark.parametrize("base", _BASES)
@pytest.mark.parametrize("today", _LAST_TWO_DAYS, ids=["the day before the last", "the last day"])
def test_a_third_payday_on_the_last_day_stays_in_the_projection(base: str, today: date) -> None:
    """The usual month holds two paydays, and the baseline with it; September holds a third on the
    30th, still to come on both days."""
    res = build_forecast_in_base(
        base=base,
        reference=today,
        history=[MonthlyCashflowInBase(2026, m, _m("2469.12", base), _m("1000", base)) for m in (6, 7, 8)],
        current_income=_m("2469.12", base),
        current_expenses=_m("900", base),
        current_net_worth=_m("0", base),
        upcoming_fixed=_m("0", base),
        monthly_recurring=_m("0", base),
        income_rhythms=[_paid_every_two_weeks(base)],
    )

    assert res.projected_income == _m("3703.68", base), "the third payday left the month"
    assert res.expected_income_remaining == _m("1234.56", base)
    assert res.projected_expenses == _m("900", base)


@pytest.mark.parametrize(
    ("missing", "projected_expenses"),
    [("monthly_recurring", "1550"), ("upcoming_fixed", None)],
    ids=["the recurring total", "a bill still due"],
)
def test_on_the_day_before_the_last_only_what_is_still_due_withholds(
    missing: str, projected_expenses: str | None
) -> None:
    """The recurring total only shapes the discretionary share, which is not projected over the last
    day, so withheld it withholds nothing then. A bill still due is part of the month end, and one
    whose price is withheld withholds the expenses, as on any other day."""
    fifty = _m("50", "EUR")

    res = build_forecast_in_base(
        base="EUR",
        reference=date(2026, 9, 29),
        history=[MonthlyCashflowInBase(2026, m, _m("3000", "EUR"), _m("2000", "EUR")) for m in (6, 7, 8)],
        current_income=_m("0", "EUR"),
        current_expenses=_m("1500", "EUR"),
        current_net_worth=_m("500", "EUR"),
        upcoming_fixed=None if missing == "upcoming_fixed" else fifty,
        monthly_recurring=None if missing == "monthly_recurring" else fifty,
    )

    assert res.projected_expenses == (None if projected_expenses is None else _m(projected_expenses, "EUR"))
    assert res.projected_income == _m("3000", "EUR")


# ── through the card's endpoint ──────────────────────────────────────────────────────────────────

_ACCOUNT = "acc_last_two_days_2007"


async def _seed_a_ledger(db: AsyncSession) -> None:
    """From 1 April: 400 of shopping on the 1st, each month another shop, and on the 30th a salary of
    3,000 and an insurance of 50. September's shopping is in; its salary and insurance are not."""
    db.add(
        Account(
            id=_ACCOUNT, iban="NL00PAYM0002007000", name="Payment account", balance=500.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    await db.flush()
    rows: list[Transaction] = []
    for month in range(4, 10):
        rows.append(
            Transaction(
                id=f"txn_2007_shop_{month}", account_id=_ACCOUNT, booking_date=date(2026, month, 1),
                value_date=date(2026, month, 1), amount=-400.0, currency="EUR",
                counterparty_iban=f"NL00SHOP000200700{month}", counterparty_name=f"Shop {month}",
                is_internal_transfer=False,
            )
        )
        if month == 9:
            continue
        day = date(2026, month, 30)
        rows += [
            Transaction(
                id=f"txn_2007_salary_{month}", account_id=_ACCOUNT, booking_date=day, value_date=day,
                amount=3000.0, currency="EUR", counterparty_iban="NL00EMPL0002007000",
                counterparty_name="Employer Co", is_internal_transfer=False,
            ),
            Transaction(
                id=f"txn_2007_insurance_{month}", account_id=_ACCOUNT, booking_date=day, value_date=day,
                amount=-50.0, currency="EUR", counterparty_iban="NL00INSU0002007000",
                counterparty_name="Insurer Co", is_internal_transfer=False,
            ),
        ]
    db.add_all(rows)
    await db.commit()
    invalidate_recurring_cache()


@pytest.mark.parametrize("today", _LAST_TWO_DAYS, ids=["the day before the last", "the last day"])
async def test_the_card_keeps_the_insurance_and_the_salary_due_on_the_last_day(
    client: AsyncClient, db_session: AsyncSession, today: date
) -> None:
    """April to August are whole months: 3,000 in and 450 out each. On the 29th and on the 30th the
    card lists the insurance, and its month end holds the insurance and the salary as well."""
    await _seed_a_ledger(db_session)

    with time_machine.travel(f"{today.isoformat()} 12:00:00", tick=False):
        body = (await client.get("/api/v1/dashboard/forecast")).json()

    assert body["remaining_days"] == (date(2026, 9, 30) - today).days
    assert [u["expected_date"] for u in body["upcoming_recurring"]] == ["2026-09-30"]
    assert body["actual_income"] == pytest.approx(0.0)
    assert body["actual_expenses"] == pytest.approx(400.0)
    assert body["projected_income"] == pytest.approx(3000.0), "the salary due on the last day left the forecast"
    assert body["projected_expenses"] == pytest.approx(450.0), "the insurance the card lists left the forecast"
    assert body["expected_net_remaining"] == pytest.approx(2950.0)
    assert body["current_balance"] is not None
    assert body["projected_balance"] == pytest.approx(body["current_balance"] + 2950.0)
