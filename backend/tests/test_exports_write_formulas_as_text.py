"""A bank's text reaches a spreadsheet as text, never as a formula (#1961).

A description, a payee's name or a note that begins with `=`, `+`, `-` or `@` (or a tab or a
carriage return in front of one) is a formula to Excel, LibreOffice and Numbers. The three
exports wrote such text as it came: both CSVs as a bare cell, and the report builder's workbook
through openpyxl, which stores a string that begins with `=` as a formula. The CSVs now write it
with one apostrophe in front, the spreadsheet's own sign for "this is text", and both import routes
take that apostrophe off a file Balance wrote, so an export comes back as it left. The workbook
keeps the string as it is and stores it as a text cell with the cell's own apostrophe flag. An
amount is not text: it begins with `-` when it is money out and leaves as a number.
"""

from __future__ import annotations

import csv
import io
import re
from datetime import date

import pytest
from httpx import AsyncClient
from openpyxl import load_workbook
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.report_workbook import build_builder_xlsx
from app.services.spreadsheet_text import as_text, from_text_cell
from tests.test_a_resaved_export_still_imports import (
    Importer,
    _import_one_step,
    _import_reviewed,
)

_TRANSACTIONS_CSV = "/api/v1/transactions/export"
_REPORTS_CSV = "/api/v1/dashboard/export/csv"
_ONE_STEP = "/api/v1/transactions/import"

#: What a bank or a reader may write, and what a spreadsheet must be handed.
_FORMULAS = {
    "=HYPERLINK(\"https://example.invalid\",\"pay\")": "'=HYPERLINK(\"https://example.invalid\",\"pay\")",
    "+31 6 1234": "'+31 6 1234",
    "-2+3+cmd|' /C calc'!A0": "'-2+3+cmd|' /C calc'!A0",
    "@SUM(1+1)*cmd|' /C calc'!A0": "'@SUM(1+1)*cmd|' /C calc'!A0",
    # The tab and the carriage return lead a cell and start one too: a mark before and after each.
    "\t=1+1": "'\t'=1+1",
    "\r=1+1": "'\r'=1+1",
}


async def _seed(db: AsyncSession) -> None:
    db.add(
        Account(
            id="acc_f",
            iban="NL00BANK0000000002",
            name="=Account(1)",
            balance=0.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
            is_own_account=True,
        )
    )
    await db.flush()
    db.add(
        Transaction(
            id="t_formula",
            account_id="acc_f",
            booking_date=date(2026, 6, 2),
            value_date=date(2026, 6, 2),
            amount=-12.5,
            currency="EUR",
            description="=HYPERLINK(\"https://example.invalid\",\"pay\")",
            counterparty_name="+31 6 1234",
            counterparty_iban="NL00BANK0000000003",
            notes="@SUM(1+1)*cmd|' /C calc'!A0",
            tags=["-2+3"],
            is_internal_transfer=False,
        )
    )
    db.add(
        Transaction(
            id="t_plain",
            account_id="acc_f",
            booking_date=date(2026, 6, 1),
            value_date=date(2026, 6, 1),
            amount=40.0,
            currency="EUR",
            description="Salary June",
            counterparty_name="Employer",
            is_internal_transfer=False,
        )
    )
    await db.commit()


def test_the_helper_puts_one_apostrophe_before_a_formula_and_nothing_before_text() -> None:
    for written, shown in _FORMULAS.items():
        assert as_text(written) == shown
    assert as_text("Albert Heijn 1234") == "Albert Heijn 1234"
    assert as_text("'quoted already") == "'quoted already"
    # Apostrophes before a formula lead get one more, so the import can take exactly one off.
    assert as_text("'=1+1") == "''=1+1"
    assert as_text("") == ""
    assert as_text(None) == ""


def test_the_import_gets_back_every_value_the_helper_wrote() -> None:
    values = [*_FORMULAS, "'=1+1", "''-2", "'quoted already", "'", "Albert Heijn 1234", "-"]
    for value in values:
        assert from_text_cell(as_text(value)) == value, value
    # A cell no export marked keeps its apostrophe: "'Tis the season" is a name, not a mark.
    assert from_text_cell("'Tis the season") == "'Tis the season"


#: A spreadsheet that splits a line on `;` (the list separator where the decimal mark is a comma,
#: as in a Dutch Excel), a tab or a line break starts a new cell there, and the CSV writer quotes
#: none of `;` and tab: the text after one is a cell of its own, and a formula when it leads with one.
_AFTER_A_SEPARATOR = {
    "Refund;=HYPERLINK(1);": "Refund;'=HYPERLINK(1);",
    "Shop;-2+3+cmd|' /C calc'!A0": "Shop;'-2+3+cmd|' /C calc'!A0",
    "a\t@SUM(1)": "a\t'@SUM(1)",
    "a\n=1+1": "a\n'=1+1",
    "a\r\n+1": "a\r\n'+1",
    'a;"=1+1': "a;'\"=1+1",
    "a;'=1": "a;''=1",
    "a;b": "a;b",
}
_LEADS = ("=", "+", "-", "@", "\t", "\r")


def test_the_text_after_a_list_separator_or_a_line_break_is_marked_too() -> None:
    for written, shown in _AFTER_A_SEPARATOR.items():
        assert as_text(written) == shown, written
        assert from_text_cell(shown) == written, written


@pytest.mark.parametrize("route", [_TRANSACTIONS_CSV, _REPORTS_CSV])
async def test_no_cell_a_semicolon_spreadsheet_makes_of_an_export_is_a_formula(
    client: AsyncClient, db_session: AsyncSession, route: str
) -> None:
    await _seed_round_trip(db_session)
    resp = await client.get(route)
    assert resp.status_code == 200, resp.text
    text = resp.content.decode("utf-8-sig")
    assert "Refund;" in text
    for cell in re.split(r"[;\t\r\n]", text):
        assert not cell.lstrip('"').startswith(_LEADS), cell


async def test_the_transactions_csv_writes_text_cells_as_text_and_amounts_as_numbers(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)
    resp = await client.get(_TRANSACTIONS_CSV, params={"exclude_internal": "false"})
    assert resp.status_code == 200, resp.text
    reader = csv.DictReader(io.StringIO(resp.content.decode("utf-8-sig")))
    rows = {row["id"]: row for row in reader}
    risky = rows["t_formula"]
    assert risky["description"] == "'=HYPERLINK(\"https://example.invalid\",\"pay\")"
    assert risky["counterparty_name"] == "'+31 6 1234"
    assert risky["notes"] == "'@SUM(1+1)*cmd|' /C calc'!A0"
    assert risky["tags"] == "'-2+3"
    # Money out begins with a minus and is a number: it leaves exactly as it did.
    assert risky["amount"] == "-12.50"
    assert rows["t_plain"]["description"] == "Salary June"
    assert rows["t_plain"]["amount"] == "40.00"


async def test_the_reports_csv_writes_text_cells_as_text_and_amounts_as_numbers(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)
    resp = await client.get(_REPORTS_CSV)
    assert resp.status_code == 200, resp.text
    reader = csv.DictReader(io.StringIO(resp.content.decode("utf-8-sig")))
    rows = {row["description"]: row for row in reader}
    risky = rows["'=HYPERLINK(\"https://example.invalid\",\"pay\")"]
    assert risky["counterparty_name"] == "'+31 6 1234"
    assert risky["account_name"] == "'=Account(1)"
    assert risky["amount"] == "-12.50"
    assert rows["Salary June"]["amount"] == "40.00"


def test_the_workbook_stores_a_formula_lead_as_text_and_money_as_a_number() -> None:
    widget = {
        "widget_id": "w1",
        "widget_type": "table",
        "datasource_key": "top_merchants",
        "dataset": [
            {"counterparty": "=1+1", "amount": -312.5, "transaction_count": 2},
            {"counterparty": "@cmd", "amount": 40.0, "transaction_count": 1},
            {"counterparty": "Shop", "amount": -1.0, "transaction_count": 1},
        ],
        "total_rows": 3,
    }
    raw = build_builder_xlsx(
        resolved_widgets=[widget], title_map={"w1": "=Top"}, report_title="=Report",
        period_label="August 2026", base_currency="EUR",
        notes=[{"text": "-note", "page": 1, "heading": "+heading"}],
    )
    book = load_workbook(io.BytesIO(raw))
    cells = [cell for sheet in book.worksheets for row in sheet.iter_rows() for cell in row]
    assert [(cell.coordinate, cell.value) for cell in cells if cell.data_type == "f"] == []
    # In a workbook the text mark is the cell's own flag: the string stays the one written.
    texts = {cell.value: cell for cell in cells if isinstance(cell.value, str)}
    for written in ("=1+1", "@cmd", "=Report", "=Top", "+heading", "-note"):
        assert texts[written].data_type == "s" and texts[written].quotePrefix, written
    assert not any(value.startswith("'") for value in texts)
    assert not texts["Shop"].quotePrefix
    assert book.worksheets[0]["A1"].value == "=Report"
    sheet = book.worksheets[1]
    money = [cell.value for row in sheet.iter_rows() for cell in row if cell.data_type == "n"]
    assert -312.5 in money and 40.0 in money


#: A bank's text that leaves through an export and comes back through the import: (id, amount in
#: cents, description, payee). The third begins with the apostrophe the export itself writes.
_ROUND_TRIP = (
    ("t_minus", -1250, "-Interest correction", "+Shop"),
    ("t_equals", -700, "=1+1", "@cmd"),
    ("t_quoted", -300, "'=HYPERLINK(\"x\")", "'Tis the season"),
    ("t_plain", 4000, "Salary June", "Employer"),
    ("t_listed", -100, "Refund;=HYPERLINK(1);", "Shop;-2+3"),
)


async def _seed_round_trip(db: AsyncSession) -> None:
    db.add(
        Account(
            id="acc_x",
            iban="NL00BANK0000000001",
            name="Checking",
            balance=0.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
            is_own_account=True,
        )
    )
    await db.flush()
    for offset, (txn_id, cents, description, payee) in enumerate(_ROUND_TRIP):
        db.add(
            Transaction(
                id=txn_id,
                account_id="acc_x",
                booking_date=date(2026, 6, 1 + offset),
                value_date=date(2026, 6, 1 + offset),
                amount=cents / 100,
                currency="EUR",
                description=description,
                counterparty_name=payee,
                is_internal_transfer=False,
            )
        )
    await db.commit()


async def _ledger(db: AsyncSession) -> set[tuple[str | None, str | None, int | None]]:
    db.expire_all()
    rows = await db.execute(
        select(Transaction.description, Transaction.counterparty_name, Transaction.amount_minor)
        .where(Transaction.account_id == "acc_x")
    )
    return set(rows.tuples().all())


@pytest.mark.parametrize("route", [_TRANSACTIONS_CSV, _REPORTS_CSV])
@pytest.mark.parametrize("importer", [_import_one_step, _import_reviewed], ids=["one-step", "reviewed"])
async def test_an_export_imported_into_an_empty_ledger_brings_back_the_banks_text(
    client: AsyncClient, db_session: AsyncSession, route: str, importer: Importer
) -> None:
    await _seed_round_trip(db_session)
    resp = await client.get(route)
    assert resp.status_code == 200, resp.text
    # The file is the export as written: the formula leads carry their apostrophe.
    assert b"'-Interest correction" in resp.content and b"'+Shop" in resp.content
    await db_session.execute(delete(Transaction).where(Transaction.account_id == "acc_x"))
    await db_session.commit()

    await importer(client, resp.content)
    assert await _ledger(db_session) == {
        (description, payee, cents) for _, cents, description, payee in _ROUND_TRIP
    }


async def test_an_export_imported_onto_the_ledger_it_came_from_adds_nothing(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed_round_trip(db_session)
    await db_session.execute(delete(Transaction).where(Transaction.account_id == "acc_x"))
    await db_session.commit()
    statement = io.StringIO()
    writer = csv.writer(statement)
    writer.writerow(["booking_date", "amount", "counterparty_name", "description"])
    for offset, (_, cents, description, payee) in enumerate(_ROUND_TRIP):
        writer.writerow([f"2026-06-0{offset + 1}", f"{cents / 100:.2f}", payee, description])
    first = await client.post(
        _ONE_STEP, data={"account_id": "acc_x"},
        files={"file": ("bank.csv", statement.getvalue().encode(), "text/csv")},
    )
    assert first.json()["imported"] == len(_ROUND_TRIP), first.text
    exported = await client.get(_TRANSACTIONS_CSV)

    again = await client.post(
        _ONE_STEP, data={"account_id": "acc_x"},
        files={"file": ("export.csv", exported.content, "text/csv")},
    )
    assert again.status_code == 200, again.text
    assert (again.json()["imported"], again.json()["duplicates"]) == (0, len(_ROUND_TRIP))


async def test_the_import_preview_of_an_export_shows_the_text_the_import_books(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#2115: the preview showed the export's own apostrophe that the import then took off."""
    await _seed(db_session)
    export = await client.get(_TRANSACTIONS_CSV, params={"exclude_internal": "false"})
    assert export.status_code == 200, export.text

    preview = await client.post(
        "/api/v1/transactions/import/preview",
        files={"file": ("export.csv", export.content, "text/csv")},
    )

    assert preview.status_code == 200, preview.text
    body = preview.json()
    column = body["headers"].index("description")
    shown = {row[column] for row in body["preview_rows"]}
    assert shown == {"=HYPERLINK(\"https://example.invalid\",\"pay\")", "Salary June"}
