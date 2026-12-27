"""A receipt links itself to money going out, in the currency it shows (#1577).

WHAT THIS PINS. The automatic match compared the receipt's figure with every row's figure without
the sign and without the currency: a receipt for USD 12.34 linked itself to a EUR row of -12.34,
and a refund of the same figure stood as good a candidate as the payment it refunded, so the two
together left the receipt unmatched.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.models.transaction_attachment import AttachmentOcrStatus, TransactionAttachment
from app.services import receipt_ocr
from app.services.receipt_parser import detect_currency, parse_receipt_text
from tests.test_receipt_ocr_failures import _SessionContext

ACCOUNT = "acc_1577_receipts"
DOLLARS = "COFFEE CORNER\n2026-05-12\nTOTAL $12.34"
EUROS = "COFFEE CORNER\n2026-05-12\nTOTAAL € 12,34"


async def _ledger(db: AsyncSession, *rows: tuple[str, float, str]) -> None:
    """Rows booked on the receipt's day: (id, signed amount, currency)."""
    db.add(
        Account(
            id=ACCOUNT, iban="NL00TEST0001577002", name="Betaal", balance=0.0, currency="EUR", is_active=True,
            is_manual=True, manual_account_kind="checking",
        )
    )
    await db.commit()
    for txn_id, amount, currency in rows:
        db.add(
            Transaction(
                id=txn_id, account_id=ACCOUNT, booking_date=date(2026, 5, 12), amount=amount,
                currency=currency, counterparty_name="Coffee Corner", description="Coffee Corner",
                is_internal_transfer=False, is_manual_override=False,
            )
        )
    await db.commit()


async def _read(
    db: AsyncSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, text: str
) -> TransactionAttachment:
    """One receipt through the OCR task, its text the test's own."""
    path = tmp_path / name
    path.write_bytes(b"fake-image-content")
    attachment = TransactionAttachment(
        filename=name,
        storage_path=str(path),
        content_type="image/png",
        file_size=path.stat().st_size,
        ocr_status=AttachmentOcrStatus.processing,
    )
    db.add(attachment)
    await db.commit()
    monkeypatch.setattr(receipt_ocr, "AsyncSessionLocal", lambda: _SessionContext(db))
    monkeypatch.setattr(receipt_ocr, "_missing_runtime_binaries", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(
        receipt_ocr, "_extract_text_candidates_blocking", lambda *_args, **_kwargs: [text]
    )
    await receipt_ocr.process_attachment_ocr(attachment.id)
    await db.refresh(attachment)
    return attachment


async def test_a_receipt_in_dollars_is_not_linked_to_a_euro_row_of_the_same_figure(
    db_session: AsyncSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _ledger(db_session, ("t-eur", -12.34, "EUR"))
    receipt = await _read(db_session, tmp_path, monkeypatch, "dollars.png", DOLLARS)
    assert (receipt.ocr_status, receipt.transaction_id) == (AttachmentOcrStatus.unmatched, None)


async def test_each_receipt_finds_the_row_in_its_own_currency(
    db_session: AsyncSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _ledger(db_session, ("t-eur", -12.34, "EUR"), ("t-usd", -12.34, "USD"))
    dollars = await _read(db_session, tmp_path, monkeypatch, "dollars.png", DOLLARS)
    euros = await _read(db_session, tmp_path, monkeypatch, "euros.png", EUROS)
    assert (dollars.transaction_id, euros.transaction_id) == ("t-usd", "t-eur")


async def test_a_receipt_pays_so_a_credit_of_the_same_figure_is_not_its_row(
    db_session: AsyncSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _ledger(db_session, ("t-refund", 12.34, "EUR"), ("t-paid", -12.34, "EUR"))
    receipt = await _read(db_session, tmp_path, monkeypatch, "euros.png", EUROS)
    assert receipt.transaction_id == "t-paid"


def test_the_parser_reads_the_one_currency_a_receipt_shows() -> None:
    assert parse_receipt_text(DOLLARS).currency == "USD"
    assert parse_receipt_text(EUROS).currency == "EUR"
    assert parse_receipt_text("Totaal EUR 12,34").currency == "EUR"
    assert parse_receipt_text("Totaal 12,34").currency is None, "a receipt that does not say"
    assert detect_currency("EUR 11,02 = USD 12,34") is None, "two currencies: neither is assumed"
