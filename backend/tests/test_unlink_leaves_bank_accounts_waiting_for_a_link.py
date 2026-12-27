"""Unlinking a bank leaves its accounts as bank accounts that wait for a new link (#2051).

The help said **Unlink** turned the connection's accounts into manual accounts that the reader
keeps up to date by hand. The route does something else: `DELETE /sync/disconnect/{id}` removes
the session and nothing more, so the accounts keep `is_manual` False with all their transactions,
and `list-sessions` lists each of them as a `database_only` entry asking for a reconnect, which
the accounts panel shows as Restore needed and counts in Restore all. The help now says that,
as the glossary's Unlink entry always did; this pins the behaviour the sentence describes.
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import sync as sync_endpoints
from app.models.account import Account
from app.models.enable_banking_session import EnableBankingSession
from app.models.transaction import Transaction
from app.services.session_store import upsert_session_db

SESSION_ID = "sess-unlink-two"
ACCOUNTS = {
    "acc-unlink-checking": ("NL91ABNA0417164300", 3),
    "acc-unlink-savings": ("NL20INGB0001234567", 2),
}


class _ProviderThatCloses:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return None

    async def delete_session(self, session_id: str) -> None:
        return None


async def _seed(db: AsyncSession) -> None:
    await upsert_session_db(
        db,
        {
            "session_id": SESSION_ID,
            "accounts": list(ACCOUNTS),
            "access": {"valid_until": "2026-12-01T00:00:00Z"},
        },
    )
    for account_id, (iban, rows) in ACCOUNTS.items():
        db.add(
            Account(
                id=account_id,
                iban=iban,
                name=f"Bank {account_id}",
                balance=100.0,
                currency="EUR",
                is_active=True,
                is_manual=False,
                is_own_account=True,
            )
        )
        for n in range(rows):
            db.add(
                Transaction(
                    id=f"txn-{account_id}-{n}",
                    account_id=account_id,
                    booking_date=date(2026, 9, 1 + n),
                    value_date=date(2026, 9, 1 + n),
                    amount=-10.0 * (n + 1),
                    currency="EUR",
                    description=f"booking {n}",
                )
            )
    await db.commit()


async def _transaction_count(db: AsyncSession, account_id: str) -> int:
    return (
        await db.execute(select(func.count()).select_from(Transaction).where(Transaction.account_id == account_id))
    ).scalar_one()


async def _unlink(client: AsyncClient, db: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    await _seed(db)
    monkeypatch.setattr(sync_endpoints, "EnableBankingClient", _ProviderThatCloses)
    before = (await client.get("/api/v1/sync/list-sessions")).json()["sessions"]
    # Linked, the two accounts sit under their session and nothing asks for a restore.
    assert [entry["session_id"] for entry in before] == [SESSION_ID]

    response = await client.delete(f"/api/v1/sync/disconnect/{SESSION_ID}")

    assert response.status_code == 200
    db.expire_all()


@pytest.mark.asyncio
async def test_unlink_removes_the_session(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _unlink(client, db_session, monkeypatch)

    remaining = await db_session.execute(
        select(EnableBankingSession.session_id).where(EnableBankingSession.session_id == SESSION_ID)
    )
    assert remaining.scalar_one_or_none() is None


@pytest.mark.asyncio
async def test_both_accounts_stay_bank_accounts_not_manual_ones(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _unlink(client, db_session, monkeypatch)

    rows = (
        await db_session.execute(select(Account.id, Account.is_manual).where(Account.id.in_(list(ACCOUNTS))))
    ).all()
    assert sorted(rows) == [(account_id, False) for account_id in sorted(ACCOUNTS)]


@pytest.mark.asyncio
async def test_every_transaction_stays_with_its_account(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _unlink(client, db_session, monkeypatch)

    for account_id, (_, rows) in ACCOUNTS.items():
        assert await _transaction_count(db_session, account_id) == rows


@pytest.mark.asyncio
async def test_each_account_comes_back_as_a_local_entry_that_asks_for_a_new_link(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _unlink(client, db_session, monkeypatch)

    response = await client.get("/api/v1/sync/list-sessions")

    assert response.status_code == 200
    sessions = response.json()["sessions"]
    assert all(entry["session_id"] != SESSION_ID for entry in sessions)
    local = [entry for entry in sessions if entry["source"] == "database_only"]
    assert len(local) == 2
    assert all(entry["reconnect_required"] is True and entry["can_disconnect"] is False for entry in local)
    assert sorted(entry["accounts"][0]["account_id"] for entry in local) == sorted(ACCOUNTS)
