"""A monthly catch-up collected more than about half a month late (#2794).

Months collected at once paid the plan's next steps (#2784), but two readings let a late one skip the
step after them, so Safe to spend set nothing aside for the next month and showed that money as free:

- Landing more than half a step past the last step it paid, the catch-up kept the plain reading: on the
  plan's day of the month the booking was read as the payment of the NEAREST such day, the next
  month's, paid early.
- Landing just inside half a step, it paid its steps, but the next date was a month after the
  catch-up's own day, which the same nearest-day reading moved to the month after next.

A catch-up that lands more than a quarter step and three days before the next step now paid its steps,
the last of them late, and the next date is a step after that step. Nearer the next step's day the
bookings may as well say it paid that step early, and the plain reading stays.

Each case is measured as what Safe to spend sets aside for the rest of the month (`bills_due` until
month-end, each bill at `projected_bill`, as the dashboard does) against what it should.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.recurring_expenses import detect_recurring_expenses
from tests.test_months_collected_at_once_keep_the_plans_day_and_price import (
    _MONTHLY,
    _series,
    _set_aside,
)

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize("day", [date(2026, 3, 22), date(2026, 3, 25), date(2026, 3, 29)])
async def test_a_double_collected_late_in_march_leaves_april_owed(db_session: AsyncSession, day: date) -> None:
    """7.99 on the 5th to 5 January, February missed, then 15.98 (February and March) 17 to 24 days
    after the March day. On 1 April 7.99 is due on 5 April; main set aside nothing, the next date
    5 May."""
    iban = "NL00FLIX0000027941"
    await _series(db_session, "27941", iban, [*_MONTHLY, (day, "15.98")])

    assert await _set_aside(db_session, iban, date(2026, 4, 1)) == Decimal("7.99")
    group = next(g for g in await detect_recurring_expenses(db_session, reference=date(2026, 4, 1)) if g.key_value == iban)
    assert group.next_expected_date == date(2026, 4, 5)
    assert group.paid_through == date(2026, 3, 5)
    assert group.last_date == day


async def test_a_triple_collected_late_in_april_leaves_may_owed(db_session: AsyncSession) -> None:
    """7.99 on the 5th to 5 January, then 23.97 (February to April) on 21 April. On 1 May 7.99 is
    due on 5 May; main set aside nothing, the next date 5 June."""
    iban = "NL00FLIX0000027942"
    await _series(db_session, "27942", iban, [*_MONTHLY, (date(2026, 4, 21), "23.97")])

    assert await _set_aside(db_session, iban, date(2026, 5, 1)) == Decimal("7.99")


async def test_a_double_collected_late_in_february_leaves_march_owed(db_session: AsyncSession) -> None:
    """7.99 on the 5th to 5 December, January missed, then 15.98 (January and February) on 20 February,
    fifteen days after the February day and thirteen before the March one. On 1 March 7.99 is due
    on 5 March; main set aside nothing, the next date 5 April."""
    iban = "NL00TEST0000027943"
    await _series(db_session, "27943", iban, [*_MONTHLY[:-1], (date(2026, 2, 20), "15.98")])

    assert await _set_aside(db_session, iban, date(2026, 3, 1)) == Decimal("7.99")


async def test_a_double_near_the_next_day_keeps_the_plain_reading(db_session: AsyncSession) -> None:
    """15.98 on 2 April, three days before the April day: it may as well have paid March and April,
    April early. It keeps main's reading, a new price from 5 May: 15.98 set aside on 1 May."""
    iban = "NL00FLIX0000027944"
    await _series(db_session, "27944", iban, [*_MONTHLY, (date(2026, 4, 2), "15.98")])

    assert await _set_aside(db_session, iban, date(2026, 5, 1)) == Decimal("15.98")
    group = next(g for g in await detect_recurring_expenses(db_session, reference=date(2026, 5, 1)) if g.key_value == iban)
    assert group.paid_through is None
