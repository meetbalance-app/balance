"""Audit 13 (TIME-1): a salary paid early, in the previous calendar month, leaves today in no period.

1 November 2026 is a Sunday, so a salary due on the 1st lands on Friday 30 October. The salary
window (SALARY_DAY=1 ± 5) reads that deposit as November's anchor: the November financial month
starts on 30 October. On Saturday 31 October the "current" financial month must be November's
(30 Oct .. 31 Oct). `current_period` only looks at the calendar month of today, finds October's
anchor (1 Oct) and returns October's financial month, which ends on 29 October -- before today.
`GET /dashboard/salary-periods` (newest first, the dashboard selects index 0) therefore shows the
old, finished month as "now" and lists no period that holds the money spent since payday.
"""
from __future__ import annotations

from datetime import date

import pytest
import time_machine
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services import salary_cycle

pytestmark = pytest.mark.asyncio

_PAYDAYS = (date(2026, 9, 1), date(2026, 10, 1), date(2026, 10, 30))  # 1 Nov 2026 is a Sunday
_TODAY = date(2026, 10, 31)


async def _deposits(db: AsyncSession) -> None:
    db.add(
        Account(
            id="acc_a13", iban="NL90ABNA0123450013", name="Salary account", balance=0.0,
            currency="EUR", is_active=True, is_manual=False,
        )
    )
    for n, day in enumerate(_PAYDAYS):
        db.add(
            Transaction(
                id=f"sal_a13_{n}", account_id="acc_a13", booking_date=day, value_date=day,
                amount=2500.0, currency="EUR", category_id="cat_salary",
            )
        )
    await db.flush()


async def test_the_current_financial_month_holds_today_after_an_early_salary(db_session: AsyncSession) -> None:
    await _deposits(db_session)

    # November's anchor really is the early deposit -- the window sees it.
    assert await salary_cycle.effective_anchor(db_session, 2026, 11, salary_day=1, window=5) == date(2026, 10, 30)

    period = await salary_cycle.current_period(db_session, salary_day=1, window=5, today=_TODAY)

    assert period.from_date <= _TODAY <= period.to_date, (
        f"on {_TODAY} (salary for November arrived 30 Oct) the current financial month is "
        f"{period.key} {period.from_date}..{period.to_date}, which ends before today; it should be "
        f"2026-11 from 2026-10-30 to 2026-10-31"
    )


async def test_salary_periods_endpoint_lists_the_running_month_first(client, db_session: AsyncSession, monkeypatch) -> None:
    from app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "SALARY_CYCLE_ENABLED", True)
    monkeypatch.setattr(settings, "SALARY_DAY_AUTO", False)
    monkeypatch.setattr(settings, "SALARY_DAY", 1)
    monkeypatch.setattr(settings, "SALARY_DETECT_WINDOW_DAYS", 5)
    await _deposits(db_session)

    with time_machine.travel("2026-10-31 12:00:00", tick=False):
        response = await client.get("/api/v1/dashboard/salary-periods", params={"count": 3})
    assert response.status_code == 200, response.text
    newest = response.json()[0]

    assert (newest["key"], newest["from_date"], newest["to_date"]) == ("2026-11", "2026-10-30", "2026-10-31"), (
        f"the dashboard selects the newest salary period; on 31 Oct it shows {newest['key']} "
        f"{newest['from_date']}..{newest['to_date']} (a month that ended before payday) instead of the "
        f"November financial month 2026-10-30..2026-10-31 that holds today's spending"
    )


async def test_without_the_early_deposit_the_month_stays_the_calendar_one(db_session: AsyncSession) -> None:
    """The step forward needs next month's deposit: on 31 October with November's salary not yet paid,
    the running month is still October's, up to today."""
    db_session.add(
        Account(
            id="acc_a13", iban="NL90ABNA0123450013", name="Salary account", balance=0.0,
            currency="EUR", is_active=True, is_manual=False,
        )
    )
    for n, day in enumerate(_PAYDAYS[:2]):
        db_session.add(
            Transaction(
                id=f"sal_a13_{n}", account_id="acc_a13", booking_date=day, value_date=day,
                amount=2500.0, currency="EUR", category_id="cat_salary",
            )
        )
    await db_session.flush()

    period = await salary_cycle.current_period(db_session, salary_day=1, window=5, today=_TODAY)

    assert (period.key, period.from_date, period.to_date) == ("2026-10", date(2026, 10, 1), _TODAY)


async def test_the_month_before_the_early_payday_ends_the_day_before_it(db_session: AsyncSession) -> None:
    """October's financial month, listed second, ends on 29 October: no day is in two periods."""
    await _deposits(db_session)

    periods = await salary_cycle.recent_periods(db_session, salary_day=1, window=5, count=2, today=_TODAY)

    assert [(p.key, p.from_date, p.to_date) for p in periods] == [
        ("2026-11", date(2026, 10, 30), _TODAY),
        ("2026-10", date(2026, 10, 1), date(2026, 10, 29)),
    ]
