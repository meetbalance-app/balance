"""A one-off never takes a plan's place, and a new price on an earlier day does once its day passes (#2759).

After #2750 the last payment, the next date, the label and the category come from the cluster the
price comes from, but four readings were left, each measured below as what Safe to spend sets aside
for the rest of the month (`bills_due` until month-end, each bill at `projected_bill`, as the
dashboard does) against what it should:

- a new price on an earlier day counted as a one-off until its second booking, so the old price
  stayed due on the old day after that day had passed without it;
- two one-offs between two payments took the place of the plan's last payment;
- a one-off on the plan's usual day took the place of the plan's last payment;
- `amount_trend` counted the one-off (+853.3% for a 399.00 purchase beside a 15.00 plan).
"""

from __future__ import annotations

import calendar
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.recurring_expenses import bills_due, detect_recurring_expenses, projected_bill
from tests.test_engine import _account, _txn

pytestmark = pytest.mark.asyncio

_PLAN_MONTHS = [(2025, 12), (2026, 1), (2026, 2), (2026, 3), (2026, 4), (2026, 5)]


async def _series(db: AsyncSession, tag: str, iban: str, name: str, rows: list[tuple[date, str]]) -> None:
    account = _account(f"acc_2759_{tag}", f"NL00TEST000{tag}")
    db.add(account)
    await db.flush()
    for i, (booked, amount) in enumerate(rows):
        db.add(
            _txn(
                f"{tag}_2759_{i}", account.id, amount=-float(amount), booking_date=booked,
                counterparty_iban=iban, counterparty_name=name,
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


def _plan(day: int) -> list[tuple[date, str]]:
    return [(date(year, month, day), "15.00") for year, month in _PLAN_MONTHS]


async def test_a_new_price_on_an_earlier_day_is_the_last_payment_once_the_old_day_has_passed(
    db_session: AsyncSession,
) -> None:
    """7.99 on the 15th, June to March, then 13.49 on 5 April and nothing on 15 April. On 1 May the
    plan's April payment is the 13.49, so May holds one payment at the new price: 13.49. Main kept
    15 April owed at the old price and added 15 May: 15.98."""
    iban = "NL11FLIX0000027591"
    old = [(date(2025, m, 15), "7.99") for m in range(6, 13)] + [(date(2026, m, 15), "7.99") for m in (1, 2, 3)]
    await _series(db_session, "27591", iban, "Netflix", [*old, (date(2026, 4, 5), "13.49")])
    today = date(2026, 5, 1)

    assert await _set_aside(db_session, iban, today) == Decimal("13.49")
    group = next(g for g in await detect_recurring_expenses(db_session, reference=today) if g.key_value == iban)
    assert group.last_date == date(2026, 4, 5)


async def test_a_new_price_on_an_earlier_day_waits_for_the_old_day(db_session: AsyncSession) -> None:
    """The same plan on 10 April: the 13.49 may still be a one-off, so 15 April stays set aside at the
    old price until that day has passed without it, as on main."""
    iban = "NL11FLIX0000027592"
    old = [(date(2025, m, 15), "7.99") for m in range(6, 13)] + [(date(2026, m, 15), "7.99") for m in (1, 2, 3)]
    await _series(db_session, "27592", iban, "Netflix", [*old, (date(2026, 4, 5), "13.49")])

    assert await _set_aside(db_session, iban, date(2026, 4, 10)) == Decimal("7.99")


async def test_two_one_offs_between_payments_leave_the_plans_last_payment(db_session: AsyncSession) -> None:
    """15.00 on the 5th, December to May, then 399.00 on 12 May and 49.00 on 25 May. On 3 June the
    June payment is still to come: 15.00. Main took 25 May as the last payment, read it as June's,
    and set aside nothing."""
    iban = "NL11KPNX0000027593"
    await _series(
        db_session, "27593", iban, "KPN B.V.",
        [*_plan(5), (date(2026, 5, 12), "399.00"), (date(2026, 5, 25), "49.00")],
    )
    today = date(2026, 6, 3)

    assert await _set_aside(db_session, iban, today) == Decimal("15.00")
    group = next(g for g in await detect_recurring_expenses(db_session, reference=today) if g.key_value == iban)
    assert group.last_date == date(2026, 5, 5)
    assert group.next_expected_date == date(2026, 6, 5)
    assert group.figures is not None
    assert group.figures.last.amount == Decimal("15.00")


async def test_a_one_off_on_the_plans_day_leaves_the_plans_last_payment(db_session: AsyncSession) -> None:
    """15.00 on the 5th, December to May, and 399.00 on 5 June, before June's 15.00 has booked. On
    5 June that 15.00 is still to come. Main took the 399.00 as June's payment, set aside nothing and
    moved the next payment to 5 July at 399.00."""
    iban = "NL11KPNX0000027594"
    await _series(db_session, "27594", iban, "KPN B.V.", [*_plan(5), (date(2026, 6, 5), "399.00")])
    today = date(2026, 6, 5)

    assert await _set_aside(db_session, iban, today) == Decimal("15.00")
    group = next(g for g in await detect_recurring_expenses(db_session, reference=today) if g.key_value == iban)
    assert group.next_expected_date == date(2026, 6, 5)
    assert group.figures is not None
    assert group.figures.last.amount == Decimal("15.00")


async def test_the_trend_leaves_the_one_off_out(db_session: AsyncSession) -> None:
    """15.00 on the 5th, December to May, and 399.00 on 20 May: the plan's price never moved, so its
    trend is 0.0, not +853.3%."""
    iban = "NL11KPNX0000027595"
    await _series(db_session, "27595", iban, "KPN B.V.", [*_plan(5), (date(2026, 5, 20), "399.00")])

    groups = await detect_recurring_expenses(db_session, reference=date(2026, 6, 3))

    group = next(g for g in groups if g.key_value == iban)
    assert group.amount_trend == 0.0


async def test_a_price_rise_past_double_is_a_level_of_its_own(db_session: AsyncSession) -> None:
    """Nine months at 7.99, then 17.99 on the 5th of March, April and May: past double the old price,
    but three bookings a month apart at one amount are the plan's new price. On 3 June 17.99 is set
    aside for 5 June, as on main, and the trend shows the rise."""
    iban = "NL11FLIX0000027596"
    rows = [(date(2025, m, 5), "7.99") for m in range(6, 13)] + [(date(2026, m, 5), "7.99") for m in (1, 2)]
    rows += [(date(2026, m, 5), "17.99") for m in (3, 4, 5)]
    await _series(db_session, "27596", iban, "Netflix", rows)
    today = date(2026, 6, 3)

    assert await _set_aside(db_session, iban, today) == Decimal("17.99")
    group = next(g for g in await detect_recurring_expenses(db_session, reference=today) if g.key_value == iban)
    assert group.last_date == date(2026, 5, 5)
    assert group.amount_trend is not None and group.amount_trend > 100


async def test_a_rise_past_the_band_still_shows_in_the_trend_when_the_new_price_is_the_cluster(
    db_session: AsyncSession,
) -> None:
    """Three months at 7.99, then nine at 13.49: the price comes from the 13.49 cluster, and the 7.99
    bookings before it are the same plan at its old price, so the trend still shows the rise (+68.8%),
    as on main."""
    iban = "NL11FLIX0000027597"
    rows = [(date(2025, m, 5), "7.99") for m in (6, 7, 8)]
    rows += [(date(2025, m, 5), "13.49") for m in range(9, 13)] + [(date(2026, m, 5), "13.49") for m in range(1, 6)]
    await _series(db_session, "27597", iban, "Netflix", rows)

    groups = await detect_recurring_expenses(db_session, reference=date(2026, 6, 3))

    group = next(g for g in groups if g.key_value == iban)
    assert group.amount_trend == 68.8
    assert group.figures is not None
    assert group.figures.last.amount == Decimal("13.49")


async def test_a_late_payment_after_a_one_off_at_the_plans_level_stays_set_aside(
    db_session: AsyncSession,
) -> None:
    """15.00 on the 5th, December to May, 25.00 extra on 22 May, and June's 15.00 late. On 13 June the
    plan is overdue, the 25.00 is read as its payment on a day of its own, so 22 June stays set
    aside at 25.00 rather than skipping to 5 July and setting aside nothing."""
    iban = "NL11KPNX0000027598"
    await _series(db_session, "27598", iban, "KPN B.V.", [*_plan(5), (date(2026, 5, 22), "25.00")])
    today = date(2026, 6, 13)

    assert await _set_aside(db_session, iban, today) == Decimal("25.00")
    group = next(g for g in await detect_recurring_expenses(db_session, reference=today) if g.key_value == iban)
    assert group.next_expected_date == date(2026, 6, 22)


@pytest.mark.parametrize(
    ("today", "expected"),
    [(date(2026, 5, 1), Decimal("17.99")), (date(2026, 5, 6), Decimal("17.99"))],
)
async def test_the_first_booking_past_double_on_its_step_is_the_plans_once_overdue(
    db_session: AsyncSession, today: date, expected: Decimal
) -> None:
    """7.99 on the 5th, June to March, then 17.99 on 5 April and nothing else. Once 5 April is past
    without a 7.99 the 17.99 is the plan's payment: 17.99 is set aside for 5 May, still on 6 May
    when May's booking is a day late, as on main."""
    iban = "NL11FLIX0000027599"
    rows = [(date(2025, m, 5), "7.99") for m in range(6, 13)] + [(date(2026, m, 5), "7.99") for m in (1, 2, 3)]
    await _series(db_session, "27599", iban, "Netflix", [*rows, (date(2026, 4, 5), "17.99")])

    assert await _set_aside(db_session, iban, today) == expected


async def test_months_collected_at_once_beside_a_fee_keep_the_plan_set_aside(db_session: AsyncSession) -> None:
    """15.00 on the 5th, October to February, then 45.00 on 5 May (three months at once) and a 2.50
    reminder fee on 12 May. Two debits on the step once the plan is overdue: the newest is taken, as
    on main, so the plan stays active and June's 15.00 is set aside."""
    iban = "NL11KPNX0000027600"
    rows = [(date(2025, m, 5), "15.00") for m in (10, 11, 12)] + [(date(2026, m, 5), "15.00") for m in (1, 2)]
    await _series(db_session, "27600", iban, "KPN B.V.", [*rows, (date(2026, 5, 5), "45.00"), (date(2026, 5, 12), "2.50")])

    assert await _set_aside(db_session, iban, date(2026, 6, 1)) == Decimal("15.00")
    assert await _set_aside(db_session, iban, date(2026, 6, 6)) == Decimal("15.00")
