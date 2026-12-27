"""Audit (finance, helper C, #2826 APP-12): a monthly pay's next expected date keeps its usual day.

Stepped a month on from the booking day, a pay on the month's last day drifted to the 28th after
February and to the 30th after a 30-day month, and a pay on the 25th that a weekend moved to Friday
the 23rd was next expected on the 23rd. It now steps from the pay's usual day of the month, as a
bill's next date does (``recurring_expenses._usual_day``, #2006).
"""
from __future__ import annotations

import calendar
from datetime import date, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.recurring_income import detect_recurring_income

pytestmark = pytest.mark.asyncio

PAY = 2000.0
_CLOSED = {(1, 1), (12, 25), (12, 26)}


def _working_day_before(day: date) -> date:
    """The employer pays on the working day before a weekend or a bank holiday."""
    while day.weekday() >= 5 or (day.month, day.day) in _CLOSED:
        day -= timedelta(days=1)
    return day


def _last_day(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def _months_back(today: date, count: int) -> list[tuple[int, int]]:
    """The ``count`` months before ``today``'s, oldest first."""
    months = []
    for back in range(count, 0, -1):
        total = today.year * 12 + today.month - 1 - back
        months.append((total // 12, total % 12 + 1))
    return months


async def _paid(db: AsyncSession, days: list[date]) -> None:
    db.add(Account(
        id="acc_pay", iban="NL90AUDI0123456781", name="Checking", balance=5000.0, currency="EUR",
        is_active=True, is_manual=False, is_own_account=True,
    ))
    await db.flush()
    for i, day in enumerate(sorted(days)):
        db.add(Transaction(
            id=f"pay{i:03d}", account_id="acc_pay", booking_date=day, value_date=day, amount=PAY,
            currency="EUR", counterparty_name="Acme Payroll BV", counterparty_iban="NL55ACME0000000001",
            category_id="cat_salary", is_internal_transfer=False, is_manual_override=False,
        ))
    await db.commit()


async def _the_pay(db: AsyncSession, today: date):  # noqa: ANN202 - the detector's group type
    groups = [g for g in await detect_recurring_income(db, reference=today) if g.label]
    assert len(groups) == 1, [(g.label, g.cadence) for g in groups]
    return groups[0]


@pytest.mark.parametrize(
    ("today", "expected"),
    [
        # After Sunday 28 February 2027's pay (booked on that day), the next last day is 31 March.
        (date(2027, 3, 5), date(2027, 3, 31)),
        # After 30 April 2027, the next last day is 31 May.
        (date(2027, 5, 3), date(2027, 5, 31)),
    ],
    ids=["after-february", "after-a-30-day-month"],
)
async def test_a_monthly_pay_on_the_last_day_is_next_expected_on_the_next_last_day(
    db_session: AsyncSession, today: date, expected: date
) -> None:
    await _paid(db_session, [_last_day(y, m) for y, m in _months_back(today, 12)])

    group = await _the_pay(db_session, today)
    assert group.cadence == "monthly"
    assert group.next_expected_date == expected


async def test_a_monthly_pay_on_the_25th_after_a_weekend_moved_it_is_next_expected_on_the_25th(
    db_session: AsyncSession,
) -> None:
    """Paid on the 25th, on the Friday before a weekend: Sunday 25 October 2026 came on Friday 23
    October. The next pay is due on Wednesday 25 November."""
    today = date(2026, 11, 2)
    nominal = [date(2025, m, 25) for m in range(11, 13)] + [date(2026, m, 25) for m in range(1, 11)]
    await _paid(db_session, [_working_day_before(n) for n in nominal])

    group = await _the_pay(db_session, today)
    assert group.cadence == "monthly"
    assert group.last_date == date(2026, 10, 23)
    assert group.next_expected_date == date(2026, 11, 25)


async def test_a_last_day_pay_after_a_weekend_moved_november_is_next_expected_on_31_december(
    db_session: AsyncSession,
) -> None:
    """Paid on the month's last day, on the Friday before a weekend: Sunday 30 November 2025 came on
    Friday 28 November. Stepped from the booking day the next pay fell on 28 December, a Sunday
    three days early; its usual day puts it on 31 December."""
    today = date(2025, 12, 1)
    await _paid(db_session, [_working_day_before(_last_day(y, m)) for y, m in _months_back(today, 12)])

    group = await _the_pay(db_session, today)
    assert group.cadence == "monthly"
    assert group.last_date == date(2025, 11, 28)
    assert group.next_expected_date == date(2025, 12, 31)
