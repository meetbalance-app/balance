"""Two ends of the reviewed import (#1971): the other leg of a transfer it paired, and the rows it
brought back after an undo.

THE OTHER LEG. The import matches transfers between the reader's own accounts and then files the
rows it wrote. A row it paired with a synced leg came out an internal transfer; the synced leg was
marked a transfer by the same match and kept its category, Uncategorized, until a full re-sort. The
rows the match wrote are filed with the import's own now.

WHAT CAME BACK. Importing a file again after its import was undone puts its rows back (#1348), and
the done panel said "0 imported, N duplicates" with no Undo: a row put back counted as one the
ledger already held, and the new run stamped nothing. A row put back is counted as imported and
carries the new run, so its Undo takes it away again.

The two routes live in `endpoints/transactions.py`, on the money-path guard: these tests come with
the guarded delta of #1971 and hold once it is applied.
"""

from __future__ import annotations

import json
from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio

CHECKING_IBAN = "NL91ABNA0417164300"
SAVINGS_IBAN = "NL20INGB0001234567"


def _camt(iban: str, *entries: str) -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02"><BkToCstmrStmt><Stmt>'
        f"<Acct><Id><IBAN>{iban}</IBAN></Id><Ccy>EUR</Ccy></Acct>"
        + "".join(entries)
        + "</Stmt></BkToCstmrStmt></Document>"
    ).encode("utf-8")


def _entry(ref: str, amount: str, mark: str, party: str = "") -> str:
    return (
        f'<Ntry><Amt Ccy="EUR">{amount}</Amt><CdtDbtInd>{mark}</CdtDbtInd>'
        f"<BookgDt><Dt>2026-05-15</Dt></BookgDt><NtryRef>{ref}</NtryRef>{party}</Ntry>"
    )


async def _import(client: AsyncClient, account_id: str, payload: bytes) -> dict[str, object]:
    """The file through the dialog's two steps, every row ticked; the commit's answer."""
    file = {"file": ("statement.xml", payload, "text/xml")}
    review = await client.post(
        "/api/v1/transactions/import/bank/preflight", data={"target_account_id": account_id}, files=file
    )
    assert review.status_code == 200, review.text
    tokens = json.dumps([row["import_token"] for row in review.json()["rows"]])
    done = await client.post(
        "/api/v1/transactions/import/bank/commit",
        data={"target_account_id": account_id, "selected_tokens_json": tokens},
        files=file,
    )
    assert done.status_code == 200, done.text
    return done.json()


async def test_the_synced_leg_an_import_pairs_is_filed_as_a_transfer(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add_all(
        [
            Account(id="acc_checking", iban=CHECKING_IBAN, name="Checking", balance=0.0, currency="EUR",
                    is_active=True, is_own_account=True),
            Account(id="acc_savings", iban=SAVINGS_IBAN, name="Savings", balance=0.0, currency="EUR",
                    is_active=True, is_own_account=True, is_manual=True, manual_account_kind="savings"),
            # The bank link's leg, filed before the savings account had a row to pair it with.
            Transaction(id="eb_leg", account_id="acc_checking", booking_date=date(2026, 5, 15),
                        amount=-100.0, currency="EUR", counterparty_name="Savings",
                        counterparty_iban=SAVINGS_IBAN, category_id="cat_uncategorized"),
        ]
    )
    await db_session.commit()
    from_checking = f"<NtryDtls><TxDtls><RltdPties><DbtrAcct><Id><IBAN>{CHECKING_IBAN}</IBAN></Id></DbtrAcct></RltdPties></TxDtls></NtryDtls>"

    await _import(client, "acc_savings", _camt(SAVINGS_IBAN, _entry("S1", "100.00", "CRDT", from_checking)))

    leg = (await db_session.execute(select(Transaction).where(Transaction.id == "eb_leg"))).scalar_one()
    await db_session.refresh(leg)
    assert leg.is_internal_transfer
    assert leg.category_id == "cat_internal"


async def test_rows_an_import_brings_back_after_an_undo_are_counted_and_can_be_undone_again(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(Account(id="acc_back", iban=CHECKING_IBAN, name="Checking", balance=0.0, currency="EUR",
                           is_active=True, is_manual=True, manual_account_kind="checking"))
    await db_session.commit()
    statement = _camt(CHECKING_IBAN, _entry("R1", "12.50", "DBIT"), _entry("R2", "40.00", "DBIT"))

    first = await _import(client, "acc_back", statement)
    assert first["imported"] == 2
    undone = await client.post(f"/api/v1/transactions/import/runs/{first['import_run_id']}/undo")
    assert undone.status_code == 200, undone.text
    assert undone.json()["hidden"] == 2

    again = await _import(client, "acc_back", statement)

    assert (again["imported"], again["duplicates_skipped"], again["already_imported"]) == (2, 0, 0)
    assert again["import_run_id"] not in (None, first["import_run_id"])
    undone_again = await client.post(f"/api/v1/transactions/import/runs/{again['import_run_id']}/undo")
    assert undone_again.status_code == 200, undone_again.text
    assert undone_again.json()["hidden"] == 2
