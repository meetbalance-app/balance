"""An OFX or QFX statement through the dialog's two steps, the check and the commit (#1796).

The owner's decision of 29 September 2026: Balance launches worldwide, and where no bank link
reaches, a statement file is the way in; OFX and QFX are what banks there export. OFX 1.x is SGML
under a header of `KEY:VALUE` lines, OFX 2.x is XML under an `<?OFX …?>` instruction, and QFX is
OFX with Quicken's `INTU.` tags. A bank statement and a card statement read to the rows every other
reader hands the dialog; `FITID` feeds the re-import key, so a file imported twice lands once, and
a file the reader cannot read is a 422 with a sentence, never a 500.

Every name, number and amount in the samples below is made up.
"""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.bank_importers import BankImporterFactory, ParsedBankStatement

_PREFLIGHT = "/api/v1/transactions/import/bank/preflight"
_COMMIT = "/api/v1/transactions/import/bank/commit"

_HEADER_1X = (
    "OFXHEADER:100\r\nDATA:OFXSGML\r\nVERSION:102\r\nSECURITY:NONE\r\nENCODING:USASCII\r\n"
    "CHARSET:1252\r\nCOMPRESSION:NONE\r\nOLDFILEUID:NONE\r\nNEWFILEUID:NONE\r\n\r\n"
)

# OFX 1.x, a checking account in dollars: leaves unclosed, aggregates closed, one tag per line.
OFX1_BANK = _HEADER_1X + (
    "<OFX>\n<SIGNONMSGSRSV1>\n<SONRS>\n<STATUS>\n<CODE>0\n<SEVERITY>INFO\n</STATUS>\n"
    "<DTSERVER>20260531120000[-5:EST]\n<LANGUAGE>ENG\n<FI>\n<ORG>Example Savings Bank\n<FID>99999\n"
    "</FI>\n</SONRS>\n</SIGNONMSGSRSV1>\n<BANKMSGSRSV1>\n<STMTTRNRS>\n<TRNUID>1\n<STATUS>\n<CODE>0\n"
    "<SEVERITY>INFO\n</STATUS>\n<STMTRS>\n<CURDEF>USD\n<BANKACCTFROM>\n<BANKID>000000000\n"
    "<ACCTID>1234567890\n<ACCTTYPE>CHECKING\n</BANKACCTFROM>\n<BANKTRANLIST>\n<DTSTART>20260501\n"
    "<DTEND>20260531\n"
    "<STMTTRN>\n<TRNTYPE>DEBIT\n<DTPOSTED>20260512120000[-5:EST]\n<DTUSER>20260511\n"
    "<TRNAMT>-12.34\n<FITID>202605120001\n<NAME>Corner Coffee\n<MEMO>Card purchase 1234\n"
    "</STMTTRN>\n"
    "<STMTTRN>\n<TRNTYPE>CREDIT\n<DTPOSTED>20260520\n<TRNAMT>1000.00\n<FITID>202605200001\n"
    "<NAME>Example Employer Inc\n<MEMO>Payroll May\n</STMTTRN>\n"
    "</BANKTRANLIST>\n<LEDGERBAL>\n<BALAMT>2987.66\n<DTASOF>20260531120000[-5:EST]\n</LEDGERBAL>\n"
    "<AVAILBAL>\n<BALAMT>2900.00\n<DTASOF>20260531\n</AVAILBAL>\n</STMTRS>\n</STMTTRNRS>\n"
    "</BANKMSGSRSV1>\n</OFX>\n"
)

# OFX 2.x, a credit card in Canadian dollars: XML, one purchase billed in US dollars, one payment.
OFX2_CARD = (
    '<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n'
    '<?OFX OFXHEADER="200" VERSION="220" SECURITY="NONE" OLDFILEUID="NONE" NEWFILEUID="NONE"?>\n'
    "<OFX>\n"
    "  <SIGNONMSGSRSV1><SONRS><STATUS><CODE>0</CODE><SEVERITY>INFO</SEVERITY></STATUS>"
    "<DTSERVER>20260603</DTSERVER><LANGUAGE>ENG</LANGUAGE></SONRS></SIGNONMSGSRSV1>\n"
    "  <CREDITCARDMSGSRSV1>\n    <CCSTMTTRNRS>\n      <TRNUID>1</TRNUID>\n"
    "      <STATUS><CODE>0</CODE><SEVERITY>INFO</SEVERITY></STATUS>\n"
    "      <CCSTMTRS>\n        <CURDEF>CAD</CURDEF>\n"
    "        <CCACCTFROM><ACCTID>XXXXXXXXXXXX4321</ACCTID></CCACCTFROM>\n"
    "        <BANKTRANLIST>\n          <DTSTART>20260501</DTSTART><DTEND>20260531</DTEND>\n"
    "          <STMTTRN><TRNTYPE>DEBIT</TRNTYPE><DTPOSTED>20260514000000.000[-4:EDT]</DTPOSTED>"
    "<TRNAMT>-45.10</TRNAMT><FITID>CC-0001</FITID><NAME>Hardware &amp; Garden</NAME></STMTTRN>\n"
    "          <STMTTRN><TRNTYPE>DEBIT</TRNTYPE><DTPOSTED>20260518</DTPOSTED><TRNAMT>-20.00</TRNAMT>"
    "<FITID>CC-0002</FITID><NAME>Online Books</NAME>"
    "<CURRENCY><CURRATE>1.37</CURRATE><CURSYM>USD</CURSYM></CURRENCY></STMTTRN>\n"
    "          <STMTTRN><TRNTYPE>CREDIT</TRNTYPE><DTPOSTED>20260525</DTPOSTED><TRNAMT>150.00</TRNAMT>"
    "<FITID>CC-0003</FITID><NAME>Payment - thank you</NAME></STMTTRN>\n"
    "        </BANKTRANLIST>\n"
    "        <LEDGERBAL><BALAMT>-315.10</BALAMT><DTASOF>20260531</DTASOF></LEDGERBAL>\n"
    "      </CCSTMTRS>\n    </CCSTMTTRNRS>\n  </CREDITCARDMSGSRSV1>\n</OFX>\n"
)

# QFX, as Quicken's Web Connect download writes it: OFX 1.x with `INTU.` tags, all on one line.
QFX = _HEADER_1X + (
    "<OFX><SIGNONMSGSRSV1><SONRS><STATUS><CODE>0<SEVERITY>INFO</STATUS>"
    "<DTSERVER>20260601083000.000[-7:MST]<LANGUAGE>ENG<FI><ORG>Example Credit Union<FID>12345</FI>"
    "<INTU.BID>12345<INTU.USERID>USER0001</SONRS></SIGNONMSGSRSV1>"
    "<BANKMSGSRSV1><STMTTRNRS><TRNUID>0<STATUS><CODE>0<SEVERITY>INFO</STATUS><STMTRS><CURDEF>USD"
    "<BANKACCTFROM><BANKID>000000001<ACCTID>555000111<ACCTTYPE>SAVINGS</BANKACCTFROM>"
    "<BANKTRANLIST><DTSTART>20260501<DTEND>20260531"
    "<STMTTRN><TRNTYPE>XFER<DTPOSTED>20260503<TRNAMT>-250.00<FITID>QFX-7001<NAME>Transfer to checking"
    "</STMTTRN>"
    "<STMTTRN><TRNTYPE>INT<DTPOSTED>20260531<TRNAMT>1.23<FITID>QFX-7002<NAME>Interest paid</STMTTRN>"
    "</BANKTRANLIST><LEDGERBAL><BALAMT>5001.23<DTASOF>20260531</LEDGERBAL></STMTRS></STMTTRNRS>"
    "</BANKMSGSRSV1></OFX>"
)

_OWN_IBAN = "NL91ABNA0417164300"
_OTHER_IBAN = "NL22RABO0111111111"


def _ofx1(*statements: str) -> str:
    """An OFX 1.x file holding the statement bodies given, each in a transaction wrapper of its own."""
    wrapped = "".join(f"<STMTTRNRS><TRNUID>{n}<STMTRS>{body}</STMTRS></STMTTRNRS>" for n, body in enumerate(statements))
    return _HEADER_1X + f"<OFX><BANKMSGSRSV1>{wrapped}</BANKMSGSRSV1></OFX>"


def _statement(account: str, *entries: str, currency: str = "EUR") -> str:
    return (
        f"<CURDEF>{currency}<BANKACCTFROM><BANKID>0000<ACCTID>{account}<ACCTTYPE>CHECKING</BANKACCTFROM>"
        f"<BANKTRANLIST><DTSTART>20260501<DTEND>20260531{''.join(entries)}</BANKTRANLIST>"
    )


def _entry(fitid: str, posted: str, amount: str, name: str, *extra: str) -> str:
    return (
        f"<STMTTRN><TRNTYPE>OTHER<DTPOSTED>{posted}<TRNAMT>{amount}<FITID>{fitid}<NAME>{name}"
        f"{''.join(extra)}</STMTTRN>"
    )


def _read(text: str) -> ParsedBankStatement:
    """What the dialog's check runs: the reader that claims the file, through the factory."""
    return BankImporterFactory().parse_text(text)


# ── The three samples: OFX 1.x, OFX 2.x and QFX ──────────────────────────────────────────────────


def test_an_ofx_1_bank_statement_reads_to_its_rows() -> None:
    parsed = _read(OFX1_BANK)
    assert parsed.bank_key == "ofx"
    assert parsed.account_iban is None, "an account number that is not an IBAN is never called one"
    assert parsed.account_number == "1234567890"
    assert parsed.skipped == []
    coffee, salary = parsed.transactions
    assert (coffee.booking_date, coffee.transaction_date) == (date(2026, 5, 12), date(2026, 5, 11))
    assert coffee.amount == Decimal("-12.34")
    assert (coffee.currency, coffee.counterparty_name, coffee.description_raw) == (
        "USD",
        "Corner Coffee",
        "Card purchase 1234",
    )
    assert (salary.booking_date, salary.transaction_date) == (date(2026, 5, 20), None)
    assert salary.amount == pytest.approx(1000.0)
    assert salary.counterparty_name == "Example Employer Inc"
    assert [row.line_number for row in parsed.transactions] == [1, 2]


def test_the_ledger_balance_is_read_as_the_statements_closing_balance() -> None:
    """`LEDGERBAL` is the balance the statement closes on, on the day it names; `AVAILBAL` is not."""
    bank = _read(OFX1_BANK).closing_balance
    assert bank is not None
    assert (bank.amount, bank.as_of) == (Decimal("2987.66"), date(2026, 5, 31))
    card = _read(OFX2_CARD).closing_balance
    assert card is not None
    assert (card.amount, card.as_of) == (Decimal("-315.10"), date(2026, 5, 31))
    no_balance = _ofx1(_statement("1234", _entry("F1", "20260502", "-1.00", "Shop")))
    assert _read(no_balance).closing_balance is None


def test_an_ofx_2_card_statement_reads_to_its_rows() -> None:
    parsed = _read(OFX2_CARD)
    assert parsed.bank_key == "ofx_card", "the dialog makes a card of the account it creates from it"
    assert (parsed.account_iban, parsed.account_number) == (None, "XXXXXXXXXXXX4321")
    assert parsed.skipped == []
    hardware, books, payment = parsed.transactions
    assert hardware.booking_date == date(2026, 5, 14), "the bank's own day, never shifted by its zone"
    assert hardware.amount == Decimal("-45.10")
    assert (hardware.counterparty_name, hardware.currency) == ("Hardware & Garden", "CAD")
    # A <CURRENCY> aggregate says the row's amount is in that currency, not in the statement's.
    assert (books.amount, books.currency) == (pytest.approx(-20.0), "USD")
    assert payment.amount == pytest.approx(150.0)
    assert payment.description_raw == "Payment - thank you"


def test_a_qfx_file_reads_as_the_same_shape() -> None:
    parsed = _read(QFX)
    assert (parsed.bank_key, parsed.account_number) == ("ofx", "555000111")
    assert parsed.skipped == []
    out, interest = parsed.transactions
    assert (out.booking_date, out.amount, out.counterparty_name) == (
        date(2026, 5, 3),
        pytest.approx(-250.0),
        "Transfer to checking",
    )
    assert (interest.booking_date, interest.amount) == (date(2026, 5, 31), Decimal("1.23"))


def test_an_account_named_by_its_iban_and_a_counterparty_account_are_read() -> None:
    text = _ofx1(
        _statement(
            _OWN_IBAN,
            _entry(
                "F1", "20260502", "-75.00", "Landlord",
                f"<BANKACCTTO><BANKID>RABO<ACCTID>{_OTHER_IBAN}<ACCTTYPE>CHECKING</BANKACCTTO><MEMO>Rent May",
            ),
        )
    )
    parsed = _read(text)
    assert (parsed.account_iban, parsed.account_number) == (_OWN_IBAN, None)
    [rent] = parsed.transactions
    assert (rent.counterparty_iban, rent.currency, rent.description_raw) == (_OTHER_IBAN, "EUR", "Rent May")


@pytest.mark.parametrize(
    "posted",
    [
        "20260512",
        "20260512120000",
        "20260512120000.000",
        "20260512120000[-5:EST]",
        "20260512235959.999[+5.30:IST]",
        "20260512000000 [0:GMT]",
        "20260512120000[-3]",
    ],
)
def test_every_ofx_datetime_form_reads_its_booking_day(posted: str) -> None:
    [row] = _read(_ofx1(_statement("1234", _entry("F1", posted, "-1.00", "Shop")))).transactions
    assert row.booking_date == date(2026, 5, 12)


@pytest.mark.parametrize(("printed", "value"), [("-200,00", -200.0), ("           -200,00", -200.0), ("12,5", 12.5)])
def test_a_comma_before_the_cents_reads_as_the_spec_allows(printed: str, value: float) -> None:
    """The OFX specification (3.2.9) marks the fraction with "a decimal point or comma", and a real
    export does so: Santander Brazil's, `<TRNAMT>           -200,00` (ofxparse issue #83)."""
    [row] = _read(_ofx1(_statement("1234", _entry("F1", "20260502", printed, "Shop")))).transactions
    assert row.amount == pytest.approx(value)


@pytest.mark.parametrize(
    ("printed", "why"),
    [
        ("1,234.56", "can be read two ways"),
        ("1.234,56", "can be read two ways"),
        ("-1,234", "can be read two ways"),
        ("12x", "is not a number"),
        ("NaN", "is not a number"),
        ("inf", "is not a number"),
        ("1e999", "is not a number"),
        ("", "No amount"),
    ],
)
def test_an_amount_it_cannot_read_is_skipped_with_a_sentence_without_the_figure(printed: str, why: str) -> None:
    text = _ofx1(
        _statement(
            "1234",
            _entry("F1", "20260502", printed, "Unreadable"),
            _entry("F2", "20260503", "-2.00", "Readable"),
        )
    )
    parsed = _read(text)
    assert [row.counterparty_name for row in parsed.transactions] == ["Readable"]
    [sentence] = parsed.skipped
    assert sentence.startswith("entry 1: ")
    assert why in sentence
    assert printed.strip() == "" or printed.strip() not in sentence, "never the entry's own text"


@pytest.mark.parametrize("posted", ["20261340", "2026-05-12", "00000000", "20260230", "20260512996699", ""])
def test_a_booking_date_it_cannot_read_is_skipped_with_a_sentence(posted: str) -> None:
    text = _ofx1(
        _statement("1234", _entry("F1", posted, "-1.00", "Unreadable"), _entry("F2", "20260503", "-2.00", "Readable"))
    )
    parsed = _read(text)
    assert [row.counterparty_name for row in parsed.transactions] == ["Readable"]
    [sentence] = parsed.skipped
    assert sentence.startswith("entry 1: ")
    assert "booking date" in sentence
    assert not posted or posted not in sentence


def test_a_correction_of_an_earlier_entry_is_skipped_rather_than_booked_as_a_payment() -> None:
    """`CORRECTACTION` replaces or deletes the entry `CORRECTFITID` names; booked as a row of its own
    it would count a payment twice or keep one the bank took back."""
    text = _ofx1(
        _statement(
            "1234",
            _entry("F1", "20260502", "-9.99", "Kept"),
            _entry("F2", "20260503", "-9.99", "Correction", "<CORRECTFITID>F1<CORRECTACTION>DELETE"),
        )
    )
    parsed = _read(text)
    assert [row.counterparty_name for row in parsed.transactions] == ["Kept"]
    [sentence] = parsed.skipped
    assert sentence.startswith("entry 2: ") and "correction" in sentence


def test_an_empty_leaf_the_file_leaves_open_is_an_empty_value() -> None:
    """`<MEMO>` with nothing after it and no closing tag is a memo without text, not an aggregate."""
    parsed = _read(_ofx1(_statement("1234", _entry("F1", "20260502", "-1.00", "Shop", "<MEMO>\n"))))
    [row] = parsed.transactions
    assert (row.counterparty_name, row.description_raw) == ("Shop", "Shop")


# ── Several statements in one file ───────────────────────────────────────────────────────────────


def test_several_statements_for_one_account_join_in_file_order() -> None:
    """Two statements of one account (two months, as some banks cut a download) are one account's rows."""
    text = _ofx1(
        _statement("1234", _entry("A1", "20260502", "-1.00", "April shop")),
        _statement("1234", _entry("B1", "20260602", "-2.00", "May shop"), _entry("B2", "20260603", "3.00", "Refund")),
    )
    parsed = _read(text)
    assert parsed.account_number == "1234"
    assert [row.counterparty_name for row in parsed.transactions] == ["April shop", "May shop", "Refund"]
    assert [row.line_number for row in parsed.transactions] == [1, 2, 3]


def test_a_file_with_statements_for_two_accounts_is_refused_with_a_sentence() -> None:
    """ONE FILE, ONE ACCOUNT, as CAMT.053 (#1348), MT940 (#1455) and CSV (#1620): the import books
    every row on the account the reader chose, so a second account's rows would land on it."""
    text = _ofx1(
        _statement("1111222233", _entry("A1", "20260502", "-1.00", "Shop")),
        _statement("4444555566", _entry("B1", "20260502", "-1.00", "Shop")),
    )
    with pytest.raises(ValueError, match="^This file contains two accounts. Export them separately from your bank.$") as refused:
        _read(text)
    assert "1111222233" not in str(refused.value) and "4444555566" not in str(refused.value)


# ── Files it cannot read: a sentence, never a library's words ────────────────────────────────────

_BROKEN = {
    "a header line that is not KEY:VALUE": OFX1_BANK.replace("SECURITY:NONE", "this is not a header"),
    "a header for another format": OFX1_BANK.replace("DATA:OFXSGML", "DATA:OFXXML"),
    "an SGML file cut in half": OFX1_BANK[: len(OFX1_BANK) // 2],
    "an XML file cut in half": OFX2_CARD[: len(OFX2_CARD) // 2],
    "a closing tag that closes nothing open": OFX1_BANK.replace("</BANKACCTFROM>", "</CCACCTFROM>"),
    "a tag that is not a tag": OFX1_BANK.replace("<NAME>Corner Coffee", "<NAME>Corner < Coffee"),
    "text after the end of the document": OFX1_BANK + "<OFX></OFX>",
    "no statement at all": _HEADER_1X + "<OFX><SIGNONMSGSRSV1><SONRS><STATUS><CODE>0<SEVERITY>INFO"
    "</STATUS></SONRS></SIGNONMSGSRSV1></OFX>",
    "a statement without a list of transactions": _ofx1("<CURDEF>USD<BANKACCTFROM><ACCTID>1234"
    "</BANKACCTFROM><LEDGERBAL><BALAMT>1.00<DTASOF>20260531</LEDGERBAL>"),
    "an XML entity declaration": OFX2_CARD.replace(
        "<OFX>", '<!DOCTYPE OFX [<!ENTITY e "x">]>\n<OFX>', 1
    ).replace("Online Books", "&e;"),
    "an OFX 2 instruction without its version": OFX2_CARD.replace('OFXHEADER="200" VERSION="220"', 'VERSION="220"'),
}


@pytest.mark.parametrize("broken", list(_BROKEN), ids=list(_BROKEN))
def test_a_file_it_cannot_read_is_the_readers_own_refusal(broken: str) -> None:
    with pytest.raises(ValueError) as refused:
        _read(_BROKEN[broken])
    assert type(refused.value) is ValueError, f"a library's refusal got through: {refused.value!r}"
    assert "OFX" in str(refused.value)


@pytest.mark.parametrize("broken", list(_BROKEN), ids=list(_BROKEN))
async def test_the_dialogs_check_answers_a_file_it_cannot_read_with_a_422_and_its_reason(
    client: AsyncClient, broken: str
) -> None:
    upload = {"file": ("statement.ofx", _BROKEN[broken].encode("utf-8"), "application/x-ofx")}
    response = await client.post(_PREFLIGHT, files=upload)
    assert response.status_code == 422, response.text
    assert "OFX" in response.json()["detail"]


# ── Through the dialog: the check, the commit, twice, and the undo ───────────────────────────────


async def _account(db: AsyncSession, account_id: str, number: str, currency: str = "USD") -> None:
    db.add(
        Account(
            id=account_id, iban=number, name=account_id, balance=0.0, currency=currency,
            is_active=True, is_manual=True, manual_account_kind="checking",
        )
    )
    await db.commit()


async def _rows(db: AsyncSession, account_id: str) -> list[Transaction]:
    result = await db.execute(
        select(Transaction)
        .where(Transaction.account_id == account_id)
        .execution_options(populate_existing=True)
    )
    return list(result.scalars().all())


async def _preflight(client: AsyncClient, name: str, text: str, account_id: str | None = None) -> dict:
    response = await client.post(
        _PREFLIGHT,
        data={"target_account_id": account_id} if account_id else {},
        files={"file": (name, text.encode("utf-8"), "application/x-ofx")},
    )
    assert response.status_code == 200, response.text
    return response.json()


async def _import(client: AsyncClient, account_id: str, name: str, text: str) -> dict:
    """The dialog with every row ticked, as the reader sends it after the check."""
    preview = await _preflight(client, name, text, account_id)
    response = await client.post(
        _COMMIT,
        data={
            "target_account_id": account_id,
            "selected_tokens_json": json.dumps([row["import_token"] for row in preview["rows"]]),
        },
        files={"file": (name, text.encode("utf-8"), "application/x-ofx")},
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize(
    ("name", "text", "number", "rows"),
    [
        pytest.param("statement.ofx", OFX1_BANK, "1234567890", 2, id="ofx1"),
        pytest.param("card.ofx", OFX2_CARD, "XXXXXXXXXXXX4321", 3, id="ofx2"),
        pytest.param("download.qfx", QFX, "555000111", 2, id="qfx"),
    ],
)
async def test_the_dialogs_check_reads_the_file_and_links_the_account_that_carries_its_number(
    client: AsyncClient, db_session: AsyncSession, name: str, text: str, number: str, rows: int
) -> None:
    await _account(db_session, "acc_ofx", number)
    body = await _preflight(client, name, text)
    assert body["total_rows"] == rows
    assert body["skipped_entries"] == []
    resolution = body["account_resolution"]
    assert resolution["detected_account_number"] == number
    assert resolution["matched_account_id"] == "acc_ofx"
    assert all(row["amount"] is not None for row in body["rows"])


async def test_a_file_imported_twice_lands_once(client: AsyncClient, db_session: AsyncSession) -> None:
    await _account(db_session, "acc_twice", "1234567890")
    first = await _import(client, "acc_twice", "statement.ofx", OFX1_BANK)
    assert (first["imported"], first["already_imported"]) == (2, 0)

    again = await _preflight(client, "statement.ofx", OFX1_BANK, "acc_twice")
    assert [row["already_imported"] for row in again["rows"]] == [True, True]
    second = await _import(client, "acc_twice", "statement.ofx", OFX1_BANK)
    assert (second["imported"], second["already_imported"]) == (0, 2)

    rows = await _rows(db_session, "acc_twice")
    assert len(rows) == 2
    assert sorted(row.amount for row in rows) == [pytest.approx(-12.34), pytest.approx(1000.0)]
    assert {row.currency for row in rows} == {"USD"}
    assert all(row.source_line_hash for row in rows)


async def test_the_key_is_the_banks_fitid_so_a_second_export_with_other_words_lands_once(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A later download of the same month names the payees differently; the bank's id is the same."""
    await _account(db_session, "acc_fitid", "1234567890")
    await _import(client, "acc_fitid", "may.ofx", OFX1_BANK)
    reworded = OFX1_BANK.replace("Corner Coffee", "CORNER COFFEE #12").replace("Payroll May", "PAYROLL")
    second = await _import(client, "acc_fitid", "may-again.ofx", reworded)
    assert (second["imported"], second["already_imported"]) == (0, 2)
    assert len(await _rows(db_session, "acc_fitid")) == 2


async def test_an_import_is_undone_and_the_same_file_brings_it_back(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _account(db_session, "acc_undo_ofx", "555000111")
    first = await _import(client, "acc_undo_ofx", "download.qfx", QFX)
    undone = await client.post(f"/api/v1/transactions/import/runs/{first['import_run_id']}/undo")
    assert undone.status_code == 200, undone.text
    assert [row for row in await _rows(db_session, "acc_undo_ofx") if row.duplicate_of_id is None] == []

    again = await _preflight(client, "download.qfx", QFX, "acc_undo_ofx")
    assert not any(row["already_imported"] for row in again["rows"])
    await _import(client, "acc_undo_ofx", "download.qfx", QFX)
    rows = await _rows(db_session, "acc_undo_ofx")
    assert len(rows) == 2, "brought back, not written a second time"
    assert all(row.duplicate_of_id is None for row in rows)


async def test_a_card_row_keeps_the_currency_it_was_billed_in(client: AsyncClient, db_session: AsyncSession) -> None:
    await _account(db_session, "acc_card", "XXXXXXXXXXXX4321", currency="CAD")
    await _import(client, "acc_card", "card.ofx", OFX2_CARD)
    rows = sorted(await _rows(db_session, "acc_card"), key=lambda row: row.booking_date)
    assert [(row.amount, row.currency) for row in rows] == [
        (pytest.approx(-45.10), "CAD"),
        (pytest.approx(-20.0), "USD"),
        (pytest.approx(150.0), "CAD"),
    ]
