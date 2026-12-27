"""A reload refused for a closed account leaves `/sync/status` as it was (#2172, item 5).

`force_sync_account` took the sync slot first and read the closing day after it: taking the slot
clears the last run's error and its per-account errors, and the refusal then wrote "Reload failed"
over the phase. So a 409 for a closed account, reachable by a direct call to `POST /sync/force`,
erased what the screen reported about the last real run. The refusal now comes before the slot is
taken, and the status keeps every word of the last run.
"""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import patch

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.enable_banking_session import EnableBankingSession, EnableBankingSessionAccount
from app.services import sync_service

pytestmark = pytest.mark.asyncio

LAST_RUN = {"acc-open-2172": "502 from the bank"}


async def test_a_refused_reload_of_a_closed_account_keeps_the_last_runs_errors(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_session.add(EnableBankingSession(session_id="s-2172", authorized=True, closed=False))
    db_session.add(
        EnableBankingSessionAccount(
            session_id="s-2172", uid="uid-2172", account_id="acc-2172", iban="NL01BANK0000002172"
        )
    )
    db_session.add(
        Account(
            id="acc-2172", iban="NL01BANK0000002172", name="Closed 2172", balance=50.0,
            currency="EUR", is_active=True, is_manual=False,
            closed_on=today_local() - timedelta(days=3),
        )
    )
    await db_session.commit()
    # The last run, as `/sync/status` reports it: one account failed, the round said so.
    monkeypatch.setattr(sync_service, "_is_syncing", False)
    monkeypatch.setattr(sync_service, "_account_errors", dict(LAST_RUN))
    monkeypatch.setattr(sync_service, "_last_error", "1 account(s) could not be synchronized")
    monkeypatch.setattr(sync_service, "_phase", "completed")
    monkeypatch.setattr(sync_service, "_progress_message", "Sync complete with 1 error(s)")
    monkeypatch.setattr(sync_service, "_accounts_synced", 3)
    before = (await client.get("/api/v1/sync/status")).json()

    with patch("app.services.sync_service.EnableBankingClient") as bank:
        response = await client.post("/api/v1/sync/force/s-2172", params={"account_uid": "uid-2172"})

    assert response.status_code == 409, response.text
    assert "closed" in response.json()["detail"]
    bank.assert_not_called()
    after = (await client.get("/api/v1/sync/status")).json()
    assert after["account_errors"] == LAST_RUN
    assert after["last_error"] == "1 account(s) could not be synchronized"
    assert (after["phase"], after["progress_message"]) == ("completed", "Sync complete with 1 error(s)")
    assert after["accounts_synced"] == 3
    assert after["is_syncing"] is False
    assert after == before
