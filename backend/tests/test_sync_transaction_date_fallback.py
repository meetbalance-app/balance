"""A transaction that carries only `transaction_date` is stored, dated by it (#1181).

Measured on the maintainer's install, 15 September 2026, the first sync after PayPal was linked
again: every PayPal transaction arrived without `booking_date` or `value_date` and was skipped —
one WARNING per row in the journal, nothing on screen, an account at € 0,00 with no history
while the bank was delivering. `transaction_date`, the moment of payment, was read and stored
but never counted as the date the row could stand on.
"""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.sync_service import _upsert_transactions

ACCOUNT = "acc-paypal-dates"


async def _account(db: AsyncSession) -> None:
    db.add(Account(id=ACCOUNT, iban=ACCOUNT, name="PayPal", balance=0.0, currency="EUR", is_active=True, is_manual=False))
    await db.commit()


async def _stored(db: AsyncSession) -> list[Transaction]:
    await db.flush()
    db.expire_all()
    return list(
        (await db.execute(select(Transaction).where(Transaction.account_id == ACCOUNT).order_by(Transaction.id)))
        .scalars()
        .all()
    )


@pytest.mark.asyncio
async def test_a_transaction_with_only_a_transaction_date_is_stored_on_that_date(db_session: AsyncSession) -> None:
    rows = [
        {
            "entry_reference": "04K01224RH5801817",
            "transaction_date": "2026-09-12",
            "transaction_amount": {"amount": "12.50", "currency": "EUR"},
            "credit_debit_indicator": "DBIT",
            "remittance_information": ["Webshop"],
        },
        {
            # No date at all: still refused — a row has to stand on some date.
            "entry_reference": "05265161BE458823N",
            "transaction_amount": {"amount": "3.00", "currency": "EUR"},
            "credit_debit_indicator": "DBIT",
        },
    ]

    await _account(db_session)
    inserted = await _upsert_transactions(db_session, ACCOUNT, rows)
    stored = await _stored(db_session)

    assert inserted == 1, "the row with a transaction_date was skipped"
    assert [(t.id, t.booking_date, t.value_date, t.transaction_date) for t in stored] == [
        ("04K01224RH5801817", date(2026, 9, 12), date(2026, 9, 12), date(2026, 9, 12))
    ]


@pytest.mark.asyncio
async def test_booking_and_value_date_still_come_first(db_session: AsyncSession) -> None:
    """The fallback is a fallback: a bank that sends all three keeps booking as booking."""
    rows = [
        {
            "entry_reference": "ref-all-three",
            "booking_date": "2026-09-14",
            "value_date": "2026-09-13",
            "transaction_date": "2026-09-12",
            "transaction_amount": {"amount": "1.00", "currency": "EUR"},
            "credit_debit_indicator": "DBIT",
        }
    ]

    await _account(db_session)
    await _upsert_transactions(db_session, ACCOUNT, rows)
    stored = await _stored(db_session)

    assert [(t.booking_date, t.value_date, t.transaction_date) for t in stored] == [
        (date(2026, 9, 14), date(2026, 9, 13), date(2026, 9, 12))
    ]
