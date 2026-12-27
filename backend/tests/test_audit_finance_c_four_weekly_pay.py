"""A salary paid every four weeks is a rhythm of its own, not a monthly pay (#2826, APP-13).

Thirteen pays a year, 28 days apart (the Dutch "4-wekelijks"), fell in the monthly band of the
cadence bands, so the forecast counted one payday in the month that holds two, and the monthly
equivalent was one payment where it is 13/12 of one.
"""
from __future__ import annotations

import calendar
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.recurring_income import detect_recurring_income

pytestmark = pytest.mark.asyncio

PAY = 2000.0


def _working_day_before(day: date) -> date:
    """The employer pays on the working day before a weekend or New Year's Day."""
    while day.weekday() >= 5 or (day.month, day.day) in {(1, 1), (12, 25), (12, 26)}:
        day -= timedelta(days=1)
    return day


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


async def test_a_pay_every_four_weeks_is_expected_twice_in_the_month_that_holds_two(
    client, db_session: AsyncSession  # noqa: ANN001 - the conftest's httpx client
) -> None:
    """Paid every four weeks on a Friday (13 a year, a common Dutch rhythm): Friday 2 January 2026
    and Friday 30 January 2026 are both in January. On Monday 5 January one pay is in and one is
    still to come, as a pay every two weeks expects the third payday of a month that holds three."""
    import time_machine

    today = date(2026, 1, 5)
    paydays = [date(2026, 1, 2) - timedelta(days=28 * n) for n in range(14)]
    await _paid(db_session, paydays)
    db_session.add(Transaction(
        id="first_row", account_id="acc_pay", booking_date=date(2024, 12, 1), value_date=date(2024, 12, 1),
        amount=-10.0, currency="EUR", counterparty_iban="NL00EXTERN0000099",
    ))
    await db_session.commit()
    group = await _the_pay(db_session, today)
    seen = (group.cadence, group.next_expected_date, group.figures.monthly_equivalent if group.figures else None)

    with time_machine.travel("2026-01-05 12:00:00", tick=False):
        response = await client.get("/api/v1/dashboard/forecast")
    assert response.status_code == 200, response.text
    data = response.json()

    assert data["actual_income"] == pytest.approx(PAY)
    assert (data["expected_income_remaining"], data["projected_income"]) == (
        pytest.approx(PAY), pytest.approx(2 * PAY)
    ), f"read as (cadence, next expected, a month): {seen}"
    # 13 a year: a month is 13/12 of one pay, and the next is four weeks on.
    assert seen[:2] == ("fourweekly", date(2026, 1, 30))
    assert seen[2] is not None and seen[2].amount == pytest.approx(Decimal("2166.67"))


async def test_a_pay_on_a_working_day_of_the_month_is_monthly_over_a_short_history(
    db_session: AsyncSession,
) -> None:
    """Paid on the 4th working day: 7 January, 5 February and 5 March 2026, 29 and 28 days apart, as
    a 90-day bank link shows it. Two gaps say nothing of four weeks: it stays monthly (review)."""
    await _paid(db_session, [date(2026, 1, 7), date(2026, 2, 5), date(2026, 3, 5)])
    group = await _the_pay(db_session, date(2026, 3, 10))
    assert group.cadence == "monthly"


async def test_a_pay_on_the_last_friday_of_the_month_is_monthly(db_session: AsyncSession) -> None:
    """The last Friday of each month, 28 or 35 days apart: a monthly pay, never four-weekly (review)."""
    fridays = []
    for year, month in [(2025, m) for m in range(4, 13)] + [(2026, m) for m in range(1, 4)]:
        day = date(year, month, calendar.monthrange(year, month)[1])
        while day.weekday() != 4:
            day -= timedelta(days=1)
        fridays.append(day)
    await _paid(db_session, fridays)
    group = await _the_pay(db_session, date(2026, 4, 2))
    assert group.cadence == "monthly"


async def test_a_pay_on_the_4th_working_day_over_half_a_year_is_monthly(
    client, db_session: AsyncSession  # noqa: ANN001 - the conftest's httpx client
) -> None:
    """Six credits on the 4th working day of January to June 2021, 28, 28, 35, 28 and 29 days apart:
    one pay comes in July, not two (review)."""
    import time_machine

    await _paid(db_session, [date(2021, 1, 7), date(2021, 2, 4), date(2021, 3, 4), date(2021, 4, 8),
                             date(2021, 5, 6), date(2021, 6, 4)])
    db_session.add(Transaction(
        id="first_row", account_id="acc_pay", booking_date=date(2020, 12, 1), value_date=date(2020, 12, 1),
        amount=-10.0, currency="EUR", counterparty_iban="NL00EXTERN0000099",
    ))
    await db_session.commit()
    group = await _the_pay(db_session, date(2021, 7, 1))
    assert group.cadence == "monthly"
    with time_machine.travel("2021-07-01 12:00:00", tick=False):
        response = await client.get("/api/v1/dashboard/forecast")
    assert response.status_code == 200, response.text
    assert response.json()["projected_income"] == pytest.approx(PAY)
