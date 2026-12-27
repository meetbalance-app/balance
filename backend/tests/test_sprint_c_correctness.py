"""Regression tests for Sprint C — correctness & robustness.

Covers: category protection (2.4/2.5), the account delete cascade & currency validation
(2.2/2.3) and config bounds (6.5).
"""
from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.rule import Rule
from app.models.transaction import Transaction


@pytest.mark.asyncio
async def test_system_category_cannot_be_archived(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    cat = Category(id="cat_sys_lock", name="Systeem", is_system=True)
    db_session.add(cat)
    await db_session.commit()

    resp = await client.patch(
        "/api/v1/categories/cat_sys_lock", json={"is_archived": True}
    )
    assert resp.status_code == 400

    db_session.expire_all()
    refreshed = await db_session.get(Category, "cat_sys_lock")
    assert refreshed is not None
    assert refreshed.is_archived is False


@pytest.mark.asyncio
async def test_hard_delete_category_blocked_by_rule(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    cat = Category(id="cat_ruled", name="Met Regel", is_system=False)
    db_session.add(cat)
    await db_session.flush()
    db_session.add(
        Rule(pattern=r"albert", match_field="description", category_id="cat_ruled")
    )
    await db_session.commit()

    resp = await client.delete("/api/v1/categories/cat_ruled", params={"hard": "true"})
    assert resp.status_code == 409

    db_session.expire_all()
    assert await db_session.get(Category, "cat_ruled") is not None


@pytest.mark.asyncio
async def test_manual_account_create_rejects_bad_currency(client: AsyncClient) -> None:
    resp = await client.post(
        "/api/v1/accounts",
        json={
            "iban": "NL11RABO0123456789",
            "name": "Test",
            "currency": "EURO",  # 4 letters → invalid
            "account_kind": "savings",
        },
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_delete_manual_account_blocked_with_transactions(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    account = Account(
        id="acc_manual_txn",
        iban="NL22INGB0009876543",
        name="Handmatig",
        balance=100.0,
        currency="EUR",
        is_active=True,
        is_manual=True,
        is_own_account=True,
    )
    db_session.add(account)
    await db_session.flush()
    db_session.add(
        Transaction(
            id="txn_block_delete",
            account_id="acc_manual_txn",
            booking_date=date(2026, 5, 1),
            amount=-10.0,
            currency="EUR",
        )
    )
    await db_session.commit()

    resp = await client.delete("/api/v1/accounts/acc_manual_txn")
    assert resp.status_code == 409

    db_session.expire_all()
    assert await db_session.get(Account, "acc_manual_txn") is not None

    # force=true is an explicit, confirmed user action: it deletes the manual account and
    # cascades away its linked transactions.
    forced = await client.delete("/api/v1/accounts/acc_manual_txn?force=true")
    assert forced.status_code == 204

    db_session.expire_all()
    assert await db_session.get(Account, "acc_manual_txn") is None
    assert await db_session.get(Transaction, "txn_block_delete") is None


def test_settings_reject_invalid_sync_interval(tmp_path) -> None:
    from app.core.config import Settings

    cert = tmp_path / "balance.pem"
    cert.write_text("dummy")
    cert.chmod(0o600)
    with pytest.raises(ValueError, match="SYNC_INTERVAL_HOURS"):
        Settings(
            SECRET_KEY="x" * 40,
            ENABLE_BANKING_APP_ID="app-id",
            ENABLE_BANKING_CERT_PATH=cert,
            SYNC_INTERVAL_HOURS=0,
        )
