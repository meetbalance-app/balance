"""The transaction list's summary withholds a total over a row without its minor-unit twin (#2107,
item 2).

A row whose `amount_minor` no trigger could write is withheld wherever the exact code meets it
(#1999): the account card's flows null the term it falls in. The list's summary instead read that
currency's float sum, so the same row was a number in `total_abs_base` and `net_base` and a dash on
the account card. It withholds both now; the currency has a rate, so it is not named as one
without.
"""
from __future__ import annotations

from datetime import date

from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction


async def test_a_row_without_its_twin_withholds_the_summary_as_the_account_card_does(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(Account(id="acc_twin_sum", iban="NL00TWIN0000000001", name="Current", balance=0.0,
                           currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    await db_session.flush()
    db_session.add_all([
        Transaction(id="txn_twin_in", account_id="acc_twin_sum", booking_date=date(2026, 9, 1),
                    amount=100.0, currency="EUR", is_internal_transfer=False),
        Transaction(id="txn_twin_out", account_id="acc_twin_sum", booking_date=date(2026, 9, 2),
                    amount=-40.0, currency="EUR", is_internal_transfer=False),
    ])
    await db_session.commit()
    params = {"account_id": "acc_twin_sum"}
    whole = (await client.get("/api/v1/transactions/summary", params=params)).json()
    assert (whole["total_abs_base"], whole["net_base"]) == (140.0, 60.0)

    await db_session.execute(text("UPDATE transactions SET amount_minor = NULL WHERE id = 'txn_twin_out'"))
    await db_session.commit()

    response = await client.get("/api/v1/transactions/summary", params=params)
    assert response.status_code == 200, response.text
    body = response.json()
    # Before: 140.0 and 60.0, the float sum read in the twin's place.
    assert (body["total_abs_base"], body["net_base"]) == (None, None)
    assert body["count"] == 2
    assert body["unconvertible_currencies"] == []
    card = (await client.get("/api/v1/accounts/acc_twin_sum/flows",
                             params={"from_date": "2026-09-01", "to_date": "2026-09-30"})).json()
    assert (card["expenses"], card["net"]) == (None, None)
