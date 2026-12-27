"""The two month-boundary conventions are a single source and stay distinct."""
from __future__ import annotations

from datetime import date

from app.core.month_bounds import (
    first_of_month,
    month_bounds_exclusive,
    month_bounds_inclusive,
)


def test_inclusive_returns_last_day_of_month() -> None:
    first, last = month_bounds_inclusive(date(2026, 6, 17))
    assert first == date(2026, 6, 1)
    assert last == date(2026, 6, 30)  # last day IS in the month


def test_exclusive_returns_first_of_next_month() -> None:
    first, end = month_bounds_exclusive(date(2026, 6, 17))
    assert first == date(2026, 6, 1)
    assert end == date(2026, 7, 1)  # end is the 1st of next month (exclusive)


def test_december_rolls_over_to_next_year() -> None:
    assert month_bounds_inclusive(date(2026, 12, 5)) == (date(2026, 12, 1), date(2026, 12, 31))
    assert month_bounds_exclusive(date(2026, 12, 5)) == (date(2026, 12, 1), date(2027, 1, 1))


def test_first_of_month() -> None:
    assert first_of_month(date(2026, 2, 28)) == date(2026, 2, 1)
