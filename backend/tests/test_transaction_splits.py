"""Split validate-on-write. Split parts must reconcile to the parent
transaction (same sign, sum within a cent, real categories) or the PATCH is rejected."""
from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio


async def _seed_txn(db: AsyncSession, amount: float = -100.0) -> str:
    db.add(
        Account(id="acc_s", iban="NL00SPLT0000000001", name="Main", balance=0.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True)
    )
    await db.flush()
    db.add(
        Transaction(id="txn_s", account_id="acc_s", booking_date=date(2026, 6, 1),
                    value_date=date(2026, 6, 1), amount=amount, currency="EUR",
                    category_id="cat_groceries", counterparty_name="Shop",
                    is_internal_transfer=False)
    )
    await db.commit()
    return "txn_s"


async def test_valid_splits_are_accepted(client: AsyncClient, db_session: AsyncSession) -> None:
    tid = await _seed_txn(db_session, -100.0)
    resp = await client.patch(
        f"/api/v1/transactions/{tid}",
        json={"splits": [
            {"category_id": "cat_groceries", "amount": -30.0},
            {"category_id": "cat_dining", "amount": -70.0},
        ]},
    )
    assert resp.status_code == 200, resp.text


async def test_splits_must_sum_to_parent(client: AsyncClient, db_session: AsyncSession) -> None:
    tid = await _seed_txn(db_session, -100.0)
    resp = await client.patch(
        f"/api/v1/transactions/{tid}",
        json={"splits": [
            {"category_id": "cat_groceries", "amount": -30.0},
            {"category_id": "cat_dining", "amount": -50.0},  # sums to -80, not -100
        ]},
    )
    assert resp.status_code == 422
    assert "sum" in resp.json()["detail"].lower()


async def test_split_sign_must_match_parent(client: AsyncClient, db_session: AsyncSession) -> None:
    tid = await _seed_txn(db_session, -100.0)
    resp = await client.patch(
        f"/api/v1/transactions/{tid}",
        json={"splits": [
            {"category_id": "cat_groceries", "amount": -130.0},
            {"category_id": "cat_dining", "amount": 30.0},  # sums to -100 but wrong sign
        ]},
    )
    assert resp.status_code == 422


async def test_split_unknown_category_rejected(client: AsyncClient, db_session: AsyncSession) -> None:
    tid = await _seed_txn(db_session, -100.0)
    resp = await client.patch(
        f"/api/v1/transactions/{tid}",
        json={"splits": [
            {"category_id": "cat_groceries", "amount": -30.0},
            {"category_id": "cat_nope", "amount": -70.0},
        ]},
    )
    assert resp.status_code == 422


async def test_split_zero_amount_rejected(client: AsyncClient, db_session: AsyncSession) -> None:
    tid = await _seed_txn(db_session, -100.0)
    resp = await client.patch(
        f"/api/v1/transactions/{tid}",
        json={"splits": [
            {"category_id": "cat_groceries", "amount": -100.0},
            {"category_id": "cat_dining", "amount": 0.0},
        ]},
    )
    assert resp.status_code == 422


async def test_split_reflected_in_category_breakdown(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """End-to-end M1: a split expense is attributed to its parts' categories in the
    dashboard category breakdown, not double-counted onto the parent category."""
    tid = await _seed_txn(db_session, -100.0)  # parent category cat_groceries, 2026-06-01
    resp = await client.patch(
        f"/api/v1/transactions/{tid}",
        json={"splits": [
            {"category_id": "cat_groceries", "amount": -30.0},
            {"category_id": "cat_dining", "amount": -70.0},
        ]},
    )
    assert resp.status_code == 200, resp.text

    body = (
        await client.get("/api/v1/dashboard/categories?from_date=2026-06-01&to_date=2026-06-30")
    ).json()
    by_cat = {c["category_id"]: c["total"] for c in body["items"]}
    assert by_cat.get("cat_groceries") == pytest.approx(30.0)  # split part, not the full 100
    assert by_cat.get("cat_dining") == pytest.approx(70.0)
