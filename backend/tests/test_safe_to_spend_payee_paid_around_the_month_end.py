"""A payee paid on two days around the month's end is two bills, whichever of them its history begins on.

#2006 splits one counterparty's debits into parts, one per day of the month, but only when the whole
group reads as no steady cadence. Paid on the 1st and the 25th a group steps 24, 7, 24 days: a median
of 24 is in the monthly band and 7 to 24 is steady enough, so it read as ONE monthly bill whenever
the history began on a 1st and ended on a 25th, and from the next payment on as two. One bill set
aside for two, and with two amounts far apart the group failed the amount check and set nothing
aside at all. A booking a weekend moved did the same for good: paid on the 1st and the 27th, a
Friday the 30th closes the gap between the two days, and the days no longer cut.

Measured before the change on the ledger below, read on Saturday 1 August, before either payment of
the month, the card payee paid 400 on the 1st and about 875 on the 25th, one hand-kept card naming
it: bills 1,000 (rent alone), where 1,875 belongs.
"""

from __future__ import annotations

from datetime import date, datetime
from types import SimpleNamespace
from typing import Any

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.services.recurring_expenses import _by_day_of_month
from tests import test_safe_to_spend_hand_kept_card_paid_once as hand_kept
from tests.simplefin_bridge import FakeBridge
from tests.test_american_categories import american_country
from tests.test_safe_to_spend_card_payment_payee import _name_payee

_READ_ON = datetime(2026, 8, 1, 12, 0, tzinfo=hand_kept._ZONE)
_RATE = hand_kept._RATE
_CARD_PAYMENT = hand_kept._CARD_PAYMENT


def _paid_on_the_first_too(monkeypatch: pytest.MonkeyPatch, amount: str = "-400.00") -> None:
    """The card payee paid on the 1st of the three months before, beside its 25th."""
    made = hand_kept._bridge

    def bridge(*, other_card: bool, stopped_card: bool) -> FakeBridge:
        fake = made(other_card=other_card, stopped_card=stopped_card)
        fake.accounts[0]["transactions"] += [
            hand_kept._row(f"T-cardpay-1-{m}", hand_kept._on(m, 1), amount, _CARD_PAYMENT) for m in (5, 6, 7)
        ]
        return fake

    monkeypatch.setattr(hand_kept, "_bridge", bridge)


def _bill_amounts(figures: dict[str, Any]) -> list[float]:
    return sorted(round(bill["amount"] / _RATE, 2) for bill in figures["bills"])


@pytest.mark.asyncio
async def test_one_card_naming_the_payee_leaves_the_payment_it_does_not_settle_a_bill(
    db_session: AsyncSession, client: AsyncClient, own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _paid_on_the_first_too(monkeypatch)
    with american_country(), time_machine.travel(_READ_ON, tick=False):
        _bridge, card_id = await hand_kept._connect(db_session, client, monkeypatch, with_card=True)
        await _name_payee(client, card_id, _CARD_PAYMENT)
        figures = await hand_kept._safe_to_spend(client)

    assert figures["card_balances_due"] == pytest.approx(900.0 * _RATE, abs=MONEY_EPSILON)
    assert _bill_amounts(figures) == [875.0, 1000.0]
    assert figures["safe_to_spend"] == pytest.approx((3000.0 - 1000.0 - 875.0 - 900.0) * _RATE, abs=MONEY_EPSILON)


@pytest.mark.asyncio
async def test_with_no_card_both_payments_of_far_apart_amounts_are_bills(
    db_session: AsyncSession, client: AsyncClient, own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Read as one bill the two amounts failed the amount check: neither payment was set aside."""
    _paid_on_the_first_too(monkeypatch)
    with american_country(), time_machine.travel(_READ_ON, tick=False):
        await hand_kept._connect(db_session, client, monkeypatch, with_card=False)
        figures = await hand_kept._safe_to_spend(client)

    assert _bill_amounts(figures) == [400.0, 875.0, 1000.0]
    assert figures["upcoming_bills"] == pytest.approx((400.0 + 875.0 + 1000.0) * _RATE, abs=MONEY_EPSILON)


@pytest.mark.asyncio
async def test_with_no_card_both_payments_of_like_amounts_are_bills(
    db_session: AsyncSession, client: AsyncClient, own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Read as one bill two like amounts passed the amount check: one payment was set aside for two."""
    _paid_on_the_first_too(monkeypatch, amount="-875.00")
    with american_country(), time_machine.travel(_READ_ON, tick=False):
        await hand_kept._connect(db_session, client, monkeypatch, with_card=False)
        figures = await hand_kept._safe_to_spend(client)

    assert _bill_amounts(figures) == [875.0, 875.0, 1000.0]


def _rows(*days: date) -> list[Any]:
    return [SimpleNamespace(booking_date=day) for day in days]


def _parts_as_days(members: list[Any]) -> list[list[int]]:
    return sorted(sorted({tx.booking_date.day for tx in part}) for part in _by_day_of_month(members).bills)


_FIRST_AND_TWENTY_FIFTH = [
    date(2026, month, day) for month in (2, 3, 4, 5, 6, 7) for day in (1, 25)
]


@pytest.mark.parametrize("payments", [6, 7, 8, 9, 10, 11, 12])
def test_the_first_and_the_twenty_fifth_are_two_bills_whichever_payment_came_last(payments: int) -> None:
    assert _parts_as_days(_rows(*_FIRST_AND_TWENTY_FIFTH[:payments])) == [[1], [25]]


def test_a_history_that_starts_on_the_twenty_fifth_is_two_bills_too() -> None:
    assert _parts_as_days(_rows(*_FIRST_AND_TWENTY_FIFTH[1:])) == [[1], [25]]


def test_a_booking_a_weekend_moved_does_not_join_the_two_days() -> None:
    """Sunday 1 February, Saturday 1 August and Sunday 1 November paid on the Friday before, Sunday
    1 March on the Monday after, Saturday 27 June and Sunday 27 September on the Friday before."""
    firsts = [date(2026, 1, 30), date(2026, 3, 2), date(2026, 4, 1), date(2026, 5, 1), date(2026, 6, 1),
              date(2026, 7, 1), date(2026, 7, 31), date(2026, 9, 1), date(2026, 10, 1), date(2026, 10, 30)]
    others = [date(2026, 1, 27), date(2026, 2, 27), date(2026, 3, 27), date(2026, 4, 27), date(2026, 5, 27),
              date(2026, 6, 26), date(2026, 7, 27), date(2026, 8, 27), date(2026, 9, 25), date(2026, 10, 27)]
    parts = _by_day_of_month(_rows(*sorted(firsts + others))).bills
    assert sorted(sorted(tx.booking_date for tx in part) for part in parts) == sorted([sorted(firsts), sorted(others)])


@pytest.mark.parametrize(
    "days",
    [
        # One payment a month that moved its day: the two days never run side by side.
        [date(2026, 1, 26), date(2026, 2, 26), date(2026, 3, 26), date(2026, 4, 1), date(2026, 5, 1), date(2026, 6, 1)],
        # Two months of each day, too little to call either a bill of its own: read whole as well.
        [date(2026, 4, 1), date(2026, 4, 25), date(2026, 5, 1), date(2026, 5, 25)],
        # A steady month, the day a weekend moved.
        [date(2026, 1, 30), date(2026, 3, 2), date(2026, 3, 30), date(2026, 4, 30), date(2026, 6, 1), date(2026, 6, 30)],
        # A steady week.
        [date(2026, 3, 2 + 7 * week) for week in range(4)],
        # Moved to the 1st and one payment back on the 25th: the spans overlap, one month in common.
        [*[date(2026, month, 25) for month in (2, 3, 4, 5, 6)], date(2026, 8, 1), date(2026, 9, 1),
         date(2026, 10, 1), date(2026, 10, 25)],
        # One rent that moved to the 25th and moved back: the spans overlap, no month in common.
        [date(2026, 1, 1), date(2026, 2, 1), date(2026, 3, 1), *[date(2026, month, 25) for month in (4, 5, 6, 7)],
         date(2026, 9, 1), date(2026, 10, 1)],
        # Read as weekly, each of the four days a month is a monthly part: still one.
        [date(2026, month, day) for month in (6, 7, 8) for day in (1, 8, 15, 22)],
    ],
    ids=["moved-its-day", "too-few-of-each", "one-monthly", "weekly", "moved-with-one-month-in-common",
         "moved-and-moved-back", "four-days-a-month"],
)
def test_what_may_be_one_bill_keeps_its_reading_as_one(days: list[date]) -> None:
    reading = _by_day_of_month(_rows(*days))
    assert len(reading.bills) == 1 or reading.as_one is not None


def test_a_group_no_cadence_fits_still_splits_on_few_payments() -> None:
    """The new conditions are for a monthly reading only: 7, 24, 7 days fits no steady cadence."""
    days = [date(2026, 3, 25), date(2026, 4, 1), date(2026, 4, 25), date(2026, 5, 1)]
    assert _parts_as_days(_rows(*days)) == [[1], [25]]
