"""Another bank's CSV goes through the import dialog, by its column headers (#1048, the #120 slice).

WHAT THIS PINS. The dialog's parser registry read ING CSV, ABN AMRO text and — since #102 —
CAMT.053 and MT940; every other bank's CSV was refused ("Unsupported bank statement format") while
the one-step API route had read the same files by their headers for a year. `GenericCsvParser`
brings that vocabulary to the dialog, registered LAST so it can never claim an ING export, with
the review, the source-line key and the duplicate layers the dialog already has. #120's
acceptance, as written there: a two-line non-ING CSV with `Datum,Bedrag,Omschrijving` posted to
`/import/bank/preflight` answers 200 with two rows.

Nothing here is guarded. The alias table is a deliberate copy of the one-step route's (the
import would close a cycle; moving it is a guarded change), and the last test holds the copy equal
to the original so it cannot drift in silence.
"""
from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.api.v1.endpoints import transactions as txn_endpoints
from app.services.bank_importers import (
    GENERIC_CSV_HEADER_ALIASES,
    BankImporterFactory,
    GenericCsvParser,
    IngCsvParser,
)

pytestmark = pytest.mark.asyncio

# The acceptance fixture of #120: a Dutch bank's minimal export, not ING's (no "Af Bij").
_TWO_ROWS = "Datum,Bedrag,Omschrijving\n15-05-2026,-12.50,Coffee beans\n16-05-2026,\"1.000,00\",Salary May\n"


async def _preflight(client: AsyncClient, name: str, payload: str):
    return await client.post(
        "/api/v1/transactions/import/bank/preflight",
        files={"file": (name, payload.encode("utf-8"), "text/csv")},
    )


async def test_a_two_line_csv_with_dutch_headers_is_reviewed_with_two_rows(client: AsyncClient) -> None:
    response = await _preflight(client, "rabobank.csv", _TWO_ROWS)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["bank_key"] == "generic_csv"
    assert body["total_rows"] == 2
    first, second = body["rows"]
    assert (first["booking_date"], first["amount"], first["description_raw"]) == ("2026-05-15", -12.5, "Coffee beans")
    assert (second["booking_date"], second["amount"]) == ("2026-05-16", 1000.0)
    # No IBAN column: the dialog asks the reader which account, as it does for a statement without one.
    assert body["account_resolution"]["needs_manual_linking"] is True
    assert body["skipped_entries"] == []


async def test_a_row_the_parser_cannot_read_is_skipped_and_said(client: AsyncClient) -> None:
    payload = "Datum;Bedrag;Naam;Tegenrekening;Af/Bij\n15-05-2026;12,50;Coffee Shop;NL22RABO0111111111;Af\nnot a date;9,99;Bakery;;Af\n"
    response = await _preflight(client, "sns.csv", payload)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_rows"] == 1
    row = body["rows"][0]
    assert row["amount"] == -12.5, "the direction column carries the sign"
    assert row["counterparty_iban"] == "NL22RABO0111111111"
    # The sentence itself: the parser names the row and says nothing of its text. (The route hands
    # `skipped_entries` over by APPLY-102, on the branch under this one; that contract lives there.)
    parsed = GenericCsvParser().parse(payload)
    assert len(parsed.skipped) == 1
    assert "row 3" in parsed.skipped[0]
    assert "Bakery" not in parsed.skipped[0], "never the row's own text"


def test_the_generic_parser_is_last_and_never_claims_an_ing_export() -> None:
    parsers = BankImporterFactory()._parsers
    assert isinstance(parsers[-1], GenericCsvParser)
    ing = '"Datum";"Naam / Omschrijving";"Rekening";"Tegenrekening";"Code";"Af Bij";"Bedrag (EUR)";"Mutatiesoort";"Mededelingen"\n"20260515";"Coffee";"NL01INGB0000000001";"";"GT";"Af";"12,50";"Online bankieren";"x"\n'
    assert isinstance(BankImporterFactory().detect_parser(ing), IngCsvParser)
    assert GenericCsvParser.matches(_TWO_ROWS)
    assert not GenericCsvParser.matches("<?xml version='1.0'?><Document/>")
    assert not GenericCsvParser.matches(":20:STARTUMS\n:25:NL01BANK0123456789\n")
    assert not GenericCsvParser.matches("just some words\nwith no header\n")


def test_the_alias_table_is_the_one_step_routes_table() -> None:
    """The copy exists because importing it would close a cycle; this is what keeps it a copy."""
    assert GENERIC_CSV_HEADER_ALIASES == txn_endpoints._IMPORT_HEADER_ALIASES
