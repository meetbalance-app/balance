from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account


@pytest.mark.asyncio
async def test_list_accounts_shows_only_active_accounts(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    db_session.add_all(
        [
            Account(
                id="acc_real_1",
                iban="NL12ABNA0123456789",
                name="Betaalrekening",
                balance=100.0,
                currency="EUR",
                is_active=False,
                is_manual=False,
            ),
            Account(
                id="acc_uuid_1",
                iban="11111111-2222-4333-8444-555555555555",
                name="11111111-2222-4333-8444-555555555555",
                balance=0.0,
                currency="EUR",
                is_active=True,
                is_manual=False,
            ),
        ]
    )
    await db_session.flush()

    resp = await client.get("/api/v1/accounts")
    assert resp.status_code == 200
    payload = resp.json()

    ibans = {item["iban"] for item in payload}
    assert "NL12ABNA0123456789" not in ibans
    assert "11111111-2222-4333-8444-555555555555" in ibans


@pytest.mark.asyncio
async def test_patch_account_can_toggle_is_own_account(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    account = Account(
        id="acc_toggle_own",
        iban="NL13ABNA0123456789",
        name="Betaalrekening",
        balance=100.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
        is_own_account=True,
    )
    db_session.add(account)
    await db_session.flush()

    resp = await client.patch(
        "/api/v1/accounts/acc_toggle_own",
        json={"is_own_account": False},
    )
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["id"] == "acc_toggle_own"
    assert payload["is_own_account"] is False


@pytest.mark.asyncio
async def test_patch_account_balance_updates_dashboard_summary(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    account = Account(
        id="acc_manual_savings",
        iban="NL14ABNA0123456789",
        name="Spaarrekening",
        balance=1000.0,
        currency="EUR",
        is_active=True,
        is_manual=True,
        is_own_account=True,
    )
    db_session.add(account)
    await db_session.flush()

    before = await client.get("/api/v1/dashboard/summary")
    assert before.status_code == 200
    assert before.json()["net_worth"] == pytest.approx(1000.0)

    patch_resp = await client.patch(
        "/api/v1/accounts/acc_manual_savings",
        json={"balance": 3250.75},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["balance"] == pytest.approx(3250.75)

    after = await client.get("/api/v1/dashboard/summary")
    assert after.status_code == 200
    assert after.json()["net_worth"] == pytest.approx(3250.75)
