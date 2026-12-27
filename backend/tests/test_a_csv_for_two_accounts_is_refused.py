"""A CSV that holds more than one own account is refused, never booked on one account (#1620).

Measured before the change: an ING export whose own-account column named a current and a savings
account was read onto the first row's account, both rows and nothing skipped; another bank's CSV
and the one-step route never read that column at all. Every row landed on the account the reader
chose, and once the savings account was linked as well its bookings counted twice. As CAMT.053
(#1348) and MT940 (#1455) already were, such a file is refused with a sentence that counts the
accounts and never names them, on both routes, and nothing is written. A file that names one
account still reads, and another bank's CSV now hands that account on when it is an IBAN, so the
dialog links it. The CAMT.053 check counted only the statements an IBAN named; a statement for an
account named in <Othr><Id> counts too.
"""

from __future__ import annotations

import json

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.transaction import Transaction
from app.services.bank_importers import BankImporterFactory, IngCsvParser
from app.services.bank_statement_import import make_import_token
from app.services.statement_formats import parse_camt053
from tests.test_transactions_import import _seed_account_with_iban

_PREFLIGHT = "/api/v1/transactions/import/bank/preflight"
_COMMIT = "/api/v1/transactions/import/bank/commit"
_ONE_STEP = "/api/v1/transactions/import"

_CURRENT = "NL20INGB0001234567"
_SAVINGS = "NL07INGB0020000001"
_RABO_CURRENT = "NL11RABO0100000001"
_RABO_SAVINGS = "NL33RABO0300000003"
_REFUSAL = "This CSV file holds transactions for 2 accounts"


def _ing(*own: str) -> str:
    """ING's export, one card payment per own account given, in that order ("" leaves it blank)."""
    header = (
        '"Datum";"Naam / Omschrijving";"Rekening";"Tegenrekening";"Code";"Af Bij";'
        '"Bedrag (EUR)";"Mutatiesoort";"Mededelingen"\n'
    )
    rows = "".join(
        f'"2026050{day}";"Shop {day}";"{iban}";"";"BA";"Af";"1{day},50";"Betaalautomaat";"Card payment"\n'
        for day, iban in enumerate(own, start=1)
    )
    return header + rows


def _rabobank(*own: str) -> str:
    """Rabobank's export: the own account in "IBAN/BBAN", the counterparty's in a column of its own."""
    header = (
        '"IBAN/BBAN","Munt","Datum","Bedrag","Tegenrekening IBAN/BBAN","Naam tegenpartij",'
        '"Omschrijving-1"\n'
    )
    rows = "".join(
        f'"{iban}","EUR","2026-05-0{day}","-{day},25","NL22RABO0111111111","Shop {day}","Card payment"\n'
        for day, iban in enumerate(own, start=1)
    )
    return header + rows


def _camt_without_an_iban(*accounts: str) -> str:
    """A CAMT.053 document, one statement per account given, each named in <Othr><Id>."""
    statements = "".join(
        f"<Stmt><Acct><Id><Othr><Id>{account}</Id></Othr></Id><Ccy>EUR</Ccy></Acct>"
        '<Ntry><Amt Ccy="EUR">10.00</Amt><CdtDbtInd>DBIT</CdtDbtInd>'
        f"<BookgDt><Dt>2026-05-1{n}</Dt></BookgDt><NtryRef>ref{n}</NtryRef></Ntry></Stmt>"
        for n, account in enumerate(accounts)
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02"><BkToCstmrStmt>'
        f"{statements}</BkToCstmrStmt></Document>"
    )


async def _rows(db: AsyncSession, account_id: str) -> list[Transaction]:
    result = await db.execute(select(Transaction).where(Transaction.account_id == account_id))
    return list(result.scalars().all())


def _file(text: str) -> dict:
    return {"file": ("export.csv", text.encode("utf-8"), "text/csv")}


def test_an_ing_export_of_two_accounts_is_refused_with_a_sentence() -> None:
    with pytest.raises(ValueError, match=_REFUSAL) as refused:
        BankImporterFactory().parse_text(_ing(_CURRENT, _SAVINGS))
    # The sentence reaches the reader verbatim: it counts the accounts and names neither.
    assert _CURRENT not in str(refused.value)
    assert _SAVINGS not in str(refused.value)


def test_an_ing_export_of_one_account_still_reads_and_a_blank_cell_names_no_second() -> None:
    parsed = BankImporterFactory().parse_text(_ing(_CURRENT, "", _CURRENT))
    assert parsed.bank_key == "ing_csv"
    assert parsed.account_iban == _CURRENT
    assert len(parsed.transactions) == 3


def test_another_banks_csv_of_two_accounts_is_refused() -> None:
    with pytest.raises(ValueError, match=_REFUSAL):
        BankImporterFactory().parse_text(_rabobank(_RABO_CURRENT, _RABO_SAVINGS))


def test_another_banks_csv_of_one_account_names_it() -> None:
    parsed = BankImporterFactory().parse_text(_rabobank(_RABO_CURRENT, _RABO_CURRENT))
    assert parsed.bank_key == "generic_csv"
    assert parsed.account_iban == _RABO_CURRENT
    assert [t.amount for t in parsed.transactions] == [pytest.approx(-1.25), pytest.approx(-2.25)]


def test_an_account_column_that_holds_a_name_refuses_two_and_is_never_taken_for_an_iban() -> None:
    """A budgeting app's export names each row's account in "Account" by its name. Two names are
    two accounts; one name is not handed on as the file's IBAN, which the dialog would make an
    account under instead of asking the reader for its number."""
    head = "Account,Date,Payee,Amount\n"
    parsed = BankImporterFactory().parse_text(
        head + "Checking,2026-05-01,Shop,-1.50\nChecking,2026-05-02,Shop,-2.50\n"
    )
    assert parsed.bank_key == "generic_csv"
    assert parsed.account_iban is None
    assert [t.amount for t in parsed.transactions] == [pytest.approx(-1.5), pytest.approx(-2.5)]
    with pytest.raises(ValueError, match=_REFUSAL):
        BankImporterFactory().parse_text(
            head + "Checking,2026-05-01,Shop,-1.50\nSavings,2026-05-02,Shop,-2.50\n"
        )


def test_this_apps_own_export_of_two_accounts_is_refused() -> None:
    """The dashboard's CSV export names each row's account in `account_iban`: an export of every
    account, imported again onto one of them, was booked whole on that one."""
    export = (
        "date,booking_date,amount,currency,description,counterparty_name,counterparty_iban,"
        "category_id,account_name,account_iban,is_internal_transfer\n"
        f"2026-05-01,2026-05-01,-11.5,EUR,Card payment,Shop,,,Current,{_CURRENT},no\n"
        f"2026-05-02,2026-05-02,-12.5,EUR,Card payment,Shop,,,Savings,{_SAVINGS},no\n"
    )
    with pytest.raises(ValueError, match=_REFUSAL):
        BankImporterFactory().parse_text(export)


def test_a_camt_file_for_two_accounts_named_without_an_iban_is_refused() -> None:
    with pytest.raises(ValueError, match="two accounts"):
        parse_camt053(_camt_without_an_iban("1234567890", "9876543210"))
    parsed, errors = parse_camt053(_camt_without_an_iban("1234567890", "1234567890"))
    assert len(parsed.transactions) == 2 and errors == []


async def test_the_dialog_refuses_the_file_and_the_commit_writes_nothing(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed_account_with_iban(db_session, account_id="acc_1620", iban=_CURRENT)
    two = _ing(_CURRENT, _SAVINGS)

    preflight = await client.post(_PREFLIGHT, data={"target_account_id": "acc_1620"}, files=_file(two))
    assert preflight.status_code == 422, preflight.text
    assert _REFUSAL in preflight.json()["detail"]

    # Every row of the file, as the dialog sends them once reviewed. A row's token does not read
    # the own-account column, so the rows of the one-account export carry the same tokens.
    tokens = [make_import_token(t) for t in IngCsvParser().parse(_ing(_CURRENT, _CURRENT)).transactions]
    commit = await client.post(
        _COMMIT,
        data={"target_account_id": "acc_1620", "selected_tokens_json": json.dumps(tokens)},
        files=_file(two),
    )
    assert commit.status_code == 422, commit.text
    assert await _rows(db_session, "acc_1620") == []


async def test_the_one_step_route_refuses_the_file_and_writes_nothing(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed_account_with_iban(db_session, account_id="acc_1620", iban=_CURRENT)

    refused = await client.post(
        _ONE_STEP, data={"account_id": "acc_1620"}, files=_file(_ing(_CURRENT, _SAVINGS))
    )
    assert refused.status_code == 422, refused.text
    assert _REFUSAL in refused.json()["detail"]
    assert await _rows(db_session, "acc_1620") == []

    # The same export of one account still lands, both rows.
    one = await client.post(
        _ONE_STEP, data={"account_id": "acc_1620"}, files=_file(_ing(_CURRENT, _CURRENT))
    )
    assert one.status_code == 200, one.text
    assert one.json()["imported"] == 2


async def test_the_dialog_links_the_account_another_banks_csv_names(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed_account_with_iban(db_session, account_id="acc_rabo", iban=_RABO_CURRENT)

    response = await client.post(_PREFLIGHT, files=_file(_rabobank(_RABO_CURRENT, _RABO_CURRENT)))
    assert response.status_code == 200, response.text
    resolution = response.json()["account_resolution"]
    assert resolution["detected_iban"] == _RABO_CURRENT
    assert resolution["matched_account_id"] == "acc_rabo"
