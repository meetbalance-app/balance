from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.account_balance_adjustment import AccountBalanceAdjustment


@pytest.mark.asyncio
async def test_create_manual_account_reactivates_existing_manual(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    account = Account(
        id="manual_old_1",
        iban="NL11ABNA0123456789",
        name="Oude Spaarrekening",
        balance=10.0,
        currency="EUR",
        is_active=False,
        is_manual=True,
    )
    db_session.add(account)
    await db_session.flush()

    # Without ?force=true the POST now answers 409 on an existing IBAN.
    conflict = await client.post(
        "/api/v1/accounts",
        json={
            "iban": "NL11 ABNA 0123 4567 89",
            "name": "Nieuwe Spaarrekening",
            "balance": 250.5,
            "currency": "eur",
        },
    )
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["existing_account"]["id"] == "manual_old_1"

    resp = await client.post(
        "/api/v1/accounts?force=true",
        json={
            "iban": "NL11 ABNA 0123 4567 89",
            "name": "Nieuwe Spaarrekening",
            "balance": 250.5,
            "currency": "eur",
        },
    )

    assert resp.status_code == 200
    payload = resp.json()
    assert payload["id"] == "manual_old_1"
    assert payload["iban"] == "NL11ABNA0123456789"
    assert payload["name"] == "Nieuwe Spaarrekening"
    assert payload["balance"] == 250.5
    assert payload["currency"] == "EUR"
    assert payload["is_active"] is True
    assert payload["is_manual"] is True
    assert payload["is_own_account"] is True
    assert payload["manual_account_kind"] == "savings"
    # A stated balance on ?force=true is a restatement, and a restatement that moves the figure
    # is logged like every other change of it (#629): 10.0 → 250.5.
    rows = (
        await db_session.execute(
            select(AccountBalanceAdjustment).where(AccountBalanceAdjustment.account_id == "manual_old_1")
        )
    ).scalars().all()
    assert [(r.old_balance, r.new_balance) for r in rows] == [(10.0, 250.5)]


@pytest.mark.asyncio
async def test_create_manual_account_returns_existing_synced_account(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    synced = Account(
        id="synced_acc_1",
        iban="NL22ABNA0123456789",
        name="Betaalrekening",
        balance=999.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
    )
    db_session.add(synced)
    await db_session.flush()

    # A synced IBAN must NEVER be overwritten by a manual POST.
    resp = await client.post(
        "/api/v1/accounts",
        json={
            "iban": "NL22ABNA0123456789",
            "name": "Mijn Spaarrekening",
            "balance": 1.0,
            "currency": "EUR",
        },
    )
    assert resp.status_code == 409
    detail = resp.json()["detail"]
    assert detail["existing_account"]["id"] == "synced_acc_1"
    assert detail["existing_account"]["is_manual"] is False

    # Even with ?force=true the synced account stays protected.
    forced = await client.post(
        "/api/v1/accounts?force=true",
        json={
            "iban": "NL22ABNA0123456789",
            "name": "Mijn Spaarrekening",
            "balance": 1.0,
            "currency": "EUR",
        },
    )
    assert forced.status_code == 409

    result = await db_session.execute(select(Account).where(Account.iban == "NL22ABNA0123456789"))
    accounts = result.scalars().all()
    assert len(accounts) == 1
    assert accounts[0].name == "Betaalrekening"
    assert accounts[0].balance == 999.0


@pytest.mark.asyncio
async def test_create_manual_account_without_name_uses_kind_default(
    client: AsyncClient,
) -> None:
    resp = await client.post(
        "/api/v1/accounts",
        json={
            "iban": "NL33ABNA0123456789",
            "account_kind": "checking",
            "balance": 0,
            "currency": "EUR",
        },
    )

    assert resp.status_code == 201
    payload = resp.json()
    assert payload["name"] == "Checking account"
    assert payload["is_manual"] is True
    assert payload["is_own_account"] is True
    assert payload["manual_account_kind"] == "checking"
