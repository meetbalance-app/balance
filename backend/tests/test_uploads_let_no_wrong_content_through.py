"""Four places where an upload's check or its reading let the wrong content through (#2153).

WHAT WAS WRONG, one test block per item of the issue.
  1. Behind a UTF-16 byte order mark the statement check judged the text the bytes decode to, with
     every unit that is no character replaced, and refused only a NUL in it. Random bytes after
     `FF FE` rarely hold an aligned `00 00`, so binary passed the check as text and only the
     reader's 422 stopped it.
  2. The MT940 library strips the white space that ends every `:86:` line, so a line the bank cut
     just after a space ("/NAME/J. " and "JANSEN") was joined as "J.JANSEN", and the joining
     itself dropped the space a line ends with as well.
  3. The web-page check knew a tag only when a space or a `>` followed its name, so `<svg/onload=…>`
     passed as text, and it stepped over a comment, a `<?…?>` or a doctype only as an XML reader
     ends one: `<!-->`, `<?x>` and `--!>`, where an HTML reader ends them, a `>` inside a quoted
     doctype literal, and a comment that runs past the 8000 bytes it reads all hid a page.
  4. The receipt upload to the inbox refuses a file over its size with 413 and one whose bytes are
     no receipt with 415, as the upload to a transaction does, but only the latter listed them in
     the API schema.
"""
from __future__ import annotations

import codecs
import random
from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.upload_content import (
    A_WEB_PAGE,
    NOT_A_STATEMENT,
    NOT_TEXT,
    _web_page,
    statement_refusal,
)
from app.api.v1.endpoints import attachments as attachments_endpoint
from app.main import app
from app.models.transaction import Transaction
from app.services import statement_formats as sf
from app.services.sepa_remittance import rejoin_wrapped
from tests.test_import_format_contract import _MINIMAL_CAMT053
from tests.test_six_statement_and_receipt_files_are_read import ACCOUNT, _mt940, _preflight, _seed

# ── 1. Binary behind a UTF-16 byte order mark ────────────────────────────────────────────────

_BOMS = pytest.mark.parametrize("bom", [codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE], ids=["le", "be"])


def _binary(seed: int) -> bytes:
    return random.Random(seed).randbytes(4000)


@_BOMS
@pytest.mark.parametrize("seed", range(8))
def test_binary_behind_a_utf16_mark_is_not_text(bom: bytes, seed: int) -> None:
    assert statement_refusal(bom + _binary(seed), "x.csv", None, pdf=False) == NOT_TEXT
    assert statement_refusal(bom + _binary(seed), "x.csv", None, pdf=True) == NOT_A_STATEMENT


async def test_the_check_refuses_binary_behind_a_utf16_mark_before_the_reader(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/transactions/import/bank/preflight",
        files={"file": ("export.csv", codecs.BOM_UTF16_LE + _binary(0), "text/csv")},
    )

    assert response.status_code == 415, response.text
    assert response.json()["detail"] == NOT_A_STATEMENT


_CSV_ROW = "15-09-2026;Café Zürich;Koffie ☕;-4,20\n"


@_BOMS
def test_a_utf16_csv_past_the_window_is_still_text(bom: bytes) -> None:
    order = "utf-16-le" if bom == codecs.BOM_UTF16_LE else "utf-16-be"
    rows = "Datum;Naam;Omschrijving;Bedrag\n" + _CSV_ROW * 300
    # The window of 8000 bytes ends between the two halves of the emoji's surrogate pair: a cut
    # the check makes, not a fault of the file.
    lead = (8000 - len(bom) - 2) // 2
    text = rows[:lead] + "\U0001f600" + rows[lead:]
    raw = bom + text.encode(order)
    assert raw[7998:8000] == "\U0001f600".encode(order)[:2]

    assert statement_refusal(raw, "export.csv", "text/csv", pdf=False) is None
    assert statement_refusal(raw, "export.csv", "text/csv", pdf=True) is None


@_BOMS
def test_a_utf16_text_holding_the_replacement_character_itself_is_text(bom: bytes) -> None:
    order = "utf-16-le" if bom == codecs.BOM_UTF16_LE else "utf-16-be"
    raw = bom + "Datum;Naam\n15-09-2026;Caf�\n".encode(order)

    assert statement_refusal(raw, "export.csv", "text/csv", pdf=False) is None


# ── 2. An MT940 line cut just after a space ──────────────────────────────────────────────────

DETAILS = "/TRTP/SEPA OVERBOEKING/IBAN/NL20INGB0001234567/EREF/1234/NAME/J. JANSEN/REMI/Huur oktober"


def test_the_file_line_ends_in_the_space() -> None:
    assert (DETAILS[:65][-3:], DETAILS[65]) == ("J. ", "J")
    assert "/NAME/J. \r\nJANSEN" in _mt940(DETAILS)


def test_an_mt940_name_cut_after_a_space_keeps_it() -> None:
    parsed, errors = sf.parse_mt940(_mt940(DETAILS))

    assert errors == []
    [row] = parsed.transactions
    assert (row.counterparty_name, row.merchant_clean) == ("J. JANSEN", "J. JANSEN")
    assert row.counterparty_iban == "NL20INGB0001234567"
    # The stored description and the re-import key read the details as the library hands them
    # over, as before: the key does not move.
    assert row.description_raw == row.key_description == DETAILS.replace("J. JANSEN", "J.\nJANSEN")


def test_each_entry_of_a_file_is_read_from_its_own_lines() -> None:
    # The same details twice, each cut after the space, and an entry cut nowhere between them.
    text = _mt940(DETAILS)
    entry = text[text.index(":61:") : text.index(":62F:")]
    other = ":61:2610011001D1,00NTRFNONREF\r\n:86:/NAME/Bakkerij Voorbeeld/REMI/Brood\r\n"
    parsed, errors = sf.parse_mt940(text.replace(entry, entry + other + entry))

    assert errors == []
    assert [row.counterparty_name for row in parsed.transactions] == ["J. JANSEN", "Bakkerij Voorbeeld", "J. JANSEN"]


@pytest.mark.parametrize(
    ("remittance", "joined"),
    [
        pytest.param(["/NAME/J. ", "JANSEN"], "/NAME/J. JANSEN", id="space-ends-the-line"),
        pytest.param("/NAME/J.  | JANSEN", "/NAME/J. JANSEN", id="separator-padding-and-a-space-before"),
        # A space that ends a field's last line is no part of it.
        pytest.param(["Naam: J. Jansen ", "Omschrijving: Huur "], "Naam: J. Jansen | Omschrijving: Huur", id="label"),
        pytest.param(["/NAME/J. ", "   ", "JANSEN"], "/NAME/J. JANSEN", id="blank-line-between"),
    ],
)
def test_joining_cut_lines_keeps_the_space_a_line_ends_with(remittance: list[str] | str, joined: str) -> None:
    assert rejoin_wrapped(remittance) == joined


async def test_the_dialog_shows_the_name_with_its_space(client: AsyncClient, db_session: AsyncSession) -> None:
    await _seed(db_session)

    response = await _preflight(client, "statement.sta", _mt940(DETAILS).encode())

    assert response.status_code == 200, response.text
    [row] = response.json()["rows"]
    assert row["counterparty_name"] == "J. JANSEN"


async def test_the_one_step_import_stores_the_name_with_its_space(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)

    response = await client.post(
        "/api/v1/transactions/import",
        files={"file": ("statement.sta", _mt940(DETAILS).encode(), "text/plain")},
        data={"account_id": ACCOUNT},
    )

    assert response.status_code == 200, response.text
    [row] = (await db_session.execute(select(Transaction).where(Transaction.account_id == ACCOUNT))).scalars().all()
    assert row.counterparty_name == "J. JANSEN"


async def test_the_file_imported_before_with_the_glued_name_is_recognised_on_both_routes(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    # The one-step id and the re-import key the code before #2153 gave this entry, and the name it
    # read. The id is made of the name and moves with it; the key does not.
    await _seed(db_session)
    db_session.add(
        Transaction(
            id="imp_b8aa9835b83fedf77209dd54", account_id=ACCOUNT, booking_date=date(2026, 10, 1), amount=-12.34,
            currency="EUR", counterparty_name="J.JANSEN", description=DETAILS.replace("J. JANSEN", "J.\nJANSEN"),
            source_line_hash="1616548c00b745eac3bb76e690adb091bd33716d025f6c323923e876c9cb3884",
        )
    )
    await db_session.commit()
    payload = _mt940(DETAILS).encode()

    review = await _preflight(client, "statement.sta", payload)
    assert review.status_code == 200, review.text
    assert [row["already_imported"] for row in review.json()["rows"]] == [True]
    done = await client.post(
        "/api/v1/transactions/import", files={"file": ("statement.sta", payload, "text/plain")},
        data={"account_id": ACCOUNT},
    )
    assert done.status_code == 200, done.text
    assert (done.json()["imported"], done.json()["duplicates"]) == (0, 1)


# ── 3. The web pages the check did not know ──────────────────────────────────────────────────

_SVG_PUBLIC = b'"-//W3C//DTD SVG 1.1//EN" "http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd"'

HIDDEN_PAGES = {
    "svg-slash-onload": b"<svg/onload=alert(1)>",
    "img-slash-src": b"<img/src=x onerror=alert(1)>",
    "br-self-closing": b"<br/><p>Please sign in again.</p>",
    "empty-comment": b"<!--><html><body></body></html>",
    "empty-comment-with-a-dash": b"<!---><script>alert(1)</script>",
    "comment-ended-by-dash-dash-bang": b"<!-- saved --!><script>alert(1)</script>",
    "question-mark-bogus-comment": b"<?x><html><body></body></html>",
    "bang-bogus-comment": b"<!x><svg onload=alert(1)>",
    # An XML reader, as an SVG file is read, ends the doctype after its literals, not inside one.
    "gt-inside-a-doctype-literal": b'<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN>" "x.dtd"><svg onload=alert(1)>',
    "gt-inside-a-subset-literal": b'<!DOCTYPE svg [<!ENTITY a "]>">]><svg onload=alert(1)>',
    # What follows a prologue the window does not hold the end of is not known to be text.
    "comment-past-the-window": b"<!--" + b"x" * 9000 + b"--><html><body></body></html>",
    "declaration-past-the-window": b'<?xml version="1.0" ' + b" " * 9000 + b"?><svg onload=alert(1)>",
    "doctype-past-the-window": b"<!DOCTYPE svg PUBLIC " + _SVG_PUBLIC + b" " * 9000 + b"><svg onload=alert(1)>",
    # #2165, item 1: one reading ends inside the window and the other past it. Only a prologue no
    # reading ended counted, so the HTML end inside the window hid the XML reading's page.
    "doctype-whose-xml-reading-ends-past-the-window": (
        b'<!DOCTYPE svg SYSTEM "a>' + b" " * 9000 + b'"><svg onload=alert(1)>'
    ),
    "declaration-whose-xml-reading-ends-past-the-window": b"<?x a>" + b" " * 9000 + b"?><svg onload=alert(1)>",
    "comment-whose-xml-reading-ends-past-the-window": b"<!-->" + b" " * 9000 + b"--><svg onload=alert(1)>",
    "doctype-whose-xml-reading-ends-inside-the-window": b'<!DOCTYPE svg SYSTEM "a>"><svg onload=alert(1)>',
    # #2165, item 2: the XML reading of a doctype stepped over the literals in its internal subset
    # but not over a comment or a `<?...?>` there, so a `]` or a quote inside one cut it short.
    "bracket-in-a-subset-comment": b"<!DOCTYPE svg [<!-- ] -->]><svg onload=alert(1)>",
    # The quote closes behind the page, so the wrong reading ends too, past the page.
    "quote-in-a-subset-comment": b'<!DOCTYPE svg [<!-- " -->]><svg onload=alert(1)> " ]>',
    "bracket-in-a-subset-instruction": b"<!DOCTYPE svg [<?x ] ?>]><svg onload=alert(1)>",
    "quote-in-a-subset-instruction": b"<!DOCTYPE svg [<?x ' ?>]><svg onload=alert(1)> ' ]>",
    # Read as a comment, not a `<` and three characters: one whose `-->` lies past the window
    # does not end the subset at a `]` inside it.
    "bracket-in-a-subset-comment-past-the-window": (
        b"<!DOCTYPE svg [<!-- ]>" + b" " * 9000 + b"-->]><svg onload=alert(1)>"
    ),
}


@pytest.mark.parametrize("raw", list(HIDDEN_PAGES.values()), ids=list(HIDDEN_PAGES))
def test_the_hidden_page_is_a_page(raw: bytes) -> None:
    assert _web_page(raw) is True
    assert statement_refusal(raw, "statement.csv", "text/csv", pdf=False) == A_WEB_PAGE
    assert statement_refusal(raw, "statement.csv", "text/csv", pdf=True) == A_WEB_PAGE


_CAMT_BODY = _MINIMAL_CAMT053.split(b"\n", 1)[1]

STILL_STATEMENTS = {
    "camt-behind-a-comment-holding-a-gt": b'<?xml version="1.0"?>\n<!-- a > b <html> -->\n' + _CAMT_BODY,
    "camt-behind-a-doctype": b'<?xml version="1.0"?>\n<!DOCTYPE Document>\n' + _CAMT_BODY,
    "camt-behind-a-subset-comment-holding-a-bracket": (
        b'<?xml version="1.0"?>\n<!DOCTYPE Document [<!-- a ] "b -->]>\n' + _CAMT_BODY
    ),
    "csv-whose-cell-holds-a-slash-tag": b"Datum;Omschrijving\n2026-01-02;<br/> shop\n",
    "a-word-that-opens-like-a-tag": b"<bank/export>\n2026-01-02;-1,00\n",
}


@pytest.mark.parametrize("raw", list(STILL_STATEMENTS.values()), ids=list(STILL_STATEMENTS))
def test_a_statement_behind_its_prologue_still_passes(raw: bytes) -> None:
    assert _web_page(raw) is False
    assert statement_refusal(raw, "statement.xml", "text/xml", pdf=True) is None


async def test_the_check_refuses_the_hidden_page_before_the_reader(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/transactions/import/bank/preflight",
        files={"file": ("export.csv", HIDDEN_PAGES["svg-slash-onload"], "text/csv")},
    )

    assert response.status_code == 415, response.text
    assert response.json()["detail"] == A_WEB_PAGE


# ── 4. The inbox's receipt upload lists its refusals ─────────────────────────────────────────

INBOX = "/api/v1/transactions/attachments"


@pytest.mark.parametrize("path", [INBOX, "/api/v1/transactions/{transaction_id}/attachments"])
def test_the_receipt_upload_lists_its_413_and_415(path: str) -> None:
    responses = app.openapi()["paths"][path]["post"]["responses"]

    assert responses["413"]["description"] == "File too large"
    assert responses["415"]["description"] == "Unsupported file type"


async def test_the_inbox_upload_answers_the_413_it_lists(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(attachments_endpoint, "_MAX_BYTES", 16)

    response = await client.post(INBOX, files={"file": ("bon.pdf", b"%PDF-1.4\n" + b"x" * 64, "application/pdf")})

    assert response.status_code == 413, response.text


async def test_the_inbox_upload_answers_the_415_it_lists(client: AsyncClient) -> None:
    response = await client.post(INBOX, files={"file": ("bon.png", b"not an image", "image/png")})

    assert response.status_code == 415, response.text
