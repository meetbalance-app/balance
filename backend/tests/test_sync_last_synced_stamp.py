"""`last_synced` means the transaction phase finished — not that the bank listed the account (#1093).

The stamp used to be written in `_upsert_accounts`, the moment the provider returned the account,
and committed before a single transaction page was fetched. An account whose pagination then
failed rolled back its pages and kept a `last_synced` of "just now": the model, the card's
stale indicator and the `/metrics` freshness gauge all reported a successful sync that fetched
nothing. Here one account succeeds and one fails on its first page; the first is stamped, the
second keeps the stamp it had, and the gauge reads the old value when the only account failed.
"""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.enable_banking_session import EnableBankingSession
from app.services import sync_service
from app.services.enable_banking import EnableBankingError
from tests.test_metrics_endpoint import METRIC, _metric_value

OLD_STAMP = datetime(2026, 9, 1, 6, 0, 0)


def _wire_account(uid: str, iban: str) -> dict:
    return {
        "uid": uid,
        "id": uid,
        "name": f"Rekening {uid}",
        "currency": "EUR",
        "cash_account_type": "CACC",
        "account_id": {"iban": iban},
    }


def _client(accounts: list[dict], *, failing: set[str]):
    """A provider that lists every account and refuses the first transaction page of `failing`."""
    client = AsyncMock()
    client.get_session = AsyncMock(return_value={"accounts": accounts})

    async def get_balances(account_uid: str) -> list[dict]:
        return []

    client.get_balances = get_balances

    async def iter_transaction_pages(account_id, date_from, date_to, on_truncation=None):
        if account_id in failing:
            raise EnableBankingError("ASPSP timeout on the first page", status_code=502)
        yield []

    client.iter_transaction_pages = iter_transaction_pages
    client.get_transactions = AsyncMock(return_value=[])

    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=client)
    cm.__aexit__ = AsyncMock(return_value=False)
    return cm


async def _run(db: AsyncSession, accounts: list[dict], *, failing: set[str]) -> None:
    sync_service._is_syncing = False
    sync_service._last_sync_at = None
    sync_service._accounts_synced = 0
    sync_service._expiry_date = None
    session_fixture = {
        "session_id": "session-stamp-001",
        "access": {"valid_until": "2099-11-15T00:00:00Z"},
        "accounts": accounts,
    }
    with (
        patch("app.services.sync_service.load_sessions_db", AsyncMock(return_value=[session_fixture])),
        patch("app.services.sync_service.upsert_session_db", AsyncMock(return_value=None)),
        patch("app.services.sync_service.EnableBankingClient", return_value=_client(accounts, failing=failing)),
    ):
        await sync_service.sync_all_accounts(db)


async def _stamp(db: AsyncSession, account_id: str) -> datetime | None:
    db.expire_all()
    return (await db.execute(select(Account.last_synced).where(Account.id == account_id))).scalar_one()


@pytest.mark.asyncio
async def test_only_the_account_whose_transactions_arrived_is_stamped(db_session: AsyncSession) -> None:
    ok = _wire_account("acc-stamp-ok", "NL01BANK0000000001")
    broken = _wire_account("acc-stamp-broken", "NL01BANK0000000002")
    for wire in (ok, broken):
        db_session.add(
            Account(
                id=wire["uid"], iban=wire["account_id"]["iban"], name=wire["name"], balance=10.0,
                currency="EUR", is_active=True, is_manual=False, last_synced=OLD_STAMP,
            )
        )
    await db_session.commit()
    started = datetime.now(tz=UTC).replace(tzinfo=None)

    await _run(db_session, [ok, broken], failing={"acc-stamp-broken"})

    assert (await _stamp(db_session, "acc-stamp-ok")) >= started, "the account that synced is stamped"
    assert (await _stamp(db_session, "acc-stamp-broken")) == OLD_STAMP, (
        "the account whose first page failed keeps the stamp it had"
    )
    status = sync_service.get_sync_status()
    assert status.accounts_synced == 1
    assert "acc-stamp-broken" in status.account_errors


@pytest.mark.asyncio
async def test_freshness_gauge_keeps_the_old_value_when_the_only_account_failed(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    broken = _wire_account("acc-stamp-broken", "NL01BANK0000000002")
    db_session.add(
        Account(
            id=broken["uid"], iban=broken["account_id"]["iban"], name=broken["name"], balance=10.0,
            currency="EUR", is_active=True, is_manual=False, last_synced=OLD_STAMP,
        )
    )
    # The bank that stamped it (#1296): the gauge reads `sync_history.last_success_at`, which takes an
    # account's stamp as a bank's only when a bank was ever linked here — a stamp with no bank behind
    # it is a seed's, and the fixture used to be exactly that.
    db_session.add(EnableBankingSession(session_id="sess-stamp", aspsp_name="Test Bank", authorized=True))
    await db_session.commit()

    await _run(db_session, [broken], failing={"acc-stamp-broken"})

    assert (await _stamp(db_session, "acc-stamp-broken")) == OLD_STAMP
    exported = _metric_value((await client.get("/metrics")).text, METRIC)
    assert exported == OLD_STAMP.replace(tzinfo=UTC).timestamp(), "the gauge reports the last sync that fetched"


@pytest.mark.asyncio
async def test_a_new_account_whose_first_page_fails_has_never_synced(db_session: AsyncSession) -> None:
    """An account the bank lists for the first time and then refuses has no successful sync to show."""
    fresh = _wire_account("acc-stamp-fresh", "NL01BANK0000000003")

    await _run(db_session, [fresh], failing={"acc-stamp-fresh"})

    assert (await _stamp(db_session, "acc-stamp-fresh")) is None
