"""A recurring bill counts until the bank books it, not until the day it was predicted for (#1608).

Safe to spend, the forecast, an envelope's planned charges and the copilot each kept a detected bill
only while ``today < next_expected_date``. From the predicted day until the debit booked, the bill
was in no list while its money was still in the buffer. Measured on the rent below, EUR 1,000 on the
5th of April, May, June and July, when the detector still predicted it for 4 August, one rounded
median on (since #1639 it predicts the 5th, the rent's own day):

    date     upcoming bills   safe to spend
    3 Aug    1,000            2,000
    4 Aug    0                3,000
    5 Aug    0                3,000

The forecast lost the bill twice over: out of its upcoming fixed costs, while the monthly recurring
total still took it out of the discretionary baseline. One test answers for all of them now,
``recurring_expenses.bills_due``: a bill is due while nothing has booked since its last
payment, for less than one interval past its predicted day.

EACH SURFACE ENDS ON THE SAME CONTROL: once the bank books the rent it is in the balance and in no
list, so the same euro is never set aside twice.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import assistant
from app.services.recurring_expenses import (
    RecurringExpenseGroup,
    bills_due,
    detect_recurring_expenses,
    invalidate_recurring_cache,
)

_ACCOUNT = "acc_rent_1608"
_RENT_IBAN = "NL11RENT0001608000"
_RENT_NAME = "Woonstichting Oost"
_PAID = (date(2026, 4, 5), date(2026, 5, 5), date(2026, 6, 5), date(2026, 7, 5))
#: The rent's own day, a calendar month after 5 July (#1639). One rounded median of 30, 31 and 30
#: days on, it was the 4th: a day before the rent lands.
_PREDICTED = date(2026, 8, 5)
_AUGUST_END = date(2026, 8, 31)


def _rent(*, next_expected: date | None = _PREDICTED) -> RecurringExpenseGroup:
    from tests.recurring_stub import figures

    return RecurringExpenseGroup(
        key_kind="iban", key_value=_RENT_IBAN, label=_RENT_NAME, counterparty_iban=_RENT_IBAN,
        category_id=None, category_name=None, cadence="monthly", figures=figures(1000.0),
        occurrences=4, first_date=_PAID[0], last_date=_PAID[-1], next_expected_date=next_expected,
        is_active=True, amount_trend=None, confidence=0.9, is_subscription=False, is_fixed_cost=True,
    )


# ── the predicate, around the predicted day ──────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("today", "until", "due"),
    [
        (date(2026, 8, 4), _AUGUST_END, True),  # the day before its day: it always counted
        (date(2026, 8, 5), _AUGUST_END, True),  # its day, before the sync brings the booking
        (date(2026, 8, 6), _AUGUST_END, True),  # a day late, nothing booked yet
        (date(2026, 9, 4), date(2026, 9, 30), True),  # 30 days late: still inside one interval
        (date(2026, 9, 5), date(2026, 9, 30), False),  # a whole interval late: taken as stopped
        (date(2026, 7, 20), date(2026, 7, 31), False),  # due after the horizon asked about
    ],
)
def test_a_bill_is_due_from_before_its_day_until_one_interval_past_it(
    today: date, until: date, due: bool
) -> None:
    assert bool(bills_due(_rent(), today=today, until=until)) is due


def test_a_bill_with_no_predicted_day_is_not_due() -> None:
    assert bills_due(_rent(next_expected=None), today=_PREDICTED, until=_AUGUST_END) == []


# ── through the endpoints a reader reads ─────────────────────────────────────────────────────────


async def _seed_the_rent(db: AsyncSession) -> None:
    db.add(
        Account(
            id=_ACCOUNT, iban="NL91PAYM0001608000", name="Payment account", balance=3000.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    await db.flush()
    for i, day in enumerate(_PAID, start=1):
        db.add(
            Transaction(
                id=f"txn_rent_1608_{i}", account_id=_ACCOUNT, booking_date=day, value_date=day,
                amount=-1000.0, currency="EUR", counterparty_iban=_RENT_IBAN,
                counterparty_name=_RENT_NAME, is_internal_transfer=False,
            )
        )
    await db.commit()
    invalidate_recurring_cache()


async def _the_bank_books_the_rent(db: AsyncSession) -> None:
    """August's debit arrives on the 5th, and the balance drops with it."""
    booked = date(2026, 8, 5)
    db.add(
        Transaction(
            id="txn_rent_1608_aug", account_id=_ACCOUNT, booking_date=booked, value_date=booked,
            amount=-1000.0, currency="EUR", counterparty_iban=_RENT_IBAN,
            counterparty_name=_RENT_NAME, is_internal_transfer=False,
        )
    )
    account = await db.get(Account, _ACCOUNT)
    assert account is not None
    account.balance = 2000.0
    await db.commit()
    # What a sync does after it lands rows.
    invalidate_recurring_cache()


async def test_safe_to_spend_holds_the_rent_back_until_the_bank_books_it(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed_the_rent(db_session)

    for day in (3, 4, 5):
        with time_machine.travel(f"2026-08-{day:02d} 12:00:00", tick=False):
            body = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
        assert body["buffer"] == pytest.approx(3000.0)
        assert body["upcoming_bills"] == pytest.approx(1000.0), (
            f"on {day} August the unbooked rent left the bills: {body['bills']}"
        )
        assert body["safe_to_spend"] == pytest.approx(2000.0), (
            f"on {day} August the rent still in the account read as free to spend"
        )
        assert [b["expected_date"] for b in body["bills"]] == [_PREDICTED.isoformat()]

    # THE CONTROL: booked on the 5th, the rent is out of the balance and out of the bills.
    await _the_bank_books_the_rent(db_session)
    with time_machine.travel("2026-08-05 12:00:00", tick=False):
        body = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
    assert body["buffer"] == pytest.approx(2000.0)
    assert body["bills"] == []
    assert body["safe_to_spend"] == pytest.approx(2000.0), "the same rent was set aside twice"


async def test_the_forecast_keeps_the_rent_until_the_bank_books_it(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Three whole months of rent and nothing else: the baseline IS the rent, so the discretionary
    remainder is nothing and what the month still has to spend is exactly the one bill."""
    await _seed_the_rent(db_session)

    for day in (4, 5):
        with time_machine.travel(f"2026-08-{day:02d} 12:00:00", tick=False):
            body = (await client.get("/api/v1/dashboard/forecast")).json()
        assert [u["expected_date"] for u in body["upcoming_recurring"]] == [
            _PREDICTED.isoformat()
        ], f"on {day} August the unbooked rent left the forecast's list"
        assert body["expected_expenses_remaining"] == pytest.approx(1000.0), (
            f"on {day} August the forecast lost the rent it still has to pay"
        )

    await _the_bank_books_the_rent(db_session)
    with time_machine.travel("2026-08-05 12:00:00", tick=False):
        body = (await client.get("/api/v1/dashboard/forecast")).json()
    assert body["upcoming_recurring"] == []
    assert body["actual_expenses"] == pytest.approx(1000.0)
    assert body["expected_expenses_remaining"] == pytest.approx(0.0), "the rent counted twice"


async def test_the_copilot_counts_the_rent_the_card_counts(db_session: AsyncSession) -> None:
    """`_projected_bills` is behind the copilot's safe-to-spend and bills answers, its affordability
    tool and the digest."""
    await _seed_the_rent(db_session)

    bills = await assistant._projected_bills(
        db_session, today=date(2026, 8, 5), until=_AUGUST_END
    )

    assert [group.next_expected_date for group, _amount in bills] == [_PREDICTED]
    assert bills[0][1] == Money(Decimal(1000), "EUR")

    await _the_bank_books_the_rent(db_session)
    after = await assistant._projected_bills(
        db_session, today=date(2026, 8, 5), until=_AUGUST_END
    )
    assert after == []


async def test_a_bill_still_due_is_still_active(db_session: AsyncSession) -> None:
    """THE ONE ANSWER HOLDS ON THE LAST DAY TOO (#1639). The forecast's fixed costs and an
    envelope's planned charges read active groups only; Safe to spend, the forecast's list and the
    copilot read every group. On 4 September the rent is 30 days past its day of 5 August and still
    due, so it has to be active as well, or those surfaces part for a day: 61 days after the last
    booking is past two rounded medians of 30 and inside two calendar months of 31."""
    await _seed_the_rent(db_session)

    groups = await detect_recurring_expenses(db_session, reference=date(2026, 9, 4))

    assert len(groups) == 1
    rent = groups[0]
    assert rent.next_expected_date == _PREDICTED
    assert bills_due(rent, today=date(2026, 9, 4), until=date(2026, 9, 30)) != []
    assert rent.is_active is True
