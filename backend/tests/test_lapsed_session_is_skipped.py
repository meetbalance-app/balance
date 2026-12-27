"""A session past its stored `valid_until` is not spoken to (#1043, and the CLOSED_SESSION half
of #1034).

It went along on every scheduled run: `/sessions` failed softly, the first transaction page threw,
the account was booked as "interrupted mid-pagination" or as a provider error, and push + Apprise
fired "Sync failed" and "Bank connection disconnected" every six hours. Now: skipped before the
client opens, each of its accounts carries `session_expired` in the status, its date still counts
towards the expiry the header shows, and the disconnect is announced once per lapse.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.services import sync_service
from app.services.enable_banking import EnableBankingError
from tests.sync_harness import CHECKING, mock_client, wire_balance

pytestmark = pytest.mark.asyncio

LAPSED_ACCOUNT = {
    "uid": "acc-lapsed",
    "id": "acc-lapsed",
    "name": "Spaarrekening",
    "currency": "EUR",
    "cash_account_type": "SVGS",
    "account_id": {"iban": "NL01BANK0000000009"},
    "iban": "NL01BANK0000000009",
}
LIVE = {
    "session_id": "session-live",
    "access": {"valid_until": "2099-01-01T00:00:00Z"},
    "aspsp": {"name": "Livebank"},
    "accounts": [CHECKING],
}
LAPSED = {
    "session_id": "session-lapsed",
    "access": {"valid_until": "2026-08-30T00:00:00Z"},
    "aspsp": {"name": "ABN AMRO"},
    "accounts": [LAPSED_ACCOUNT],
}


def _reset() -> None:
    sync_service._is_syncing = False
    sync_service._last_sync_at = None
    sync_service._accounts_synced = 0
    sync_service._expiry_date = None


async def _run(db: AsyncSession, sessions: list[dict], client) -> AsyncMock:
    apprise = AsyncMock()
    with (
        patch("app.services.sync_service.load_sessions_db", AsyncMock(return_value=sessions)),
        patch("app.services.sync_service.upsert_session_db", AsyncMock(return_value=None)),
        patch("app.services.sync_service.EnableBankingClient", return_value=client),
        patch("app.services.notification_channels.dispatch_apprise_notification", apprise),
        patch("app.services.push_notifications.notify_sync_error", AsyncMock()),
        patch("app.services.push_notifications.notify_token_expiry", AsyncMock()),
    ):
        await sync_service.sync_all_accounts(db)
    return apprise


async def test_the_lapsed_session_is_not_spoken_to_and_the_live_one_still_syncs(db_session: AsyncSession) -> None:
    _reset()
    client = mock_client([CHECKING], {CHECKING["uid"]: wire_balance("100.00")})

    apprise = await _run(db_session, [LIVE, LAPSED], client)

    asked = [call.args[0] for call in client.__aenter__.return_value.get_session.await_args_list]
    assert asked == ["session-live"], "only the live session's expiry is refreshed"
    rows = (await db_session.execute(select(Account.id))).scalars().all()
    assert CHECKING["uid"] in rows and LAPSED_ACCOUNT["uid"] not in rows
    status = sync_service.get_sync_status()
    assert status.account_errors[LAPSED_ACCOUNT["uid"]].startswith("session_expired: consent for ABN AMRO lapsed on 2026-08-30")
    assert CHECKING["uid"] not in status.account_errors
    assert status.days_until_expiry is not None and status.days_until_expiry <= 0, "the header still says expired"
    assert "Sync failed" not in [call.kwargs.get("title") for call in apprise.await_args_list]


async def test_the_disconnect_is_announced_once_per_lapse(db_session: AsyncSession) -> None:
    _reset()
    client = mock_client([CHECKING], {CHECKING["uid"]: wire_balance("100.00")})

    first = await _run(db_session, [LIVE, LAPSED], client)
    second = await _run(db_session, [LIVE, LAPSED], client)

    def disconnects(mock: AsyncMock) -> int:
        return sum(1 for call in mock.await_args_list if call.kwargs.get("title") == "Bank connection disconnected")

    assert disconnects(first) == 1
    assert disconnects(second) == 0


async def test_a_lapsed_account_that_already_has_a_row_is_named_by_that_row(db_session: AsyncSession) -> None:
    """A re-link keeps the first uid (#1103): the error lands under the id the card knows."""
    _reset()
    db_session.add(Account(id="acc-old-uid", name="Spaarrekening", iban="NL01BANK0000000009", currency="EUR", balance=0.0, is_manual=False))
    await db_session.commit()
    client = mock_client([CHECKING], {CHECKING["uid"]: wire_balance("100.00")})

    await _run(db_session, [LIVE, LAPSED], client)

    errors = sync_service.get_sync_status().account_errors
    assert "acc-old-uid" in errors and "acc-lapsed" not in errors


def test_closed_session_and_a_410_count_as_the_session_being_gone_and_a_bare_401_does_not() -> None:
    assert EnableBankingError("x", status_code=400, error_code="CLOSED_SESSION").is_session_interrupted
    assert EnableBankingError("x", status_code=410).is_session_interrupted
    assert not EnableBankingError("x", status_code=401).is_session_interrupted, "Wrong signature is the key, not the session"
