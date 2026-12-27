"""CAMT.053 and MT940 parse in one place, and the dialog path reads them (#102).

WHAT THIS PINS. The two parsers lived inside `endpoints/transactions.py` and built ORM rows, so
only the one-step route could read the formats the dialog's file picker advertised. The lift puts
them in `services/statement_formats.py` as functions of text that return `BankStatementTransaction`;
the one-step route adapts them to rows through `statement_rows_to_transactions`. What must not
move is the ids and the re-import keys, on every install that imported before the lift — so the
first test holds the service's rows against the endpoint's own parsers, field by field, on the
samples the import suite already trusts. It runs free, before AND after the applyscript: before,
it compares two implementations; after, it compares one with itself and still says the rows are
what they were, because the expected values are written down below.

THE CONTRACT IS STRICT. The endpoint's own copies leave by applyscript (`endpoints/transactions.py`
is the money-path guard's); until then the test that says they are gone carries `xfail(strict=True)`.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import transactions as txn_endpoints
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import statement_formats as sf
from app.services.bank_importers import ParsedBankStatement
from app.services.bank_statement_import import make_import_entry_reference
from scripts import _repair_backup
from tests.test_transactions_import import _CAMT053_SAMPLE, _MT940_DUPLICATE_PAIR, _MT940_SAMPLE

# APPLY-102 LIFTED THE PARSERS OUT OF THE ENDPOINT on this commit. Until then this name was a strict
# xfail; now it passes the test through and it is the permanent test.
until_applyscript_102 = pytest.mark.filterwarnings("default")

ACCOUNT = "acc_lift"


def _shape(txn: object) -> tuple[object, ...]:
    return tuple(
        getattr(txn, name)
        for name in (
            "id",
            "account_id",
            "booking_date",
            "amount",
            "currency",
            "source_line_hash",
            "counterparty_name",
            "counterparty_iban",
            "description",
            "is_manual_override",
            "is_internal_transfer",
        )
    )


@pytest.mark.parametrize(
    ("label", "parse_endpoint", "parse_service"),
    [
        (
            "camt053",
            lambda: txn_endpoints._parse_camt053(_CAMT053_SAMPLE, ACCOUNT),
            lambda: sf.parse_camt053(_CAMT053_SAMPLE),
        ),
        (
            "mt940",
            lambda: txn_endpoints._parse_mt940(_MT940_SAMPLE.encode("utf-8"), ACCOUNT),
            lambda: sf.parse_mt940(_MT940_SAMPLE),
        ),
        (
            "mt940 with two identical entries",
            lambda: txn_endpoints._parse_mt940(_MT940_DUPLICATE_PAIR.encode("utf-8"), ACCOUNT),
            lambda: sf.parse_mt940(_MT940_DUPLICATE_PAIR),
        ),
    ],
)
def test_the_service_yields_the_rows_the_endpoint_yields(label, parse_endpoint, parse_service) -> None:
    expected_rows, expected_errors = parse_endpoint()[:2]
    parsed, errors = parse_service()
    rows = sf.statement_rows_to_transactions(parsed.transactions, ACCOUNT)
    assert errors == expected_errors, label
    assert [_shape(r) for r in rows] == [_shape(r) for r in expected_rows], label
    assert len(rows) > 0, label


def test_the_ids_and_keys_are_the_ones_installs_already_carry() -> None:
    """Written down, so a later change to either side is a change to every ledger's re-import."""
    parsed, _ = sf.parse_camt053(_CAMT053_SAMPLE)
    rows = sf.statement_rows_to_transactions(parsed.transactions, ACCOUNT)
    assert [r.id for r in rows] == [
        f"imp_{hashlib.sha256((ACCOUNT + 'REF001').encode()).hexdigest()[:24]}",
        f"imp_{hashlib.sha256((ACCOUNT + 'REF002').encode()).hexdigest()[:24]}",
    ]
    assert parsed.account_iban == "NL01BANK0123456789"
    assert parsed.bank_key == "camt053"

    parsed_mt, _ = sf.parse_mt940(_MT940_SAMPLE)
    rows_mt = sf.statement_rows_to_transactions(parsed_mt.transactions, ACCOUNT)
    assert parsed_mt.account_iban == "NL91ABNA0417164300"
    assert [r.id for r in rows_mt] == [
        sf.import_txn_id(ACCOUNT, r.booking_date, Decimal(repr(r.amount)), r.counterparty_iban, r.counterparty_name, r.description)
        for r in rows_mt
    ]
    assert rows_mt[0].counterparty_name == "Coffee Shop" and rows_mt[0].amount == -12.5


def test_the_statement_rows_carry_what_the_dialog_reads() -> None:
    parsed, _ = sf.parse_mt940(_MT940_SAMPLE)
    row = parsed.transactions[0]
    assert (row.line_number, row.merchant_clean, row.currency) == (1, "Coffee Shop", "EUR")
    assert row.raw_line, "the source-line key needs the entry's own text"
    assert row.evidence.parse_strategy == "mt940"
    assert sf.is_mt940(_MT940_SAMPLE) and not sf.is_mt940(_CAMT053_SAMPLE)
    assert sf.is_camt053(_CAMT053_SAMPLE) and not sf.is_camt053(_MT940_SAMPLE)
    assert sf.count_camt053_entries(_CAMT053_SAMPLE) == 2
    assert sf.count_camt053_entries("<not xml") == 0


@until_applyscript_102
def test_the_endpoint_no_longer_carries_its_own_parsers() -> None:
    assert not hasattr(txn_endpoints, "_camt053_find")
    assert not hasattr(txn_endpoints, "_drop_dot_decimal_entries")
    assert txn_endpoints._import_txn_id is sf.import_txn_id


# ── #1962: an entry read with the wrong sign or on the wrong day ─────────────────────────────────
# Every entry below is invented. Each case read wrong until #1962.


def _camt(*entries: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02">\n'
        "  <BkToCstmrStmt>\n    <Stmt>\n"
        "      <Acct><Id><IBAN>NL01BANK0123456789</IBAN></Id><Ccy>EUR</Ccy></Acct>\n"
        + "".join(entries)
        + "    </Stmt>\n  </BkToCstmrStmt>\n</Document>\n"
    )


def _entry(amount: str = "12.50", mark: str = "<CdtDbtInd>DBIT</CdtDbtInd>", extra: str = "") -> str:
    return (
        f'      <Ntry>\n        <Amt Ccy="EUR">{amount}</Amt>\n        {mark}\n        {extra}\n'
        "        <BookgDt><Dt>2026-05-15</Dt></BookgDt>\n      </Ntry>\n"
    )


_SALARY = _entry("2500.00", "<CdtDbtInd>CRDT</CdtDbtInd>")


def test_a_negative_camt_amount_is_skipped_with_a_sentence() -> None:
    """A CAMT.053 amount is never negative: the mark gives the direction. "-12.50" beside DBIT was
    negated once more and came in as money in."""
    parsed, errors = sf.parse_camt053(_camt(_entry("-12.50"), _SALARY))
    assert [r.amount for r in parsed.transactions] == [2500.0]
    assert errors == [{"row": 1, "message": sf.CAMT053_NEGATIVE_AMOUNT}]


@pytest.mark.parametrize(
    "mark", ["", "<CdtDbtInd></CdtDbtInd>", "<CdtDbtInd>XXXX</CdtDbtInd>"], ids=["none", "empty", "unknown"]
)
def test_a_camt_entry_without_a_credit_or_debit_mark_is_skipped(mark: str) -> None:
    """Anything but CRDT was booked as a debit, a missing mark included."""
    parsed, errors = sf.parse_camt053(_camt(_entry(mark=mark), _SALARY))
    assert [r.amount for r in parsed.transactions] == [2500.0]
    assert errors == [{"row": 1, "message": sf.CAMT053_NO_DIRECTION}]


@pytest.mark.parametrize(("mark", "amount"), [("crdt", 12.5), (" dbit ", -12.5)])
def test_a_camt_mark_in_small_letters_is_read(mark: str, amount: float) -> None:
    parsed, errors = sf.parse_camt053(_camt(_entry(mark=f"<CdtDbtInd>{mark}</CdtDbtInd>")))
    assert ([r.amount for r in parsed.transactions], errors) == ([amount], [])


@pytest.mark.parametrize(
    ("status", "booked"),
    [
        ("<Sts>PDNG</Sts>", False),
        ("<Sts><Cd>PDNG</Cd></Sts>", False),
        ("<Sts>INFO</Sts>", False),
        ("<Sts>BOOK</Sts>", True),
        ("<Sts><Cd>BOOK</Cd></Sts>", True),
    ],
)
def test_a_pending_camt_entry_is_not_imported_as_booked(status: str, booked: bool) -> None:
    parsed, errors = sf.parse_camt053(_camt(_entry(extra=status), _SALARY))
    assert [r.amount for r in parsed.transactions] == ([-12.5, 2500.0] if booked else [2500.0])
    assert errors == ([] if booked else [{"row": 1, "message": sf.CAMT053_NOT_BOOKED}])


# Booked on 18 May, valued on 15 May: CAMT.053 with the booking day as a date and time, MT940 with
# the entry date beside the value date. Both read the value date until #1962.
_CAMT_BOOKED_LATER = """<?xml version="1.0" encoding="UTF-8"?>
<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02">
  <BkToCstmrStmt>
    <Stmt>
      <Acct><Id><IBAN>NL01BANK0123456789</IBAN></Id><Ccy>EUR</Ccy></Acct>
      <Ntry>
        <Amt Ccy="EUR">12.50</Amt>
        <CdtDbtInd>DBIT</CdtDbtInd>
        <BookgDt><DtTm>2026-05-18T09:30:00+02:00</DtTm></BookgDt>
        <ValDt><Dt>2026-05-15</Dt></ValDt>
        <NtryDtls><TxDtls><RltdPties><Cdtr><Nm>Coffee Shop</Nm></Cdtr></RltdPties>
        <RmtInf><Ustrd>Coffee beans</Ustrd></RmtInf></TxDtls></NtryDtls>
      </Ntry>
    </Stmt>
  </BkToCstmrStmt>
</Document>
"""
_MT940_BOOKED_LATER = (
    ":20:STARTUMS\r\n"
    ":25:NL91ABNA0417164300\r\n"
    ":28C:00001/001\r\n"
    ":60F:C260501EUR1000,00\r\n"
    ":61:2605150518D12,50NTRFNONREF//REF001\r\n"
    ":86:/TRTP/SEPA OVERBOEKING/IBAN/NL22RABO0111111111/BIC/RABONL2U"
    "/NAME/Coffee Shop/REMI/Coffee beans\r\n"
    ":62F:C260518EUR987,50\r\n"
    "-"
)
# What the code before #1962 gave these two files on ACCOUNT, written down on that code: the row's
# id, its re-import key, and the import dialog's id. A ledger that imported either file carries them.
_BEFORE_THE_FIX = {
    "mt940": (
        "imp_87636e1f932d974011edd761",
        "7954c8b56df45913d036cbcfed5d4a67f2cbd089f3e4627c9e6f7822306ccb6a",
        "imp_stmt_d29176973417c0f60c976d65",
    ),
    "camt053": (
        "imp_9e30a4c3bc7d5653efc150dc",
        "299dd3b0eab6d8563543110e149c0c6b8c3fc3fcf2ca4ddc2dc8f63c1e437274",
        "imp_stmt_41ca6562d59d6f2bd5518382",
    ),
}
_BOOKED_LATER = {"mt940": _MT940_BOOKED_LATER, "camt053": _CAMT_BOOKED_LATER}


def _parse(label: str) -> tuple[ParsedBankStatement, list[dict[str, object]]]:
    text = _BOOKED_LATER[label]
    return sf.parse_mt940(text) if label == "mt940" else sf.parse_camt053(text)


@pytest.mark.parametrize("label", ["mt940", "camt053"])
def test_a_row_is_booked_on_the_banks_booking_day(label: str) -> None:
    parsed, errors = _parse(label)
    assert errors == []
    assert [(r.booking_date, r.amount) for r in parsed.transactions] == [(date(2026, 5, 18), -12.5)]


@pytest.mark.parametrize("label", ["mt940", "camt053"])
def test_a_row_booked_later_keeps_the_id_and_the_key_it_was_imported_under(label: str) -> None:
    """THE KEY STABILITY. A file imported before #1962 must still be recognised: the id and the
    re-import key stay on the day the import read before, on both routes."""
    parsed, _ = _parse(label)
    (row,) = sf.statement_rows_to_transactions(parsed.transactions, ACCOUNT)
    one_step_id, key, dialog_id = _BEFORE_THE_FIX[label]
    assert (row.booking_date, row.id, row.source_line_hash) == (date(2026, 5, 18), one_step_id, key)
    assert make_import_entry_reference(ACCOUNT, parsed.transactions[0]) == dialog_id


async def _ledger_that_imported(
    db: AsyncSession, label: str, *, keyed: bool, row_id: str | None = None, day: date = date(2026, 5, 15)
) -> None:
    """The row the import wrote before #1962: on the value date, under the id and key of then."""
    one_step_id, key, _ = _BEFORE_THE_FIX[label]
    db.add(Account(id=ACCOUNT, name="Lift", iban="NL01BANK0123456789", balance=0.0, currency="EUR"))
    db.add(
        Transaction(
            id=row_id or one_step_id,
            account_id=ACCOUNT,
            booking_date=day,
            amount=-12.5,
            currency="EUR",
            counterparty_name="Coffee Shop",
            description="Coffee beans",
            source_line_hash=key if keyed else None,
        )
    )
    await db.commit()


@pytest.mark.parametrize("label", ["mt940", "camt053"])
async def test_a_file_imported_before_the_fix_is_recognised_on_both_routes(
    client: AsyncClient, db_session: AsyncSession, label: str
) -> None:
    await _ledger_that_imported(db_session, label, keyed=True)
    payload = _BOOKED_LATER[label].encode("utf-8")

    review = await client.post(
        "/api/v1/transactions/import/bank/preflight",
        files={"file": (f"statement.{label}", payload, "text/plain")},
        data={"target_account_id": ACCOUNT},
    )
    assert review.status_code == 200, review.text
    assert [row["already_imported"] for row in review.json()["rows"]] == [True]

    one_step = await client.post(
        "/api/v1/transactions/import",
        data={"account_id": ACCOUNT},
        files={"file": (f"statement.{label}", payload, "text/plain")},
    )
    assert one_step.status_code == 200, one_step.text
    assert (one_step.json()["imported"], one_step.json()["duplicates"]) == (0, 1)


@pytest.mark.parametrize("label", ["mt940", "camt053"])
async def test_an_unkeyed_row_imported_before_the_fix_takes_the_key_of_then(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, label: str
) -> None:
    """The duplicates screen's keys (#1546) match a row by its day: the day it was imported on."""
    await _ledger_that_imported(db_session, label, keyed=False)
    monkeypatch.setattr(_repair_backup, "take_repair_backup", lambda _url, _tag: tmp_path / "copy.db")

    written = await client.post(
        "/api/v1/transactions/import/keys",
        files={"file": (f"statement.{label}", _BOOKED_LATER[label].encode("utf-8"), "text/plain")},
        data={"account_id": ACCOUNT},
    )
    assert written.status_code == 200, written.text
    assert written.json()["written"] == 1
    key = (await db_session.execute(select(Transaction.source_line_hash))).scalar_one()
    assert key == _BEFORE_THE_FIX[label][1]


@pytest.mark.parametrize("label", ["mt940", "camt053"])
async def test_a_row_imported_since_the_fix_does_not_hand_its_key_to_a_stranger(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, label: str
) -> None:
    """#2101: the row an import since #1962 wrote stands on the booking day under the key of the
    value date, where an unrelated row of the same amount stood unkeyed. The screen planned that key
    onto it, and the write broke the unique index after the copy: a 500."""
    await _ledger_that_imported(db_session, label, keyed=True, day=date(2026, 5, 18))
    db_session.add(
        Transaction(id="other", account_id=ACCOUNT, booking_date=date(2026, 5, 15), amount=-12.5, currency="EUR")
    )
    await db_session.commit()
    monkeypatch.setattr(_repair_backup, "take_repair_backup", lambda _url, _tag: tmp_path / "copy.db")
    file = {"file": (f"statement.{label}", _BOOKED_LATER[label].encode("utf-8"), "text/plain")}

    plan = await client.post("/api/v1/transactions/import/keys/plan", files=file, data={"account_id": ACCOUNT})
    assert plan.status_code == 200, plan.text
    assert (plan.json()["rows_to_key"], plan.json()["groups_already_keyed"]) == (0, 1)
    written = await client.post("/api/v1/transactions/import/keys", files=file, data={"account_id": ACCOUNT})
    assert written.status_code == 200, written.text
    assert written.json()["written"] == 0
    assert (await db_session.get(Transaction, "other")).source_line_hash is None


async def _import(client: AsyncClient, name: str, payload: bytes, route: str) -> tuple[list[bool], int]:
    """The file through one route, every row ticked: the preview's flags (the dialog's) and how many
    rows the import wrote and hid as a second copy."""
    file = {"file": (name, payload, "text/plain")}
    if route == "one-step":
        done = await client.post("/api/v1/transactions/import", data={"account_id": ACCOUNT}, files=file)
        assert done.status_code == 200, done.text
        return [], done.json()["marked_duplicate"]
    review = await client.post(
        "/api/v1/transactions/import/bank/preflight", data={"target_account_id": ACCOUNT}, files=file
    )
    assert review.status_code == 200, review.text
    rows = review.json()["rows"]
    tokens = json.dumps([row["import_token"] for row in rows])
    done = await client.post(
        "/api/v1/transactions/import/bank/commit",
        data={"target_account_id": ACCOUNT, "selected_tokens_json": tokens},
        files=file,
    )
    assert done.status_code == 200, done.text
    return [row["potential_duplicate"] for row in rows], done.json()["marked_duplicate"]


async def _visible(db: AsyncSession) -> list[tuple[str, date]]:
    query = select(Transaction.id, Transaction.booking_date).where(Transaction.duplicate_of_id.is_(None))
    return sorted((str(txn_id), day) for txn_id, day in (await db.execute(query)).all())


@pytest.mark.parametrize("label", ["mt940", "camt053"])
@pytest.mark.parametrize("route", ["dialog", "one-step"])
async def test_an_unkeyed_row_under_another_id_is_still_the_same_booking(
    client: AsyncClient, db_session: AsyncSession, label: str, route: str
) -> None:
    """A row imported before the re-import key (#849) and never stamped has no key, and under the
    other route's id, or the dialog's id from another export, no id this file gives. Only the
    same-booking check can know it, and it stands on the value day: three days from the booking day
    and before the file's first. It is hidden as the same booking, not written beside it."""
    other_id = _BEFORE_THE_FIX[label][2 if route == "one-step" else 0]
    await _ledger_that_imported(db_session, label, keyed=False, row_id=other_id)

    flags, marked = await _import(client, f"statement.{label}", _BOOKED_LATER[label].encode("utf-8"), route)

    assert flags == ([] if route == "one-step" else [True])
    assert marked == 1
    assert await _visible(db_session) == [(other_id, date(2026, 5, 15))]


# Two coffees valued on 16 May, the first booked that day, the second on the 19th.
_MT940_TWO_COFFEES = _MT940_BOOKED_LATER.replace(
    ":61:2605150518D12,50NTRFNONREF//REF001\r\n",
    ":61:2605160516D12,50NTRFNONREF//REF001\r\n",
).replace(
    ":62F:",
    ":61:2605160519D12,50NTRFNONREF//REF002\r\n"
    ":86:/TRTP/SEPA OVERBOEKING/IBAN/NL22RABO0111111111/BIC/RABONL2U"
    "/NAME/Coffee Shop/REMI/Coffee beans\r\n:62F:",
).replace(":62F:C260518EUR987,50", ":62F:C260519EUR975,00")


@pytest.mark.parametrize("route", ["dialog", "one-step"])
async def test_a_row_taken_on_the_booking_day_is_not_taken_again_on_the_day_before(
    client: AsyncClient, db_session: AsyncSession, route: str
) -> None:
    """One row for one line (#1577), across the two days the check reads. The ledger's one coffee of
    16 May is the first line's, on its booking day; the second line, booked on the 19th and read on
    the 16th before #1962, is a second coffee and is written beside it."""
    await _ledger_that_imported(db_session, "mt940", keyed=False, row_id="imp_one_coffee", day=date(2026, 5, 16))

    flags, marked = await _import(client, "statement.sta", _MT940_TWO_COFFEES.encode("utf-8"), route)

    assert flags == ([] if route == "one-step" else [True, False])
    assert marked == 1
    assert sorted(day for _, day in await _visible(db_session)) == [date(2026, 5, 16), date(2026, 5, 19)]


@pytest.mark.parametrize("account", ["NL91ABNA0417164300EUR", "NL91ABNA0417164300 EUR"])
def test_a_currency_behind_the_mt940_account_is_not_part_of_it(account: str) -> None:
    parsed, _ = sf.parse_mt940(_MT940_SAMPLE.replace(":25:NL91ABNA0417164300", f":25:{account}"))
    assert parsed.account_iban == "NL91ABNA0417164300"


# ── #1971: one file holding two statements for one account ──────────────────────────────────────
# A bank that exports a period as a statement per day writes two `<Stmt>` for one account. The same
# coffee on both days, with no `NtryRef`, is two entries, each the first of its statement.
_TWO_STATEMENTS = _camt(_entry()).replace(
    "    </Stmt>\n",
    "    </Stmt>\n    <Stmt>\n      <Acct><Id><IBAN>NL01BANK0123456789</IBAN></Id><Ccy>EUR</Ccy></Acct>\n"
    + _entry()
    + "    </Stmt>\n",
)


def test_the_entries_of_a_files_second_statement_count_on_from_the_first() -> None:
    """The line numbers ran from one in every statement, so the second statement's first entry
    shared its number, and with it the dialog's id, with the first statement's."""
    parsed, errors = sf.parse_camt053(_TWO_STATEMENTS)
    assert errors == []
    assert [row.line_number for row in parsed.transactions] == [1, 2]
    first, second = parsed.transactions
    assert make_import_entry_reference(ACCOUNT, first) != make_import_entry_reference(ACCOUNT, second)


async def test_an_entry_repeated_in_a_second_statement_is_imported_and_counted(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Both coffees are written and both are counted: the second overwrote the first at the commit,
    and the panel said one."""
    db_session.add(Account(id=ACCOUNT, name="Lift", iban="NL01BANK0123456789", balance=0.0, currency="EUR"))
    await db_session.commit()
    file = {"file": ("statement.xml", _TWO_STATEMENTS.encode("utf-8"), "text/xml")}

    review = await client.post(
        "/api/v1/transactions/import/bank/preflight", data={"target_account_id": ACCOUNT}, files=file
    )
    assert review.status_code == 200, review.text
    tokens = [row["import_token"] for row in review.json()["rows"]]
    assert len(set(tokens)) == 2, "each entry has a token of its own"

    done = await client.post(
        "/api/v1/transactions/import/bank/commit",
        data={"target_account_id": ACCOUNT, "selected_tokens_json": json.dumps(tokens)},
        files=file,
    )
    assert done.status_code == 200, done.text
    assert done.json()["imported"] == 2
    assert len(await _visible(db_session)) == 2
