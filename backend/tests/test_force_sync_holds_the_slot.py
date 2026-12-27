"""A force-sync holds the same slot as the scheduled run (#1022).

`force_sync_account` never reserved the slot and never read `_is_syncing`; the scheduled run never
checked for a force. Both write the same rows and run the same passes after, and with `clear` the
force deleted first and then opened the provider client, so a concurrent writer waited on
`busy_timeout` and got "locked". Now the force reserves like `/trigger` does, releases in a
`finally`, and a taken slot is a 409.
"""

from __future__ import annotations

from datetime import date
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import sync as sync_endpoints
from app.models.account import Account
from app.models.enable_banking_session import EnableBankingSession, EnableBankingSessionAccount
from app.services import sync_service

pytestmark = pytest.mark.asyncio


async def _linked(db: AsyncSession) -> None:
    db.add(EnableBankingSession(session_id="s-slot", authorized=True, closed=False))
    db.add(EnableBankingSessionAccount(session_id="s-slot", uid="uid-slot", account_id="acc-slot", iban="NL91ABNA0417164300"))
    db.add(Account(id="acc-slot", iban="NL91ABNA0417164300", name="Testrekening", balance=0.0, currency="EUR", is_manual=False))
    await db.commit()


def _quiet_client() -> AsyncMock:
    client = AsyncMock()
    client.get_balances.return_value = []
    client.get_transactions.return_value = []
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=None)
    return client


async def _release_slot() -> None:
    async with sync_service._sync_state_lock:
        sync_service._is_syncing = False


async def test_a_force_sync_takes_the_slot_and_gives_it_back(db_session: AsyncSession) -> None:
    await _linked(db_session)
    await _release_slot()
    seen: dict[str, bool] = {}

    async def get_transactions(*_: object, **__: object) -> list:
        seen["syncing_while_at_the_provider"] = sync_service._is_syncing
        return []

    client = _quiet_client()
    client.get_transactions = get_transactions
    with patch("app.services.sync_service.EnableBankingClient", return_value=client):
        await sync_service.force_sync_account(db_session, session_id="s-slot", account_uid="uid-slot", from_date=date(2024, 1, 1))

    assert seen["syncing_while_at_the_provider"] is True, "the slot is held while the provider is spoken to"
    status = sync_service.get_sync_status()
    assert status.is_syncing is False and status.phase == "completed"


async def test_a_force_sync_while_a_run_holds_the_slot_is_refused_and_touches_nothing(db_session: AsyncSession) -> None:
    await _linked(db_session)
    await _release_slot()
    assert await sync_service.reserve_sync_run(phase="accounts", message="a scheduled run")
    client = _quiet_client()
    try:
        with patch("app.services.sync_service.EnableBankingClient", return_value=client), pytest.raises(sync_service.SyncBusyError):
            await sync_service.force_sync_account(db_session, session_id="s-slot", account_uid="uid-slot", clear=True)
        client.__aenter__.assert_not_awaited()
        assert sync_service._is_syncing is True, "the refused force did not release the run's slot"
    finally:
        await _release_slot()


async def test_the_slot_is_released_when_the_reload_fails(db_session: AsyncSession) -> None:
    await _linked(db_session)
    await _release_slot()
    client = _quiet_client()
    client.get_transactions.side_effect = RuntimeError("provider exploded")
    with patch("app.services.sync_service.EnableBankingClient", return_value=client), pytest.raises(RuntimeError):
        await sync_service.force_sync_account(db_session, session_id="s-slot", account_uid="uid-slot", from_date=date(2024, 1, 1))

    assert sync_service._is_syncing is False
    assert sync_service.get_sync_status().phase == "failed"


async def test_the_endpoint_answers_409_when_the_slot_is_taken(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    async def _busy(*_: object, **__: object) -> dict:
        raise sync_service.SyncBusyError("A sync is already in progress.")

    monkeypatch.setattr(sync_service, "force_sync_account", _busy)
    monkeypatch.setattr(sync_endpoints, "_check_rate_limit", lambda _ip: True)

    response = await client.post("/api/v1/sync/force/s-slot?account_uid=uid-slot")

    assert response.status_code == 409, response.text
    assert response.json()["detail"] == "A sync is already in progress."
