"""Audit 13, IMP: the one-step route keys a CAMT.053 entry on the account and its `NtryRef` alone.

`statement_rows_to_transactions` builds the id `imp_<sha(account_id + NtryRef)>` for an entry
that has a `NtryRef` — no date, no amount. ISO 20022 leaves the scope of `NtryRef` to the bank, and
implementation guides number entries per statement ("1", "2", ...) or fill a placeholder
("NOTPROVIDED"). The next month's statement then carries the same references, its entries get the
ids of last month's rows, and `/import` skips them as duplicates: new bookings never arrive.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction

IBAN = "NL91ABNA0417164300"


def _camt(*entries: tuple[str, str, str]) -> bytes:
    body = "".join(
        f'<Ntry><NtryRef>{ref}</NtryRef><Amt Ccy="EUR">{amount}</Amt><CdtDbtInd>DBIT</CdtDbtInd>'
        f"<Sts>BOOK</Sts><BookgDt><Dt>{day}</Dt></BookgDt>"
        f"<NtryDtls><TxDtls><RmtInf><Ustrd>payment {day}</Ustrd></RmtInf></TxDtls></NtryDtls></Ntry>"
        for ref, day, amount in entries
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02"><BkToCstmrStmt><Stmt>'
        f"<Acct><Id><IBAN>{IBAN}</IBAN></Id><Ccy>EUR</Ccy></Acct>{body}</Stmt></BkToCstmrStmt></Document>"
    ).encode()


async def _import(client: AsyncClient, payload: bytes) -> dict:
    response = await client.post(
        "/api/v1/transactions/import",
        data={"account_id": "acc_ntry"},
        files={"file": ("statement.xml", payload, "text/xml")},
    )
    assert response.status_code in (200, 201), response.text
    return response.json()


@pytest.mark.asyncio
@pytest.mark.parametrize("reference", ["1", "NOTPROVIDED"])
async def test_next_months_statement_with_the_same_entry_references_is_imported(
    client: AsyncClient, db_session: AsyncSession, reference: str
) -> None:
    db_session.add(Account(id="acc_ntry", iban=IBAN, name="Checking", balance=0.0, currency="EUR",
                           is_active=True, is_manual=True, manual_account_kind="checking"))
    await db_session.commit()

    january = await _import(client, _camt((reference, "2026-01-15", "12.50")))
    assert january["imported"] == 1
    february = await _import(client, _camt((reference, "2026-02-15", "80.00")))

    rows = (await db_session.execute(
        select(Transaction.booking_date, Transaction.amount).where(Transaction.account_id == "acc_ntry")
    )).all()
    assert (february["imported"], len(rows)) == (1, 2), (
        f"February's statement (a new booking of EUR 80.00 on 15 Feb) answered imported="
        f"{february['imported']} duplicates={february['duplicates']} and the ledger holds {len(rows)} "
        f"row(s): {sorted((str(d), a) for d, a in rows)}; right is imported=1 and two rows"
    )


@pytest.mark.asyncio
async def test_both_statements_imported_again_are_duplicates(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(Account(id="acc_ntry", iban=IBAN, name="Checking", balance=0.0, currency="EUR",
                           is_active=True, is_manual=True, manual_account_kind="checking"))
    await db_session.commit()
    january, february = _camt(("1", "2026-01-15", "12.50")), _camt(("1", "2026-02-15", "80.00"))
    assert (await _import(client, january))["imported"] == 1
    assert (await _import(client, february))["imported"] == 1

    again = [await _import(client, payload) for payload in (february, january)]
    rows = (await db_session.execute(
        select(Transaction.id).where(Transaction.account_id == "acc_ntry")
    )).scalars().all()
    assert [(r["imported"], r["duplicates"]) for r in again] == [(0, 1), (0, 1)]
    assert len(rows) == 2
