"""A CSV with a debit and a credit column imports (#1076, point F96).

WHAT WAS WRONG. Another bank's CSV was read by its headers only where one column held the amount.
Many banks write two instead, what went out in one and what came in in the other: Capital One and
Citi in the US (Debit, Credit), Lloyds and Halifax in the UK (Debit Amount, Credit Amount),
Nationwide (Paid out, Paid in), and Dutch spreadsheets ("Bedrag af", "Bedrag bij"). Such a file
named no amount column, so the dialog refused it as a format it did not know and the one-step
route answered 422.

WHAT THIS PINS. Both routes read the pair: a debit cell is money out and a credit cell money in,
whatever sign the bank wrote in it; a row with both cells empty or both filled is skipped with the
sentence every unreadable row gets, never guessed at; and a row's raw line, which the source-line
key is made of, is every cell as before. An amount column, where a file has one beside the pair
(Monzo), still wins. The bare words "Af" and "Bij" are the values of ING's direction column and
never name a pair.

"TRANSACTION DATE" NAMES THE DATE ONLY BESIDE THE PAIR. Capital One and Lloyds head their date so,
and there the column a row fills gives the sign. Beside one amount column it would let in files
that were refused before, whose amount may be unsigned beside a direction column no alias names:
every purchase would come in as income. A file's own "Date" column wins over it.

THE REAL-WORLD SHAPES at the bottom are header rows as export guides describe them (the banks' own
help pages describe the download, not its columns); every row under them is invented.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import transactions as txn_endpoints
from app.models.transaction import Transaction
from app.services.bank_importers import (
    GENERIC_CSV_HEADER_ALIASES,
    BankImporterFactory,
    GenericCsvParser,
    generic_csv_columns,
)
from app.services.source_line import SourceLineKeyer
from tests.test_transactions_import import _seed_account_with_iban

_UNREADABLE = "the date or the amount could not be read"

# The job's two shapes: a Dutch spreadsheet's, and the plain English one.
_DUTCH = (
    "Datum;Omschrijving;Bedrag af;Bedrag bij\n"
    "15-05-2026;Coffee beans;12,50;\n"
    "16-05-2026;Salary May;;2500,00\n"
)
_ENGLISH = (
    "Date,Description,Debit,Credit\n"
    "2026-05-15,Coffee beans,12.50,\n"
    "2026-05-16,Salary May,,2500.00\n"
)
# Both cells empty, both filled, then one readable row.
_NEITHER_AND_BOTH = (
    "Date,Description,Debit,Credit\n"
    "2026-05-15,Neither,,\n"
    "2026-05-16,Both,12.50,3.00\n"
    "2026-05-17,Bakery,4.20,\n"
)


def _rows(text: str, delimiter: str) -> list[list[str]]:
    return [line.split(delimiter) for line in text.splitlines()[1:]]


@pytest.mark.parametrize(
    ("payload", "delimiter"),
    [(_DUTCH, ";"), (_ENGLISH, ",")],
    ids=["bedrag-af-and-bij", "debit-and-credit"],
)
def test_a_debit_cell_is_money_out_and_a_credit_cell_money_in(payload: str, delimiter: str) -> None:
    assert GenericCsvParser.matches(payload)
    assert isinstance(BankImporterFactory().detect_parser(payload), GenericCsvParser)
    parsed = GenericCsvParser().parse(payload)
    assert [t.amount for t in parsed.transactions] == pytest.approx([-12.5, 2500.0])
    assert [t.booking_date for t in parsed.transactions] == [date(2026, 5, 15), date(2026, 5, 16)]
    assert [t.description_raw for t in parsed.transactions] == ["Coffee beans", "Salary May"]
    assert parsed.skipped == []
    # The source-line key's raw text: every cell of the row, before the mapping, as for any CSV.
    assert [t.raw_line for t in parsed.transactions] == [
        "\x1f".join(row) for row in _rows(payload, delimiter)
    ]


def test_a_row_with_both_cells_empty_or_both_filled_is_skipped_with_the_sentence() -> None:
    parsed = GenericCsvParser().parse(_NEITHER_AND_BOTH)
    assert [t.amount for t in parsed.transactions] == [Decimal("-4.2")]
    assert parsed.skipped == [f"row 2: {_UNREADABLE}", f"row 3: {_UNREADABLE}"]
    assert all("Both" not in s and "12.50" not in s for s in parsed.skipped), "never the row's text"


def test_the_sign_the_bank_wrote_does_not_turn_a_column_around() -> None:
    """Citi writes a payment in the Credit column as "-250.00": the column says which way it went."""
    payload = "Date,Description,Debit,Credit\n2026-05-15,Refund,,-250.00\n2026-05-16,Fee,-3.00,\n"
    parsed = GenericCsvParser().parse(payload)
    assert [t.amount for t in parsed.transactions] == pytest.approx([250.0, -3.0])


def test_one_column_of_the_pair_alone_is_no_amount() -> None:
    assert not GenericCsvParser.matches("Date,Description,Debit\n2026-05-15,Coffee,12.50\n")
    assert not GenericCsvParser.matches("Date,Description,Credit\n2026-05-15,Salary,2500.00\n")


def test_the_bare_words_af_and_bij_never_name_a_pair() -> None:
    """ING's "Af Bij" column holds the words "Af" and "Bij"; a header that is one of them alone is
    not an amount column."""
    pair = GENERIC_CSV_HEADER_ALIASES["debit_amount"] | GENERIC_CSV_HEADER_ALIASES["credit_amount"]
    assert not {"af", "bij"} & pair
    assert not GenericCsvParser.matches("Datum;Omschrijving;Af;Bij\n15-05-2026;Coffee;12,50;\n")


def test_an_amount_column_beside_the_pair_still_wins() -> None:
    """Monzo writes a signed Amount and, at the end of the row, Money Out and Money In as well."""
    payload = (
        "Transaction ID,Date,Time,Type,Name,Emoji,Category,Amount,Currency,Local amount,"
        "Local currency,Notes and #tags,Address,Receipt,Description,Category split,Money Out,Money In\n"
        "tx_0001,15/05/2026,08:12:00,Card payment,Coffee Shop,,Eating out,-4.20,GBP,-4.20,GBP,,,,"
        "COFFEE SHOP LONDON,,-4.20,\n"
        "tx_0002,16/05/2026,09:00:00,Faster payment,Employer Ltd,,Income,2500.00,GBP,2500.00,GBP,,,,"
        "SALARY,,,2500.00\n"
    )
    columns = generic_csv_columns(payload.splitlines()[0].split(","))
    assert columns["amount"] == 7
    parsed = GenericCsvParser().parse(payload)
    assert [t.amount for t in parsed.transactions] == [Decimal("-4.2"), Decimal("2500.0")]
    assert [t.currency for t in parsed.transactions] == ["GBP", "GBP"]
    assert [t.counterparty_name for t in parsed.transactions] == ["Coffee Shop", "Employer Ltd"]


@pytest.mark.parametrize(
    ("payload", "currency"),
    [
        (_DUTCH.replace("Bedrag af;Bedrag bij", "Bedrag af (EUR);Bedrag bij (EUR)"), "EUR"),
        (_ENGLISH.replace("Debit,Credit", "Debit (EUR),Credit (EUR)"), "EUR"),
        (_DUTCH, ""),
    ],
    ids=["bedrag-af-and-bij-in-euros", "debit-and-credit-in-euros", "no-currency-named"],
)
def test_a_pair_headed_in_euros_names_the_euro(payload: str, currency: str) -> None:
    """As one amount column headed "Bedrag (EUR)" does (#1724); a pair that names no currency
    leaves it to the account's, which the preflight fills in."""
    assert GenericCsvParser.matches(payload)
    parsed = GenericCsvParser().parse(payload)
    assert [t.amount for t in parsed.transactions] == pytest.approx([-12.5, 2500.0])
    assert [t.currency for t in parsed.transactions] == [currency, currency]


async def test_the_dialog_reviews_a_file_with_the_pair(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/transactions/import/bank/preflight",
        files={"file": ("spreadsheet.csv", _DUTCH.encode("utf-8"), "text/csv")},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["bank_key"] == "generic_csv"
    assert [row["amount"] for row in body["rows"]] == pytest.approx([-12.5, 2500.0])
    assert body["skipped_entries"] == []


# One signed or unsigned amount beside "Transaction Date": nothing in the file says which way an
# unsigned one went when its direction column has a header no alias names. Rows invented.
_ONE_AMOUNT_BESIDE_TRANSACTION_DATE = (
    "Posting Date,Transaction Date,Amount,Credit Debit Indicator,type,Description\n"
    "05/15/2026,05/14/2026,4.20,Debit,POS,COFFEE SHOP\n"
    "05/20/2026,05/20/2026,250.00,Credit,ACH,EMPLOYER LTD\n"
)


@pytest.mark.parametrize(
    "payload",
    [
        _ONE_AMOUNT_BESIDE_TRANSACTION_DATE,
        # Chase's card download: one signed Amount, refused before this change as well.
        "Transaction Date,Post Date,Description,Category,Type,Amount,Memo\n"
        "05/14/2026,05/15/2026,COFFEE SHOP,Food & Drink,Sale,-4.20,\n"
        "05/20/2026,05/20/2026,AUTOMATIC PAYMENT - THANK,,Payment,250.00,\n",
    ],
    ids=["unsigned-amount-unknown-indicator", "chase-card"],
)
def test_transaction_date_beside_one_amount_column_is_no_date(payload: str) -> None:
    """Such a file was refused before #1076 and still is: no file with one amount column is newly
    read on the strength of "Transaction Date"."""
    assert "booking_date" not in generic_csv_columns(payload.splitlines()[0].split(","))
    assert not GenericCsvParser.matches(payload)
    with pytest.raises(ValueError, match="Unsupported bank statement format"):
        BankImporterFactory().detect_parser(payload)


@pytest.mark.parametrize(
    "header",
    [
        "Transaction Date,Date,Description,Amount",
        "Transaction Date,Date,Description,Debit,Credit",
    ],
    ids=["one-amount", "the-pair"],
)
def test_a_files_own_date_column_wins_over_transaction_date(header: str) -> None:
    assert generic_csv_columns(header.split(","))["booking_date"] == 1


# ---------------------------------------------------------------------------
# The one-step route (guarded: `endpoints/transactions.py`, through the patch of this change)
# ---------------------------------------------------------------------------


def test_the_alias_tables_carry_the_pair_on_both_routes() -> None:
    for key in ("debit_amount", "credit_amount"):
        assert txn_endpoints._IMPORT_HEADER_ALIASES[key] == GENERIC_CSV_HEADER_ALIASES[key]


async def test_the_preview_counts_the_pair_as_the_amount(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/transactions/import/preview",
        files={"file": ("export.csv", _ENGLISH.encode("utf-8"), "text/csv")},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["required_missing"] == []
    assert (body["detected_mapping"]["debit_amount"], body["detected_mapping"]["credit_amount"]) == (2, 3)


async def test_the_one_step_route_reads_transaction_date_only_beside_the_pair(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    capital_one = _SHAPES["capital-one"][0]
    response = await client.post(
        "/api/v1/transactions/import/preview",
        files={"file": ("export.csv", capital_one.encode("utf-8"), "text/csv")},
    )
    assert response.status_code == 200, response.text
    assert response.json()["required_missing"] == []
    assert response.json()["detected_mapping"]["booking_date"] == 0

    one_amount = _ONE_AMOUNT_BESIDE_TRANSACTION_DATE.encode("utf-8")
    response = await client.post(
        "/api/v1/transactions/import/preview",
        files={"file": ("export.csv", one_amount, "text/csv")},
    )
    assert response.status_code == 200, response.text
    assert response.json()["required_missing"] == ["booking_date"]

    await _seed_account_with_iban(db_session, account_id="acc_f96_td", iban="NL91ABNA0417164300")
    response = await client.post(
        "/api/v1/transactions/import",
        data={"account_id": "acc_f96_td"},
        files={"file": ("export.csv", one_amount, "text/csv")},
    )
    assert response.status_code == 422, response.text
    stored = (
        await db_session.execute(select(Transaction).where(Transaction.account_id == "acc_f96_td"))
    ).scalars().all()
    assert stored == []


async def test_the_one_step_route_reads_the_pair_and_keys_every_cell(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed_account_with_iban(db_session, account_id="acc_f96", iban="NL91ABNA0417164300")
    response = await client.post(
        "/api/v1/transactions/import",
        data={"account_id": "acc_f96"},
        files={"file": ("export.csv", _NEITHER_AND_BOTH.encode("utf-8"), "text/csv")},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["imported"] == 1
    assert [e["row"] for e in body["errors"]] == [2, 3]
    stored = (
        await db_session.execute(select(Transaction).where(Transaction.account_id == "acc_f96"))
    ).scalars().all()
    assert [t.amount for t in stored] == pytest.approx([-4.2])
    # The re-import key is the route's as before: every cell of the row, whatever the mapping.
    row = _rows(_NEITHER_AND_BOTH, ",")[2]
    assert stored[0].source_line_hash == SourceLineKeyer("acc_f96").key(
        date(2026, 5, 17), Decimal(repr(stored[0].amount)), "\x1f".join(row)
    )


# ---------------------------------------------------------------------------
# Real-world header shapes, rows invented
# ---------------------------------------------------------------------------

_SHAPES = {
    # Capital One's card download: both columns positive, the transaction date first.
    "capital-one": (
        "Transaction Date,Posted Date,Card No.,Description,Category,Debit,Credit\n"
        "2026-05-14,2026-05-15,1234,COFFEE SHOP,Dining,4.20,\n"
        "2026-05-20,2026-05-20,1234,CAPITAL ONE ONLINE PYMT,Payment/Credit,,250.00\n",
        ["COFFEE SHOP", "CAPITAL ONE ONLINE PYMT"],
    ),
    # Citi's card download: month-first dates, a payment written negative in Credit.
    "citi": (
        "Status,Date,Description,Debit,Credit,Member Name\n"
        "Cleared,05/14/2026,COFFEE SHOP,4.20,,JANE DOE\n"
        "Cleared,05/20/2026,ONLINE PAYMENT THANK YOU,,-250.00,JANE DOE\n",
        ["COFFEE SHOP", "ONLINE PAYMENT THANK YOU"],
    ),
    # Lloyds (and Halifax, the same group): a trailing comma on every line, and the text in a
    # column headed "Transaction Description".
    "lloyds": (
        "Transaction Date,Transaction Type,Sort Code,Account Number,Transaction Description,"
        "Debit Amount,Credit Amount,Balance,\n"
        "14/05/2026,DEB,30-00-00,12345678,COFFEE SHOP,4.20,,995.80,\n"
        "20/05/2026,FPI,30-00-00,12345678,EMPLOYER LTD,,250.00,1245.80,\n",
        ["COFFEE SHOP", "EMPLOYER LTD"],
    ),
    # Barclays: one signed Amount, read before this change as well.
    "barclays": (
        "Number,Date,Account,Amount,Subcategory,Memo\n"
        ",14/05/2026,20-00-00 12345678,-4.20,PAYMENT,COFFEE SHOP\n"
        ",20/05/2026,20-00-00 12345678,250.00,DIRECTDEP,EMPLOYER LTD\n",
        ["COFFEE SHOP", "EMPLOYER LTD"],
    ),
}


@pytest.mark.parametrize("shape", sorted(_SHAPES))
def test_a_real_world_shape_reads_money_out_and_money_in(shape: str) -> None:
    payload, descriptions = _SHAPES[shape]
    assert isinstance(BankImporterFactory().detect_parser(payload), GenericCsvParser)
    parsed = GenericCsvParser().parse(payload)
    assert [t.amount for t in parsed.transactions] == [Decimal("-4.2"), Decimal("250.0")]
    assert [t.booking_date for t in parsed.transactions] == [date(2026, 5, 14), date(2026, 5, 20)]
    # The row's text, which rules categorise by and the review shows: never read as empty.
    assert [t.description_raw for t in parsed.transactions] == descriptions
    assert [t.merchant_clean for t in parsed.transactions] == descriptions
    assert parsed.skipped == []


def test_nationwides_paid_out_and_paid_in_are_the_pair() -> None:
    """Nationwide's header names the pair. Its whole file is not read yet, for three reasons outside
    this point: a few lines of account details stand above the header, every amount carries "£",
    and a date reads "14 May 2026"."""
    columns = generic_csv_columns(["Date", "Transaction type", "Description", "Paid out", "Paid in", "Balance"])
    assert (columns["booking_date"], columns["debit_amount"], columns["credit_amount"]) == (0, 3, 4)
