"""An import never makes a duplicate (#1455): the owner's rule of 24 September 2026, one test per acceptance line.

WHAT THIS PINS. The same file imported twice was already refused (the source-line key of #794, the
bank's own id). The same booking from a SECOND source was not: a statement after a sync, a sync
after a statement, a CSV and then the CAMT.053 of the same month, a month's PDF and then the
quarter's, a pending payment the bank books under a new id. One check on the server now stands at
every door (`services/same_booking.py`): certainly the same is skipped as before; probably the same
is written and marked as a duplicate of the row that was there (ADR-0013's `duplicate_of_id`,
reversible), and the answer says how many. Marked and said, not asked: the owner's decision.

THE EDGE CASE COMES FIRST, by the owner's word: two real payments of EUR 2.50 at one bakery on one
day are two rows, from every source and across sources. A check that hid one of them would do more
harm than the duplicates it exists to stop.

The dialog's half of "another account chosen" (it asks again, and never falls back to the first
account) is held by `import-transactions-dialog.test.tsx`; the server's half is here.
"""
from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Sequence
from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services import sync_service
from app.services.statement_formats import parse_mt940
from tests.sync_harness import run_sync, wire_balance

pytestmark = pytest.mark.asyncio

#: (booking date, signed amount as a file writes it, counterparty, counterparty IBAN or None)
Booking = tuple[str, str, str, str | None]
Route = Callable[[AsyncClient, str, str, bytes, str], Awaitable[dict]]

COFFEE: Booking = ("2026-05-12", "-12.34", "Coffee Shop", "NL22RABO0111111111")
BAKER: Booking = ("2026-05-15", "-2.50", "Bakker Jansen", None)
SALARY: Booking = ("2026-05-20", "1000.00", "Employer BV", "NL33INGB0222222222")
KIOSK_APRIL: Booking = ("2026-04-03", "-3.10", "Kiosk", None)
KIOSK_JUNE: Booking = ("2026-06-02", "-3.10", "Kiosk", None)
MAY = [COFFEE, BAKER, BAKER, SALARY]
#: A PDF's bytes do not matter here: its text layer is the test's own, handed to the reader.
PDF = b"%PDF-1.7\n"
PDF_READER = "app.services.bank_statement_import.extract_text_from_document_bytes"


# ── the sources, each writing the same bookings its own way ──────────────────────────────────────


def _csv(rows: Sequence[Booking]) -> bytes:
    """Another bank's CSV: the one-step route reads it, and so does the dialog's generic parser."""
    lines = ["booking_date,amount,counterparty_name,counterparty_iban,description"]
    lines += [f"{day},{amount},{name},{iban or ''},{name}" for day, amount, name, iban in rows]
    return ("\n".join(lines) + "\n").encode()


def _camt(iban: str, rows: Sequence[Booking]) -> bytes:
    """A CAMT.053 statement: other ids, other keys, other text for the same bookings."""
    entries = []
    for n, (day, amount, name, party_iban) in enumerate(rows, start=1):
        credit = not amount.startswith("-")
        party, party_account = ("Dbtr", "DbtrAcct") if credit else ("Cdtr", "CdtrAcct")
        account = (
            f"<{party_account}><Id><IBAN>{party_iban}</IBAN></Id></{party_account}>" if party_iban else ""
        )
        entries.append(
            f'<Ntry><Amt Ccy="EUR">{amount.lstrip("-")}</Amt>'
            f"<CdtDbtInd>{'CRDT' if credit else 'DBIT'}</CdtDbtInd>"
            f"<BookgDt><Dt>{day}</Dt></BookgDt><NtryRef>REF-{n:03d}</NtryRef>"
            f"<NtryDtls><TxDtls><RltdPties><{party}><Nm>{name}</Nm></{party}>{account}</RltdPties>"
            f"<RmtInf><Ustrd>{name}</Ustrd></RmtInf></TxDtls></NtryDtls></Ntry>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02"><BkToCstmrStmt><Stmt>'
        f"<Acct><Id><IBAN>{iban}</IBAN></Id><Ccy>EUR</Ccy></Acct>{''.join(entries)}"
        "</Stmt></BkToCstmrStmt></Document>"
    ).encode()


def _mt940(iban: str, rows: Sequence[Booking]) -> bytes:
    """An MT940 statement of the same bookings."""
    lines = [":20:STARTUMS", f":25:{iban}", ":28C:00001/001", ":60F:C260501EUR1000,00"]
    for day, amount, name, party_iban in rows:
        mark = "D" if amount.startswith("-") else "C"
        value = amount.lstrip("-").replace(".", ",")
        lines.append(f":61:{day[2:4]}{day[5:7]}{day[8:10]}{day[5:7]}{day[8:10]}{mark}{value}NTRFNONREF")
        party = f"/IBAN/{party_iban}" if party_iban else ""
        lines.append(f":86:/TRTP/SEPA OVERBOEKING{party}/NAME/{name}/REMI/{name}")
    lines += [":62F:C260531EUR1000,00", "-"]
    return "\r\n".join(lines).encode()


def _abn(iban: str, lines: Sequence[str]) -> str:
    """The text layer of an ABN AMRO PDF statement."""
    return "\n".join(["ABN AMRO Rekeningoverzicht", f"IBAN: {iban}", *lines]) + "\n"


def _abn_line(booking: Booking) -> str:
    day, amount, name, _party_iban = booking
    on = f"{day[8:10]}-{day[5:7]}-{day[0:4]}"
    value = amount.lstrip("-").replace(".", ",")
    return f"{on} BEA {name} {value} AF" if amount.startswith("-") else f"{on} {name} {value} BIJ"


def _reader(texts: dict[str, str]):
    """The document reader, standing in: a PDF's text layer is the test's own; any other file is
    read as the text it is."""
    return lambda content, _type, name: texts[name] if name.endswith(".pdf") else content.decode("utf-8")


# ── the ledger and the doors ─────────────────────────────────────────────────────────────────────


async def _account(db: AsyncSession, account_id: str, iban: str) -> None:
    db.add(
        Account(
            id=account_id, iban=iban, name=account_id, balance=0.0, currency="EUR",
            is_active=True, is_manual=True, manual_account_kind="checking",
        )
    )
    await db.commit()


async def _rows(db: AsyncSession, account_id: str) -> list[Transaction]:
    result = await db.execute(
        select(Transaction)
        .where(Transaction.account_id == account_id)
        .order_by(Transaction.booking_date, Transaction.id)
        .execution_options(populate_existing=True)
    )
    return list(result.scalars().all())


async def _visible(db: AsyncSession, account_id: str) -> list[Transaction]:
    return [row for row in await _rows(db, account_id) if row.duplicate_of_id is None]


async def _one_step(client: AsyncClient, account_id: str, name: str, payload: bytes, content_type: str) -> dict:
    response = await client.post(
        "/api/v1/transactions/import",
        data={"account_id": account_id},
        files={"file": (name, payload, content_type)},
    )
    assert response.status_code == 200, response.text
    return response.json()


async def _preflight(client: AsyncClient, account_id: str, name: str, payload: bytes, content_type: str) -> dict:
    response = await client.post(
        "/api/v1/transactions/import/bank/preflight",
        data={"target_account_id": account_id},
        files={"file": (name, payload, content_type)},
    )
    assert response.status_code == 200, response.text
    return response.json()


async def _dialog(client: AsyncClient, account_id: str, name: str, payload: bytes, content_type: str) -> dict:
    """The dialog with every row ticked: the tick is display now, and the server is the guard."""
    preview = await _preflight(client, account_id, name, payload, content_type)
    response = await client.post(
        "/api/v1/transactions/import/bank/commit",
        data={
            "target_account_id": account_id,
            "selected_tokens_json": json.dumps([row["import_token"] for row in preview["rows"]]),
        },
        files={"file": (name, payload, content_type)},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _eb(ref: str, booking: Booking, *, status: str = "BOOK", day: str | None = None) -> dict:
    """One transaction as Enable Banking sends it."""
    booked_on, amount, name, party_iban = booking
    booked_on = day or booked_on
    credit = not amount.startswith("-")
    party, party_account = ("debtor", "debtor_account") if credit else ("creditor", "creditor_account")
    row: dict = {
        "entry_reference": ref,
        "status": status,
        "booking_date": booked_on,
        "value_date": booked_on,
        "transaction_amount": {"amount": amount.lstrip("-"), "currency": "EUR"},
        "credit_debit_indicator": "CRDT" if credit else "DBIT",
        party: {"name": name},
        "remittance_information": [name],
    }
    if party_iban:
        row[party_account] = {"iban": party_iban}
    return row


async def _sync(db: AsyncSession, uid: str, iban: str, *pages: list[dict]) -> None:
    """A real sync of one linked account, answered by the pages the test wrote."""
    account = {
        "uid": uid, "id": uid, "name": f"Rekening {uid}", "currency": "EUR",
        "cash_account_type": "CACC", "account_id": {"iban": iban},
    }
    await run_sync(db, [account], {uid: wire_balance("100.00")}, pages={uid: list(pages) or [[]]})


# ── one test per acceptance line, the real repeat first ─────────────────────────────────────────


async def test_two_real_payments_alike_on_one_day_stay_two_rows_from_every_source(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """THE EDGE CASE COMES FIRST (the owner, 24 September 2026). Two coffees of EUR 2.50 at one
    bakery on one day are two payments: every format brings them as two rows, and so does the bank.
    When a second source brings the same two, each stands for ONE of the two that were there; and a
    third alike in a later sync is a third payment."""
    twice = [BAKER, BAKER]
    monkeypatch.setattr(PDF_READER, _reader({"bakery.pdf": _abn("NL01TEST0014550104", [_abn_line(BAKER)] * 2)}))
    files: list[tuple[str, str, Route, str, bytes, str]] = [
        ("acc_rr_csv", "NL01TEST0014550101", _one_step, "bakery.csv", _csv(twice), "text/csv"),
        ("acc_rr_camt", "NL01TEST0014550102", _one_step, "bakery.xml", _camt("NL01TEST0014550102", twice), "application/xml"),
        ("acc_rr_mt940", "NL01TEST0014550103", _one_step, "bakery.sta", _mt940("NL01TEST0014550103", twice), "application/octet-stream"),
        ("acc_rr_pdf", "NL01TEST0014550104", _dialog, "bakery.pdf", PDF, "application/pdf"),
    ]
    for account_id, iban, route, name, payload, content_type in files:
        await _account(db_session, account_id, iban)
        body = await route(client, account_id, name, payload, content_type)
        assert (body["imported"], body["marked_duplicate"]) == (2, 0), name
        assert len(await _visible(db_session, account_id)) == 2, name

    # The bank: two bookings under two ids in one sync are two rows.
    await _sync(db_session, "acc-rr-bank", "NL01TEST0014550105", [_eb("rr-a", BAKER), _eb("rr-b", BAKER)])
    assert len(await _visible(db_session, "acc-rr-bank")) == 2

    # Across sources: the statement came first with its two, then the bank sends the same two.
    uid, iban = "acc-rr-both", "NL01TEST0014550106"
    await _sync(db_session, uid, iban)  # linked; the bank has sent nothing yet
    await _one_step(client, uid, "bakery.csv", _csv(twice), "text/csv")
    await _sync(db_session, uid, iban, [_eb("rr-1", BAKER), _eb("rr-2", BAKER)])
    hidden = {row.id: row.duplicate_of_id for row in await _rows(db_session, uid) if row.duplicate_of_id}
    assert set(hidden) == {"rr-1", "rr-2"}
    assert len(set(hidden.values())) == 2, "one statement row each, never both on one"
    assert len(await _visible(db_session, uid)) == 2

    # A third payment alike in the NEXT sync (the shape #847's repair still gets wrong) is a third
    # row: the statement's two are taken by the two bookings the bank sent before.
    await _sync(db_session, uid, iban, [_eb("rr-1", BAKER), _eb("rr-2", BAKER), _eb("rr-3", BAKER)])
    assert len(await _visible(db_session, uid)) == 3


async def test_the_same_file_twice_adds_nothing_in_any_format(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """CERTAINLY THE SAME: the second pass of a file writes 0 rows, in every format and through both
    routes, and marks nothing, because the key refused it before the second level was asked."""
    monkeypatch.setattr(PDF_READER, _reader({"may.pdf": _abn("NL01TEST0014550207", [_abn_line(b) for b in MAY])}))
    files: list[tuple[str, str, Route, str, bytes, str]] = [
        ("acc_twice_csv", "NL01TEST0014550201", _one_step, "may.csv", _csv(MAY), "text/csv"),
        ("acc_twice_camt", "NL01TEST0014550202", _one_step, "may.xml", _camt("NL01TEST0014550202", MAY), "application/xml"),
        ("acc_twice_mt940", "NL01TEST0014550203", _one_step, "may.sta", _mt940("NL01TEST0014550203", MAY), "application/octet-stream"),
        ("acc_twice_dcsv", "NL01TEST0014550204", _dialog, "may.csv", _csv(MAY), "text/csv"),
        ("acc_twice_dcamt", "NL01TEST0014550205", _dialog, "may.xml", _camt("NL01TEST0014550205", MAY), "application/xml"),
        ("acc_twice_dmt940", "NL01TEST0014550206", _dialog, "may.sta", _mt940("NL01TEST0014550206", MAY), "application/octet-stream"),
        ("acc_twice_pdf", "NL01TEST0014550207", _dialog, "may.pdf", PDF, "application/pdf"),
    ]
    for account_id, iban, route, name, payload, content_type in files:
        await _account(db_session, account_id, iban)
        first = await route(client, account_id, name, payload, content_type)
        assert first["imported"] == len(MAY), (account_id, first)
        again = await route(client, account_id, name, payload, content_type)
        assert (again["imported"], again["marked_duplicate"]) == (0, 0), (account_id, again)
        assert len(await _rows(db_session, account_id)) == len(MAY), account_id


async def test_a_csv_and_then_the_camt_of_the_same_period_make_no_duplicates(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Two formats of one statement: every key differs (the hash, the id, the text), so nothing
    noticed, not even afterwards. The CAMT's rows are written and each is marked as the CSV row it
    is; the two bakery lines take one bakery row each."""
    account_id, iban = "acc_csv_camt", "NL01TEST0014550301"
    await _account(db_session, account_id, iban)
    first = await _one_step(client, account_id, "may.csv", _csv(MAY), "text/csv")
    assert (first["imported"], first["marked_duplicate"]) == (4, 0)
    csv_ids = {row.id for row in await _rows(db_session, account_id)}

    second = await _one_step(client, account_id, "may.xml", _camt(iban, MAY), "application/xml")
    assert (second["imported"], second["marked_duplicate"]) == (4, 4), "written, every one marked, and said"
    rows = await _rows(db_session, account_id)
    assert {row.id for row in rows if row.duplicate_of_id is None} == csv_ids
    marked = [row for row in rows if row.duplicate_of_id is not None]
    assert {row.duplicate_of_id for row in marked} == csv_ids, "one to one: each CSV row stands for one"
    by_id = {row.id: row for row in rows}
    for row in marked:
        survivor = by_id[row.duplicate_of_id]
        assert abs(survivor.amount - row.amount) < 0.005
        assert survivor.booking_date == row.booking_date


async def test_a_months_pdf_and_then_the_quarters_pdf_make_no_duplicates(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The quarter reads the same May as the month did, but the coffee's block carries a line the
    month's did not (a page break moved it), so its key moved with it: the case the key alone cannot
    see. The bakery lines are the same lines, refused by the key; the coffee is written and marked."""
    iban = "NL01TEST0014550401"
    coffee = _abn_line(COFFEE)
    baker = _abn_line(BAKER)
    texts = {
        "may.pdf": _abn(iban, [coffee, baker, baker]),
        "quarter.pdf": _abn(
            iban,
            [_abn_line(KIOSK_APRIL), coffee, "(12-05) Coffee Shop,PAS123", baker, baker, _abn_line(KIOSK_JUNE)],
        ),
    }
    monkeypatch.setattr(PDF_READER, _reader(texts))
    await _account(db_session, "acc_pdf_quarter", iban)

    month = await _dialog(client, "acc_pdf_quarter", "may.pdf", PDF, "application/pdf")
    assert month["imported"] == 3
    quarter = await _dialog(client, "acc_pdf_quarter", "quarter.pdf", PDF, "application/pdf")
    assert quarter["already_imported"] == 2, "the two bakery lines: the same lines, the same keys"
    assert (quarter["imported"], quarter["marked_duplicate"]) == (3, 1), "two kiosks new, the coffee marked"
    visible = await _visible(db_session, "acc_pdf_quarter")
    assert sorted(float(row.amount) for row in visible) == pytest.approx([-12.34, -3.10, -3.10, -2.50, -2.50])


async def test_a_statement_after_a_sync_and_a_sync_after_a_statement_make_no_duplicates(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Both directions. A row that is probably the same booking is written and marked reversibly as
    a duplicate of the row that was there (`duplicate_of_id`), and the answer says how many: the
    import's `marked_duplicate`, the sync's own count. Nothing is asked row by row."""
    # A STATEMENT AFTER A SYNC.
    uid, iban = "acc-1455-sync-first", "NL01TEST0014550501"
    await _sync(db_session, uid, iban, [_eb("s-coffee", COFFEE), _eb("s-baker", BAKER)])
    body = await _one_step(client, uid, "may.csv", _csv([COFFEE, BAKER, SALARY]), "text/csv")
    assert (body["imported"], body["marked_duplicate"]) == (3, 2), "written, marked, and said"
    rows = await _rows(db_session, uid)
    assert {row.duplicate_of_id for row in rows if row.duplicate_of_id} == {"s-coffee", "s-baker"}
    assert len([row for row in rows if row.duplicate_of_id is None]) == 3
    # Reversible: one unmerge and the row stands again.
    marked_baker = next(row.id for row in rows if row.duplicate_of_id == "s-baker")
    put_back = await client.post("/api/v1/transactions/duplicate-suspects/unmerge", json={"ids": [marked_baker]})
    assert put_back.status_code == 200, put_back.text
    assert len(await _visible(db_session, uid)) == 4

    # A SYNC AFTER A STATEMENT: the direction nothing checked at all.
    uid, iban = "acc-1455-statement-first", "NL01TEST0014550502"
    await _sync(db_session, uid, iban)  # linked; the bank has sent nothing yet
    await _one_step(client, uid, "may.csv", _csv([COFFEE, BAKER]), "text/csv")
    await _sync(db_session, uid, iban, [_eb("t-coffee", COFFEE), _eb("t-baker", BAKER), _eb("t-salary", SALARY)])
    assert sync_service.get_sync_status().marked_duplicate == 2, "the sync says how many it hid"
    rows = await _rows(db_session, uid)
    assert {row.id for row in rows if row.duplicate_of_id} == {"t-coffee", "t-baker"}
    assert len([row for row in rows if row.duplicate_of_id is None]) == 3


async def test_a_pending_booking_and_then_its_booked_version_under_another_id_are_one_row(
    db_session: AsyncSession,
) -> None:
    """The sync reads the status. A pending payment the bank books under a NEW id used to become a
    second row, and the sync deletes nothing; now the booking replaces it, the pending row hidden
    behind it, reversibly. A pending payment the bank still lists is a payment of its own and stays."""
    uid, iban = "acc-1455-pending", "NL01TEST0014550601"
    shop: Booking = ("2026-05-20", "-9.99", "Bol.com", None)
    await _sync(db_session, uid, iban, [_eb("p-1", shop, status="PDNG"), _eb("p-2", shop, status="PDNG")])
    assert len(await _visible(db_session, uid)) == 2

    await _sync(db_session, uid, iban, [_eb("b-1", shop, day="2026-05-21"), _eb("p-2", shop, status="PDNG")])
    rows = {row.id: row for row in await _rows(db_session, uid)}
    assert rows["p-1"].duplicate_of_id == "b-1", "the booking replaces the pending row"
    assert rows["p-2"].duplicate_of_id is None, "still listed as pending: a payment of its own"
    assert sorted(row_id for row_id, row in rows.items() if row.duplicate_of_id is None) == ["b-1", "p-2"]


async def test_an_mt940_file_for_two_accounts_is_refused(client: AsyncClient, db_session: AsyncSession) -> None:
    """As CAMT.053 since #1348: a file with statements for two accounts used to land whole on the
    account the reader chose. Refused on both routes, with the sentence, and nothing is written."""
    two = _mt940("NL01TEST0014550701", [COFFEE]) + b"\r\n" + _mt940("NL01TEST0014550702", [BAKER])
    with pytest.raises(ValueError, match="two accounts"):
        parse_mt940(two.decode())
    await _account(db_session, "acc_mt940_two", "NL01TEST0014550701")

    one_step = await client.post(
        "/api/v1/transactions/import",
        data={"account_id": "acc_mt940_two"},
        files={"file": ("two.sta", two, "application/octet-stream")},
    )
    assert one_step.status_code == 422, one_step.text
    assert "two accounts" in one_step.json()["detail"]
    dialog = await client.post(
        "/api/v1/transactions/import/bank/preflight",
        data={"target_account_id": "acc_mt940_two"},
        files={"file": ("two.sta", two, "application/octet-stream")},
    )
    assert dialog.status_code == 422, dialog.text
    assert await _rows(db_session, "acc_mt940_two") == []

    # One account in the file is read as ever.
    parsed, errors = parse_mt940(_mt940("NL01TEST0014550701", [COFFEE, BAKER]).decode())
    assert (len(parsed.transactions), errors) == (2, [])


async def test_another_account_chosen_runs_the_check_again_for_that_account(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The server's half. The preview answers for the account it is asked about: the lines account A
    carries are 'already imported' on A and nowhere else, and a row B already has from the bank is a
    suspect on B only. The commit checks the account it writes to, whatever the preview said."""
    statement = _csv([COFFEE, BAKER])
    await _account(db_session, "acc_pick_a", "NL01TEST0014550801")
    await _account(db_session, "acc_pick_b", "NL01TEST0014550802")
    await _one_step(client, "acc_pick_a", "may.csv", statement, "text/csv")
    db_session.add(
        Transaction(
            id="b-bank-coffee", account_id="acc_pick_b", booking_date=date(2026, 5, 12), amount=-12.34,
            currency="EUR", counterparty_name="Coffee Shop", counterparty_iban="NL22RABO0111111111",
            description="Coffee Shop", is_manual_override=False, is_internal_transfer=False,
        )
    )
    await db_session.commit()

    on_a = await _preflight(client, "acc_pick_a", "may.csv", statement, "text/csv")
    on_b = await _preflight(client, "acc_pick_b", "may.csv", statement, "text/csv")
    assert [row["already_imported"] for row in on_a["rows"]] == [True, True]
    assert [row["already_imported"] for row in on_b["rows"]] == [False, False]
    assert on_b["account_resolution"]["matched_account_id"] == "acc_pick_b"
    assert [row["potential_duplicate"] for row in on_b["rows"]] == [True, False]
    assert on_b["rows"][0]["duplicate_match"]["transaction_id"] == "b-bank-coffee"

    body = await _dialog(client, "acc_pick_b", "may.csv", statement, "text/csv")
    assert (body["imported"], body["marked_duplicate"]) == (2, 1)


async def test_undo_and_the_same_file_again_through_the_dialog_brings_every_row_back(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The hashes of the rows an undo hid still counted as 'already imported', so the dialog greyed
    every line out and nothing came back (the one-step route was fixed by #1348, the dialog was not).
    Now the preview offers them again and the commit restores them: back, not written twice."""
    account_id = "acc_undo_dialog"
    await _account(db_session, account_id, "NL01TEST0014550901")
    payload = _csv(MAY)
    first = await _dialog(client, account_id, "may.csv", payload, "text/csv")
    assert first["imported"] == 4 and first["import_run_id"]
    undone = await client.post(f"/api/v1/transactions/import/runs/{first['import_run_id']}/undo")
    assert undone.status_code == 200, undone.text
    assert await _visible(db_session, account_id) == []

    again = await _preflight(client, account_id, "may.csv", payload, "text/csv")
    assert not any(row["already_imported"] for row in again["rows"]), "an undone line can come back"
    await _dialog(client, account_id, "may.csv", payload, "text/csv")
    assert len(await _visible(db_session, account_id)) == 4
    assert len(await _rows(db_session, account_id)) == 4, "brought back, not written a second time"
