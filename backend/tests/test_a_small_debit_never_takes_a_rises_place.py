"""A small debit after a rise past double never takes the rise's place (#2770).

After #2759, once a plan is overdue the newest debit on its step became the last payment whatever
its amount. So a fee or a small purchase that lands after the first booking of a rise past double
was read as the payment: Safe to spend set aside the old price where the new one is due, and
`amount_trend` showed the rise as a fall. Each case is measured as what Safe to spend sets aside for
the rest of the month (`bills_due` until month-end, each bill at `projected_bill`, as the dashboard
does) against what it should.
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

# 7.99 on the 5th, June 2025 to March 2026, then the rise: 17.99 on 5 April.
_OLD_PRICE = [(date(2025, m, 5), "7.99") for m in range(6, 13)] + [(date(2026, m, 5), "7.99") for m in (1, 2, 3)]
_RISE = (date(2026, 4, 5), "17.99")


async def _series(db: AsyncSession, tag: str, iban: str, rows: list[tuple[date, str]]) -> None:
    account = _account(f"acc_2770_{tag}", f"NL00TEST000{tag}")
    db.add(account)
    await db.flush()
    for i, (booked, amount) in enumerate(rows):
        db.add(
            _txn(
                f"{tag}_2770_{i}", account.id, amount=-float(amount), booking_date=booked,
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
async def test_a_small_debit_after_a_rise_past_double_leaves_the_rise_set_aside(
    db_session: AsyncSession, today: date
) -> None:
    """The rise to 17.99 on 5 April, then 2.00 on 19 April. On 1 May, and on 6 May with May's booking
    a day late, 17.99 is due on 5 May. Main read the 2.00 as the payment and set aside the old 7.99."""
    iban = "NL11FLIX0000027701"
    await _series(db_session, "27701", iban, [*_OLD_PRICE, _RISE, (date(2026, 4, 19), "2.00")])

    assert await _set_aside(db_session, iban, today) == Decimal("17.99")
    group = next(g for g in await detect_recurring_expenses(db_session, reference=today) if g.key_value == iban)
    assert group.last_date == date(2026, 4, 5)
    assert group.next_expected_date == date(2026, 5, 5)
    assert group.figures is not None
    assert group.figures.last.amount == Decimal("17.99")


async def test_the_trend_shows_the_rise_beside_a_small_debit(db_session: AsyncSession) -> None:
    """The same plan: its last three payments are 7.99, 7.99 and 17.99 against three of 7.99, so the
    trend is +41.7%. Main counted the 2.00 and showed -25.0 (the plain booking order +16.7)."""
    iban = "NL11FLIX0000027702"
    await _series(db_session, "27702", iban, [*_OLD_PRICE, _RISE, (date(2026, 4, 19), "2.00")])

    groups = await detect_recurring_expenses(db_session, reference=date(2026, 5, 1))

    group = next(g for g in groups if g.key_value == iban)
    assert group.amount_trend == 41.7


async def test_a_small_debit_that_repeats_on_the_step_is_the_plans(db_session: AsyncSession) -> None:
    """The plan moves to 2.00: 2.00 on 5 April and again on 5 May, nothing at 7.99. Two bookings at one
    amount a step apart are a level of their own, so on 1 June the newest is the last payment and
    June's 2.00 is set aside, as before."""
    iban = "NL11FLIX0000027703"
    await _series(db_session, "27703", iban, [*_OLD_PRICE, (date(2026, 4, 5), "2.00"), (date(2026, 5, 5), "2.00")])
    today = date(2026, 6, 1)

    group = next(g for g in await detect_recurring_expenses(db_session, reference=today) if g.key_value == iban)
    assert group.last_date == date(2026, 5, 5)
    assert group.next_expected_date == date(2026, 6, 5)


async def test_a_purchase_before_the_rise_leaves_the_rise_set_aside(db_session: AsyncSession) -> None:
    """A 50.00 purchase on 2 April, then the rise to 17.99 on 5 April: the newest debit on the step is
    the rise, so on 1 May 17.99 is set aside for 5 May, as on main, not the 50.00."""
    iban = "NL11FLIX0000027704"
    await _series(db_session, "27704", iban, [*_OLD_PRICE, (date(2026, 4, 2), "50.00"), _RISE])

    assert await _set_aside(db_session, iban, date(2026, 5, 1)) == Decimal("17.99")


async def test_a_rise_to_about_double_beside_a_fee_is_no_months_collected(db_session: AsyncSession) -> None:
    """7.99 rises to 15.99 on 5 April, a step after the last 7.99, and a 2.00 fee follows on 19 April.
    One step on, 15.99 cannot be two months collected at once: it is the new price, so on 1 May 15.99
    is set aside for 5 May. Main read the fee as the payment and set aside 7.99."""
    iban = "NL11FLIX0000027705"
    await _series(
        db_session, "27705", iban, [*_OLD_PRICE, (date(2026, 4, 5), "15.99"), (date(2026, 4, 19), "2.00")]
    )

    assert await _set_aside(db_session, iban, date(2026, 5, 1)) == Decimal("15.99")
