"""Six statement and receipt files Balance read wrongly or refused (#2119).

WHAT WAS WRONG, one test block per item of the issue.
  1. A CAMT.053 entry dated by `ValDt/DtTm` alone was skipped for having no booking date: the
     reader fell back to the value day's `Dt`, never its `DtTm`.
  2. ING's structured MT940 names the counterparty by position, `/CNTP/<account>/<BIC>/<name>/`,
     and the reader read a name from `/NAME/` alone: every ING row came in without one.
  3. Joining the 65-column lines of an MT940 entry stripped every line, so a line the bank cut just
     before a space lost it: "J." and " JANSEN" became "J.JANSEN".
  4. A CSV saved as UTF-16 ("Unicode text", with its byte order mark) was refused as not text: the
     upload check saw its NUL bytes, and the reader decoded it as Windows-1252, NULs and all.
  5. A receipt was stored under the suffix of its name, whatever its bytes proved, and the OCR picks
     its PDF path by that suffix: an image whose name reads as `.pdf` went to the PDF reader and
     failed. An image NAMED `.pdf` is refused since #2030 (a file named a PDF must be one), which
     stays; what the issue asked beyond that, storing it, would undo that rule.
  6. A browser that knows no type for a file sends it as `application/octet-stream` (most do for
     HEIC, an iPhone's photo), and the receipt upload refused that type before the bytes were
     read, which prove it an image.
"""
from __future__ import annotations

import codecs
from datetime import date
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import attachments as attachments_endpoint
from app.models.account import Account
from app.models.transaction import Transaction
from app.models.transaction_attachment import TransactionAttachment
from app.services import receipt_ocr
from app.services import statement_formats as sf
from app.services.sepa_remittance import rejoin_wrapped
from app.services.statement_text import decode_statement
from tests.test_an_upload_is_known_by_its_first_bytes import HEIC, REAL_PDF, _image

pytestmark = pytest.mark.asyncio

ACCOUNT = "acc_2119"
ACCOUNT_IBAN = "NL01BANK0123456789"


async def _seed(db: AsyncSession) -> None:
    db.add(Account(id=ACCOUNT, name="Import Target", iban=ACCOUNT_IBAN, balance=0.0, currency="EUR", is_manual=True))
    await db.commit()


async def _preflight(client: AsyncClient, name: str, payload: bytes, sent_as: str = "text/plain"):
    return await client.post(
        "/api/v1/transactions/import/bank/preflight",
        files={"file": (name, payload, sent_as)},
        data={"target_account_id": ACCOUNT},
    )


# ── 1. A CAMT.053 entry dated by its value day's date and time ───────────────────────────────


def _camt(dates: str) -> str:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02">
  <BkToCstmrStmt>
    <Stmt>
      <Acct><Id><IBAN>{ACCOUNT_IBAN}</IBAN></Id></Acct>
      <Ntry>
        <Amt Ccy="EUR">12.34</Amt>
        <CdtDbtInd>DBIT</CdtDbtInd>
        {dates}
        <NtryDtls><TxDtls><RmtInf><Ustrd>Bakery</Ustrd></RmtInf></TxDtls></NtryDtls>
      </Ntry>
    </Stmt>
  </BkToCstmrStmt>
</Document>
"""


@pytest.mark.parametrize(
    ("dates", "booked"),
    [
        pytest.param("<ValDt><DtTm>2026-10-01T10:00:00</DtTm></ValDt>", date(2026, 10, 1), id="value-date-time-only"),
        pytest.param(
            "<ValDt><DtTm>2026-10-01T23:30:00+02:00</DtTm></ValDt>", date(2026, 10, 1), id="value-date-time-with-zone"
        ),
        # The booking day stays first, the value day's date before its date and time.
        pytest.param(
            "<BookgDt><DtTm>2026-09-30T08:00:00</DtTm></BookgDt><ValDt><DtTm>2026-10-01T10:00:00</DtTm></ValDt>",
            date(2026, 9, 30),
            id="booking-date-time-first",
        ),
        pytest.param(
            "<ValDt><Dt>2026-10-02</Dt><DtTm>2026-10-01T10:00:00</DtTm></ValDt>", date(2026, 10, 2), id="value-date-first"
        ),
    ],
)
async def test_a_camt053_entry_dated_by_its_value_date_and_time_is_read(dates: str, booked: date) -> None:
    parsed, errors = sf.parse_camt053(_camt(dates))

    assert errors == []
    [row] = parsed.transactions
    assert row.booking_date == booked
    assert row.amount == Decimal("-12.34")


async def test_a_camt053_entry_with_no_date_at_all_is_still_skipped() -> None:
    parsed, errors = sf.parse_camt053(_camt(""))

    assert parsed.transactions == []
    assert [e["message"] for e in errors] == ["No booking date found in entry"]


async def test_the_dialog_reads_a_camt053_entry_dated_by_its_value_date_and_time(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)
    payload = _camt("<ValDt><DtTm>2026-10-01T10:00:00</DtTm></ValDt>").encode()

    response = await _preflight(client, "statement.xml", payload, "text/xml")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["skipped_entries"] == []
    [row] = body["rows"]
    assert (row["booking_date"], row["amount"]) == ("2026-10-01", -12.34)


# ── 2. ING's structured MT940 names the counterparty by position behind /CNTP/ ──────────────


def _mt940(details: str) -> str:
    """One debit entry whose `:86:` is `details`, cut into lines of 65 as the file carries them."""
    lines = "\r\n".join(details[i : i + 65] for i in range(0, len(details), 65))
    return (
        ":20:STARTUMS\r\n"
        f":25:{ACCOUNT_IBAN}\r\n"
        ":28C:1/1\r\n"
        ":60F:C261001EUR1000,00\r\n"
        ":61:2610011001D12,34NTRFNONREF\r\n"
        f":86:{lines}\r\n"
        ":62F:C261001EUR987,66\r\n"
    )


@pytest.mark.parametrize(
    ("details", "name", "iban"),
    [
        pytest.param("/CNTP/NL12INGB0001234567/INGBNL2A/J JANSEN/AMSTERDAM/", "J JANSEN", "NL12INGB0001234567", id="ing"),
        # The name crosses the first line end, and the remittance follows the city.
        pytest.param(
            "/EREF/NOTPROVIDED//CNTP/NL20INGB0001234567/INGBNL2A/Stichting Voorbeeldfonds Nederland"
            "/AMSTERDAM//REMI/USTD//Gift december/",
            "Stichting Voorbeeldfonds Nederland",
            "NL20INGB0001234567",
            id="ing-name-across-the-line-end",
        ),
        # No city: the name is still the third subfield, never the next tag.
        pytest.param(
            "/CNTP/NL20INGB0001234567/INGBNL2A/Energiebedrijf Voorbeeld NV///REMI/USTD//Termijn/",
            "Energiebedrijf Voorbeeld NV",
            "NL20INGB0001234567",
            id="ing-no-city",
        ),
        # An empty name subfield names nobody: not the city, not the next tag.
        pytest.param(
            "/CNTP/NL20INGB0001234567/INGBNL2A//AMSTERDAM//REMI/USTD//Termijn/", None, "NL20INGB0001234567",
            id="ing-no-name",
        ),
        # The SEPA tag, where the file has one, stays the name.
        pytest.param(
            "/CNTP/NL20INGB0001234567/INGBNL2A/J JANSEN/AMSTERDAM//NAME/Jan Jansen/REMI/Huur/",
            "Jan Jansen",
            "NL20INGB0001234567",
            id="name-tag-first",
        ),
    ],
)
async def test_ings_structured_mt940_names_the_counterparty(details: str, name: str | None, iban: str) -> None:
    parsed, errors = sf.parse_mt940(_mt940(details))

    assert errors == []
    [row] = parsed.transactions
    assert (row.counterparty_name, row.counterparty_iban) == (name, iban)
    assert row.description_raw.replace("\n", "") == details


async def test_the_dialog_shows_the_name_ings_structured_mt940_gives(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)
    payload = _mt940("/CNTP/NL12INGB0001234567/INGBNL2A/J JANSEN/AMSTERDAM/").encode()

    response = await _preflight(client, "statement.sta", payload)

    assert response.status_code == 200, response.text
    [row] = response.json()["rows"]
    assert row["counterparty_name"] == "J JANSEN"


# ── 3. A line the bank cut just before a space keeps that space when the lines are joined ────


@pytest.mark.parametrize(
    ("remittance", "joined"),
    [
        pytest.param(["/NAME/J.", " JANSEN"], "/NAME/J. JANSEN", id="space-opens-the-line"),
        pytest.param(["/NAME/J.", "   "], "/NAME/J.", id="blank-line"),
        # A cut mid-word is still joined without one.
        pytest.param(
            ["Naam: J. Jansen via Rabo Beta", "alverzoek"], "Naam: J. Jansen via Rabo Betaalverzoek", id="mid-word"
        ),
        # The spaces around the separator of a joined text are the separator's, not the bank's.
        pytest.param(
            "Omschrijving: Streamco Monthly Su | bscription", "Omschrijving: Streamco Monthly Subscription",
            id="separator-padding",
        ),
        pytest.param("/NAME/J. |  JANSEN", "/NAME/J. JANSEN", id="separator-padding-and-a-space"),
        # A line opening with a label is a field of its own, however far it is indented.
        pytest.param(["Naam: J.", "  Omschrijving: Huur"], "Naam: J. | Omschrijving: Huur", id="label"),
    ],
)
async def test_joining_cut_lines_keeps_the_space_the_bank_wrote(remittance: list[str] | str, joined: str) -> None:
    assert rejoin_wrapped(remittance) == joined


async def test_an_mt940_name_cut_before_a_space_keeps_it() -> None:
    details = "/TRTP/SEPA OVERBOEKING/IBAN/NL20INGB0001234567/EREF/12345/NAME/J. JANSEN/REMI/Huur oktober"
    assert (details[:65][-2:], details[65]) == ("J.", " ")  # the file's first line ends at "J."

    parsed, errors = sf.parse_mt940(_mt940(details))

    assert errors == []
    [row] = parsed.transactions
    assert row.counterparty_name == "J. JANSEN"


# ── 2 and 3: a file imported before the name was read is still known ────────────────────────

#: Per MT940 entry above: the one-step id and the re-import key on the code before #2119, and the
#: name that code read. Both ids are made of the name and move with it; the key does not.
_MT940_BEFORE = {
    "/CNTP/NL12INGB0001234567/INGBNL2A/J JANSEN/AMSTERDAM/": (
        "imp_953dfbcd52d9f93e6ba96ff8", "72672f46735eb3828818fa2aeee300579c034a9780948a2d4690530b2e47621a", None
    ),
    "/TRTP/SEPA OVERBOEKING/IBAN/NL20INGB0001234567/EREF/12345/NAME/J. JANSEN/REMI/Huur oktober": (
        "imp_9953d83549c443abc0c66e7a", "d5c843682b297a57c0cdcacf15df308f587abf4be91a461404d3e9d3d613686a",
        "J.JANSEN",
    ),
}


@pytest.mark.parametrize("details", list(_MT940_BEFORE))
async def test_an_mt940_file_imported_before_is_recognised_on_both_routes(
    client: AsyncClient, db_session: AsyncSession, details: str
) -> None:
    row_id, key, name = _MT940_BEFORE[details]
    await _seed(db_session)
    db_session.add(
        Transaction(
            id=row_id, account_id=ACCOUNT, booking_date=date(2026, 10, 1), amount=-12.34, currency="EUR",
            counterparty_name=name, description=details, source_line_hash=key,
        )
    )
    await db_session.commit()
    payload = _mt940(details).encode()

    review = await _preflight(client, "statement.sta", payload)
    assert review.status_code == 200, review.text
    assert [row["already_imported"] for row in review.json()["rows"]] == [True]
    done = await client.post(
        "/api/v1/transactions/import", files={"file": ("statement.sta", payload, "text/plain")},
        data={"account_id": ACCOUNT},
    )
    assert done.status_code == 200, done.text
    assert (done.json()["imported"], done.json()["duplicates"]) == (0, 1)


# ── 4. A CSV saved as UTF-16 ──────────────────────────────────────────────────────────────────

CSV = "Datum;Naam;Omschrijving;Bedrag\n15-09-2026;Café Zürich;Koffie;-4,20\n"


def _utf16(text: str, order: str) -> bytes:
    """`text` as Excel's "Unicode text" saves it: UTF-16 behind its byte order mark."""
    bom = codecs.BOM_UTF16_LE if order == "le" else codecs.BOM_UTF16_BE
    return bom + text.encode(f"utf-16-{order}")


async def test_decode_statement_reads_utf16_behind_its_byte_order_mark() -> None:
    assert decode_statement("Datum;Naam\n".encode("utf-16")) == "Datum;Naam\n"
    assert decode_statement(_utf16(CSV, "le")) == CSV
    assert decode_statement(_utf16(CSV, "be")) == CSV


@pytest.mark.parametrize("order", ["le", "be"])
async def test_the_dialog_reads_a_utf16_csv(client: AsyncClient, db_session: AsyncSession, order: str) -> None:
    await _seed(db_session)

    response = await _preflight(client, "export.csv", _utf16(CSV, order), "text/csv")

    assert response.status_code == 200, response.text
    [row] = response.json()["rows"]
    assert (row["booking_date"], row["amount"], row["counterparty_name"]) == ("2026-09-15", -4.2, "Café Zürich")


async def test_the_one_step_import_reads_a_utf16_csv(client: AsyncClient, db_session: AsyncSession) -> None:
    await _seed(db_session)

    response = await client.post(
        "/api/v1/transactions/import",
        files={"file": ("export.csv", _utf16(CSV, "le"), "text/csv")},
        data={"account_id": ACCOUNT},
    )

    assert response.status_code == 200, response.text
    rows = (await db_session.execute(select(Transaction).where(Transaction.account_id == ACCOUNT))).scalars().all()
    assert [(r.booking_date, r.amount, r.counterparty_name) for r in rows] == [
        (date(2026, 9, 15), pytest.approx(-4.2), "Café Zürich")
    ]


@pytest.mark.parametrize(
    ("raw", "words"),
    [
        # A web page is one in any encoding.
        pytest.param(_utf16("<!DOCTYPE html><html><body>Please sign in again.</body></html>", "le"), "web page",
                     id="utf16-web-page"),
        # UTF-16 without its mark, or UTF-32, still reads as bytes with NULs in them.
        pytest.param(CSV.encode("utf-16-le"), "text", id="utf16-without-its-mark"),
        pytest.param(CSV.encode("utf-32"), "text", id="utf32"),
    ],
)
async def test_what_is_still_no_text_is_still_refused(
    client: AsyncClient, db_session: AsyncSession, raw: bytes, words: str
) -> None:
    await _seed(db_session)

    response = await _preflight(client, "export.csv", raw, "text/csv")

    assert response.status_code == 415, response.text
    assert words in response.json()["detail"]


# ── 5. A receipt is stored under the suffix of the type its bytes prove ───────────────────────

RECEIPTS = "/api/v1/transactions/attachments"


@pytest.fixture
def no_ocr(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _skip(_attachment_id: int) -> None:
        return None

    monkeypatch.setattr(attachments_endpoint, "process_attachment_ocr", _skip)


async def _stored(db: AsyncSession) -> TransactionAttachment:
    [row] = (await db.execute(select(TransactionAttachment))).scalars().all()
    return row


@pytest.mark.parametrize(
    ("name", "raw", "sent_as", "suffix"),
    [
        pytest.param("bon.png", _image("JPEG"), "image/png", ".jpg", id="jpeg-named-png"),
        pytest.param("IMG_0001", HEIC, "image/heic", ".heic", id="no-suffix"),
        # Read as `.pdf` by its suffix, and not by the named-PDF check, which reads the name's end.
        pytest.param("scan.pdf/", _image("PNG"), "image/png", ".png", id="png-whose-suffix-reads-pdf"),
        pytest.param("bon.webp", _image("WEBP"), "image/webp", ".webp", id="webp"),
        pytest.param("bon.PDF", REAL_PDF, "application/pdf", ".pdf", id="pdf"),
    ],
)
async def test_a_receipt_is_stored_under_the_suffix_its_bytes_prove(
    client: AsyncClient, db_session: AsyncSession, no_ocr: None, name: str, raw: bytes, sent_as: str, suffix: str
) -> None:
    response = await client.post(RECEIPTS, files={"file": (name, raw, sent_as)})

    assert response.status_code == 201, response.text
    row = await _stored(db_session)
    assert receipt_ocr._absolute_attachment_path(row.storage_path).suffix == suffix
    assert row.filename == name  # the reader's own name stays the name it is downloaded under


async def test_an_image_whose_name_reads_as_pdf_takes_the_image_path_of_the_ocr(
    client: AsyncClient, db_session: AsyncSession, no_ocr: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    read_by: list[str] = []
    monkeypatch.setattr(receipt_ocr, "_extract_text_candidates_from_pdf", lambda _p: read_by.append("pdf") or [])
    monkeypatch.setattr(receipt_ocr, "_extract_text_candidates_from_image", lambda _p: read_by.append("image") or [])

    response = await client.post(RECEIPTS, files={"file": ("scan.pdf/", _image("PNG"), "image/png")})
    assert response.status_code == 201, response.text
    row = await _stored(db_session)
    receipt_ocr._extract_text_candidates_blocking(receipt_ocr._absolute_attachment_path(row.storage_path), row.content_type)

    assert read_by == ["image"]


async def test_an_image_named_pdf_is_still_refused_and_not_stored(
    client: AsyncClient, db_session: AsyncSession, no_ocr: None
) -> None:
    response = await client.post(RECEIPTS, files={"file": ("scan.pdf", _image("PNG"), "image/png")})

    assert response.status_code == 415, response.text
    assert "named or sent as a PDF" in response.json()["detail"]
    assert (await db_session.execute(select(TransactionAttachment))).scalars().all() == []


# ── 6. A receipt sent without a type of its own is known by its bytes ────────────────────────


def _multipart_without_a_type(name: str, raw: bytes) -> tuple[bytes, dict[str, str]]:
    """The body a client writes for a file part with no Content-Type line at all."""
    boundary = "balance2119"
    body = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n\r\n'.encode()
        + raw
        + f"\r\n--{boundary}--\r\n".encode()
    )
    return body, {"Content-Type": f"multipart/form-data; boundary={boundary}"}


@pytest.mark.parametrize("sent_as", ["application/octet-stream", None])
async def test_a_heic_photo_sent_without_its_type_is_stored_as_heic(
    client: AsyncClient, db_session: AsyncSession, no_ocr: None, sent_as: str | None
) -> None:
    if sent_as is None:
        body, headers = _multipart_without_a_type("IMG_0001.heic", HEIC)
        response = await client.post(RECEIPTS, content=body, headers=headers)
    else:
        response = await client.post(RECEIPTS, files={"file": ("IMG_0001.heic", HEIC, sent_as)})

    assert response.status_code == 201, response.text
    assert response.json()["content_type"] == "image/heic"
    row = await _stored(db_session)
    assert (row.content_type, receipt_ocr._absolute_attachment_path(row.storage_path).suffix) == ("image/heic", ".heic")


@pytest.mark.parametrize(
    ("name", "raw", "sent_as", "words"),
    [
        # The bytes decide, and random bytes are no image.
        pytest.param("IMG_0001.heic", b"\x00\x01 not an image at all", "application/octet-stream", "not an image",
                     id="random-bytes"),
        pytest.param("scan.pdf", _image("PNG"), "application/octet-stream", "named or sent as a PDF", id="png-named-pdf"),
        # A type the browser did name is still held to the list.
        pytest.param("IMG_0001.heic", HEIC, "text/html", "Only images", id="named-another-type"),
    ],
)
async def test_what_the_bytes_do_not_prove_a_receipt_is_still_refused(
    client: AsyncClient, db_session: AsyncSession, no_ocr: None, name: str, raw: bytes, sent_as: str, words: str
) -> None:
    response = await client.post(RECEIPTS, files={"file": (name, raw, sent_as)})

    assert response.status_code == 415, response.text
    assert words in response.json()["detail"]
    assert (await db_session.execute(select(TransactionAttachment))).scalars().all() == []
