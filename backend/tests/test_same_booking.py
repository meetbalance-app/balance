"""What the reader put on a row the sync hides goes to the row that stays, receipts included (#1980).

A pending row the bank books under a new id is hidden behind its booking, and the booking takes over
the reader's work on it: the category, a note, the name they gave the party, a split, the transfer
mark (`same_booking._hand_over`). Two things stayed behind:

  * THE RECEIPTS. A receipt the reader attached to the pending row stayed on it, hidden.
  * ALL OF IT, WHEN THAT BOOKING WAS A STATEMENT ROW'S COPY. The same check then marks the booking as
    the copy of a statement row imported earlier and hides it as well: the reader's work sat on two
    hidden rows, and the row the reader sees carried none of it. Now the statement row takes it
    over, as the booking did, and with the transfer mark it takes the move the mark made on a
    hand-kept account, so one payment still moves that balance once (#1566).

Every name and figure here is made up.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.models.account import Account
from app.models.transaction import Transaction
from app.models.transaction_attachment import AttachmentOcrStatus, TransactionAttachment
from app.services.same_booking import SyncArrivals, reconcile_sync_arrivals
from app.services.transfer_matcher import match_internal_transfers
from tests.sync_harness import run_sync, wire_balance

pytestmark = pytest.mark.asyncio

CHECKING = "chk1980"
CHECKING_IBAN = "NL00CHKS0000019800"
POT = "pot1980"
POT_IBAN = "NL00POTS0000019801"
CREATED = datetime(2026, 1, 1, 12, 0)
#: The day the reader stated the pot's balance; every row below is dated after it, so each counts.
STATED = date(2026, 5, 1)
PENDING_DAY = "2026-05-20"
#: The bank books the payment a day after it listed it as pending.
BOOKED_DAY = "2026-05-21"
SPLIT = [
    {"category_id": "cat_groceries", "amount": -25.0},
    {"category_id": "cat_home", "amount": -15.0},
]


def _eb(ref: str, day: str, amount: str, name: str, iban: str | None = None, *, status: str = "BOOK") -> dict:
    """One payment out as Enable Banking sends it."""
    row: dict = {
        "entry_reference": ref,
        "status": status,
        "booking_date": day,
        "value_date": day,
        "transaction_amount": {"amount": amount, "currency": "EUR"},
        "credit_debit_indicator": "DBIT",
        "creditor": {"name": name},
        "remittance_information": [name],
    }
    if iban:
        row["creditor_account"] = {"iban": iban}
    return row


async def _sync(db: AsyncSession, *page: dict) -> None:
    """A real sync of the linked checking account, answered by the page the test wrote."""
    account = {
        "uid": CHECKING, "id": CHECKING, "name": "Betaalrekening", "currency": "EUR",
        "cash_account_type": "CACC", "account_id": {"iban": CHECKING_IBAN},
    }
    await run_sync(db, [account], {CHECKING: wire_balance("100.00")}, pages={CHECKING: [list(page)]})


def _statement_row(txn_id: str, amount: float, name: str, iban: str | None = None) -> Transaction:
    """The statement's line of the payment, imported before the bank booked it."""
    return Transaction(
        id=txn_id, account_id=CHECKING, booking_date=date.fromisoformat(BOOKED_DAY), amount=amount,
        currency="EUR", counterparty_name=name, counterparty_iban=iban, description=name,
    )


def _receipt(txn_id: str, extracted: float) -> TransactionAttachment:
    return TransactionAttachment(
        transaction_id=txn_id, filename="receipt.pdf", storage_path="data/attachments/1980/receipt.pdf",
        content_type="application/pdf", file_size=1, ocr_status=AttachmentOcrStatus.matched,
        extracted_amount=extracted,
    )


async def _rows(db: AsyncSession) -> dict[str, Transaction]:
    result = await db.execute(select(Transaction).execution_options(populate_existing=True))
    return {row.id: row for row in result.scalars().all()}


async def _receipts(db: AsyncSession) -> list[tuple[str | None, int | None]]:
    """Where each receipt is, and its amount's twin, as the database holds them."""
    result = await db.execute(
        select(TransactionAttachment.transaction_id, TransactionAttachment.extracted_amount_minor)
    )
    return [(row[0], row[1]) for row in result.all()]


async def _pot_balance(db: AsyncSession) -> float:
    pot = await db.get(Account, POT)
    assert pot is not None
    await db.refresh(pot)
    return pot.balance


def _pot(name: str) -> Account:
    return Account(
        id=POT, iban=POT_IBAN, name=name, balance=1000.0, currency="EUR", is_active=True,
        is_manual=True, is_own_account=True, balance_as_of=STATED, created_at=CREATED,
    )


async def test_a_handed_over_booking_that_becomes_a_copy_leaves_the_readers_work_on_the_visible_row(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The issue's case: a pending payment the reader filed, gave a note, a name, a split and a
    receipt; a statement of the same month imported; then the bank books the payment under a new
    id. The booking replaces the pending row and is the statement row's copy, so both are hidden.
    The statement row, the one the reader sees, carries their work. It carried none: the category,
    the note and the rest sat on the hidden booking, and the receipt on the hidden pending row."""
    await _sync(db_session, _eb("p-1980", PENDING_DAY, "40.00", "Boekhandel Plein", status="PDNG"))
    response = await client.patch(
        "/api/v1/transactions/p-1980",
        json={
            "category_id": "cat_shopping", "notes": "Birthday present",
            "counterparty_label": "Bookshop", "splits": SPLIT,
        },
    )
    assert response.status_code == 200, response.text
    db_session.add_all([_receipt("p-1980", 40.0), _statement_row("imp_1980", -40.0, "Boekhandel Plein")])
    await db_session.commit()

    await _sync(db_session, _eb("b-1980", BOOKED_DAY, "40.00", "Boekhandel Plein"))

    rows = await _rows(db_session)
    assert rows["p-1980"].duplicate_of_id == "b-1980", "the booking replaced the pending row"
    assert rows["b-1980"].duplicate_of_id == "imp_1980", "and is the statement row's copy"
    visible = rows["imp_1980"]
    assert visible.duplicate_of_id is None
    assert (visible.category_id, visible.is_manual_override) == ("cat_shopping", True)
    assert visible.notes == "Birthday present"
    assert visible.counterparty_label == "Bookshop"
    assert visible.splits == SPLIT
    assert await _receipts(db_session) == [("imp_1980", 4000)], "the receipt is on the visible row"


async def test_a_receipt_goes_with_the_hand_over_to_the_booking(
    db_session: AsyncSession,
) -> None:
    """No statement row: the booking that replaces the pending row is the row that stays, and the
    receipt on the pending row goes to it. It stayed on the hidden pending row."""
    await _sync(db_session, _eb("p-1980", PENDING_DAY, "40.00", "Boekhandel Plein", status="PDNG"))
    db_session.add(_receipt("p-1980", 40.0))
    await db_session.commit()

    await _sync(db_session, _eb("b-1980", BOOKED_DAY, "40.00", "Boekhandel Plein"))

    rows = await _rows(db_session)
    assert rows["p-1980"].duplicate_of_id == "b-1980"
    assert rows["b-1980"].duplicate_of_id is None
    assert await _receipts(db_session) == [("b-1980", 4000)]


async def test_a_receipt_handed_over_follows_the_currency_of_the_row_that_stays(
    db_session: AsyncSession,
) -> None:
    """A receipt's amount has a twin in whole minor units of its transaction's currency, which a
    trigger writes (#1847) and the session reads back after a flush (#1849). Handed over, the twin
    is the new row's, in the database and on the object the session holds: in a currency of three
    decimals, and again when that row's currency changes; a change on the hidden row moves it no
    more. Driven through the sync's own check, so the receipt is moved the way a sync moves it."""
    day = date(2026, 5, 20)
    db_session.add_all([
        Account(
            id=CHECKING, iban=CHECKING_IBAN, name="Rekening", balance=0.0, currency="KWD",
            is_active=True, is_own_account=True, created_at=CREATED,
        ),
        Transaction(
            id="p-kwd", account_id=CHECKING, booking_date=day, amount=-12.345, currency="KWD",
            counterparty_name="Souq", description="Souq", raw_payload={"status": "PDNG"},
        ),
        Transaction(
            id="b-kwd", account_id=CHECKING, booking_date=day + timedelta(days=1), amount=-12.345,
            currency="KWD", counterparty_name="Souq", description="Souq", raw_payload={"status": "BOOK"},
        ),
    ])
    receipt = _receipt("p-kwd", 12.34)
    db_session.add(receipt)
    await db_session.commit()
    assert receipt.extracted_amount_minor == 12340, "three decimals: the fixture is what it says"

    arrivals = SyncArrivals()
    arrivals.note("b-kwd", day + timedelta(days=1), is_new=True, pending=False)
    reconciled = await reconcile_sync_arrivals(
        db_session, CHECKING, arrivals, asked_from=day - timedelta(days=1)
    )
    await db_session.flush()
    assert reconciled.settled == {"p-kwd": "b-kwd"}
    assert receipt.transaction_id == "b-kwd"
    assert await _receipts(db_session) == [("b-kwd", 12340)]

    booked = await db_session.get(Transaction, "b-kwd")
    assert booked is not None
    booked.currency = "EUR"
    await db_session.flush()
    assert receipt.extracted_amount_minor == 1234, "the twin follows the row that stays"
    assert await _receipts(db_session) == [("b-kwd", 1234)]

    pending = await db_session.get(Transaction, "p-kwd")
    assert pending is not None
    pending.currency = "JPY"
    await db_session.flush()
    assert receipt.extracted_amount_minor == 1234, "and not the hidden row"
    assert await _receipts(db_session) == [("b-kwd", 1234)]


async def test_the_transfer_mark_takes_its_move_to_the_statement_row(db_session: AsyncSession) -> None:
    """A pending transfer to a hand-kept pot moved the pot (1000 -> 1500), and its booking took the
    move over. The statement's line names the reader but carries no IBAN, so the transfer pass never
    reads it as a transfer. Marked as its copy, the booking gave the move back and kept the mark
    on a hidden row: the pot fell to 1000 and the visible row counted 500 as spending. The statement
    row takes the mark and the move: 1500, and a later pass moves nothing again."""
    db_session.add(_pot("Vakantiegeld"))
    await db_session.commit()
    await _sync(db_session, _eb("p-pot", PENDING_DAY, "500.00", "M. Jansen", POT_IBAN, status="PDNG"))
    assert await _pot_balance(db_session) == pytest.approx(1500.0, abs=MONEY_EPSILON)
    db_session.add(_statement_row("imp_1980_pot", -500.0, "M. Jansen"))
    await db_session.commit()

    await _sync(db_session, _eb("b-pot", BOOKED_DAY, "500.00", "M. Jansen", POT_IBAN))

    rows = await _rows(db_session)
    assert rows["b-pot"].duplicate_of_id == "imp_1980_pot"
    visible = rows["imp_1980_pot"]
    assert visible.is_internal_transfer, "the mark is on the visible row"
    assert visible.moved_manual_account_id == POT, "and the move with it"
    assert rows["b-pot"].moved_manual_account_id is None
    assert await _pot_balance(db_session) == pytest.approx(1500.0, abs=MONEY_EPSILON)
    await match_internal_transfers(db_session)
    await db_session.commit()
    assert await _pot_balance(db_session) == pytest.approx(1500.0, abs=MONEY_EPSILON)


async def test_a_typed_row_takes_the_mark_and_never_the_move(db_session: AsyncSession) -> None:
    """The row that stays may be one the reader typed (an account linked to a hand-kept one keeps
    its typed rows, and the sync compares with them). It takes the mark like any other row, but a
    typed row moves no other balance (#1388): the reader stated both figures. So the booking gives
    the move back, as before, and the typed row carries none."""
    db_session.add(_pot("Vakantiegeld"))
    await db_session.commit()
    await _sync(db_session, _eb("p-pot", PENDING_DAY, "500.00", "M. Jansen", POT_IBAN, status="PDNG"))
    db_session.add(_statement_row("manual_1980", -500.0, "M. Jansen"))
    await db_session.commit()

    await _sync(db_session, _eb("b-pot", BOOKED_DAY, "500.00", "M. Jansen", POT_IBAN))

    rows = await _rows(db_session)
    assert rows["b-pot"].duplicate_of_id == "manual_1980"
    typed = rows["manual_1980"]
    assert typed.is_internal_transfer, "the mark is on the visible row"
    assert typed.moved_manual_account_id is None, "a typed row carries no move"
    assert rows["b-pot"].moved_manual_account_id == POT, "the hidden booking keeps what it gave back"
    assert await _pot_balance(db_session) == pytest.approx(1000.0, abs=MONEY_EPSILON)


async def test_a_statement_row_the_pass_reads_as_a_transfer_moves_the_pot_once(
    db_session: AsyncSession,
) -> None:
    """The same, with a statement line the pass does read as a transfer (it names the pot's IBAN),
    imported after the last pass. The mark goes over and the move with it, and the pass, which
    reads a marked row no more, moves nothing for it: one payment, one move (#1566)."""
    db_session.add(_pot("Spaarpot"))
    await db_session.commit()
    await _sync(db_session, _eb("p-pot", PENDING_DAY, "500.00", "Spaarpot", POT_IBAN, status="PDNG"))
    db_session.add(_statement_row("imp_1980_pot", -500.0, "Spaarpot", POT_IBAN))
    await db_session.commit()

    await _sync(db_session, _eb("b-pot", BOOKED_DAY, "500.00", "Spaarpot", POT_IBAN))

    rows = await _rows(db_session)
    assert rows["b-pot"].duplicate_of_id == "imp_1980_pot"
    assert rows["imp_1980_pot"].moved_manual_account_id == POT
    assert await _pot_balance(db_session) == pytest.approx(1500.0, abs=MONEY_EPSILON)
    await match_internal_transfers(db_session)
    await db_session.commit()
    assert await _pot_balance(db_session) == pytest.approx(1500.0, abs=MONEY_EPSILON)
