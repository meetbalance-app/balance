from __future__ import annotations

import json
from datetime import timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import sync as sync_endpoints
from app.core.config import get_settings
from app.core.timezone import today_local
from app.models.account import Account
from app.models.enable_banking_session import (
    EnableBankingSession,
    EnableBankingSessionAccount,
)
from app.models.transaction import Transaction
from app.services.session_store import (
    bootstrap_sessions_from_file,
    upsert_session_db,
)


def _live_until() -> str:
    """A consent that still runs, counted from today (#1973): a fixed date lapses with the calendar,
    and the flag under test then has a second reason to be set."""
    return f"{(today_local() + timedelta(days=90)).isoformat()}T00:00:00Z"


@pytest.mark.asyncio
async def test_list_sessions_keeps_opaque_session_visible(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    await upsert_session_db(
        db_session,
        {
            "session_id": "session-opaque",
            "accounts": ["11111111-2222-4333-8444-555555555555"],
            "access": {"valid_until": "2026-08-29T14:59:36.530425Z"},
        },
    )

    response = await client.get("/api/v1/sync/list-sessions")
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["sessions"][0]["session_id"] == "session-opaque"
    assert body["sessions"][0]["accounts"][0]["uid"] == "11111111-2222-4333-8444-555555555555"


@pytest.mark.asyncio
async def test_list_sessions_resolves_iban_via_identification_hash_alias(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    shared_hash = "shared-hash-xyz"
    await upsert_session_db(
        db_session,
        {
            "session_id": "session-opaque",
            "accounts": [
                {
                    "uid": "uid-opaque",
                    "name": "uid-opaque",
                    "identification_hash": shared_hash,
                    "identification_hashes": [shared_hash],
                }
            ],
            "access": {"valid_until": "2026-08-29T14:59:36.530425Z"},
        },
    )
    await upsert_session_db(
        db_session,
        {
            "session_id": "session-rich",
            "accounts": [
                {
                    "uid": "uid-rich",
                    "name": "T T TESTER",
                    "account_id": {"iban": "NL91ABNA0417164300"},
                    "identification_hash": shared_hash,
                    "identification_hashes": [shared_hash],
                }
            ],
            "access": {"valid_until": "2026-08-29T15:42:10.689173Z"},
        },
    )

    response = await client.get("/api/v1/sync/list-sessions")
    assert response.status_code == 200
    body = response.json()

    opaque = next(s for s in body["sessions"] if s["session_id"] == "session-opaque")
    assert opaque["accounts"][0]["iban"] == "NL91ABNA0417164300"


@pytest.mark.asyncio
async def test_list_sessions_includes_db_only_synced_account(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    db_session.add(
        Account(
            id="acc_db_only_1",
            iban="NL33ABNA0123456789",
            name="Rekening Zonder Sessie",
            balance=42.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
            is_own_account=True,
        )
    )
    await db_session.flush()

    response = await client.get("/api/v1/sync/list-sessions")
    assert response.status_code == 200
    body = response.json()

    assert body["total"] == 1
    session = body["sessions"][0]
    assert session["source"] == "database_only"
    assert session["can_disconnect"] is False
    assert session["reconnect_required"] is True
    assert session["accounts"][0]["uid"] == "acc_db_only_1"
    assert session["accounts"][0]["iban"] == "NL33ABNA0123456789"


@pytest.mark.asyncio
async def test_list_sessions_ignores_inactive_nonmanual_account_for_db_only(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    db_session.add(
        Account(
            id="acc_db_inactive_1",
            iban="NL11ABNA0123456789",
            name="Inactieve Rekening",
            balance=0.0,
            currency="EUR",
            is_active=False,
            is_manual=False,
            is_own_account=True,
        )
    )
    await db_session.flush()

    response = await client.get("/api/v1/sync/list-sessions")
    assert response.status_code == 200
    body = response.json()

    db_only_entries = [s for s in body["sessions"] if s["source"] == "database_only"]
    assert db_only_entries == []


@pytest.mark.asyncio
async def test_bootstrap_from_legacy_file_is_persisted(
    db_session: AsyncSession,
) -> None:
    # Item 3.4 — the one-time legacy import happens through bootstrap_sessions_from_file
    # (at application startup), no longer as a side effect of the read-only GET.
    settings = get_settings()
    settings.ENABLE_BANKING_SESSION_FILE.write_text(
        json.dumps(
            [
                {
                    "session_id": "legacy-session-1",
                    "accounts": ["legacy-uid-1"],
                    "access": {"valid_until": "2026-09-01T00:00:00Z"},
                }
            ]
        )
    )

    imported = await bootstrap_sessions_from_file(
        db_session, settings.ENABLE_BANKING_SESSION_FILE
    )
    await db_session.commit()
    assert imported == 1

    session_ids = (
        await db_session.execute(
            select(EnableBankingSession.session_id).order_by(EnableBankingSession.session_id)
        )
    ).scalars().all()
    assert session_ids == ["legacy-session-1"]


@pytest.mark.asyncio
async def test_callback_persists_session_and_merges_legacy_sessions(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = get_settings()
    settings.ENABLE_BANKING_SESSION_FILE.write_text(
        json.dumps(
            [
                {
                    "session_id": "legacy-session-1",
                    "accounts": ["legacy-uid-1"],
                    "access": {"valid_until": "2026-09-01T00:00:00Z"},
                }
            ]
        )
    )

    class _DummyClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return None

        async def create_session(self, code: str) -> dict[str, object]:
            assert code == "dummy"
            return {"session_id": "new-session-1", "accounts": []}

        async def get_session(self, session_id: str) -> dict[str, object]:
            assert session_id == "new-session-1"
            return {
                "session_id": "new-session-1",
                "accounts": [
                    {
                        "uid": "new-uid-1",
                        "name": "Nieuwe rekening",
                        "account_id": {"iban": "NL11ABNA0123456789"},
                        "currency": "EUR",
                    }
                ],
                "access": {"valid_until": "2026-10-01T00:00:00Z"},
            }

    monkeypatch.setattr(sync_endpoints, "EnableBankingClient", _DummyClient)

    response = await client.get(
        "/api/v1/sync/callback",
        params={
            "code": "dummy",
            "redirect": "false",
            "state": sync_endpoints._issue_oauth_state(batch=True),
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_sessions"] == 2
    assert payload["session_id"] == "new-session-1"
    assert payload["remaining"] == 0

    session_ids = set(
        (
            await db_session.execute(select(EnableBankingSession.session_id))
        ).scalars().all()
    )
    assert session_ids == {"legacy-session-1", "new-session-1"}

    session_accounts = (
        await db_session.execute(
            select(EnableBankingSessionAccount).where(
                EnableBankingSessionAccount.session_id == "new-session-1"
            )
        )
    ).scalars().all()
    assert len(session_accounts) == 1
    assert session_accounts[0].uid == "new-uid-1"
    assert session_accounts[0].iban == "NL11ABNA0123456789"


@pytest.mark.asyncio
async def test_callback_hydrates_single_missing_account_when_provider_returns_only_uid(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_session.add(
        Account(
            id="acc-children-local",
            iban="NL02ABNA0123456789",
            name="Kinderen",
            balance=123.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
            is_own_account=True,
        )
    )
    await db_session.flush()

    class _DummyClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return None

        async def create_session(self, code: str) -> dict[str, object]:
            assert code == "dummy"
            return {
                "session_id": "opaque-session-1",
                "accounts": ["opaque-uid-1"],
            }

        async def get_session(self, session_id: str) -> dict[str, object]:
            assert session_id == "opaque-session-1"
            return {
                "session_id": "opaque-session-1",
                "accounts": ["opaque-uid-1"],
                "access": {"valid_until": "2026-10-01T00:00:00Z"},
            }

    monkeypatch.setattr(sync_endpoints, "EnableBankingClient", _DummyClient)

    response = await client.get(
        "/api/v1/sync/callback",
        params={
            "code": "dummy",
            "redirect": "false",
            "state": sync_endpoints._issue_oauth_state(batch=True),
        },
    )
    assert response.status_code == 200
    payload = response.json()

    assert payload["remaining"] == 0
    assert isinstance(payload["accounts"], list)
    assert payload["accounts"][0]["uid"] == "opaque-uid-1"
    assert payload["accounts"][0]["account_id"]["iban"] == "NL02ABNA0123456789"

    list_response = await client.get("/api/v1/sync/list-sessions")
    assert list_response.status_code == 200
    body = list_response.json()

    db_only_entries = [s for s in body["sessions"] if s["source"] == "database_only"]
    assert db_only_entries == []

    opaque_session = next(s for s in body["sessions"] if s["session_id"] == "opaque-session-1")
    assert opaque_session["accounts"][0]["iban"] == "NL02ABNA0123456789"


@pytest.mark.asyncio
async def test_list_sessions_marks_empty_session_as_reconnect_required(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    await upsert_session_db(
        db_session,
        {
            "session_id": "empty-session-1",
            "accounts": [],
            "access": {"valid_until": _live_until()},
        },
    )

    response = await client.get("/api/v1/sync/list-sessions")
    assert response.status_code == 200
    body = response.json()

    empty = next(s for s in body["sessions"] if s["session_id"] == "empty-session-1")
    assert empty["valid_until"][:10] > today_local().isoformat(), "a live consent: only the emptiness asks"
    assert empty["accounts"] == []
    assert empty["reconnect_required"] is True


@pytest.mark.asyncio
async def test_list_sessions_keeps_non_iban_account_active(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """PayPal-like accounts without an IBAN stay visible without a repair."""
    await upsert_session_db(
        db_session,
        {
            "session_id": "paypal-session-1",
            "accounts": [
                {
                    "uid": "pp-uid-1",
                    "name": "PayPal",
                    "all_account_ids": [
                        {"scheme_name": "BBAN", "identification": "1234567890"},
                    ],
                }
            ],
            "access": {"valid_until": _live_until()},
        },
    )

    response = await client.get("/api/v1/sync/list-sessions")
    assert response.status_code == 200
    body = response.json()

    session = next(s for s in body["sessions"] if s["session_id"] == "paypal-session-1")
    assert session["valid_until"][:10] > today_local().isoformat(), "a live consent, as the bank keeps it"
    assert session["reconnect_required"] is False
    assert len(session["accounts"]) == 1
    account = session["accounts"][0]
    assert account["uid"] == "pp-uid-1"
    assert account["iban"] is None
    assert account["identification"] == "BBAN ••7890"


@pytest.mark.asyncio
async def test_disconnect_refuses_db_only_id_and_keeps_the_account_and_its_history(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """A `db-only:` id names a local account, not a bank session — disconnecting it is refused (#1094).

    The row used to be deleted outright, and `Transaction.account_id` cascades, so one call took the
    account's whole history with it while the screen (`can_disconnect: False`) never offered the
    button. The route now says so with 400 and the account and its three transactions stay.
    """
    from datetime import date

    db_session.add(
        Account(
            id="acc_local_only",
            iban="NL91MANL0000000001",
            name="Handmatige rekening",
            balance=300.0,
            currency="EUR",
            is_active=True,
            is_manual=True,
            is_own_account=True,
        )
    )
    for n in range(3):
        db_session.add(
            Transaction(
                id=f"txn_local_only_{n}",
                account_id="acc_local_only",
                booking_date=date(2026, 9, 1 + n),
                value_date=date(2026, 9, 1 + n),
                amount=-10.0 * (n + 1),
                currency="EUR",
                description=f"boeking {n}",
            )
        )
    await db_session.flush()

    response = await client.delete("/api/v1/sync/disconnect/db-only:acc_local_only")

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "sync.disconnect_not_supported"
    still_there = await db_session.execute(select(Account.id).where(Account.id == "acc_local_only"))
    assert still_there.scalar_one_or_none() == "acc_local_only"
    count = await db_session.execute(
        select(func.count()).select_from(Transaction).where(Transaction.account_id == "acc_local_only")
    )
    assert count.scalar_one() == 3


@pytest.mark.asyncio
@pytest.mark.parametrize(("status", "asks"), [("REVOKED", True), ("EXPIRED", True), ("CLOSED", True), ("AUTHORIZED", False)])
async def test_a_session_the_bank_no_longer_authorizes_asks_for_a_new_link(
    client: AsyncClient, db_session: AsyncSession, status: str, asks: bool
) -> None:
    """#2115: the sync skips a session whose stored status is not AUTHORIZED (#1972), but the bank
    card read only the accounts and showed it as active, with accounts and a live consent date."""
    await upsert_session_db(
        db_session,
        {
            "session_id": "revoked-session-1",
            "status": status,
            "accounts": [{"uid": "uid-rev-1", "name": "Checking", "account_id": {"iban": "NL91ABNA0417164300"}}],
            "access": {"valid_until": _live_until()},
        },
    )

    response = await client.get("/api/v1/sync/list-sessions")
    assert response.status_code == 200
    session = next(s for s in response.json()["sessions"] if s["session_id"] == "revoked-session-1")
    assert len(session["accounts"]) == 1
    assert session["reconnect_required"] is asks
