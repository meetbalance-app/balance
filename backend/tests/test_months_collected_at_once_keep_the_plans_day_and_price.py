"""Readings left after #2777 (#2784): months collected at once, and two purchases after a rise.

- After months collected at once the next date came from the catch-up's or a fee's own day, and with
  no fee after it the catch-up was the price of every coming bill (a weekly 7.99 plan: 23.97 a week).
  The catch-up paid the plan's next steps: the next date is a step after the last of them, at the
  plan's price.
- An exact weekly 2x (15.98) fell inside the plan's band and read as a new weekly price.
- The cluster pre-step of #2777 measured only its last booking, so a second purchase after a rise
  kept the first one as the plan's payment.

Each case is measured as what Safe to spend sets aside for the rest of the month (`bills_due` until
month-end, each bill at `projected_bill`, as the dashboard does) against what it should.
"""

from __future__ import annotations

import calendar
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.recurring_expenses import bills_due, detect_recurring_expenses, projected_bill
from tests.test_engine import _account, _txn

pytestmark = pytest.mark.asyncio

# 7.99 every Monday, 5 January to 6 April 2026.
_WEEKLY = [(date(2026, 1, 5) + timedelta(weeks=n), "7.99") for n in range(14)]
# 7.99 on the 5th, June 2025 to January 2026.
_MONTHLY = [(date(2025, m, 5), "7.99") for m in range(6, 13)] + [(date(2026, 1, 5), "7.99")]
# 7.99 on the 5th, June 2025 to March 2026, then the rise: 17.99 on 5 April.
_OLD_PRICE = [*_MONTHLY, (date(2026, 2, 5), "7.99"), (date(2026, 3, 5), "7.99")]
_RISE = (date(2026, 4, 5), "17.99")


async def _series(db: AsyncSession, tag: str, iban: str, rows: list[tuple[date, str]]) -> None:
    account = _account(f"acc_2784_{tag}", f"NL00TEST000{tag}")
    db.add(account)
    await db.flush()
    for i, (booked, amount) in enumerate(rows):
        db.add(
            _txn(
                f"{tag}_2784_{i}", account.id, amount=-float(amount), booking_date=booked,
                counterparty_iban=iban, counterparty_name="Netflix",
            )
        )
    await db.flush()


async def _set_aside(db: AsyncSession, iban: str, today: date, *, has_profile: bool = False) -> Decimal:
    """What Safe to spend sets aside for this plan from today to month-end."""
    month_end = date(today.year, today.month, calendar.monthrange(today.year, today.month)[1])
    groups = await detect_recurring_expenses(db, reference=today, active_only=True)
    total = Decimal(0)
    for group in groups:
        if group.key_value != iban:
            continue
        for bill, _day in bills_due(group, today=today, until=month_end):
            price = projected_bill(bill, has_profile=has_profile)
            assert price is not None
            total += price.amount
    return total


@pytest.mark.parametrize("has_profile", [False, True])
async def test_a_weekly_double_catch_up_beside_a_fee_keeps_the_plans_mondays(
    db_session: AsyncSession, has_profile: bool
) -> None:
    """The last 7.99 on Monday 6 April, 16.10 (two weeks at once) on Friday 17 April and a 2.00 fee on
    Sunday 19 April. The 16.10 paid 13 and 20 April, so on 1 May 7.99 is set aside for the overdue
    27 April and the four Mondays of May: 39.95. Main set aside 47.94 from the fee's Sunday, and with a
    profile for the charge the fee itself, 2.00 six times."""
    iban = "NL00FLIX0000027841"
    await _series(db_session, "27841", iban, [*_WEEKLY, (date(2026, 4, 17), "16.10"), (date(2026, 4, 19), "2.00")])

    assert await _set_aside(db_session, iban, date(2026, 5, 1), has_profile=has_profile) == Decimal("39.95")
    group = next(g for g in await detect_recurring_expenses(db_session, reference=date(2026, 5, 1)) if g.key_value == iban)
    assert group.last_date == date(2026, 4, 19)
    assert group.next_expected_date == date(2026, 4, 27)


async def test_a_weekly_catch_up_with_no_fee_sets_the_plans_price_aside(db_session: AsyncSession) -> None:
    """The last 7.99 on Monday 6 April, then 23.97 (three weeks at once) on Saturday 25 April, no fee.
    It paid 13, 20 and 27 April: on 1 May the four Mondays of May are set aside at 7.99, 31.96. Main
    took the catch-up for the price and set aside 23.97 for each of five Saturdays: 119.85."""
    iban = "NL00FLIX0000027842"
    await _series(db_session, "27842", iban, [*_WEEKLY, (date(2026, 4, 25), "23.97")])

    assert await _set_aside(db_session, iban, date(2026, 5, 1)) == Decimal("31.96")


async def test_a_monthly_catch_up_with_no_fee_sets_the_plans_price_aside(db_session: AsyncSession) -> None:
    """The last 7.99 on 5 January, then 23.97 (three months at once) on 3 April, no fee. On 1 May 7.99
    is set aside for 5 May; main set aside the 23.97."""
    iban = "NL00FLIX0000027843"
    await _series(db_session, "27843", iban, [*_MONTHLY, (date(2026, 4, 3), "23.97")])

    assert await _set_aside(db_session, iban, date(2026, 5, 1)) == Decimal("7.99")


async def test_a_monthly_catch_up_beside_a_fee_with_a_profile_sets_the_plans_price_aside(
    db_session: AsyncSession,
) -> None:
    """The last 7.99 on 5 January, 23.97 on 26 March and a 2.00 fee on 2 April. With a profile for the
    charge main set the fee aside for 5 May, 2.00; the plan's 7.99 is due."""
    iban = "NL00FLIX0000027844"
    await _series(db_session, "27844", iban, [*_MONTHLY, (date(2026, 3, 26), "23.97"), (date(2026, 4, 2), "2.00")])

    assert await _set_aside(db_session, iban, date(2026, 5, 1), has_profile=True) == Decimal("7.99")


@pytest.mark.parametrize("day", [date(2026, 4, 17), date(2026, 4, 18)])
async def test_an_exact_weekly_double_is_two_weeks_collected(db_session: AsyncSession, day: date) -> None:
    """The last 7.99 on Monday 6 April, then exactly 15.98 eleven or twelve days on. Inside the plan's
    band it read as a new weekly price: on 1 May main set aside nothing after an 11-day gap (a whole
    step overdue, so stopped) and 15.98 six times after a 12-day one, 95.88. It is two weeks collected,
    as 16.10 is: 7.99 for 27 April and the four Mondays of May, 39.95."""
    iban = "NL00FLIX0000027845"
    await _series(db_session, "27845", iban, [*_WEEKLY, (day, "15.98")])

    assert await _set_aside(db_session, iban, date(2026, 5, 1)) == Decimal("39.95")


async def test_a_missed_month_collected_twice_sets_the_plans_price_aside(db_session: AsyncSession) -> None:
    """The last 7.99 on 5 January, nothing in February, 15.98 on 5 March. On 1 April 7.99 is due on
    5 April; main set aside the 15.98."""
    iban = "NL00TEST0000027846"
    await _series(db_session, "27846", iban, [*_MONTHLY, (date(2026, 3, 5), "15.98")])

    assert await _set_aside(db_session, iban, date(2026, 4, 1)) == Decimal("7.99")


async def test_a_doubled_price_paid_twice_stays_the_new_price(db_session: AsyncSession) -> None:
    """The last 7.99 on 5 January, then 15.98 on 5 February and 5 March: a new price, not a catch-up.
    On 1 April 15.98 is due on 5 April, as on main."""
    iban = "NL00FLIX0000027847"
    await _series(
        db_session, "27847", iban, [*_MONTHLY, (date(2026, 2, 5), "15.98"), (date(2026, 3, 5), "15.98")]
    )

    assert await _set_aside(db_session, iban, date(2026, 4, 1)) == Decimal("15.98")


@pytest.mark.parametrize(("amount", "expected"), [("16.10", Decimal("48.30")), ("15.98", Decimal("47.94"))])
async def test_a_double_four_weeks_on_reads_as_on_main(
    db_session: AsyncSession, amount: str, expected: Decimal
) -> None:
    """The last 7.99 on Monday 6 April, then about two weeks' worth four weeks on, on 4 May. Which
    steps it paid the bookings do not say, so it keeps main's reading: on 6 May the double is set aside
    for 11, 18 and 25 May."""
    iban = "NL00FLIX0000027848"
    await _series(db_session, "27848", iban, [*_WEEKLY, (date(2026, 5, 4), amount)])

    assert await _set_aside(db_session, iban, date(2026, 5, 6)) == expected


async def test_two_purchases_after_a_rise_leave_the_rise_set_aside(db_session: AsyncSession) -> None:
    """The rise to 17.99 on 5 April, then purchases of 4.50 on 14 April and 5.00 on 19 April, each under
    two thirds of the plan's 7.99 and more than a quarter step from its day. On 1 May 17.99 is due on
    5 May. Main measured only the 5.00 from the 4.50 before it, kept the 4.50 as the plan's payment and
    set aside 7.99."""
    iban = "NL00FLIX0000027849"
    await _series(
        db_session, "27849", iban, [*_OLD_PRICE, _RISE, (date(2026, 4, 14), "4.50"), (date(2026, 4, 19), "5.00")]
    )

    assert await _set_aside(db_session, iban, date(2026, 5, 1)) == Decimal("17.99")
    group = next(g for g in await detect_recurring_expenses(db_session, reference=date(2026, 5, 1)) if g.key_value == iban)
    assert group.last_date == date(2026, 4, 5)


@pytest.mark.parametrize(
    ("purchase", "expected"),
    [("5.32", Decimal("17.99")), ("5.33", Decimal("17.99")), ("7.59", Decimal("17.99")), ("7.60", Decimal("7.99")), ("7.99", Decimal("7.99"))],
)
async def test_the_price_is_the_edge_of_a_purchase_beside_a_rise(
    db_session: AsyncSession, purchase: str, expected: Decimal
) -> None:
    """The rise to 17.99 on 5 April, then a debit on 19 April. Under the old price, short of a twentieth
    of it, it is a purchase beside the rise or the plan at a cut paid late; the bookings do not say
    which, so the higher reading is set aside, the rise (17.99 on 1 May, #2784; two thirds of the price
    was the edge under #2777). Within a twentieth of the price it is the plan's payment, as before."""
    iban = "NL00FLIX0000027850"
    await _series(db_session, "27850", iban, [*_OLD_PRICE, _RISE, (date(2026, 4, 19), purchase)])

    assert await _set_aside(db_session, iban, date(2026, 5, 1)) == expected


@pytest.mark.parametrize("has_profile", [False, True])
async def test_a_catch_up_after_a_small_rise_sets_the_plans_last_price_aside(
    db_session: AsyncSession, has_profile: bool
) -> None:
    """7.99 to January, then 8.15 on 5 February and 5 March, nothing in April and 16.30 (two months at
    once) on 5 May. On 1 June the plan's last price, 8.15, is due on 5 June, not the median 7.99 the
    cluster still reads, and not the catch-up, which main set aside (16.30)."""
    iban = "NL00FLIX0000027851"
    rows = [*_MONTHLY, (date(2026, 2, 5), "8.15"), (date(2026, 3, 5), "8.15"), (date(2026, 5, 5), "16.30")]
    await _series(db_session, "27851", iban, rows)

    assert await _set_aside(db_session, iban, date(2026, 6, 1), has_profile=has_profile) == Decimal("8.15")
