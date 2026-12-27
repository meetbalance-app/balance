from __future__ import annotations

import json
import logging
from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction


async def _seed_account(db: AsyncSession, account_id: str = "acc_import") -> None:
    db.add(
        Account(
            id=account_id,
            iban="NL01BANK0123456789",
            name="Import Target",
            balance=0.0,
            currency="EUR",
            is_active=True,
            is_manual=True,
            manual_account_kind="checking",
        )
    )
    await db.commit()


async def _seed_account_with_iban(
    db: AsyncSession,
    *,
    account_id: str,
    iban: str,
    name: str = "Import Target",
) -> None:
    db.add(
        Account(
            id=account_id,
            iban=iban,
            name=name,
            balance=0.0,
            currency="EUR",
            is_active=True,
            is_manual=True,
            manual_account_kind="checking",
        )
    )
    await db.commit()


def _post_csv(client: AsyncClient, account_id: str, csv_text: str):
    return client.post(
        "/api/v1/transactions/import",
        data={"account_id": account_id},
        files={"file": ("import.csv", csv_text.encode("utf-8"), "text/csv")},
    )


@pytest.mark.asyncio
async def test_import_inserts_transactions(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed_account(db_session)
    csv_text = (
        "booking_date,amount,counterparty_name,counterparty_iban,description\n"
        "2026-05-10,-12.34,Coffee Shop,NL22RABO0111111111,Coffee beans\n"
        "2026-05-11,1000.00,Employer,NL33INGB0222222222,Salary\n"
    )
    resp = await _post_csv(client, "acc_import", csv_text)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["imported"] == 2
    assert body["duplicates"] == 0
    assert body["errors"] == []
    assert body["total_rows"] == 2

    rows = (
        await db_session.execute(
            select(Transaction).where(Transaction.account_id == "acc_import")
        )
    ).scalars().all()
    assert len(rows) == 2
    amounts = sorted(t.amount for t in rows)
    assert amounts == [-12.34, 1000.0]


@pytest.mark.asyncio
async def test_import_ing_csv_with_af_bij_direction(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """ING CSV export: YYYYMMDD dates, an unsigned amount with the sign in a separate 'Af Bij'
    column, the counterparty in 'Naam / Omschrijving' and the full remittance in 'Mededelingen'."""
    await _seed_account(db_session)
    csv_text = (
        '"Datum","Naam / Omschrijving","Rekening","Tegenrekening","Code","Af Bij","Bedrag (EUR)","Mutatiesoort","Mededelingen"\n'
        '"20230328","Shop 4721 Centraal L2 NLD","NL20INGB0001234567","","BA","Af","109,90","Betaalautomaat","Pasvolgnr: 900 Apple Pay"\n'
        '"20230301","WERKGEVER BV","NL20INGB0001234567","NL00BANK0123456789","OV","Bij","2500,00","Overschrijving","Omschrijving: Salaris maart"\n'
    )
    resp = await _post_csv(client, "acc_import", csv_text)
    assert resp.status_code == 200, resp.text
    assert resp.json()["imported"] == 2

    rows = (
        await db_session.execute(
            select(Transaction)
            .where(Transaction.account_id == "acc_import")
            .order_by(Transaction.amount)
        )
    ).scalars().all()
    debit, credit = rows
    # "Af" debit becomes negative, "Bij" credit positive.
    assert debit.amount == pytest.approx(-109.90)
    assert credit.amount == pytest.approx(2500.00)
    assert debit.booking_date.isoformat() == "2023-03-28"
    # Counterparty from "Naam / Omschrijving", remittance from "Mededelingen".
    assert debit.counterparty_name == "Shop 4721 Centraal L2 NLD"
    assert "Pasvolgnr" in (debit.description or "")
    assert credit.counterparty_name == "WERKGEVER BV"
    assert credit.counterparty_iban == "NL00BANK0123456789"
    assert "Salaris" in (credit.description or "")


@pytest.mark.asyncio
async def test_import_persists_when_recategorize_is_noop(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Import must persist even when recategorize_all commits nothing.

    recategorize_all only commits conditionally (it commits nothing when every
    selected row is manual-override/locked). Without the explicit commit in the
    import branch, the flushed inserts would silently roll back at request end.
    This simulates that
    no-op by patching recategorize_all to a pure no-op and asserting the rows
    still persist.
    """
    await _seed_account(db_session)

    async def _noop_recategorize(session, *args, **kwargs):  # noqa: ANN001, ANN002, ANN003
        return 0

    monkeypatch.setattr(
        "app.services.categorization.recategorize_all", _noop_recategorize
    )

    csv_text = (
        "booking_date,amount,counterparty_name,description\n"
        "2026-05-10,-12.34,Coffee Shop,Coffee beans\n"
    )
    resp = await _post_csv(client, "acc_import", csv_text)
    assert resp.status_code == 200, resp.text
    assert resp.json()["imported"] == 1

    rows = (
        await db_session.execute(
            select(Transaction).where(Transaction.account_id == "acc_import")
        )
    ).scalars().all()
    assert len(rows) == 1


@pytest.mark.asyncio
async def test_import_is_idempotent(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed_account(db_session)
    csv_text = (
        "datum;bedrag;naam;omschrijving\n"
        "10-05-2026;-12,34;Coffee Shop;Coffee beans\n"
    )
    first = await _post_csv(client, "acc_import", csv_text)
    assert first.status_code == 200
    assert first.json()["imported"] == 1

    second = await _post_csv(client, "acc_import", csv_text)
    assert second.status_code == 200
    body = second.json()
    assert body["imported"] == 0
    assert body["duplicates"] == 1

    count = (
        await db_session.execute(
            select(Transaction).where(Transaction.account_id == "acc_import")
        )
    ).scalars().all()
    assert len(count) == 1


@pytest.mark.asyncio
async def test_import_reports_row_errors(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed_account(db_session)
    csv_text = (
        "booking_date,amount,description\n"
        "2026-05-10,-12.34,ok\n"
        "not-a-date,5.00,bad date\n"
        "2026-05-12,not-a-number,bad amount\n"
    )
    resp = await _post_csv(client, "acc_import", csv_text)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["imported"] == 1
    assert len(body["errors"]) == 2
    assert {e["row"] for e in body["errors"]} == {3, 4}


@pytest.mark.asyncio
async def test_import_unknown_account_404(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    resp = await _post_csv(client, "acc_missing", "booking_date,amount\n2026-05-10,1.0\n")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_import_missing_required_columns_422(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed_account(db_session)
    resp = await _post_csv(client, "acc_import", "foo,bar\n1,2\n")
    assert resp.status_code == 422


# ─── CAMT.053 tests ────────────────────────────────────────────────────────────

_CAMT053_SAMPLE = """\
<?xml version="1.0" encoding="UTF-8"?>
<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02">
  <BkToCstmrStmt>
    <Stmt>
      <Acct>
        <Id><IBAN>NL01BANK0123456789</IBAN></Id>
        <Ccy>EUR</Ccy>
      </Acct>
      <Ntry>
        <Amt Ccy="EUR">150.00</Amt>
        <CdtDbtInd>CRDT</CdtDbtInd>
        <BookgDt><Dt>2026-05-15</Dt></BookgDt>
        <NtryRef>REF001</NtryRef>
        <NtryDtls>
          <TxDtls>
            <RltdPties>
              <Dbtr><Nm>Employer BV</Nm></Dbtr>
              <DbtrAcct><Id><IBAN>NL33INGB0222222222</IBAN></Id></DbtrAcct>
            </RltdPties>
            <RmtInf><Ustrd>Salary May 2026</Ustrd></RmtInf>
          </TxDtls>
        </NtryDtls>
      </Ntry>
      <Ntry>
        <Amt Ccy="EUR">12.50</Amt>
        <CdtDbtInd>DBIT</CdtDbtInd>
        <BookgDt><Dt>2026-05-16</Dt></BookgDt>
        <NtryRef>REF002</NtryRef>
        <NtryDtls>
          <TxDtls>
            <RltdPties>
              <Cdtr><Nm>Coffee Shop</Nm></Cdtr>
              <CdtrAcct><Id><IBAN>NL22RABO0111111111</IBAN></Id></CdtrAcct>
            </RltdPties>
            <RmtInf><Ustrd>Coffee beans</Ustrd></RmtInf>
          </TxDtls>
        </NtryDtls>
      </Ntry>
    </Stmt>
  </BkToCstmrStmt>
</Document>
"""


# Minimal but realistic MT940: an opening balance, one debit and one credit with
# SEPA :86: detail lines as Dutch banks emit them, and a closing balance.
_MT940_SAMPLE = (
    ":20:STARTUMS\r\n"
    ":25:NL91ABNA0417164300\r\n"
    ":28C:00001/001\r\n"
    ":60F:C260501EUR1000,00\r\n"
    ":61:2605150515D12,50NTRFNONREF//REF001\r\n"
    ":86:/TRTP/SEPA OVERBOEKING/IBAN/NL22RABO0111111111/BIC/RABONL2U"
    "/NAME/Coffee Shop/REMI/Coffee beans\r\n"
    ":61:2605160516C150,00NTRFNONREF//REF002\r\n"
    ":86:/TRTP/SEPA OVERBOEKING/IBAN/NL33INGB0222222222/BIC/INGBNL2A"
    "/NAME/Employer BV/REMI/Salary May 2026\r\n"
    ":62F:C260516EUR1137,50\r\n"
    "-"
)


_ABN_TEXT_SAMPLE = """\
ABN AMRO Rekeningoverzicht
IBAN: NL12ABNA0123456789
01-05-2026 BEA Coffee Company 12,34 AF
02-05-2026 Salary May 2500,00 BIJ
"""


_FAKE_PDF_BYTES = b"%PDF-1.7\n% Fake PDF content for tests\n"


def _post_xml(client: AsyncClient, account_id: str, xml_text: str):
    return client.post(
        "/api/v1/transactions/import",
        data={"account_id": account_id},
        files={"file": ("statement.xml", xml_text.encode("utf-8"), "application/xml")},
    )


@pytest.mark.asyncio
async def test_camt053_import_basic(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed_account(db_session)
    resp = await _post_xml(client, "acc_import", _CAMT053_SAMPLE)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["imported"] == 2
    assert body["errors"] == []

    rows = (
        await db_session.execute(
            select(Transaction).where(Transaction.account_id == "acc_import")
        )
    ).scalars().all()
    assert len(rows) == 2
    amounts = sorted(t.amount for t in rows)
    assert amounts == pytest.approx([-12.50, 150.0])


@pytest.mark.asyncio
async def test_camt053_import_idempotent(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed_account(db_session)
    first = await _post_xml(client, "acc_import", _CAMT053_SAMPLE)
    assert first.json()["imported"] == 2

    second = await _post_xml(client, "acc_import", _CAMT053_SAMPLE)
    body = second.json()
    assert body["imported"] == 0
    assert body["duplicates"] == 2


def _camt053_with_n_entries(n: int) -> str:
    entries = []
    for i in range(n):
        entries.append(f"""\
      <Ntry>
        <Amt Ccy="EUR">{1 + i % 100}.00</Amt>
        <CdtDbtInd>DBIT</CdtDbtInd>
        <BookgDt><Dt>2026-05-{15 + i % 10:02d}</Dt></BookgDt>
        <NtryRef>REF{i:06d}</NtryRef>
        <NtryDtls>
          <TxDtls>
            <RltdPties>
              <Cdtr><Nm>Payee {i}</Nm></Cdtr>
              <CdtrAcct><Id><IBAN>NL22RABO01111111{i % 90 + 10:02d}</IBAN></Id></CdtrAcct>
            </RltdPties>
            <RmtInf><Ustrd>Row {i}</Ustrd></RmtInf>
          </TxDtls>
        </NtryDtls>
      </Ntry>""")
    body = "\n".join(entries)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02">\n'
        "  <BkToCstmrStmt>\n    <Stmt>\n"
        "      <Acct><Id><IBAN>NL01BANK0123456789</IBAN></Id><Ccy>EUR</Ccy></Acct>\n"
        f"{body}\n    </Stmt>\n  </BkToCstmrStmt>\n</Document>\n"
    )


@pytest.mark.asyncio
async def test_camt053_oversized_file_returns_handled_error(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file over the row cap must 413, not crash the `.in_()` existing-id lookup
    against SQLite's bound-variable limit."""
    import app.api.v1.endpoints.transactions as txn_endpoint

    monkeypatch.setattr(txn_endpoint, "_IMPORT_MAX_ROWS", 5)
    await _seed_account(db_session)

    resp = await _post_xml(client, "acc_import", _camt053_with_n_entries(6))
    assert resp.status_code == 413

    rows = (
        await db_session.execute(
            select(Transaction).where(Transaction.account_id == "acc_import")
        )
    ).scalars().all()
    assert rows == []


def _post_mt940(client: AsyncClient, account_id: str, text: str, *, encoding: str = "utf-8"):
    return client.post(
        "/api/v1/transactions/import",
        data={"account_id": account_id},
        files={"file": ("statement.sta", text.encode(encoding), "application/octet-stream")},
    )


# Two genuinely identical entries: same date, amount, IBAN, name and description --
# the exact "two coffee purchases" case that used to collapse silently into one row.
_MT940_DUPLICATE_PAIR = (
    ":20:STARTUMS\r\n"
    ":25:NL91ABNA0417164300\r\n"
    ":28C:00001/001\r\n"
    ":60F:C260501EUR1000,00\r\n"
    ":61:2605150515D4,50NTRFNONREF//REF001\r\n"
    ":86:/TRTP/SEPA OVERBOEKING/IBAN/NL22RABO0111111111/BIC/RABONL2U"
    "/NAME/Coffee Shop/REMI/Coffee\r\n"
    ":61:2605150515D4,50NTRFNONREF//REF002\r\n"
    ":86:/TRTP/SEPA OVERBOEKING/IBAN/NL22RABO0111111111/BIC/RABONL2U"
    "/NAME/Coffee Shop/REMI/Coffee\r\n"
    ":62F:C260516EUR991,00\r\n"
    "-"
)


@pytest.mark.asyncio
async def test_mt940_genuine_in_file_repeat_imports_as_two_rows(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Two identical same-day purchases must both import, not collapse
    into one silently-dropped row."""
    await _seed_account(db_session)

    resp = await _post_mt940(client, "acc_import", _MT940_DUPLICATE_PAIR)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["imported"] == 2
    assert body["duplicates"] == 0

    rows = (
        await db_session.execute(
            select(Transaction).where(Transaction.account_id == "acc_import")
        )
    ).scalars().all()
    assert len(rows) == 2
    assert all(r.amount == pytest.approx(-4.50) for r in rows)
    assert len({r.id for r in rows}) == 2  # genuinely distinct ids


@pytest.mark.asyncio
async def test_mt940_reimport_with_in_file_repeat_stays_idempotent(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The disambiguation must not break re-import idempotency -- the
    exact same file, parsed a second time, must import 0 new rows."""
    await _seed_account(db_session)

    first = await _post_mt940(client, "acc_import", _MT940_DUPLICATE_PAIR)
    assert first.json()["imported"] == 2

    second = await _post_mt940(client, "acc_import", _MT940_DUPLICATE_PAIR)
    body = second.json()
    assert body["imported"] == 0
    assert body["duplicates"] == 2

    rows = (
        await db_session.execute(
            select(Transaction).where(Transaction.account_id == "acc_import")
        )
    ).scalars().all()
    assert len(rows) == 2  # still exactly 2, not 4


@pytest.mark.asyncio
async def test_csv_genuine_in_file_repeat_imports_as_two_rows(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The same bug existed in the CSV path (no reference concept at
    all, so it always hit the collision case for genuine repeats)."""
    await _seed_account(db_session)
    csv_text = (
        "booking_date,amount,counterparty_name,counterparty_iban,description\n"
        "2026-05-15,-4.50,Coffee Shop,NL22RABO0111111111,Coffee\n"
        "2026-05-15,-4.50,Coffee Shop,NL22RABO0111111111,Coffee\n"
    )
    resp = await client.post(
        "/api/v1/transactions/import",
        data={"account_id": "acc_import"},
        files={"file": ("statement.csv", csv_text.encode(), "text/csv")},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["imported"] == 2
    assert body["duplicates"] == 0

    rows = (
        await db_session.execute(
            select(Transaction).where(Transaction.account_id == "acc_import")
        )
    ).scalars().all()
    assert len(rows) == 2
    assert len({r.id for r in rows}) == 2


@pytest.mark.asyncio
async def test_camt053_in_file_repeat_without_ntryref_imports_as_two_rows(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """CAMT.053 already disambiguates via NtryRef when present; this
    covers its fallback path (no NtryRef) hitting the same content-hash collision."""
    await _seed_account(db_session)
    xml = """\
<?xml version="1.0" encoding="UTF-8"?>
<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02">
  <BkToCstmrStmt>
    <Stmt>
      <Acct><Id><IBAN>NL01BANK0123456789</IBAN></Id><Ccy>EUR</Ccy></Acct>
      <Ntry>
        <Amt Ccy="EUR">4.50</Amt>
        <CdtDbtInd>DBIT</CdtDbtInd>
        <BookgDt><Dt>2026-05-15</Dt></BookgDt>
        <NtryDtls>
          <TxDtls>
            <RltdPties>
              <Cdtr><Nm>Coffee Shop</Nm></Cdtr>
              <CdtrAcct><Id><IBAN>NL22RABO0111111111</IBAN></Id></CdtrAcct>
            </RltdPties>
            <RmtInf><Ustrd>Coffee</Ustrd></RmtInf>
          </TxDtls>
        </NtryDtls>
      </Ntry>
      <Ntry>
        <Amt Ccy="EUR">4.50</Amt>
        <CdtDbtInd>DBIT</CdtDbtInd>
        <BookgDt><Dt>2026-05-15</Dt></BookgDt>
        <NtryDtls>
          <TxDtls>
            <RltdPties>
              <Cdtr><Nm>Coffee Shop</Nm></Cdtr>
              <CdtrAcct><Id><IBAN>NL22RABO0111111111</IBAN></Id></CdtrAcct>
            </RltdPties>
            <RmtInf><Ustrd>Coffee</Ustrd></RmtInf>
          </TxDtls>
        </NtryDtls>
      </Ntry>
    </Stmt>
  </BkToCstmrStmt>
</Document>
"""
    resp = await _post_xml(client, "acc_import", xml)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["imported"] == 2
    assert body["duplicates"] == 0


@pytest.mark.asyncio
async def test_mt940_import_basic(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """MT940 statements parse and import — regression for the BytesIO/str bug.

    ``mt940.models.Transactions.parse`` requires ``str``; it was handed a
    ``BytesIO``, so every MT940 upload failed with a 422 before this test.
    """
    await _seed_account(db_session)
    resp = await _post_mt940(client, "acc_import", _MT940_SAMPLE)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["imported"] == 2
    assert body["errors"] == []

    rows = (
        await db_session.execute(
            select(Transaction).where(Transaction.account_id == "acc_import")
        )
    ).scalars().all()
    assert len(rows) == 2
    # The :61: D/C mark must survive as the sign of the amount.
    amounts = sorted(t.amount for t in rows)
    assert amounts == pytest.approx([-12.50, 150.0])

    by_amount = {round(t.amount, 2): t for t in rows}
    debit = by_amount[-12.50]
    assert debit.counterparty_iban == "NL22RABO0111111111"
    assert debit.counterparty_name == "Coffee Shop"
    assert debit.currency == "EUR"
    assert debit.booking_date == date(2026, 5, 15)


@pytest.mark.asyncio
async def test_mt940_import_idempotent(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed_account(db_session)
    first = await _post_mt940(client, "acc_import", _MT940_SAMPLE)
    assert first.json()["imported"] == 2

    second = await _post_mt940(client, "acc_import", _MT940_SAMPLE)
    body = second.json()
    assert body["imported"] == 0
    assert body["duplicates"] == 2


def _mt940_with_n_transactions(n: int) -> str:
    lines = [":20:STARTUMS\r\n", ":25:NL91ABNA0417164300\r\n", ":28C:00001/001\r\n",
             ":60F:C260501EUR1000,00\r\n"]
    for i in range(n):
        lines.append(f":61:2605{15 + i % 10:02d}0515D1,{i % 100:02d}NTRFNONREF//REF{i:06d}\r\n")
        lines.append(f":86:/TRTP/SEPA OVERBOEKING/IBAN/NL22RABO01111111{i % 90 + 10:02d}/BIC/RABONL2U"
                      f"/NAME/Payee {i}/REMI/Row {i}\r\n")
    lines.append(":62F:C260516EUR900,00\r\n-")
    return "".join(lines)


@pytest.mark.asyncio
async def test_mt940_oversized_file_returns_handled_error(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file over the row cap must 413, not crash the `.in_()` existing-id lookup
    against SQLite's bound-variable limit."""
    import app.api.v1.endpoints.transactions as txn_endpoint

    monkeypatch.setattr(txn_endpoint, "_IMPORT_MAX_ROWS", 5)
    await _seed_account(db_session)

    resp = await _post_mt940(client, "acc_import", _mt940_with_n_transactions(6))
    assert resp.status_code == 413

    rows = (
        await db_session.execute(
            select(Transaction).where(Transaction.account_id == "acc_import")
        )
    ).scalars().all()
    assert rows == []


@pytest.mark.asyncio
async def test_mt940_import_latin1_counterparty(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A latin-1 encoded statement imports with its names intact (#1026).

    SWIFT files routinely arrive in a non-UTF-8 encoding. Until #1026 the decode was lenient and
    nothing else — "Café Zürich" landed as "Caf� Z�rich" — and this test asserted only the
    status and the count, never the stored name. Now the bytes are read as Windows-1252 when they
    are not UTF-8, and the name is what the bank wrote.
    """
    await _seed_account(db_session)
    resp = await _post_mt940(
        client, "acc_import", _MT940_SAMPLE.replace("Coffee Shop", "Café Zürich"),
        encoding="latin-1",
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["imported"] == 2
    names = {
        tx.counterparty_name
        for tx in (await db_session.execute(select(Transaction).where(Transaction.account_id == "acc_import"))).scalars()
    }
    assert "Café Zürich" in names, names
    assert not any("\ufffd" in (n or "") for n in names), "no replacement character reaches the row"


def _abn_mt940(detail_86: str) -> str:
    """Wrap a single ABN AMRO free-format :86: detail line in a minimal statement."""
    return (
        ":20:STARTUMS\r\n"
        ":25:NL91ABNA0417164300\r\n"
        ":28C:00001/001\r\n"
        ":60F:C260501EUR1000,00\r\n"
        ":61:2605150515D12,50NTRFNONREF//REF001\r\n"
        f":86:{detail_86}\r\n"
        ":62F:C260515EUR987,50\r\n"
        "-"
    )


# One :86: per genuine ABN AMRO layout (#101). ABN AMRO packs its counterparty as
# space-padded Dutch labels ("NAAM:", "IBAN:") rather than the SEPA "/NAME//IBAN/"
# slash-tags, and card payments embed the merchant before ",PAS<n>" — so each of
# these previously yielded counterparty_name=None. The column spacing is
# reconstructed from ABN AMRO's documented free-format; IBAN is only asserted for
# the layouts that carry a single, unambiguous counterparty account.
_ABN_FREEFORMAT_LAYOUTS = [
    pytest.param(
        "SEPA OVERBOEKING                 NAAM: HR J JANSSEN               "
        "IBAN: NL28ABNA0123456789        OMSCHRIJVING: FACTUUR 12345",
        "HR J JANSSEN",
        "NL28ABNA0123456789",
        id="sepa-overboeking-out",
    ),
    pytest.param(
        "SEPA OVERBOEKING                 NAAM: WERKGEVER BV               "
        "IBAN: NL33INGB0222222222        OMSCHRIJVING: SALARIS MEI",
        "WERKGEVER BV",
        "NL33INGB0222222222",
        id="sepa-overboeking-in",
    ),
    pytest.param(
        "SEPA INCASSO ALGEMEEN DOORLOPEND INCASSANT: NL99ZZZ123456780000   "
        "NAAM: VERZEKERAAR NV             MACHTIGING: ABC-001              "
        "IBAN: NL77RABO0333333333        OMSCHRIJVING: PREMIE JULI",
        "VERZEKERAAR NV",
        None,
        id="sepa-incasso",
    ),
    pytest.param(
        "SEPA IDEAL                       NAAM: WEBSHOP BV                 "
        "IBAN: NL12RABO0444444444        OMSCHRIJVING: 1234567 0020000012345678",
        "WEBSHOP BV",
        "NL12RABO0444444444",
        id="sepa-ideal",
    ),
    pytest.param(
        "BEA   NR:1A2B3C   25.04.26/14.03 ALBERT HEIJN 1302,PAS170       UTRECHT",
        "ALBERT HEIJN 1302",
        None,
        id="bea-point-of-sale",
    ),
]


@pytest.mark.parametrize(
    ("detail_86", "expected_name", "expected_iban"), _ABN_FREEFORMAT_LAYOUTS
)
@pytest.mark.asyncio
async def test_mt940_abn_freeformat_counterparty(
    client: AsyncClient,
    db_session: AsyncSession,
    detail_86: str,
    expected_name: str,
    expected_iban: str | None,
) -> None:
    """ABN AMRO free-format :86: content must yield a counterparty name (#101)."""
    await _seed_account(db_session)
    resp = await _post_mt940(client, "acc_import", _abn_mt940(detail_86))
    assert resp.status_code == 200, resp.text
    assert resp.json()["imported"] == 1

    row = (
        await db_session.execute(
            select(Transaction).where(Transaction.account_id == "acc_import")
        )
    ).scalars().one()
    assert row.counterparty_name == expected_name
    if expected_iban is not None:
        assert row.counterparty_iban == expected_iban


@pytest.mark.asyncio
async def test_mt940_import_preserves_statement_currency(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A USD statement must import as USD, not EUR.

    ``add_currency_pre_processor("EUR")`` relabelled every transaction EUR,
    which puts a wrong-currency amount into the ledger.
    """
    await _seed_account(db_session)
    usd = (
        ":20:STARTUMS\r\n"
        ":25:NL91ABNA0417164300\r\n"
        ":28C:00001/001\r\n"
        ":60F:C260501USD1000,00\r\n"
        ":61:2605150515D100,00NTRFNONREF//REF001\r\n"
        ":86:/NAME/US Vendor/REMI/Invoice\r\n"
        ":62F:C260515USD900,00\r\n"
        "-"
    )
    resp = await _post_mt940(client, "acc_import", usd)
    assert resp.status_code == 200, resp.text
    assert resp.json()["imported"] == 1

    row = (
        await db_session.execute(
            select(Transaction).where(Transaction.account_id == "acc_import")
        )
    ).scalars().one()
    assert row.currency == "USD"
    assert row.amount == pytest.approx(-100.0)


@pytest.mark.asyncio
async def test_mt940_parse_error_does_not_leak_statement_content(
    client: AsyncClient, db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """A parse failure must not put financial data in the response or the logs.

    The mt940 library's tag parser logs the raw failing statement line at
    ERROR, and the exception text embeds it too — both would carry amounts and
    IBANs out of the box.
    """
    await _seed_account(db_session)
    secret_iban = "NL44INGB0001234567"
    secret_amount = "9999,99"
    malformed = (
        ":20:STARTUMS\r\n"
        ":25:NL91ABNA0417164300\r\n"
        ":28C:00001/001\r\n"
        ":60F:C260501EUR1000,00\r\n"
        ":61:2605150515D45,00NTRFNONREF//REF001\r\n"
        f"MALFORMED-CONTINUATION-{secret_amount}-{secret_iban}\r\n"
        ":86:/NAME/Jansen/REMI/Salaris\r\n"
        ":62F:C260515EUR955,00\r\n"
        "-"
    )
    with caplog.at_level(logging.DEBUG):
        resp = await _post_mt940(client, "acc_import", malformed)

    # THE STATUS IS NOT THE POINT, AND ON mt-940 5.0 IT CHANGED. 4.30 refused this statement, so
    # this test used to assert 422 and check the error for leaks. 5.0's widened pattern parses it,
    # which is BENIGN — measured: the junk continuation is ignored and the row books the `:61:`
    # amount, -45.00, not the 9999,99 sitting in the noise. Asserting the old status would now pin
    # a library version rather than our promise, so the promise is asserted directly instead:
    # whatever the outcome, nothing financial leaves this endpoint.
    assert resp.status_code in (200, 422), resp.text
    body = resp.text
    assert secret_iban not in body
    assert secret_amount not in body

    # And the money assertion the old shape could not make, because it never got a parsed row:
    # a tolerated malformation must not change what is booked.
    if resp.status_code == 200:
        rows = (
            await db_session.execute(
                select(Transaction).where(Transaction.account_id == "acc_import")
            )
        ).scalars().all()
        assert [t.amount for t in rows] == [-45.00], [t.amount for t in rows]

    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert secret_iban not in logged
    assert secret_amount not in logged


@pytest.mark.asyncio
async def test_mt940_reversal_of_credit_is_negative(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """RC reverses a credit, so the money leaves again and the amount is negative.

    mt940 negates only a bare ``D``, so RC would otherwise book as extra income.
    RD (reversal of a debit) must stay positive.
    """
    await _seed_account(db_session)
    reversals = (
        ":20:STARTUMS\r\n"
        ":25:NL91ABNA0417164300\r\n"
        ":28C:00001/001\r\n"
        ":60F:C260501EUR1000,00\r\n"
        ":61:2605150515C1500,00NTRFNONREF//REF001\r\n"
        ":86:/NAME/ACME BV/REMI/Salary\r\n"
        ":61:2605160516RC1500,00NTRFNONREF//REF002\r\n"
        ":86:/NAME/ACME BV/REMI/Salary reversed\r\n"
        ":61:2605170517RD25,50NTRFNONREF//REF003\r\n"
        ":86:/NAME/Utility/REMI/Direct debit returned\r\n"
        ":62F:C260517EUR1025,50\r\n"
        "-"
    )
    resp = await _post_mt940(client, "acc_import", reversals)
    assert resp.status_code == 200, resp.text
    assert resp.json()["imported"] == 3

    rows = (
        await db_session.execute(
            select(Transaction).where(Transaction.account_id == "acc_import")
        )
    ).scalars().all()
    amounts = sorted(t.amount for t in rows)
    assert amounts == pytest.approx([-1500.0, 25.5, 1500.0])
    # The statement's own balances are the oracle: 1025,50 - 1000,00 = 25,50.
    assert sum(t.amount for t in rows) == pytest.approx(25.5, abs=0.005)


@pytest.mark.asyncio
async def test_mt940_direct_debit_prefers_counterparty_iban_over_csid(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """/CSID/ carries a SEPA mandate id, not an account — it must not win."""
    await _seed_account(db_session)
    direct_debit = (
        ":20:STARTUMS\r\n"
        ":25:NL91ABNA0417164300\r\n"
        ":28C:00001/001\r\n"
        ":60F:C260501EUR1000,00\r\n"
        ":61:2605150515D45,00NTRFNONREF//REF001\r\n"
        ":86:/CSID/NL82ZZZ091234560000/CNTP/NL44INGB0001234567"
        "/NAME/Zorgverzekeraar/REMI/Premie mei\r\n"
        ":62F:C260515EUR955,00\r\n"
        "-"
    )
    resp = await _post_mt940(client, "acc_import", direct_debit)
    assert resp.status_code == 200, resp.text

    row = (
        await db_session.execute(
            select(Transaction).where(Transaction.account_id == "acc_import")
        )
    ).scalars().one()
    assert row.counterparty_iban == "NL44INGB0001234567"
    assert row.counterparty_name == "Zorgverzekeraar"


@pytest.mark.asyncio
async def test_mt940_import_counts_reconcile(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """imported + duplicates + errors must equal total_rows.

    Two identical rows in one file hash to one id and collapse; without
    counting the collapse the second row vanishes from the totals silently.
    """
    await _seed_account(db_session)
    twice = (
        ":20:STARTUMS\r\n"
        ":25:NL91ABNA0417164300\r\n"
        ":28C:00001/001\r\n"
        ":60F:C260501EUR1000,00\r\n"
        ":61:2605150515D3,50NTRFNONREF//REF001\r\n"
        ":86:/NAME/Coffee Shop/REMI/Espresso\r\n"
        ":61:2605150515D3,50NTRFNONREF//REF002\r\n"
        ":86:/NAME/Coffee Shop/REMI/Espresso\r\n"
        ":62F:C260515EUR993,00\r\n"
        "-"
    )
    resp = await _post_mt940(client, "acc_import", twice)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["imported"] + body["duplicates"] + len(body["errors"]) == body["total_rows"]


@pytest.mark.asyncio
async def test_mt940_accepts_illegal_february_date(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """30 February must be clamped, not raise.

    Passing ``processors=`` replaced the library defaults instead of extending
    them, dropping ``date_fixup_pre_processor``.
    """
    await _seed_account(db_session)
    feb30 = (
        ":20:STARTUMS\r\n"
        ":25:NL91ABNA0417164300\r\n"
        ":28C:00001/001\r\n"
        ":60F:C260201EUR1000,00\r\n"
        ":61:2602300302D10,00NTRFNONREF//REF001\r\n"
        ":86:/NAME/Bank/REMI/Interest\r\n"
        ":62F:C260302EUR990,00\r\n"
        "-"
    )
    resp = await _post_mt940(client, "acc_import", feb30)
    assert resp.status_code == 200, resp.text
    assert resp.json()["imported"] == 1


@pytest.mark.asyncio
async def test_csv_with_timestamp_is_not_sniffed_as_mt940(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A CSV containing a time like 09:20:15 must not be treated as MT940.

    ``:20:`` appears inside the timestamp, so a substring sniff claimed the
    file and imported nothing at all.
    """
    await _seed_account(db_session)
    csv_text = (
        "booking_date,time,amount,counterparty_name\r\n"
        "2026-05-10,09:20:15,-12.34,Coffee\r\n"
    )
    resp = await client.post(
        "/api/v1/transactions/import",
        data={"account_id": "acc_import"},
        files={"file": ("export.csv", csv_text.encode(), "text/csv")},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["imported"] == 1

    row = (
        await db_session.execute(
            select(Transaction).where(Transaction.account_id == "acc_import")
        )
    ).scalars().one()
    assert row.amount == pytest.approx(-12.34)


@pytest.mark.asyncio
async def test_mt940_dot_decimal_amount_is_skipped_not_silently_truncated(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A dot-separated amount must be a visible skipped row, never silent money.

    MT940 mandates the decimal comma, and the library's amount capture is
    ``[\\d,]``, so ``10.50`` truncates to 10. Worse, the leftover text swallows
    the entry entirely and merges its ``:86:`` details into the following one —
    so before this guard the ledger got a single row of -3,25 described as
    "/NAME/Coffee Shop\\n/NAME/Supermarket", and the 10,50 simply vanished.
    """
    await _seed_account(db_session)
    mixed = (
        ":20:STARTUMS\r\n"
        ":25:NL91ABNA0417164300\r\n"
        ":28C:00001/001\r\n"
        ":60F:C260501EUR1000,00\r\n"
        ":61:2605150515D10.50NTRFNONREF//REF001\r\n"
        ":86:/NAME/Coffee Shop/REMI/Espresso\r\n"
        ":61:2605160516D3,25NTRFNONREF//REF002\r\n"
        ":86:/NAME/Supermarket/REMI/Bread\r\n"
        ":62F:C260516EUR986,25\r\n"
        "-"
    )
    resp = await _post_mt940(client, "acc_import", mixed)
    assert resp.status_code == 200, resp.text
    body = resp.json()

    # The malformed entry is reported, not swallowed.
    assert len(body["errors"]) == 1
    assert "decimal separator" in body["errors"][0]["message"]
    # The reason must not carry the statement content itself.
    assert "10.50" not in body["errors"][0]["message"]
    assert "Coffee Shop" not in body["errors"][0]["message"]

    assert body["imported"] == 1
    assert body["imported"] + body["duplicates"] + len(body["errors"]) == body["total_rows"]

    rows = (
        await db_session.execute(
            select(Transaction).where(Transaction.account_id == "acc_import")
        )
    ).scalars().all()
    assert len(rows) == 1
    # No truncated 10.00 anywhere, and the survivor keeps its own description
    # instead of the malformed entry's details being merged into it.
    assert rows[0].amount == pytest.approx(-3.25)
    assert "Coffee Shop" not in (rows[0].description or "")


@pytest.mark.asyncio
async def test_mt940_comma_amounts_are_not_flagged(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The guard must not fire on valid statements.

    Includes a comma amount followed by a reference that itself contains a dot,
    which a looser pattern would misread as a dot-separated amount.
    """
    await _seed_account(db_session)
    valid = (
        ":20:STARTUMS\r\n"
        ":25:NL91ABNA0417164300\r\n"
        ":28C:00001/001\r\n"
        ":60F:C260501EUR1000,00\r\n"
        ":61:2605150515D3,25NTRFNONREF//REF001.50\r\n"
        ":86:/NAME/Supermarket/REMI/Bread\r\n"
        ":61:2605160516C150,00NTRFNONREF//REF002\r\n"
        ":86:/NAME/Employer BV/REMI/Salary\r\n"
        ":62F:C260516EUR1146,75\r\n"
        "-"
    )
    resp = await _post_mt940(client, "acc_import", valid)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["errors"] == []
    assert body["imported"] == 2


@pytest.mark.asyncio
async def test_import_preview_csv(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    csv_text = "booking_date,amount,counterparty_name\n2026-05-10,-12.34,Coffee\n"
    resp = await client.post(
        "/api/v1/transactions/import/preview",
        files={"file": ("import.csv", csv_text.encode(), "text/csv")},
    )
    body = resp.json()
    assert body["format"] == "csv"
    assert body["required_missing"] == []
    assert body["entry_count"] == 1
    assert "booking_date" in body["detected_mapping"]


@pytest.mark.asyncio
async def test_import_preview_camt053(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    resp = await client.post(
        "/api/v1/transactions/import/preview",
        files={"file": ("stmt.xml", _CAMT053_SAMPLE.encode(), "application/xml")},
    )
    body = resp.json()
    assert body["format"] == "camt053"
    assert body["entry_count"] == 2
    assert body["required_missing"] == []


@pytest.mark.asyncio
async def test_import_preview_mt940(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Preview must report the real entry count.

    The preview path swallows a parse failure and reports zero entries, so the
    BytesIO bug was silent here rather than a 422 — assert a non-zero count.
    """
    resp = await client.post(
        "/api/v1/transactions/import/preview",
        files={"file": ("stmt.sta", _MT940_SAMPLE.encode(), "application/octet-stream")},
    )
    body = resp.json()
    assert body["format"] == "mt940"
    assert body["entry_count"] == 2
    assert body["required_missing"] == []


@pytest.mark.asyncio
async def test_import_with_manual_column_mapping(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed_account(db_session)
    # CSV with non-standard headers
    csv_text = "when,euros,who\n2026-05-20,-9.99,Bookstore\n"
    resp = await client.post(
        "/api/v1/transactions/import",
        data={
            "account_id": "acc_import",
            "column_mapping": json.dumps({"booking_date": 0, "amount": 1, "counterparty_name": 2}),
        },
        files={"file": ("custom.csv", csv_text.encode(), "text/csv")},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["imported"] == 1


@pytest.mark.asyncio
async def test_bank_import_preflight_links_account_and_flags_duplicate(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    await _seed_account_with_iban(
        db_session,
        account_id="acc_abn",
        iban="NL12ABNA0123456789",
        name="ABN Main",
    )
    db_session.add(
        Transaction(
            id="txn_existing_dup",
            account_id="acc_abn",
            booking_date=date(2026, 5, 1),
            amount=-12.34,
            currency="EUR",
            counterparty_name="Coffee Company",
            description="Coffee",
            is_manual_override=False,
            is_internal_transfer=False,
        )
    )
    await db_session.commit()

    resp = await client.post(
        "/api/v1/transactions/import/bank/preflight",
        files={"file": ("statement.txt", _ABN_TEXT_SAMPLE.encode("utf-8"), "text/plain")},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert body["bank_name"] == "ABN AMRO"
    assert body["account_resolution"]["matched_account_id"] == "acc_abn"
    assert body["account_resolution"]["needs_manual_linking"] is False
    assert body["total_rows"] == 2

    rows = body["rows"]
    duplicate_rows = [r for r in rows if r["potential_duplicate"]]
    assert len(duplicate_rows) == 1
    assert duplicate_rows[0]["duplicate_match"]["transaction_id"] == "txn_existing_dup"


@pytest.mark.asyncio
async def test_bank_import_commit_imports_a_ticked_suspect_and_refuses_a_line_it_already_carries(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Two signals, two outcomes (#794). A name-suspect the reader ticked on purpose is imported —
    until #794 the commit dropped it without a word. A line the account already carries, by its
    source-line key, is refused whatever was ticked: the same statement committed twice adds
    nothing the second time."""
    await _seed_account_with_iban(
        db_session,
        account_id="acc_abn",
        iban="NL12ABNA0123456789",
        name="ABN Main",
    )
    db_session.add(
        Transaction(
            id="txn_existing_dup",
            account_id="acc_abn",
            booking_date=date(2026, 5, 1),
            amount=-12.34,
            currency="EUR",
            counterparty_name="Coffee Company",
            description="Coffee",
            is_manual_override=False,
            is_internal_transfer=False,
        )
    )
    await db_session.commit()

    preflight = await client.post(
        "/api/v1/transactions/import/bank/preflight",
        files={"file": ("statement.txt", _ABN_TEXT_SAMPLE.encode("utf-8"), "text/plain")},
    )
    assert preflight.status_code == 200, preflight.text
    tokens = [row["import_token"] for row in preflight.json()["rows"]]

    commit = await client.post(
        "/api/v1/transactions/import/bank/commit",
        data={
            "target_account_id": "acc_abn",
            "selected_tokens_json": json.dumps(tokens),
        },
        files={"file": ("statement.txt", _ABN_TEXT_SAMPLE.encode("utf-8"), "text/plain")},
    )
    assert commit.status_code == 200, commit.text
    body = commit.json()
    assert body["total_detected"] == 2
    assert body["selected_for_import"] == 2
    assert body["imported"] == 2, "the ticked name-suspect is the reader's explicit choice"
    assert body["duplicates_skipped"] == 0
    assert body["already_imported"] == 0
    assert body["skipped_unselected"] == 0

    rows = (
        await db_session.execute(
            select(Transaction).where(Transaction.account_id == "acc_abn")
        )
    ).scalars().all()
    assert len(rows) == 3
    amounts = sorted(float(tx.amount) for tx in rows)
    assert amounts == pytest.approx([-12.34, -12.34, 2500.0])
    assert all(tx.source_line_hash for tx in rows if tx.id != "txn_existing_dup"), (
        "every imported row carries its source-line key"
    )

    # THE SAME STATEMENT AGAIN, everything ticked: the key refuses both lines, and says so.
    again = await client.post(
        "/api/v1/transactions/import/bank/commit",
        data={
            "target_account_id": "acc_abn",
            "selected_tokens_json": json.dumps(tokens),
        },
        files={"file": ("statement.txt", _ABN_TEXT_SAMPLE.encode("utf-8"), "text/plain")},
    )
    assert again.status_code == 200, again.text
    body = again.json()
    assert body["imported"] == 0
    assert body["already_imported"] == 2
    rows = (
        await db_session.execute(
            select(Transaction).where(Transaction.account_id == "acc_abn")
        )
    ).scalars().all()
    assert len(rows) == 3, "a statement imported twice inserts nothing the second time"


@pytest.mark.asyncio
async def test_bank_import_preflight_pdf_uses_ocr_text(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _seed_account_with_iban(
        db_session,
        account_id="acc_abn_pdf",
        iban="NL12ABNA0123456789",
        name="ABN PDF",
    )

    monkeypatch.setattr(
        "app.services.bank_statement_import.extract_text_from_document_bytes",
        lambda _content, _content_type, _filename: _ABN_TEXT_SAMPLE,
    )

    resp = await client.post(
        "/api/v1/transactions/import/bank/preflight",
        files={"file": ("statement.pdf", _FAKE_PDF_BYTES, "application/pdf")},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert body["bank_name"] == "ABN AMRO"
    assert body["total_rows"] == 2
    assert body["account_resolution"]["matched_account_id"] == "acc_abn_pdf"


@pytest.mark.asyncio
async def test_bank_import_commit_accepts_pdf_via_ocr(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _seed_account_with_iban(
        db_session,
        account_id="acc_abn_pdf_commit",
        iban="NL12ABNA0123456789",
        name="ABN PDF Commit",
    )

    monkeypatch.setattr(
        "app.services.bank_statement_import.extract_text_from_document_bytes",
        lambda _content, _content_type, _filename: _ABN_TEXT_SAMPLE,
    )

    preflight = await client.post(
        "/api/v1/transactions/import/bank/preflight",
        files={"file": ("statement.pdf", _FAKE_PDF_BYTES, "application/pdf")},
    )
    assert preflight.status_code == 200, preflight.text
    tokens = [row["import_token"] for row in preflight.json()["rows"]]

    commit = await client.post(
        "/api/v1/transactions/import/bank/commit",
        data={
            "target_account_id": "acc_abn_pdf_commit",
            "selected_tokens_json": json.dumps(tokens),
        },
        files={"file": ("statement.pdf", _FAKE_PDF_BYTES, "application/pdf")},
    )
    assert commit.status_code == 200, commit.text
    body = commit.json()

    assert body["total_detected"] == 2
    assert body["selected_for_import"] == 2
    assert body["imported"] == 2
    assert body["duplicates_skipped"] == 0


_ING_PDF_TEXT_SAMPLE = """\
ING Bank N.V.
IBAN: NL69INGB0123456789 ING Hypotheken Incasso
03-01-2022 ING Hypotheken Incasso 1200,00 AF
08-01-2022 Eethuis Voorbeeld iDEAL 25,00 AF
10-01-2022 ABN AMRO Bank N.V. Incasso 40,00 AF
"""


@pytest.mark.asyncio
async def test_ing_pdf_uses_filename_iban_and_correct_bank_name(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An ING PDF (no CSV signature) routed through the generic text parser because it mentions
    'ABN AMRO' in a row must still auto-link via the IBAN in the filename and report bank 'ING' —
    not grab a creditor IBAN from the body nor mislabel the bank as ABN AMRO."""
    await _seed_account_with_iban(
        db_session,
        account_id="acc_ing_pdf",
        iban="NL20INGB0001234567",
        name="ING Betaalrekening",
    )

    monkeypatch.setattr(
        "app.services.bank_statement_import.extract_text_from_document_bytes",
        lambda _content, _content_type, _filename: _ING_PDF_TEXT_SAMPLE,
    )

    resp = await client.post(
        "/api/v1/transactions/import/bank/preflight",
        files={
            "file": (
                "NL20INGB0001234567_01-01-2022_31-12-2022.pdf",
                _FAKE_PDF_BYTES,
                "application/pdf",
            )
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()

    # Bank derived from the account IBAN's bank code (INGB), not the parser's keyword label.
    assert body["bank_name"] == "ING"
    # Account IBAN taken from the filename, not the first (creditor) IBAN in the body.
    assert body["account_resolution"]["detected_iban"] == "NL20INGB0001234567"
    assert body["account_resolution"]["matched_account_id"] == "acc_ing_pdf"
    assert body["account_resolution"]["needs_manual_linking"] is False
    assert body["total_rows"] >= 1


# ── Evidence / explainability API-level tests ────────────────────────────────


@pytest.mark.asyncio
async def test_preflight_response_contains_evidence_fields(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Preflight rows must expose all evidence fields."""
    await _seed_account_with_iban(
        db_session,
        account_id="acc_ev_plain",
        iban="NL12ABNA0123456789",
        name="ABN Evidence",
    )

    resp = await client.post(
        "/api/v1/transactions/import/bank/preflight",
        files={"file": ("statement.txt", _ABN_TEXT_SAMPLE.encode("utf-8"), "text/plain")},
    )
    assert resp.status_code == 200, resp.text
    rows = resp.json()["rows"]
    assert len(rows) == 2

    for row in rows:
        assert "confidence" in row, "missing confidence field"
        assert "warnings" in row, "missing warnings field"
        assert "source_lines" in row, "missing source_lines field"
        assert "raw_line_excerpt" in row, "missing raw_line_excerpt field"
        assert "parse_strategy" in row, "missing parse_strategy field"
        assert "field_confidence" in row, "missing field_confidence field"
        fc = row["field_confidence"]
        assert all(k in fc for k in ("booking_date", "amount", "sign", "description"))
        assert 0.0 < row["confidence"] <= 1.0


@pytest.mark.asyncio
async def test_preflight_parse_strategy_plain_text(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Plain-text statement upload should have parse_strategy='plain-text'."""
    await _seed_account_with_iban(
        db_session,
        account_id="acc_ev_strategy",
        iban="NL12ABNA0123456789",
        name="ABN Strategy",
    )

    resp = await client.post(
        "/api/v1/transactions/import/bank/preflight",
        files={"file": ("statement.txt", _ABN_TEXT_SAMPLE.encode("utf-8"), "text/plain")},
    )
    assert resp.status_code == 200, resp.text
    rows = resp.json()["rows"]
    for row in rows:
        assert row["parse_strategy"] == "plain-text"


@pytest.mark.asyncio
async def test_preflight_evidence_has_source_lines_for_inline_rows(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Inline date+amount rows should have exactly one source line."""
    await _seed_account_with_iban(
        db_session,
        account_id="acc_ev_lines",
        iban="NL12ABNA0123456789",
        name="ABN Lines",
    )

    resp = await client.post(
        "/api/v1/transactions/import/bank/preflight",
        files={"file": ("statement.txt", _ABN_TEXT_SAMPLE.encode("utf-8"), "text/plain")},
    )
    assert resp.status_code == 200, resp.text
    for row in resp.json()["rows"]:
        assert len(row["source_lines"]) >= 1
        assert row["raw_line_excerpt"] != ""


# ─── T4: adversarial / malformed import inputs ──────────────────────────────

_CAMT053_XXE = """\
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE Document [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>
<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02">
  <BkToCstmrStmt><Stmt><Acct><Ccy>EUR</Ccy></Acct>
    <Ntry><Amt Ccy="EUR">1.00</Amt><CdtDbtInd>DBIT</CdtDbtInd>
      <NtryDtls><TxDtls><RmtInf><Ustrd>&xxe;</Ustrd></RmtInf></TxDtls></NtryDtls>
    </Ntry>
  </Stmt></BkToCstmrStmt>
</Document>
"""


@pytest.mark.asyncio
async def test_camt053_xxe_entity_is_not_resolved(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Security: a CAMT.053 payload with an external-entity (XXE) reference must not read the
    file / expand the entity, and must not crash the server (the parser rejects it)."""
    await _seed_account(db_session)
    resp = await _post_xml(client, "acc_import", _CAMT053_XXE)
    assert resp.status_code != 500  # graceful, not an unhandled crash
    assert "root:" not in resp.text  # /etc/passwd contents never resolved into the response
    rows = (
        await db_session.execute(
            select(Transaction).where(Transaction.account_id == "acc_import")
        )
    ).scalars().all()
    assert all("root:" not in (r.description or "") for r in rows)


@pytest.mark.asyncio
async def test_import_empty_file_is_graceful(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """An empty upload must not 500 — either a clear client error or 0 imported."""
    await _seed_account(db_session)
    resp = await _post_csv(client, "acc_import", "")
    assert resp.status_code != 500
    if resp.status_code == 200:
        assert resp.json()["imported"] == 0


@pytest.mark.asyncio
async def test_import_header_only_csv_is_graceful(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A header-only CSV (no data rows) imports nothing without crashing."""
    await _seed_account(db_session)
    resp = await _post_csv(client, "acc_import", "date,amount,description\n")
    assert resp.status_code != 500
    if resp.status_code == 200:
        assert resp.json()["imported"] == 0


@pytest.mark.asyncio
async def test_reimport_does_not_double_count_the_balance(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Money invariant: re-importing the SAME file must not inflate the account total.

    The count-idempotency case (`test_import_is_idempotent`) proves rows aren't re-inserted;
    this asserts the stronger, money-facing property with a mixed debit/credit file — the sum
    of amounts is identical after a second import (deterministic ids dedup, so nothing doubles).
    """
    await _seed_account(db_session)
    csv_text = (
        "booking_date,amount,counterparty_name,description\n"
        "2026-05-10,-100.00,Landlord,Rent\n"
        "2026-05-11,250.00,Employer,Salary\n"
        "2026-05-12,-33.33,Grocer,Food\n"
    )

    first = await _post_csv(client, "acc_import", csv_text)
    assert first.status_code == 200, first.text
    assert first.json()["imported"] == 3

    async def _account_total() -> float:
        rows = (
            await db_session.execute(
                select(Transaction.amount).where(Transaction.account_id == "acc_import")
            )
        ).scalars().all()
        return sum(rows)

    total_after_first = await _account_total()
    assert total_after_first == pytest.approx(116.67)  # -100 + 250 - 33.33

    second = await _post_csv(client, "acc_import", csv_text)
    assert second.status_code == 200, second.text
    body = second.json()
    assert body["imported"] == 0
    assert body["duplicates"] == 3

    # No doubling: the same three rows, the same total, one row each.
    assert await _account_total() == pytest.approx(total_after_first)
    count = (
        await db_session.execute(
            select(Transaction).where(Transaction.account_id == "acc_import")
        )
    ).scalars().all()
    assert len(count) == 3


@pytest.mark.asyncio
async def test_import_preserves_a_currency_mismatched_row(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A row whose currency differs from the account's must keep its OWN currency, not be
    silently coerced to the account currency — otherwise the FX layer (which converts per
    currency, never raw-adds) would treat foreign money as euros. Account currency is unchanged."""
    await _seed_account(db_session)  # account currency = EUR
    csv_text = (
        "booking_date,amount,currency,description\n"
        "2026-05-10,-50.00,USD,Hotel New York\n"
    )
    resp = await _post_csv(client, "acc_import", csv_text)
    assert resp.status_code == 200, resp.text
    assert resp.json()["imported"] == 1

    row = (
        await db_session.execute(
            select(Transaction).where(Transaction.account_id == "acc_import")
        )
    ).scalars().one()
    assert row.currency == "USD"  # preserved, not coerced to the account's EUR
    assert row.amount == pytest.approx(-50.00)

    account = await db_session.get(Account, "acc_import")
    assert account is not None
    assert account.currency == "EUR"  # importing a foreign row never rewrites the account currency


@pytest.mark.asyncio
async def test_import_rejects_oversized_file(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The 5 MB upload guard must reject an oversized file with 413, before any parsing —
    a money-critical parser should never be handed an unbounded blob."""
    from app.api.v1.endpoints.transactions import _IMPORT_MAX_BYTES

    await _seed_account(db_session)
    oversized = "booking_date,amount,description\n" + ("2026-05-10,-1.00,x\n" * 1)
    oversized += "x" * (_IMPORT_MAX_BYTES + 1 - len(oversized.encode("utf-8")))
    assert len(oversized.encode("utf-8")) > _IMPORT_MAX_BYTES

    resp = await _post_csv(client, "acc_import", oversized)
    assert resp.status_code == 413, resp.text



@pytest.mark.parametrize(
    ("amount_field", "label"),
    [
        ("10.5", "dot with one fraction digit"),
        ("10.500", "dot with three fraction digits"),
        ("1.234,56", "European thousands-dot"),
        ("1,234.56", "US thousands-comma"),
        ("1.234.567,89", "multiple thousands-dots"),
        ("10.", "trailing dot"),
    ],
)
@pytest.mark.asyncio
async def test_mt940_nonconformant_amount_forms_are_all_skipped(
    client: AsyncClient, db_session: AsyncSession, amount_field: str, label: str
) -> None:
    """EVERY non-conformant amount form is a visible skipped row — not just ``10.50``.

    The guard used to match one shape (dot + exactly two digits), so ``10.5`` and
    ``1.234,56`` slipped past it and hit the same silent-loss path the guard exists to
    prevent: the amount vanished from the ledger AND its ``:86:`` details were merged into
    the following entry. Detection now matches the CONFORMANT form and rejects the
    complement, so an unanticipated separator style fails closed (issue #100).
    """
    await _seed_account(db_session)
    statement = (
        ":20:STARTUMS\r\n"
        ":25:NL91ABNA0417164300\r\n"
        ":28C:00001/001\r\n"
        ":60F:C260501EUR1000,00\r\n"
        f":61:2605150515D{amount_field}NTRFNONREF//REF001\r\n"
        ":86:/NAME/Coffee Shop/REMI/Espresso\r\n"
        ":61:2605160516D3,25NTRFNONREF//REF002\r\n"
        ":86:/NAME/Supermarket/REMI/Bread\r\n"
        ":62F:C260516EUR986,25\r\n"
        "-"
    )
    resp = await _post_mt940(client, "acc_import", statement)
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert len(body["errors"]) == 1, f"{label} was not reported as a skipped row"
    # The reason never echoes the statement line (it carries the amount).
    assert amount_field not in body["errors"][0]["message"]
    assert "Coffee Shop" not in body["errors"][0]["message"]
    assert body["imported"] == 1
    assert body["imported"] + body["duplicates"] + len(body["errors"]) == body["total_rows"]

    rows = (
        await db_session.execute(
            select(Transaction).where(Transaction.account_id == "acc_import")
        )
    ).scalars().all()
    # Only the conformant entry survives, with its OWN description — the skipped entry's
    # details must not be merged into it.
    assert len(rows) == 1
    assert rows[0].amount == pytest.approx(-3.25)
    assert "Coffee Shop" not in (rows[0].description or "")


@pytest.mark.parametrize(
    "amount_field",
    ["3,25", "150,00", "1,5", "1234567,89", "0,01"],
)
@pytest.mark.asyncio
async def test_mt940_conformant_amount_forms_are_never_flagged(
    client: AsyncClient, db_session: AsyncSession, amount_field: str
) -> None:
    """Guard against over-rejection: every SWIFT-conformant amount still imports.

    Widening the guard to reject the complement of the accepted form only stays safe if the
    accepted form itself is right — a false rejection loses a real transaction just as a
    missed one does.
    """
    await _seed_account(db_session)
    statement = (
        ":20:STARTUMS\r\n"
        ":25:NL91ABNA0417164300\r\n"
        ":28C:00001/001\r\n"
        ":60F:C260501EUR1000,00\r\n"
        f":61:2605150515D{amount_field}NTRFNONREF//REF001.50\r\n"
        ":86:/NAME/Supermarket/REMI/Bread\r\n"
        ":62F:C260516EUR1000,00\r\n"
        "-"
    )
    resp = await _post_mt940(client, "acc_import", statement)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["errors"] == []
    assert body["imported"] == 1


# An entry line whose amount the guard cannot LOCATE. The shape here is a whitespace-separated
# entry date, which mt-940 5.0.0 widens its statement pattern to accept; but the shape is not the
# point and the version is not either. The point is what the guard does with a `:61:` line it
# cannot read.
_MT940_UNREADABLE_ENTRY = (
    ":20:STARTUMS\r\n"
    ":25:NL91ABNA0417164300\r\n"
    ":28C:00001/001\r\n"
    ":60F:C260501EUR1000,00\r\n"
    ":61:260515 0515D10.50NTRFNONREF//REF001\r\n"
    ":86:/TRTP/SEPA OVERBOEKING/IBAN/NL22RABO0111111111/BIC/RABONL2U"
    "/NAME/Coffee Shop/REMI/Coffee beans\r\n"
    ":62F:C260515EUR989,50\r\n"
    "-"
)


def test_an_entry_line_the_guard_cannot_read_is_rejected_not_waved_through() -> None:
    """The guard's own docstring promises that "a form nobody anticipated fails closed (rejected,
    reported) instead of silently truncating". It did the opposite: `_is_nonconformant_entry_amount`
    returned False whenever its pattern failed to match, and False means *this amount is fine*.

    So the promise held only for shapes the pattern already anticipated — which is every shape
    except the ones the sentence was written for. A `:61:` line the guard cannot read carries a
    dot-decimal amount straight into a parser that truncates `10.50` to `10`, and nothing is
    reported: the row imports, EUR 0.50 lighter, looking entirely ordinary.

    Two cases, and the difference between them is the whole fix: a line that is not an entry line
    has no amount to judge, and a line that IS one but cannot be read must be rejected."""
    from app.services.statement_formats import (
        is_nonconformant_entry_amount as _is_nonconformant_entry_amount,
    )

    assert _is_nonconformant_entry_amount(":61:260515 0515D10.50NTRFNONREF//REF001") is True
    assert _is_nonconformant_entry_amount(":61:@@@garbage@@@") is True, "unreadable is not fine"
    assert _is_nonconformant_entry_amount(":86:/TRTP/SEPA OVERBOEKING/NAME/Coffee") is False
    assert _is_nonconformant_entry_amount(":60F:C260501EUR1000,00") is False
    # And the widened form with a CONFORMANT amount is judged, not blanket-rejected: rejecting a
    # valid line loses a real transaction, which is the other way to be wrong here.
    assert _is_nonconformant_entry_amount(":61:260515 0515D10,50NTRFNONREF//REF001") is False


@pytest.mark.asyncio
async def test_an_unreadable_entry_never_arrives_as_money(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """End to end, and deliberately not pinned to one outcome, because the acceptable outcome
    depends on the parser and this must hold across a version bump.

    On mt-940 4.30.0 the statement pattern rejects this line outright and the whole file is
    refused. On 5.0.0 the pattern widens to accept it, and then it is the guard that must drop it
    as a visible skipped row. Both are honest. What must be true either way is the thing that
    would be silent: no transaction of EUR 10.00 is ever created from a line that says 10.50."""
    await _seed_account(db_session)

    resp = await _post_mt940(client, "acc_import", _MT940_UNREADABLE_ENTRY)
    assert resp.status_code in (200, 422), resp.text
    if resp.status_code == 200:
        body = resp.json()
        assert body["imported"] == 0
        assert body["errors"], "reject is final, and it is visible"
        assert any("61" in str(e) or "amount" in str(e).lower() for e in body["errors"]), (
            "the skipped row must say which line it was, or nobody can act on it"
        )

    rows = (await db_session.execute(select(Transaction))).scalars().all()
    assert not any(abs(abs(r.amount) - 10.0) < 0.005 for r in rows), (
        "EUR 10.50 truncated to EUR 10 is the failure this guard exists for"
    )


@pytest.mark.asyncio
async def test_another_banks_two_line_csv_is_reviewed_in_the_dialog_path(client: AsyncClient) -> None:
    """#120's acceptance, kept here where it asked to live: the dialog's preflight reads a non-ING
    CSV by its headers — `Datum,Bedrag,Omschrijving` — and answers with its two rows (#1048)."""
    resp = await client.post(
        "/api/v1/transactions/import/bank/preflight",
        files={"file": ("rabobank.csv", b"Datum,Bedrag,Omschrijving\n15-05-2026,-12.50,Coffee beans\n16-05-2026,1000.00,Salary\n", "text/csv")},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["total_rows"] == 2
