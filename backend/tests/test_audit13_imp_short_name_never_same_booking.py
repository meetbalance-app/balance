"""Audit 13, IMP: a booking whose counterparty has fewer than four letters is never "the same" twice.

`same_booking.counterparty_similarity` reads each side's name through `category_memory.normalize_name`,
which answers None for a name of fewer than four letters and digits (`_MIN_NAME_KEY_LENGTH = 4`, a rule
for category-memory keys), and then returns 0.0 — even when both sides name the party identically. So
the second source's copy of a card payment at KFC, CVS, H&M, BP, C&A or AT&T is never marked as a
duplicate: a statement imported first and the bank sync after it (the order the docs advise for older
history) leave the payment twice, and the duplicates screen offers it neither (same rule).
"""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.same_booking import SyncArrivals, reconcile_sync_arrivals
from app.services.sync_service import _upsert_transactions

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize(
    ("statement_name", "bank_name"),
    [("KFC", "KFC"), ("H&M", "H&M"), ("CVS/PHARMACY #1234", "CVS")],
    ids=["KFC-both", "H&M-both", "CVS-short-on-the-sync"],
)
async def test_the_sync_marks_its_copy_of_an_imported_card_payment_with_a_short_name(
    db_session: AsyncSession, statement_name: str, bank_name: str
) -> None:
    account = Account(id="acc_short", iban="NL00SYNC0000000444", name="Checking", balance=0.0,
                      currency="EUR", is_active=True, is_manual=False, is_own_account=True)
    imported = Transaction(
        id="imp_statement_line_1", account_id=account.id, booking_date=date(2026, 5, 10),
        value_date=date(2026, 5, 10), amount=-9.99, currency="EUR", counterparty_name=statement_name,
        description=statement_name, is_manual_override=False, is_internal_transfer=False,
    )
    db_session.add_all([account, imported])
    await db_session.commit()

    arrivals = SyncArrivals()
    await _upsert_transactions(db_session, account.id, [{
        "entry_reference": "eb_card_short",
        "status": "BOOK",
        "booking_date": "2026-05-10",
        "transaction_amount": {"amount": "9.99", "currency": "EUR"},
        "credit_debit_indicator": "DBIT",
        "creditor": {"name": bank_name},
    }], arrivals=arrivals)
    await db_session.flush()
    done = await reconcile_sync_arrivals(db_session, account.id, arrivals, asked_from=date(2026, 5, 1))

    assert done.marked == {"eb_card_short": "imp_statement_line_1"}, (
        f"the synced EUR 9.99 at {bank_name!r} on 10 May stays beside the imported one at "
        f"{statement_name!r} (marked: {done.marked}): the payment counts twice; right is the synced "
        "copy marked as the statement row's duplicate, as for any name of four letters or more"
    )


async def test_a_pending_card_payment_with_a_short_name_is_settled_into_its_booking(
    db_session: AsyncSession,
) -> None:
    """The bank books the pending payment under a new id (docs/help/safe-to-spend.md: "often under a
    new reference"). `replacement_drift` asks the same name rule, so the booking never replaces it."""
    account = Account(id="acc_short_p", iban="NL00SYNC0000000445", name="Checking", balance=0.0,
                      currency="EUR", is_active=True, is_manual=False, is_own_account=True)
    db_session.add(account)
    await db_session.commit()

    def raw(ref: str, status: str, day: str) -> dict:
        return {"entry_reference": ref, "status": status, "booking_date": day,
                "transaction_amount": {"amount": "9.99", "currency": "EUR"},
                "credit_debit_indicator": "DBIT", "creditor": {"name": "KFC"}}

    first = SyncArrivals()
    await _upsert_transactions(db_session, account.id, [raw("eb_pending", "PDNG", "2026-05-10")], arrivals=first)
    await db_session.flush()
    await reconcile_sync_arrivals(db_session, account.id, first, asked_from=date(2026, 5, 1))
    await db_session.commit()

    second = SyncArrivals()
    await _upsert_transactions(db_session, account.id, [raw("eb_booked", "BOOK", "2026-05-11")], arrivals=second)
    await db_session.flush()
    done = await reconcile_sync_arrivals(db_session, account.id, second, asked_from=date(2026, 5, 1))

    assert done.settled == {"eb_pending": "eb_booked"}, (
        f"the booking of the pending EUR 9.99 at 'KFC' did not replace it (settled: {done.settled}, "
        f"retired as gone: {done.retired}): the Hidden tab says 'no longer listed by your bank' and the "
        "reader's category and notes on the pending row are not handed to the booking; right is "
        "{'eb_pending': 'eb_booked'}, as for a name of four letters or more"
    )


@pytest.mark.parametrize(
    ("a", "b", "same"),
    [("KFC", "kfc", True), ("H&M", "H & M", True), ("CVS", "CVS/PHARMACY #1234", True),
     ("H&M", "H&M HENNES", True), ("NS", "NS INTERNATIONAL", True), ("A", "a", True),
     ("BP", "ABP ZORG", False), ("KFC", "KFD", False), ("Q8", "SHELL", False),
     ("NS", "NSPYRE BV", False), ("A", "AHOLD DELHAIZE", False), ("A", "A B C STORE", False),
     ("Car", "CARREFOUR", False), ("Bob", "BOBBI BROWN", False), ("123", "12345 POLICE FINE", False),
     ("BP", "BPOST", False)],
)
async def test_a_short_name_is_read_whole(a: str, b: str, same: bool) -> None:
    from app.services.same_booking import Booking, counterparty_similarity

    def booking(name: str) -> Booking:
        return Booking(key=name, booking_date=date(2026, 5, 10), amount=-9.99, currency="EUR",
                       counterparty_name=name, counterparty_iban=None, description=None)

    assert (counterparty_similarity(booking(a), booking(b)) == 1.0) is same
    assert (counterparty_similarity(booking(b), booking(a)) == 1.0) is same
