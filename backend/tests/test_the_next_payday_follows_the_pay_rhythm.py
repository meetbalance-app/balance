"""#1865 — the forecast's ``salary_expected_date`` is the next payday of the salary's own rhythm.

WHAT WAS WRONG. Since #1863 the forecast knows a salary paid every two weeks or twice a month, but
``salary_expected_date`` still stepped one month from the salary day: on the 20th of a month paid
on the 15th and the last day it named the 15th of the next month, and paid every two weeks it named
a day of the month that is no payday at all.

WHAT HOLDS NOW. A salary that comes more than once a month names its next payday by its rhythm
(``recurring_income.paydays_until``); a monthly salary keeps the salary day, as before.
"""

from __future__ import annotations

import calendar
from datetime import date, timedelta

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.timezone import today_local
from app.models.account import Account
from app.models.transaction import Transaction

PAY = 2000.0


@pytest.fixture(autouse=True)
def _salary_cycle_on(db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    """After ``db_session``, whose reset renews the settings object this patches."""
    settings = get_settings()
    monkeypatch.setattr(settings, "SALARY_CYCLE_ENABLED", True)
    monkeypatch.setattr(settings, "SALARY_DAY_AUTO", True)


async def _paid(db: AsyncSession, paydays: list[date]) -> None:
    db.add(
        Account(
            id="acc_pay",
            iban="NL90ABNA0123456781",
            name="Checking",
            balance=5000.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
        )
    )
    await db.flush()
    for i, day in enumerate(paydays):
        db.add(
            Transaction(
                id=f"pay{i}",
                account_id="acc_pay",
                booking_date=day,
                value_date=day,
                amount=PAY,
                currency="EUR",
                counterparty_name="Acme Payroll Inc",
                category_id="cat_salary",
                categorization_source="dictionary",
                is_internal_transfer=False,
                is_manual_override=False,
            )
        )
    await db.commit()


async def _expected(client: AsyncClient) -> str | None:
    response = await client.get("/api/v1/dashboard/forecast")
    assert response.status_code == 200, response.text
    value: str | None = response.json()["salary_expected_date"]
    return value


@time_machine.travel("2026-10-20 12:00:00", tick=False)
async def test_paid_every_two_weeks_the_next_payday_is_two_weeks_after_the_last(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """October 2026 holds the 2nd, the 16th and the 30th; on the 20th the next is the 30th."""
    today = today_local()
    last = today - timedelta(days=4)
    await _paid(db_session, [last - timedelta(days=14 * n) for n in range(27)])

    assert await _expected(client) == (last + timedelta(days=14)).isoformat()


@time_machine.travel("2026-09-20 12:00:00", tick=False)
async def test_paid_on_the_15th_and_the_last_day_the_next_payday_is_the_months_last(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """On the 20th the 15th is in; the next payday is the month's last day, not the 15th after."""
    today = today_local()
    paydays: list[date] = []
    year, month = today.year - 1, today.month
    while (year, month) <= (today.year, today.month):
        last_day = calendar.monthrange(year, month)[1]
        paydays.extend(d for d in (date(year, month, 15), date(year, month, last_day)) if d <= today)
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    await _paid(db_session, paydays)

    month_end = today.replace(day=calendar.monthrange(today.year, today.month)[1])
    assert await _expected(client) == month_end.isoformat()


@time_machine.travel("2026-09-20 12:00:00", tick=False)
async def test_a_monthly_salary_keeps_the_salary_day(client: AsyncClient, db_session: AsyncSession) -> None:
    """Paid on the 25th: on the 20th the next payday is this month's 25th, as before."""
    today = today_local()
    paydays = []
    for back in range(1, 13):
        total = today.year * 12 + today.month - 1 - back
        paydays.append(date(total // 12, total % 12 + 1, 25))
    await _paid(db_session, paydays)

    assert await _expected(client) == today.replace(day=25).isoformat()
