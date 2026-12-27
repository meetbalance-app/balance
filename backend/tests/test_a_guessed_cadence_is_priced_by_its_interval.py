"""A cadence no band fits is priced by its interval and named unknown (#2164, item 1).

A pinned or mandate-backed group is admitted without the interval gates, and when its median
interval fits no band (weekly 5-10, monthly 24-38, quarterly 80-100, yearly 330-400 days) the
detector filed it as "monthly" and priced it so: two bookings of 100 75 days apart stood on the
fixed costs and the subscriptions card as 100 a month, under the word "monthly". #2151 stopped the
profile storing that guess; the figure and the word stayed. The monthly equivalent is now the
annual cost's twelfth, 365 / 12 over the median interval (40.56 for 75 days), the level of a year
ago is priced the same way, and the cadence is "unknown", which the endpoint's schema accepts. One
booking measures no interval: it is "unknown" as well, at one payment a month, as it was. Bookings
a month apart are unchanged. A rise of such a bill is still a price creep in Insights, which read
only the three calendar cadences and would have dropped the word it no longer has. Today is pinned
on 18 November 2025.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.transaction import Transaction
from app.services.insights import detect_insights
from app.services.recurring_expenses import (
    RecurringExpenseGroup,
    detect_recurring_expenses,
    invalidate_recurring_cache,
)
from tests.test_engine import _account

pytestmark = pytest.mark.asyncio

TODAY = date(2025, 11, 18)
NOW = "2025-11-18 12:00:00"
_KEY = ("iban", "NL00GYMS0000021641")
_MANDATE = {
    "bank_transaction_code": {"description": "SDD-CREDITOR"},
    "reference_number_schema": "SDDM",
    "remittance_information": ["SEPA Incasso algemeen doorlopend", "Machtiging: 2164"],
}


def _booking(n: int, day: date, *, pinned: bool, mandate: bool) -> Transaction:
    """A payment of 100 to one club, pinned as recurring by the reader and/or under a mandate."""
    return Transaction(
        id=f"t2164_gym_{n}", account_id="acc_2164_gym", booking_date=day, amount=-100.0,
        currency="EUR", counterparty_iban=_KEY[1], counterparty_name="Club 2164",
        description="SEPA Incasso algemeen doorlopend Machtiging: 2164" if mandate else "Club 2164",
        sepa_mandate_ref="2164" if mandate else None,
        raw_payload=_MANDATE if mandate else None,
        is_internal_transfer=False, is_recurring_override=True if pinned else None,
    )


async def _ledger(
    db: AsyncSession, days: list[date], *, pinned: bool = True, mandate: bool = False
) -> RecurringExpenseGroup:
    db.add(_account("acc_2164_gym", "NL94GYMS0000021641"))
    await db.flush()
    db.add_all(_booking(n, day, pinned=pinned, mandate=mandate) for n, day in enumerate(days))
    await db.commit()
    invalidate_recurring_cache()
    groups = await detect_recurring_expenses(db, reference=TODAY)
    found = [g for g in groups if (g.key_kind, g.key_value) == _KEY]
    assert len(found) == 1
    return found[0]


def _amounts(group: RecurringExpenseGroup) -> tuple[Decimal, Decimal]:
    assert group.figures is not None
    return group.figures.monthly_equivalent.amount, group.figures.annual_cost.amount


@pytest.mark.parametrize(
    ("pinned", "mandate"),
    [(True, True), (True, False), (False, True)],
    ids=["pinned-and-mandate", "pinned", "mandate"],
)
async def test_bookings_75_days_apart_cost_a_twelfth_of_their_year(
    db_session: AsyncSession, pinned: bool, mandate: bool
) -> None:
    group = await _ledger(
        db_session, [TODAY - timedelta(days=78), TODAY - timedelta(days=3)],
        pinned=pinned, mandate=mandate,
    )

    monthly, annual = _amounts(group)
    # Before: 100.00 a month under "monthly", beside an annual cost of 486.67.
    assert group.cadence == "unknown" and group.cadence_guessed
    assert monthly == Decimal("40.56")
    assert annual == Decimal("486.67")


async def test_a_year_ago_is_priced_by_the_same_interval(db_session: AsyncSession) -> None:
    """Every 50 days from 390 days back: two payments lie before the year-ago cut."""
    group = await _ledger(db_session, [TODAY - timedelta(days=390 - 50 * n) for n in range(8)])

    assert group.figures is not None and group.figures.monthly_equivalent_year_ago is not None
    # 100 x 365 / 12 / 50; before: 100.00 for both.
    assert group.figures.monthly_equivalent.amount == Decimal("60.83")
    assert group.figures.monthly_equivalent_year_ago.amount == Decimal("60.83")


async def test_one_booking_is_unknown_at_one_payment_a_month(db_session: AsyncSession) -> None:
    group = await _ledger(db_session, [TODAY - timedelta(days=3)])

    monthly, _annual = _amounts(group)
    assert group.cadence == "unknown"
    assert monthly == Decimal("100.00")


async def test_bookings_a_month_apart_stay_monthly(db_session: AsyncSession) -> None:
    group = await _ledger(db_session, [TODAY - timedelta(days=33), TODAY - timedelta(days=3)])

    monthly, _annual = _amounts(group)
    assert group.cadence == "monthly" and not group.cadence_guessed
    assert monthly == Decimal("100.00")


@time_machine.travel(NOW, tick=False)
async def test_the_endpoint_answers_unknown(client: AsyncClient, db_session: AsyncSession) -> None:
    """The response's cadence was a closed list of four: "unknown" would have failed the whole list."""
    await _ledger(db_session, [TODAY - timedelta(days=78), TODAY - timedelta(days=3)])
    invalidate_recurring_cache()

    response = await client.get("/api/v1/dashboard/recurring")

    assert response.status_code == 200, response.text
    row = next(item for item in response.json() if item["key_value"] == _KEY[1])
    assert row["cadence"] == "unknown"
    assert Decimal(str(row["monthly_equivalent"])) == Decimal("40.56")


async def test_a_rise_is_still_a_price_creep(db_session: AsyncSession) -> None:
    """Every 50 days under a mandate, 30 three times and then 36: the two before the year-ago cut
    were 30. A month is 365 / 12 / 50 of a payment, so 21.90 now against 18.25 a year ago."""
    db_session.add(_account("acc_2164_gym", "NL94GYMS0000021641"))
    await db_session.flush()
    for n in range(8):
        day = TODAY - timedelta(days=390 - 50 * n)
        db_session.add(Transaction(
            id=f"t2164_creep_{n}", account_id="acc_2164_gym", booking_date=day,
            amount=-30.0 if n < 3 else -36.0, currency="EUR", counterparty_iban=_KEY[1],
            counterparty_name="Club 2164", sepa_mandate_ref="2164", is_internal_transfer=False,
        ))
    await db_session.commit()
    invalidate_recurring_cache()

    insights = await detect_insights(db_session, reference=TODAY, limit=12)

    creep = [i for i in insights if i.kind == "price_creep"]
    # Before: no insight, the cadence it read was no longer one of its three.
    assert len(creep) == 1
    assert creep[0].evidence["cadence"] == "unknown"
    assert creep[0].evidence["new_amount"] == pytest.approx(21.90)
    assert creep[0].evidence["old_amount"] == pytest.approx(18.25)
    assert "ly increase" not in (creep[0].suggested_action or "")
