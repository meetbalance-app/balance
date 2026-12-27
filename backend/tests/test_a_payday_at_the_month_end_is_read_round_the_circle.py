"""A salary that books on the last days of one month or the first of the next is read round the month's end (#2012).

WHAT THIS PINS. `detect_salary_profile` took the plain median of the days of the month. A salary
that lands on the 29th, 30th or 31st in some months and on the 1st or 2nd in others has days at
both ends of the scale, and their plain median is the middle of the month: the 16th, a day the
salary never came on. Its window then grew to the widest the detector allows, still found no
deposit around the 16th, and every salary month started on the 16th.

The days of a month lie on a circle, the 31st beside the 1st. Read on it, the same deposits give a
payday at the month's turn, a tight window, and salary months that start on the deposits.
"""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services import salary_cycle

pytestmark = pytest.mark.asyncio

#: Paid at the turn of the month: the 30th of January, the 2nd and the 31st of March, the 1st and
#: the 29th of May, the 1st of July. Half the days at the end, half at the start.
_TURN_OF_THE_MONTH = (
    date(2026, 1, 30),
    date(2026, 3, 2),
    date(2026, 3, 31),
    date(2026, 5, 1),
    date(2026, 5, 29),
    date(2026, 7, 1),
)
_TODAY = date(2026, 7, 10)


async def _deposits(db: AsyncSession, days: tuple[date, ...]) -> None:
    db.add(
        Account(
            id="acc_turn", iban="NL90ABNA0123450001", name="Salary account", balance=0.0,
            currency="EUR", is_active=True, is_manual=False,
        )
    )
    for n, day in enumerate(days):
        db.add(
            Transaction(
                id=f"sal_turn_{n}", account_id="acc_turn", booking_date=day, value_date=day,
                amount=2500.0, currency="EUR", category_id="cat_salary",
            )
        )
    await db.flush()


async def test_a_payday_either_side_of_the_month_end_is_the_turn_of_the_month(db_session: AsyncSession) -> None:
    await _deposits(db_session, _TURN_OF_THE_MONTH)

    profile = await salary_cycle.detect_salary_profile(db_session, today=_TODAY)

    assert profile.detected is True
    assert profile.day != 16, "the middle of the month is a day this salary never came on"
    assert profile.day == 1
    # Three days at most from the 1st round the circle (the 29th), so the window is one more.
    assert profile.window == 4


async def test_the_salary_months_start_on_the_deposits(db_session: AsyncSession) -> None:
    await _deposits(db_session, _TURN_OF_THE_MONTH)
    day, window = await salary_cycle.resolve_anchor(
        db_session, salary_day=25, salary_detect_window=5, salary_day_auto=True, today=_TODAY
    )

    june = await salary_cycle.period_for_month(db_session, 2026, 6, salary_day=day, window=window, today=_TODAY)
    july = await salary_cycle.period_for_month(db_session, 2026, 7, salary_day=day, window=window, today=_TODAY)

    assert (june.from_date, june.to_date) == (date(2026, 5, 29), date(2026, 6, 30))
    assert july.from_date == date(2026, 7, 1)


async def test_a_payday_away_from_the_month_end_reads_as_before(db_session: AsyncSession) -> None:
    """The circle changes nothing for days that do not straddle the month's end: the median of the
    20th, 21st and 19th is the 20th either way."""
    await _deposits(db_session, (date(2026, 3, 20), date(2026, 4, 21), date(2026, 5, 19), date(2026, 6, 20)))

    profile = await salary_cycle.detect_salary_profile(db_session, today=_TODAY)

    assert (profile.day, profile.window) == (20, 2)


# ── The salary warning looks back over the window too ────────────────────────────────────────────
#
# The second half of the symptom. Read round the circle the payday is the 1st, and the warning
# looked for this month's salary from the 1st only, so a salary booked on the 31st before it was
# "not yet received" from about the 4th. BOTH HALVES ARE HERE: the same history without the early
# salary must still be called late on the same day, or a test of "no warning" proves nothing.

#: The April salary on the 31st of March, May to July on the 1st, and August's on the 31st of July.
_PAID_ON_THE_31ST = (
    date(2026, 3, 31),
    date(2026, 5, 1),
    date(2026, 6, 1),
    date(2026, 7, 1),
    date(2026, 7, 31),
)
_SEVENTH_OF_AUGUST = date(2026, 8, 7)


async def _salary_delay(db: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> list[dict[str, object]]:
    from app.api.v1.endpoints import dashboard_trends

    monkeypatch.setattr(dashboard_trends, "today_local", lambda: _SEVENTH_OF_AUGUST)
    insights = await dashboard_trends.get_insights(db=db)
    return [dict(i.params or {}) for i in insights if i.type == "salary_delay"]


async def test_a_salary_booked_on_the_31st_is_this_months_salary(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _deposits(db_session, _PAID_ON_THE_31ST)
    profile = await salary_cycle.detect_salary_profile(db_session, today=_SEVENTH_OF_AUGUST)
    assert (profile.detected, profile.day) == (True, 1)

    assert await _salary_delay(db_session, monkeypatch) == [], (
        "August's salary landed on the 31st of July, inside the window before the 1st"
    )


async def test_a_salary_that_did_not_come_is_still_late(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _deposits(db_session, _PAID_ON_THE_31ST[:-1])
    profile = await salary_cycle.detect_salary_profile(db_session, today=_SEVENTH_OF_AUGUST)
    assert (profile.detected, profile.day) == (True, 1)

    # The 1st of August is a Saturday: the 3rd to the 7th are five working days. July's own salary,
    # on the 1st of July, is not August's.
    assert await _salary_delay(db_session, monkeypatch) == [{"days": 5}]
