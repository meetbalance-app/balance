"""A period that is not a whole calendar month is compared with the same days a month earlier (#2766).

The owner's decision of 9 November 2026, refining #2752: 1 to 7 August is compared with 1 to 7
July, not with all of July, and not with the equal-length stretch right before it. A whole calendar
month is still compared with the whole calendar month before it. A day the earlier month does not
have takes that month's last day, so 29 to 31 March reads against February's last day. A period
over a month's end is shifted back by the fewest whole calendar months that end it before the
period starts, so the comparison never overlaps it: a pay period, 25 October to 24 November,
against 25 September to 24 October; 15 July to 15 September against 15 April to 15 June; whole
months end on the last day of the earlier span, so a quarter reads against the quarter before and
a year against the year before.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.services.report_planner import _comparison_window

D = date


@pytest.mark.parametrize(
    ("from_date", "to_date", "previous"),
    [
        # The owner's own example.
        pytest.param(D(2026, 8, 1), D(2026, 8, 7), (D(2026, 7, 1), D(2026, 7, 7)), id="1-7-aug"),
        pytest.param(
            D(2026, 8, 10), D(2026, 8, 20), (D(2026, 7, 10), D(2026, 7, 20)), id="mid-month"
        ),
        # A month so far is not a whole month: the same days of the month before.
        pytest.param(
            D(2026, 8, 1), D(2026, 8, 29), (D(2026, 7, 1), D(2026, 7, 29)), id="month-so-far"
        ),
        # Days February does not have take its last day.
        pytest.param(
            D(2026, 3, 29), D(2026, 3, 31), (D(2026, 2, 28), D(2026, 2, 28)), id="29-31-mar"
        ),
        pytest.param(
            D(2028, 3, 29), D(2028, 3, 31), (D(2028, 2, 29), D(2028, 2, 29)), id="29-31-mar-leap"
        ),
        pytest.param(D(2026, 5, 31), D(2026, 5, 31), (D(2026, 4, 30), D(2026, 4, 30)), id="31-may"),
        # The turn of the year.
        pytest.param(D(2027, 1, 1), D(2027, 1, 7), (D(2026, 12, 1), D(2026, 12, 7)), id="1-7-jan"),
    ],
)
def test_a_custom_period_is_compared_with_the_same_days_a_month_earlier(
    from_date: date, to_date: date, previous: tuple[date, date]
) -> None:
    assert _comparison_window(from_date, to_date, "previous_period") == previous


@pytest.mark.parametrize(
    ("from_date", "to_date", "previous"),
    [
        pytest.param(D(2026, 8, 1), D(2026, 8, 31), (D(2026, 7, 1), D(2026, 7, 31)), id="august"),
        pytest.param(
            D(2027, 1, 1), D(2027, 1, 31), (D(2026, 12, 1), D(2026, 12, 31)), id="january"
        ),
        pytest.param(D(2026, 3, 1), D(2026, 3, 31), (D(2026, 2, 1), D(2026, 2, 28)), id="march"),
        pytest.param(D(2026, 6, 1), D(2026, 6, 30), (D(2026, 5, 1), D(2026, 5, 31)), id="june"),
        pytest.param(D(2026, 2, 1), D(2026, 2, 28), (D(2026, 1, 1), D(2026, 1, 31)), id="february"),
    ],
)
def test_a_whole_month_is_still_compared_with_the_whole_month_before(
    from_date: date, to_date: date, previous: tuple[date, date]
) -> None:
    assert _comparison_window(from_date, to_date, "previous_period") == previous


@pytest.mark.parametrize(
    ("from_date", "to_date", "previous"),
    [
        # Across a month's end: one month back is enough when it ends before the period starts.
        pytest.param(
            D(2026, 10, 25), D(2026, 11, 24), (D(2026, 9, 25), D(2026, 10, 24)), id="pay-period"
        ),
        pytest.param(D(2026, 3, 30), D(2026, 4, 5), (D(2026, 2, 28), D(2026, 3, 5)), id="clamped"),
        # One month back would reach into the period: two, the days clamped.
        pytest.param(
            D(2026, 8, 1), D(2026, 9, 15), (D(2026, 6, 1), D(2026, 7, 15)), id="two-months"
        ),
        pytest.param(
            D(2026, 4, 30), D(2026, 5, 31), (D(2026, 2, 28), D(2026, 3, 31)), id="clamped-start"
        ),
        # A partial span over three months: three back.
        pytest.param(
            D(2026, 7, 15), D(2026, 9, 15), (D(2026, 4, 15), D(2026, 6, 15)), id="partial"
        ),
        # Across the turn of the year.
        pytest.param(
            D(2026, 12, 25), D(2027, 1, 5), (D(2026, 11, 25), D(2026, 12, 5)), id="across-new-year"
        ),
        pytest.param(
            D(2026, 12, 28), D(2027, 1, 7), (D(2026, 11, 28), D(2026, 12, 7)), id="28-dec-7-jan"
        ),
        # Whole months end on the last day of the earlier span: a quarter, a year, a leap year.
        pytest.param(D(2026, 7, 1), D(2026, 9, 30), (D(2026, 4, 1), D(2026, 6, 30)), id="q3"),
        pytest.param(D(2027, 1, 1), D(2027, 3, 31), (D(2026, 10, 1), D(2026, 12, 31)), id="q1"),
        pytest.param(D(2026, 1, 1), D(2026, 12, 31), (D(2025, 1, 1), D(2025, 12, 31)), id="year"),
        pytest.param(
            D(2029, 1, 1), D(2029, 12, 31), (D(2028, 1, 1), D(2028, 12, 31)), id="after-leap"
        ),
        pytest.param(D(2026, 2, 1), D(2026, 3, 31), (D(2025, 12, 1), D(2026, 1, 31)), id="feb-mar"),
    ],
)
def test_a_period_over_a_months_end_moves_back_by_the_fewest_months_clear_of_it(
    from_date: date, to_date: date, previous: tuple[date, date]
) -> None:
    assert _comparison_window(from_date, to_date, "previous_period") == previous


def test_the_comparison_never_overlaps_the_period() -> None:
    # Every range of up to 400 days that starts in 2027 or 2028 (a leap year).
    start = D(2027, 1, 1)
    for offset in range(731):
        from_date = start + timedelta(days=offset)
        for length in range(400):
            to_date = from_date + timedelta(days=length)
            prev_from, prev_to = _comparison_window(from_date, to_date, "previous_period")
            assert prev_from is not None and prev_to is not None
            assert prev_from <= prev_to < from_date, (from_date, to_date, prev_from, prev_to)


def test_the_same_days_before_the_first_datum_are_not_compared() -> None:
    # Her 26.3: a window that begins before the first datum is not opened.
    assert _comparison_window(
        D(2026, 8, 1), D(2026, 8, 7), "previous_period", data_from=D(2026, 7, 2)
    ) == (None, None)
    assert _comparison_window(
        D(2026, 8, 1), D(2026, 8, 7), "previous_period", data_from=D(2026, 7, 1)
    ) == (D(2026, 7, 1), D(2026, 7, 7))
