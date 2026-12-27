"""A re-link is one account with a new uid, and three places used to forget that.

Measured on the maintainer's install, 15 September 2026: after every consent from June had run
out and one account was linked again, the balances came back fresh under the new uid while the
transaction pages went out under `Account.id` — the uid of the session that first created the
row — and the bank answered `401 CLOSED_SESSION` (#1103). The session stored by the callback
carried no IBAN, because GET /sessions/{id} overwrote the account list POST /sessions had
delivered, so the panel showed the uid, "never synced", and counted the stored account as
missing (#1176). And the callback closed every open session of the same bank, so with a bank
that grants one account per consent each restore round undid the previous one (#1177).

The sync tests run `sync_all_accounts` against a provider double that records which uid each
call went out under; the callback tests call the route function directly, the way
`test_sync_endpoint_hardening.py` does, with the session store left real so the rows can be read.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import sync as sync_endpoints
from app.models.account import Account
from app.models.enable_banking_session import EnableBankingSession, EnableBankingSessionAccount
from app.services import sync_service
from app.services.enable_banking import EnableBankingError

IBAN_RELINKED = "NL01BANK0000000011"
IBAN_RESOLVED = "NL01BANK0000000031"
IBAN_KEPT = "NL01BANK0000000041"
IBAN_NEW = "NL01BANK0000000042"

A_BALANCE = [{"balance_type": "CLBD", "balance_amount": {"amount": "12.34", "currency": "EUR"}}]


def _wire_account(uid: str, iban: str, *, ident_hash: str | None = None) -> dict:
    """One AccountResource the way POST /sessions delivers it."""
    entry: dict = {
        "uid": uid,
        "id": uid,
        "name": f"Rekening {uid}",
        "currency": "EUR",
        "cash_account_type": "CACC",
        "account_id": {"iban": iban},
    }
    if ident_hash is not None:
        entry["identification_hash"] = ident_hash
    return entry


def _provider(*, refused_balance_uids: set[str] = frozenset(), details: dict[str, dict] | None = None):
    """A provider double that records the uid of every balances and transactions call."""
    client = AsyncMock()
    calls: dict[str, list[str]] = {"balances": [], "transactions": []}
    client.calls = calls

    async def get_session(session_id: str) -> dict:
        return {"status": "AUTHORIZED", "accounts": ["opaque-refresh"]}

    async def get_balances(account_uid: str) -> list[dict]:
        calls["balances"].append(account_uid)
        if account_uid in refused_balance_uids:
            raise EnableBankingError("Session is closed", status_code=401, error_code="CLOSED_SESSION")
        return A_BALANCE

    async def iter_transaction_pages(account_id, date_from, date_to, on_truncation=None):
        calls["transactions"].append(account_id)
        yield []

    async def _get(path: str) -> dict:
        for uid, payload in (details or {}).items():
            if path == f"/accounts/{uid}/details":
                return payload
        raise EnableBankingError(f"unexpected GET {path}", status_code=404)

    client.get_session = get_session
    client.get_balances = get_balances
    client.iter_transaction_pages = iter_transaction_pages
    client.get_transactions = AsyncMock(return_value=[])
    client._get = _get

    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=client)
    cm.__aexit__ = AsyncMock(return_value=False)
    return cm, calls


def _reset_sync_state() -> None:
    sync_service._is_syncing = False
    sync_service._last_sync_at = None
    sync_service._accounts_synced = 0
    sync_service._expiry_date = None


async def _run_with_sessions(db: AsyncSession, sessions: list[dict], provider) -> None:
    """Sync against in-memory session dicts (the store is stubbed, the way the stamp tests do)."""
    _reset_sync_state()
    with (
        patch("app.services.sync_service.load_sessions_db", AsyncMock(return_value=sessions)),
        patch("app.services.sync_service.upsert_session_db", AsyncMock(return_value=None)),
        patch("app.services.sync_service.EnableBankingClient", return_value=provider),
    ):
        await sync_service.sync_all_accounts(db)


def _session(session_id: str, accounts: list[dict], *, valid_until: str | None = None) -> dict:
    # A consent still running on the day the suite runs: the sync skips a session whose
    # valid_until lies before today (#1043), so a fixed date turned every sync here into a no-op
    # once the calendar passed it.
    if valid_until is None:
        valid_until = (datetime.now(UTC) + timedelta(days=60)).strftime("%Y-%m-%dT00:00:00Z")
    return {
        "session_id": session_id,
        "status": "AUTHORIZED",
        "aspsp": {"name": "TestBank", "country": "NL"},
        "access": {"valid_until": valid_until},
        "accounts": accounts,
    }


# ── #1103 · the transaction pages go out under the uid the balances did ────────────────────────


@pytest.mark.asyncio
async def test_transactions_are_fetched_under_the_uid_the_balances_were(db_session: AsyncSession) -> None:
    """The stored row keeps its id (the June uid); every provider call uses the session's uid."""
    db_session.add(
        Account(
            id="acc-old-uid", iban=IBAN_RELINKED, name="Boodschappen", balance=10.0,
            currency="EUR", is_active=True, is_manual=False,
        )
    )
    await db_session.commit()
    provider, calls = _provider()

    await _run_with_sessions(db_session, [_session("sess-relinked", [_wire_account("acc-new-uid", IBAN_RELINKED)])], provider)

    assert calls["balances"] == ["acc-new-uid"]
    assert calls["transactions"] == ["acc-new-uid"], "the pages went out under the old uid"
    db_session.expire_all()
    ids = (await db_session.execute(select(Account.id).where(Account.iban == IBAN_RELINKED))).scalars().all()
    assert ids == ["acc-old-uid"], "the row is kept, not duplicated"
    assert "acc-old-uid" not in sync_service.get_sync_status().account_errors


@pytest.mark.asyncio
async def test_the_uid_whose_balance_call_succeeded_wins_when_two_sessions_hold_the_iban(
    db_session: AsyncSession,
) -> None:
    """An expired session still on file (#1043) must not shadow the live one for the same account."""
    db_session.add(
        Account(
            id="acc-old-uid", iban=IBAN_RELINKED, name="Boodschappen", balance=10.0,
            currency="EUR", is_active=True, is_manual=False,
        )
    )
    await db_session.commit()
    provider, calls = _provider(refused_balance_uids={"acc-old-uid"})
    stale = _session("sess-stale", [_wire_account("acc-old-uid", IBAN_RELINKED)], valid_until="2026-08-29T00:00:00Z")
    live = _session("sess-live", [_wire_account("acc-new-uid", IBAN_RELINKED)])

    await _run_with_sessions(db_session, [stale, live], provider)

    assert calls["transactions"] == ["acc-new-uid"]


# ── #1176 · the session row carries the IBAN ─────────────────────────────────────────────────


class _CallbackProvider:
    """POST /sessions delivers the AccountResource list once; GET /sessions/{id} only uids."""

    def __init__(self, session_id: str, accounts: list[dict]) -> None:
        self.post_payload = {
            "session_id": session_id,
            "status": "AUTHORIZED",
            "accounts": accounts,
            "aspsp": {"name": "TestBank", "country": "NL"},
            "psu_type": "personal",
            "access": {"valid_until": "2026-12-14T00:00:00Z"},
        }
        self.get_payload = {
            "status": "AUTHORIZED",
            "accounts": [a["uid"] for a in accounts],
            "accounts_data": [
                {"uid": a["uid"], "identification_hash": a.get("identification_hash")} for a in accounts
            ],
            "aspsp": {"name": "TestBank", "country": "NL"},
            "psu_type": "personal",
            "access": {"valid_until": "2026-12-14T00:00:00Z"},
        }

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return None

    async def create_session(self, code: str) -> dict:
        return dict(self.post_payload)

    async def get_session(self, session_id: str) -> dict:
        return dict(self.get_payload)


async def _callback(db: AsyncSession, monkeypatch: pytest.MonkeyPatch, session_id: str, accounts: list[dict]):
    """Run the route with the provider stubbed and the session store real; three stored accounts
    without a session, so the single-missing hydration cannot supply the IBAN."""
    missing = [SimpleNamespace(id=f"missing-{n}", iban=f"NL01BANK00000009{n:02d}", name=f"Los {n}", currency="EUR") for n in range(3)]
    monkeypatch.setattr(sync_endpoints, "EnableBankingClient", lambda: _CallbackProvider(session_id, accounts))
    monkeypatch.setattr(sync_endpoints, "load_sessions_db", AsyncMock(return_value=[]))
    monkeypatch.setattr(sync_endpoints, "_missing_nonmanual_accounts", AsyncMock(return_value=missing))
    monkeypatch.setattr(sync_endpoints, "_count_missing_nonmanual_accounts", AsyncMock(return_value=3))
    monkeypatch.setattr(
        sync_endpoints,
        "get_settings",
        lambda: SimpleNamespace(ENABLE_BANKING_SESSION_FILE=Path("/tmp/test-relink-session.json")),
    )
    response = await sync_endpoints.callback(
        code="dummy", redirect=True, state=sync_endpoints._issue_oauth_state(batch=False), db=db,
    )
    assert isinstance(response, RedirectResponse)


async def _stored_rows(db: AsyncSession, session_id: str) -> list[EnableBankingSessionAccount]:
    db.expire_all()
    return list(
        (
            await db.execute(
                select(EnableBankingSessionAccount).where(EnableBankingSessionAccount.session_id == session_id)
            )
        ).scalars().all()
    )


@pytest.mark.asyncio
async def test_callback_keeps_the_account_list_post_sessions_delivered(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _callback(db_session, monkeypatch, "sess-post", [_wire_account("uid-post", IBAN_RESOLVED, ident_hash="H-post")])

    rows = await _stored_rows(db_session, "sess-post")
    assert [(r.uid, r.iban, r.name) for r in rows] == [("uid-post", IBAN_RESOLVED, "Rekening uid-post")], (
        "the row was stored from the GET shape: no IBAN, no name"
    )


@pytest.mark.asyncio
async def test_sync_writes_the_iban_it_resolved_back_onto_the_session_row(db_session: AsyncSession) -> None:
    """A row stored without an IBAN (every production session from before #1176) repairs itself
    on the next run: what /details returned is persisted, not re-derived on every run."""
    db_session.add(
        EnableBankingSession(
            session_id="sess-opaque", aspsp_name="TestBank", aspsp_country="NL",
            # Still running on the day the suite runs: a lapsed session is skipped (#1043).
            valid_until=datetime.now(UTC).replace(tzinfo=None) + timedelta(days=60),
            status="AUTHORIZED", authorized=True, closed=False,
        )
    )
    db_session.add(
        EnableBankingSessionAccount(
            session_id="sess-opaque", uid="uid-opaque", account_id="uid-opaque", name=None, iban=None,
            raw_payload={"uid": "uid-opaque", "identification_hash": "H-opaque"},
        )
    )
    await db_session.commit()
    provider, calls = _provider(
        details={"uid-opaque": {"account_id": {"iban": IBAN_RESOLVED}, "name": "Rekening 31", "cash_account_type": "CACC"}}
    )
    _reset_sync_state()
    with patch("app.services.sync_service.EnableBankingClient", return_value=provider):
        await sync_service.sync_all_accounts(db_session)

    rows = await _stored_rows(db_session, "sess-opaque")
    assert [(r.uid, r.iban, r.name) for r in rows] == [("uid-opaque", IBAN_RESOLVED, "Rekening 31")]
    assert calls["transactions"] == ["uid-opaque"]


# ── #1177 · a new consent closes only the sessions it makes redundant ────────────────────────


async def _open_session(db: AsyncSession, session_id: str, uid: str, iban: str, ident_hash: str) -> EnableBankingSession:
    row = EnableBankingSession(
        session_id=session_id, aspsp_name="TestBank", aspsp_country="NL",
        valid_until=datetime.now(UTC).replace(tzinfo=None) + timedelta(days=60),
        status="AUTHORIZED", authorized=True, closed=False,
    )
    db.add(row)
    db.add(
        EnableBankingSessionAccount(
            session_id=session_id, uid=uid, account_id=uid, name=f"Rekening {uid}", iban=iban,
            raw_payload={"uid": uid, "identification_hash": ident_hash, "account_id": {"iban": iban}},
        )
    )
    await db.commit()
    return row


@pytest.mark.asyncio
async def test_a_new_consent_keeps_the_open_session_that_holds_another_account(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    kept = await _open_session(db_session, "sess-kept", "uid-kept", IBAN_KEPT, "H-kept")

    await _callback(db_session, monkeypatch, "sess-new", [_wire_account("uid-new", IBAN_NEW, ident_hash="H-new")])

    await db_session.refresh(kept)
    assert kept.closed is False and kept.authorized is True, "the session for the other account was closed"


@pytest.mark.asyncio
async def test_a_new_consent_for_the_same_account_closes_the_session_it_replaces(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    replaced = await _open_session(db_session, "sess-replaced", "uid-before", IBAN_KEPT, "H-kept")
    other = await _open_session(db_session, "sess-other", "uid-other", IBAN_NEW, "H-other")

    await _callback(db_session, monkeypatch, "sess-again", [_wire_account("uid-after", IBAN_KEPT, ident_hash="H-kept")])

    await db_session.refresh(replaced)
    await db_session.refresh(other)
    assert replaced.closed is True and replaced.authorized is False
    assert other.closed is False, "a session for a different account of the same bank stays"


@pytest.mark.asyncio
async def test_a_new_consent_for_the_same_iban_closes_the_session_when_no_hash_is_stored(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rows from before identification_hash was stored are matched by IBAN."""
    legacy = EnableBankingSession(
        session_id="sess-legacy", aspsp_name="TestBank", aspsp_country="NL",
        valid_until=datetime.now(UTC).replace(tzinfo=None) + timedelta(days=60),
        status="AUTHORIZED", authorized=True, closed=False,
    )
    db_session.add(legacy)
    db_session.add(
        EnableBankingSessionAccount(session_id="sess-legacy", uid="uid-legacy", account_id="uid-legacy", iban=IBAN_KEPT)
    )
    await db_session.commit()

    await _callback(db_session, monkeypatch, "sess-again", [_wire_account("uid-after", IBAN_KEPT, ident_hash="H-kept")])

    await db_session.refresh(legacy)
    assert legacy.closed is True


# ── #1179 · an account without an IBAN is the same account by its identification hash ────────

OLD_UID = "3f1c2b6e-0f7d-4b7a-9d2e-1a2b3c4d5e6f"
NEW_UID = "8a9b0c1d-2e3f-4a5b-8c6d-7e8f9a0b1c2d"
PP_HASH = "H-paypal"
PP_DETAILS = {NEW_UID: {"name": "Jan de Vries", "cash_account_type": "CACC", "identification_hash": PP_HASH}}


async def _closed_session_row(db: AsyncSession, session_id: str, uid: str, name: str) -> None:
    """What an earlier consent left behind: the session (closed by the next consent) and its entry."""
    db.add(
        EnableBankingSession(
            session_id=session_id, aspsp_name="PayPal", aspsp_country="NL",
            valid_until=datetime(2026, 9, 15), status="AUTHORIZED", authorized=False, closed=True,
        )
    )
    db.add(
        EnableBankingSessionAccount(
            session_id=session_id, uid=uid, account_id=uid, name=name, iban=None,
            raw_payload={"uid": uid, "identification_hash": PP_HASH},
        )
    )


def _no_iban_entry(uid: str) -> dict:
    return {"uid": uid, "id": uid, "name": "Jan de Vries", "currency": "EUR", "identification_hash": PP_HASH}


async def _non_manual_rows(db: AsyncSession) -> list[tuple[str, bool, float]]:
    db.expire_all()
    rows = (await db.execute(select(Account).where(Account.is_manual.is_(False)).order_by(Account.created_at))).scalars().all()
    return [(a.id, a.is_active, a.balance) for a in rows]


@pytest.mark.asyncio
async def test_an_account_without_iban_is_recognised_by_its_hash_on_relink(db_session: AsyncSession) -> None:
    """PayPal identifies by e-mail, not IBAN: the row keeps its id, the pages go out under the new uid."""
    await _closed_session_row(db_session, "sess-pp-old", OLD_UID, "PayPal")
    db_session.add(Account(id=OLD_UID, iban=OLD_UID, name="PayPal", balance=1.0, currency="EUR", is_active=True, is_manual=False))
    await db_session.commit()
    provider, calls = _provider(details=PP_DETAILS)

    await _run_with_sessions(db_session, [_session("sess-pp-new", [_no_iban_entry(NEW_UID)])], provider)

    assert await _non_manual_rows(db_session) == [(OLD_UID, True, 12.34)], "a second row was made for the same account"
    assert calls["balances"] == [NEW_UID]
    assert calls["transactions"] == [NEW_UID]


@pytest.mark.asyncio
async def test_a_duplicate_row_already_made_is_folded_into_the_older_one(db_session: AsyncSession) -> None:
    """An install that re-linked before this change carries two rows; the next run folds the
    newer one (uid = the live session) into the older one and hides it, the way an opaque
    duplicate of an IBAN account is hidden."""
    await _closed_session_row(db_session, "sess-pp-old", OLD_UID, "PayPal")
    db_session.add(Account(id=OLD_UID, iban=OLD_UID, name="PayPal", balance=1.0, currency="EUR", is_active=True, is_manual=False))
    await db_session.commit()
    db_session.add(Account(id=NEW_UID, iban=NEW_UID, name="Jan de Vries", balance=5.0, currency="EUR", is_active=True, is_manual=False))
    await db_session.commit()
    provider, calls = _provider(details=PP_DETAILS)

    await _run_with_sessions(db_session, [_session("sess-pp-new", [_no_iban_entry(NEW_UID)])], provider)

    assert await _non_manual_rows(db_session) == [(OLD_UID, True, 12.34), (NEW_UID, False, 5.0)]
    assert calls["transactions"] == [NEW_UID]
