"""Full reset + reload deletes only what the bank sends again, after a copy of the database (#1706).

It deleted every row of the account that was not a manual override, with no bound on date or
source: an imported statement older than the bank's window never came back, with its notes, tags
and receipts, the receipt files of the deleted rows stayed on disk with nothing pointing at them,
and nothing was copied first.
"""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.enable_banking_session import EnableBankingSession, EnableBankingSessionAccount
from app.models.transaction import Transaction
from app.models.transaction_attachment import TransactionAttachment
from app.services import sync_service

TODAY = today_local()
OLD = TODAY - timedelta(days=200)  # before the reload's window
FROM = TODAY - timedelta(days=30)  # the reload's start date
IN_1 = TODAY - timedelta(days=20)
IN_2 = TODAY - timedelta(days=10)
IBAN = "NL91ABNA0417164300"


def _eb(ref: str, day: date, amount: str) -> dict:
    """One payment out as Enable Banking sends it."""
    return {
        "entry_reference": ref,
        "status": "BOOK",
        "booking_date": day.isoformat(),
        "value_date": day.isoformat(),
        "transaction_amount": {"amount": amount, "currency": "EUR"},
        "credit_debit_indicator": "DBIT",
        "creditor": {"name": f"Shop {ref}"},
        "remittance_information": [f"Shop {ref}"],
    }


async def _force(db: AsyncSession, page: list[dict], *, clear: bool, cut_at_the_cap: bool = False) -> None:
    client = AsyncMock()
    client.get_balances.return_value = []

    async def get_transactions(uid: str, date_from: date, date_to: date, on_truncation=None) -> list[dict]:
        if cut_at_the_cap and on_truncation is not None:
            on_truncation("the provider page cap", None)
        return page

    client.get_transactions = get_transactions
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=None)
    sync_service._is_syncing = False
    with patch("app.services.sync_service.EnableBankingClient", return_value=client):
        await sync_service.force_sync_account(
            db, session_id="s-1706", account_uid="uid-1706", from_date=FROM, clear=clear
        )


def _receipt(tmp_path: Path, txn_id: str) -> tuple[TransactionAttachment, Path]:
    file = tmp_path / f"{txn_id}.pdf"
    file.write_bytes(b"%PDF-1.4 receipt")
    return (
        TransactionAttachment(
            transaction_id=txn_id, filename=file.name, storage_path=str(file),
            content_type="application/pdf", file_size=file.stat().st_size,
        ),
        file,
    )


async def _ledger(db: AsyncSession, tmp_path: Path) -> dict[str, Path]:
    """The bank's rows from a first reload, and beside them an imported statement row before the
    window (with a note, tags and a receipt), an imported row inside it, and a manual override."""
    db.add(Account(id="acc-1706", iban=IBAN, name="Checking", balance=0.0, currency="EUR",
                   is_manual=False))
    db.add(EnableBankingSession(session_id="s-1706", authorized=True, closed=False))
    db.add(EnableBankingSessionAccount(session_id="s-1706", uid="uid-1706", account_id="acc-1706",
                                       iban=IBAN))
    await db.commit()
    await _force(db, [_eb("bank-old", OLD, "5.00"), _eb("bank-in", IN_1, "20.00"),
                      _eb("bank-in-2", IN_2, "30.00")], clear=False)
    db.add_all([
        Transaction(id="imp-old", account_id="acc-1706", booking_date=OLD, amount=-7.5,
                    currency="EUR", description="Statement line", source_line_hash="h" * 64,
                    notes="kept", tags=["holiday"]),
        Transaction(id="imp-in", account_id="acc-1706", booking_date=IN_1, amount=-3.0,
                    currency="EUR", description="Statement line in the window",
                    source_line_hash="i" * 64),
        Transaction(id="override", account_id="acc-1706", booking_date=IN_2, amount=-1.0,
                    currency="EUR", description="Filed by hand", is_manual_override=True),
    ])
    old_receipt, old_file = _receipt(tmp_path, "imp-old")
    in_receipt, in_file = _receipt(tmp_path, "bank-in")
    db.add_all([old_receipt, in_receipt])
    await db.commit()
    return {"imp-old": old_file, "bank-in": in_file}


async def test_a_reset_deletes_only_the_bank_rows_it_fetches_again(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    files = await _ledger(db_session, tmp_path)
    copies: list[str] = []

    def _copy(tag: str, database_url: str | None = None) -> Path:
        copies.append(tag)
        return tmp_path / "copy.bak"

    with patch("app.services.sync_service.copy_database_aside", side_effect=_copy):
        await _force(db_session, [_eb("bank-in", IN_1, "20.00"), _eb("bank-in-2", IN_2, "30.00")],
                     clear=True)

    db_session.expire_all()
    rows = {t.id: t for t in (await db_session.execute(
        select(Transaction).where(Transaction.account_id == "acc-1706"))).scalars()}
    assert copies == ["pre-account-reset"], "one copy of the database, before the delete"
    # Before the window, and imported: all still there, note, tags and receipt with them.
    assert {"imp-old", "bank-old", "imp-in", "override"} <= rows.keys()
    assert rows["imp-old"].notes == "kept" and rows["imp-old"].tags == ["holiday"]
    assert files["imp-old"].exists()
    # Inside the window, from the bank: deleted and delivered again.
    assert {"bank-in", "bank-in-2"} <= rows.keys()
    assert rows["bank-in"].amount == pytest.approx(-20.0)
    # The deleted row's receipt is gone from disk, and no receipt row is left without its file.
    assert not files["bank-in"].exists()
    receipts = (await db_session.execute(select(TransactionAttachment))).scalars().all()
    assert [r.transaction_id for r in receipts] == ["imp-old"]
    assert all(Path(r.storage_path).exists() for r in receipts)


async def test_no_copy_of_the_database_means_nothing_is_deleted(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    files = await _ledger(db_session, tmp_path)
    with (
        patch("app.services.sync_service.copy_database_aside", return_value=None),
        pytest.raises(RuntimeError, match="could not be backed up"),
    ):
        await _force(db_session, [], clear=True)

    await db_session.rollback()
    ids = set((await db_session.execute(
        select(Transaction.id).where(Transaction.account_id == "acc-1706"))).scalars())
    assert ids == {"imp-old", "bank-old", "bank-in", "bank-in-2", "imp-in", "override"}
    assert files["bank-in"].exists()


def _copies(tmp_path: Path) -> tuple[list[str], object]:
    copies: list[str] = []

    def _copy(tag: str, database_url: str | None = None) -> Path:
        copies.append(tag)
        return tmp_path / "copy.bak"

    return copies, patch("app.services.sync_service.copy_database_aside", side_effect=_copy)


async def test_a_reset_cut_at_the_page_cap_keeps_what_the_pages_did_not_reach(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    """The bank lists newest first, and the client stops at 50 pages: the older rows of the window
    were deleted and not sent again (#1776). The delete now starts the day after the oldest day the
    pages reached; that day itself may go on past the last page read."""
    files = await _ledger(db_session, tmp_path)
    copies, copying = _copies(tmp_path)
    with copying:
        await _force(db_session, [_eb("bank-in-2", IN_2, "30.00")], clear=True, cut_at_the_cap=True)

    db_session.expire_all()
    rows = {t.id: t for t in (await db_session.execute(
        select(Transaction).where(Transaction.account_id == "acc-1706"))).scalars()}
    assert copies == ["pre-account-reset"]
    assert {"bank-in", "bank-in-2"} <= rows.keys(), "a row the pages did not reach was deleted"
    assert files["bank-in"].exists(), "and its receipt with it"
    note = sync_service.get_sync_status().account_errors.get("acc-1706", "")
    assert note.startswith("transactions_missing:") and "page cap" in note, note


async def test_a_reset_keeps_a_row_the_bank_sends_again_unreadably(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    """A row the bank sends back without a readable amount is not written (#1776), so a reset that
    deleted it first lost it. It is kept now, with its receipt, and the note counts it."""
    files = await _ledger(db_session, tmp_path)
    unreadable = _eb("bank-in", IN_1, "20.00")
    unreadable["transaction_amount"]["amount"] = None
    _copies_made, copying = _copies(tmp_path)
    with copying:
        await _force(db_session, [unreadable, _eb("bank-in-2", IN_2, "30.00")], clear=True)

    db_session.expire_all()
    rows = {t.id: t for t in (await db_session.execute(
        select(Transaction).where(Transaction.account_id == "acc-1706"))).scalars()}
    assert "bank-in" in set(rows), "a row the bank sent unreadably was deleted and not written again"
    assert rows["bank-in"].amount == pytest.approx(-20.0)
    assert files["bank-in"].exists()
    note = sync_service.get_sync_status().account_errors.get("acc-1706", "")
    assert note.startswith("transactions_missing:") and "1 transaction" in note, note


async def test_a_reset_keeps_a_row_the_bank_sends_again_without_a_date(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    """A row the bank sends back with no date it can be filed on is not written (#1776), so a reset
    that deleted it first lost it, as with an unreadable amount. It is kept, and the note counts it."""
    files = await _ledger(db_session, tmp_path)
    undated = _eb("bank-in", IN_1, "20.00")
    for key in ("booking_date", "value_date"):
        del undated[key]
    _copies_made, copying = _copies(tmp_path)
    with copying:
        await _force(db_session, [undated, _eb("bank-in-2", IN_2, "30.00")], clear=True)

    db_session.expire_all()
    rows = {t.id: t for t in (await db_session.execute(
        select(Transaction).where(Transaction.account_id == "acc-1706"))).scalars()}
    assert "bank-in" in set(rows), "a row the bank sent without a date was deleted and not written again"
    assert rows["bank-in"].booking_date == IN_1
    assert files["bank-in"].exists()
    note = sync_service.get_sync_status().account_errors.get("acc-1706", "")
    assert note.startswith("transactions_missing:") and "1 transaction" in note, note


async def test_a_reset_deletes_nothing_when_the_bank_sends_a_row_again_without_an_id(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    """#2101: a row the bank sends back without an id is not written (#1972), and which stored row
    it is cannot be told, so the reset deleted the stored copy and lost it. Nothing is deleted now,
    so no copy is taken, and the note says why."""
    files = await _ledger(db_session, tmp_path)
    without_id = _eb("bank-in", IN_1, "20.00")
    del without_id["entry_reference"]
    copies, copying = _copies(tmp_path)
    with copying:
        await _force(db_session, [without_id, _eb("bank-in-2", IN_2, "30.00")], clear=True)

    db_session.expire_all()
    rows = {t.id for t in (await db_session.execute(
        select(Transaction).where(Transaction.account_id == "acc-1706"))).scalars()}
    assert {"bank-in", "bank-in-2"} <= rows, "a row the bank sent back without an id was deleted"
    assert files["bank-in"].exists()
    assert copies == []
    note = sync_service.get_sync_status().account_errors.get("acc-1706", "")
    assert note.startswith("transactions_missing:") and "without an id" in note, note
    assert "deleted nothing" in note, note
