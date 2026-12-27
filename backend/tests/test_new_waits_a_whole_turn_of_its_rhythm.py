"""A recurring charge is new only after the ledger saw a whole turn of its rhythm without it (#1781).

`_new_recurring` called every charge first seen in the last 75 days new, so on a ledger younger than
that every charge was. `_subscription_creep` waited for one whole month without the charge (#1713),
which says nothing about a quarterly or a yearly one: a month without it is a month it was not due.
Both now ask for a whole turn of the charge's own cadence, as the detector steps it, after the
first month the ledger saw whole. Every calendar day is derived from `today_local()`.
"""
from __future__ import annotations

import itertools
from datetime import date, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.insights import detect_insights

_ids = itertools.count()


def _first_of_month_before(day: date, months_back: int) -> date:
    """The 1st of the month ``months_back`` months before the one ``day`` falls in."""
    first = day.replace(day=1)
    for _ in range(months_back):
        first = (first - timedelta(days=1)).replace(day=1)
    return first


def _debit(day: date, amount: float, *, name: str, mandate: str | None = None) -> Transaction:
    return Transaction(
        id=f"txn_1781_{next(_ids)}", account_id="acc_1781", booking_date=day, value_date=day,
        amount=-amount, currency="EUR", counterparty_name=name, sepa_mandate_ref=mandate,
        is_internal_transfer=False,
    )


def _monthly(name: str, amount: float) -> list[Transaction]:
    """A direct debit 60, 30 and 0 days ago: a monthly charge first seen 60 days ago."""
    today = today_local()
    return [_debit(today - timedelta(days=back), amount, name=name, mandate=f"MND-{name.upper()}")
            for back in (60, 30, 0)]


async def _ledger(db: AsyncSession, rows: list[Transaction]) -> None:
    db.add(Account(id="acc_1781", iban="NL00TEST0000001781", name="Current", balance=2000.0,
                   currency="EUR", is_active=True, is_manual=False))
    await db.flush()
    db.add_all(rows)
    await db.commit()


async def test_a_charge_that_opened_the_ledger_is_not_new(db_session: AsyncSession) -> None:
    """The ledger begins with the charge itself, 60 days ago. It may have run for years before the
    ledger did, so nothing says it started."""
    await _ledger(db_session, _monthly("Streamly", 15.0))

    found = await detect_insights(db_session, reference=today_local(), limit=12)

    assert [i.merchant for i in found if i.kind == "new_recurring"] == []


async def test_the_same_charge_after_a_whole_month_without_it_is_new(
    db_session: AsyncSession,
) -> None:
    """Control: the ledger begins on the 1st four months back, so it saw whole months without the
    charge before its first payment. That one started."""
    today = today_local()
    await _ledger(db_session, [_debit(_first_of_month_before(today, 4), 42.0, name="Corner shop"),
                               *_monthly("Streamly", 15.0)])

    found = await detect_insights(db_session, reference=today, limit=12)

    assert [i.merchant for i in found if i.kind == "new_recurring"] == ["Streamly"]


async def test_a_quarterly_charge_needs_a_whole_quarter_without_it(
    db_session: AsyncSession,
) -> None:
    """A quarterly premium first paid 96 days ago, on a ledger that saw two whole months before it
    and not three: the quarter before it may have held a payment. Two monthly charges begun since
    are new; the premium is not, so the creep counts two."""
    today = today_local()
    first_premium = today - timedelta(days=96)
    await _ledger(db_session, [
        _debit(_first_of_month_before(first_premium, 2), 42.0, name="Corner shop"),
        _debit(first_premium, 90.0, name="Insurely", mandate="MND-INSURELY"),
        _debit(today - timedelta(days=5), 90.0, name="Insurely", mandate="MND-INSURELY"),
        *_monthly("Streamly", 15.0),
        *_monthly("Gymly", 25.0),
    ])

    found = await detect_insights(db_session, reference=today, limit=12)

    (creep,) = [i for i in found if i.kind == "subscription_creep"]
    assert creep.evidence["count"] == 2
    assert abs(creep.evidence["monthly_total"] - 40.0) < 0.01
