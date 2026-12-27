"""The month's forecast, condition by condition — issue #1789.

`test_forecast.py` holds what the forecast is for: the month projected from its history, the known
bills, a withheld month refused. A mutation run over it and `test_derivation_trace.py` left 83 of
363 mutants of `app/services/forecast.py` alive: the edges of the baselines' bands and trims, the
day a month counts as complete, each confidence factor's own number and name, and the trace's
fields. Each gets the figures that need it here.

Eight of the 83 change nothing the module returns, so no test here reads them:
  * `side="server"`, `result_precision=None` and `flags=[]` left out of the confidence trace: each
    is the field's own default in `DerivationTrace`;
  * in `build_forecast_in_base`, `if days_total else 0.0` as `if days_total or True`, and its `else 0.0` as
    `else 1.0`, on the remaining fraction and on the month's progress (four mutants): a calendar
    month has 28 to 31 days, so `days_total` is never zero and the `else` is never taken;
  * `if based_on else 0.0` as `if based_on or True` on the history's coverage: with no month
    behind it that computes `0 / max(1, baseline_months)`, which is the same 0.0.
"""
from __future__ import annotations

import math
from datetime import date, datetime
from decimal import Decimal

import pytest

from app.core.money import Money
from app.services.forecast import (
    ForecastConfidenceFactor,
    ForecastInBase,
    MonthlyCashflowInBase,
    _baseline_expenses_in_base,
    _confidence_level,
    _stability_score,
    build_confidence_traced,
    build_forecast_in_base,
)

_BASES = ("EUR", "USD")


def _m(amount: str, base: str) -> Money:
    return Money(Decimal(amount), base)


def _months(base: str, *months: tuple[int, int, str, str]) -> list[MonthlyCashflowInBase]:
    return [MonthlyCashflowInBase(y, m, _m(income, base), _m(spent, base)) for y, m, income, spent in months]


def _two_months(base: str) -> list[MonthlyCashflowInBase]:
    """Two complete months: income steady at 3,000, spending 1,800 and 2,200."""
    return _months(base, (2026, 4, "3000", "1800"), (2026, 5, "3000", "2200"))


def _forecast(
    base: str,
    *,
    reference: date,
    history: list[MonthlyCashflowInBase],
    current_income: str,
    current_expenses: str,
    current_net_worth: str,
    upcoming_fixed: str = "0",
    baseline_months: int = 3,
) -> ForecastInBase:
    return build_forecast_in_base(
        base=base,
        reference=reference,
        history=history,
        current_income=_m(current_income, base),
        current_expenses=_m(current_expenses, base),
        current_net_worth=_m(current_net_worth, base),
        upcoming_fixed=_m(upcoming_fixed, base),
        monthly_recurring=_m("0", base),
        baseline_months=baseline_months,
    )


def _scores(result: ForecastInBase) -> dict[str, float]:
    return {factor.key: factor.score for factor in result.confidence_factors}


@pytest.mark.parametrize("base", _BASES)
def test_every_figure_of_a_month_half_gone(base: str) -> None:
    """June has 30 days; on the 15th half of it is left. Two months of history, under the three the
    baseline asks for by default, give two thirds of the history's coverage."""
    result = _forecast(
        base,
        reference=date(2026, 6, 15),
        history=_two_months(base),
        current_income="1500",
        current_expenses="900",
        current_net_worth="10000",
    )

    assert result.based_on_months == 2
    assert result.baseline_income == _m("3000", base)
    assert result.baseline_expenses == _m("2000", base)
    assert result.actual_net == _m("600", base)
    assert result.projected_income == _m("3000", base)
    # 900 spent + 2,000 × 15/30 still to come.
    assert result.projected_expenses == _m("1900", base)
    assert result.projected_net == _m("1100", base)
    assert result.projected_net_worth == _m("10500", base)
    assert result.remaining_days == 15
    assert result.remaining_fraction == pytest.approx(0.5)

    # Each factor in its own name and weight, in this order.
    assert [(f.key, f.weight) for f in result.confidence_factors] == [
        ("history_coverage", 0.35),
        ("month_progress", 0.2),
        ("income_visibility", 0.2),
        ("expense_stability", 0.25),
    ]
    scores = _scores(result)
    assert scores["history_coverage"] == pytest.approx(2 / 3)
    assert scores["month_progress"] == pytest.approx(0.5)
    # 1,500 of the usual 3,000 is in.
    assert scores["income_visibility"] == pytest.approx(0.5)
    # Spending 2,000 ± 200: a variation of 0.1, an eighth of the 0.8 that scores nothing.
    assert scores["expense_stability"] == pytest.approx(0.875)
    assert result.confidence_score == pytest.approx(0.35 * 2 / 3 + 0.2 * 0.5 + 0.2 * 0.5 + 0.25 * 0.875)
    assert result.confidence_level == "medium"


def test_the_baseline_reads_three_months_unless_told_otherwise() -> None:
    history = _months("EUR", *((2026, m, "3000", "2000") for m in (1, 2, 3, 4, 5)))

    result = _forecast(
        "EUR",
        reference=date(2026, 6, 15), history=history,
        current_income="0", current_expenses="0", current_net_worth="0",
    )

    assert result.based_on_months == 3
    assert _scores(result)["history_coverage"] == pytest.approx(1.0)


def test_one_month_asked_for_and_found_is_full_coverage() -> None:
    result = _forecast(
        "EUR",
        reference=date(2026, 6, 15), history=_two_months("EUR"),
        current_income="0", current_expenses="0", current_net_worth="0", baseline_months=1,
    )

    assert result.based_on_months == 1
    assert _scores(result)["history_coverage"] == pytest.approx(1.0)


@pytest.mark.parametrize("base", _BASES)
def test_a_month_one_day_from_its_end_projects_no_discretionary_share(base: str) -> None:
    """The 29th of 30: no share of the discretionary baseline is projected (2,000 × 1/30 would be
    66.67), the bill still listed is (#2007), and the baselines are still read from the history."""
    result = _forecast(
        base,
        reference=date(2026, 6, 29),
        history=_two_months(base),
        current_income="3000",
        current_expenses="1800",
        current_net_worth="10000",
        upcoming_fixed="300",
    )

    assert result.projected_expenses == _m("2100", base)
    assert result.projected_income == _m("3000", base)
    assert result.baseline_income == _m("3000", base)
    assert result.baseline_expenses == _m("2000", base)
    assert result.remaining_days == 1


@pytest.mark.parametrize("base", _BASES)
def test_a_month_two_days_from_its_end_is_still_projected(base: str) -> None:
    result = _forecast(
        base,
        reference=date(2026, 6, 28),
        history=_two_months(base),
        current_income="3000",
        current_expenses="1800",
        current_net_worth="10000",
    )

    # 1,800 + 2,000 × 2/30: the part still to spend is one division, rounded once (#1849).
    assert result.projected_expenses == _m("1933.33", base)


def test_the_last_day_leaves_no_day() -> None:
    result = _forecast(
        "EUR",
        reference=date(2026, 6, 30), history=_two_months("EUR"),
        current_income="3000", current_expenses="1800", current_net_worth="10000",
    )

    assert result.remaining_days == 0
    assert result.remaining_fraction == pytest.approx(0.0)


@pytest.mark.parametrize("base", _BASES)
def test_no_history_has_a_baseline_of_nothing(base: str) -> None:
    result = _forecast(
        base,
        reference=date(2026, 6, 15), history=[],
        current_income="500", current_expenses="300", current_net_worth="1000",
    )

    assert result.baseline_income == _m("0", base)
    assert result.baseline_expenses == _m("0", base)


def test_an_income_above_the_usual_month_is_full_visibility_and_no_more() -> None:
    result = _forecast(
        "EUR",
        reference=date(2026, 6, 15), history=_two_months("EUR"),
        current_income="4000", current_expenses="900", current_net_worth="0",
    )

    assert _scores(result)["income_visibility"] == pytest.approx(1.0)


def test_a_small_usual_income_is_still_a_usual_income() -> None:
    """A baseline of 0.50 is above zero: the visibility is what came in against it, not the
    fallback for a month with no usual income."""
    history = _months("EUR", (2026, 4, "0.50", "1800"), (2026, 5, "0.50", "2200"))

    result = _forecast(
        "EUR",
        reference=date(2026, 6, 15), history=history,
        current_income="0.25", current_expenses="900", current_net_worth="0",
    )

    assert result.baseline_income == _m("0.50", "EUR")
    assert _scores(result)["income_visibility"] == pytest.approx(0.5)


@pytest.mark.parametrize(("current_income", "visibility"), [("0.50", 0.7), ("0", 0.5)])
def test_without_a_usual_income_any_income_this_month_scores_seven_tenths(
    current_income: str, visibility: float
) -> None:
    """No income in the history: something already in scores 0.7, nothing scores 0.5 — fifty cents
    is something."""
    history = _months("EUR", (2026, 4, "0", "1800"), (2026, 5, "0", "2200"))

    result = _forecast(
        "EUR",
        reference=date(2026, 6, 15), history=history,
        current_income=current_income, current_expenses="900", current_net_worth="0",
    )

    assert result.baseline_income == _m("0", "EUR")
    assert _scores(result)["income_visibility"] == pytest.approx(visibility)


def test_five_months_of_spending_drop_their_highest_and_lowest() -> None:
    months = [_m(amount, "EUR") for amount in ("100", "100", "100", "100", "1000")]
    assert _baseline_expenses_in_base(months, "EUR") == _m("100", "EUR")


# The income baseline's own cases (the median, its band, two of three and of five) are held in
# exact money by `test_forecast_parity.py`, `test_the_income_baseline`, since #1849.


@pytest.mark.parametrize(
    ("months", "score"),
    [
        pytest.param([], 0.0, id="no month"),
        pytest.param(["0", "0", "0"], 0.5, id="nothing spent"),
        pytest.param(["0.50", "0.50"], 1.0, id="fifty cents steady"),
        # 2,000 ± 1,000: a variation of 0.5 of the 0.8 that scores nothing.
        pytest.param(["1000", "3000"], 1.0 - 0.5 / 0.8, id="half the variation"),
        # A refund month floors at zero: 0 and 2,000 vary by 1.0, past the 0.8 that scores nothing.
        pytest.param(["-500", "2000"], 0.0, id="a negative month floors at zero"),
    ],
)
@pytest.mark.parametrize("base", _BASES)
def test_the_stability_of_a_spending_series(months: list[str], score: float, base: str) -> None:
    assert _stability_score([_m(month, base) for month in months]) == pytest.approx(score)


@pytest.mark.parametrize("months", [["1800"], ["1800", None, "2200"]], ids=["one month", "a withheld month"])
def test_a_series_with_one_month_or_a_hole_has_no_stability(months: list[str | None]) -> None:
    series = [None if month is None else _m(month, "EUR") for month in months]
    assert math.isnan(_stability_score(series))


@pytest.mark.parametrize(
    ("score", "level"),
    [(0.75, "high"), (0.7499, "medium"), (0.5, "medium"), (0.45, "medium"), (0.4499, "low")],
)
def test_the_confidence_levels_start_at_their_own_score(score: float, level: str) -> None:
    assert _confidence_level(score) == level


def test_the_confidence_trace_states_its_unit_formula_and_clamp() -> None:
    factors = [
        ForecastConfidenceFactor(key="history_coverage", score=0.8, weight=0.35),
        ForecastConfidenceFactor(key="income_visibility", score=0.5, weight=0.65),
    ]

    trace = build_confidence_traced(factors, 0.605, datetime(2026, 6, 19, 9, 30))

    assert trace.unit == "score"
    assert trace.formula == "Σ (factor score × weight), clamped to [0, 1]"
    assert trace.side == "server"
    assert trace.min_result == pytest.approx(0.0)
    assert trace.max_result == pytest.approx(1.0)
    assert trace.flags == []
    assert [(i.name, i.label, i.unit) for i in trace.inputs] == [
        ("history_coverage", "History coverage", "score"),
        ("income_visibility", "Income visibility", "score"),
    ]
