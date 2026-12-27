"""Six statement shapes that were read wrong or not at all (#2023).

WHAT WAS WRONG.
  * bunq and ING's English export head the counterparty's IBAN "Counterparty", and that column
    was read as the name, before "Name" or "Name / Description"; the IBAN stayed empty. A synced
    copy of an imported payment was then never known as the same booking, and counted twice.
  * Rabobank heads the counterparty's IBAN "Tegenrekening IBAN/BBAN" and writes the description
    over "Omschrijving-1" to "-3": no alias named them, so a transfer to an own account counted as
    spending and every description was empty.
  * A CSV with 0.00 in the unused one of its two amount columns imported nothing: each row was
    "both the debit and the credit column hold an amount".
  * A CSV with ":20:" in its first 64 characters (a time such as 09:20:15) was refused as MT940.
  * A CAMT.053 file in another encoding than UTF-8, declared so, was read twice over: the text the
    reader had decoded was encoded to UTF-8 again and parsed under the file's own declaration, so
    "Café" became "CafÃ©".
  * The preflight's row cap counted the rows it could read: a file of unreadable rows answered 200
    with every one of them listed.

THE KEY OF THEN. A CSV row's re-import key is made of its cells, which none of this moves. A CAMT.053
entry without the bank's reference is keyed on its own XML, which the encoding fix moves: such an
entry keeps the key it was imported under, read as the import read it before, so a file imported
before is still known. The keys and ids below were written down on the code before the fix.
"""
from __future__ import annotations

import json
from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import transactions as txn_endpoints
from app.core.money import to_float_for_unconverted
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import statement_formats as sf
from app.services.bank_importers import BankImporterFactory, GenericCsvParser
from app.services.statement_text import decode_statement

pytestmark = pytest.mark.asyncio

ACCOUNT = "acc_2023"
#: The counterparty's account in every file below, and the IBAN a synced copy carries.
SHOP_IBAN = "NL91ABNA0417164300"
SAVINGS_IBAN = "NL22RABO0111111111"

# Header rows as the banks write them; every row under them is invented.
BUNQ = (
    '"Date";"Interest Date";"Amount";"Account";"Counterparty";"Name";"Description"\n'
    f'"2026-05-12";"2026-05-12";"-25,00";"NL01BUNQ0123456789";"{SHOP_IBAN}";"Albert Heijn 1234";"Boodschappen"\n'
    '"2026-05-13";"2026-05-13";"-3,50";"NL01BUNQ0123456789";"";"Coffee Corner";"Card payment"\n'
)
ING_ENGLISH = (
    '"Date";"Name / Description";"Account";"Counterparty";"Code";"Debit/credit";"Amount (EUR)";'
    '"Transaction type";"Notifications";"Resulting balance";"Tag"\n'
    '"20260512";"Albert Heijn 1234";"NL01INGB0001234567";"";"BA";"Debit";"25,00";"Payment terminal";'
    '"Card sequence no.: 001 12/05/2026 10:21 Transaction: A1B2C3";"975,00";""\n'
    f'"20260513";"J. Jansen";"NL01INGB0001234567";"{SHOP_IBAN}";"GT";"Credit";"100,00";"Online Banking";'
    f'"Name: J. Jansen Description: Rent share IBAN: {SHOP_IBAN}";"1075,00";""\n'
)
RABOBANK = (
    '"IBAN/BBAN","Munt","BIC","Volgnr","Datum","Rentedatum","Bedrag","Saldo na trn",'
    '"Tegenrekening IBAN/BBAN","Naam tegenpartij","Naam uiteindelijke partij",'
    '"Naam initiërende partij","BIC tegenpartij","Code","Batch ID","Transactiereferentie",'
    '"Machtigingskenmerk","Incassant ID","Betalingskenmerk","Omschrijving-1","Omschrijving-2",'
    '"Omschrijving-3","Reden retour","Oorspr bedrag","Oorspr munt","Koers"\n'
    '"NL11RABO0123456789","EUR","RABONL2U","000000000000007001","2026-05-12","2026-05-12",'
    f'"-500,00","+1.500,00","{SAVINGS_IBAN}","Mijn Spaarrekening","","","RABONL2U","tb","","","","","",'
    '"Sparen voor","de vakantie","","","","",""\n'
    '"NL11RABO0123456789","EUR","RABONL2U","000000000000007002","2026-05-13","2026-05-13",'
    f'"-9,99","+1.490,01","{SHOP_IBAN}","Netflix International B.V.","","","ABNANL2A","id","","","","","",'
    '"Netflix monthly plan","","","","","",""\n'
)
CSV_FILES = {"bunq": BUNQ, "ing-english": ING_ENGLISH, "rabobank": RABOBANK}

#: (amount, counterparty name, counterparty IBAN, description) per row, as each file means them.
READ_RIGHT = {
    "bunq": [
        (-25.0, "Albert Heijn 1234", SHOP_IBAN, "Boodschappen"),
        (-3.5, "Coffee Corner", None, "Card payment"),
    ],
    "ing-english": [
        (-25.0, "Albert Heijn 1234", None, "Card sequence no.: 001 12/05/2026 10:21 Transaction: A1B2C3"),
        (100.0, "J. Jansen", SHOP_IBAN, f"Name: J. Jansen Description: Rent share IBAN: {SHOP_IBAN}"),
    ],
    "rabobank": [
        (-500.0, "Mijn Spaarrekening", SAVINGS_IBAN, "Sparen voor de vakantie"),
        (-9.99, "Netflix International B.V.", SHOP_IBAN, "Netflix monthly plan"),
    ],
}


async def _seed(db: AsyncSession, *, iban: str = "NL01BANK0123456789") -> None:
    db.add(Account(id=ACCOUNT, name="Import Target", iban=iban, balance=0.0, currency="EUR", is_manual=True))
    await db.commit()


async def _preflight(client: AsyncClient, name: str, payload: bytes):
    return await client.post(
        "/api/v1/transactions/import/bank/preflight",
        files={"file": (name, payload, "text/plain")},
        data={"target_account_id": ACCOUNT},
    )


async def _commit(client: AsyncClient, name: str, payload: bytes, tokens: list[str]):
    return await client.post(
        "/api/v1/transactions/import/bank/commit",
        files={"file": (name, payload, "text/plain")},
        data={"target_account_id": ACCOUNT, "selected_tokens_json": json.dumps(tokens)},
    )


async def _one_step(client: AsyncClient, name: str, payload: bytes):
    return await client.post(
        "/api/v1/transactions/import",
        files={"file": (name, payload, "text/plain")},
        data={"account_id": ACCOUNT},
    )


async def _stored(db: AsyncSession) -> list[tuple[float, str | None, str | None, str | None]]:
    query = select(
        Transaction.amount, Transaction.counterparty_name, Transaction.counterparty_iban, Transaction.description
    ).order_by(Transaction.booking_date)
    return [tuple(row) for row in (await db.execute(query)).all()]


# ── bunq, ING (English) and Rabobank, by their real headers ──────────────────────────────────


@pytest.mark.parametrize("bank", list(CSV_FILES))
def test_each_banks_columns_are_read_as_the_bank_means_them(bank: str) -> None:
    parser = BankImporterFactory().detect_parser(CSV_FILES[bank])
    assert isinstance(parser, GenericCsvParser)
    parsed = parser.parse(CSV_FILES[bank])
    assert parsed.skipped == []
    assert [
        # The row's amount is exact since #1852; the table holds the float the ledger stores of it.
        (to_float_for_unconverted(row.amount), row.counterparty_name, row.counterparty_iban, row.description_raw)
        for row in parsed.transactions
    ] == READ_RIGHT[bank]


@pytest.mark.parametrize("bank", list(CSV_FILES))
async def test_the_one_step_route_reads_each_bank_as_the_dialog_does(
    client: AsyncClient, db_session: AsyncSession, bank: str
) -> None:
    await _seed(db_session)
    done = await _one_step(client, f"{bank}.csv", CSV_FILES[bank].encode("utf-8"))
    assert done.status_code == 200, done.text
    assert done.json()["errors"] == []
    assert await _stored(db_session) == READ_RIGHT[bank]


def test_a_counterparty_column_of_names_is_still_the_name() -> None:
    """Only a column whose cells are IBANs is read as the IBAN: one of names stays the name."""
    parsed = GenericCsvParser().parse("Date,Amount,Counterparty\n2026-05-12,-25.00,Albert Heijn 1234\n")
    assert [(row.counterparty_name, row.counterparty_iban) for row in parsed.transactions] == [
        ("Albert Heijn 1234", None)
    ]


def test_a_counterparty_column_that_mixes_ibans_with_text_does_not_win_the_name() -> None:
    """A column holding an IBAN in one row and other text in the next is no IBAN column, and a name
    column without any IBAN is the name before it."""
    mixed = BUNQ.replace('"";"Coffee Corner"', '"Card payment";"Coffee Corner"')
    parsed = GenericCsvParser().parse(mixed)
    assert [(row.counterparty_name, row.counterparty_iban) for row in parsed.transactions] == [
        ("Albert Heijn 1234", None),
        ("Coffee Corner", None),
    ]


def test_a_name_shaped_like_an_iban_stays_the_name() -> None:
    """A shop's branch fits an IBAN's shape ("AH 1234 Amsterdam"): only cells whose check digits
    hold make a column of IBANs, so these names are kept and no IBAN is made up."""
    parsed = GenericCsvParser().parse(
        "Datum;Bedrag;Naam\n12-05-2026;-25,00;AH 1234 Amsterdam\n12-05-2026;-4,10;NS 1234 Station Utrecht\n"
    )
    assert [(row.counterparty_name, row.counterparty_iban) for row in parsed.transactions] == [
        ("AH 1234 Amsterdam", None),
        ("NS 1234 Station Utrecht", None),
    ]


@pytest.mark.parametrize("route", ["dialog", "one-step"])
async def test_a_synced_copy_of_a_payment_to_an_iban_shaped_name_is_the_same_booking(
    client: AsyncClient, db_session: AsyncSession, route: str
) -> None:
    """The money half: the name is kept, so the payment the bank link brought is known on both routes."""
    await _seed(db_session)
    db_session.add(
        Transaction(
            id="eb_ah", account_id=ACCOUNT, booking_date=date(2026, 5, 12), amount=-5.0,
            currency="EUR", counterparty_name="AH 1234 AMSTERDAM", counterparty_iban=None,
        )
    )
    await db_session.commit()
    payload = b"Date,Amount,Name\n2026-05-12,-5.00,AH 1234 Amsterdam\n"
    if route == "dialog":
        review = await _preflight(client, "bank.csv", payload)
        assert review.status_code == 200, review.text
        rows = review.json()["rows"]
        assert [(row["counterparty_name"], row["potential_duplicate"]) for row in rows] == [
            ("AH 1234 Amsterdam", True)
        ]
        return
    done = await _one_step(client, "bank.csv", payload)
    assert done.status_code == 200, done.text
    assert done.json()["marked_duplicate"] == 1
    query = select(
        Transaction.counterparty_name, Transaction.counterparty_iban, Transaction.duplicate_of_id
    ).where(Transaction.id != "eb_ah")
    assert [tuple(row) for row in (await db_session.execute(query)).all()] == [
        ("AH 1234 Amsterdam", None, "eb_ah")
    ]


#: What the bank link delivers for the same payments, before the file is imported.
_SYNCED = {
    "bunq": [(date(2026, 5, 12), -25.0, "ALBERT HEIJN 1234 AMSTERDAM", SHOP_IBAN)],
    "ing-english": [
        (date(2026, 5, 12), -25.0, "Albert Heijn 1234", None),
        (date(2026, 5, 13), 100.0, "Jansen", SHOP_IBAN),
    ],
}


@pytest.mark.parametrize("bank", list(_SYNCED))
async def test_a_synced_copy_of_a_row_in_the_file_is_known_as_the_same_booking(
    client: AsyncClient, db_session: AsyncSession, bank: str
) -> None:
    """The money half of the IBAN column: the review flags each row the bank link already brought."""
    await _seed(db_session)
    for n, (day, amount, name, iban) in enumerate(_SYNCED[bank]):
        db_session.add(
            Transaction(
                id=f"eb_{bank}_{n}", account_id=ACCOUNT, booking_date=day, amount=amount,
                currency="EUR", counterparty_name=name, counterparty_iban=iban,
            )
        )
    await db_session.commit()

    review = await _preflight(client, f"{bank}.csv", CSV_FILES[bank].encode("utf-8"))
    assert review.status_code == 200, review.text
    flags = [row["potential_duplicate"] for row in review.json()["rows"]]
    assert flags == ([True, False] if bank == "bunq" else [True, True])


#: Each row as the code before #2023 wrote it on ACCOUNT through the one-step route, written down on
#: that code: (id, re-import key, counterparty name, counterparty IBAN, description). The dialog's
#: key was the same. A ledger that imported one of the files carries them.
_CSV_BEFORE_THE_FIX = {
    "bunq": [
        ("imp_edba30222875c86aa6fe2312", "b3a9dff1575557ea65ed8f9530df75db4e2f03ca5146bf545aa304aa70a32db4",
         SHOP_IBAN, None, "Boodschappen"),
        ("imp_da3c76df557f49c6bf12651f", "39ae76d3d22a7f24d81362b0b5779f70aa9076da28df0e2e91ee3caee5991ec2",
         None, None, "Card payment"),
    ],
    "ing-english": [
        ("imp_7587e38e4817cf792d0a1279", "ba2d99a6c1267775e286c0a522df74091ba5a68bbb5258d1e8fe6fae619241c5",
         None, None, None),
        ("imp_c8f9d47e6e35d133b8a7627d", "a46fd684d07e82a4137e4fa290365c6fb974ad09524fb3363f84c41ae97819e5",
         SHOP_IBAN, None, None),
    ],
    "rabobank": [
        ("imp_d5fee60df2342776fd35e2b1", "33aad59ca8e4351ecfc5e9731b90a999b92aecdd4b839031b9bb567fcfadda09",
         "Mijn Spaarrekening", None, None),
        ("imp_47659762dc5f7151b86fe238", "141ba8fdfdc30be4e0eb40fdafe52eda7bc5be4fa76b04f3ea9e0eafebf2cf74",
         "Netflix International B.V.", None, None),
    ],
}


@pytest.mark.parametrize("bank", list(CSV_FILES))
async def test_a_csv_file_imported_before_the_fix_is_recognised_on_both_routes(
    client: AsyncClient, db_session: AsyncSession, bank: str
) -> None:
    """A CSV row's key is its cells, which reading a column another way does not move."""
    await _seed(db_session)
    for (row_id, key, name, iban, description), (amount, *_), day in zip(
        _CSV_BEFORE_THE_FIX[bank], READ_RIGHT[bank], (date(2026, 5, 12), date(2026, 5, 13)), strict=True
    ):
        db_session.add(
            Transaction(
                id=row_id, account_id=ACCOUNT, booking_date=day, amount=amount, currency="EUR",
                counterparty_name=name, counterparty_iban=iban, description=description, source_line_hash=key,
            )
        )
    await db_session.commit()
    payload = CSV_FILES[bank].encode("utf-8")

    review = await _preflight(client, f"{bank}.csv", payload)
    assert review.status_code == 200, review.text
    assert [row["already_imported"] for row in review.json()["rows"]] == [True, True]
    done = await _one_step(client, f"{bank}.csv", payload)
    assert done.status_code == 200, done.text
    assert (done.json()["imported"], done.json()["duplicates"]) == (0, 2)


async def test_a_rabobank_transfer_to_an_own_account_is_a_transfer(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session, iban="NL11RABO0123456789")
    db_session.add(
        Account(
            id="acc_2023_savings", name="Savings", iban=SAVINGS_IBAN, balance=1000.0, currency="EUR",
            is_manual=True, is_own_account=True,
        )
    )
    await db_session.commit()
    payload = RABOBANK.encode("utf-8")

    review = await _preflight(client, "rabobank.csv", payload)
    assert review.status_code == 200, review.text
    done = await _commit(client, "rabobank.csv", payload, [row["import_token"] for row in review.json()["rows"]])
    assert done.status_code == 200, done.text

    query = select(Transaction.amount, Transaction.is_internal_transfer).order_by(Transaction.booking_date)
    assert [tuple(row) for row in (await db_session.execute(query)).all()] == [(-500.0, True), (-9.99, False)]


# ── A zero in the unused one of two amount columns ──────────────────────────────────────────

_ZERO_BESIDE = {
    "english": "Date,Description,Paid out,Paid in\n2026-03-01,Coffee,3.50,0.00\n2026-03-02,Salary,0.00,2500.00\n",
    "dutch": "Datum;Omschrijving;Bedrag af;Bedrag bij\n01-03-2026;Coffee;3,50;0,00\n02-03-2026;Salary;0;2500,00\n",
}


@pytest.mark.parametrize("shape", list(_ZERO_BESIDE))
async def test_a_zero_in_the_unused_amount_column_is_an_empty_cell(
    client: AsyncClient, db_session: AsyncSession, shape: str
) -> None:
    parsed = GenericCsvParser().parse(_ZERO_BESIDE[shape])
    assert (parsed.skipped, [row.amount for row in parsed.transactions]) == ([], [-3.5, 2500.0])

    await _seed(db_session)
    done = await _one_step(client, "bank.csv", _ZERO_BESIDE[shape].encode("utf-8"))
    assert done.status_code == 200, done.text
    assert done.json()["errors"] == []
    assert [amount for amount, *_ in await _stored(db_session)] == [-3.5, 2500.0]


def test_a_zero_in_both_amount_columns_is_still_refused() -> None:
    """Two zeros name no column the money went through: refused as before, never a guess."""
    parsed = GenericCsvParser().parse("Date,Description,Debit,Credit\n2026-03-01,Nothing,0.00,0.00\n")
    assert (len(parsed.skipped), parsed.transactions) == (1, [])


# ── A time such as 09:20:15 ─────────────────────────────────────────────────────────────────

_TIME_HOLDING_20 = "Date,Time,Amount,Description\n2026-04-03,09:20:15,-5.00,Coffee\n"


async def test_a_time_holding_20_does_not_make_a_csv_look_like_mt940(client: AsyncClient, db_session: AsyncSession) -> None:
    assert GenericCsvParser.matches(_TIME_HOLDING_20)
    assert isinstance(BankImporterFactory().detect_parser(_TIME_HOLDING_20), GenericCsvParser)

    await _seed(db_session)
    review = await _preflight(client, "bank.csv", _TIME_HOLDING_20.encode("utf-8"))
    assert review.status_code == 200, review.text
    assert [row["amount"] for row in review.json()["rows"]] == [-5.0]


def test_a_statement_that_starts_with_the_mt940_tag_is_still_not_a_csv() -> None:
    assert not GenericCsvParser.matches(":20:STARTUMS\n:25:NL01BANK0123456789\nDate,Amount\n")


# ── A CAMT.053 file in the encoding its declaration names ───────────────────────────────────

_CAMT_NAME, _CAMT_TEXT = "Café Müller", "Crème brûlée"


def _camt(encoding: str) -> bytes:
    """One entry without the bank's reference, in `encoding` and declared so."""
    return (
        f'<?xml version="1.0" encoding="{encoding}"?>\n'
        '<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02"><BkToCstmrStmt><Stmt>'
        "<Acct><Id><IBAN>NL01BANK0123456789</IBAN></Id><Ccy>EUR</Ccy></Acct>"
        '<Ntry><Amt Ccy="EUR">4.20</Amt><CdtDbtInd>DBIT</CdtDbtInd><BookgDt><Dt>2026-05-16</Dt></BookgDt>'
        f"<NtryDtls><TxDtls><RltdPties><Cdtr><Nm>{_CAMT_NAME}</Nm></Cdtr>"
        f"<CdtrAcct><Id><IBAN>{SAVINGS_IBAN}</IBAN></Id></CdtrAcct></RltdPties>"
        f"<RmtInf><Ustrd>{_CAMT_TEXT}</Ustrd></RmtInf></TxDtls></NtryDtls></Ntry>"
        "</Stmt></BkToCstmrStmt></Document>\n"
    ).encode(encoding)


_ENCODINGS = ["ISO-8859-1", "windows-1252"]
#: What the code before #2023 gave the entry on ACCOUNT, written down on that code: the one-step
#: route's id, the re-import key both routes make, and the import dialog's id.
_CAMT_BEFORE_THE_FIX = dict.fromkeys(
    _ENCODINGS,
    (
        "imp_af1d74118ef44c0db758687f",
        "a4ec575c58c2aa824272fa75936792849351b95cf51d3f78fd2acc468c630edb",
        "imp_stmt_67de92f5b7a6a0b95ff77944",
    ),
)


@pytest.mark.parametrize("encoding", _ENCODINGS)
async def test_a_camt_file_reads_its_names_in_the_encoding_it_declares(
    client: AsyncClient, db_session: AsyncSession, encoding: str
) -> None:
    parsed, errors = sf.parse_camt053(decode_statement(_camt(encoding)))
    assert errors == []
    assert [(row.counterparty_name, row.description_raw) for row in parsed.transactions] == [(_CAMT_NAME, _CAMT_TEXT)]

    await _seed(db_session)
    review = await _preflight(client, "statement.xml", _camt(encoding))
    assert review.status_code == 200, review.text
    assert [row["counterparty_name"] for row in review.json()["rows"]] == [_CAMT_NAME]
    done = await _one_step(client, "statement.xml", _camt(encoding))
    assert done.status_code == 200, done.text
    assert await _stored(db_session) == [(-4.2, _CAMT_NAME, SAVINGS_IBAN, _CAMT_TEXT)]


@pytest.mark.parametrize("encoding", _ENCODINGS)
def test_a_camt_entry_keeps_the_key_it_was_imported_under(encoding: str) -> None:
    parsed, _ = sf.parse_camt053(decode_statement(_camt(encoding)))
    (row,) = sf.statement_rows_to_transactions(parsed.transactions, ACCOUNT)
    assert row.source_line_hash == _CAMT_BEFORE_THE_FIX[encoding][1]
    assert row.counterparty_name == _CAMT_NAME


@pytest.mark.parametrize("encoding", _ENCODINGS)
async def test_a_camt_file_imported_before_the_fix_is_recognised_on_both_routes(
    client: AsyncClient, db_session: AsyncSession, encoding: str
) -> None:
    one_step_id, key, _ = _CAMT_BEFORE_THE_FIX[encoding]
    await _seed(db_session)
    db_session.add(
        Transaction(
            id=one_step_id, account_id=ACCOUNT, booking_date=date(2026, 5, 16), amount=-4.2, currency="EUR",
            counterparty_name="CafÃ© MÃ¼ller", counterparty_iban=SAVINGS_IBAN, source_line_hash=key,
        )
    )
    await db_session.commit()

    review = await _preflight(client, "statement.xml", _camt(encoding))
    assert review.status_code == 200, review.text
    assert [row["already_imported"] for row in review.json()["rows"]] == [True]
    done = await _one_step(client, "statement.xml", _camt(encoding))
    assert done.status_code == 200, done.text
    assert (done.json()["imported"], done.json()["duplicates"]) == (0, 1)


@pytest.mark.parametrize("route", ["dialog", "one-step"])
async def test_an_unkeyed_camt_row_of_then_is_still_the_same_booking(
    client: AsyncClient, db_session: AsyncSession, route: str
) -> None:
    """A row written before the re-import key, under an id the file no longer gives: the same-booking
    check knows it by the counterparty's IBAN, and the new row is hidden as its copy."""
    await _seed(db_session)
    db_session.add(
        Transaction(
            id="imp_written_before_the_key", account_id=ACCOUNT, booking_date=date(2026, 5, 16), amount=-4.2,
            currency="EUR", counterparty_name="CafÃ© MÃ¼ller", counterparty_iban=SAVINGS_IBAN,
        )
    )
    await db_session.commit()
    payload = _camt("ISO-8859-1")

    if route == "one-step":
        done = await _one_step(client, "statement.xml", payload)
    else:
        review = await _preflight(client, "statement.xml", payload)
        assert [row["potential_duplicate"] for row in review.json()["rows"]] == [True]
        done = await _commit(client, "statement.xml", payload, [row["import_token"] for row in review.json()["rows"]])
    assert done.status_code == 200, done.text
    assert done.json()["marked_duplicate"] == 1
    visible = select(Transaction.id).where(Transaction.duplicate_of_id.is_(None))
    assert (await db_session.execute(visible)).scalars().all() == ["imp_written_before_the_key"]


# ── The preflight's row cap counts every row ────────────────────────────────────────────────

_TWO_READ_TWO_NOT = "Date,Amount,Description\n2026-05-12,-1.00,a\nnot a date,-2.00,b\n2026-05-13,-3.00,c\nnor this,-4.00,d\n"


@pytest.mark.parametrize("route", ["preflight", "commit"])
async def test_the_row_cap_counts_the_rows_that_could_not_be_read(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, route: str
) -> None:
    """Two readable rows and two unreadable ones are four rows: over a cap of three."""
    monkeypatch.setattr(txn_endpoints, "_IMPORT_MAX_ROWS", 3)
    await _seed(db_session)
    payload = _TWO_READ_TWO_NOT.encode("utf-8")
    sent = await (_preflight(client, "bank.csv", payload) if route == "preflight" else _commit(client, "bank.csv", payload, []))
    assert sent.status_code == 413, sent.text


async def test_a_file_at_the_cap_is_reviewed(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(txn_endpoints, "_IMPORT_MAX_ROWS", 4)
    await _seed(db_session)
    review = await _preflight(client, "bank.csv", _TWO_READ_TWO_NOT.encode("utf-8"))
    assert review.status_code == 200, review.text
    assert (review.json()["total_rows"], len(review.json()["skipped_entries"])) == (2, 2)
