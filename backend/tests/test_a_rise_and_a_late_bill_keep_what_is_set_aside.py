"""Readings of #2784 that set aside the wrong amount: purchases beside a rise, and a bill paid late once.

- A rise to 17.99 on the plan's day kept the old 7.99 set aside when a purchase came four days before
  it, two days after it, or as 6.00 and then 5.00 after it: the debit nearest the old price read as
  the plan's payment at a cut.
- 50.00 or 30.00 two weeks after a rise to 17.99 on the plan's day was set aside as the new price,
  though a debit past three times the price is a purchase by #2777's own rule.
- A phone bill due on the 25th, paid 7 to 12 days late, set a day of its own: the next date fell in
  the next month, and Safe to spend set nothing aside for this month's bill.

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

# 7.99 on the 5th, June 2025 to March 2026.
_OLD_PRICE = [(date(2025, m, 5), "7.99") for m in range(6, 13)] + [(date(2026, m, 5), "7.99") for m in (1, 2, 3)]
_RISE = (date(2026, 4, 5), "17.99")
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


async def _series(db: AsyncSession, tag: str, iban: str, rows: list[tuple[date, str]]) -> None:
    account = _account(f"acc_2784b_{tag}", f"NL00TEST000{tag}")
    db.add(account)
    await db.flush()
    for i, (booked, amount) in enumerate(rows):
        db.add(
            _txn(
                f"{tag}_2784b_{i}", account.id, amount=-float(amount), booking_date=booked,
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


async def _dates(db: AsyncSession, iban: str, today: date) -> tuple[date | None, date | None]:
    group = next(g for g in await detect_recurring_expenses(db, reference=today) if g.key_value == iban)
    return group.last_date, group.next_expected_date


@pytest.mark.parametrize("today", [date(2026, 5, 1), date(2026, 5, 6)])
async def test_two_purchases_after_a_rise_the_first_from_two_thirds_up_leave_the_rise_set_aside(
    db_session: AsyncSession, today: date
) -> None:
    """The issue's figures: the rise to 17.99 on 5 April, 6.00 on 12 April and 5.00 on 19 April. The
    5.00 is a purchase beside the rise, so the 6.00 between them is no cut paid late either: 17.99 is
    set aside for 5 May. Main read the 6.00 as the payment and set aside 7.99."""
    iban = "NL11FLIX0000027851"
    await _series(db_session, "27851", iban, [*_OLD_PRICE, _RISE, (date(2026, 4, 12), "6.00"), (date(2026, 4, 19), "5.00")])

    assert await _set_aside(db_session, iban, today) == Decimal("17.99")
    assert await _dates(db_session, iban, today) == (date(2026, 4, 5), date(2026, 5, 5))


async def test_a_purchase_four_days_before_a_rise_on_the_plans_day_leaves_the_rise_set_aside(
    db_session: AsyncSession,
) -> None:
    """5.00 on 1 April, then the rise to 17.99 on 5 April, the plan's day. The rise lies nearer the
    plan's day, so the 5.00 is a purchase before it: 17.99 is set aside for 5 May. Main read the 5.00 as
    the payment at a cut paid early, 7.99 for 1 May."""
    iban = "NL11FLIX0000027852"
    await _series(db_session, "27852", iban, [*_OLD_PRICE, (date(2026, 4, 1), "5.00"), _RISE])

    assert await _set_aside(db_session, iban, date(2026, 5, 1)) == Decimal("17.99")
    assert await _dates(db_session, iban, date(2026, 5, 1)) == (date(2026, 4, 5), date(2026, 5, 5))


@pytest.mark.parametrize("day", [7, 8])
async def test_a_purchase_days_after_a_rise_on_the_plans_day_leaves_the_rise_set_aside(
    db_session: AsyncSession, day: int
) -> None:
    """The rise to 17.99 on 5 April, then 5.00 two or three days on, within a quarter step of the plan's
    day but further from it than the rise: 17.99 is set aside for 5 May. Main read the 5.00 as the
    payment at a cut paid late, 7.99."""
    iban = f"NL11FLIX000002785{day}"
    await _series(db_session, f"2785{day}", iban, [*_OLD_PRICE, _RISE, (date(2026, 4, day), "5.00")])

    assert await _set_aside(db_session, iban, date(2026, 5, 1)) == Decimal("17.99")


@pytest.mark.parametrize("later", ["50.00", "30.00"])
async def test_a_debit_past_three_times_the_price_after_a_rise_is_a_purchase(
    db_session: AsyncSession, later: str
) -> None:
    """The rise to 17.99 on 5 April, then 50.00 or 30.00 on 19 April, past three times the old 7.99 and
    two weeks off the plan's day: a purchase beside the rise, so 17.99 is set aside for 5 May. Main set
    the later debit aside."""
    iban = "NL11FLIX0000027859"
    await _series(db_session, "27859", iban, [*_OLD_PRICE, _RISE, (date(2026, 4, 19), later)])

    assert await _set_aside(db_session, iban, date(2026, 5, 1)) == Decimal("17.99")
    assert await _dates(db_session, iban, date(2026, 5, 1)) == (date(2026, 4, 5), date(2026, 5, 5))


@pytest.mark.parametrize(("rise", "debit", "day"), [("17.99", "7.00", 19), ("20.00", "6.99", 15), ("17.99", "6.00", 12)])
async def test_a_debit_under_the_price_after_a_rise_sets_the_higher_reading_aside(
    db_session: AsyncSession, rise: str, debit: str, day: int
) -> None:
    """A rise past double on 5 April, then one debit under the old price: the plan at a cut paid late, or a
    purchase beside the rise. The bookings do not tell the two apart, so the higher reading is set aside,
    the rise, for 5 May. Main read the cut: 7.99 (box 5 of #2784, 17.99 then 7.00)."""
    iban = f"NL11FLIX00000278{day}"
    await _series(db_session, f"2786{day}", iban, [*_OLD_PRICE, (date(2026, 4, 5), rise), (date(2026, 4, day), debit)])

    assert await _set_aside(db_session, iban, date(2026, 5, 1)) == Decimal(rise)
    assert await _dates(db_session, iban, date(2026, 5, 1)) == (date(2026, 4, 5), date(2026, 5, 5))


_WEEKLY = [(date(2026, 1, 5) + timedelta(weeks=n), "7.99") for n in range(14)]


async def test_a_weekly_cut_near_the_next_step_after_a_rise_is_the_plans(db_session: AsyncSession) -> None:
    """Weekly 7.99 on Mondays to 6 April, 16.10 on Monday 13 April, 5.50 on Saturday 18 April. Two days
    before the next step's day the 5.50 is that step's payment, not a purchase beside the rise: on Monday
    27 April the plan stays set aside, 7.99 a week for 27 April and May's Mondays, 39.95, as on main."""
    iban = "NL11FLIX0000027871"
    await _series(db_session, "27871", iban, [*_WEEKLY, (date(2026, 4, 13), "16.10"), (date(2026, 4, 18), "5.50")])

    assert await _set_aside(db_session, iban, date(2026, 4, 27)) == Decimal("7.99")


async def test_a_monthly_cut_near_the_next_step_after_a_late_rise_is_the_plans(db_session: AsyncSession) -> None:
    """7.99 on 5 February, March and April, 17.99 on 14 May, 7.00 on 3 June. Two days before June's day
    the 7.00 is June's payment: on 6 July the plan is set aside for 3 July, 7.99, as on main."""
    iban = "NL11FLIX0000027872"
    rows = [(date(2026, m, 5), "7.99") for m in (2, 3, 4)] + [(date(2026, 5, 14), "17.99"), (date(2026, 6, 3), "7.00")]
    await _series(db_session, "27872", iban, rows)

    assert await _set_aside(db_session, iban, date(2026, 7, 6)) == Decimal("7.99")


async def test_a_cut_after_a_rise_half_a_month_late_reads_as_on_main(db_session: AsyncSession) -> None:
    """7.99 on the 5th from January to April, 17.99 on 21 May, 16 days late, then 7.00 on 25 May. A rise
    that late may be June's paid early, so the cut stays the plan's payment: on 4 June 7.99 is set aside
    for 25 June, as on main, not a skipped June."""
    iban = "NL11FLIX0000027873"
    rows = [(date(2026, m, 5), "7.99") for m in (1, 2, 3, 4)] + [(date(2026, 5, 21), "17.99"), (date(2026, 5, 25), "7.00")]
    await _series(db_session, "27873", iban, rows)

    assert await _set_aside(db_session, iban, date(2026, 6, 4)) == Decimal("7.99")
    assert (await _dates(db_session, iban, date(2026, 6, 4)))[1] == date(2026, 6, 25)


async def test_a_cut_before_a_purchase_keeps_the_same_limits(db_session: AsyncSession) -> None:
    """The two histories above with one more small debit after the cut: the cut between the rise and a
    purchase is held to the same limits. 17.99 on 21 May, 7.00 on 25 May and 5.00 on 27 May, on 4 June:
    the plan is set aside in June, as on main, not a skipped June."""
    iban = "NL11FLIX0000027874"
    rows = [(date(2026, m, 5), "7.99") for m in (1, 2, 3, 4)]
    rows += [(date(2026, 5, 21), "17.99"), (date(2026, 5, 25), "7.00"), (date(2026, 5, 27), "5.00")]
    await _series(db_session, "27874", iban, rows)

    assert await _set_aside(db_session, iban, date(2026, 6, 4)) == Decimal("7.99")


async def test_a_weekly_cut_and_a_purchase_near_the_next_step_leave_the_plan_set_aside(
    db_session: AsyncSession,
) -> None:
    """Weekly 7.99 to 6 April, 16.10 on Monday 13 April, then 5.50 and 5.00 on Saturday 18 April: on
    Monday 27 April the plan is set aside, as on main, not taken to have lapsed."""
    iban = "NL11FLIX0000027875"
    rows = [*_WEEKLY, (date(2026, 4, 13), "16.10"), (date(2026, 4, 18), "5.50"), (date(2026, 4, 18), "5.00")]
    await _series(db_session, "27875", iban, rows)

    assert await _set_aside(db_session, iban, date(2026, 4, 27)) == Decimal("7.99")


async def test_a_weekly_rise_a_cut_and_a_purchase_leave_the_plan_set_aside(db_session: AsyncSession) -> None:
    """Weekly 7.99 to 6 April, 16.10 on Sunday 12 April, 5.50 on 16 April and 3.00 on 17 April. A weekly
    step leaves no room to tell a cut from a purchase beside the rise, so the cut stays the plan's: on
    26 April 7.99 is set aside, as on main, where reading the rise as the last payment let the plan lapse."""
    iban = "NL11FLIX0000027876"
    rows = [*_WEEKLY, (date(2026, 4, 12), "16.10"), (date(2026, 4, 16), "5.50"), (date(2026, 4, 17), "3.00")]
    await _series(db_session, "27876", iban, rows)

    assert await _set_aside(db_session, iban, date(2026, 4, 26)) == Decimal("7.99")


async def test_a_debit_within_a_twentieth_of_the_price_before_a_purchase_is_the_plans(
    db_session: AsyncSession,
) -> None:
    """17.99 on 21 April, sixteen days late, 7.60 on the 22nd and 3.00 on the 23rd. Within a twentieth of
    7.99 the 7.60 is the plan's price, not a purchase: on 3 May 7.99 is set aside, as on main."""
    iban = "NL11FLIX0000027877"
    rows = [*_OLD_PRICE, (date(2026, 4, 21), "17.99"), (date(2026, 4, 22), "7.60"), (date(2026, 4, 23), "3.00")]
    await _series(db_session, "27877", iban, rows)

    assert await _set_aside(db_session, iban, date(2026, 5, 3)) == Decimal("7.99")


# 7.99 on 5 February and 5 March only: two payments, one fewer than a plan needs to be read.
_TWO = [(date(2026, 2, 5), "7.99"), (date(2026, 3, 5), "7.99")]


@pytest.mark.parametrize("debit", ["5.00", "7.00"])
async def test_a_purchase_after_a_rise_on_a_two_payment_plan_leaves_the_rise_set_aside(
    db_session: AsyncSession, debit: str
) -> None:
    """Box 3 of #2784: 7.99 twice, the rise to 17.99 on 5 April and a debit under the price on 19 April.
    Peeled, the plan would hold two payments, too few to be read; the rise takes the purchase's place in
    the plan, so 17.99 is set aside for 5 May. Main read the debit as the payment: 7.99."""
    iban = f"NL11FLIX0000278{debit[0]}3"
    await _series(db_session, f"27863{debit[0]}", iban, [*_TWO, _RISE, (date(2026, 4, 19), debit)])

    assert await _set_aside(db_session, iban, date(2026, 5, 1)) == Decimal("17.99")
    assert await _dates(db_session, iban, date(2026, 5, 1)) == (date(2026, 4, 5), date(2026, 5, 5))


async def test_a_two_payment_plan_with_a_purchase_and_no_rise_reads_as_on_main(db_session: AsyncSession) -> None:
    """7.99 twice, 7.99 on 5 April and 5.00 on 19 April: no rise, so nothing takes the 5.00's place."""
    iban = "NL11FLIX0000027864"
    await _series(db_session, "27864", iban, [*_TWO, (date(2026, 4, 5), "7.99"), (date(2026, 4, 19), "5.00")])

    assert await _set_aside(db_session, iban, date(2026, 5, 1)) == Decimal("7.99")


async def test_a_debit_at_the_price_between_a_rise_and_a_purchase_stays_the_plans(db_session: AsyncSession) -> None:
    """The rise to 17.99 on 5 April, 8.49 on 12 April and 5.00 on 19 April: a debit at the price or above
    it may be the plan's new price paid late, so it is not taken for a purchase with the 5.00."""
    iban = "NL11FLIX0000027861"
    await _series(db_session, "27861", iban, [*_OLD_PRICE, _RISE, (date(2026, 4, 12), "8.49"), (date(2026, 4, 19), "5.00")])

    last, _next = await _dates(db_session, iban, date(2026, 5, 1))
    assert last != date(2026, 4, 5)


@pytest.mark.parametrize("device", [False, True])
@pytest.mark.parametrize("late", [7, 8, 9, 10, 12])
async def test_a_bill_paid_a_week_or_more_late_keeps_its_day(
    db_session: AsyncSession, late: int, device: bool
) -> None:
    """A phone bill due on the 25th, April's paid 7 to 12 days late (2 to 7 May), with or without a
    60.00 device on 24 April. On 10 May the bill of 25 May is set aside, 25.00 (the median). Main took
    the late day for the bill's own: the next date fell in June and nothing was set aside for May."""
    iban = f"NL11FONE00000{late:02d}{int(device)}"
    rows = [*_VARYING, *([(date(2026, 4, 24), "60.00")] if device else []), (date(2026, 4, 25) + timedelta(days=late), "25.00")]
    await _series(db_session, f"2786{late:02d}{int(device)}", iban, rows)

    assert await _set_aside(db_session, iban, date(2026, 5, 10)) == Decimal("25.00")
    assert (await _dates(db_session, iban, date(2026, 5, 10)))[1] == date(2026, 5, 25)


async def test_a_late_bill_reads_as_a_moved_day_once_its_next_day_passed(db_session: AsyncSession) -> None:
    """April's bill paid on 2 May, and no bill on 25 May: on 26 May the day moved to the 2nd, as on main
    (next date 2 June)."""
    iban = "NL11FONE0000000799"
    await _series(db_session, "2786799", iban, [*_VARYING, (date(2026, 5, 2), "25.00")])

    assert (await _dates(db_session, iban, date(2026, 5, 26)))[1] == date(2026, 6, 2)


async def test_a_bill_a_weekend_moved_keeps_its_day_as_on_main(db_session: AsyncSession) -> None:
    """April's bill on Monday 27 April, the 25th a Saturday: paid on its day, next date 25 May, as on main."""
    iban = "NL11FONE0000000798"
    await _series(db_session, "2786798", iban, [*_VARYING, (date(2026, 4, 27), "25.00")])

    assert (await _dates(db_session, iban, date(2026, 5, 10)))[1] == date(2026, 5, 25)


# Both readings of a cut beside a rise (#2784): the rise read as the last payment lapses two steps after
# the rise, the cut's reading two steps after the cut. The plan stays while either expects a payment.
@pytest.mark.parametrize(
    ("cut", "purchase", "today", "kept"),
    [
        ("6.00", None, date(2026, 6, 6), "15.98"),
        ("7.00", None, date(2026, 6, 6), "15.98"),
        ("6.00", (date(2026, 4, 21), "3.00"), date(2026, 6, 10), "15.98"),
    ],
)
async def test_a_cut_beside_a_rise_keeps_the_plan_after_the_rises_reading_lapsed(
    db_session: AsyncSession, cut: str, purchase: tuple[date, str] | None, today: date, kept: str
) -> None:
    """17.99 on 5 April, the cut on 17 April (and 3.00 on the 21st). Read as the plan's last payment the
    rise lapses two steps on, and the plan was dropped, while the reading of the cut (every reading
    before #2784's limits) still owed May's and June's 7.99: both are set aside, never nothing."""
    iban = "NL11FLIX0000027881"
    rows = [*_OLD_PRICE, _RISE, (date(2026, 4, 17), cut), *([purchase] if purchase else [])]
    await _series(db_session, "27881", iban, rows)

    assert await _set_aside(db_session, iban, today) == Decimal(kept)


async def test_a_four_weekly_cut_beside_a_rise_keeps_the_plan(db_session: AsyncSession) -> None:
    """A gym at 29.99 every 28 days to 9 March, 67.48 on its next day, 6 April, and 28.49 on the 26th. On
    5 June the cut's reading still owes 24 May and 21 June, 59.98, where the rise's reading had lapsed."""
    iban = "NL11FLIX0000027882"
    rows = [(date(2025, 5, 5) + timedelta(days=28 * n), "29.99") for n in range(12)]
    rows += [(date(2026, 4, 6), "67.48"), (date(2026, 4, 26), "28.49")]
    await _series(db_session, "27882", iban, rows)

    assert await _set_aside(db_session, iban, date(2026, 6, 5)) == Decimal("59.98")


async def test_a_cut_beside_a_rise_sets_aside_the_higher_reading_on_each_day(db_session: AsyncSession) -> None:
    """17.99 on 5 April, 6.00 on 17 April: the one bill holds both readings. On 1 May the rise's 17.99 is
    set aside for May; on 6 June, the rise's reading lapsed, the cut's 7.99 for 17 May and 17 June."""
    iban = "NL11FLIX0000027883"
    await _series(db_session, "27883", iban, [*_OLD_PRICE, _RISE, (date(2026, 4, 17), "6.00")])

    assert await _set_aside(db_session, iban, date(2026, 5, 1)) == Decimal("17.99")
    assert await _set_aside(db_session, iban, date(2026, 6, 6)) == Decimal("15.98")


async def test_a_lone_cut_its_place_reads_as_the_plans_is_read_once(db_session: AsyncSession) -> None:
    """Weekly 7.99, 16.10 on Monday 13 April, 5.50 on Saturday 18 April: every reading takes the 5.50 as
    the plan's, so the plan is one reading, no whole beside a part."""
    iban = "NL11FLIX0000027884"
    await _series(db_session, "27884", iban, [*_WEEKLY, (date(2026, 4, 13), "16.10"), (date(2026, 4, 18), "5.50")])

    group = next(
        g for g in await detect_recurring_expenses(db_session, reference=date(2026, 4, 27)) if g.key_value == iban
    )
    assert group.parts == ()
    assert group.as_one is None


async def test_a_stop_before_the_cut_does_not_hide_a_plan_read_both_ways(db_session: AsyncSession) -> None:
    """Weekly 7.99, 16.10 on Monday 13 April, 5.50 and 5.00 on Saturday 18 April, and the reader canceled
    the bill on 15 April. The cut on the 18th is a booking after the stop in one of the two readings, so
    the bill is no longer stopped: a stop holds only until the later of the two readings' last payments."""
    from datetime import datetime

    from sqlalchemy import update

    from app.models.subscription_profile import SubscriptionProfile
    from app.services.recurring_expenses import stopped_by_reader

    iban = "NL11FLIX0000027885"
    rows = [*_WEEKLY, (date(2026, 4, 13), "16.10"), (date(2026, 4, 18), "5.50"), (date(2026, 4, 18), "5.00")]
    await _series(db_session, "27885", iban, rows)
    db_session.add(SubscriptionProfile(key_kind="iban", key_value=iban, status="canceled", billing_cycle="weekly"))
    await db_session.flush()
    await db_session.execute(
        update(SubscriptionProfile).where(SubscriptionProfile.key_value == iban).values(updated_at=datetime(2026, 4, 15, 9, 0))
    )
    await db_session.flush()

    groups = [g for g in await detect_recurring_expenses(db_session, reference=date(2026, 4, 20)) if g.key_value == iban]
    assert groups
    assert await stopped_by_reader(db_session, groups) == set()


async def test_a_cut_before_purchases_its_place_reads_as_the_plans_still_sets_the_rise_aside(
    db_session: AsyncSession,
) -> None:
    """17.99 on 15 April, ten days late, 6.00 on the 27th, 3.00 on the 28th and 5.00 on 5 May. By its
    place the 6.00 is the plan's (the rise is far from the plan's day), and that reading set nothing
    aside on 15 May; read the other way, as main reads it, the rise is owed for 15 May: 17.99."""
    iban = "NL11FLIX0000027886"
    rows = [*_OLD_PRICE, (date(2026, 4, 15), "17.99"), (date(2026, 4, 27), "6.00"), (date(2026, 4, 28), "3.00")]
    await _series(db_session, "27886", iban, [*rows, (date(2026, 5, 5), "5.00")])

    assert await _set_aside(db_session, iban, date(2026, 5, 15)) == Decimal("17.99")


async def test_the_upcoming_bill_alert_of_a_plan_read_both_ways_names_what_is_set_aside(
    db_session: AsyncSession,
) -> None:
    """17.99 on 5 April, 6.00 on 17 April. On 3 May the rise's 17.99 is set aside for 5 May, and the
    alert names that bill, not the cut's reading (7.99, due 17 May)."""
    from app.services.alerts import upcoming_bill_alerts

    iban = "NL11FLIX0000027887"
    await _series(db_session, "27887", iban, [*_OLD_PRICE, _RISE, (date(2026, 4, 17), "6.00")])

    assert await _set_aside(db_session, iban, date(2026, 5, 3)) == Decimal("17.99")
    alerts = [a for a in await upcoming_bill_alerts(db_session, date(2026, 5, 3)) if iban in a.id]
    assert [(a.deadline, a.amount.amount if a.amount else None) for a in alerts] == [(date(2026, 5, 5), Decimal("17.99"))]


async def test_the_alert_of_a_plan_read_both_ways_names_no_day_only_the_lower_reading_expects(
    db_session: AsyncSession,
) -> None:
    """A gym at 29.99 every 28 days to 9 March, 67.48 on 5 April, 22.49 on the 19th and 12.00 on the 26th.
    On 15 May the rise's reading sets 67.48 aside, owed since 3 May; the cut's reading expects 29.99 on
    17 May. The alert names no 29.99: a day only the lower reading expects is no bill to warn of, and a
    bill already owed is no upcoming one, as for any bill."""
    from app.services.alerts import upcoming_bill_alerts

    iban = "NL11FLIX0000027888"
    rows = [(date(2025, 5, 5) + timedelta(days=28 * n), "29.99") for n in range(12)]
    rows += [(date(2026, 4, 5), "67.48"), (date(2026, 4, 19), "22.49"), (date(2026, 4, 26), "12.00")]
    await _series(db_session, "27888", iban, rows)

    assert await _set_aside(db_session, iban, date(2026, 5, 15)) >= Decimal("67.48")
    alerts = [a for a in await upcoming_bill_alerts(db_session, date(2026, 5, 15)) if iban in a.id]
    assert [a.amount.amount for a in alerts if a.amount is not None and a.amount.amount < Decimal("67.48")] == []


async def test_the_alert_of_a_plan_read_both_ways_follows_the_months_reading(db_session: AsyncSession) -> None:
    """12.99 on the last of the month to 31 March, 9.74 on 22 April, 5.20 on the 23rd and 29.23 on the 29th.
    For May Safe to spend sets aside the rise's 29.23 on 31 May; the cut's reading expects 12.99 on 22 May.
    On 20 May the alert names no 12.99 on 22 May; on 28 May it names 29.23 on 31 May."""
    from app.services.alerts import upcoming_bill_alerts

    iban = "NL11FLIX0000027889"
    rows = [(date(2025, 5, 31), "12.99")] + [
        (date(2025 + (5 + k) // 12, (5 + k) % 12 + 1, calendar.monthrange(2025 + (5 + k) // 12, (5 + k) % 12 + 1)[1]), "12.99")
        for k in range(10)
    ]
    rows += [(date(2026, 4, 22), "9.74"), (date(2026, 4, 23), "5.20"), (date(2026, 4, 29), "29.23")]
    await _series(db_session, "27889", iban, rows)

    async def alerted(on: date) -> list[tuple[date | None, Decimal | None]]:
        found = [a for a in await upcoming_bill_alerts(db_session, on) if iban in a.id]
        return [(a.deadline, a.amount.amount if a.amount else None) for a in found]

    assert await _set_aside(db_session, iban, date(2026, 5, 20)) == Decimal("29.23")
    assert await alerted(date(2026, 5, 20)) == []
    assert await alerted(date(2026, 5, 28)) == [(date(2026, 5, 31), Decimal("29.23"))]


async def test_the_alert_of_a_plan_read_both_ways_reads_the_month_its_window_ends_in(
    db_session: AsyncSession,
) -> None:
    """A gym at 29.99 every 28 days to 9 March, 22.49 on 4 April and 67.48 on the 5th. On 29 April the
    window runs into May, where the rise's 67.48 is set aside for 3 May: no alert names the cut's 29.99 on
    2 May. On 1 May the alert names 67.48 on 3 May."""
    from app.services.alerts import upcoming_bill_alerts

    iban = "NL11FLIX0000027890"
    rows = [(date(2025, 5, 5) + timedelta(days=28 * n), "29.99") for n in range(12)]
    rows += [(date(2026, 4, 4), "22.49"), (date(2026, 4, 5), "67.48")]
    await _series(db_session, "27890", iban, rows)

    async def alerted(on: date) -> list[tuple[date | None, Decimal | None]]:
        found = [a for a in await upcoming_bill_alerts(db_session, on) if iban in a.id]
        return [(a.deadline, a.amount.amount if a.amount else None) for a in found]

    assert await alerted(date(2026, 4, 29)) == []
    assert await alerted(date(2026, 5, 1)) == [(date(2026, 5, 3), Decimal("67.48"))]
