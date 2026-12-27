"""A component nobody could measure must not be scored as a component that measured badly.

`fx.to_eur` yields NaN when a rate is missing. Every band in this module is a `>=` or a `<=`, and
every comparison against NaN is False — so a withheld figure fell past every band to the LOWEST
one and was returned with `available=True`. The score then averaged that fabricated 2.0 in.

The module already had the right instinct for `None` (an unmeasured savings goal leaves the
component and is counted under `unmeasured`); these tests extend it to the shape a withheld figure
actually arrives in.
"""
from __future__ import annotations

import math
from decimal import Decimal

from app.core.money import Money
from app.services.financial_health import compute_financial_health, from_unconverted


def _eur(text: str) -> Money:
    """A money input as the endpoint hands it over since #1849: `Money` in the base."""
    return Money(Decimal(text), "EUR")


#: A reader with history: three detected recurring charges and a net-worth delta that really does
#: span a period. Both facts are stated because withholding for want of DATA (this file) and
#: withholding for want of TIME (test_financial_health_early_days.py) are different rules, and a
#: base that quietly triggered the second would make every assertion here ambiguous.
_BASE = {
    "goals": [(True, 0.9)],
    "budget_usages": [50.0],
    "monthly_recurring": _eur("1000.00"),
    "recurring_count": 3,
    "net_worth_delta_pct": None,
    "net_worth": None,
    "observed_month_income": _eur("4000.00"),
    "nw_balances": [],
    "net_worth_delta_spans_time": True, "trend_spans_a_month": True,
}


def _component(result, key):
    return next(c for c in result.components if c.key == key)


def test_a_withheld_net_worth_trend_is_unavailable_not_the_worst_band() -> None:
    """`trend` is NaN when any balance in the series was withheld. It used to fall through all
    five bands to 2.0/25 with `available=True` — the grade dropped over a missing exchange rate.
    The NaN is read as withheld at the boundary since #1849 (`from_unconverted`)."""
    nan_point = from_unconverted(math.nan, "EUR")
    result = compute_financial_health(**{**_BASE, "nw_balances": [_eur("10000.00"), nan_point, _eur("12000.00")]})
    networth = _component(result, "networth")
    assert networth.available is False, "a trend that could not be computed is not a bad trend"
    assert networth.score == 0.0


def test_a_withheld_month_delta_is_unavailable_not_the_worst_band() -> None:
    result = compute_financial_health(**{**_BASE, "net_worth_delta_pct": math.nan})
    assert _component(result, "networth").available is False


def test_a_withheld_net_worth_does_not_reach_the_sign_branch() -> None:
    """`nan != 0` is True, so the bare guard let it in, and `nan > 0` is False, so it scored 2.0 —
    "you are in the red" for a figure that has no value."""
    result = compute_financial_health(**{**_BASE, "net_worth": from_unconverted(math.nan, "EUR")})
    assert _component(result, "networth").available is False


def test_a_withheld_budget_usage_is_not_counted_as_over_budget() -> None:
    """`nan <= 100` is False. One category whose spend has no rate used to drag the whole budget
    component down as if it had been overspent."""
    result = compute_financial_health(**{**_BASE, "budget_usages": [50.0, 60.0, math.nan]})
    budget = _component(result, "budget")
    assert budget.available is True, "the two measured budgets still score"
    assert budget.score == 25.0, "both measured budgets are within their ceiling"
    assert budget.detail["total"] == 2
    assert budget.detail["unmeasured"] == 1


def test_a_wholly_withheld_budget_set_leaves_the_component() -> None:
    result = compute_financial_health(**{**_BASE, "budget_usages": [math.nan, math.nan]})
    assert _component(result, "budget").available is False


def test_measured_figures_are_untouched() -> None:
    """The regression control: nothing above may change a score that had real numbers."""
    result = compute_financial_health(**{**_BASE, "nw_balances": [_eur("10000.00"), _eur("12000.00")]})
    networth = _component(result, "networth")
    assert networth.available is True
    assert networth.score == 25.0
