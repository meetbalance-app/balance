"""Day one must not be graded — the two refusals that separate "nothing yet" from "nothing wrong".

MEASURED, NOT IMAGINED (30 August 2026, fresh instance on an empty migrated database). With no
transactions at all the endpoint answered **grade F**; with one account and six transactions over
three days it answered **grade A, 87 of 100**. The same reader, two days apart, at both ends of
the scale, and neither figure was a reading of their finances:

* `fixed_costs` scored 25/25 because no recurring charge had been detected yet — detection needs
  the same charge three times — so the ratio came out 0.00 and 0.00 <= 0.30 is the top band;
* `networth` scored 15/25 from a "change this month" of exactly 0.0, computed between the single
  net-worth snapshot and itself (`net_worth_delta_since` equalled `net_worth_as_of`);
* the two components that could not measure anything handed their 50 points to those two.

`test_financial_health_withheld.py` covers withholding for want of a RATE. This file covers
withholding for want of TIME, which is the failure a new reader meets on their first day.
"""
from __future__ import annotations

from decimal import Decimal

from app.core.money import Money
from app.services import financial_health


def _eur(text: str) -> Money:
    """A money input as the endpoint hands it over since #1849: `Money` in the base."""
    return Money(Decimal(text), "EUR")


#: The measured fresh-install shape: one account, a handful of days, nothing set up yet.
_DAY_ONE = {
    "goals": [],
    "budget_usages": [15.6, 25.5],  # the seeded ceilings, trivially unspent on day three
    "monthly_recurring": _eur("0.00"),
    "recurring_count": 0,
    "net_worth_delta_pct": 0.0,
    "net_worth": _eur("2418.10"),
    "observed_month_income": _eur("75.00"),
    "nw_balances": [_eur("2418.10")],  # one snapshot — no trend to read
    "net_worth_delta_spans_time": False, "trend_spans_a_month": False,
}


def _component(result, key):
    return next(c for c in result.components if c.key == key)


def test_no_recurring_charge_detected_is_not_a_perfect_fixed_cost_ratio() -> None:
    result = financial_health.compute_financial_health(**_DAY_ONE)
    fixed = _component(result, "fixed_costs")
    assert fixed.available is False, "an undetected fixed cost is not a fixed cost of zero"
    assert fixed.score == 0.0
    assert fixed.measured is None


def test_a_recurring_total_of_zero_still_scores_when_charges_were_actually_found() -> None:
    """The refusal is about the COUNT, not the amount — otherwise it would fire on a real reader
    whose detected charges happen to convert to nothing, and quietly withhold a measured part."""
    result = financial_health.compute_financial_health(
        **{**_DAY_ONE, "recurring_count": 2, "monthly_recurring": _eur("0.00")}
    )
    fixed = _component(result, "fixed_costs")
    assert fixed.available is True
    assert fixed.score == 25.0


def test_a_delta_between_one_snapshot_and_itself_is_not_net_worth_growth() -> None:
    result = financial_health.compute_financial_health(**_DAY_ONE)
    networth = _component(result, "networth")
    # It falls through to the SIGN branch — the reader's net worth really is positive — rather
    # than scoring the 0.0% "change" that spans no time at all.
    assert networth.detail["branch"] == "sign"
    assert networth.score == 15.0


def test_the_same_delta_scores_normally_once_it_spans_a_period() -> None:
    result = financial_health.compute_financial_health(
        **{**_DAY_ONE, "net_worth_delta_spans_time": True, "trend_spans_a_month": False, "net_worth_delta_pct": 6.0}
    )
    networth = _component(result, "networth")
    assert networth.detail["branch"] == "delta_pct_month"
    assert networth.score == 25.0


def test_day_one_publishes_no_score_and_no_grade() -> None:
    """The whole point, in one assertion: the fresh install that answered A now answers nothing."""
    result = financial_health.compute_financial_health(**_DAY_ONE)
    available = [c.key for c in result.components if c.available]
    assert set(available) == {"budget", "networth"}
    assert len(available) < financial_health.MIN_AVAILABLE_COMPONENTS
    assert result.total is None
    assert result.grade is None


def test_the_empty_install_answers_nothing_rather_than_f() -> None:
    """The other end of the same defect. Nothing measurable used to rescale to 0, and 0 is grade
    F — the worst possible reading of someone's finances, handed to them before they had any."""
    result = financial_health.compute_financial_health(
        goals=[], budget_usages=[], monthly_recurring=_eur("0.00"), recurring_count=0,
        observed_month_income=_eur("0.00"), net_worth_delta_pct=None, net_worth=None, nw_balances=[],
        net_worth_delta_spans_time=False, trend_spans_a_month=False,
    )
    assert all(not c.available for c in result.components)
    assert result.total is None
    assert result.grade is None


def test_the_withheld_trace_says_why_rather_than_carrying_a_number() -> None:
    from datetime import datetime

    result = financial_health.compute_financial_health(**_DAY_ONE)
    trace = financial_health.build_health_traced(result, datetime(2026, 8, 30, 7, 30, 0))
    assert trace.result is None
    assert "withheld" in trace.formula
    assert str(financial_health.MIN_AVAILABLE_COMPONENTS) in trace.formula


def test_two_snapshots_a_day_apart_are_not_a_trend() -> None:
    """#763, financial_health.v2. On day two there are two net-worth snapshots, and the trend branch
    scored their one-day change as the four-month trend it is named for (+10% → full marks). With no
    whole month inside the history the branch is skipped; here the period change does not span the
    period either, so what is left is the sign — a fact about today, not a movement."""
    result = financial_health.compute_financial_health(
        goals=[], budget_usages=[], monthly_recurring=_eur("0.00"), recurring_count=0,
        observed_month_income=None, net_worth_delta_pct=10.0, net_worth=_eur("1100.00"),
        nw_balances=[_eur("1000.00"), _eur("1100.00")], net_worth_delta_spans_time=False,
        trend_spans_a_month=False,
    )
    networth = next(c for c in result.components if c.key == "networth")
    assert networth.detail["branch"] == "sign"
    assert networth.score == 15.0


def test_fixed_costs_wait_for_a_month_of_income_seen_whole() -> None:
    """#763, financial_health.v2. The ratio divided a full month of recurring charges by the income
    booked so far, so before payday it read as spending everything on fixed costs. It now reads the
    income of the last month the ledger saw whole, and without one the part is dropped — even with
    recurring charges found and income on the books this month."""
    result = financial_health.compute_financial_health(
        goals=[], budget_usages=[], monthly_recurring=_eur("900.00"), recurring_count=3,
        observed_month_income=None, net_worth_delta_pct=None, net_worth=_eur("1100.00"),
        nw_balances=[], net_worth_delta_spans_time=False, trend_spans_a_month=False,
    )
    fixed = next(c for c in result.components if c.key == "fixed_costs")
    assert fixed.available is False

    whole = financial_health.compute_financial_health(
        goals=[], budget_usages=[], monthly_recurring=_eur("900.00"), recurring_count=3,
        observed_month_income=_eur("3000.00"), net_worth_delta_pct=None, net_worth=_eur("1100.00"),
        nw_balances=[], net_worth_delta_spans_time=False, trend_spans_a_month=False,
    )
    fixed = next(c for c in whole.components if c.key == "fixed_costs")
    assert fixed.available is True
    assert fixed.measured == 0.3
    assert fixed.score == 25.0
