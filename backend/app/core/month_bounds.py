"""Single source for the two month-boundary conventions used across Balance.

Two *intentionally different* conventions live here side by side so the windows for
the same calendar month can never silently diverge between callers:

- :func:`month_bounds_inclusive` — ``(first_day, last_day)`` with the last day **in**
  the month. Used where a query bounds a closed range (e.g. the budget-overrun alerts'
  ``booking_date <= last``).
- :func:`month_bounds_exclusive` — ``(first_day, next_first)`` with the end being the
  1st of the next month. Used where a query bounds a half-open range (e.g. the budget
  envelopes' ``start <= d < next``).

Keeping both here documents the split (different query styles genuinely need different
end conventions) and gives every caller one place to derive them from.
"""

from __future__ import annotations

import calendar
from datetime import date


def first_of_month(reference: date) -> date:
    """First day of ``reference``'s month."""
    return reference.replace(day=1)


def month_bounds_inclusive(reference: date) -> tuple[date, date]:
    """``(first_day, last_day)`` of ``reference``'s month — last day **inclusive**."""
    first = reference.replace(day=1)
    last_day = calendar.monthrange(reference.year, reference.month)[1]
    return first, reference.replace(day=last_day)


def month_bounds_exclusive(reference: date) -> tuple[date, date]:
    """``(first_day, next_first)`` of ``reference``'s month — end **exclusive** (the
    1st of the next month)."""
    first = reference.replace(day=1)
    next_first = (
        date(first.year + 1, 1, 1)
        if first.month == 12
        else date(first.year, first.month + 1, 1)
    )
    return first, next_first


def elapsed_year_end(year: int, today: date) -> date:
    """The last day of ``year`` a figure may speak for, given ``today``.

    A FIGURE RESTS ON THE TIME IT CAN SPEAK FOR. A year total bounded only by 31 December counts
    months that have not happened, and a transaction can carry any future date — a bank sends a
    forward value date, a standing order arrives dated ahead, and a reader can type one.

    Deliberately here rather than in one endpoint: many sites share this shape, and a rule stated
    twice is a rule that drifts. A past year is fully elapsed and keeps 31 December; a future year
    yields 31 December of the year before it, so a query bounded by it selects nothing.
    """
    last = date(year, 12, 31)
    if year < today.year:
        return last
    if year > today.year:
        return date(year - 1, 12, 31)
    return today
