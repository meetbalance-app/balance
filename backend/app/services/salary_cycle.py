"""Salary cycle — optional "financial month" running from the effective salary
day up to the day before the next deposit (Sprint 4).

A financial month is identified by the calendar month in which its *anchor*
(the effective salary day) falls. The effective salary day is the actual salary
deposit found within ``SALARY_DAY ± window``; if nothing is found, the
calculation falls back to the (clamped) ``SALARY_DAY``.

Detection looks at positive transactions in the salary category
(``CAT_SALARY``). When there are multiple candidates, the deposit closest to the
expected day wins; on a tie, the largest amount wins, then the one in the month
itself, then the earlier one.

A salary that lands more than once a month — twice on fixed days, or every two
weeks (#1863) — anchors on the month's FIRST payday: see ``detect_salary_profile``.

All date logic uses ``today_local`` (the installation's timezone).
"""
from __future__ import annotations

import calendar
import statistics
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from math import ceil

from sqlalchemy import case, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import CAT_SALARY
from app.core.timezone import today_local
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import transaction_search


@dataclass(frozen=True)
class SalaryPeriod:
    """One financial month, anchored on the calendar month of ``anchor``."""

    key: str  # "YYYY-MM" of the anchor month
    anchor: date  # effective salary day (start of the period)
    from_date: date
    to_date: date


def clamp_day(year: int, month: int, day: int) -> date:
    """``day`` clamped to the last day of ``year``/``month``."""
    last = calendar.monthrange(year, month)[1]
    return date(year, month, min(day, last))


def _add_month(year: int, month: int, delta: int) -> tuple[int, int]:
    total = year * 12 + (month - 1) + delta
    return total // 12, total % 12 + 1


async def effective_anchor(
    db: AsyncSession,
    year: int,
    month: int,
    *,
    salary_day: int,
    window: int,
) -> date:
    """Effective salary day for the financial month anchored in ``year``/``month``.

    Searches for a salary deposit within ``salary_day ± window`` (clamped to the
    month length). No candidate → fall back to the clamped expected day.

    ONE DEPOSIT ANCHORS ONE MONTH (#2904). A window of 14 days or more reaches the next month's
    window: with the 1st and a window of 15, 15 February lies in February's window and in March's.
    Each month took it, both started on that day, and the February before it ended on the day it
    began. A deposit belongs to the month whose salary day lies closest, then to the month it
    books in, then to the earlier month, and a month leaves the deposits its neighbours own. A
    window under 14 never reaches a neighbour's window, so it leaves every deposit where it was.
    """
    target = clamp_day(year, month, salary_day)
    if window <= 0:
        return target

    lo = target - timedelta(days=window)
    hi = target + timedelta(days=window)

    # The amount as its twin in thousandths of its own unit, so a yen and a euro rank as their
    # amounts read, as the float column ranked them (#1852 PR3b).
    places = sorted({2, *transaction_search._EXPONENTS.values()})
    exponent = transaction_search._exponent()
    thousandths = Transaction.amount_minor * case(
        *((exponent == p, 10 ** (places[-1] - p)) for p in places)
    )
    result = await db.execute(
        select(Transaction.booking_date, thousandths).where(
            Transaction.category_id == CAT_SALARY,
            Transaction.amount_minor > 0,
            Transaction.duplicate_of_id.is_(None),
            # A deposit on an account the reader hid starts no salary month (#1621): it counts
            # nowhere.
            Account.booking_counts_in_totals(),
            Transaction.booking_date >= lo,
            Transaction.booking_date <= hi,
        )
    )
    def claim(day: date, owner: date) -> tuple[int, bool]:
        return abs((day - owner).days), (day.year, day.month) != (owner.year, owner.month)

    previous = clamp_day(*_add_month(year, month, -1), salary_day)
    following = clamp_day(*_add_month(year, month, 1), salary_day)
    rows = [
        r
        for r in result.all()
        if claim(r[0], target) < claim(r[0], previous) and claim(r[0], target) <= claim(r[0], following)
    ]
    if not rows:
        return target

    # Pick the closest to the expected day; tie-break on largest amount, then on the deposit in the
    # month itself and the earlier one (#1863): a pay every two weeks can put two paydays exactly a
    # window's width either side of the day, and the month's own first payday is the one it means.
    best_date, _ = min(
        rows,
        key=lambda r: (
            abs((r[0] - target).days),
            -r[1],
            (r[0].year, r[0].month) != (year, month),
            r[0],
        ),
    )
    return best_date


async def period_for_month(
    db: AsyncSession,
    year: int,
    month: int,
    *,
    salary_day: int,
    window: int,
    today: date | None = None,
) -> SalaryPeriod:
    """Financial-month bounds for the anchor in ``year``/``month``.

    Start = effective salary day of that month. End = day before the anchor of
    the next month, but never later than today (current period).
    """
    today = today or today_local()
    start = await effective_anchor(db, year, month, salary_day=salary_day, window=window)
    next_year, next_month = _add_month(year, month, 1)
    next_anchor = await effective_anchor(
        db, next_year, next_month, salary_day=salary_day, window=window
    )
    end = min(next_anchor - timedelta(days=1), today)
    if end < start:
        end = start
    return SalaryPeriod(
        key=f"{year:04d}-{month:02d}",
        anchor=start,
        from_date=start,
        to_date=end,
    )


async def current_period(
    db: AsyncSession,
    *,
    salary_day: int,
    window: int,
    today: date | None = None,
) -> SalaryPeriod:
    """The financial month that contains ``today``."""
    today = today or today_local()
    anchor = await effective_anchor(
        db, today.year, today.month, salary_day=salary_day, window=window
    )
    if anchor > today:
        # The salary for this calendar month has not arrived yet; we are still
        # in the previous financial month.
        year, month = _add_month(today.year, today.month, -1)
    else:
        year, month = today.year, today.month
        # NEXT MONTH'S SALARY CAN ARRIVE THIS MONTH (#2825, TIME-1): a salary due on the 1st of a
        # month that starts on a Sunday is paid on the Friday before, inside the window, and that
        # deposit starts next month's financial month. Read off this calendar month alone, the
        # 31st was in a period that ended on the 29th, and no period held the money spent since
        # payday. Without such a deposit the next anchor is next month's own day, after today.
        next_year, next_month = _add_month(today.year, today.month, 1)
        next_anchor = await effective_anchor(
            db, next_year, next_month, salary_day=salary_day, window=window
        )
        if anchor < next_anchor <= today:
            year, month = next_year, next_month
    return await period_for_month(
        db, year, month, salary_day=salary_day, window=window, today=today
    )


async def recent_periods(
    db: AsyncSession,
    *,
    salary_day: int,
    window: int,
    count: int,
    today: date | None = None,
) -> list[SalaryPeriod]:
    """The ``count`` most recent financial months, newest first."""
    today = today or today_local()
    current = await current_period(
        db, salary_day=salary_day, window=window, today=today
    )
    anchor_year, anchor_month = int(current.key[:4]), int(current.key[5:7])

    periods: list[SalaryPeriod] = [current]
    for i in range(1, max(1, count)):
        year, month = _add_month(anchor_year, anchor_month, -i)
        periods.append(
            await period_for_month(
                db, year, month, salary_day=salary_day, window=window, today=today
            )
        )
    return periods


@dataclass(frozen=True)
class SalaryProfile:
    """Auto-detected salary anchor, derived from the salary transaction history.

    ``detected`` is only true with enough evidence (>= ``_MIN_MONTHS`` distinct
    months); otherwise day/window are ``None`` and callers fall back to config.
    """

    detected: bool
    day: int | None
    window: int | None
    months_observed: int


_MIN_MONTHS = 3
_LOOKBACK_MONTHS = 14


async def detect_salary_profile(
    db: AsyncSession,
    *,
    today: date | None = None,
    lookback_months: int = _LOOKBACK_MONTHS,
) -> SalaryProfile:
    """Discover the typical salary day + a tolerance window from recent history.

    Looks at positive ``CAT_SALARY`` deposits over the lookback window and takes
    the **median** day-of-month (robust against the occasional holiday/13th-month
    payment landing on a different date) ON THE CIRCLE OF THE MONTH (#2012), cut at
    the widest gap between the days: the 30th and the 2nd are the turn of the month,
    where their plain median was the 16th. The window is sized from the spread of
    those days round the same circle (clamped to 2..7) so a steady salary gets a
    tight window and a wobbly one a wider one. Needs >= ``_MIN_MONTHS`` months.

    A SALARY THAT LANDS MORE THAN ONCE A MONTH (#1863) — the median month holds two
    deposits or more — is read by each month's FIRST deposit. The median of every
    day lies between two paydays: the 22nd for the 15th and the last day. Each
    month's first deposit gives the 15th, so a salary month starts on the month's
    first payday and holds its two; paid every two weeks, two or three.
    """
    today = today or today_local()
    start_year, start_month = _add_month(today.year, today.month, -max(1, lookback_months))
    start = date(start_year, start_month, 1)

    rows = (
        await db.execute(
            select(Transaction.booking_date).where(
                Transaction.category_id == CAT_SALARY,
                Transaction.amount_minor > 0,
                Transaction.duplicate_of_id.is_(None),
                # Nor does it say which day the salary lands on (#1621).
                Account.booking_counts_in_totals(),
                Transaction.booking_date >= start,
                Transaction.booking_date <= today,
            )
        )
    ).all()

    by_month: dict[tuple[int, int], list[date]] = defaultdict(list)
    for r in rows:
        by_month[(r[0].year, r[0].month)].append(r[0])
    more_than_monthly = bool(by_month) and statistics.median(len(v) for v in by_month.values()) >= 2
    days = [min(v).day for v in by_month.values()] if more_than_monthly else [r[0].day for r in rows]
    months_observed = len(by_month)
    if months_observed < _MIN_MONTHS or not days:
        return SalaryProfile(False, None, None, months_observed)

    ordered = sorted(days)
    cut = max(range(len(ordered)), key=lambda i: ordered[i] - ordered[i - 1] if i else ordered[0] + 31 - ordered[-1])
    day = (int(round(statistics.median(ordered[cut:] + [d + 31 for d in ordered[:cut]]))) - 1) % 31 + 1
    p90_dev = sorted(min(abs(d - day), 31 - abs(d - day)) for d in days)[min(len(days) - 1, ceil(0.9 * len(days)) - 1)]
    window = max(2, min(7, p90_dev + 1))
    return SalaryProfile(True, day, window, months_observed)


async def resolve_anchor(
    db: AsyncSession,
    *,
    salary_day: int,
    salary_detect_window: int,
    salary_day_auto: bool,
    today: date | None = None,
) -> tuple[int, int]:
    """Effective (day, window) for salary-period maths.

    Auto mode uses the detected profile when there is enough history; otherwise
    (or when the user has pinned the day manually) it falls back to the
    configured ``salary_day`` / ``salary_detect_window``.
    """
    if salary_day_auto:
        profile = await detect_salary_profile(db, today=today)
        if profile.detected and profile.day is not None:
            return profile.day, profile.window or salary_detect_window
    return salary_day, salary_detect_window
