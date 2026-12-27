"""Rows pasted into the import dialog go through the check and the commit a file goes through (#1076, F17).

F17 reads "a CSV file or pasted text from your bank, onto an account you choose". The file half
landed with the generic column reader; this is the other half. The dialog sends what the reader
pasted as a plain-text file of its own, so the server needs no second route — what these pin is
that such a file is READ. Rows copied from a table on a bank's web page or from a spreadsheet
arrive TAB-separated with their headings, and every reader that can claim them has to take them
that way. Two did not: the ING reader matched the pasted header by its "Af Bij" column and then
split every line on a semicolon, so each row was one cell and every row was skipped as missing its
date; and the ABN AMRO text reader claimed any text that names ABN AMRO, so another bank's rows
with one payment to an ABN AMRO mortgage in them were read as an ABN AMRO statement.
"""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.bank_importers import BankImporterFactory
from tests.test_transactions_import import _seed_account_with_iban

pytestmark = pytest.mark.asyncio

_PREFLIGHT = "/api/v1/transactions/import/bank/preflight"
_COMMIT = "/api/v1/transactions/import/bank/commit"
# As a browser copies a table from a bank's web page: one line per row, a tab between the cells.
_FROM_A_WEB_PAGE = "Datum\tOmschrijving\tBedrag\n15-09-2026\tBakker\t-4,20\n16-09-2026\tWerkgever\t2.345,67\n"
# ING's own export, opened in a spreadsheet and copied from there.
_ING_FROM_A_SPREADSHEET = (
    "Datum\tNaam / Omschrijving\tRekening\tTegenrekening\tCode\tAf Bij\tBedrag (EUR)\tMutatiesoort\tMededelingen\n"
    "20260915\tBakker\tNL01INGB0000000001\t\tBA\tAf\t4,20\tBetaalautomaat\tPasvolgnr 001\n"
    "20260916\tWerkgever\tNL01INGB0000000001\tNL02RABO0000000002\tOV\tBij\t2.345,67\tOverschrijving\tSalaris\n"
)


def _pasted(text: str) -> dict:
    """What the dialog sends: the text as pasted, as a plain-text file named after it."""
    return {"file": ("Pasted rows", text.encode("utf-8"), "text/plain")}


async def test_rows_from_a_web_page_are_checked_and_land_on_the_account_the_reader_picks(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed_account_with_iban(db_session, account_id="acc_paste", iban="NL12RABO0123456789", name="Rabo")

    preflight = await client.post(_PREFLIGHT, files=_pasted(_FROM_A_WEB_PAGE))
    assert preflight.status_code == 200, preflight.text
    body = preflight.json()
    assert body["bank_key"] == "generic_csv"
    assert [(r["booking_date"], r["amount"]) for r in body["rows"]] == [
        ("2026-09-15", -4.2),
        ("2026-09-16", 2345.67),
    ]
    # Pasted rows name no account of their own: the reader picks one, as for a file without an IBAN.
    assert body["account_resolution"]["needs_manual_linking"] is True

    commit = await client.post(
        _COMMIT,
        data={
            "target_account_id": "acc_paste",
            "selected_tokens_json": json.dumps([r["import_token"] for r in body["rows"]]),
        },
        files=_pasted(_FROM_A_WEB_PAGE),
    )
    assert commit.status_code == 200, commit.text
    assert commit.json()["imported"] == 2


def test_ing_rows_pasted_from_a_spreadsheet_are_read_by_their_tabs() -> None:
    parsed = BankImporterFactory().parse_text(_ING_FROM_A_SPREADSHEET)

    assert parsed.bank_key == "ing_csv"
    assert [(t.booking_date, t.amount) for t in parsed.transactions] == [
        (date(2026, 9, 15), Decimal("-4.20")),
        (date(2026, 9, 16), Decimal("2345.67")),
    ]
    assert parsed.account_iban == "NL01INGB0000000001"
    assert parsed.skipped == []


async def test_ing_rows_pasted_link_themselves_by_their_account_column(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed_account_with_iban(db_session, account_id="acc_ing", iban="NL01INGB0000000001", name="ING")

    response = await client.post(_PREFLIGHT, files=_pasted(_ING_FROM_A_SPREADSHEET))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_rows"] == 2
    assert body["account_resolution"]["matched_account_id"] == "acc_ing"


def test_rows_that_name_abn_amro_are_still_read_by_their_headings() -> None:
    pasted = "Datum\tOmschrijving\tBedrag\n01-09-2026\tABN AMRO Hypotheken\t-812,40\n"

    parsed = BankImporterFactory().parse_text(pasted)

    assert parsed.bank_key == "generic_csv"
    assert [(t.booking_date, t.amount) for t in parsed.transactions] == [(date(2026, 9, 1), Decimal("-812.40"))]
