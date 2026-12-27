"""Tests for F12: portable JSON data export."""
from __future__ import annotations

import json
from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.manual_asset import ManualAsset
from app.models.transaction import Transaction


async def _seed(db: AsyncSession) -> None:
    db.add(
        Account(
            id="acc_x",
            iban="NL00BANK0000000001",
            name="Checking",
            balance=100.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
            is_own_account=True,
        )
    )
    db.add(ManualAsset(id="ast_x", name="House", kind="property", current_value=1.0, currency="EUR", is_active=True))
    await db.flush()
    db.add(
        Transaction(
            id="t_x",
            account_id="acc_x",
            booking_date=date(2026, 6, 1),
            value_date=date(2026, 6, 1),
            amount=-12.5,
            currency="EUR",
            is_internal_transfer=False,
        )
    )
    await db.commit()


@pytest.mark.asyncio
async def test_export_data_bundle(client: AsyncClient, db_session: AsyncSession) -> None:
    await _seed(db_session)

    resp = await client.get("/api/v1/system/export/data")
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("application/json")
    assert "attachment" in resp.headers["content-disposition"]

    bundle = json.loads(resp.content)
    assert bundle["meta"]["format"] == "balance.data-export"
    # Version 2 since #1850: amounts are text (`test_exports_send_amounts_as_text.py`).
    assert bundle["meta"]["version"] == 2
    assert bundle["meta"]["transactions_truncated"] is False
    assert {a["name"] for a in bundle["accounts"]} == {"Checking"}
    assert {m["name"] for m in bundle["manual_assets"]} == {"House"}
    assert bundle["manual_assets"][0]["is_liability"] is False
    assert len(bundle["transactions"]) == 1
    assert bundle["transactions"][0]["amount"] == "-12.50"


@pytest.mark.asyncio
async def test_export_carries_the_report_exclusion(client: AsyncClient, db_session: AsyncSession) -> None:
    """A booking the reader left out of the reports says so in the export (#919): the
    column is the reader's own decision, and a bundle without it reads as if every row counted."""
    await _seed(db_session)
    txn = await db_session.get(Transaction, "t_x")
    assert txn is not None
    txn.excluded_from_reports = True
    await db_session.commit()

    resp = await client.get("/api/v1/system/export/data")
    assert resp.status_code == 200, resp.text
    assert json.loads(resp.content)["transactions"][0]["excluded_from_reports"] is True


@pytest.mark.asyncio
async def test_export_carries_a_rows_split_parts_and_the_readers_label(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """TXN-6 (#2825): a row's split parts and the reader's own counterparty label are the reader's
    work; a bundle without them books a split receipt wholly under one category and loses every
    label. The parts' amounts are text on the row's grid, like every other amount here."""
    await _seed(db_session)
    txn = await db_session.get(Transaction, "t_x")
    assert txn is not None
    txn.category_id = "cat_groceries"
    await db_session.commit()
    written = await client.patch(
        "/api/v1/transactions/t_x",
        json={
            "splits": [
                {"category_id": "cat_groceries", "amount": -2.5, "note": "bread"},
                {"category_id": "cat_dining", "amount": -10.0},
            ],
            "counterparty_label": "Hypermarkt Utrecht",
        },
    )
    assert written.status_code == 200, written.text

    resp = await client.get("/api/v1/system/export/data")
    assert resp.status_code == 200, resp.text
    row = json.loads(resp.content)["transactions"][0]
    assert row["counterparty_label"] == "Hypermarkt Utrecht"
    assert row["splits"] == [
        {"category_id": "cat_groceries", "amount": "-2.50", "note": "bread"},
        {"category_id": "cat_dining", "amount": "-10.00", "note": None},
    ]


@pytest.mark.asyncio
async def test_export_row_without_splits_or_label_says_none(client: AsyncClient, db_session: AsyncSession) -> None:
    """An unsplit, unlabelled row carries both keys as null, so a reader of the bundle can tell
    "not split" from a bundle that never carried the field (TXN-6)."""
    await _seed(db_session)
    resp = await client.get("/api/v1/system/export/data")
    row = json.loads(resp.content)["transactions"][0]
    assert row["splits"] is None
    assert row["counterparty_label"] is None


@pytest.mark.asyncio
async def test_export_split_parts_on_the_rows_own_grid_and_unreadable_shapes(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A part's amount is on the ROW's currency grid (JPY: no decimals), a part whose stored amount
    reads as no number keeps a null amount, and a stored value that is no list fails no export
    (TXN-6)."""
    await _seed(db_session)
    db_session.add_all([
        Transaction(id="t_jpy", account_id="acc_x", booking_date=date(2026, 6, 2), amount=-1234.0,
                    currency="JPY", is_internal_transfer=False,
                    splits=[{"category_id": "cat_groceries", "amount": -234.0},
                            {"category_id": "cat_dining", "amount": "x"}]),
        Transaction(id="t_odd", account_id="acc_x", booking_date=date(2026, 6, 3), amount=-5.0,
                    currency="EUR", is_internal_transfer=False, splits=5),
    ])
    await db_session.commit()

    resp = await client.get("/api/v1/system/export/data")
    assert resp.status_code == 200, resp.text
    rows = {t["id"]: t for t in json.loads(resp.content)["transactions"]}
    assert rows["t_jpy"]["splits"] == [
        {"category_id": "cat_groceries", "amount": "-234", "note": None},
        {"category_id": "cat_dining", "amount": None, "note": None},
    ]
    assert rows["t_odd"]["splits"] is None
