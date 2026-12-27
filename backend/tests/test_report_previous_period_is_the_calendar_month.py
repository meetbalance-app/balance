"""A month is compared with the calendar month before it (#2752).

The owner's decision of 9 November 2026, as in her drawing: "previous period" in a month
comparison is the previous CALENDAR month, not a window of equal length shifted back. The
equal-length window compared October with 31 August to 30 September and March with 29 January to
28 February. Any period that is not a whole calendar month, a month so far included, is compared
with the same days a month earlier (#2766, `test_report_custom_period_compares_the_same_days.py`).
"""

from __future__ import annotations

from datetime import date

import pytest

from app.services.report_planner import _comparison_window

D = date


@pytest.mark.parametrize(
    ("from_date", "to_date", "previous"),
    [
        # The turn of the year: January against December.
        pytest.param(D(2027, 1, 1), D(2027, 1, 31), (D(2026, 12, 1), D(2026, 12, 31)), id="jan-dec"),
        # Months of different lengths.
        pytest.param(D(2026, 3, 1), D(2026, 3, 31), (D(2026, 2, 1), D(2026, 2, 28)), id="mar-feb"),
        pytest.param(D(2028, 3, 1), D(2028, 3, 31), (D(2028, 2, 1), D(2028, 2, 29)), id="mar-feb-leap"),
        pytest.param(D(2026, 10, 1), D(2026, 10, 31), (D(2026, 9, 1), D(2026, 9, 30)), id="31-against-30"),
        pytest.param(D(2026, 5, 1), D(2026, 5, 31), (D(2026, 4, 1), D(2026, 4, 30)), id="may-apr"),
        pytest.param(D(2026, 6, 1), D(2026, 6, 30), (D(2026, 5, 1), D(2026, 5, 31)), id="30-against-31"),
        pytest.param(D(2026, 2, 1), D(2026, 2, 28), (D(2026, 1, 1), D(2026, 1, 31)), id="feb-jan"),
    ],
)
def test_a_month_is_compared_with_the_calendar_month_before_it(
    from_date: date, to_date: date, previous: tuple[date, date]
) -> None:
    assert _comparison_window(from_date, to_date, "previous_period") == previous


def test_a_previous_month_before_the_first_datum_is_not_compared() -> None:
    # Her 26.3: a window that begins before the first datum is not opened. The data begin on
    # 2 February, so February is not whole and March has nothing to be compared with.
    assert _comparison_window(
        D(2026, 3, 1), D(2026, 3, 31), "previous_period", data_from=D(2026, 2, 2)
    ) == (None, None)
    assert _comparison_window(
        D(2026, 3, 1), D(2026, 3, 31), "previous_period", data_from=D(2026, 2, 1)
    ) == (D(2026, 2, 1), D(2026, 2, 28))


def test_the_previous_year_and_none_are_unchanged() -> None:
    assert _comparison_window(D(2026, 3, 1), D(2026, 3, 31), "previous_year") == (
        D(2025, 3, 1),
        D(2025, 3, 31),
    )
    assert _comparison_window(D(2026, 3, 1), D(2026, 3, 31), "none") == (None, None)
