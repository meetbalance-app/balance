"""#1829 — a salary paid every two weeks is recognised as recurring income.

WHAT WAS WRONG. The cadence bands the income side shares with the bills run from weekly (5 to 10
days) to monthly (24 to 38 days). A pay every 14 days, the commonest rhythm of a salary in the
United States, fell between them and was not recognised at all.

WHAT HOLDS NOW. Credits every two weeks are the cadence `biweekly`, and their monthly amount is the
year's average: 26 payments over 12 months, 26/12 of one payment, never the two or three that land
in one calendar month. Twice a month on fixed days (24 a year) is another rhythm and is not read as
26 a year. Money here is still float (ADR-0003): compared with a tolerance.
"""

from __future__ import annotations

from collections import Counter
from datetime import date, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.transaction import Transaction
from app.services.recurring_income import detect_recurring_income

PAY = 2000.0


def _credit(id_: str, when: date, name: str = "Acme Payroll Inc") -> Transaction:
    return Transaction(
        id=id_,
        account_id=None,
        booking_date=when,
        amount=PAY,
        currency="EUR",
        counterparty_name=name,
        counterparty_iban=None,
        category_id="cat_salary",
        categorization_source="dictionary",
        is_internal_transfer=False,
        is_manual_override=False,
    )


def _every_other_week(today: date) -> list[date]:
    """A year of paydays every 14 days, the last one three days ago."""
    last = today - timedelta(days=3)
    return [last - timedelta(days=14 * n) for n in range(26)]


async def test_a_salary_every_fourteen_days_is_recurring_income(db_session: AsyncSession) -> None:
    today = today_local()
    paydays = _every_other_week(today)
    for i, day in enumerate(paydays):
        db_session.add(_credit(f"pay{i}", day))
    await db_session.commit()
    # The fixture is what the issue describes: 26 in a year, three in some months.
    assert max(Counter((d.year, d.month) for d in paydays).values()) == 3

    groups = await detect_recurring_income(db_session, reference=today)

    assert [g.label for g in groups] == ["Acme Payroll Inc"]
    salary = groups[0]
    assert salary.cadence == "biweekly"
    assert salary.occurrences == 26
    assert salary.figures is not None
    assert salary.figures.average.amount == Decimal("2000")
    # The year's average, not the count in one month: 26/12 of a payment, rounded once.
    assert salary.figures.monthly_equivalent.amount == Decimal("4333.33")
    assert salary.next_expected_date == max(paydays) + timedelta(days=14)
    assert salary.is_active is True


@pytest.mark.parametrize(
    "days_of_month",
    [(1, 15), (15, 31)],
    ids=["the 1st and the 15th", "the 15th and the month's last day"],
)
async def test_twice_a_month_on_fixed_days_is_not_read_as_every_two_weeks(
    db_session: AsyncSession, days_of_month: tuple[int, int]
) -> None:
    today = today_local()
    paydays: list[date] = []
    year, month = today.year, today.month
    for _ in range(12):
        year, month = (year, month - 1) if month > 1 else (year - 1, 12)
        next_first = date(year + (month == 12), month % 12 + 1, 1)
        last_day = (next_first - timedelta(days=1)).day
        paydays.extend(date(year, month, min(day, last_day)) for day in days_of_month)
    for i, day in enumerate(paydays):
        db_session.add(_credit(f"semi{i}", day, name="Twice Monthly Payroll"))
    await db_session.commit()

    groups = await detect_recurring_income(db_session, reference=today)

    # 24 a year read as 26 would say a month brings 8% more than it does.
    assert all(g.cadence != "biweekly" for g in groups)


async def test_the_endpoint_serves_the_biweekly_cadence(client: AsyncClient, db_session: AsyncSession) -> None:
    for i, day in enumerate(_every_other_week(today_local())):
        db_session.add(_credit(f"pay{i}", day))
    await db_session.commit()

    response = await client.get("/api/v1/dashboard/recurring-income")

    assert response.status_code == 200, response.text
    [row] = response.json()
    assert row["cadence"] == "biweekly"
    assert row["monthly_equivalent"] == pytest.approx(PAY * 26 / 12)
