"""#1863 — a salary twice a month is recurring income, and the salary cycle and the forecast know
both rhythms of a pay that comes more than once a month.

WHAT WAS WRONG. A salary on two fixed days of the month (the 15th and the last day, or the 1st and
the 15th: 24 a year, common in the United States) was not recognised as recurring income at all:
its gaps of 13 to 17 days fell between the weekly and the monthly band, and #1829's pay every two
weeks asks for a median of at most 14.5. The salary cycle took the median of every salary day, which
for two paydays a month lies between them (the 22nd for the 15th and the last day): its window then
reached the last day in February only, and that month started on the 28th instead of the 15th. The
forecast projected the usual month, two paydays, also in a month that holds three paydays of a pay
every two weeks.

WHAT HOLDS NOW. Twice a month on fixed days is the cadence `semimonthly`, worth 2 × the payment a
month and 24 a year, its next credit the day of the one before the last, a month on. The salary
cycle takes the day of each month's FIRST salary deposit when the salary lands more than once a
month, so a salary month starts on the month's first payday. The forecast counts each payday still
to come this month of a pay that comes more than once a month. Money here is still float
(ADR-0003): compared with a tolerance.
"""

from __future__ import annotations

import calendar
from datetime import date, timedelta
from decimal import Decimal

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.core.timezone import today_local
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import salary_cycle
from app.services.forecast import ForecastInBase, MonthlyCashflowInBase, build_forecast_in_base
from app.services.recurring_income import (
    IncomeFigures,
    RecurringIncomeGroup,
    detect_recurring_income,
    paydays_until,
)

PAY = 2000.0


async def _account(db: AsyncSession) -> None:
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


def _credit(id_: str, when: date, name: str = "Acme Payroll Inc") -> Transaction:
    return Transaction(
        id=id_,
        account_id="acc_pay",
        booking_date=when,
        value_date=when,
        amount=PAY,
        currency="EUR",
        counterparty_name=name,
        category_id="cat_salary",
        categorization_source="dictionary",
        is_internal_transfer=False,
        is_manual_override=False,
    )


def _on_days(days_of_month: tuple[int, int], *, since: date, until: date) -> list[date]:
    """Every date from ``since`` to ``until`` that falls on one of the two days; a day past the
    month's end is its last day (31 is the last day of every month)."""
    paydays: list[date] = []
    year, month = since.year, since.month
    while date(year, month, 1) <= until:
        last = calendar.monthrange(year, month)[1]
        paydays.extend(
            day for day in (date(year, month, min(d, last)) for d in days_of_month) if since <= day <= until
        )
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return sorted(paydays)


async def _paid(db: AsyncSession, paydays: list[date]) -> None:
    await _account(db)
    for i, day in enumerate(paydays):
        db.add(_credit(f"pay{i}", day))
    await db.commit()


_TWICE = pytest.mark.parametrize(
    "days_of_month",
    [(15, 31), (1, 15)],
    ids=["the 15th and the month's last day", "the 1st and the 15th"],
)


# ── Recurring income ────────────────────────────────────────────────────────────────────────────


@_TWICE
async def test_a_salary_twice_a_month_is_recurring_income(
    db_session: AsyncSession, days_of_month: tuple[int, int]
) -> None:
    """THE ACCEPTANCE LINE: recognised, and worth 2 × the payment a month."""
    await _recognised_twice_a_month(db_session, days_of_month)


@time_machine.travel("2026-10-15 12:00:00", tick=False)
@_TWICE
async def test_on_the_15th_of_a_month_of_31_days_the_next_payday_is_still_found(
    db_session: AsyncSession, days_of_month: tuple[int, int]
) -> None:
    """The longest gap of the pattern: from the 15th of a month of 31 days the next 1st is 17 days
    on. The acceptance line above looked only 16 days ahead, so it failed on that day alone."""
    await _recognised_twice_a_month(db_session, days_of_month)


async def _recognised_twice_a_month(db_session: AsyncSession, days_of_month: tuple[int, int]) -> None:
    today = today_local()
    paydays = _on_days(days_of_month, since=today - timedelta(days=364), until=today)
    await _paid(db_session, paydays)

    groups = await detect_recurring_income(db_session, reference=today)

    [salary] = groups
    assert salary.cadence == "semimonthly"
    assert salary.occurrences == len(paydays)
    assert salary.figures is not None
    assert salary.figures.monthly_equivalent.amount == 2 * 2000
    # 24 a year, not 365 over a median step of 14 or 15 days.
    assert salary.figures.annual.amount == 24 * 2000
    # The next payday of the pattern, the month's last day kept as the last day. It is at most 17
    # days on (the 15th to the next 1st), so a month ahead always holds it.
    [next_payday] = _on_days(days_of_month, since=today + timedelta(days=1), until=today + timedelta(days=31))[:1]
    assert salary.next_expected_date == next_payday
    assert salary.is_active is True


async def test_every_two_weeks_is_still_biweekly(db_session: AsyncSession) -> None:
    """The twice-a-month rule comes after #1829's and does not take a pay every 14 days."""
    today = today_local()
    await _paid(db_session, [today - timedelta(days=3 + 14 * n) for n in range(26)])

    [salary] = await detect_recurring_income(db_session, reference=today)

    assert salary.cadence == "biweekly"
    assert salary.figures is not None
    assert salary.figures.monthly_equivalent.amount == Decimal("4333.33")


async def test_the_endpoint_serves_the_semimonthly_cadence(client: AsyncClient, db_session: AsyncSession) -> None:
    today = today_local()
    await _paid(db_session, _on_days((15, 31), since=today - timedelta(days=364), until=today))

    response = await client.get("/api/v1/dashboard/recurring-income")

    assert response.status_code == 200, response.text
    [row] = response.json()
    assert row["cadence"] == "semimonthly"
    assert row["monthly_equivalent"] == pytest.approx(2 * PAY)


# ── The salary cycle ────────────────────────────────────────────────────────────────────────────


def _whole_months_before(today: date, count: int) -> list[tuple[int, int]]:
    """The ``count`` calendar months before today's, oldest first."""
    total = today.year * 12 + today.month - 1
    return [((total - n) // 12, (total - n) % 12 + 1) for n in range(count, 0, -1)]


async def _salary_months(db: AsyncSession, today: date) -> list[salary_cycle.SalaryPeriod]:
    day, window = await salary_cycle.resolve_anchor(
        db, salary_day=25, salary_detect_window=5, salary_day_auto=True, today=today
    )
    return [
        await salary_cycle.period_for_month(db, year, month, salary_day=day, window=window, today=today)
        for year, month in _whole_months_before(today, 11)
    ]


@_TWICE
async def test_twice_a_month_the_salary_month_starts_on_the_months_first_payday(
    db_session: AsyncSession, days_of_month: tuple[int, int]
) -> None:
    today = today_local()
    paydays = _on_days(days_of_month, since=today - timedelta(days=430), until=today)
    await _paid(db_session, paydays)

    months = await _salary_months(db_session, today)

    first = min(days_of_month)
    for period in months:
        assert period.anchor == date(period.anchor.year, period.anchor.month, first), period
        assert period.anchor.strftime("%Y-%m") == period.key, period
        # It holds that month's two paydays, and the next month's first starts the next one.
        held = [day for day in paydays if period.from_date <= day <= period.to_date]
        assert len(held) == 2, (period, held)
    for earlier, later in zip(months, months[1:], strict=False):
        assert later.from_date == earlier.to_date + timedelta(days=1)


async def test_every_two_weeks_each_salary_month_starts_on_a_payday(db_session: AsyncSession) -> None:
    """Four or six weeks: two paydays, or three in a month that holds three, never one or four."""
    today = today_local()
    paydays = [today - timedelta(days=3 + 14 * n) for n in range(31)]
    await _paid(db_session, paydays)

    months = await _salary_months(db_session, today)

    for period in months:
        assert period.from_date in paydays, period
        held = [day for day in paydays if period.from_date <= day <= period.to_date]
        assert len(held) in (2, 3), (period, held)
    for earlier, later in zip(months, months[1:], strict=False):
        assert later.from_date == earlier.to_date + timedelta(days=1)


# ── The forecast ────────────────────────────────────────────────────────────────────────────────


async def _forecast(client: AsyncClient) -> dict[str, float]:
    response = await client.get("/api/v1/dashboard/forecast")
    assert response.status_code == 200, response.text
    body: dict[str, float] = response.json()
    return body


async def _ledger_from(db: AsyncSession, first_day: date) -> None:
    """A small expense on the ledger's first day, so the months after it are whole (#763)."""
    db.add(
        Transaction(
            id="first_row",
            account_id="acc_pay",
            booking_date=first_day,
            value_date=first_day,
            amount=-10.0,
            currency="EUR",
            counterparty_iban="NL00EXTERN0000099",
        )
    )
    await db.commit()


@time_machine.travel("2026-10-20 12:00:00", tick=False)
async def test_the_forecast_expects_the_third_payday_of_a_month_that_holds_three(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Paid every 14 days, October 2026 holds the 2nd, the 16th and the 30th. On the 20th two are
    in; the usual month of the last six is two paydays, so the old projection stopped there."""
    today = today_local()
    third = today + timedelta(days=10)
    paydays = [third - timedelta(days=14 * n) for n in range(1, 28)]
    assert [day for day in paydays if (day.year, day.month) == (today.year, today.month)] == [
        today - timedelta(days=4),
        today - timedelta(days=18),
    ]
    await _paid(db_session, paydays)
    await _ledger_from(db_session, date(today.year - 1, today.month, 1))

    data = await _forecast(client)

    assert data["actual_income"] == pytest.approx(2 * PAY)
    assert data["baseline_income"] == pytest.approx(2 * PAY)
    assert data["projected_income"] == pytest.approx(3 * PAY)
    assert data["expected_income_remaining"] == pytest.approx(PAY)


@time_machine.travel("2026-09-20 12:00:00", tick=False)
async def test_the_forecast_expects_the_second_payday_of_a_salary_twice_a_month(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Paid on the 15th and the last day: on the 20th one is in and the 30th is still to come."""
    today = today_local()
    paydays = _on_days((15, 31), since=today - timedelta(days=380), until=today)
    await _paid(db_session, paydays)
    await _ledger_from(db_session, date(today.year - 1, today.month, 1))

    data = await _forecast(client)

    assert data["actual_income"] == pytest.approx(PAY)
    assert data["projected_income"] == pytest.approx(2 * PAY)
    assert data["expected_income_remaining"] == pytest.approx(PAY)


def _group(cadence: str, *, last: date, due: date, amount: float | None = PAY) -> RecurringIncomeGroup:
    payment = None if amount is None else _eur(amount)
    return RecurringIncomeGroup(
        key_kind="name",
        key_value="acme payroll",
        label="Acme Payroll",
        counterparty_iban=None,
        category_id="cat_salary",
        category_name="Salary",
        cadence=cadence,
        occurrences=24,
        first_date=last - timedelta(days=365),
        last_date=last,
        next_expected_date=due,
        is_active=True,
        confidence=1.0,
        figures=None if payment is None else IncomeFigures(payment, payment, payment, payment),
    )


def test_the_paydays_still_to_come_this_month() -> None:
    month_end = date(2026, 10, 31)
    # Twice a month on the 15th and the last day: the two days take turns, the last day kept.
    semi = _group("semimonthly", last=date(2026, 9, 30), due=date(2026, 10, 15))
    assert paydays_until(semi, today=date(2026, 10, 1), until=month_end) == [date(2026, 10, 15), date(2026, 10, 31)]
    assert paydays_until(semi, today=date(2026, 10, 1), until=date(2026, 11, 30)) == [
        date(2026, 10, 15),
        date(2026, 10, 31),
        date(2026, 11, 15),
        date(2026, 11, 30),
    ]
    # Every two weeks: one step of 14 days after another.
    bi = _group("biweekly", last=date(2026, 10, 2), due=date(2026, 10, 16))
    assert paydays_until(bi, today=date(2026, 10, 5), until=month_end) == [date(2026, 10, 16), date(2026, 10, 30)]
    # A payday that has come without the credit is still due for less than one step, as a bill is.
    assert paydays_until(bi, today=date(2026, 10, 18), until=month_end) == [date(2026, 10, 16), date(2026, 10, 30)]
    assert paydays_until(bi, today=date(2026, 10, 30), until=month_end) == []
    # A monthly salary is the usual month's, which the baseline already holds.
    monthly = _group("monthly", last=date(2026, 9, 25), due=date(2026, 10, 25))
    assert paydays_until(monthly, today=date(2026, 10, 5), until=month_end) == []


def _eur(amount: float) -> Money:
    return Money(Decimal(repr(amount)), "EUR")


def _october_fifth(rhythm: RecurringIncomeGroup) -> ForecastInBase:
    """The forecast on 5 October, one pay in, three months of two pays behind it."""
    return build_forecast_in_base(
        base="EUR",
        reference=date(2026, 10, 5),
        history=[MonthlyCashflowInBase(2026, m, _eur(2 * PAY), _eur(1000.0)) for m in (7, 8, 9)],
        current_income=_eur(PAY),
        current_expenses=_eur(100.0),
        current_net_worth=_eur(10000.0),
        upcoming_fixed=_eur(0.0),
        monthly_recurring=_eur(0.0),
        income_rhythms=[rhythm],
    )


def test_a_payday_whose_amount_is_withheld_withholds_the_projected_income() -> None:
    withheld = _group("biweekly", last=date(2026, 10, 2), due=date(2026, 10, 16), amount=None)

    assert _october_fifth(withheld).projected_income is None
    # Nothing still to come in the month: nothing withheld either.
    done = _october_fifth(_group("biweekly", last=date(2026, 10, 2), due=date(2026, 11, 16), amount=None))
    assert done.projected_income == _eur(2 * PAY)
