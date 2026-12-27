"""Step C: a user can type an Enable-Banking-synced account savings/checking.

Before, ``PATCH /accounts/{id}`` only wrote ``manual_account_kind`` for manual accounts
(``and account.is_manual``), so a synced savings account could not be included in the savings
tile. The guard is relaxed to accept any account; these tests pin that a synced account can now
be typed and that a blank type is rejected by the schema.
"""
from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account


async def _synced_account(db_session: AsyncSession) -> Account:
    account = Account(
        id="eb_synced_1",
        iban="NL91ABNA0417164300",
        name="Spaarrekening (synced)",
        balance=5000.0,
        currency="EUR",
        is_active=True,
        is_manual=False,  # Enable-Banking-synced
        is_own_account=True,
        manual_account_kind=None,  # untyped, as sync leaves it
    )
    db_session.add(account)
    await db_session.commit()
    return account


@pytest.mark.asyncio
async def test_patch_types_a_synced_account_savings(client: AsyncClient, db_session: AsyncSession):
    await _synced_account(db_session)

    resp = await client.patch("/api/v1/accounts/eb_synced_1", json={"manual_account_kind": "savings"})

    assert resp.status_code == 200
    assert resp.json()["manual_account_kind"] == "savings"

    refreshed = await db_session.get(Account, "eb_synced_1")
    await db_session.refresh(refreshed)
    assert refreshed.manual_account_kind == "savings"
    assert refreshed.is_manual is False  # still a synced account; only its type changed


@pytest.mark.asyncio
async def test_patch_can_retype_a_synced_account_checking(client: AsyncClient, db_session: AsyncSession):
    account = await _synced_account(db_session)
    account.manual_account_kind = "savings"
    await db_session.commit()

    resp = await client.patch("/api/v1/accounts/eb_synced_1", json={"manual_account_kind": "checking"})

    assert resp.status_code == 200
    assert resp.json()["manual_account_kind"] == "checking"


@pytest.mark.asyncio
async def test_patch_rejects_invalid_kind(client: AsyncClient, db_session: AsyncSession):
    await _synced_account(db_session)

    resp = await client.patch("/api/v1/accounts/eb_synced_1", json={"manual_account_kind": "brokerage"})

    assert resp.status_code == 422  # not in Literal["savings", "checking", "card"]
