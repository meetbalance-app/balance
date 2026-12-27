"""A bank link whose accounts are all closed logs a round that ran, not one that failed (#2172, item 4).

The owner's rule of #1296: a round that synced no account while a bank is linked failed. Since
#1078 the sync reads no closed account, so a link whose accounts the reader closed, all of them,
syncs none on every round, and each round was written as `sync.failed` with "No account could be
synchronized": "Last" never moved, for accounts closed on purpose. A round with no open account to
read ran. A round that had an open account and synced none still failed, and so does a link with no
account stored at all, or a round that ended in an error of its own.
"""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.activity_event import ActivityEvent
from app.models.enable_banking_session import EnableBankingSession
from app.schemas.dashboard import SyncStatus
from app.services.sync_history import record_sync_outcome

pytestmark = pytest.mark.asyncio


async def _linked(db: AsyncSession, *accounts: tuple[str, date | None]) -> None:
    db.add(EnableBankingSession(session_id="sess-closed", aspsp_name="Test Bank", authorized=True))
    for account_id, closed_on in accounts:
        db.add(
            Account(
                id=account_id,
                iban=f"NL00TEST-{account_id}",
                name=account_id,
                balance=0.0,
                currency="EUR",
                is_active=True,
                is_manual=False,
                closed_on=closed_on,
            )
        )
    # A hand-kept account beside them is no account a sync reads.
    db.add(Account(id="cash", iban="MANUAL-CASH", name="Cash", balance=0.0, currency="EUR",
                   is_active=True, is_manual=True))
    await db.commit()


async def _event(db: AsyncSession, outcome: SyncStatus) -> ActivityEvent:
    await record_sync_outcome(db, outcome, scheduled=True)
    rows = (await db.execute(select(ActivityEvent))).scalars().all()
    assert len(rows) == 1
    return rows[0]


async def test_a_round_over_closed_accounts_only_ran(db_session: AsyncSession) -> None:
    await _linked(db_session, ("acc-a", date(2026, 8, 31)), ("acc-b", date(2026, 9, 30)))
    row = await _event(db_session, SyncStatus(status="ok", accounts_synced=0, accounts_total=0))
    assert (row.event, row.failed) == ("sync.ran", False)
    assert row.detail_json["error"] is None


async def test_a_lapsed_consent_over_closed_accounts_only_ran(db_session: AsyncSession) -> None:
    """The lapsed consent's note on a closed account is about an account no round reads."""
    await _linked(db_session, ("acc-a", date(2026, 8, 31)))
    outcome = SyncStatus(
        status="ok", accounts_synced=0, account_errors={"acc-a": "session_expired: link the bank again"}
    )
    row = await _event(db_session, outcome)
    assert (row.event, row.failed) == ("sync.ran", False)


async def test_an_open_account_beside_them_that_synced_nothing_failed(db_session: AsyncSession) -> None:
    await _linked(db_session, ("acc-a", date(2026, 8, 31)), ("acc-b", None))
    row = await _event(db_session, SyncStatus(status="ok", accounts_synced=0, accounts_total=1))
    assert (row.event, row.failed) == ("sync.failed", True)
    assert row.detail_json["error"] == "No account could be synchronized"


async def test_a_link_with_no_account_stored_still_failed(db_session: AsyncSession) -> None:
    await _linked(db_session)
    row = await _event(db_session, SyncStatus(status="ok", accounts_synced=0))
    assert (row.event, row.failed) == ("sync.failed", True)


async def test_a_round_that_ended_in_an_error_failed_whatever_is_closed(db_session: AsyncSession) -> None:
    await _linked(db_session, ("acc-a", date(2026, 8, 31)))
    row = await _event(
        db_session, SyncStatus(status="ok", accounts_synced=0, last_error="bank did not answer")
    )
    assert (row.event, row.failed) == ("sync.failed", True)
    assert row.detail_json["error"] == "bank did not answer"
