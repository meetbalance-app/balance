"""#2904 — one salary deposit anchors one financial month, and the forecast's next salary reads it so.

WHAT WAS WRONG. ``effective_anchor`` searched ``salary_day ± window`` of each month on its own. A
window of 14 days or more reaches the next month's window: paid on the 1st with a window of 15, a
deposit on 15 February 2027 lies in February's window (17 Jan .. 16 Feb) and in March's (14 Feb ..
16 Mar). Both months took it, both started on 15 February, February ended on the day it began, and
from 16 February today sat in no period. The forecast's ``salary_expected_date`` read the calendar
day alone: on 31 October 2026, with November's salary booked early on Friday 30 October, it still
expected the salary on 1 November.

WHAT HOLDS NOW. A deposit belongs to the month whose salary day lies closest (then the month it
books in, then the earlier month), and the next salary expected is the first month's anchor after
today, read by ``effective_anchor``.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import salary_cycle

pytestmark = pytest.mark.asyncio


async def _paid(db: AsyncSession, paydays: list[date]) -> None:
    db.add(
        Account(
            id="acc_one", iban="NL90ABNA0123452904", name="Salary account", balance=0.0,
            currency="EUR", is_active=True, is_manual=False,
        )
    )
    await db.flush()
    for n, day in enumerate(paydays):
        db.add(
            Transaction(
                id=f"sal_one_{n}", account_id="acc_one", booking_date=day, value_date=day,
                amount=2500.0, currency="EUR", counterparty_name="Acme Payroll Inc",
                category_id="cat_salary", categorization_source="dictionary",
                is_internal_transfer=False, is_manual_override=False,
            )
        )
    await db.commit()


async def test_a_deposit_in_two_windows_anchors_the_month_whose_day_is_closest(db_session: AsyncSession) -> None:
    await _paid(db_session, [date(2027, 2, 15)])

    # Salary day 1: 14 days after 1 February, 14 before 1 March; it books in February, so February's.
    assert await salary_cycle.effective_anchor(db_session, 2027, 2, salary_day=1, window=15) == date(2027, 2, 15)
    assert await salary_cycle.effective_anchor(db_session, 2027, 3, salary_day=1, window=15) == date(2027, 3, 1)
    # Salary day 31: 15 days after 31 January, 13 before 28 February, so February's, not January's.
    assert await salary_cycle.effective_anchor(db_session, 2027, 1, salary_day=31, window=15) == date(2027, 1, 31)
    assert await salary_cycle.effective_anchor(db_session, 2027, 2, salary_day=31, window=15) == date(2027, 2, 15)


@pytest.mark.parametrize("salary_day", [1, 31])
async def test_today_sits_in_the_newest_period_and_the_periods_meet(db_session: AsyncSession, salary_day: int) -> None:
    await _paid(db_session, [date(2027, 2, 15)])

    day = date(2027, 2, 15)
    while day <= date(2027, 3, 20):
        periods = await salary_cycle.recent_periods(
            db_session, salary_day=salary_day, window=15, count=3, today=day
        )
        assert periods[0].from_date <= day <= periods[0].to_date, (day, periods[0])
        for newer, older in zip(periods, periods[1:], strict=False):
            assert older.to_date == newer.from_date - timedelta(days=1), (day, older, newer)
        day += timedelta(days=1)


async def test_a_narrow_window_still_reads_an_early_salary_as_next_months(db_session: AsyncSession) -> None:
    """TIME-1's case keeps its reading: 30 October is November's anchor under a window of 5."""
    await _paid(db_session, [date(2026, 10, 1), date(2026, 10, 30)])

    assert await salary_cycle.effective_anchor(db_session, 2026, 10, salary_day=1, window=5) == date(2026, 10, 1)
    assert await salary_cycle.effective_anchor(db_session, 2026, 11, salary_day=1, window=5) == date(2026, 10, 30)


@pytest.fixture
def _salary_cycle_on(db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    """After ``db_session``, whose reset renews the settings object this patches."""
    settings = get_settings()
    monkeypatch.setattr(settings, "SALARY_CYCLE_ENABLED", True)
    monkeypatch.setattr(settings, "SALARY_DAY_AUTO", True)


async def _expected(client: AsyncClient) -> str | None:
    response = await client.get("/api/v1/dashboard/forecast")
    assert response.status_code == 200, response.text
    value: str | None = response.json()["salary_expected_date"]
    return value


@pytest.mark.usefixtures("_salary_cycle_on")
@time_machine.travel("2026-10-31 12:00:00", tick=False)
async def test_a_salary_booked_early_for_next_month_moves_the_next_one_a_month_on(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Paid on the 1st; 1 November 2026 is a Sunday, so November's salary booked on Friday 30 October."""
    paydays = [date(2025 + (m + 10) // 12, (m + 10) % 12 + 1, 1) for m in range(12)]  # Nov 2025 .. Oct 2026
    await _paid(db_session, [*paydays, date(2026, 10, 30)])

    assert await _expected(client) == "2026-12-01"


@pytest.mark.usefixtures("_salary_cycle_on")
@time_machine.travel("2027-02-16 12:00:00", tick=False)
async def test_a_deposit_in_two_windows_is_not_next_months_salary(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The day pinned to the 1st with a window of 15: 15 February is February's, so March's is due."""
    settings = get_settings()
    monkeypatch.setattr(settings, "SALARY_DAY_AUTO", False)
    monkeypatch.setattr(settings, "SALARY_DAY", 1)
    monkeypatch.setattr(settings, "SALARY_DETECT_WINDOW_DAYS", 15)
    await _paid(db_session, [date(2027, 2, 15)])

    assert await _expected(client) == "2027-03-01"
