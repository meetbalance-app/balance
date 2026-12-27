"""The month's forecast in exact money, in the installation's base: parity with the float forecast
(#1849, #1811).

`forecast.build_forecast_in_base` takes the month's figures as `Money` in the base — what is in and
out so far, the whole months behind it, net worth, the bills still due and the month's recurring
total — and computes the projection exactly (ADR-0045). Adding and subtracting never round. Three
figures divide, and each is rounded once, a half away from zero: a baseline (a mean, or the median
of an even count), and the part of the discretionary baseline the days left still spend (the
baseline times the days left over the days in the month, one division). The paydays still to come
of a pay that comes more than once a month are the payment times their count, one exact product.
A withheld input is `None` and withholds what is built on it, as NaN did. What is not an amount
stays a float (ADR-0045, decision 7): the remaining fraction and the confidence.

This file holds the exact figures to the float forecast as it stood before #1849 (frozen below), to
the cent as `money_parity` records a float (its shortest decimal, a half away from zero), over a
table of months, days, actuals, bills and pays, with EUR and with USD as the base. The figures the
float carried unrounded and the exact forecast rounds once part from them only where two roundings
meet: `_NAMED` lists every such case and the figure it moves, with why. The two demo households'
forecast figures were measured equal before and after outside the suite, on the databases
`money_parity.py seed` builds.
"""
from __future__ import annotations

import calendar
import itertools
import math
from collections import Counter
from collections.abc import Iterator
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from statistics import median

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import CurrencyMismatchError, Money, from_minor, minor_exponent, to_minor
from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services.forecast import (
    ForecastInBase,
    MonthlyCashflowInBase,
    _baseline_expenses_in_base,
    _baseline_income_in_base,
    build_forecast_in_base,
)
from app.services.recurring_income import IncomeFigures, RecurringIncomeGroup, paydays_until
from tests.conftest import BaseCurrency

_BASES = ("EUR", "USD")

#: The money figures of a forecast, by their names on `ForecastInBase`.
_FIGURES = (
    "actual_income",
    "actual_expenses",
    "actual_net",
    "baseline_income",
    "baseline_expenses",
    "projected_income",
    "projected_expenses",
    "projected_net",
    "current_net_worth",
    "projected_net_worth",
    "expected_income_remaining",
    "expected_expenses_remaining",
    "expected_net_remaining",
)


def _m(text: str, base: str) -> Money:
    return Money(Decimal(text), base)


def _minor_units_of_float(value: float, currency: str) -> int | None:
    """A float figure in whole minor units, as `money_parity` records it (its shortest decimal, a
    half away from zero); None for a withheld one."""
    if not math.isfinite(value):
        return None
    scaled = Decimal(repr(value)).scaleb(minor_exponent(currency))
    return int(scaled.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _exact(base: str, **inputs: object) -> ForecastInBase:
    """`build_forecast_in_base` with no bill still due and no recurring total unless given."""
    inputs.setdefault("upcoming_fixed", from_minor(0, base))
    inputs.setdefault("monthly_recurring", from_minor(0, base))
    return build_forecast_in_base(base=base, **inputs)


# ── The float forecast as it stood before #1849 (frozen here, but for #2007's last two days) ────


def _floor(value: float) -> float:
    return value if math.isnan(value) else max(0.0, value)


def _larger(left: float, right: float) -> float:
    return math.nan if math.isnan(left) or math.isnan(right) else max(left, right)


def _float_mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _float_baseline_expenses(values: list[float]) -> float:
    if not values:
        return 0.0
    if any(math.isnan(v) for v in values):
        return math.nan
    ordered = sorted(_floor(v) for v in values)
    if len(ordered) >= 5:
        ordered = ordered[1:-1]
    return _float_mean(ordered)


def _float_baseline_income(values: list[float]) -> float:
    if not values:
        return 0.0
    if any(math.isnan(v) for v in values):
        return math.nan
    ordered = sorted(_floor(v) for v in values)
    med = float(median(ordered))
    if med <= 0:
        return _float_mean(ordered)
    regular = [v for v in ordered if med * 0.6 <= v <= med * 1.4]
    if len(regular) >= max(2, len(ordered) // 2):
        return _float_mean(regular)
    return med


def _float_forecast(
    reference: date,
    history: list[tuple[int, int, float, float]],
    income: float,
    expenses: float,
    net_worth: float,
    baseline_months: int,
    upcoming_fixed: float,
    monthly_recurring: float,
    rhythms: list[RecurringIncomeGroup],
) -> dict[str, float]:
    days_total = calendar.monthrange(reference.year, reference.month)[1]
    days_elapsed = min(reference.day, days_total)
    remaining_frac = max(0.0, (days_total - days_elapsed) / days_total)
    near_complete = days_elapsed >= days_total - 1
    recent = sorted(history)[-baseline_months:]
    recent_income = [_floor(m[2]) for m in recent]
    recent_expenses = [_floor(m[3]) for m in recent]
    month_end = date(reference.year, reference.month, days_total)
    still_due = 0.0
    for rhythm in rhythms:
        paydays = len(paydays_until(rhythm, today=reference, until=month_end))
        if paydays:
            still_due += math.nan if rhythm.figures is None else float(_PAY) * paydays
    baseline_income = _float_baseline_income(recent_income)
    baseline_expenses = _float_baseline_expenses(recent_expenses)
    # The month's last two days drop the discretionary share and nothing else since #2007, in both;
    # a month without history keeps what is still due since #2106, in both.
    if recent:
        projected_income = _larger(income + still_due, baseline_income)
        discretionary = _floor(baseline_expenses - monthly_recurring)
        projected_expenses = expenses + upcoming_fixed + (
            0.0 if near_complete else discretionary * remaining_frac
        )
    else:
        projected_income, projected_expenses = income + still_due, expenses + upcoming_fixed
    projected_income = _larger(projected_income, income)
    projected_expenses = _larger(projected_expenses, expenses)
    expected_income = _floor(projected_income - income)
    expected_expenses = _floor(projected_expenses - expenses)
    return {
        "actual_income": income,
        "actual_expenses": expenses,
        "actual_net": income - expenses,
        "baseline_income": baseline_income,
        "baseline_expenses": baseline_expenses,
        "projected_income": projected_income,
        "projected_expenses": projected_expenses,
        "projected_net": projected_income - projected_expenses,
        "current_net_worth": net_worth,
        "projected_net_worth": net_worth + ((projected_income - income) - (projected_expenses - expenses)),
        "expected_income_remaining": expected_income,
        "expected_expenses_remaining": expected_expenses,
        "expected_net_remaining": expected_income - expected_expenses,
    }



def _rational_forecast(
    reference: date,
    history: list[tuple[int, int, str, str]],
    income: str,
    expenses: str,
    net_worth: str,
    baseline_months: int,
    upcoming_fixed: float,
    monthly_recurring: float,
    rhythms: list[RecurringIncomeGroup],
) -> dict[str, Fraction | None]:
    """The same formulas in exact fractions, nothing rounded: what the float forecast meant, so a
    figure where the two part can say whether the float missed it (`_noise`) or the exact forecast
    rounded a part of it first (`_rounded_first`). A withheld payday is None."""
    days_total = calendar.monthrange(reference.year, reference.month)[1]
    days_elapsed = min(reference.day, days_total)
    near_complete = days_elapsed >= days_total - 1
    recent = sorted(history)[-baseline_months:]
    incomes = sorted(max(Fraction(0), Fraction(Decimal(m[2]))) for m in recent)
    spent = sorted(max(Fraction(0), Fraction(Decimal(m[3]))) for m in recent)
    month_end = date(reference.year, reference.month, days_total)
    due: Fraction | None = Fraction(0)
    for rhythm in rhythms:
        if paydays_until(rhythm, today=reference, until=month_end):
            paydays = len(paydays_until(rhythm, today=reference, until=month_end))
            due = None if rhythm.figures is None or due is None else (
                due + Fraction(Decimal(_PAY)) * paydays
            )

    def mean(values: list[Fraction]) -> Fraction:
        return sum(values, Fraction(0)) / len(values) if values else Fraction(0)

    trimmed = spent[1:-1] if len(spent) >= 5 else spent
    baseline_expenses = mean(trimmed)
    if not incomes:
        baseline_income = Fraction(0)
    else:
        med = Fraction(median(incomes))
        regular = [v for v in incomes if med * Fraction(3, 5) <= v <= med * Fraction(7, 5)]
        baseline_income = (
            mean(incomes) if med <= 0
            else mean(regular) if len(regular) >= max(2, len(incomes) // 2)
            else med
        )
    ci, ce, nw = Fraction(Decimal(income)), Fraction(Decimal(expenses)), Fraction(Decimal(net_worth))
    pi: Fraction | None
    if recent:
        pi = None if due is None else max(ci + due, baseline_income)
        discretionary = max(Fraction(0), baseline_expenses - Fraction(Decimal(repr(monthly_recurring))))
        pe = ce + Fraction(Decimal(repr(upcoming_fixed))) + (
            Fraction(0) if near_complete
            else discretionary * Fraction(days_total - days_elapsed, days_total)
        )
    else:
        pi, pe = None if due is None else ci + due, ce + Fraction(Decimal(repr(upcoming_fixed)))
    pi = None if pi is None else max(pi, ci)
    pe = max(pe, ce)
    eer = max(Fraction(0), pe - ce)
    eir = None if pi is None else max(Fraction(0), pi - ci)
    return {
        "actual_income": ci,
        "actual_expenses": ce,
        "actual_net": ci - ce,
        "baseline_income": baseline_income,
        "baseline_expenses": baseline_expenses,
        "projected_income": pi,
        "projected_expenses": pe,
        "projected_net": None if pi is None else pi - pe,
        "current_net_worth": nw,
        "projected_net_worth": None if pi is None else nw + (pi - ci) - (pe - ce),
        "expected_income_remaining": eir,
        "expected_expenses_remaining": eer,
        "expected_net_remaining": None if eir is None else eir - eer,
    }


def _cents(value: Fraction) -> int:
    """`value` in whole cents, a half away from zero: the one rule."""
    scaled = value * 100
    whole, rest = divmod(abs(scaled.numerator), scaled.denominator)
    whole += 2 * rest >= scaled.denominator
    return whole if scaled >= 0 else -whole


# ── The table ───────────────────────────────────────────────────────────────────────────────────

#: Days of the month: the middle of a month of 30, the 3rd of one of 31, two days and one day from
#: the end (one day left projects no discretionary share), and the last day.
_DAYS = (date(2026, 6, 15), date(2026, 7, 3), date(2026, 6, 28), date(2026, 2, 27), date(2026, 8, 31))

#: Whole months behind the month, as `money_agg` delivers them: on the cent grid. Each is
#: (income, expenses) per month, oldest first, ending in May 2026.
_HISTORIES = {
    "none": [],
    "one": [("3000.00", "1800.00")],
    "three awkward": [("3210.45", "1999.99"), ("3100.10", "2100.01"), ("2990.07", "2050.33")],
    "a bonus month": [("3000.00", "1600.00"), ("3000.00", "1600.00"), ("6200.00", "1700.00")],
    "six to trim": [
        ("2500.01", "1200.10"), ("2500.02", "2400.07"), ("2500.04", "1800.05"),
        ("0.00", "1500.03"), ("2500.03", "900.01"), ("7000.00", "1650.00"),
    ],
    "no income": [("0.00", "1800.00"), ("0.00", "2200.00")],
}

#: What is in and out so far this month (on the grid, as `money_agg` sums it).
_ACTUALS = (("0.00", "0.00"), ("1500.00", "900.37"), ("3333.33", "2222.22"))

#: The bills still due and the month's recurring total, as the endpoint sums them: floats over
#: the recurring module's prices, which ADR-0003 still governs, so off the grid at times.
_BILLS = ((0.0, 0.0), (1234.567, 3000.004), (800.0, 1999.995), (0.004, 0.0))

_NET_WORTHS = ("10000.00", "-523.17")

#: A pay every two weeks, its last on 2 June: paydays on 16 and 30 June, 14 and 28 July. One
#: priced, one whose amount no rate converts.
_PAY = "1234.56"


def _rhythm(base: str, *, priced: bool) -> RecurringIncomeGroup:
    payment = _m(_PAY, base)
    return RecurringIncomeGroup(
        key_kind="name",
        key_value="acme payroll",
        label="Acme Payroll",
        counterparty_iban=None,
        category_id="cat_salary",
        category_name="Salary",
        cadence="biweekly",
        occurrences=20,
        first_date=date(2025, 6, 2),
        last_date=date(2026, 6, 2),
        next_expected_date=date(2026, 6, 16),
        is_active=True,
        confidence=1.0,
        figures=(
            IncomeFigures(average=payment, last=payment, monthly_equivalent=payment, annual=payment)
            if priced
            else None
        ),
    )


_RHYTHMS = ("none", "priced", "withheld")

#: Every (figure, reason) where the exact forecast lands a cent from the float one, counted over
#: the table (the same in EUR and in USD: the table's digits are the base's). Two reasons, and no
#: figure moves for any other:
#:   * `noise` — what the float meant lies exactly on half a cent (a share of 2,050.11 over 15 of 30
#:     days is 1,025.055), and the float landed below it (1,025.0549…); the one rule rounds a half
#:     away from zero, as the money core does everywhere.
#:   * `rounded first` — the figure is a sum or a difference of parts the exact forecast rounds once
#:     before it adds them (ADR-0045: dividing rounds, adding never does): the part of the baseline
#:     still to spend, a baseline, the bills read onto the grid. The float added the parts unrounded
#:     and rounded only the total, so where the parts' fractions of a cent add up past a half the
#:     two land a cent apart. The exact figures now add up: projected net is projected income minus
#:     projected expenses to the cent, as the card prints them, which the floats rounded one by one
#:     did not always do.
#: Since #2007 the month's last two days (27 February, 31 August) keep the income baseline and the
#: bills: each of the three net figures parts, rounded first, in 12 cases a day (24 over six months).
_NAMED: dict[tuple[str, str], int] = {
    ("noise", "projected_expenses"): 6,
    ("noise", "expected_expenses_remaining"): 6,
    ("noise", "expected_net_remaining"): 2,
    ("rounded first", "projected_expenses"): 126,
    ("rounded first", "expected_expenses_remaining"): 126,
    ("rounded first", "projected_net"): 160,
    ("rounded first", "projected_net_worth"): 159,
    ("rounded first", "expected_net_remaining"): 158,
}
#: The same over six months, as the endpoint reads them: the income baseline over six months is a
#: mean of more months that are off the grid, so more income figures are rounded first.
_NAMED_OVER_SIX: dict[tuple[str, str], int] = {
    **_NAMED,
    ("rounded first", "projected_net"): 196,
    ("rounded first", "projected_net_worth"): 195,
    ("rounded first", "expected_net_remaining"): 194,
}


def _cases() -> Iterator[tuple]:
    """(day, history, actuals, bills, net worth, rhythm): every combination of the table."""
    yield from itertools.product(
        _DAYS, _HISTORIES, range(len(_ACTUALS)), range(len(_BILLS)), _NET_WORTHS, _RHYTHMS
    )


def _months(history: str) -> list[tuple[int, int, str, str]]:
    rows = _HISTORIES[history]
    start = 6 - len(rows)
    return [(2026, start + index, income, spent) for index, (income, spent) in enumerate(rows)]


def _run_both(base: str, case: tuple, baseline_months: int = 3) -> tuple[dict, dict, dict]:
    day, history, actuals, bills, net_worth, rhythm = case
    income, spent = _ACTUALS[actuals]
    fixed, recurring = _BILLS[bills]
    rhythms = [] if rhythm == "none" else [_rhythm(base, priced=rhythm == "priced")]
    months = _months(history)
    old = _float_forecast(
        day,
        [(y, m, float(i), float(e)) for y, m, i, e in months],
        float(income), float(spent), float(net_worth), baseline_months, fixed, recurring, rhythms,
    )
    meant = _rational_forecast(
        day, months, income, spent, net_worth, baseline_months, fixed, recurring, rhythms
    )
    new = build_forecast_in_base(
        base=base,
        reference=day,
        history=[MonthlyCashflowInBase(y, m, _m(i, base), _m(e, base)) for y, m, i, e in months],
        current_income=_m(income, base),
        current_expenses=_m(spent, base),
        current_net_worth=_m(net_worth, base),
        baseline_months=baseline_months,
        # The endpoint reads each float sum onto the base's grid once, as Safe to spend reads its
        # bills (`financial_health.from_unconverted`).
        upcoming_fixed=_grid(fixed, base),
        monthly_recurring=_grid(recurring, base),
        income_rhythms=rhythms,
    )
    old_minor = {name: _minor_units_of_float(old[name], base) for name in _FIGURES}
    new_minor = {
        name: None if getattr(new, name) is None else to_minor(getattr(new, name))
        for name in _FIGURES
    }
    return old_minor, new_minor, meant


def _grid(value: float, base: str) -> Money:
    from app.services.financial_health import from_unconverted

    read = from_unconverted(value, base)
    assert read is not None
    return read


def _parted(base: str, baseline_months: int) -> tuple[Counter[tuple[str, str]], int, int]:
    """Every figure of the table where the exact forecast and the float one part, by its reason;
    with the number of figures compared and of cases."""
    reasons: Counter[tuple[str, str]] = Counter()
    figures = cases = 0
    for case in _cases():
        old, new, meant = _run_both(base, case, baseline_months)
        cases += 1
        for name in _FIGURES:
            figures += 1
            if old[name] == new[name]:
                continue
            # Never more than a cent, and never a figure withheld on one side only.
            exact = meant[name]
            assert old[name] is not None and new[name] is not None and exact is not None, (case, name)
            assert abs(old[name] - new[name]) == 1, (case, name)
            if new[name] == _cents(exact):
                # The float missed the rule's rounding of what it meant: only ever on a half.
                assert (exact * 100).denominator == 2, (case, name)
                reasons[("noise", name)] += 1
            else:
                assert abs(new[name] - _cents(exact)) == 1, (case, name)
                reasons[("rounded first", name)] += 1
    return reasons, figures, cases


@pytest.mark.parametrize("base", _BASES)
def test_every_figure_of_the_table_agrees_with_the_float_forecast_but_the_named(base: str) -> None:
    reasons, figures, cases = _parted(base, baseline_months=3)

    assert cases == 5 * 6 * 3 * 4 * 2 * 3
    assert figures == cases * len(_FIGURES)
    assert dict(reasons) == _NAMED


@pytest.mark.parametrize("base", _BASES)
def test_six_months_asked_for_as_the_endpoint_asks(base: str) -> None:
    """The endpoint reads six whole months: the trim of the expenses' highest and lowest month and
    the income's band over six. The same two reasons, and no other."""
    reasons, _figures, _cases_seen = _parted(base, baseline_months=6)

    assert dict(reasons) == _NAMED_OVER_SIX


# ── The exact forecast's own rules ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize("base", _BASES)
def test_the_paydays_still_due_are_the_payment_times_their_count(base: str) -> None:
    """Two paydays still due in June (the 16th and the 30th): the payment times two, one product,
    on top of what came in, against a baseline of one payment a month."""
    res = _exact(
        base,
        reference=date(2026, 6, 15),
        history=[MonthlyCashflowInBase(2026, m, _m("1234.56", base), _m("100.00", base)) for m in (3, 4, 5)],
        current_income=_m("1234.56", base),
        current_expenses=_m("0.00", base),
        current_net_worth=_m("0.00", base),
        income_rhythms=[_rhythm(base, priced=True)],
    )

    assert res.projected_income == _m("3703.68", base)  # 1,234.56 in + 2 × 1,234.56 to come
    assert res.expected_income_remaining == _m("2469.12", base)
    assert res.base == base


@pytest.mark.parametrize("base", _BASES)
def test_the_part_of_the_baseline_still_to_spend_is_one_division_rounded_once(base: str) -> None:
    """June 28th: 2 of 30 days left of a baseline of 2,000.00 is 133.333…, rounded once."""
    res = _exact(
        base,
        reference=date(2026, 6, 28),
        history=[MonthlyCashflowInBase(2026, 4, _m("3000", base), _m("1800", base)),
                 MonthlyCashflowInBase(2026, 5, _m("3000", base), _m("2200", base))],
        current_income=_m("3000", base),
        current_expenses=_m("1800", base),
        current_net_worth=_m("10000", base),
    )

    assert res.projected_expenses == _m("1933.33", base)
    assert res.expected_expenses_remaining == _m("133.33", base)
    assert res.projected_net_worth == _m("9866.67", base)
    # The remaining fraction is days, not money: a float.
    assert res.remaining_fraction == pytest.approx(2 / 30)


def test_a_share_on_half_a_minor_unit_rounds_away_from_zero() -> None:
    """15 of 30 days left of a baseline of 0.03: 0.015, which the one rule rounds to 0.02."""
    res = _exact(
        "EUR",
        reference=date(2026, 6, 15),
        history=[MonthlyCashflowInBase(2026, 5, _m("0", "EUR"), _m("0.03", "EUR"))],
        current_income=_m("0", "EUR"),
        current_expenses=_m("0", "EUR"),
        current_net_worth=_m("0", "EUR"),
    )

    assert res.projected_expenses == _m("0.02", "EUR")


def test_the_figures_lie_on_the_bases_grid() -> None:
    """A base without decimals: the baseline of 1,001 and 1,002 yen is 1,002 (1,001.5 rounded
    once), and the part of it 15 of 30 days still spend is 501."""
    res = _exact(
        "JPY",
        reference=date(2026, 6, 15),
        history=[MonthlyCashflowInBase(2026, 4, _m("0", "JPY"), _m("1001", "JPY")),
                 MonthlyCashflowInBase(2026, 5, _m("0", "JPY"), _m("1002", "JPY"))],
        current_income=_m("0", "JPY"),
        current_expenses=_m("0", "JPY"),
        current_net_worth=_m("0", "JPY"),
    )

    assert res.baseline_expenses == _m("1002", "JPY")
    assert res.projected_expenses == _m("501", "JPY")


_INPUTS = ("current_income", "current_expenses", "current_net_worth", "upcoming_fixed", "monthly_recurring")


@pytest.mark.parametrize("base", _BASES)
@pytest.mark.parametrize("missing", [*_INPUTS, "a month's income", "a month's expenses", "a payday"])
def test_a_withheld_input_keeps_what_is_built_on_it_withheld(base: str, missing: str) -> None:
    """Withheld is `None`, never zero, and it withholds every figure built on it, as NaN did."""
    inputs: dict = {
        "current_income": _m("1500.00", base),
        "current_expenses": _m("900.00", base),
        "current_net_worth": _m("10000.00", base),
        "upcoming_fixed": _m("100.00", base),
        "monthly_recurring": _m("200.00", base),
    }
    history = [MonthlyCashflowInBase(2026, m, _m("3000", base), _m("2000", base)) for m in (3, 4, 5)]
    rhythms = [_rhythm(base, priced=missing != "a payday")]
    if missing in inputs:
        inputs[missing] = None
    elif missing == "a month's income":
        history[1] = MonthlyCashflowInBase(2026, 4, None, _m("2000", base))
    elif missing == "a month's expenses":
        history[1] = MonthlyCashflowInBase(2026, 4, _m("3000", base), None)

    res = _exact(base, reference=date(2026, 6, 15), history=history, income_rhythms=rhythms, **inputs)

    withheld = {name for name in _FIGURES if getattr(res, name) is None}
    expected = {
        "current_income": {"actual_income", "actual_net", "projected_income", "projected_net",
                           "projected_net_worth", "expected_income_remaining", "expected_net_remaining"},
        "current_expenses": {"actual_expenses", "actual_net", "projected_expenses", "projected_net",
                             "projected_net_worth", "expected_expenses_remaining", "expected_net_remaining"},
        "current_net_worth": {"current_net_worth", "projected_net_worth"},
        "upcoming_fixed": {"projected_expenses", "projected_net", "projected_net_worth",
                           "expected_expenses_remaining", "expected_net_remaining"},
        "monthly_recurring": {"projected_expenses", "projected_net", "projected_net_worth",
                              "expected_expenses_remaining", "expected_net_remaining"},
        "a month's income": {"baseline_income", "projected_income", "projected_net",
                             "projected_net_worth", "expected_income_remaining", "expected_net_remaining"},
        "a month's expenses": {"baseline_expenses", "projected_expenses", "projected_net",
                               "projected_net_worth", "expected_expenses_remaining",
                               "expected_net_remaining"},
        "a payday": {"projected_income", "projected_net", "projected_net_worth",
                     "expected_income_remaining", "expected_net_remaining"},
    }[missing]
    assert withheld == expected


def test_a_withheld_payday_with_no_payday_left_withholds_nothing() -> None:
    """The last payday of a pay every two weeks in July was the 28th: on the 30th nothing is due."""
    res = _exact(
        "EUR",
        reference=date(2026, 7, 29),
        history=[MonthlyCashflowInBase(2026, m, _m("3000", "EUR"), _m("2000", "EUR")) for m in (4, 5, 6)],
        current_income=_m("3000", "EUR"),
        current_expenses=_m("1900", "EUR"),
        current_net_worth=_m("0", "EUR"),
        income_rhythms=[_rhythm("EUR", priced=False)],
    )

    assert res.projected_income == _m("3000", "EUR")


def test_an_amount_in_another_currency_than_the_base_is_refused() -> None:
    with pytest.raises(CurrencyMismatchError):
        _exact(
            "EUR",
            reference=date(2026, 6, 15),
            history=[],
            current_income=_m("10", "USD"),
            current_expenses=_m("0", "EUR"),
            current_net_worth=_m("0", "EUR"),
        )


@pytest.mark.parametrize("base", _BASES)
def test_a_withheld_net_worth_withholds_the_projection_and_nothing_else(base: str) -> None:
    """Every figure is `Money` of the base; a net worth that is withheld withholds the projected
    net worth with it, never a zero, and leaves the month's own figures as they are."""

    def forecast(net_worth: Money | None) -> ForecastInBase:
        return _exact(
            base,
            reference=date(2026, 6, 28),
            history=[
                MonthlyCashflowInBase(2026, 4, _m("3000", base), _m("1800", base)),
                MonthlyCashflowInBase(2026, 5, _m("3000", base), _m("2200", base)),
            ],
            current_income=_m("3000", base),
            current_expenses=_m("1800", base),
            current_net_worth=net_worth,
            upcoming_fixed=_m("0.01", base),
        )

    exact = forecast(_m("10000", base))

    for name in _FIGURES:
        figure = getattr(exact, name)
        assert isinstance(figure, Money) and figure.currency == base, name
    assert exact.projected_expenses == _m("1933.34", base)
    withheld = forecast(None)
    assert withheld.current_net_worth is None and withheld.projected_net_worth is None
    assert withheld.projected_expenses == exact.projected_expenses


# ── The baselines, condition by condition ───────────────────────────────────────────────────────


def _series(values: list[str | None], base: str = "EUR") -> list[Money | None]:
    return [None if v is None else _m(v, base) for v in values]


@pytest.mark.parametrize(
    ("months", "baseline"),
    [
        pytest.param([], "0.00", id="no months"),
        pytest.param(["100", "200", "300", "400"], "250.00", id="four months, the mean"),
        pytest.param(["100", "100", "100", "100", "1000"], "100.00", id="five drop the ends"),
        pytest.param(["5", "100.01", "100.02", "100.04", "900"], "100.02", id="five, a third of 300.07"),
        pytest.param(["-50", "100", "200"], "100.00", id="a negative month floors at zero"),
        pytest.param(["0.01", "0.02"], "0.02", id="half a cent rounds away from zero"),
        pytest.param(["100", None, "200"], None, id="a withheld month withholds the baseline"),
    ],
)
def test_the_expense_baseline(months: list[str | None], baseline: str | None) -> None:
    got = _baseline_expenses_in_base(_series(months), "EUR")
    assert got == (None if baseline is None else _m(baseline, "EUR"))


@pytest.mark.parametrize(
    ("months", "baseline"),
    [
        pytest.param([], "0.00", id="no months"),
        pytest.param(["0", "0", "900"], "300.00", id="median zero: the plain mean"),
        pytest.param(["0.5", "0.5", "5"], "0.50", id="median under one"),
        pytest.param(["2800", "3000", "3400"], "3066.67", id="all in the band, a third rounded once"),
        pytest.param(["600", "1000", "1400"], "1000.00", id="both edges are in"),
        pytest.param(["599.99", "1000", "1400.01"], "1000.00", id="a cent outside each edge"),
        pytest.param(["1000", "1100", "3000"], "1050.00", id="two of three"),
        pytest.param(["100", "950", "1000", "5000", "6000"], "975.00", id="two of five"),
        pytest.param(
            ["100", "200", "300", "1000", "1300", "5000", "6000"], "1000.00", id="two of seven: the median"
        ),
        pytest.param(["100", "1000", "1001", "5000"], "1000.50", id="the median of an even count, a mean"),
        pytest.param(["100", "1000", "1000.01", "5000"], "1000.01", id="two in its band"),
        pytest.param(["10", "20.01", "20.02", "90"], "20.02", id="half a cent rounds away from zero"),
        pytest.param(["-100", "3000", "3000"], "3000.00", id="a negative month floors at zero"),
        pytest.param(["3000", None, "3000"], None, id="a withheld month withholds the baseline"),
    ],
)
def test_the_income_baseline(months: list[str | None], baseline: str | None) -> None:
    got = _baseline_income_in_base(_series(months), "EUR")
    assert got == (None if baseline is None else _m(baseline, "EUR"))


def test_an_even_median_outside_its_own_band_is_rounded_once() -> None:
    """Four months, none within 60 % to 140 % of the median but the two middle ones, and those
    two only one of the two the rule asks for: the median itself, 0.015 rounded once."""
    assert _baseline_income_in_base(_series(["0.00", "0.01", "0.02", "9"]), "EUR") == _m("0.02", "EUR")


# ── Through the endpoint, in the base ───────────────────────────────────────────────────────────


@time_machine.travel("2026-06-10 12:00:00", tick=False)
async def test_the_forecast_through_the_endpoint_is_in_the_base(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """A ledger in euros, asked with EUR and with USD as the base: April and May whole (300.00 and
    600.00 spent), 120.00 so far in June, 20 of 30 days left. Each total is converted once, and the
    projection is built in the base from the converted totals."""
    db_session.add_all(
        [
            ExchangeRate(currency="USD", rate=0.8, quote="1.25", source="ecb"),
            Account(
                id="acc_fc_parity", iban="NL90ABNA0123456780", name="Checking", balance=5000.0,
                currency="EUR", is_active=True, is_manual=False,
            ),
        ]
    )
    for tid, day, amount, payee in (
        ("txn_fc_parity_april", date(2026, 4, 1), -300.0, "NL00EXTERN0000011"),
        ("txn_fc_parity_may", date(2026, 5, 31), -600.0, "NL00EXTERN0000012"),
        ("txn_fc_parity_june", date(2026, 6, 1), -120.0, "NL00EXTERN0000013"),
    ):
        db_session.add(
            Transaction(
                id=tid, account_id="acc_fc_parity", booking_date=day, value_date=day,
                amount=amount, currency="EUR", counterparty_iban=payee,
            )
        )
    await db_session.commit()

    response = await client.get("/api/v1/dashboard/forecast")
    assert response.status_code == 200, response.text
    data = response.json()

    assert data["actual_expenses"] == base_currency.of(120.0)
    assert data["current_net_worth"] == base_currency.of(5000.0)
    assert data["baseline_expenses"] == base_currency.of(450.0)
    # 120 + 450 × 20/30 = 420.00 in euros; in dollars 150.00 + 562.50 × 20/30 = 525.00.
    assert data["projected_expenses"] == base_currency.of(420.0)
    assert data["projected_net_worth"] == base_currency.of(4700.0)
    assert data["current_balance"] == base_currency.of(5000.0)
    assert data["projected_balance"] == base_currency.of(4700.0)
    assert data["remaining_days"] == 20
