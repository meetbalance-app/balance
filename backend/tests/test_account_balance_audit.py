"""Tests for the audit log of balance adjustments and the rematch trigger on is_own_account."""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.account_balance_adjustment import AccountBalanceAdjustment


@pytest.mark.asyncio
async def test_patch_balance_creates_audit_log_entry(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    account = Account(
        id="manual_audit_1",
        iban="NL44ABNA0123456789",
        name="Spaarpot",
        balance=100.0,
        currency="EUR",
        is_active=True,
        is_manual=True,
    )
    db_session.add(account)
    await db_session.flush()

    resp = await client.patch(
        "/api/v1/accounts/manual_audit_1",
        json={"balance": 175.25, "balance_change_reason": "Correctie banksaldo"},
    )
    assert resp.status_code == 200
    assert resp.json()["balance"] == 175.25

    db_session.expire_all()
    rows = await db_session.execute(
        select(AccountBalanceAdjustment).where(
            AccountBalanceAdjustment.account_id == "manual_audit_1"
        )
    )
    entries = rows.scalars().all()
    assert len(entries) == 1
    assert entries[0].old_balance == 100.0
    assert entries[0].new_balance == 175.25
    assert entries[0].delta == pytest.approx(75.25)
    assert entries[0].reason == "Correctie banksaldo"

    log_resp = await client.get("/api/v1/accounts/manual_audit_1/balance-adjustments")
    assert log_resp.status_code == 200
    payload = log_resp.json()
    assert len(payload) == 1
    assert payload[0]["delta"] == pytest.approx(75.25)


@pytest.mark.asyncio
async def test_patch_balance_unchanged_does_not_log(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    account = Account(
        id="manual_audit_2",
        iban="NL55ABNA0123456789",
        name="Lopend",
        balance=42.0,
        currency="EUR",
        is_active=True,
        is_manual=True,
    )
    db_session.add(account)
    await db_session.flush()

    resp = await client.patch(
        "/api/v1/accounts/manual_audit_2",
        json={"balance": 42.0, "name": "Lopende rekening"},
    )
    assert resp.status_code == 200

    db_session.expire_all()
    rows = await db_session.execute(
        select(AccountBalanceAdjustment).where(
            AccountBalanceAdjustment.account_id == "manual_audit_2"
        )
    )
    assert rows.scalars().all() == []


@pytest.mark.asyncio
async def test_patch_is_own_account_triggers_rematch(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    account = Account(
        id="manual_rematch_1",
        iban="NL66ABNA0123456789",
        name="Spaar",
        balance=0.0,
        currency="EUR",
        is_active=True,
        is_manual=True,
        is_own_account=False,
    )
    db_session.add(account)
    await db_session.flush()

    with patch(
        "app.api.v1.endpoints.accounts._trigger_rematch",
        new=AsyncMock(return_value=None),
    ) as mocked:
        resp = await client.patch(
            "/api/v1/accounts/manual_rematch_1",
            json={"is_own_account": True},
        )
        assert resp.status_code == 200
        assert mocked.await_count == 1

    # No change → no rematch.
    with patch(
        "app.api.v1.endpoints.accounts._trigger_rematch",
        new=AsyncMock(return_value=None),
    ) as mocked_noop:
        resp = await client.patch(
            "/api/v1/accounts/manual_rematch_1",
            json={"is_own_account": True},
        )
        assert resp.status_code == 200
        assert mocked_noop.await_count == 0


@pytest.mark.asyncio
async def test_patch_low_balance_threshold_saved_and_clearable(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """R2: low_balance_threshold is stored and can be cleared with null."""
    account = Account(
        id="acc_low_bal_test",
        iban="NL77ABNA0123456789",
        name="Testrekening",
        balance=500.0,
        currency="EUR",
        is_active=True,
        is_manual=True,
    )
    db_session.add(account)
    await db_session.flush()

    # Stel drempel in
    resp = await client.patch(
        "/api/v1/accounts/acc_low_bal_test",
        json={"low_balance_threshold": 150.0},
    )
    assert resp.status_code == 200
    assert resp.json()["low_balance_threshold"] == 150.0

    # Check persistence
    db_session.expire_all()
    acc = await db_session.get(Account, "acc_low_bal_test")
    assert acc is not None
    assert acc.low_balance_threshold == pytest.approx(150.0)

    # Clear the threshold (null = back to the global setting)
    resp2 = await client.patch(
        "/api/v1/accounts/acc_low_bal_test",
        json={"low_balance_threshold": None},
    )
    assert resp2.status_code == 200
    assert resp2.json()["low_balance_threshold"] is None

    # Another PATCH without low_balance_threshold must NOT overwrite the threshold
    await client.patch(
        "/api/v1/accounts/acc_low_bal_test",
        json={"low_balance_threshold": 75.0},
    )
    resp_name = await client.patch(
        "/api/v1/accounts/acc_low_bal_test",
        json={"name": "Nieuwe naam"},
    )
    assert resp_name.status_code == 200
    db_session.expire_all()
    acc2 = await db_session.get(Account, "acc_low_bal_test")
    assert acc2 is not None
    assert acc2.low_balance_threshold == pytest.approx(75.0)  # ongewijzigd
