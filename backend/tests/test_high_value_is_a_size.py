"""TXN-4 (#2825): the list's "High value" quick filter finds large payments out, not only income.

The preset set the minimum amount box to 100, and the server's amount filter is SIGNED (money out is
negative), so it listed income of 100 or more and never the rent. It now asks `min_size`: the amount
without its sign, at least this, on each row's own currency's decimals like `min_amount`.
"""
from __future__ import annotations

import csv
import io
from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio

_ROWS = (
    ("t_big_in", 2400.0, "EUR"),
    ("t_big_out", -1250.0, "EUR"),
    ("t_edge_out", -100.0, "EUR"),
    ("t_just_under", -99.99, "EUR"),
    ("t_small", -12.5, "EUR"),
    ("t_yen_out", -150.0, "JPY"),
)


async def _seed(db: AsyncSession) -> None:
    db.add(Account(id="acc_big", iban="NL22ABNA0555000777", name="Betaal", balance=0.0,
                   currency="EUR", is_active=True, is_manual=False))
    for tid, amount, currency in _ROWS:
        db.add(Transaction(id=tid, account_id="acc_big", booking_date=date(2026, 10, 1),
                           amount=amount, currency=currency, counterparty_name=tid,
                           is_manual_override=False, is_internal_transfer=False))
    await db.commit()


_BIG = {"t_big_in", "t_big_out", "t_edge_out", "t_yen_out"}


async def test_high_value_lists_large_money_in_and_out(client: AsyncClient, db_session: AsyncSession) -> None:
    await _seed(db_session)
    params = {"min_size": "100", "exclude_internal": "false"}
    listed = await client.get("/api/v1/transactions", params={**params, "page_size": 50})
    assert listed.status_code == 200, listed.text
    assert {item["id"] for item in listed.json()["items"]} == _BIG

    summary = await client.get("/api/v1/transactions/summary", params=params)
    assert summary.status_code == 200, summary.text
    assert summary.json()["count"] == len(_BIG), "the foot counts what the list shows"

    exported = await client.get("/api/v1/transactions/export", params=params)
    assert exported.status_code == 200, exported.text
    assert {row["id"] for row in csv.DictReader(io.StringIO(exported.text))} == _BIG


async def test_a_size_combines_with_the_signed_bounds_and_refuses_a_negative(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)
    out = await client.get("/api/v1/transactions", params={"min_size": "100", "max_amount": "0",
                                                          "exclude_internal": "false"})
    assert {item["id"] for item in out.json()["items"]} == _BIG - {"t_big_in"}
    refused = await client.get("/api/v1/transactions", params={"min_size": "-1"})
    assert refused.status_code == 422, refused.text
