"""A pay twice a month whose payday a weekend moved: the forecast counts the paydays still to come
from the paydays, not from the days the bank booked (#2826, APP-11).

The detector reads such a pay (``_twice_a_month``: "12 to 19 where a weekend moved a payday"), and
the forecast counts its paydays still to come this month (``paydays_until``, #1863). Both turns
stepped a month on from the BOOKING day, so a moved payday stayed moved: Sunday 1 March paid on
Friday 27 February made 27 March a payday, and Saturday 31 October paid on Monday 2 November left
30 November out.
"""
from __future__ import annotations

import calendar
from datetime import date, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.recurring_income import detect_recurring_income, paydays_until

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


async def test_a_pay_on_the_1st_and_15th_moved_before_a_weekend_comes_once_more_in_march_2026(
    db_session: AsyncSession,
) -> None:
    """Paid on the 1st and the 15th, on the Friday before when the day is a weekend. Sunday 1 March
    2026 was paid on Friday 27 February, Sunday 15 March is paid on Friday 13 March, and 1 April is a
    Wednesday: on Monday 2 March one payday is still to come in March, not two."""
    today = date(2026, 3, 2)
    nominal = [date(y, m, d) for y, m in [(2025, mm) for mm in range(3, 13)] + [(2026, 1), (2026, 2), (2026, 3)]
               for d in (1, 15)]
    await _paid(db_session, [p for p in (_working_day_before(n) for n in nominal) if p <= today])

    group = await _the_pay(db_session, today)
    assert group.cadence == "semimonthly"
    month_end = date(2026, 3, 31)
    due = paydays_until(group, today=today, until=month_end)
    assert len(due) == 1, f"paydays still to come in March 2026: {due}"


def _working_day_after(day: date) -> date:
    """A payment due on a weekend or a bank holiday is booked on the next working day."""
    while day.weekday() >= 5 or (day.month, day.day) in {(1, 1), (12, 25), (12, 26)}:
        day += timedelta(days=1)
    return day


async def test_the_forecast_expects_both_paydays_left_in_a_month_a_weekend_moved_a_pay_into(
    client, db_session: AsyncSession  # noqa: ANN001 - the conftest's httpx client
) -> None:
    """Paid on the 15th and the last day, booked on the next working day when the day is a weekend:
    Saturday 31 October 2026 lands on Monday 2 November, Sunday 15 November on Monday the 16th, and
    Monday 30 November on its day. On Tuesday 3 November one pay is in and two are still to come:
    November brings 3 x 2,000.00."""
    import time_machine

    nominal = []
    for year, month in [(2025, m) for m in range(9, 13)] + [(2026, m) for m in range(1, 12)]:
        nominal += [date(year, month, 15), date(year, month, calendar.monthrange(year, month)[1])]
    today = date(2026, 11, 3)
    await _paid(db_session, [d for d in (_working_day_after(n) for n in nominal) if d <= today])
    db_session.add(Transaction(
        id="first_row", account_id="acc_pay", booking_date=date(2025, 9, 1), value_date=date(2025, 9, 1),
        amount=-10.0, currency="EUR", counterparty_iban="NL00EXTERN0000099",
    ))
    await db_session.commit()
    group = await _the_pay(db_session, today)
    assert (group.cadence, group.last_date) == ("semimonthly", date(2026, 11, 2))
    left = paydays_until(group, today=today, until=date(2026, 11, 30))

    with time_machine.travel("2026-11-03 12:00:00", tick=False):
        response = await client.get("/api/v1/dashboard/forecast")
    assert response.status_code == 200, response.text
    data = response.json()

    assert data["actual_income"] == pytest.approx(PAY)
    assert (data["expected_income_remaining"], data["projected_income"]) == (
        pytest.approx(2 * PAY), pytest.approx(3 * PAY)
    ), f"paydays counted still to come in November: {left}"


async def test_a_payday_counts_in_the_month_it_books_in(
    client, db_session: AsyncSession  # noqa: ANN001 - the conftest's httpx client
) -> None:
    """The 15th and the last day, booked on the next working day (review): Saturday 31 January 2026
    books on Monday 2 February, Sunday 15 February on Monday the 16th, and Saturday 28 February on
    Monday 2 March. On Tuesday 3 February one pay is in and one is still to come in February."""
    import time_machine

    nominal = []
    for year, month in [(2025, m) for m in range(1, 13)] + [(2026, 1), (2026, 2)]:
        nominal += [date(year, month, 15), date(year, month, calendar.monthrange(year, month)[1])]
    today = date(2026, 2, 3)
    await _paid(db_session, [d for d in (_working_day_after(n) for n in nominal) if d <= today])
    group = await _the_pay(db_session, today)
    assert paydays_until(group, today=today, until=date(2026, 2, 28)) == [date(2026, 2, 16)]

    with time_machine.travel("2026-02-03 12:00:00", tick=False):
        response = await client.get("/api/v1/dashboard/forecast")
    assert response.status_code == 200, response.text
    assert response.json()["projected_income"] == pytest.approx(2 * PAY)


@pytest.mark.parametrize("missed", [date(2026, 6, 1), date(2026, 4, 15), date(2026, 3, 2)])
async def test_one_missed_pay_does_not_turn_the_weekend_move_around(db_session: AsyncSession, missed: date) -> None:
    """Pay on the 1st and the 15th, a closed day paid on the next working day, one pay missed:
    the move is still read as later, so Saturday 1 August books Monday 3 August, in August, and
    July has only the 15th still to come on 2 July."""

    def after(day: date) -> date:
        while day.weekday() >= 5 or (day.month, day.day) in {(1, 1), (12, 25), (12, 26)}:
            day += timedelta(days=1)
        return day

    today = date(2026, 7, 2)
    db_session.add(Account(id="acc_pay", iban="NL90AUDI0123456781", name="Checking", balance=5000.0,
                           currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    await db_session.flush()
    nominal = [date(y, m, d) for y in (2025, 2026) for m in range(1, 13) for d in (1, 15)]
    days = sorted(x for x in (after(n) for n in nominal) if x <= today and x != missed)
    for i, d in enumerate(days):
        db_session.add(Transaction(id=f"pay{i:03d}", account_id="acc_pay", booking_date=d, value_date=d,
                                   amount=2000.0, currency="EUR", counterparty_name="Acme Payroll BV",
                                   counterparty_iban="NL55ACME0000000001", is_internal_transfer=False))
    await db_session.commit()

    group = next(g for g in await detect_recurring_income(db_session, reference=today) if g.cadence == "semimonthly")
    assert group.turn_shift == 1
    assert paydays_until(group, today=today, until=date(2026, 7, 31)) == [date(2026, 7, 15)]
