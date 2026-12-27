"""#1296: the completion stamp advances only on a round that synced at least one account.

`_last_sync_at` was set unconditionally at the end of `sync_all_accounts`, so a round in which
every account failed — or that had no linked account at all — put "Last: now" on the screen. The
durable column `accounts.last_synced` rolls back per failed account (#1093), so the next restart
then put the older date back: forward on a failure, backward on a restart.
"""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import sync_service
from app.services.enable_banking import EnableBankingError
from tests.sync_harness import CHECKING, mock_client, wire_balance

pytestmark = pytest.mark.asyncio

_SESSION = {
    "session_id": "session-stamp-001",
    "access": {"valid_until": "2099-11-15T00:00:00Z"},
    "accounts": [CHECKING],
}


async def _run(db: AsyncSession, client) -> sync_service.SyncStatus:
    sync_service._is_syncing = False
    sync_service._last_sync_at = None
    sync_service._accounts_synced = 0
    sync_service._expiry_date = None
    with (
        patch("app.services.sync_service.load_sessions_db", AsyncMock(return_value=[_SESSION])),
        patch("app.services.sync_service.upsert_session_db", AsyncMock(return_value=None)),
        patch("app.services.sync_service.EnableBankingClient", return_value=client),
    ):
        return await sync_service.sync_all_accounts(db)


async def test_a_round_in_which_every_account_failed_leaves_the_stamp_alone(db_session: AsyncSession) -> None:
    client = mock_client([CHECKING], {"acc-checking": wire_balance("120.00")})

    async def bank_is_down(account_id, date_from, date_to, on_truncation=None):
        # The provider's own error class, from the transactions phase: that is the failure the
        # per-account handler catches and counts, so the round runs to its end with every account
        # in `failed_account_ids`. (A balance that cannot be read is an absent balance, not a
        # failed account — `test_absent_balance.py`.)
        raise EnableBankingError("502 from the bank")
        yield  # pragma: no cover — makes this an async generator, as the client's is

    client.__aenter__.return_value.iter_transaction_pages = bank_is_down
    status = await _run(db_session, client)
    assert status.accounts_synced == 0
    assert status.last_sync_at is None, "a round that brought nothing is not a sync that happened"


async def test_a_round_that_synced_one_account_stamps(db_session: AsyncSession) -> None:
    status = await _run(db_session, mock_client([CHECKING], {"acc-checking": wire_balance("120.00")}))
    assert status.accounts_synced == 1
    assert status.last_sync_at is not None
