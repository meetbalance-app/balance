"""Insights on a young ledger (#1713): the recurring-costs and category-trend insights start at the
first month the ledger saw whole (`observed_months.first_whole_month`), as their siblings do.

`_subscription_creep` called every recurring charge first seen in the last 180 days "new", so on a
ledger younger than that every charge was new. `_category_trend` filled a month before the ledger
with 0.0, so a steady amount each month read as a rise. Every calendar day is derived from
`today_local()`.
"""
from __future__ import annotations

import itertools
from datetime import date, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.month_bounds import month_bounds_exclusive
from app.core.timezone import today_local
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.insights import detect_insights
from tests.conftest import BaseCurrency

_ids = itertools.count()


@pytest.fixture(autouse=True)
def _on_both_bases(base_currency: BaseCurrency) -> None:
    """Every test here runs with EUR and with USD as the base, its rows in that base (#1849)."""
    global _BASE
    _BASE = base_currency.code


_BASE = "EUR"

#: Four monthly direct debits: (name, day of the month, amount). 140 a month together.
_CHARGES = (("Streamly", 2, 15.0), ("Gymly", 5, 25.0), ("Cloudly", 12, 40.0), ("Newsly", 20, 60.0))


def _first_of(months_back: int) -> date:
    """The 1st of the month ``months_back`` months before the running one."""
    first = today_local().replace(day=1)
    for _ in range(months_back):
        first = (first - timedelta(days=1)).replace(day=1)
    return first


def _debit(day: date, amount: float, *, name: str, category_id: str | None = None,
           mandate: str | None = None) -> Transaction:
    return Transaction(
        id=f"txn_1713_{next(_ids)}", account_id="acc_1713", booking_date=day, value_date=day,
        amount=-amount, currency=_BASE, counterparty_name=name, category_id=category_id,
        sepa_mandate_ref=mandate, is_internal_transfer=False,
    )


async def _ledger(db: AsyncSession, rows: list[Transaction]) -> None:
    db.add(Account(id="acc_1713", iban="NL00TEST0000001713", name="Current", balance=2000.0,
                   currency=_BASE, is_active=True, is_manual=False))
    await db.flush()
    db.add_all(rows)
    await db.commit()


def _four_charges_from(months_back: int) -> list[Transaction]:
    """The four charges each month from ``months_back`` months ago up to today."""
    today = today_local()
    rows = []
    for k in range(months_back, -1, -1):
        for name, day, amount in _CHARGES:
            booked = _first_of(k).replace(day=day)
            if booked <= today:
                rows.append(_debit(booked, amount, name=name, mandate=f"MND-{name.upper()}"))
    return rows


async def test_four_charges_on_a_ledger_begun_at_a_months_end_are_not_new(
    db_session: AsyncSession,
) -> None:
    """The ledger begins on the last day of the month three months back (end of June on 28
    September) and the four charges run from the month after. Nothing says they were not there
    before the ledger, so nothing says they are new."""
    started = month_bounds_exclusive(_first_of(3))[1] - timedelta(days=1)
    await _ledger(db_session, [_debit(started, 42.0, name="Corner shop"), *_four_charges_from(2)])

    found = await detect_insights(db_session, reference=today_local(), limit=12)

    assert [i for i in found if i.kind == "subscription_creep"] == []


async def test_the_same_charges_after_a_whole_month_without_them_are_new(
    db_session: AsyncSession,
) -> None:
    """Control: the ledger begins on the 1st of the month three months back and the four charges
    begin the month after. That month was seen whole without them, so they started since."""
    await _ledger(db_session, [_debit(_first_of(3), 42.0, name="Corner shop"),
                               *_four_charges_from(2)])

    found = await detect_insights(db_session, reference=today_local(), limit=12)

    (creep,) = [i for i in found if i.kind == "subscription_creep"]
    assert creep.evidence["count"] == 4


async def test_the_same_groceries_each_month_on_a_ledger_begun_mid_month_are_not_rising(
    db_session: AsyncSession,
) -> None:
    """The ledger begins on the 15th of the month five months back (mid-April on 28 September),
    with 150 on groceries each month. The month before it was read as 0, and the steady 150 as a
    rise."""
    await _ledger(db_session, [
        _debit(_first_of(k).replace(day=15), 150.0, name="Supermarket", category_id="cat_groceries")
        for k in range(5, 0, -1)
    ])

    found = await detect_insights(db_session, reference=today_local(), limit=12)

    assert [i for i in found if i.kind == "category_trend"] == []
