"""Audit 13 (functional), #2825 IMP-3: the one-step `/import` after an undo counts the rows it brought back.

#1971 fixed this on the dialog's commit: "a row put back is counted as imported and carries the new
run, so its Undo takes it away again" (`test_an_import_files_its_pair_and_counts_what_it_brought_back`).
The one-step route kept the old arithmetic: the rows `_existing_after_restoring_undone` put back are
in `existing_ids`, so they counted as duplicates, `imported` was 0, and the new run stamped nothing,
so a second Undo took nothing away. Each of its three paths (CSV, CAMT.053, MT940) now counts them
as the dialog does (`_brought_back`).
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio

IBAN = "NL01BANK0000019712"
#: (booking date, signed amount, counterparty)
ROWS = [("2026-05-10", "-12.34", "Coffee Shop"), ("2026-05-12", "-40.00", "Bakery")]


def _csv() -> tuple[str, bytes, str]:
    lines = ["booking_date,amount,counterparty_name,description"]
    lines += [f"{day},{amount},{name},{name}" for day, amount, name in ROWS]
    return "statement.csv", ("\n".join(lines) + "\n").encode(), "text/csv"


def _camt() -> tuple[str, bytes, str]:
    entries = "".join(
        f'<Ntry><Amt Ccy="EUR">{amount.lstrip("-")}</Amt><CdtDbtInd>DBIT</CdtDbtInd>'
        f"<BookgDt><Dt>{day}</Dt></BookgDt><NtryRef>REF-{n:03d}</NtryRef>"
        f"<NtryDtls><TxDtls><RltdPties><Cdtr><Nm>{name}</Nm></Cdtr></RltdPties>"
        f"<RmtInf><Ustrd>{name}</Ustrd></RmtInf></TxDtls></NtryDtls></Ntry>"
        for n, (day, amount, name) in enumerate(ROWS, start=1)
    )
    text = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02"><BkToCstmrStmt><Stmt>'
        f"<Acct><Id><IBAN>{IBAN}</IBAN></Id><Ccy>EUR</Ccy></Acct>{entries}"
        "</Stmt></BkToCstmrStmt></Document>"
    )
    return "statement.xml", text.encode(), "application/xml"


def _mt940() -> tuple[str, bytes, str]:
    lines = [":20:STARTUMS", f":25:{IBAN}", ":28C:00001/001", ":60F:C260501EUR1000,00"]
    for day, amount, name in ROWS:
        value = amount.lstrip("-").replace(".", ",")
        lines.append(f":61:{day[2:4]}{day[5:7]}{day[8:10]}{day[5:7]}{day[8:10]}D{value}NTRFNONREF")
        lines.append(f":86:/TRTP/SEPA OVERBOEKING/NAME/{name}/REMI/{name}")
    lines += [":62F:C260531EUR1000,00", "-"]
    return "statement.sta", "\r\n".join(lines).encode(), "text/plain"


async def _visible(db: AsyncSession) -> int:
    rows = (await db.execute(select(Transaction).where(Transaction.account_id == "acc_imp3"))).scalars().all()
    for row in rows:
        await db.refresh(row)
    return sum(1 for row in rows if row.duplicate_of_id is None)


@pytest.mark.parametrize("statement", [_csv, _camt, _mt940], ids=["csv", "camt053", "mt940"])
async def test_rows_brought_back_are_imported_and_undone_again(
    client: AsyncClient, db_session: AsyncSession, statement: Callable[[], tuple[str, bytes, str]]
) -> None:
    db_session.add(Account(id="acc_imp3", iban=IBAN, name="Target", balance=0.0, currency="EUR",
                           is_active=True, is_manual=True, manual_account_kind="checking"))
    await db_session.commit()

    async def post() -> dict:
        response = await client.post(
            "/api/v1/transactions/import", data={"account_id": "acc_imp3"}, files={"file": statement()}
        )
        assert response.status_code in (200, 201), response.text
        return response.json()

    first = await post()
    assert first["imported"] == 2, first
    undone = await client.post(f"/api/v1/transactions/import/runs/{first['import_run_id']}/undo")
    assert undone.status_code == 200 and undone.json()["hidden"] == 2, undone.text
    assert await _visible(db_session) == 0

    again = await post()
    assert await _visible(db_session) == 2
    assert (again["imported"], again["duplicates"], again["already_imported"]) == (2, 0, 0), again
    assert again["import_run_id"] is not None

    # The new run holds the rows it put back, so its Undo takes them away again.
    undone_again = await client.post(f"/api/v1/transactions/import/runs/{again['import_run_id']}/undo")
    assert undone_again.status_code == 200 and undone_again.json()["hidden"] == 2, undone_again.text
    assert await _visible(db_session) == 0

    # And a third pass of the same file, nothing undone, is all duplicates as before.
    await post()
    third = await post()
    assert (third["imported"], third["duplicates"]) == (0, 2), third
