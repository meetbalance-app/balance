"""Import-format contract: every format the dialog advertises must actually parse
("advertised ⇒ parseable", the honest enforcement of the import
overclaim).

The dialog's file picker accepts .xml (CAMT.053), .sta/.mt940/.940, .ofx/.qfx, .pdf and .csv, and
posts them all to /api/v1/transactions/import/bank/preflight. Since #102 the parser registry behind it
holds CAMT.053 and MT940 beside ING CSV and ABN AMRO text, so the two tests that were strict
xfails for a year (422 "Unsupported bank statement format" — the tracked overclaim) XPASSed and
are the permanent contract now: a minimal well-formed fixture per format, and the preflight
ACCEPTS it, names the format, resolves the account from the statement's own IBAN and lists the
entry. The OFX test left with the format on 21 August 2026, when the picker stopped offering it
with no parser behind it; it came back with the OFX reader (#1796), for OFX and QFX alike.

Every advertised format parses; every skipped entry is said. A dialog that dropped an entry in
silence would break #100's ruling, so the MT940 fixture with a dot-decimal amount asserts the
sentence the preflight returns for it.

THE LIST IS READ, NOT COPIED (#1981). `import-file-support.ts` said a format added to its accepted
set without a parser fails this file, but the formats here were named by hand: a `.qif` added to
`ACCEPTED_EXTENSIONS` passed all five tests. The last test reads the extensions out of that file —
the regex the picker filters with and the `accept` list it advertises — and posts a statement under
each name; an extension with no statement here, or one the preflight cannot read, fails it.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from httpx import AsyncClient

from app.services import bank_statement_import, receipt_ocr
from tests.test_ofx_statement_through_the_dialog import OFX1_BANK, QFX
from tests.test_stamp_source_line_hashes import STATEMENT

# APPLY-102 LANDED THE ONE LINE in the preflight route on this commit; until then this name was a
# strict xfail. Now it passes the test through and it is the permanent contract.
until_applyscript_102 = pytest.mark.asyncio

_MINIMAL_CAMT053 = b"""<?xml version="1.0" encoding="UTF-8"?>
<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02">
  <BkToCstmrStmt>
    <Stmt>
      <Acct><Id><IBAN>NL01BANK0123456789</IBAN></Id></Acct>
      <Ntry>
        <Amt Ccy="EUR">12.34</Amt>
        <CdtDbtInd>DBIT</CdtDbtInd>
        <BookgDt><Dt>2026-07-01</Dt></BookgDt>
        <NtryDtls><TxDtls><RmtInf><Ustrd>Test entry</Ustrd></RmtInf></TxDtls></NtryDtls>
      </Ntry>
    </Stmt>
  </BkToCstmrStmt>
</Document>
"""

_MINIMAL_MT940 = (
    b":20:STARTUMS\r\n"
    b":25:NL01BANK0123456789\r\n"
    b":28C:1/1\r\n"
    b":60F:C260701EUR1000,00\r\n"
    b":61:2607010701D12,34NTRFNONREF\r\n"
    b":86:Test entry\r\n"
    b":62F:C260701EUR987,66\r\n"
)



async def _preflight(client: AsyncClient, name: str, payload: bytes, content_type: str):
    return await client.post(
        "/api/v1/transactions/import/bank/preflight",
        files={"file": (name, payload, content_type)},
    )


async def test_advertised_camt053_parses_in_dialog_path(client: AsyncClient) -> None:
    response = await _preflight(client, "statement.xml", _MINIMAL_CAMT053, "text/xml")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["bank_key"] == "camt053"
    assert body["account_resolution"]["detected_iban"] == "NL01BANK0123456789"
    assert body["total_rows"] == 1
    row = body["rows"][0]
    assert (row["booking_date"], row["amount"], row["description_raw"]) == ("2026-07-01", -12.34, "Test entry")
    assert body["skipped_entries"] == []


async def test_advertised_mt940_parses_in_dialog_path(client: AsyncClient) -> None:
    response = await _preflight(client, "statement.sta", _MINIMAL_MT940, "text/plain")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["bank_key"] == "mt940"
    assert body["account_resolution"]["detected_iban"] == "NL01BANK0123456789"
    assert body["total_rows"] == 1
    row = body["rows"][0]
    assert (row["booking_date"], row["amount"], row["description_raw"]) == ("2026-07-01", -12.34, "Test entry")


_MT940_WITH_A_DOT_DECIMAL_ENTRY = (
    b":20:STARTUMS\r\n"
    b":25:NL01BANK0123456789\r\n"
    b":28C:1/1\r\n"
    b":60F:C260701EUR1000,00\r\n"
    b":61:2607010701D12.34NTRFNONREF\r\n"
    b":86:Dot decimal, refused\r\n"
    b":61:2607020702D5,00NTRFNONREF\r\n"
    b":86:Comma decimal, imported\r\n"
    b":62F:C260702EUR982,66\r\n"
)


@until_applyscript_102
async def test_a_refused_mt940_entry_is_said_in_the_dialog_path(client: AsyncClient) -> None:
    """#100's ruling reaches the dialog: the dot-decimal entry is skipped AND named, never truncated."""
    response = await _preflight(client, "statement.sta", _MT940_WITH_A_DOT_DECIMAL_ENTRY, "text/plain")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_rows"] == 1
    assert body["rows"][0]["amount"] == -5.0
    assert len(body["skipped_entries"]) == 1
    assert "comma decimal separator" in body["skipped_entries"][0]
    assert "12.34" not in body["skipped_entries"][0], "never the entry's own text"


@pytest.mark.parametrize(
    ("name", "payload"),
    [pytest.param("statement.ofx", OFX1_BANK, id="ofx"), pytest.param("download.qfx", QFX, id="qfx")],
)
async def test_advertised_ofx_and_qfx_parse_in_dialog_path(client: AsyncClient, name: str, payload: str) -> None:
    response = await _preflight(client, name, payload.encode("utf-8"), "application/x-ofx")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["bank_key"] == "ofx"
    assert body["total_rows"] == 2
    assert body["skipped_entries"] == []


_IMPORT_FILE_SUPPORT = (
    Path(__file__).resolve().parents[2] / "frontend" / "src" / "components" / "dashboard" / "import-file-support.ts"
)


def _accepted_extensions() -> list[str]:
    """Every extension the dialog keeps (`ACCEPTED_EXTENSIONS`) or advertises (`IMPORT_ACCEPT_ATTR`)."""
    source = _IMPORT_FILE_SUPPORT.read_text(encoding="utf-8")
    kept = re.search(r"const ACCEPTED_EXTENSIONS = /\\\.\(([^)]+)\)\$/i;", source)
    advertised = re.search(r"export const IMPORT_ACCEPT_ATTR = \[(.*?)\]", source, re.DOTALL)
    assert kept and advertised, f"{_IMPORT_FILE_SUPPORT.name} no longer holds the two lists this test reads"
    return sorted(set(kept.group(1).split("|")) | set(re.findall(r'"\.(\w+)"', advertised.group(1))))


# One statement per extension, with the reader the preflight must name for it. A PDF's text layer is
# stood in for below: the registry behind the text is what parses, and `pdftotext` is no part of it.
_MINIMAL_PDF = b"%PDF-1.4\n1 0 obj <</Type /Catalog>> endobj\ntrailer <</Root 1 0 R>>\n%%EOF\n"
_STATEMENT_FOR = {
    "pdf": (_MINIMAL_PDF, "application/pdf", "abn_amro_text"),
    "csv": (b"Datum;Omschrijving;Bedrag\n15-09-2026;Bakker;-4,20\n", "text/csv", "generic_csv"),
    "xml": (_MINIMAL_CAMT053, "text/xml", "camt053"),
    "sta": (_MINIMAL_MT940, "text/plain", "mt940"),
    "mt940": (_MINIMAL_MT940, "text/plain", "mt940"),
    "940": (_MINIMAL_MT940, "text/plain", "mt940"),
    "ofx": (OFX1_BANK.encode("utf-8"), "application/x-ofx", "ofx"),
    "qfx": (QFX.encode("utf-8"), "application/vnd.intu.qfx", "ofx"),
}


@pytest.fixture
def pdf_text_layer(monkeypatch: pytest.MonkeyPatch) -> None:
    real = bank_statement_import.extract_text_from_document_bytes

    def read(content: bytes, content_type: str | None = None, filename: str | None = None) -> str:
        if receipt_ocr._looks_like_pdf(content, content_type, filename):
            return STATEMENT
        return real(content, content_type, filename)

    monkeypatch.setattr(bank_statement_import, "extract_text_from_document_bytes", read)


@pytest.mark.usefixtures("pdf_text_layer")
@pytest.mark.parametrize("extension", _accepted_extensions())
async def test_every_extension_the_dialog_accepts_reaches_a_reader(client: AsyncClient, extension: str) -> None:
    if extension not in _STATEMENT_FOR:
        pytest.fail(f"the dialog accepts .{extension}, and no statement here shows a reader for it")
    payload, content_type, reader = _STATEMENT_FOR[extension]
    response = await _preflight(client, f"statement.{extension}", payload, content_type)
    assert response.status_code == 200, f".{extension}: {response.text}"
    body = response.json()
    assert body["bank_key"] == reader
    assert body["total_rows"] >= 1
