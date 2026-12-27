"""An upload is known by its first bytes, not by its name or the type it was sent with (#2030).

ASVS V5.2.2, built on the owner's decision of 4 October 2026. Every upload route took a file on the
type the browser sent or on its name. A web page saved as `statement.pdf` (what a bank's portal
hands over once its session has run out) went to the PDF reader and OCR because of its name, and a
receipt was stored and served back with whatever type it came with.

THE ISSUE'S LINE, per upload route: a web page named `.pdf` is refused with 415 and a sentence; a
real PDF, a real image and a real statement go through, each where the route takes it. The routes:
the two receipt uploads (the inbox and a transaction's panel), the statement import's check, commit
and task, the two routes that key old imports from their file, the one-step import and its preview,
and the pension overview (UPO). The certificate and the backup restore already read their file as a
key and as a database, and are not here.

HOW EACH FAILS WITHOUT THE CHANGE (measured on the base, 02c54e773): the web page is stored as a
receipt (201), read as a statement through the PDF reader (200), previewed as a CSV (200) and
refused by the pension import as a CSV without its columns (422), and a JPEG sent as a PNG is stored
as a PNG. The real files went through before and still do; those cases hold the refusal to what it
must refuse.
"""

from __future__ import annotations

import asyncio
import io
import json
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest
from httpx import AsyncClient
from PIL import Image
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import attachments as attachments_endpoint
from app.models.investment import Investment
from app.models.transaction import Transaction
from app.models.transaction_attachment import TransactionAttachment
from app.services import import_task, receipt_ocr, task_queue
from app.services.statement_text import decode_statement
from scripts import _repair_backup
from tests.test_import_format_contract import _MINIMAL_CAMT053, _MINIMAL_MT940
from tests.test_ofx_statement_through_the_dialog import OFX1_BANK
from tests.test_stamp_source_line_hashes import STATEMENT, _ledger_from_before_the_key
from tests.test_transactions_import import _seed_account_with_iban

pytestmark = pytest.mark.asyncio

_PDF_READER = "app.services.bank_statement_import.extract_text_from_document_bytes"

# What a portal sends once its session has run out, saved under the name the link promised.
WEB_PAGE = (
    b"<!DOCTYPE html>\n<html lang=\"nl\"><head><title>Session expired</title></head>\n"
    b"<body><script>location.href = '/login';</script><p>Please sign in again.</p></body></html>\n"
)
# A whole PDF of one empty page: header, catalogue, page tree, page, cross-reference table, trailer.
REAL_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj <</Type /Catalog /Pages 2 0 R>> endobj\n"
    b"2 0 obj <</Type /Pages /Kids [3 0 R] /Count 1>> endobj\n"
    b"3 0 obj <</Type /Page /Parent 2 0 R /MediaBox [0 0 595 842]>> endobj\n"
    b"xref\n0 4\n0000000000 65535 f \n0000000009 00000 n \n0000000056 00000 n \n0000000111 00000 n \n"
    b"trailer <</Size 4 /Root 1 0 R>>\nstartxref\n180\n%%EOF\n"
)
# A PDF made by a web page's script often starts with the line break the script printed first;
# poppler reads one whose header stands within the first 1024 bytes, and so does the check.
PDF_AFTER_A_LINE_BREAK = b"\r\n" + REAL_PDF
PDF_PAST_THE_WINDOW = b" " * 1024 + REAL_PDF
# The first box of a photo from an iPhone, as it opens every HEIC file: `ftyp`, the major brand
# `heic`, then the compatible brands. No library here writes HEIC, and the first bytes are what the
# route reads.
HEIC = b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic" + b"\x00\x00\x00\x08free" + b"\x00" * 32
UPO_CSV = b"datum,opgebouwd_kapitaal,verwachte_uitkering_per_maand\n2025-01-01,45000.00,\n"


def _image(fmt: str) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (8, 8), (200, 30, 30)).save(out, format=fmt)
    return out.getvalue()


@pytest.fixture
def pdf_reader(monkeypatch: pytest.MonkeyPatch) -> list[bytes]:
    """The statement import's reader with `pdftotext` and OCR stood in for: what it takes for a PDF
    (by its type, its name or its bytes, as the real one decides) reads as the ABN AMRO statement
    and is recorded; anything else is decoded as text, as the real one does."""
    handed: list[bytes] = []

    def read(content: bytes, content_type: str | None = None, filename: str | None = None) -> str:
        if not receipt_ocr._looks_like_pdf(content, content_type, filename):
            return decode_statement(content)
        handed.append(content)
        return STATEMENT

    monkeypatch.setattr(_PDF_READER, read)
    return handed


@pytest.fixture
def no_ocr(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _skip(_attachment_id: int) -> None:
        return None

    monkeypatch.setattr(attachments_endpoint, "process_attachment_ocr", _skip)


@pytest.fixture
def no_task_left() -> Iterator[None]:
    task_queue.reset_for_tests()
    yield
    task_queue.reset_for_tests()


@pytest.fixture
def backup_here(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    copy = tmp_path / "copy.db"
    monkeypatch.setattr(_repair_backup, "take_repair_backup", lambda _url, _tag: copy)
    return copy


def _refused(response, *words: str) -> None:  # noqa: ANN001 — an httpx response
    assert response.status_code == 415, response.text
    detail = response.json()["detail"]
    sentence = detail["message"] if isinstance(detail, dict) else detail
    assert sentence.endswith("."), sentence
    for word in words:
        assert word in sentence, sentence


# ── The two receipt uploads ──────────────────────────────────────────────────────────────────


@pytest.fixture
async def receipt_route(request: pytest.FixtureRequest, db_session: AsyncSession) -> str:
    if request.param == "inbox":
        return "/api/v1/transactions/attachments"
    await _seed_account_with_iban(db_session, account_id="acc_2030_rcpt", iban="NL02ABNA0000020300")
    db_session.add(
        Transaction(
            id="txn_2030", account_id="acc_2030_rcpt", amount=-12.5, currency="EUR",
            booking_date=date(2026, 10, 1), description="Bakery",
        )
    )
    await db_session.commit()
    return "/api/v1/transactions/txn_2030/attachments"


_RECEIPT_ROUTES = pytest.mark.parametrize("receipt_route", ["inbox", "transaction"], indirect=True)


async def _receipts(db: AsyncSession) -> list[TransactionAttachment]:
    return list((await db.execute(select(TransactionAttachment))).scalars().all())


@_RECEIPT_ROUTES
@pytest.mark.parametrize(
    ("name", "raw", "sent_as"),
    [
        pytest.param("bon.pdf", WEB_PAGE, "application/pdf", id="web-page-named-pdf"),
        pytest.param("bon.png", WEB_PAGE, "image/png", id="web-page-sent-as-png"),
        pytest.param("bon.pdf", _image("PNG"), "application/pdf", id="png-named-pdf"),
        pytest.param("bon.jpg", b"", "image/jpeg", id="empty"),
    ],
)
async def test_a_receipt_that_is_not_what_it_says_is_refused_and_not_stored(
    client: AsyncClient, db_session: AsyncSession, no_ocr: None, receipt_route: str,
    name: str, raw: bytes, sent_as: str,
) -> None:
    # The folder is shared with every test before this one in the process: what counts is that
    # this upload left nothing in it, not that it is empty.
    before = _files_in(attachments_endpoint.ATTACHMENTS_DIR)
    response = await client.post(receipt_route, files={"file": (name, raw, sent_as)})

    _refused(response)
    assert await _receipts(db_session) == []
    assert _files_in(attachments_endpoint.ATTACHMENTS_DIR) == before


@_RECEIPT_ROUTES
@pytest.mark.parametrize(
    ("name", "raw", "sent_as", "stored_as"),
    [
        pytest.param("bon.pdf", REAL_PDF, "application/pdf", "application/pdf", id="pdf"),
        pytest.param(
            "bon.pdf", PDF_AFTER_A_LINE_BREAK, "application/pdf", "application/pdf", id="pdf-after-a-line-break"
        ),
        pytest.param("bon.png", _image("PNG"), "image/png", "image/png", id="png"),
        pytest.param("bon.jpg", _image("JPEG"), "image/jpeg", "image/jpeg", id="jpeg"),
        pytest.param("bon.webp", _image("WEBP"), "image/webp", "image/webp", id="webp"),
        pytest.param("IMG_0001.heic", HEIC, "image/heic", "image/heic", id="heic"),
        # The row keeps the type the bytes prove, which the download is served with.
        pytest.param("bon.png", _image("JPEG"), "image/png", "image/jpeg", id="jpeg-sent-as-png"),
    ],
)
async def test_a_real_receipt_goes_through_with_the_type_its_bytes_prove(
    client: AsyncClient, db_session: AsyncSession, no_ocr: None, receipt_route: str,
    name: str, raw: bytes, sent_as: str, stored_as: str,
) -> None:
    response = await client.post(receipt_route, files={"file": (name, raw, sent_as)})

    assert response.status_code == 201, response.text
    assert response.json()["content_type"] == stored_as
    [row] = await _receipts(db_session)
    download = await client.get(f"/api/v1/transactions/attachments/{row.id}/file")
    assert download.content == raw
    assert download.headers["content-type"].startswith(stored_as)


# ── The statement routes, which read a PDF or a statement's text ─────────────────────────────

_STATEMENTS = [
    pytest.param("afschrift.pdf", REAL_PDF, "application/pdf", id="pdf"),
    pytest.param("afschrift.pdf", PDF_AFTER_A_LINE_BREAK, "application/pdf", id="pdf-after-a-line-break"),
    pytest.param("statement.xml", _MINIMAL_CAMT053, "text/xml", id="camt053"),
    pytest.param("statement.sta", _MINIMAL_MT940, "text/plain", id="mt940"),
    pytest.param("statement.ofx", OFX1_BANK.encode(), "application/x-ofx", id="ofx"),
    pytest.param("afschrift.txt", STATEMENT.encode(), "text/plain", id="statement-text"),
    pytest.param(
        "export.csv", b"Datum;Omschrijving;Bedrag\n15-09-2026;Bakker;-4,20\n", "text/csv", id="csv"
    ),
]
_NOT_STATEMENTS = [
    pytest.param("afschrift.pdf", WEB_PAGE, "application/pdf", ("PDF",), id="web-page-named-pdf"),
    pytest.param("afschrift.pdf", STATEMENT.encode(), "text/plain", ("PDF",), id="text-named-pdf"),
    pytest.param("afschrift.pdf", PDF_PAST_THE_WINDOW, "application/pdf", ("PDF",), id="pdf-header-too-late"),
    pytest.param("export.csv", WEB_PAGE, "text/csv", ("web page",), id="web-page-named-csv"),
    pytest.param("export.csv", _image("PNG"), "text/csv", ("PDF", "text"), id="image-named-csv"),
]


async def _check(client: AsyncClient, name: str, raw: bytes, sent_as: str, account: str | None = None):
    data = {"target_account_id": account} if account else {}
    return await client.post(
        "/api/v1/transactions/import/bank/preflight", files={"file": (name, raw, sent_as)}, data=data
    )


@pytest.mark.parametrize(("name", "raw", "sent_as", "words"), _NOT_STATEMENTS)
async def test_the_check_refuses_what_is_no_statement_before_the_pdf_reader_sees_it(
    client: AsyncClient, pdf_reader: list[bytes], name: str, raw: bytes, sent_as: str,
    words: tuple[str, ...],
) -> None:
    _refused(await _check(client, name, raw, sent_as), *words)
    assert pdf_reader == []


@pytest.mark.parametrize(("name", "raw", "sent_as"), _STATEMENTS)
async def test_the_check_reads_a_real_statement(
    client: AsyncClient, pdf_reader: list[bytes], name: str, raw: bytes, sent_as: str
) -> None:
    response = await _check(client, name, raw, sent_as)

    assert response.status_code == 200, response.text
    assert response.json()["total_rows"] >= 1


async def _commit(client: AsyncClient, name: str, raw: bytes, sent_as: str, account: str):
    return await client.post(
        "/api/v1/transactions/import/bank/commit",
        data={"target_account_id": account, "selected_tokens_json": "[]"},
        files={"file": (name, raw, sent_as)},
    )


@pytest.mark.parametrize(("name", "raw", "sent_as", "words"), _NOT_STATEMENTS)
async def test_the_commit_refuses_what_is_no_statement(
    client: AsyncClient, db_session: AsyncSession, pdf_reader: list[bytes],
    name: str, raw: bytes, sent_as: str, words: tuple[str, ...],
) -> None:
    await _seed_account_with_iban(db_session, account_id="acc_2030", iban="NL01BANK0123456789")

    _refused(await _commit(client, name, raw, sent_as, "acc_2030"), *words)
    assert pdf_reader == []


@pytest.mark.parametrize(("name", "raw", "sent_as"), _STATEMENTS)
async def test_the_commit_reads_a_real_statement(
    client: AsyncClient, db_session: AsyncSession, pdf_reader: list[bytes],
    name: str, raw: bytes, sent_as: str,
) -> None:
    await _seed_account_with_iban(db_session, account_id="acc_2030", iban="NL01BANK0123456789")

    response = await _commit(client, name, raw, sent_as, "acc_2030")

    assert response.status_code == 200, response.text


def _files_in(root: Path) -> set[Path]:
    return {p for p in root.rglob("*") if p.is_file()} if root.exists() else set()


async def _start(client: AsyncClient, files: list[tuple[str, bytes, str]]):
    plan = [{"target_account_id": "acc_2030", "selected_tokens": []} for _ in files]
    return await client.post(
        "/api/v1/transactions/import/bank/start",
        files=[("files", item) for item in files],
        data={"plan_json": json.dumps(plan)},
    )


@pytest.mark.parametrize(("name", "raw", "sent_as", "words"), _NOT_STATEMENTS)
async def test_the_task_refuses_a_batch_with_one_file_that_is_no_statement(
    client: AsyncClient, db_session: AsyncSession, no_task_left: None, pdf_reader: list[bytes],
    name: str, raw: bytes, sent_as: str, words: tuple[str, ...],
) -> None:
    await _seed_account_with_iban(db_session, account_id="acc_2030", iban="NL01BANK0123456789")
    before = _files_in(import_task.UPLOAD_ROOT)

    response = await _start(client, [("statement.xml", _MINIMAL_CAMT053, "text/xml"), (name, raw, sent_as)])

    _refused(response, *words)
    assert _files_in(import_task.UPLOAD_ROOT) == before
    assert task_queue.current("import") is None


async def test_the_task_takes_a_real_pdf_and_a_real_statement(
    client: AsyncClient, db_session: AsyncSession, own_session: None, no_task_left: None,
    pdf_reader: list[bytes],
) -> None:
    await _seed_account_with_iban(db_session, account_id="acc_2030", iban="NL01BANK0123456789")

    response = await _start(
        client, [("afschrift.pdf", REAL_PDF, "application/pdf"), ("statement.xml", _MINIMAL_CAMT053, "text/xml")]
    )

    assert response.status_code == 202, response.text
    for _ in range(500):
        task = task_queue.current("import")
        if task is not None and task.status != "running":
            break
        await asyncio.sleep(0.01)
    assert task is not None and task.status == "done", task and task.error
    assert pdf_reader == [REAL_PDF]  # the PDF went to the PDF reader, the CAMT.053 did not


# ── Keying old imports from their file (the duplicates screen) ───────────────────────────────


@pytest.mark.parametrize("route", ["plan", "write"])
@pytest.mark.parametrize(("name", "raw", "sent_as", "words"), _NOT_STATEMENTS)
async def test_keying_old_imports_refuses_what_is_no_statement(
    client: AsyncClient, db_session: AsyncSession, pdf_reader: list[bytes], backup_here: Path,
    route: str, name: str, raw: bytes, sent_as: str, words: tuple[str, ...],
) -> None:
    account = await _ledger_from_before_the_key(db_session)
    path = "/api/v1/transactions/import/keys" + ("/plan" if route == "plan" else "")

    response = await client.post(path, files={"file": (name, raw, sent_as)}, data={"account_id": account.id})

    _refused(response, *words)
    assert pdf_reader == []


@pytest.mark.parametrize(
    ("name", "raw", "sent_as"),
    [
        pytest.param("afschrift.pdf", REAL_PDF, "application/pdf", id="pdf"),
        pytest.param("afschrift.txt", STATEMENT.encode(), "text/plain", id="statement-text"),
    ],
)
async def test_keying_old_imports_reads_a_real_statement(
    client: AsyncClient, db_session: AsyncSession, pdf_reader: list[bytes], backup_here: Path,
    name: str, raw: bytes, sent_as: str,
) -> None:
    account = await _ledger_from_before_the_key(db_session)
    upload = {"file": (name, raw, sent_as)}

    plan = await client.post("/api/v1/transactions/import/keys/plan", files=upload, data={"account_id": account.id})
    assert plan.status_code == 200, plan.text
    assert plan.json()["rows_to_key"] == 2
    written = await client.post("/api/v1/transactions/import/keys", files=upload, data={"account_id": account.id})
    assert written.status_code == 200, written.text
    assert written.json()["written"] == 2


# ── The routes that read text only: the one-step import, its preview, the pension overview ──

_NOT_TEXT = [
    pytest.param("statement.pdf", WEB_PAGE, "application/pdf", ("PDF",), id="web-page-named-pdf"),
    pytest.param("statement.csv", WEB_PAGE, "text/csv", ("web page",), id="web-page-named-csv"),
    pytest.param("statement.pdf", REAL_PDF, "application/pdf", ("text",), id="real-pdf"),
    pytest.param("statement.csv", _image("JPEG"), "text/csv", ("text",), id="image-named-csv"),
]


@pytest.mark.parametrize(("name", "raw", "sent_as", "words"), _NOT_TEXT)
async def test_the_preview_refuses_what_is_not_text(
    client: AsyncClient, name: str, raw: bytes, sent_as: str, words: tuple[str, ...]
) -> None:
    response = await client.post("/api/v1/transactions/import/preview", files={"file": (name, raw, sent_as)})

    _refused(response, *words)


@pytest.mark.parametrize(
    ("name", "raw", "sent_as", "fmt"),
    [
        pytest.param("statement.xml", _MINIMAL_CAMT053, "text/xml", "camt053", id="camt053"),
        pytest.param("statement.sta", _MINIMAL_MT940, "text/plain", "mt940", id="mt940"),
        pytest.param("statement.csv", b"date,amount\n2026-09-15,-4.20\n", "text/csv", "csv", id="csv"),
    ],
)
async def test_the_preview_reads_a_real_statement(
    client: AsyncClient, name: str, raw: bytes, sent_as: str, fmt: str
) -> None:
    response = await client.post("/api/v1/transactions/import/preview", files={"file": (name, raw, sent_as)})

    assert response.status_code == 200, response.text
    assert response.json()["format"] == fmt


async def _rows(db: AsyncSession, account_id: str) -> int:
    return int(
        await db.scalar(select(func.count()).select_from(Transaction).where(Transaction.account_id == account_id))
        or 0
    )


@pytest.mark.parametrize(("name", "raw", "sent_as", "words"), _NOT_TEXT)
async def test_the_one_step_import_refuses_what_is_not_text(
    client: AsyncClient, db_session: AsyncSession, name: str, raw: bytes, sent_as: str,
    words: tuple[str, ...],
) -> None:
    await _seed_account_with_iban(db_session, account_id="acc_2030", iban="NL01BANK0123456789")

    response = await client.post(
        "/api/v1/transactions/import", data={"account_id": "acc_2030"}, files={"file": (name, raw, sent_as)}
    )

    _refused(response, *words)
    assert await _rows(db_session, "acc_2030") == 0


async def test_the_one_step_import_reads_a_real_statement(client: AsyncClient, db_session: AsyncSession) -> None:
    await _seed_account_with_iban(db_session, account_id="acc_2030", iban="NL01BANK0123456789")

    response = await client.post(
        "/api/v1/transactions/import",
        data={"account_id": "acc_2030"},
        files={"file": ("statement.xml", _MINIMAL_CAMT053, "text/xml")},
    )

    assert response.status_code == 200, response.text
    assert await _rows(db_session, "acc_2030") == 1


@pytest.fixture
async def pension(db_session: AsyncSession) -> str:
    db_session.add(
        Investment(id="inv_2030", name="Pension", kind="pension", current_value=0.0, currency="EUR", is_active=True)
    )
    await db_session.commit()
    return "/api/v1/investments/inv_2030/upo-import"


@pytest.mark.parametrize(("name", "raw", "sent_as", "words"), _NOT_TEXT)
async def test_the_pension_import_refuses_what_is_not_text_under_its_unreadable_code(
    client: AsyncClient, pension: str, name: str, raw: bytes, sent_as: str, words: tuple[str, ...]
) -> None:
    response = await client.post(pension, files={"file": (name, raw, sent_as)})

    _refused(response, *words)
    # The page's own sentence for it: "the file could not be read as text. Export the statement as
    # a CSV file and try again."
    assert response.json()["detail"]["code"] == "upo.unreadable"


async def test_the_pension_import_reads_a_real_csv(client: AsyncClient, pension: str) -> None:
    response = await client.post(pension, files={"file": ("upo.csv", UPO_CSV, "text/csv")})

    assert response.status_code == 201, response.text
    assert len(response.json()) == 1
