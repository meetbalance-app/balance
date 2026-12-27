"""Audit 13 (#2825, TIME-8): a charge every four weeks is priced as the thirteen payments a year it books.

A gym that bills every 28 days sits in the monthly band (24-38), so its month was
`_MONTHLY_RATIO["monthly"]` = one payment and its year twelve (`annual_cost = monthly_exact * 12`).
It books thirteen times a year: the subscriptions card's monthly equivalent and annual cost, the
forecast's `monthly_recurring` and every total built on them were one payment a year short. The
detector already read it as four-weekly for its next date (a 28-day step); its price now agrees,
13/12 of one payment a month, as a weekly charge is 52/12.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.recurring_expenses import detect_recurring_expenses
from tests.test_engine import _account, _txn

pytestmark = pytest.mark.asyncio

_AMOUNT = Decimal("29.99")
_GYM_IBAN = "NL00GYMS0000002013"


async def _gym(db: AsyncSession, days: list[date], amount: Decimal = _AMOUNT) -> None:
    account = _account("acc_a13_gym", "NL91GYMS0000000013")
    db.add(account)
    for i, day in enumerate(days):
        db.add(_txn(
            f"tx_a13_gym_{i}", account_id=account.id, amount=-float(amount), booking_date=day,
            counterparty_iban=_GYM_IBAN, counterparty_name="Sportschool Noord",
        ))
    await db.flush()


async def _the_gym(db: AsyncSession, today: date):  # noqa: ANN202 - the detector's group type
    groups = await detect_recurring_expenses(db, reference=today)
    return next(g for g in groups if g.counterparty_iban == _GYM_IBAN)


async def test_a_four_weekly_charge_costs_thirteen_payments_a_year(db_session: AsyncSession) -> None:
    first = date(2026, 1, 15)
    await _gym(db_session, [first + timedelta(days=28 * i) for i in range(7)])  # 15 Jan .. 2 Jul 2026

    gym = await _the_gym(db_session, date(2026, 7, 10))
    # Read as the four-weekly charge it is: a 28-day step to the next date, as before.
    assert gym.next_expected_date == first + timedelta(days=28 * 7)
    assert gym.figures is not None
    assert gym.figures.annual_cost.amount == 13 * _AMOUNT
    # 13/12 of 29.99 is 32.4891..., rounded once, a half away from zero.
    assert gym.figures.monthly_equivalent.amount == Decimal("32.49")


async def test_the_annual_cost_is_what_a_year_of_four_weekly_charges_books(db_session: AsyncSession) -> None:
    """A whole calendar year of the charge: 15 January to 17 December 2026 holds thirteen bookings
    28 days apart, and the year's figure is those thirteen, not twelve."""
    first = date(2026, 1, 15)
    year = [first + timedelta(days=28 * i) for i in range(20) if (first + timedelta(days=28 * i)).year == 2026]
    assert len(year) == 13 and year[-1] == date(2026, 12, 17)
    await _gym(db_session, year)

    gym = await _the_gym(db_session, date(2026, 12, 20))
    assert gym.figures is not None
    assert gym.figures.annual_cost.amount == len(year) * _AMOUNT
    assert gym.next_expected_date == date(2027, 1, 14)


async def test_a_monthly_charge_on_a_day_of_the_month_stays_twelve_a_year(db_session: AsyncSession) -> None:
    """A charge on the 15th of every month is monthly, not four-weekly: twelve payments a year, one a
    month, its next one on the 15th."""
    await _gym(db_session, [date(2026, m, 15) for m in range(1, 8)])

    gym = await _the_gym(db_session, date(2026, 7, 20))
    assert gym.cadence == "monthly"
    assert gym.figures is not None
    assert gym.figures.monthly_equivalent.amount == _AMOUNT
    assert gym.figures.annual_cost.amount == 12 * _AMOUNT
    assert gym.next_expected_date == date(2026, 8, 15)


def _last_fridays(first: date, count: int) -> list[date]:
    days = []
    year, month = first.year, first.month
    for _ in range(count):
        day = date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)
        days.append(day - timedelta(days=(day.weekday() - 4) % 7))
        year, month = year + month // 12, month % 12 + 1
    return days


@pytest.mark.parametrize(
    ("days", "today"),
    [
        # A bill of the 1st booked on the next working day: gaps of 28 and 29, a median that rounds
        # to 28, over too short a history to say four weeks.
        ([date(2025, 2, 3), date(2025, 3, 3), date(2025, 4, 1)], date(2025, 4, 10)),
        # A charge on the first working day after a weekend: gaps of 29 and 28.
        ([date(2026, 1, 7), date(2026, 2, 5), date(2026, 3, 5)], date(2026, 3, 10)),
        # The last Friday of each month: gaps of 28 and 35, a median of 28 for good; twelve a year.
        (_last_fridays(date(2025, 6, 1), 12), date(2026, 6, 1)),
    ],
    ids=["three-bookings-across-february", "first-working-day", "last-friday-of-the-month"],
)
async def test_a_monthly_bill_a_median_of_28_days_does_not_make_four_weekly_stays_twelve_a_year(
    db_session: AsyncSession, days: list[date], today: date
) -> None:
    """A median of 28 days alone is no charge every four weeks: a monthly bill over a short history
    across February, or on a weekday of the month, keeps twelve payments a year. Four weeks takes at
    least four gaps of about 28 days and none of five weeks (``_every_four_weeks``)."""
    await _gym(db_session, days)

    gym = await _the_gym(db_session, today)
    assert gym.figures is not None
    assert gym.figures.monthly_equivalent.amount == _AMOUNT
    assert gym.figures.annual_cost.amount == 12 * _AMOUNT


async def test_a_four_weekly_charges_year_ago_level_is_thirteen_twelfths_too(db_session: AsyncSession) -> None:
    """The year-ago monthly level is the price then at the same month's ratio: 13/12 of 25.00 a month
    a year ago, beside 13/12 of 29.99 now, so the trend compares like with like."""
    first = date(2025, 1, 2)
    days = [first + timedelta(days=28 * i) for i in range(20)]  # 2 Jan 2025 .. 10 Jun 2026
    db_session.add(_account("acc_a13_gym", "NL91GYMS0000000013"))
    for i, day in enumerate(days):
        amount = Decimal("25.00") if day < date(2025, 9, 1) else _AMOUNT
        db_session.add(_txn(
            f"tx_a13_gym_{i}", account_id="acc_a13_gym", amount=-float(amount), booking_date=day,
            counterparty_iban=_GYM_IBAN, counterparty_name="Sportschool Noord",
        ))
    await db_session.flush()

    gym = await _the_gym(db_session, date(2026, 6, 20))
    assert gym.figures is not None
    assert gym.figures.annual_cost.amount == 13 * _AMOUNT
    assert gym.figures.monthly_equivalent_year_ago is not None
    assert gym.figures.monthly_equivalent_year_ago.amount == Decimal("27.08")  # 13/12 x 25.00 = 27.0833
