"""Tests for batch-5 backend items: regex validation, reset overrides, excluded-from-cashflow."""
from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction


@pytest.mark.asyncio
async def test_rule_create_rejects_invalid_regex(client: AsyncClient) -> None:
    resp = await client.post(
        "/api/v1/rules",
        json={
            "pattern": "[unclosed",  # invalid regex
            "match_field": "description",
            "category_id": "cat_groceries",
            "priority": 5,
        },
    )
    assert resp.status_code == 422
    body = resp.json()
    assert any("regex" in str(err).lower() for err in body.get("detail", []))


@pytest.mark.asyncio
async def test_rule_update_rejects_invalid_regex(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    create = await client.post(
        "/api/v1/rules",
        json={
            "pattern": r"valid\s+pattern",
            "match_field": "description",
            "category_id": "cat_groceries",
        },
    )
    assert create.status_code == 201
    # The write response wraps the rule: it also reports what applying it moved.
    rule_id = create.json()["rule"]["id"]

    update = await client.patch(
        f"/api/v1/rules/{rule_id}",
        json={"pattern": "(bad"},
    )
    assert update.status_code == 422


@pytest.mark.asyncio
async def test_reset_manual_overrides(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    account = Account(
        id="acc_reset",
        iban="NL77ABNA0123456789",
        name="Reset Account",
        balance=0.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
        is_own_account=True,
    )
    db_session.add(account)
    txn = Transaction(
        id="txn_reset_1",
        account_id="acc_reset",
        booking_date=date(2026, 5, 1),
        amount=-10.0,
        currency="EUR",
        category_id="cat_groceries",
        is_manual_override=True,
    )
    db_session.add(txn)
    await db_session.flush()
    await db_session.commit()

    resp = await client.post(
        "/api/v1/transactions/reset-manual-overrides",
        json={"confirm": True},
    )
    assert resp.status_code == 200
    assert resp.json()["reset"] >= 1

    db_session.expire_all()
    refreshed = await db_session.get(Transaction, "txn_reset_1")
    assert refreshed is not None
    assert refreshed.is_manual_override is False


@pytest.mark.asyncio
async def test_excluded_from_cashflow_filters_summary(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    account = Account(
        id="acc_excl",
        iban="NL88ABNA0123456789",
        name="Excl Account",
        balance=0.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
        is_own_account=True,
    )
    excluded_cat = Category(
        id="cat_construction_deposit",
        name="Bouwdepot",
        is_excluded_from_cashflow=True,
        is_system=False,
    )
    db_session.add_all([account, excluded_cat])
    db_session.add_all([
        Transaction(
            id="txn_excl_expense",
            account_id="acc_excl",
            booking_date=date(2026, 5, 10),
            amount=-5000.0,
            currency="EUR",
            category_id="cat_construction_deposit",
        ),
        Transaction(
            id="txn_normal_expense",
            account_id="acc_excl",
            booking_date=date(2026, 5, 10),
            amount=-100.0,
            currency="EUR",
            category_id="cat_groceries",
        ),
    ])
    await db_session.flush()
    await db_session.commit()

    resp = await client.get(
        "/api/v1/dashboard/summary",
        params={"from_date": "2026-05-01", "to_date": "2026-05-31"},
    )
    assert resp.status_code == 200
    payload = resp.json()
    # The construction-deposit (`Bouwdepot`) expense (5000) MUST fall outside total_expenses_month.
    assert payload["total_expenses_month"] == pytest.approx(100.0)


@pytest.mark.asyncio
async def test_category_soft_delete_archives_by_default(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    cat = Category(id="cat_archive_me", name="Te Archiveren", is_system=False)
    db_session.add(cat)
    await db_session.flush()
    await db_session.commit()

    resp = await client.delete("/api/v1/categories/cat_archive_me")
    assert resp.status_code == 204

    db_session.expire_all()
    refreshed = await db_session.get(Category, "cat_archive_me")
    assert refreshed is not None  # not hard-deleted
    assert refreshed.is_archived is True

    listed = await client.get("/api/v1/categories")
    assert listed.status_code == 200
    ids = [c["id"] for c in listed.json()]
    assert "cat_archive_me" not in ids

    with_archived = await client.get(
        "/api/v1/categories", params={"include_archived": "true"}
    )
    ids_all = [c["id"] for c in with_archived.json()]
    assert "cat_archive_me" in ids_all
