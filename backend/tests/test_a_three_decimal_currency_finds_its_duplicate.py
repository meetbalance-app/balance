"""The import dialog finds a duplicate in a currency with three decimals (#2012).

WHAT THIS PINS. The dialog's duplicate check reads the rows it may pair with by amount, and it
rounded every line to two decimals first. A Kuwaiti dinar has three: KWD 12.345 was looked up as
12.34, the row of 12.345 already on the account was never read, and the line was offered as new.
The pairing itself compares whole minor units of the line's own currency (`same_booking`), so the
lookup now asks for the same key.
"""
from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio

_IBAN = "KW81CBKU0000000000001234560101"


def _camt(currency: str, amount: str) -> bytes:
    """One payment to a kiosk on 12 May 2026, as a CAMT.053 statement writes it."""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02"><BkToCstmrStmt><Stmt>'
        f"<Acct><Id><IBAN>{_IBAN}</IBAN></Id><Ccy>{currency}</Ccy></Acct>"
        f'<Ntry><Amt Ccy="{currency}">{amount}</Amt><CdtDbtInd>DBIT</CdtDbtInd>'
        "<BookgDt><Dt>2026-05-12</Dt></BookgDt><NtryRef>REF-001</NtryRef>"
        "<NtryDtls><TxDtls><RltdPties><Cdtr><Nm>Kiosk</Nm></Cdtr></RltdPties>"
        "<RmtInf><Ustrd>Kiosk</Ustrd></RmtInf></TxDtls></NtryDtls></Ntry>"
        "</Stmt></BkToCstmrStmt></Document>"
    ).encode()


async def _account_holding(db: AsyncSession, currency: str, amount: float) -> None:
    db.add(
        Account(
            id="acc_three", iban=_IBAN, name="Dinar account", balance=0.0, currency=currency,
            is_active=True, is_manual=True, manual_account_kind="checking",
        )
    )
    day = date(2026, 5, 12)
    db.add(
        Transaction(
            id="txn_kiosk_had", account_id="acc_three", booking_date=day, value_date=day,
            amount=amount, currency=currency, counterparty_name="Kiosk", description="Kiosk",
        )
    )
    await db.commit()


async def _preflight_row(client: AsyncClient, statement: bytes) -> dict:
    response = await client.post(
        "/api/v1/transactions/import/bank/preflight",
        data={"target_account_id": "acc_three"},
        files={"file": ("may.xml", statement, "application/xml")},
    )
    assert response.status_code == 200, response.text
    (row,) = response.json()["rows"]
    return row


async def test_a_dinar_line_finds_the_row_of_the_same_three_decimal_amount(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _account_holding(db_session, "KWD", -12.345)

    row = await _preflight_row(client, _camt("KWD", "12.345"))

    assert row["potential_duplicate"] is True
    assert row["duplicate_match"]["transaction_id"] == "txn_kiosk_had"


async def test_a_dinar_line_a_fils_apart_is_not_that_row(client: AsyncClient, db_session: AsyncSession) -> None:
    """The third decimal is a real fils: 12.344 is another amount than 12.345, not a rounding of it."""
    await _account_holding(db_session, "KWD", -12.345)

    row = await _preflight_row(client, _camt("KWD", "12.344"))

    assert row["potential_duplicate"] is False


async def test_a_two_decimal_line_still_finds_its_row(client: AsyncClient, db_session: AsyncSession) -> None:
    await _account_holding(db_session, "EUR", -12.34)

    row = await _preflight_row(client, _camt("EUR", "12.34"))

    assert row["potential_duplicate"] is True
