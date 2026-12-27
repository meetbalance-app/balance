"""Undo then import again brings the rows back; a CAMT file for two accounts is refused (#1348).

Measured before the change: undoing an import hides its rows rather than deleting them, and the next
import skipped every id the ledger already held — so importing the same file again after an undo
brought nothing back. And a CAMT.053 file with two `<Stmt>` blocks for two accounts booked both onto
the account the reader chose.
"""
from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.import_run import ImportRun
from app.models.transaction import Transaction
from app.services.statement_formats import parse_camt053, parse_mt940

CSV = (
    "booking_date,amount,counterparty_name,counterparty_iban,description\n"
    "2026-05-10,-12.34,Coffee Shop,NL22RABO0111111111,Coffee beans\n"
    "2026-05-12,-40.00,Bakery,NL44ABNA0333333333,Bread\n"
)


async def _visible(db: AsyncSession) -> int:
    rows = (await db.execute(select(Transaction).where(Transaction.account_id == "acc_1348"))).scalars().all()
    for row in rows:
        await db.refresh(row)
    return sum(1 for row in rows if row.duplicate_of_id is None)


@pytest.mark.asyncio
async def test_importing_the_same_file_after_an_undo_brings_the_rows_back(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(Account(id="acc_1348", iban="NL01BANK0000013481", name="Target", balance=0.0,
                           currency="EUR", is_active=True, is_manual=True, manual_account_kind="checking"))
    await db_session.commit()

    def post():
        return client.post(
            "/api/v1/transactions/import",
            data={"account_id": "acc_1348"},
            files={"file": ("statement.csv", CSV.encode("utf-8"), "text/csv")},
        )

    assert (await post()).status_code in (200, 201)
    assert await _visible(db_session) == 2
    run = (await db_session.execute(select(ImportRun))).scalars().first()
    assert run is not None
    undone = await client.post(f"/api/v1/transactions/import/runs/{run.id}/undo")
    assert undone.status_code == 200, undone.text
    assert await _visible(db_session) == 0

    again = await post()
    assert again.status_code in (200, 201), again.text
    assert await _visible(db_session) == 2


def _stmt(iban: str, ref: str) -> str:
    return f"""<Stmt><Acct><Id><IBAN>{iban}</IBAN></Id><Ccy>EUR</Ccy></Acct>
<Ntry><Amt Ccy="EUR">10.00</Amt><CdtDbtInd>DBIT</CdtDbtInd><BookgDt><Dt>2026-05-10</Dt></BookgDt>
<NtryRef>{ref}</NtryRef></Ntry></Stmt>"""


def _camt(*stmts: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02"><BkToCstmrStmt>'
        + "".join(stmts)
        + "</BkToCstmrStmt></Document>"
    )


def test_a_camt_file_for_two_accounts_is_refused() -> None:
    with pytest.raises(ValueError, match="two accounts"):
        parse_camt053(_camt(_stmt("NL01BANK0000013482", "a"), _stmt("NL01BANK0000013483", "b")))


@pytest.mark.parametrize(
    ("parse", "text"),
    [
        (parse_camt053, _camt(_stmt("NL01BANK0000013482", "a"), _stmt("NL01BANK0000013483", "b"))),
        (parse_mt940, ":20:A\r\n:25:NL01BANK0000013482\r\n-\r\n:20:B\r\n:25:NL01BANK0000013483\r\n-"),
    ],
    ids=["camt053", "mt940"],
)
def test_the_refusal_of_a_file_for_two_accounts_says_what_can_be_done(parse, text: str) -> None:
    # #1835: the sentence advised importing the same file once for each account, and every such
    # import meets the same refusal. What can be done is one export per account at the bank.
    with pytest.raises(ValueError) as refused:
        parse(text)
    sentence = str(refused.value)
    # The designer's sentence of 1 October 2026 (#1885), the one the three formats share.
    assert sentence == "This file contains two accounts. Export them separately from your bank."
    assert "once for each account" not in sentence


def test_a_camt_file_for_one_account_still_parses() -> None:
    parsed, errors = parse_camt053(_camt(_stmt("NL01BANK0000013482", "a"), _stmt("NL01BANK0000013482", "b")))
    assert parsed.account_iban == "NL01BANK0000013482"
    assert len(parsed.transactions) == 2 and errors == []
