"""A pending row the reader categorised takes its booking under the same id (audit 13, IMP-4).

A card payment arrives pending (`PDNG`, EUR 40.00 at a restaurant). The reader files it under a
category the same evening, which sets `is_manual_override` (`PATCH /transactions/{id}`,
endpoints/transactions.py "txn.is_manual_override = True"). Two days later the bank lists the SAME
id as booked (`BOOK`) for EUR 46.00, the tip included. `_upsert_transactions` skips every row with
`is_manual_override` ("never touched by sync"), so the stored row keeps the pending amount and the
pending status for good: the booked amount never arrives, and the row stays "not booked" — which
`moved_its_balance` leaves out of every balance walk (#1743).
"""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.same_booking import is_pending
from app.services.sync_service import _upsert_transactions

pytestmark = pytest.mark.asyncio


def _raw(status: str, amount: str, booking_date: str) -> dict:
    return {
        "entry_reference": "eb_card_4711",
        "status": status,
        "booking_date": booking_date,
        "transaction_amount": {"amount": amount, "currency": "EUR"},
        "credit_debit_indicator": "DBIT",
        "creditor": {"name": "Restaurant De Haven"},
        "remittance_information": ["Restaurant De Haven Amsterdam"],
    }


async def test_the_booking_of_a_categorised_pending_row_updates_its_amount_and_status(
    db_session: AsyncSession,
) -> None:
    account = Account(id="acc_pend", iban="NL00SYNC0000004711", name="Checking", balance=0.0,
                      currency="EUR", is_active=True, is_manual=False, is_own_account=True)
    db_session.add(account)
    await db_session.flush()

    await _upsert_transactions(db_session, account.id, [_raw("PDNG", "40.00", "2026-06-05")])
    await db_session.commit()
    row = await db_session.get(Transaction, "eb_card_4711")
    assert row is not None and is_pending(row.raw_payload) and row.amount == -40.0

    # The reader files it by hand while it is pending: what the category edit route sets.
    db_session.add(Category(id="cat_dining_4711", name="Dining out"))
    row.category_id = "cat_dining_4711"
    row.is_manual_override = True
    row.is_locked_by_user = True
    row.notes = "Dinner with the team"
    await db_session.commit()

    await _upsert_transactions(db_session, account.id, [_raw("BOOK", "46.00", "2026-06-07")])
    await db_session.commit()
    await db_session.refresh(row)

    seen = (row.amount, row.booking_date, "PDNG" if is_pending(row.raw_payload) else "BOOK")
    assert seen == (-46.0, date(2026, 6, 7), "BOOK"), (
        f"after the bank booked the payment (same id, EUR 46.00 on 7 June) the ledger still shows "
        f"{seen}: the pending amount and status, frozen because the reader had categorised the row; "
        "right is (-46.0, 2026-06-07, 'BOOK') with the reader's category kept"
    )
    kept = (row.category_id, row.is_manual_override, row.is_locked_by_user, row.notes)
    assert kept == ("cat_dining_4711", True, True, "Dinner with the team"), (
        f"the booking landed but took the reader's work with it: {kept}"
    )

    # Booked now, the row is the reader's again: a later listing with another amount changes nothing.
    await _upsert_transactions(db_session, account.id, [_raw("BOOK", "50.00", "2026-06-08")])
    await db_session.commit()
    await db_session.refresh(row)
    assert (row.amount, row.booking_date) == (-46.0, date(2026, 6, 7))


async def test_a_categorised_pending_row_the_bank_booked_is_not_taken_off_the_balance_again(
    db_session: AsyncSession,
) -> None:
    from datetime import timedelta

    from app.core.timezone import today_local
    from app.services.same_booking import unbooked_debits

    account = Account(id="acc_pend2", iban="NL00SYNC0000004712", name="Checking", balance=0.0,
                      currency="EUR", is_active=True, is_manual=False, is_own_account=True)
    db_session.add(account)
    await db_session.flush()
    paid, booked = today_local() - timedelta(days=3), today_local() - timedelta(days=1)

    await _upsert_transactions(db_session, account.id, [_raw("PDNG", "40.00", paid.isoformat())])
    await db_session.commit()
    row = await db_session.get(Transaction, "eb_card_4711")
    assert row is not None
    row.is_manual_override = True
    await db_session.commit()
    await _upsert_transactions(db_session, account.id, [_raw("BOOK", "46.00", booked.isoformat())])
    await db_session.commit()

    # The bank's booked balance already holds the EUR 46.00: no debit of it is still unbooked.
    still_unbooked = await unbooked_debits(db_session, Account.id == account.id)
    assert still_unbooked == [], (
        f"the buffer still takes {still_unbooked} off the booked balance as a pending debit, after "
        "the bank booked that payment (the booked balance holds it already); right is nothing"
    )
