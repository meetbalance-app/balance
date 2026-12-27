"""The reviewed import refuses a file past the row cap while it reads it, not after (#2832, A2-2).

`POST /import/bank/preflight` parsed the whole file and ran the duplicate queries before it checked
the 10,000-row cap: a 5 MB CSV of 291,212 tiny rows took 9.4 s and about 365 MB before its 413. The
cap now goes into the read: a CSV file's records are counted first, no further than one past the
cap, as the one-step import counts them, so no row is made; every reader's result is checked
again right after the parse, before a row is
resolved, checked for its currency or looked up among the account's earlier rows.
"""
from __future__ import annotations

import time

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import transactions as txn_endpoints
from app.services import bank_statement_import
from app.services.bank_importers import BankImporterFactory, GenericCsvParser, IngCsvParser
from app.services.bank_statement_import import _csv_data_records
from app.services.statement_text import decode_statement
from tests.test_bank_importers import _ING_CSV
from tests.test_camt053_and_mt940_are_one_parser import _camt, _entry
from tests.test_six_statement_shapes_are_read_right import (
    _TWO_READ_TWO_NOT,
    ACCOUNT,
    CSV_FILES,
    _commit,
    _preflight,
    _seed,
)

#: The issue's file: 291,212 tiny rows under one header, about 5 MB.
_THE_ISSUES_FILE = ("date,amount,description\n" + "2026-01-01,1.00,x\n" * 291_212).encode("ascii")


def _never(*_args: object, **_kwargs: object) -> None:
    raise AssertionError("reached past the row cap")


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ["preflight", "commit"])
async def test_the_issues_file_is_refused_before_a_row_is_made_or_looked_up(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, route: str
) -> None:
    await _seed(db_session)
    monkeypatch.setattr(GenericCsvParser, "parse", _never)
    monkeypatch.setattr(bank_statement_import, "resolve_active_account_by_iban", _never)
    started = time.perf_counter()
    sent = await (
        _preflight(client, "bank.csv", _THE_ISSUES_FILE)
        if route == "preflight"
        else _commit(client, "bank.csv", _THE_ISSUES_FILE, [])
    )
    took = time.perf_counter() - started
    assert sent.status_code == 413, sent.text
    assert "more than 10000 rows" in sent.text
    # The parse alone took about 3 s on the dev box; the count takes a fraction of it. A loose
    # bound, so a slow runner does not cry wolf; the patched parse above is the real check.
    assert took < 5, took


@pytest.mark.asyncio
async def test_a_file_at_the_cap_is_still_read_and_one_past_it_is_refused_unread(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(txn_endpoints, "_IMPORT_MAX_ROWS", 3)
    await _seed(db_session)
    header = "Date,Amount,Description\n"
    at_the_cap = header + "".join(f"2026-05-1{n},-1.00,row {n}\n" for n in range(3))
    sent = await _preflight(client, "bank.csv", at_the_cap.encode("utf-8"))
    assert sent.status_code == 200, sent.text
    assert sent.json()["total_rows"] == 3

    monkeypatch.setattr(GenericCsvParser, "parse", _never)
    past = at_the_cap + "2026-05-14,-1.00,row 3\n"
    sent = await _preflight(client, "bank.csv", past.encode("utf-8"))
    assert sent.status_code == 413, sent.text


_CSV_SAMPLES = {
    **CSV_FILES,
    "ing": _ING_CSV,
    "ing, a row skipped": _ING_CSV.replace('"BA","Af","109,90"', '"BA","","109,90"'),
    "two read, two not": _TWO_READ_TWO_NOT,
}


@pytest.mark.parametrize("name", list(_CSV_SAMPLES))
def test_the_count_reads_the_records_as_the_csv_reader_does(name: str) -> None:
    """The pre-count and the parse agree on every sample: a record is a row, read or skipped."""
    text = decode_statement(_CSV_SAMPLES[name].encode("utf-8"))
    parser = BankImporterFactory().detect_parser(text)
    assert isinstance(parser, (GenericCsvParser, IngCsvParser)), type(parser)
    parsed = parser.parse(text)
    rows = len(parsed.transactions) + len(parsed.skipped)
    assert _csv_data_records(parser, text, 10_000) == rows > 0
    assert _csv_data_records(parser, text, rows - 1) == rows - 1, "the count did not stop"


@pytest.mark.asyncio
async def test_a_reader_without_a_count_is_held_to_the_cap_right_after_its_parse(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A CAMT.053 file has no record per row to count first; its parse is checked before anything
    else is done with it."""
    text = _camt(_entry(), _entry("12.00"), _entry("13.00"))
    assert _csv_data_records(BankImporterFactory().detect_parser(text), text, 10) == 0
    await _seed(db_session)
    monkeypatch.setattr(bank_statement_import, "resolve_active_account_by_iban", _never)
    monkeypatch.setattr(txn_endpoints, "_IMPORT_MAX_ROWS", 2)
    sent = await _preflight(client, "statement.xml", text.encode("utf-8"))
    assert sent.status_code == 413, sent.text


@pytest.mark.asyncio
async def test_keying_an_old_import_refuses_the_issues_file_while_reading_it(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The source-keys screen builds the same preflight; it had no row cap at all."""
    await _seed(db_session)
    monkeypatch.setattr(GenericCsvParser, "parse", _never)
    sent = await client.post(
        "/api/v1/transactions/import/keys/plan",
        files={"file": ("bank.csv", _THE_ISSUES_FILE, "text/csv")},
        data={"account_id": ACCOUNT},
    )
    assert sent.status_code == 413, sent.text
