"""Tests for the monthly forecast (F3), in exact money with EUR and with USD as the base (#1849)."""
from __future__ import annotations

import math
from datetime import date
from decimal import Decimal

import pytest

from app.core.money import Money
from app.services.forecast import ForecastInBase, MonthlyCashflowInBase, build_forecast_in_base

_BASES = ("EUR", "USD")


def _m(amount: str, base: str) -> Money:
    return Money(Decimal(amount), base)


def _hist(base: str, months: list[tuple[int, int, str | None, str | None]]) -> list[MonthlyCashflowInBase]:
    """Months of income and spending; None is a month withheld (a currency with no rate)."""
    return [
        MonthlyCashflowInBase(y, m, None if inc is None else _m(inc, base), None if exp is None else _m(exp, base))
        for (y, m, inc, exp) in months
    ]


def _forecast(
    base: str,
    *,
    reference: date,
    history: list[MonthlyCashflowInBase],
    current_income: str,
    current_expenses: str,
    current_net_worth: str,
    baseline_months: int = 3,
    upcoming_fixed: str = "0",
    monthly_recurring: str = "0",
) -> ForecastInBase:
    return build_forecast_in_base(
        base=base,
        reference=reference,
        history=history,
        current_income=_m(current_income, base),
        current_expenses=_m(current_expenses, base),
        current_net_worth=_m(current_net_worth, base),
        upcoming_fixed=_m(upcoming_fixed, base),
        monthly_recurring=_m(monthly_recurring, base),
        baseline_months=baseline_months,
    )


@pytest.mark.parametrize("base", _BASES)
def test_projects_remaining_expenses_from_baseline(base: str) -> None:
    # The 15th of a 30-day month → 50% elapsed.
    history = _hist(
        base,
        [
            (2026, 3, "3000", "2000"),
            (2026, 4, "3000", "2000"),
            (2026, 5, "3000", "2000"),
        ],
    )
    result = _forecast(
        base,
        reference=date(2026, 6, 15),
        history=history,
        current_income="3000",
        current_expenses="1000",
        current_net_worth="10000",
    )

    assert result.days_total == 30
    assert result.days_elapsed == 15
    assert result.based_on_months == 3
    assert result.baseline_expenses == _m("2000", base)
    # 1000 already + 50% × 2000 baseline = 2000 expected.
    assert result.projected_expenses == _m("2000", base)
    # Income already in (salary) ≥ the average → stays 3000.
    assert result.projected_income == _m("3000", base)
    assert result.projected_net == _m("1000", base)
    # Net worth + the balance change still to come (0 income − 1000 expenses).
    assert result.projected_net_worth == _m("9000", base)
    assert result.remaining_days == 15
    assert round(result.remaining_fraction, 2) == 0.5
    assert result.expected_income_remaining == _m("0", base)
    assert result.expected_expenses_remaining == _m("1000", base)
    assert result.expected_net_remaining == _m("-1000", base)
    assert result.confidence_level == "high"
    assert len(result.confidence_factors) == 4


@pytest.mark.parametrize("base", _BASES)
def test_income_uses_baseline_when_salary_not_yet_received(base: str) -> None:
    history = _hist(
        base,
        [
            (2026, 4, "2800", "1500"),
            (2026, 5, "3200", "1500"),
        ],
    )
    result = _forecast(
        base,
        reference=date(2026, 6, 10),
        history=history,
        current_income="0",
        current_expenses="400",
        current_net_worth="5000",
        baseline_months=2,
    )
    # max(actual 0, average 3000) = 3000.
    assert result.projected_income == _m("3000", base)


@pytest.mark.parametrize("base", _BASES)
def test_income_baseline_ignores_incidental_bonus_spike(base: str) -> None:
    history = _hist(
        base,
        [
            (2026, 3, "3000", "1600"),
            (2026, 4, "3000", "1600"),
            (2026, 5, "6200", "1700"),  # a holiday allowance: an incidental spike
        ],
    )
    result = _forecast(
        base,
        reference=date(2026, 6, 10),
        history=history,
        current_income="0",
        current_expenses="500",
        current_net_worth="4000",
        baseline_months=3,
    )

    # The forecast should approach the regular monthly income, not the bonus peak.
    assert result.baseline_income == _m("3000", base)
    assert result.projected_income == _m("3000", base)


@pytest.mark.parametrize("base", _BASES)
def test_no_history_falls_back_to_actuals(base: str) -> None:
    result = _forecast(
        base,
        reference=date(2026, 6, 10),
        history=[],
        current_income="500",
        current_expenses="300",
        current_net_worth="1000",
    )
    assert result.based_on_months == 0
    assert result.projected_income == _m("500", base)
    assert result.projected_expenses == _m("300", base)
    assert result.projected_net == _m("200", base)
    assert result.projected_net_worth == _m("1000", base)
    assert result.confidence_level == "low"
    assert 0.0 <= result.confidence_score <= 1.0


@pytest.mark.parametrize("base", _BASES)
def test_last_day_of_month_no_extrapolation(base: str) -> None:
    history = _hist(base, [(2026, 5, "3000", "2000")])
    result = _forecast(
        base,
        reference=date(2026, 6, 30),
        history=history,
        current_income="3000",
        current_expenses="1800",
        current_net_worth="10000",
    )
    # No days left → projection == actuals.
    assert result.projected_expenses == _m("1800", base)
    assert result.projected_income == _m("3000", base)


@pytest.mark.parametrize("base", _BASES)
def test_uses_only_most_recent_baseline_months(base: str) -> None:
    history = _hist(
        base,
        [
            (2026, 1, "0", "5000"),  # an outlier, must fall outside the window
            (2026, 3, "3000", "2000"),
            (2026, 4, "3000", "2000"),
            (2026, 5, "3000", "2000"),
        ],
    )
    result = _forecast(
        base,
        reference=date(2026, 6, 15),
        history=history,
        current_income="0",
        current_expenses="0",
        current_net_worth="0",
        baseline_months=3,
    )
    assert result.based_on_months == 3
    assert result.baseline_expenses == _m("2000", base)


def test_confidence_drops_for_volatile_expense_history() -> None:
    stable = _forecast(
        "EUR",
        reference=date(2026, 6, 12),
        history=_hist(
            "EUR",
            [
                (2026, 3, "3000", "1800"),
                (2026, 4, "3000", "1800"),
                (2026, 5, "3000", "1800"),
            ],
        ),
        current_income="1200",
        current_expenses="800",
        current_net_worth="5000",
    )
    volatile = _forecast(
        "EUR",
        reference=date(2026, 6, 12),
        history=_hist(
            "EUR",
            [
                (2026, 3, "3000", "900"),
                (2026, 4, "3000", "3100"),
                (2026, 5, "3000", "500"),
            ],
        ),
        current_income="1200",
        current_expenses="800",
        current_net_worth="5000",
    )

    assert volatile.confidence_score < stable.confidence_score


@pytest.mark.parametrize("base", _BASES)
def test_forecast_counts_known_upcoming_fixed_bills(base: str) -> None:
    """Remaining expenses should add the KNOWN recurring bills still due this month (e.g. a
    mortgage on the 28th) rather than only smearing the baseline — otherwise a month whose
    big fixed costs fall at month-end is badly understated."""
    history = _hist(base, [(2026, m, "10000", "9000") for m in (2, 3, 4, 5)])
    ref = date(2026, 6, 22)  # 8 of 30 days left

    linear = _forecast(
        base,
        reference=ref, history=history, current_income="300",
        current_expenses="2000", current_net_worth="0",
    )
    with_bills = _forecast(
        base,
        reference=ref, history=history, current_income="300",
        current_expenses="2000", current_net_worth="0",
        upcoming_fixed="1500", monthly_recurring="3000",
    )
    # By hand: the baseline is 9,000 a month, of which 3,000 recur. The €1,500 of them still due is
    # counted once, as itself, and the 6,000 that do not recur are smeared over the 8 days left:
    # 2,000 spent + 1,500 due + 6,000 × 8/30 = 5,100. Counting the bills twice — the recurring
    # 3,000 left inside the smear beside the 1,500 due — gives 5,900 and still passed the two
    # inequalities this test held before (#1726).
    assert with_bills.projected_expenses == _m("5100", base)
    # Defaults preserve the old behaviour exactly: 2,000 + 9,000 × 8/30 = 4,400.
    assert linear.projected_expenses == _m("4400", base)


@pytest.mark.parametrize("base", _BASES)
def test_a_withheld_month_does_not_lower_the_expense_baseline(base: str) -> None:
    """THE LEAK THIS TEST EXISTS FOR, and it ran in the reader's favour in the worst direction.

    `fx.to_eur` yields NaN for a month holding a currency with no rate. The baseline used
    `max(0.0, value)`, and `max(0.0, nan)` is `0.0` — so an unconvertible month entered the
    baseline as A MONTH IN WHICH NOTHING WAS SPENT. That dragged the burn down, and because the
    runway is buffer ÷ burn, the card reported the buffer as lasting LONGER than it does, on
    precisely the data least worth trusting.

    Propagating the NaN is not enough on its own: the trimmed mean drops the first and last entry
    of the sorted series, and `sorted` does not order NaN, so the hole can be trimmed away and
    leave a finite, confident average. The series is refused whole instead."""
    history = _hist(
        base,
        [
            (2026, 1, "3000", "2000"),
            (2026, 2, "3000", "2000"),
            (2026, 3, "3000", None),  # a month with an unconvertible currency
            (2026, 4, "3000", "2000"),
            (2026, 5, "3000", "2000"),
        ],
    )
    result = _forecast(
        base,
        reference=date(2026, 6, 15),
        history=history,
        current_income="3000",
        current_expenses="1000",
        current_net_worth="10000",
    )
    assert result.projected_expenses is None, (
        "an unconvertible month must not be counted as a month of zero spending"
    )
    assert result.projected_net is None
    assert result.expected_expenses_remaining is None, (
        "`max(0.0, nan)` said 'nothing more will be spent this month'"
    )


def test_a_withheld_month_does_not_score_as_perfect_income_visibility() -> None:
    """`_clamp01` absorbed to the MAXIMUM: `min(1.0, nan)` is `1.0`. And the guard in front of it,
    `baseline_income > 0.0`, is False for NaN, so a withheld baseline fell through to a fabricated
    0.7. Either way an income nobody could measure raised the forecast's confidence."""
    history = _hist("EUR", [(2026, m, None, "2000") for m in (1, 2, 3, 4, 5)])
    result = _forecast(
        "EUR",
        reference=date(2026, 6, 15),
        history=history,
        current_income="3000",
        current_expenses="1000",
        current_net_worth="10000",
    )
    assert math.isnan(result.confidence_score), (
        "a confidence built on an unmeasurable income is not a measurement"
    )


def test_one_observed_month_states_no_confidence() -> None:
    """#763, confidence.v2: one month has no spread, so steadiness cannot be judged and the score it
    feeds is not stated — it was 0.6 by decree, a quarter of the confidence resting on a constant.
    Two months are the first that can say anything, and then the score is a number again."""
    one = _forecast(
        "EUR",
        reference=date(2026, 6, 12),
        history=_hist("EUR", [(2026, 5, "3000", "1800")]),
        current_income="0",
        current_expenses="600",
        current_net_worth="10000",
    )
    assert math.isnan(one.confidence_score)
    assert one.confidence_level == "unmeasured"
    assert one.based_on_months == 1  # the projection itself still stands on its one month

    two = _forecast(
        "EUR",
        reference=date(2026, 6, 12),
        history=_hist("EUR", [(2026, 4, "3000", "1800"), (2026, 5, "3000", "1900")]),
        current_income="0",
        current_expenses="600",
        current_net_worth="10000",
    )
    assert math.isfinite(two.confidence_score)
    assert two.confidence_level in {"low", "medium", "high"}
