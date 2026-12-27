"""A purchase at the plan's old level after a rise, and an early catch-up beside a fee (#2777).

Left after #2770:

- a debit at the plan's old level (half to double its price) after a rise past double was read as the
  plan's payment, so Safe to spend set aside the old price where the risen one is due;
- months collected at once that land a little before their own step (a weekly plan's 3x two days
  early) beside a fee were read as a new price, so Safe to spend set the catch-up aside for every
  coming payment.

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

# 7.99 on the 5th, June 2025 to March 2026, then the rise: 17.99 on 5 April.
_OLD_PRICE = [(date(2025, m, 5), "7.99") for m in range(6, 13)] + [(date(2026, m, 5), "7.99") for m in (1, 2, 3)]
_RISE = (date(2026, 4, 5), "17.99")
# 7.99 every Monday, 5 January to 6 April 2026.
_WEEKLY = [(date(2026, 1, 5) + timedelta(weeks=n), "7.99") for n in range(14)]


async def _series(db: AsyncSession, tag: str, iban: str, rows: list[tuple[date, str]]) -> None:
    account = _account(f"acc_2777_{tag}", f"NL00TEST000{tag}")
    db.add(account)
    await db.flush()
    for i, (booked, amount) in enumerate(rows):
        db.add(
            _txn(
                f"{tag}_2777_{i}", account.id, amount=-float(amount), booking_date=booked,
                counterparty_iban=iban, counterparty_name="Netflix",
            )
        )
    await db.flush()


async def _set_aside(db: AsyncSession, iban: str, today: date) -> Decimal:
    """What Safe to spend sets aside for this plan from today to month-end."""
    month_end = date(today.year, today.month, calendar.monthrange(today.year, today.month)[1])
    groups = await detect_recurring_expenses(db, reference=today, active_only=True)
    total = Decimal(0)
    for group in groups:
        if group.key_value != iban:
            continue
        for bill, _day in bills_due(group, today=today, until=month_end):
            price = projected_bill(bill, has_profile=False)
            assert price is not None
            total += price.amount
    return total


@pytest.mark.parametrize("today", [date(2026, 5, 1), date(2026, 5, 6)])
async def test_a_purchase_at_the_old_level_after_a_rise_leaves_the_rise_set_aside(
    db_session: AsyncSession, today: date
) -> None:
    """The rise to 17.99 on 5 April, then a 5.00 purchase on 19 April, within half to double the old
    7.99. On 1 May, and on 6 May with May's booking a day late, 17.99 is due on 5 May. Main read the
    5.00 as the payment and set aside the old 7.99."""
    iban = "NL11FLIX0000027771"
    await _series(db_session, "27771", iban, [*_OLD_PRICE, _RISE, (date(2026, 4, 19), "5.00")])

    assert await _set_aside(db_session, iban, today) == Decimal("17.99")
    group = next(g for g in await detect_recurring_expenses(db_session, reference=today) if g.key_value == iban)
    assert group.last_date == date(2026, 4, 5)
    assert group.next_expected_date == date(2026, 5, 5)


@pytest.mark.parametrize(("first", "later", "expected"), [("16.00", "23.97", Decimal("23.97"))])
async def test_a_debit_past_two_thirds_of_the_price_after_a_rise_reads_as_on_main(
    db_session: AsyncSession, first: str, later: str, expected: Decimal
) -> None:
    """A debit past double the plan's price on 5 April, then a larger one, at most three times the price,
    on 19 April. Which of the two is the plan's the bookings do not say (a rise and a purchase, or a
    purchase and a rise paid late), so on 1 May the newest is set aside, as on main. Past three times
    the price the later one is a purchase beside the rise (#2784,
    `test_a_rise_and_a_late_bill_keep_what_is_set_aside.py`)."""
    iban = "NL11FLIX0000027777"
    await _series(db_session, "27777", iban, [*_OLD_PRICE, (date(2026, 4, 5), first), (date(2026, 4, 19), later)])

    assert await _set_aside(db_session, iban, date(2026, 5, 1)) == expected


# A phone bill that varies with use, collected about the 25th, June 2025 to March 2026.
_VARYING = list(
    zip(
        [
            date(2025, 6, 25), date(2025, 7, 25), date(2025, 8, 25), date(2025, 9, 25), date(2025, 10, 24),
            date(2025, 11, 25), date(2025, 12, 24), date(2026, 1, 23), date(2026, 2, 25), date(2026, 3, 25),
        ],
        ["24.10", "26.85", "25.40", "23.90", "27.15", "25.00", "24.60", "26.20", "25.30", "24.80"],
        strict=True,
    )
)


@pytest.mark.parametrize(
    ("bill", "expected"), [("23.50", Decimal("25.00")), ("27.10", Decimal("27.10")), ("21.00", Decimal("25.00"))]
)
async def test_a_late_bill_after_a_purchase_past_double_is_the_plans(
    db_session: AsyncSession, bill: str, expected: Decimal
) -> None:
    """A bill that strays up to about 2.00 from its median, a 60.00 device on 24 April, then April's bill
    two days after the plan's day, on 27 April. Within a quarter step of the plan's day the bill is the
    plan's payment, not a purchase beside the 60.00, at any amount: on 4 May the plan stays set aside for
    25 May, as on main, not the 60.00."""
    iban = "NL11FLIX0000027778"
    await _series(db_session, "27778", iban, [*_VARYING, (date(2026, 4, 24), "60.00"), (date(2026, 4, 27), bill)])
    today = date(2026, 5, 4)

    assert await _set_aside(db_session, iban, today) == expected
    group = next(g for g in await detect_recurring_expenses(db_session, reference=today) if g.key_value == iban)
    assert group.last_date == date(2026, 4, 27)


async def test_a_new_price_paid_late_after_a_purchase_on_the_plans_day_is_the_plans(
    db_session: AsyncSession,
) -> None:
    """A 50.00 purchase on 5 April, the plan's day, then the plan three days late at a new 8.99. Within a
    quarter step of the plan's day the 8.99 is its payment, so on 1 May 8.99 is set aside for 8 May, as
    on main, not the 50.00."""
    iban = "NL11FLIX0000027779"
    await _series(db_session, "27779", iban, [*_OLD_PRICE, (date(2026, 4, 5), "50.00"), (date(2026, 4, 8), "8.99")])

    assert await _set_aside(db_session, iban, date(2026, 5, 1)) == Decimal("8.99")


@pytest.mark.parametrize(("purchase", "late_day"), [("50.00", 15), ("20.00", 16)])
async def test_a_weekly_new_price_paid_a_weekend_late_after_a_purchase_is_the_plans(
    db_session: AsyncSession, purchase: str, late_day: int
) -> None:
    """Weekly 7.99 on Mondays to 6 April, a purchase on Monday 13 April, then the plan two or three days
    late at a new 8.99. Within three days of the plan's day the 8.99 is its payment, though a weekly
    quarter step is under two days: on 22 April 8.99 is set aside for 22 and 29 April, 17.98, as on
    main, not the purchase twice."""
    iban = "NL11FLIX0000027781"
    await _series(
        db_session, "27781", iban, [*_WEEKLY, (date(2026, 4, 13), purchase), (date(2026, 4, late_day), "8.99")]
    )

    assert await _set_aside(db_session, iban, date(2026, 4, 22)) == Decimal("17.98")


@pytest.mark.parametrize(
    ("purchase", "price", "expected"),
    [
        ("50.00", "8.99", Decimal("8.99")),
        ("20.00", "8.99", Decimal("8.99")),
        ("20.00", "6.99", Decimal("20.00")),
        ("20.00", "5.99", Decimal("20.00")),
    ],
)
async def test_a_new_price_paid_ten_days_late_after_a_purchase_is_the_plans(
    db_session: AsyncSession, purchase: str, price: str, expected: Decimal
) -> None:
    """A debit on 5 April, the plan's day, then another ten days on. Past three times the plan's price
    the first is a purchase, no rise (50.00), and a debit above the price is the plan's new price paid
    late (8.99): the plan is set aside at it. Under the price (6.99 or 5.99 after 20.00) the second is
    the plan at a cut paid late or a purchase beside a rise to 20.00; the bookings do not say which, so
    the higher reading is set aside, 20.00 for 5 May (#2784; main set aside the plan's average, 7.99)."""
    iban = "NL11FLIX0000027782"
    await _series(db_session, "27782", iban, [*_OLD_PRICE, (date(2026, 4, 5), purchase), (date(2026, 4, 15), price)])

    assert await _set_aside(db_session, iban, date(2026, 5, 1)) == expected


async def test_a_debit_at_the_old_level_on_the_plans_day_after_an_early_rise_is_the_plans(
    db_session: AsyncSession,
) -> None:
    """17.99 on 30 March, then 6.00 on 5 April, the plan's own day: the 6.00 is nearer the plan's day
    than the 17.99, so it stays the last payment on 1 May, as on main."""
    iban = "NL11FLIX0000027772"
    await _series(db_session, "27772", iban, [*_OLD_PRICE, (date(2026, 3, 30), "17.99"), (date(2026, 4, 5), "6.00")])

    group = next(
        g for g in await detect_recurring_expenses(db_session, reference=date(2026, 5, 1)) if g.key_value == iban
    )
    assert group.last_date == date(2026, 4, 5)


async def test_a_debit_at_the_old_level_a_step_after_the_rise_is_the_plans(db_session: AsyncSession) -> None:
    """The rise to 17.99 on 5 April, then 5.00 on 5 May, a step after it: the price came down again,
    so on 1 June the 5.00 is the last payment, as on main."""
    iban = "NL11FLIX0000027773"
    await _series(db_session, "27773", iban, [*_OLD_PRICE, _RISE, (date(2026, 5, 5), "5.00")])

    group = next(
        g for g in await detect_recurring_expenses(db_session, reference=date(2026, 6, 1)) if g.key_value == iban
    )
    assert group.last_date == date(2026, 5, 5)


async def test_a_weekly_catch_up_two_days_early_beside_a_fee_keeps_the_plan_set_aside(
    db_session: AsyncSession,
) -> None:
    """The last 7.99 on Monday 6 April, then 23.97 (three weeks at once) on Saturday 25 April, two days
    before the third Monday, and a 2.00 fee on 27 April. On 1 May the fee is the newest debit, as for
    months collected on their own step, so the four Mondays of May are set aside at 7.99: 31.96. Main
    read the 23.97 as a new price and set aside 23.97 for each of five weeks from 2 May."""
    iban = "NL11FLIX0000027774"
    await _series(
        db_session, "27774", iban, [*_WEEKLY, (date(2026, 4, 25), "23.97"), (date(2026, 4, 27), "2.00")]
    )

    assert await _set_aside(db_session, iban, date(2026, 5, 1)) == Decimal("31.96")


async def test_a_weekly_double_catch_up_between_steps_beside_a_fee_keeps_the_plan_set_aside(
    db_session: AsyncSession,
) -> None:
    """The last 7.99 on Monday 6 April, then 16.10 (two weeks at once, within a twentieth) on Friday
    17 April, a step and a half on, and a 2.00 fee on Sunday 19 April. Main read the 16.10 as a new
    weekly price from 17 April; with no booking on 24 April it took the plan as stopped and set aside
    nothing for May, though fourteen weeks of 7.99 ran to the catch-up. Half a step early is two weeks
    collected, for 13 and 20 April, so on 1 May 7.99 is set aside for the overdue 27 April and the four
    Mondays of May: 39.95 (#2784; the fee's day set the next date before, 47.94)."""
    iban = "NL11FLIX0000027780"
    await _series(
        db_session, "27780", iban, [*_WEEKLY, (date(2026, 4, 17), "16.10"), (date(2026, 4, 19), "2.00")]
    )

    assert await _set_aside(db_session, iban, date(2026, 5, 1)) == Decimal("39.95")


async def test_a_monthly_catch_up_days_early_beside_a_fee_keeps_the_plan_set_aside(db_session: AsyncSession) -> None:
    """The last 7.99 on 5 January, then 23.97 (three months at once) on 26 March, ten days before the
    third step, and a 2.00 fee on 2 April. On 1 May the fee is the newest debit: 7.99 is set aside for
    2 May. Main read the 23.97 as a new price and set it aside."""
    iban = "NL11FLIX0000027775"
    rows = [(date(2025, m, 5), "7.99") for m in range(6, 13)] + [(date(2026, 1, 5), "7.99")]
    await _series(db_session, "27775", iban, [*rows, (date(2026, 3, 26), "23.97"), (date(2026, 4, 2), "2.00")])

    assert await _set_aside(db_session, iban, date(2026, 5, 1)) == Decimal("7.99")


async def test_a_rise_to_three_times_one_step_on_beside_a_fee_is_the_new_price(db_session: AsyncSession) -> None:
    """7.99 rises to 23.97 on 5 April, one step after the last 7.99, and a 2.00 fee follows on 19 April.
    One step on, 23.97 cannot be three months collected: on 1 May 23.97 is set aside for 5 May, as on
    main."""
    iban = "NL11FLIX0000027776"
    await _series(
        db_session, "27776", iban, [*_OLD_PRICE, (date(2026, 4, 5), "23.97"), (date(2026, 4, 19), "2.00")]
    )

    assert await _set_aside(db_session, iban, date(2026, 5, 1)) == Decimal("23.97")
