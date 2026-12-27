"""No Enable Banking call happens while the SQLite write lock is held — issue #419.

THE DEFECT, and it starts earlier than the issue says. SQLite has ONE writer, and pysqlite's
legacy transaction control opens a transaction on the first INSERT/UPDATE/DELETE and holds it
until COMMIT. `upsert_session_db` FLUSHES (session_store.py), and nothing commits between there
and the per-account checkpoint — so the lock is taken before the first `/details` call and held
across every balance fetch and the whole of account #1's pagination. Every other writer on the
box queues behind it, which is the same failure the first-run merchant seed produced (#426) one
layer up.

THE ORACLE IS THE DRIVER'S OWN FLAG, and choosing it correctly is most of this test.
`session.in_transaction()` is SQLAlchemy bookkeeping: it returns True after the harmless
checkpoint SELECT, so a test built on it fails even with the fix in place. Measured on this venv:
after SELECT it is True while `driver_connection.in_transaction` is False; after INSERT both are
True. Only the second one is the lock.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import sync_service

pytestmark = pytest.mark.asyncio


async def _driver(db: AsyncSession):
    """The aiosqlite connection underneath the session — `.in_transaction` IS the writer lock."""
    conn = await db.connection()
    return (await conn.get_raw_connection()).driver_connection


def _account(uid: str, iban: str) -> dict:
    return {
        "uid": uid,
        "id": uid,
        "name": f"Rekening {uid}",
        "currency": "EUR",
        "cash_account_type": "CACC",
        "account_id": {"iban": iban},
    }


def _txn(ref: str) -> dict:
    return {
        "entry_reference": ref,
        "booking_date": "2026-08-18",
        "value_date": "2026-08-18",
        "transaction_amount": {"amount": "-10.00", "currency": "EUR"},
        "credit_debit_indicator": "DBIT",
    }


async def test_no_enable_banking_call_happens_with_the_write_lock_held(
    db_session: AsyncSession,
) -> None:
    """TWO accounts and TWO pages each, so the between-pages moment, the between-accounts moment
    and the /details + /balances moments are all sampled. Every client method records the lock
    state before it does its work; not one of them may see it held."""
    drv = await _driver(db_session)
    timeline: list[tuple[str, bool]] = []

    def sample(label: str) -> None:
        timeline.append((label, bool(drv.in_transaction)))

    accounts = [_account("acc-a", "NL01BANK0000000001"), _account("acc-b", "NL01BANK0000000002")]

    client = AsyncMock()

    async def get_session(*_a, **_k):
        sample("get_session")
        return {"accounts": accounts}

    client.get_session = get_session

    async def _get(path, *_a, **_k):
        sample(f"GET {path}")
        return {}

    client._get = _get

    async def get_balances(uid: str):
        sample(f"get_balances:{uid}")
        return []

    client.get_balances = get_balances

    async def iter_transaction_pages(account_id, date_from, date_to, on_truncation=None):
        for page in range(2):
            sample(f"page{page}:{account_id}")
            yield [_txn(f"{account_id}-{page}-1"), _txn(f"{account_id}-{page}-2")]

    client.iter_transaction_pages = iter_transaction_pages
    client.get_transactions = AsyncMock(return_value=[])

    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=client)
    cm.__aexit__ = AsyncMock(return_value=False)

    sync_service._is_syncing = False
    sync_service._expiry_date = None
    fixture = {
        "session_id": "session-lock-001",
        "access": {"valid_until": "2099-11-15T00:00:00Z"},
        "accounts": accounts,
    }
    with (
        patch(
            "app.services.sync_service.load_sessions_db", AsyncMock(return_value=[fixture])
        ),
        patch("app.services.sync_service.EnableBankingClient", return_value=cm),
    ):
        await sync_service.sync_all_accounts(db_session)

    assert timeline, "the sync made no client calls at all — the test proves nothing"
    held = [label for label, locked in timeline if locked]
    assert held == [], (
        "the SQLite write lock was held across these Enable Banking calls: "
        f"{held} (full timeline: {timeline})"
    )
