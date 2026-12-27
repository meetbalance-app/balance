"""Audit 13 (functional, TXN-14): re-filing a split row from the list moves none of its money.

The list's category cell files a row with `PATCH /transactions/{id} {category_id}`
(`transaction-category-cell.tsx` applyCategory) and draws the row's own category, with no mark that
the row is split. The PATCH sets `category_id` and keeps `splits`; every category figure follows the
parts (`money_agg.category_totals_in_base`, the board). So the reader moves a split row to Shopping,
the list says Shopping, and every total still reads Groceries and Food & Drinks, unchanged.
"""
from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio


async def test_refiling_a_split_row_moves_its_money(client: AsyncClient, db_session: AsyncSession) -> None:
    db_session.add(
        Account(id="acc_a13r", iban="NL00SPLT0000000014", name="Main", balance=0.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True)
    )
    await db_session.flush()
    db_session.add(
        Transaction(id="txn_a13r", account_id="acc_a13r", booking_date=date(2026, 6, 1),
                    value_date=date(2026, 6, 1), amount=-100.0, currency="EUR",
                    category_id="cat_groceries", counterparty_name="Hypermarkt",
                    is_internal_transfer=False)
    )
    await db_session.commit()
    split = await client.patch("/api/v1/transactions/txn_a13r", json={"splits": [
        {"category_id": "cat_groceries", "amount": -30.0},
        {"category_id": "cat_dining", "amount": -70.0},
    ]})
    assert split.status_code == 200, split.text

    # What the list's category cell sends for a split row since #2825 (TXN-14): the category and no
    # parts, so the row is filed whole (the cell's own test pins that it sends this).
    refiled = await client.patch(
        "/api/v1/transactions/txn_a13r", json={"category_id": "cat_shopping", "splits": []}
    )
    assert refiled.status_code == 200, refiled.text
    assert refiled.json()["category_id"] == "cat_shopping", "sanity: the list now shows Shopping"

    body = (await client.get("/api/v1/dashboard/categories",
                             params={"from_date": "2026-06-01", "to_date": "2026-06-30"})).json()
    by_cat = {c["category_id"]: c["total"] for c in body["items"]}
    assert by_cat.get("cat_shopping") == pytest.approx(100.0), (
        f"after re-filing the split 100.00 row to Shopping from the list (which now shows Shopping), the "
        f"category figures read {by_cat}: nothing reached Shopping and Groceries/Food & Drinks keep 30/70, "
        "with no sign on the row that its parts, not its category, decide the figures"
    )


async def _split_row(client: AsyncClient, db: AsyncSession, txn_id: str) -> None:
    db.add(Transaction(id=txn_id, account_id="acc_a13r", booking_date=date(2026, 6, 2),
                       value_date=date(2026, 6, 2), amount=-100.0, currency="EUR",
                       category_id="cat_groceries", counterparty_name=f"Hypermarkt {txn_id}",
                       is_internal_transfer=False))
    await db.commit()
    split = await client.patch(f"/api/v1/transactions/{txn_id}", json={"splits": [
        {"category_id": "cat_groceries", "amount": -30.0},
        {"category_id": "cat_dining", "amount": -70.0},
    ]})
    assert split.status_code == 200, split.text


async def test_the_selection_files_a_split_row_whole_and_nothing_else_drops_parts(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(Account(id="acc_a13r", iban="NL00SPLT0000000014", name="Main", balance=0.0,
                           currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    await db_session.flush()
    for txn_id in ("txn_a13r_bulk", "txn_a13r_question", "txn_a13r_drawer", "txn_a13r_same"):
        await _split_row(client, db_session, txn_id)

    # The selection bar files the ticked rows whole.
    bulk = await client.post("/api/v1/transactions/bulk-categorize", json={
        "transaction_ids": ["txn_a13r_bulk"], "category_id": "cat_shopping", "remember": False,
        "file_whole": True,
    })
    assert bulk.status_code == 200, bulk.text
    # The question screen answers for a counterparty and never shows the parts: they stand.
    answer = await client.post("/api/v1/transactions/bulk-categorize", json={
        "transaction_ids": ["txn_a13r_question"], "category_id": "cat_shopping", "remember": True,
    })
    assert answer.status_code == 200, answer.text
    # The detail drawer sets a category beside its split editor: the parts stand.
    drawer = await client.patch("/api/v1/transactions/txn_a13r_drawer", json={"category_id": "cat_shopping"})
    assert drawer.status_code == 200, drawer.text
    assert len(drawer.json()["splits"]) == 2
    # The selection bar on a row already under the category moves nothing and keeps its parts.
    same = await client.post("/api/v1/transactions/bulk-categorize", json={
        "transaction_ids": ["txn_a13r_same"], "category_id": "cat_groceries", "remember": False,
        "file_whole": True,
    })
    assert same.status_code == 200, same.text

    body = (await client.get("/api/v1/dashboard/categories",
                             params={"from_date": "2026-06-01", "to_date": "2026-06-30"})).json()
    by_cat = {c["category_id"]: c["total"] for c in body["items"]}
    assert by_cat.get("cat_shopping") == pytest.approx(100.0), by_cat
    assert by_cat.get("cat_groceries") == pytest.approx(90.0), by_cat
    assert by_cat.get("cat_dining") == pytest.approx(210.0), by_cat
