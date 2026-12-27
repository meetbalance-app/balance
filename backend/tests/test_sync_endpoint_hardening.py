from __future__ import annotations

import json
from datetime import UTC, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import sync as sync_endpoints
from app.models.enable_banking_session import EnableBankingSession
from app.services.enable_banking import EnableBankingError


@pytest.mark.asyncio
async def test_run_recategorize_rolls_back_on_error(monkeypatch: pytest.MonkeyPatch) -> None:
    db = AsyncMock()

    async def _raise(_db):
        raise RuntimeError("boom")

    monkeypatch.setattr(sync_endpoints, "recategorize_all", _raise)

    with pytest.raises(HTTPException) as exc_info:
        await sync_endpoints.run_recategorize(db=db)

    assert exc_info.value.status_code == 500
    assert exc_info.value.detail == {
        "code": "sync.unexpected_error",
        "message": "Recategorization failed.",
    }
    db.rollback.assert_awaited_once()
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_run_recategorize_commits_on_success(monkeypatch: pytest.MonkeyPatch) -> None:
    db = AsyncMock()

    async def _ok(_db):
        return 3

    monkeypatch.setattr(sync_endpoints, "recategorize_all", _ok)

    response = await sync_endpoints.run_recategorize(db=db)

    assert response.changed == 3
    db.commit.assert_awaited_once()
    db.rollback.assert_not_awaited()


@pytest.mark.asyncio
async def test_connect_batch_appends_batch_flag_to_redirect_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, str] = {}

    class _DummyClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return None

        async def start_auth(
            self,
            *,
            aspsp_name: str,
            aspsp_country: str,
            redirect_url: str,
            valid_days: int = 90,
            state: str | None = None,
            psu_type: str = "personal",
        ) -> str:
            captured["redirect_url"] = redirect_url
            captured["state"] = state or ""
            return "https://bank.example/auth"

    monkeypatch.setattr(sync_endpoints, "EnableBankingClient", _DummyClient)
    monkeypatch.setattr(
        sync_endpoints,
        "get_settings",
        lambda: SimpleNamespace(
            ENABLE_BANKING_REDIRECT_URL="http://localhost:8000/api/v1/sync/callback",
            ENABLE_BANKING_APP_ID="test-app-id",
        ),
    )

    response = await sync_endpoints.connect(redirect=False, batch=True)
    assert response.auth_url == "https://bank.example/auth"  # a read model since #1030, not a JSONResponse
    assert captured["redirect_url"] == "http://localhost:8000/api/v1/sync/callback"
    assert captured["state"].endswith(":batch")


@pytest.mark.asyncio
async def test_connect_rejects_outdated_8000_redirect_in_production(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """In production the loopback-only backend can't be reached at :8000 from the browser, so a
    redirect URL still on :8000 (pre-hardening) must fail loudly with a docs pointer instead of
    sending the user to a dead callback."""
    monkeypatch.setattr(
        sync_endpoints,
        "get_settings",
        lambda: SimpleNamespace(
            ENVIRONMENT="production",
            ENABLE_BANKING_REDIRECT_URL="http://192.0.2.10:8000/api/v1/sync/callback",
            ENABLE_BANKING_APP_ID="test-app-id",
        ),
    )

    with pytest.raises(HTTPException) as exc_info:
        await sync_endpoints.connect(redirect=False)

    assert exc_info.value.status_code == 400
    assert exc_info.value.detail["code"] == "sync.redirect_url_outdated"
    assert "Settings" in exc_info.value.detail["message"]


@pytest.mark.asyncio
async def test_connect_allows_3000_redirect_in_production(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The migrated :3000 redirect (proxied to the loopback backend) is fine in production."""

    class _DummyClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return None

        async def start_auth(self, **_):
            return "https://bank.example/auth"

    monkeypatch.setattr(sync_endpoints, "EnableBankingClient", _DummyClient)
    monkeypatch.setattr(
        sync_endpoints,
        "get_settings",
        lambda: SimpleNamespace(
            ENVIRONMENT="production",
            ENABLE_BANKING_REDIRECT_URL="http://192.0.2.10:3000/api/v1/sync/callback",
            ENABLE_BANKING_APP_ID="test-app-id",
        ),
    )

    response = await sync_endpoints.connect(redirect=False)
    assert response.auth_url == "https://bank.example/auth"


@pytest.mark.asyncio
async def test_connect_maps_provider_errors_to_structured_http_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _DummyClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return None

        async def start_auth(self, **_kwargs: object) -> str:
            raise EnableBankingError("provider unavailable", status_code=503)

    monkeypatch.setattr(sync_endpoints, "EnableBankingClient", _DummyClient)
    monkeypatch.setattr(
        sync_endpoints,
        "get_settings",
        lambda: SimpleNamespace(
            ENABLE_BANKING_REDIRECT_URL="http://localhost:8000/api/v1/sync/callback",
            ENABLE_BANKING_APP_ID="test-app-id",
        ),
    )

    with pytest.raises(HTTPException) as exc_info:
        await sync_endpoints.connect(redirect=False)

    assert exc_info.value.status_code == 502
    assert exc_info.value.detail == {
        "code": "sync.provider_error",
        "message": "provider unavailable",
    }


@pytest.mark.asyncio
async def test_callback_batch_redirect_includes_remaining(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _DummyClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return None

        async def create_session(self, code: str) -> dict[str, object]:
            return {"session_id": "sess-1", "accounts": [{"uid": "acc-1"}]}

        async def get_session(self, session_id: str) -> dict[str, object]:
            assert session_id == "sess-1"
            return {"session_id": "sess-1", "accounts": [{"uid": "acc-1"}]}

    monkeypatch.setattr(sync_endpoints, "EnableBankingClient", _DummyClient)
    monkeypatch.setattr(sync_endpoints, "upsert_session_db", AsyncMock())
    monkeypatch.setattr(
        sync_endpoints,
        "load_sessions_db",
        AsyncMock(return_value=[{"session_id": "sess-1", "accounts": [{"uid": "acc-1"}]}]),
    )
    monkeypatch.setattr(sync_endpoints, "_missing_nonmanual_accounts", AsyncMock(return_value=[]))
    monkeypatch.setattr(sync_endpoints, "_count_missing_nonmanual_accounts", AsyncMock(return_value=3))
    monkeypatch.setattr(
        sync_endpoints,
        "get_settings",
        lambda: SimpleNamespace(ENABLE_BANKING_SESSION_FILE=Path("/tmp/test-session.json")),
    )

    response = await sync_endpoints.callback(
        code="dummy",
        redirect=True,
        state=sync_endpoints._issue_oauth_state(batch=True),
        db=AsyncMock(),
    )

    assert isinstance(response, RedirectResponse)
    assert response.headers["location"] == "/connected?batch=1&remaining=3"


@pytest.mark.asyncio
async def test_callback_state_opens_one_session_and_is_then_spent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Replay (#1107): the state that opened a session cannot open a second one.

    `_consume_oauth_state` pops the nonce; #1102 proves that for a FAILED return, this proves it
    for a return that linked a bank. A `pop` turned into a `get` fails here: the second call
    would link again instead of landing on `sync.invalid_oauth_state`.
    """

    class _DummyClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return None

        async def create_session(self, code: str) -> dict[str, object]:
            return {"session_id": "sess-1", "accounts": [{"uid": "acc-1"}]}

        async def get_session(self, session_id: str) -> dict[str, object]:
            return {"session_id": "sess-1", "accounts": [{"uid": "acc-1"}]}

    monkeypatch.setattr(sync_endpoints, "EnableBankingClient", _DummyClient)
    monkeypatch.setattr(sync_endpoints, "upsert_session_db", AsyncMock())
    monkeypatch.setattr(sync_endpoints, "load_sessions_db", AsyncMock(return_value=[]))
    monkeypatch.setattr(sync_endpoints, "_missing_nonmanual_accounts", AsyncMock(return_value=[]))
    monkeypatch.setattr(
        sync_endpoints,
        "get_settings",
        lambda: SimpleNamespace(ENABLE_BANKING_SESSION_FILE=Path("/tmp/test-session.json")),
    )
    state = sync_endpoints._issue_oauth_state(batch=False)

    # `batch=False` spelled out: called directly, the `Query` default is a truthy FieldInfo.
    linked = await sync_endpoints.callback(code="dummy", redirect=True, batch=False, state=state, db=AsyncMock())
    replayed = await sync_endpoints.callback(code="dummy", redirect=True, batch=False, state=state, db=AsyncMock())

    assert isinstance(linked, RedirectResponse)
    assert linked.headers["location"] == "/connected"
    assert isinstance(replayed, RedirectResponse)
    assert replayed.headers["location"] == "/connected?failed=sync.invalid_oauth_state"


@pytest.mark.asyncio
async def test_callback_rejects_invalid_state() -> None:
    # Item 1.4 — a callback without a valid issued state is refused (CSRF). Since #1102
    # the refusal reaches the dialog: the browser is sent to the callback page carrying the code,
    # and a caller that asked for JSON gets the same code as a 400.
    response = await sync_endpoints.callback(
        code="dummy",
        redirect=True,
        state="not-an-issued-nonce",
        db=AsyncMock(),
    )
    assert isinstance(response, RedirectResponse)
    assert response.headers["location"] == "/connected?failed=sync.invalid_oauth_state"

    refused = await sync_endpoints.callback(
        code="dummy",
        redirect=False,
        state="not-an-issued-nonce",
        db=AsyncMock(),
    )
    assert isinstance(refused, JSONResponse)
    assert refused.status_code == 400
    assert json.loads(refused.body) == {
        "detail": {
            "code": "sync.invalid_oauth_state",
            "message": "Invalid or expired OAuth state. Please restart the connection flow.",
        }
    }


@pytest.mark.asyncio
async def test_callback_rejects_missing_state() -> None:
    response = await sync_endpoints.callback(
        code="dummy",
        redirect=True,
        state=None,
        db=AsyncMock(),
    )
    assert isinstance(response, RedirectResponse)
    assert response.headers["location"] == "/connected?failed=sync.invalid_oauth_state"

    refused = await sync_endpoints.callback(
        code="dummy",
        redirect=False,
        state=None,
        db=AsyncMock(),
    )
    assert isinstance(refused, JSONResponse)
    assert refused.status_code == 400
    assert json.loads(refused.body)["detail"]["code"] == "sync.invalid_oauth_state"


@pytest.mark.asyncio
async def test_reconnect_dedup_closes_expired_open_session(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reconnect deduplication must close an already-expired but still-open session.

    Q4: an expired session may still have closed=False. The dedup query uses
    closed.is_(False) — it must therefore pick up the stale session regardless
    of its valid_until value and mark it closed=True before inserting the new one.
    """
    from datetime import datetime

    # Insert an expired (but not yet closed) session for bank "TestBank"/"NL".
    stale = EnableBankingSession(
        session_id="stale-session-001",
        aspsp_name="TestBank",
        aspsp_country="NL",
        valid_until=datetime.now(UTC) - timedelta(days=5),
        authorized=True,
        closed=False,
    )
    db_session.add(stale)
    await db_session.flush()

    # Patch callback dependencies so we exercise only the dedup block.
    new_session_data: dict[str, object] = {
        "session_id": "new-session-999",
        "aspsp": {"name": "TestBank", "country": "NL"},
        "accounts": [],
        "valid_until": None,
    }

    class _DummyClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return None

        async def create_session(self, code: str) -> dict[str, object]:
            return new_session_data

        async def get_session(self, session_id: str) -> dict[str, object]:
            return new_session_data

    monkeypatch.setattr(sync_endpoints, "EnableBankingClient", _DummyClient)
    monkeypatch.setattr(sync_endpoints, "upsert_session_db", AsyncMock())
    monkeypatch.setattr(
        sync_endpoints,
        "load_sessions_db",
        AsyncMock(return_value=[new_session_data]),
    )
    monkeypatch.setattr(sync_endpoints, "_missing_nonmanual_accounts", AsyncMock(return_value=[]))
    monkeypatch.setattr(sync_endpoints, "_count_missing_nonmanual_accounts", AsyncMock(return_value=0))
    monkeypatch.setattr(
        sync_endpoints,
        "get_settings",
        lambda: SimpleNamespace(ENABLE_BANKING_SESSION_FILE=Path("/tmp/test-dedup-session.json")),
    )

    response = await sync_endpoints.callback(
        code="dummy",
        redirect=True,
        state=sync_endpoints._issue_oauth_state(batch=False),
        db=db_session,
    )

    assert isinstance(response, RedirectResponse)

    # The stale session must now be marked closed.
    await db_session.refresh(stale)
    assert stale.closed is True
    assert stale.authorized is False
