"""A ledger with no whole month behind it keeps the bills and the pay still due (#2106, item 4).

WHAT WAS WRONG. With no observed month there is no baseline, and `build_forecast_in_base` took the
month as it stood: the projection was what had already booked, so a bill the card lists as still
due left the month-end balance (#2007's mismatch, in the branch without history), and a payday still
to come left the expected income.

WHAT HOLDS NOW. Without history the projection is what is in and out plus what is still due: the
bills (`upcoming_fixed`) and the paydays of a pay that comes more than once a month. No
discretionary share is projected, as there is no baseline to take it from.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.core.money import Money
from app.services.forecast import build_forecast_in_base
from app.services.recurring_income import IncomeFigures, RecurringIncomeGroup

_BASES = ("EUR", "USD")
_TODAY = date(2026, 6, 10)


def _m(amount: str, base: str) -> Money:
    return Money(Decimal(amount), base)


def _paid_every_two_weeks(base: str, *, priced: bool) -> RecurringIncomeGroup:
    """A pay every two weeks, last in on 2 June: its paydays still to come are 16 and 30 June."""
    pay = _m("1234.56", base)
    return RecurringIncomeGroup(
        key_kind="name",
        key_value="acme payroll",
        label="Acme Payroll",
        counterparty_iban=None,
        category_id="cat_salary",
        category_name="Salary",
        cadence="biweekly",
        occurrences=4,
        first_date=date(2026, 4, 21),
        last_date=date(2026, 6, 2),
        next_expected_date=date(2026, 6, 16),
        is_active=True,
        confidence=1.0,
        figures=IncomeFigures(average=pay, last=pay, monthly_equivalent=pay, annual=pay) if priced else None,
    )


@pytest.mark.parametrize("base", _BASES)
def test_a_bill_still_due_stays_in_the_month_without_history(base: str) -> None:
    res = build_forecast_in_base(
        base=base,
        reference=_TODAY,
        history=[],
        current_income=_m("500", base),
        current_expenses=_m("300", base),
        current_net_worth=_m("1000", base),
        upcoming_fixed=_m("50", base),
        monthly_recurring=_m("50", base),
    )

    assert res.based_on_months == 0
    assert res.projected_expenses == _m("350", base), "the bill the card lists left the month end"
    assert res.expected_expenses_remaining == _m("50", base)
    assert res.projected_income == _m("500", base)
    assert res.projected_net == _m("150", base)
    assert res.projected_net_worth == _m("950", base)


@pytest.mark.parametrize("base", _BASES)
def test_the_paydays_still_to_come_stay_in_the_month_without_history(base: str) -> None:
    res = build_forecast_in_base(
        base=base,
        reference=_TODAY,
        history=[],
        current_income=_m("1234.56", base),
        current_expenses=_m("300", base),
        current_net_worth=_m("1000", base),
        upcoming_fixed=_m("0", base),
        monthly_recurring=_m("0", base),
        income_rhythms=[_paid_every_two_weeks(base, priced=True)],
    )

    assert res.projected_income == _m("3703.68", base), "the paydays still to come left the month"
    assert res.expected_income_remaining == _m("2469.12", base)
    assert res.projected_expenses == _m("300", base)


def test_what_is_still_due_withholds_when_its_amount_is_withheld_without_history() -> None:
    """A payday or a bill whose amount is withheld withholds its side of the month, as with history;
    it was dropped, so the month end printed the actuals as if nothing more was due."""
    payday = build_forecast_in_base(
        base="EUR", reference=_TODAY, history=[], current_income=_m("0", "EUR"),
        current_expenses=_m("300", "EUR"), current_net_worth=_m("1000", "EUR"),
        upcoming_fixed=_m("0", "EUR"), monthly_recurring=_m("0", "EUR"),
        income_rhythms=[_paid_every_two_weeks("EUR", priced=False)],
    )
    bill = build_forecast_in_base(
        base="EUR", reference=_TODAY, history=[], current_income=_m("0", "EUR"),
        current_expenses=_m("300", "EUR"), current_net_worth=_m("1000", "EUR"),
        upcoming_fixed=None, monthly_recurring=_m("0", "EUR"),
    )

    assert payday.projected_income is None
    assert payday.projected_expenses == _m("300", "EUR")
    assert bill.projected_expenses is None
    assert bill.projected_income == _m("0", "EUR")
