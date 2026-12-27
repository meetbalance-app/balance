"""What an envelope still needs, per target kind (designer, 8 September 2026).

THE DEFECT THIS FILE EXISTS FOR: `total_to_target` shipped in #943 as
``max(0, target_amount - available)`` for every envelope — which is the `refill` formula wearing
the name of all of them. A `monthly` target of 400 with 400 already assigned reads as met under its
own rule and as 400 short under refill's, and the gauge printed the second one.

The cases below are one per kind plus the ways a target is not finished being set or is skipped for
a month, because a formula invented for a kind the reader never chose is a number in a gauge with
nothing behind it.
"""

from __future__ import annotations

import math
from datetime import date

import pytest

from app.services import exact_figures
from app.services.budget_envelopes import (
    WEEKS_PER_MONTH,
    months_to_target,
    target_needed_in_base,
)

SEPTEMBER = "2026-09"


def needed(**over: object) -> float:
    base: dict[str, object] = {
        "target_type": "monthly",
        "target_amount": 400.0,
        "target_date": None,
        "budgeted": 150.0,
        "available": 250.0,
        "month_key": SEPTEMBER,
        "target_snoozed_month": None,
        "base": "EUR",
    }
    base.update(over)
    # The amounts go in as `Money` of the base (a NaN read as withheld), the answer comes back as
    # its float, NaN where withheld, for the comparisons below (#1849).
    for name in ("target_amount", "budgeted", "available"):
        base[name] = exact_figures.read(base[name], "EUR")
    figure = target_needed_in_base(**base)
    return math.nan if figure is None else float(figure.amount)


def test_monthly_counts_what_was_assigned_this_month_not_what_is_in_the_envelope() -> None:
    """THE ONE THAT WAS WRONG. Assign every month is about the month; refill is about the balance.
    With 150 assigned and 250 available they give 250 and 150 — two different answers, and only one
    of them is what a monthly target asked."""
    assert needed(target_type="monthly") == pytest.approx(250.0)
    assert needed(target_type="refill") == pytest.approx(150.0)


def test_a_monthly_target_already_assigned_needs_nothing() -> None:
    assert needed(target_type="monthly", budgeted=400.0) == pytest.approx(0.0)


def test_weekly_asks_for_four_and_a_third_weeks_of_it() -> None:
    """A month is 4.35 weeks, and one constant means February asks the same as January."""
    assert needed(target_type="weekly", target_amount=28.0, budgeted=0.0) == pytest.approx(
        round(WEEKS_PER_MONTH * 28.0, 2)
    )


def test_by_date_spreads_the_remainder_over_the_months_that_are_left() -> None:
    """September to December is THREE — September, October, November. The month the money is needed
    in is not a saving month, and dividing by four would ask too little every month and leave the
    envelope short in the one month it mattered."""
    assert needed(
        target_type="byDate",
        target_amount=1200.0,
        target_date=date(2026, 12, 1),
        available=300.0,
    ) == pytest.approx(300.0)  # (1200 - 300) / 3


def test_a_date_that_has_arrived_asks_for_the_whole_remainder_now() -> None:
    for due in (date(2026, 9, 20), date(2026, 7, 1)):
        assert needed(
            target_type="byDate", target_amount=1200.0, target_date=due, available=300.0
        ) == pytest.approx(900.0)


def test_yearly_starts_its_count_again_instead_of_asking_for_everything_forever() -> None:
    """A yearly date is a DAY, not a deadline. Without the roll-forward a yearly target would sit
    permanently at "needed now" from the day after it was met."""
    assert needed(
        target_type="yearly",
        target_amount=720.0,
        target_date=date(2026, 1, 15),
        available=0.0,
    ) == pytest.approx(round(720.0 / 4, 2))  # next January is four months off


def test_yearly_set_aside_asks_for_a_twelfth_and_a_flat_one() -> None:
    """THE EIGHTH KIND, and the flat rate is the point of it. A countdown would ask a twelfth in
    January and the whole amount in December, because a set-aside target has no memory of what it
    already set aside — reading the balance is what the OTHER half of the pair does."""
    assert needed(
        target_type="yearlySetAside", target_amount=600.0, budgeted=0.0
    ) == pytest.approx(50.0)
    assert needed(
        target_type="yearlySetAside", target_amount=600.0, budgeted=20.0
    ) == pytest.approx(30.0)


def test_yearly_set_aside_ignores_the_balance_and_that_is_the_whole_pair() -> None:
    """Six hundred a year against six hundred by a recurring day, on an envelope holding 500.

    `yearly` counts what is in there and asks for the rest; `yearlySetAside` sets the amount aside
    AGAIN whatever is left over — "reach a balance of" against "set aside another". An
    implementation that read `available` for both would give the same answer here, which is why the
    case is written on an envelope that HOLDS something.
    """
    held = 500.0
    set_aside = needed(
        target_type="yearlySetAside", target_amount=600.0, budgeted=0.0, available=held
    )
    balance = needed(
        target_type="yearly",
        target_amount=600.0,
        target_date=date(2026, 12, 15),
        budgeted=0.0,
        available=held,
    )
    assert set_aside == pytest.approx(50.0)
    # September, October, November: the month the money is needed in is not a saving month.
    # 100 over those three by `allocate` (#1849): this month is the first part and takes the cent
    # left over, so the three asks add up to the 100 exactly.
    assert balance == pytest.approx(33.34)
    assert set_aside != balance


def test_a_snoozed_month_asks_for_nothing_and_the_month_after_it_asks_again() -> None:
    """HER DECISION OF 10 SEPTEMBER, and the month key is what makes it end by itself. A boolean
    would stay on until somebody remembered to switch it off; a month that has passed cannot."""
    assert needed(target_type="monthly", target_snoozed_month=SEPTEMBER) == 0.0
    assert needed(target_type="monthly", target_snoozed_month="2026-10") == pytest.approx(250.0)
    assert needed(target_type="refill", target_snoozed_month=SEPTEMBER) == 0.0


def test_balance_asks_for_nothing_because_no_month_is_behind() -> None:
    assert needed(target_type="balance", target_amount=5000.0, available=0.0) == 0.0


@pytest.mark.parametrize(
    ("over", "why"),
    [
        ({"target_type": None}, "an amount with no kind cannot be read"),
        ({"target_amount": None}, "a kind with no amount has no X"),
        ({"target_type": "byDate", "target_date": None}, "a date target with no date"),
        ({"target_type": "yearly", "target_date": None}, "a yearly target with no day"),
    ],
)
def test_an_unfinished_target_asks_for_nothing(over: dict[str, object], why: str) -> None:
    """Her ruling for the first of these — the column shows an em-dash and `needed` is 0 — is the
    same answer for all four. Inventing a formula would put a figure in the gauge with nothing
    behind it."""
    assert needed(**over) == 0.0, why


def test_an_envelope_past_its_target_lacks_nothing() -> None:
    """Not a negative: in the fold that surplus would quietly cover another envelope's real gap and
    report the household as closer to its targets than it is."""
    assert needed(target_type="refill", target_amount=400.0, available=900.0) == 0.0
    assert needed(target_type="monthly", target_amount=400.0, budgeted=900.0) == 0.0


def test_a_withheld_balance_stays_withheld_rather_than_reading_as_on_course() -> None:
    """`max(0.0, nan)` is 0.0 but `max(nan, 0.0)` is nan, so the bare floor makes the answer depend
    on which operand was typed first. A withheld balance floored to zero reaches the reader as
    "needs nothing" — the one direction a figure the screen could not measure must never round."""
    assert math.isnan(needed(target_type="refill", available=math.nan))
    assert math.isnan(needed(target_type="monthly", budgeted=math.nan))
    assert math.isnan(
        needed(target_type="byDate", target_date=date(2026, 12, 1), available=math.nan)
    )


class TestMonthsRemaining:
    def test_counts_this_month_and_not_the_target_month(self) -> None:
        assert months_to_target(SEPTEMBER, date(2026, 12, 1), recurring=False) == 3
        assert months_to_target(SEPTEMBER, date(2026, 10, 31), recurring=False) == 1

    def test_never_below_one(self) -> None:
        assert months_to_target(SEPTEMBER, date(2026, 9, 30), recurring=False) == 1
        assert months_to_target(SEPTEMBER, date(2020, 1, 1), recurring=False) == 1

    def test_a_recurring_day_rolls_forward_whole_years(self) -> None:
        assert months_to_target(SEPTEMBER, date(2026, 1, 15), recurring=True) == 4
        assert months_to_target(SEPTEMBER, date(2019, 11, 3), recurring=True) == 2

    def test_a_recurring_day_in_the_current_month_means_next_year(self) -> None:
        """Today is not a saving month for a day that is arriving now — the counter restarts."""
        assert months_to_target(SEPTEMBER, date(2026, 9, 15), recurring=True) == 12
