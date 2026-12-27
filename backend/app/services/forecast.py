"""
Monthly forecast / outlook (read-only analysis).

Projects the outcome of the **current calendar month** based on:

  * the income/expenses already booked this month;
  * a historical monthly average (the most recent complete months).

Expenses are extrapolated linearly over the remaining part of the month using a
robust historical baseline; income (often a single salary) is estimated
conservatively as ``max(already received, regular baseline)`` so that
incidental spikes (such as holiday allowance) carry less weight.

Purely derived — no write actions, no extra table. The pure function
:func:`build_forecast_in_base` operates on supplied series so it can be tested
independently of the DB; the endpoint supplies the actuals + history.

EXACT, IN THE INSTALLATION'S BASE (#1849, ADR-0045): every amount is `Money` of the base, `None`
where withheld. Adding and subtracting never round; a baseline and the part of the discretionary
baseline the days left still spend (one division) are each rounded once; the paydays still due are
the payment times their count. The remaining fraction and the confidence stay floats (decision 7).
"""
from __future__ import annotations

import calendar
import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from fractions import Fraction
from statistics import pstdev

from app.core.money import (
    CurrencyMismatchError,
    Money,
    divide,
    from_minor,
    to_minor,
)
from app.schemas.figure_trace import OP_WEIGHTED_SUM, DerivationInput, DerivationTrace
from app.schemas.money import Ratio
from app.services.money_nan import clamp_money
from app.services.recurring_income import RecurringIncomeGroup, paydays_until

CONFIDENCE_FIGURE_ID = "forecast.confidence_score"
CONFIDENCE_SPEC_VERSION = "confidence.v2"


@dataclass(frozen=True)
class MonthlyCashflowInBase:
    """One complete historical month, exactly, in the base (#1849): income and expenses, both
    positive, ``None`` where withheld."""

    year: int
    month: int
    income: Money | None
    expenses: Money | None


@dataclass(frozen=True)
class ForecastConfidenceFactor:
    """One weighted component contributing to forecast confidence."""

    key: str
    score: float
    weight: float


@dataclass(frozen=True)
class ForecastInBase:
    """The month's forecast, exactly, in ``base`` (#1849): every amount `Money` of the base,
    ``None`` where it is withheld. The days, the remaining fraction and the confidence are not
    amounts and stay what they were."""

    base: str
    month: str
    days_total: int
    days_elapsed: int
    actual_income: Money | None
    actual_expenses: Money | None
    actual_net: Money | None
    baseline_income: Money | None
    baseline_expenses: Money | None
    based_on_months: int
    projected_income: Money | None
    projected_expenses: Money | None
    projected_net: Money | None
    current_net_worth: Money | None
    projected_net_worth: Money | None
    remaining_days: int
    remaining_fraction: float
    expected_income_remaining: Money | None
    expected_expenses_remaining: Money | None
    expected_net_remaining: Money | None
    confidence_score: float
    confidence_level: str
    confidence_factors: list[ForecastConfidenceFactor]


def _floored(value: Money) -> Money:
    """``value``, or zero of its currency when it is below zero: its minor units floored at zero."""
    return from_minor(max(to_minor(value), 0), value.currency)


def _mean_in_base(values: Sequence[Money]) -> Money:
    """The mean of ``values`` (amounts of the base, at least one), divided once and rounded once.

    An empty series is its caller's: each baseline answers it with the zero of its base first."""
    total = sum(values[1:], values[0])
    return divide(total, len(values))


def _measured_months(values: Sequence[Money | None]) -> list[Money] | None:
    """The months floored at zero and ordered, or ``None`` when one of them is withheld.

    A SERIES WITH A HOLE IN IT HAS NO BASELINE. A withheld month counted as a month in which nothing
    was spent would lower the burn, so the buffer would read as lasting LONGER than it does; and the
    trim could cut the hole out and hand back the mean of the months that survived."""
    if any(value is None for value in values):
        return None
    return sorted((_floored(value) for value in values if value is not None), key=to_minor)


def _baseline_expenses_in_base(values: Sequence[Money | None], base: str) -> Money | None:
    """The expense baseline, exactly (#1849): the mean of the months, the highest and the lowest
    left out from five months on, rounded once. ``None`` when a month is withheld."""
    ordered = _measured_months(values)
    if ordered is None:
        return None
    if not ordered:
        return from_minor(0, base)
    if len(ordered) >= 5:
        ordered = ordered[1:-1]
    return _mean_in_base(ordered)


def _baseline_income_in_base(values: Sequence[Money | None], base: str) -> Money | None:
    """Estimate regular monthly income while suppressing incidental spikes, exactly (#1849): the
    band around the median is compared in exact fractions of a minor unit, so a month on an edge is
    in, and what comes out is rounded once. Withheld months refuse the series, for the same reason
    as the expense baseline: the in-band filter is a second place one could silently drop out."""
    ordered = _measured_months(values)
    if ordered is None:
        return None
    if not ordered:
        return from_minor(0, base)
    minor = [to_minor(value) for value in ordered]
    middle = len(minor) // 2
    med = Fraction(minor[middle]) if len(minor) % 2 else Fraction(minor[middle - 1] + minor[middle], 2)
    if med <= 0:
        return _mean_in_base(ordered)

    band_low = med * Fraction(3, 5)
    band_high = med * Fraction(7, 5)
    regular_band = [value for value in ordered if band_low <= to_minor(value) <= band_high]

    # Require enough in-band months; otherwise fall back to the median itself.
    if len(regular_band) >= max(2, len(ordered) // 2):
        return _mean_in_base(regular_band)
    return divide(from_minor(med.numerator, base), med.denominator)


def _clamp_ratio(value: Ratio) -> Ratio:
    """A withheld input stays withheld: `min(1.0, nan)` is `1.0`, so the bare form absorbed to the
    MAXIMUM and scored an income nobody could measure as perfect visibility."""
    return clamp_money(value, 0.0, 1.0)


def _stability_score(values: Sequence[Money | None]) -> float:
    """Estimate how stable a monthly series is (1=stable, 0=volatile), from the months' exact amounts.

    A withheld month refuses the score rather than being counted as a calm one."""
    if not values:
        return 0.0
    if any(value is None for value in values):
        return math.nan
    # ONE MONTH HAS NO SPREAD, SO IT HAS NO STABILITY (#763, confidence.v2). This returned 0.6 — a
    # guess, scored as if it were a measurement, a quarter of the confidence resting on it. Measured
    # on a ledger whose first full month had just closed: 33% "confidence" from four factors, one of
    # them this constant. It needs two months, the same two rounds the busiest day waits for (#762),
    # and until then the confidence it feeds is not stated at all.
    if len(values) == 1:
        return math.nan

    cleaned = [Fraction(_floored(value).amount) for value in values if value is not None]
    avg = sum(cleaned) / len(cleaned)
    if avg <= 0:
        return 0.5

    # Normalize coefficient of variation onto [0,1]; CV >= 0.8 is treated as low stability.
    variation = pstdev(cleaned) / avg
    return _clamp_ratio(1.0 - (variation / 0.8))


def _confidence_level(score: float) -> str:
    # No level for a score that was not measured: `nan >= 0.75` is False all the way down, which
    # read as "low" — a verdict about a figure nobody computed.
    if not math.isfinite(score):
        return "unmeasured"
    if score >= 0.75:
        return "high"
    if score >= 0.45:
        return "medium"
    return "low"


def build_confidence_traced(
    factors: list[ForecastConfidenceFactor],
    confidence_score: float,
    computed_at: datetime,
) -> DerivationTrace:
    """Weighted-sum derivation for the forecast confidence score (0–1).

    ``confidence = clamp01(Σ factor.score × factor.weight)``. The weights sum to 1 and each score
    is in [0, 1], so the sum is already in [0, 1] and the clamp is inert;
    :meth:`DerivationTrace.recomputes` confirms ``Σ (score × weight) == confidence_score``. Not a
    money figure — dimensionless scores — but it feeds the forecast headline and warrants the same
    auditability. No FX and no rounding on the emitted score (the client rounds to a percentage for
    display).
    """
    return DerivationTrace(
        figure_id=CONFIDENCE_FIGURE_ID,
        result=confidence_score,
        unit="score",
        operation=OP_WEIGHTED_SUM,
        formula="Σ (factor score × weight), clamped to [0, 1]",
        computed_at=computed_at,
        spec_version=CONFIDENCE_SPEC_VERSION,
        side="server",
        result_precision=None,
        min_result=0.0,
        max_result=1.0,
        inputs=[
            DerivationInput(
                name=factor.key,
                label=factor.key.replace("_", " ").capitalize(),
                value=factor.score,
                unit="score",
                weight=factor.weight,
            )
            for factor in factors
        ],
        flags=[],
    )


def _plus(left: Money | None, right: Money | None) -> Money | None:
    return None if left is None or right is None else left + right


def _minus(left: Money | None, right: Money | None) -> Money | None:
    return None if left is None or right is None else left - right


def _at_least_zero(value: Money | None) -> Money | None:
    """``value`` floored at zero; a withheld one stays withheld (``floor_money``'s rule)."""
    return None if value is None else _floored(value)


def _larger(left: Money | None, right: Money | None) -> Money | None:
    """The larger of two amounts, unless either is withheld (``money_max``'s rule): ``right``, raised
    by however much ``left`` is above it. The difference refuses two currencies."""
    if left is None or right is None:
        return None
    return right + _floored(left - right)


def _in_base(figures: Sequence[Money | None], base: str) -> None:
    """Refuse an amount that is not in ``base``: it would have to be converted first."""
    for figure in figures:
        if figure is not None and figure.currency != base:
            raise CurrencyMismatchError(f"the forecast is in {base}, not {figure.currency}")


def build_forecast_in_base(
    *,
    base: str,
    reference: date,
    history: Sequence[MonthlyCashflowInBase],
    current_income: Money | None,
    current_expenses: Money | None,
    current_net_worth: Money | None,
    upcoming_fixed: Money | None,
    monthly_recurring: Money | None,
    baseline_months: int = 3,
    income_rhythms: Sequence[RecurringIncomeGroup] = (),
) -> ForecastInBase:
    """Compute the monthly forecast for the month of ``reference``, exactly, in ``base`` (#1849):
    every amount `Money` of ``base``, ``None`` where withheld, another currency refused.

    ``history`` contains the completed months before the current one; only the
    most recent ``baseline_months`` are used for the average.

    ``upcoming_fixed`` is the total of known recurring bills still due before month-end
    (e.g. a mortgage on the 28th) and ``monthly_recurring`` the full monthly recurring
    total. When provided, remaining expenses = those specific upcoming bills + the
    discretionary baseline pro-rated for the days left, instead of smearing the whole
    baseline linearly (which understates a month whose big fixed costs fall at month-end).
    Zero for both is the pure-linear behaviour; the pro-rated part is one division, rounded once.

    ``income_rhythms`` are the recurring credits the month's income is read from (#1863). Only a
    pay that comes more than once a month adds to it: each of its paydays still to come before
    month-end (``recurring_income.paydays_until``), so a month that holds three paydays of a pay
    every two weeks expects the third, where the usual month holds two. Income is then at least
    what is in plus those paydays (the exact payment times their count), and at least the baseline.
    """
    _in_base(
        [current_income, current_expenses, current_net_worth, upcoming_fixed, monthly_recurring]
        + [figure for m in history for figure in (m.income, m.expenses)],
        base,
    )
    zero = from_minor(0, base)
    days_total = calendar.monthrange(reference.year, reference.month)[1]
    days_elapsed = min(reference.day, days_total)
    remaining_days = max(0, days_total - days_elapsed)

    # B6: with one day left or none, no discretionary share is projected, and nothing else is
    # dropped (#2007): a bill or a pay due on the month's last day stays in it.
    near_complete = days_elapsed >= days_total - 1

    recent = sorted(history, key=lambda m: (m.year, m.month))[-baseline_months:]
    based_on = len(recent)

    # Floored, NOT dropped: a withheld month stays withheld HERE, before the baselines below ever
    # see it, so their own refusal has something to detect.
    recent_income = [_at_least_zero(m.income) for m in recent]
    recent_expenses = [_at_least_zero(m.expenses) for m in recent]

    # THE PAYDAYS STILL TO COME of a pay that comes more than once a month (#1863). Paid every two
    # weeks, two months a year hold three paydays; the baseline, the usual month, holds two and the
    # projection stopped there. A payday whose amount is withheld withholds the sum; a rhythm with
    # no payday left this month adds nothing, withheld or not.
    month_end = date(reference.year, reference.month, days_total)
    income_still_due: Money | None = zero
    for rhythm in income_rhythms:
        paydays = len(paydays_until(rhythm, today=reference, until=month_end))
        if paydays:
            payment = None if rhythm.figures is None else rhythm.figures.average
            income_still_due = _plus(
                income_still_due, None if payment is None else (payment * paydays).round()
            )

    baseline_income = _baseline_income_in_base(recent_income, base)
    baseline_expenses = _baseline_expenses_in_base(recent_expenses, base)
    if based_on:
        projected_income = _larger(_plus(current_income, income_still_due), baseline_income)
        discretionary = _at_least_zero(_minus(baseline_expenses, monthly_recurring))
        still_to_spend = (
            zero if near_complete
            else None if discretionary is None
            else divide(discretionary * remaining_days, days_total)
        )
        projected_expenses = _plus(_plus(current_expenses, upcoming_fixed), still_to_spend)
    else:
        projected_income = _plus(current_income, income_still_due)
        projected_expenses = _plus(current_expenses, upcoming_fixed)

    projected_income = _larger(projected_income, current_income)
    projected_expenses = _larger(projected_expenses, current_expenses)

    projected_net = _minus(projected_income, projected_expenses)
    projected_net_worth = _plus(
        current_net_worth,
        _minus(_minus(projected_income, current_income), _minus(projected_expenses, current_expenses)),
    )

    remaining_fraction = (remaining_days / days_total) if days_total else 0.0

    # A withheld projection does not mean "nothing more will be earned or spent this month",
    # which is what `max(0.0, nan)` said — and it made the projected month-end balance equal the
    # current one and present it as a projection.
    expected_income_remaining = _at_least_zero(_minus(projected_income, current_income))
    expected_expenses_remaining = _at_least_zero(_minus(projected_expenses, current_expenses))
    expected_net_remaining = _minus(expected_income_remaining, expected_expenses_remaining)

    history_factor = _clamp_ratio(based_on / max(1, baseline_months)) if based_on else 0.0
    progress_factor = _clamp_ratio(days_elapsed / days_total) if days_total else 0.0
    # A WITHHELD BASELINE IS NOT A LOW BASELINE. The float guard `nan > 0.0` was False and sent an
    # unmeasurable income down to the fabricated 0.7/0.5 below, which raised the confidence of a
    # forecast built on a figure nobody could compute; a withheld input scores nothing at all.
    if baseline_income is None or current_income is None:
        income_visibility_factor = math.nan
    elif baseline_income.amount > 0:
        # A ratio, not an amount: divided exactly, handed on as a float.
        visible_ratio = Fraction(current_income.amount) / Fraction(baseline_income.amount)
        income_visibility_factor = _clamp_ratio(float(visible_ratio))
    else:
        income_visibility_factor = 0.7 if current_income.amount > 0 else 0.5
    expense_stability_factor = _stability_score(recent_expenses)

    confidence_factors = [
        ForecastConfidenceFactor(key="history_coverage", score=history_factor, weight=0.35),
        ForecastConfidenceFactor(key="month_progress", score=progress_factor, weight=0.2),
        ForecastConfidenceFactor(key="income_visibility", score=income_visibility_factor, weight=0.2),
        ForecastConfidenceFactor(key="expense_stability", score=expense_stability_factor, weight=0.25),
    ]
    confidence_score = _clamp_ratio(
        sum(component.score * component.weight for component in confidence_factors)
    )
    confidence_level = _confidence_level(confidence_score)

    return ForecastInBase(
        base=base,
        month=f"{reference.year:04d}-{reference.month:02d}",
        days_total=days_total,
        days_elapsed=days_elapsed,
        actual_income=current_income,
        actual_expenses=current_expenses,
        actual_net=_minus(current_income, current_expenses),
        baseline_income=baseline_income,
        baseline_expenses=baseline_expenses,
        based_on_months=based_on,
        projected_income=projected_income,
        projected_expenses=projected_expenses,
        projected_net=projected_net,
        current_net_worth=current_net_worth,
        projected_net_worth=projected_net_worth,
        remaining_days=remaining_days,
        remaining_fraction=remaining_fraction,
        expected_income_remaining=expected_income_remaining,
        expected_expenses_remaining=expected_expenses_remaining,
        expected_net_remaining=expected_net_remaining,
        confidence_score=confidence_score,
        confidence_level=confidence_level,
        confidence_factors=confidence_factors,
    )
