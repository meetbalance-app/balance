"""A savings goal nobody could measure against a date is not on track, and not off it either (#2012).

WHAT THIS PINS. The goals part of the well-being score counted a goal without a target date as on
track once half of it was saved. Such a goal has no pace to keep: the goals endpoint answers its
`on_track` with nothing, and the 50 % was a stand-in nobody decided. The owner's rule of 30 August
2026 is that a part that measures nothing does not count, and the help says a part without input
is dropped. So the goal leaves the part, as a goal whose balance has no rate already did.

THE COST, pinned so it is a decision and not a surprise: a target date is optional and most goals
have none, so a reader whose goals all lack one loses the goals part, and with only two parts left
the score is the dash (`MIN_AVAILABLE_COMPONENTS`). Measured on the shape below: 87, an A, before;
no score now.
"""
from __future__ import annotations

from decimal import Decimal

from app.core.money import Money
from app.services import financial_health


def _eur(text: str) -> Money:
    return Money(Decimal(text), "EUR")


#: Goals, one budget within its ceiling, a positive net worth, and no recurring charge found yet.
_READER = {
    "budget_usages": [80.0],
    "monthly_recurring": _eur("0.00"),
    "recurring_count": 0,
    "net_worth_delta_pct": None,
    "net_worth": _eur("5000.00"),
    "observed_month_income": None,
    "nw_balances": [],
    "net_worth_delta_spans_time": False,
    "trend_spans_a_month": False,
}


def _goals(result: financial_health.FinancialHealthResult) -> financial_health.HealthComponent:
    return next(c for c in result.components if c.key == "goals")


def test_a_goal_without_a_target_date_is_left_out_of_the_goals_part() -> None:
    """70 % saved, no date: on track is unknown (None), and the part has nothing to score."""
    result = financial_health.compute_financial_health(goals=[(None, 0.7)], **_READER)

    assert _goals(result).available is False


def test_with_the_goals_part_gone_the_score_can_become_the_dash() -> None:
    result = financial_health.compute_financial_health(goals=[(None, 0.7)], **_READER)

    assert [c.key for c in result.components if c.available] == ["budget", "networth"]
    assert result.total is None
    assert result.grade is None


def test_only_the_measured_goals_count() -> None:
    """One goal measured and off pace, one without a date at 90 %: the part is the measured one."""
    result = financial_health.compute_financial_health(goals=[(False, 0.4), (None, 0.9)], **_READER)

    goals = _goals(result)
    assert goals.available is True
    assert goals.score == 0.0
    assert goals.detail == {"on_track": 0, "total": 1, "unmeasured": 1}
