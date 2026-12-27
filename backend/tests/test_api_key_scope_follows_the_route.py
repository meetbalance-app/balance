"""A named key's scope follows the route the request reaches, and its expiry the moment it names (#2018).

Three holes, one test each:

* `GET /sync/connect` hands out the state the open callback writes a bank session with, and a key
  with only `read` got it, because every GET counted as reading. Starting a bank link is a write.
* `sync` was recognised on the path's text — `/sync/` in it, `/trigger` at its end — so a sync key
  wrote a tab override through `PUT /dashboard/recurring/overrides/sync/trigger`, whose last two
  parts are path parameters. The scope is now looked up by the route's template. Each case is sent
  with and without a body: with one, the body gate asks `enforce_auth` before the router has run.
* An `expires_at` with an offset was stored as its wall time and compared as UTC: `+14:00` lived
  fourteen hours too long, `-12:00` died at once. It is converted to UTC before it is stored.

#1993: connecting SimpleFIN and forgetting its access wanted only `write`; they want `admin` now.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import auth as auth_endpoints
from app.api.v1.endpoints import sync as sync_endpoints
from app.models.recurring_tab_override import RecurringTabOverride
from app.schemas.api_key import ApiKeyCreate
from app.services import sync_service
from app.services.api_key_service import authenticate_named_key, create_api_key
from tests.test_api_keys_go_with_the_sessions import _setup

_SPELLED_TRIGGER = "/api/v1/dashboard/recurring/overrides/sync/trigger?tab=fixed"
# A body sends the request through the body gate first (`api/body_gate.py`), before routing.
_WITH_AND_WITHOUT_BODY = pytest.mark.parametrize("body", [None, b"{}"], ids=["no-body", "body"])


@pytest.fixture(autouse=True)
def _reset_login_rate() -> None:
    auth_endpoints._login_history.clear()


async def _key(client: AsyncClient, db: AsyncSession, scopes: list[str]) -> dict[str, str]:
    """A finished setup (so keys are checked at all), a key with `scopes`, and no session cookie."""
    await _setup(client)
    client.cookies.clear()
    _row, plaintext = await create_api_key(db, ApiKeyCreate(name="script", scopes=scopes))
    return {"X-API-Key": plaintext}


class _Bank:
    async def __aenter__(self) -> _Bank:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    async def start_auth(self, **_: object) -> str:
        return "https://bank.example/authorize"


async def test_a_read_key_cannot_start_a_bank_link(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sync_endpoints, "EnableBankingClient", _Bank)
    issued: list[object] = []
    monkeypatch.setattr(sync_endpoints, "_issue_oauth_state", lambda **kw: issued.append(kw) or "state")
    headers = await _key(client, db_session, ["read"])

    response = await client.get("/api/v1/sync/connect", headers=headers)

    assert response.status_code == 403, response.text
    assert "'write' scope" in response.json()["detail"]
    assert issued == [], "no state may be issued to a read key"


async def test_a_write_key_still_starts_a_bank_link(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sync_endpoints, "EnableBankingClient", _Bank)
    headers = await _key(client, db_session, ["read", "write"])

    response = await client.get("/api/v1/sync/connect", headers=headers)

    assert response.status_code == 200, response.text
    assert response.json()["auth_url"] == "https://bank.example/authorize"


@_WITH_AND_WITHOUT_BODY
async def test_a_sync_key_cannot_write_through_a_path_that_spells_sync_trigger(
    client: AsyncClient, db_session: AsyncSession, body: bytes | None
) -> None:
    headers = await _key(client, db_session, ["read", "sync"])

    response = await client.put(_SPELLED_TRIGGER, headers=headers, content=body)

    assert response.status_code == 403, response.text
    assert "'write' scope" in response.json()["detail"]
    assert (await db_session.execute(select(RecurringTabOverride))).scalars().all() == []


@_WITH_AND_WITHOUT_BODY
async def test_a_write_key_writes_through_that_path(
    client: AsyncClient, db_session: AsyncSession, body: bytes | None
) -> None:
    headers = await _key(client, db_session, ["read", "write"])

    response = await client.put(_SPELLED_TRIGGER, headers=headers, content=body)

    assert response.status_code == 204, response.text
    rows = (await db_session.execute(select(RecurringTabOverride))).scalars().all()
    assert [(row.key_kind, row.key_value, row.tab) for row in rows] == [("sync", "trigger", "fixed")]


@_WITH_AND_WITHOUT_BODY
async def test_a_sync_key_still_reaches_the_sync_trigger(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, body: bytes | None
) -> None:
    # The handler is reached and answers "already running", so no sync starts in the test.
    async def _taken(**_: object) -> bool:
        return False

    monkeypatch.setattr(sync_service, "reserve_sync_run", _taken)
    monkeypatch.setattr(sync_endpoints, "_trigger_history", {})
    headers = await _key(client, db_session, ["sync"])

    response = await client.post("/api/v1/sync/trigger", headers=headers, content=body)

    assert response.status_code == 409, response.text
    assert response.json()["detail"] == "A sync is already in progress."


async def test_a_write_key_without_sync_is_refused_at_the_sync_trigger(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    headers = await _key(client, db_session, ["read", "write"])

    response = await client.post("/api/v1/sync/trigger", headers=headers)

    assert response.status_code == 403, response.text
    assert "'sync' scope" in response.json()["detail"]


_SIMPLEFIN_CONNECT = ("POST", "/api/v1/simplefin/connect", {"setup_token": "not-a-token"})
_SIMPLEFIN_DISCONNECT = ("DELETE", "/api/v1/simplefin", None)


@pytest.mark.parametrize(("method", "path", "body"), [_SIMPLEFIN_CONNECT, _SIMPLEFIN_DISCONNECT])
async def test_a_write_key_cannot_connect_or_disconnect_simplefin(
    client: AsyncClient,
    db_session: AsyncSession,
    method: str,
    path: str,
    body: dict[str, str] | None,
) -> None:
    headers = await _key(client, db_session, ["read", "write", "sync"])

    response = await client.request(method, path, headers=headers, json=body)

    assert response.status_code == 403, response.text
    assert "'admin' scope" in response.json()["detail"]


@pytest.mark.parametrize(
    ("method", "path", "body", "answer"),
    [(*_SIMPLEFIN_CONNECT, 400), (*_SIMPLEFIN_DISCONNECT, 404)],
)
async def test_an_admin_key_reaches_simplefins_connect_and_disconnect(
    client: AsyncClient,
    db_session: AsyncSession,
    method: str,
    path: str,
    body: dict[str, str] | None,
    answer: int,
) -> None:
    # The route answers: the token is not one (400), nothing is connected (404).
    headers = await _key(client, db_session, ["admin"])

    response = await client.request(method, path, headers=headers, json=body)

    assert response.status_code == answer, response.text


async def test_a_write_key_still_reads_and_syncs_simplefin(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    headers = await _key(client, db_session, ["read", "write"])

    assert (await client.get("/api/v1/simplefin/status", headers=headers)).status_code == 200
    # Past the scope: the route answers that nothing is connected.
    assert (await client.post("/api/v1/simplefin/sync", headers=headers)).status_code == 404


async def test_an_expiry_east_of_utc_ends_at_its_own_moment(db_session: AsyncSession) -> None:
    # An hour ago, written in +14:00: its wall time lies thirteen hours ahead of UTC's clock.
    an_hour_ago = (datetime.now(UTC) - timedelta(hours=1)).astimezone(timezone(timedelta(hours=14)))
    _row, plaintext = await create_api_key(
        db_session, ApiKeyCreate(name="east", scopes=["read"], expires_at=an_hour_ago)
    )

    assert await authenticate_named_key(db_session, plaintext) is None


async def test_an_expiry_west_of_utc_does_not_end_at_once(db_session: AsyncSession) -> None:
    # An hour from now, written in -12:00: its wall time lies eleven hours behind UTC's clock.
    in_an_hour = (datetime.now(UTC) + timedelta(hours=1)).astimezone(timezone(timedelta(hours=-12)))
    row, plaintext = await create_api_key(
        db_session, ApiKeyCreate(name="west", scopes=["read"], expires_at=in_an_hour)
    )

    assert await authenticate_named_key(db_session, plaintext) is not None
    # Stored as the naive UTC the column holds everywhere else.
    assert row.expires_at == in_an_hour.astimezone(UTC).replace(tzinfo=None)


async def test_an_expiry_without_an_offset_is_kept_as_utc(db_session: AsyncSession) -> None:
    in_an_hour = datetime.now(UTC).replace(tzinfo=None) + timedelta(hours=1)
    row, plaintext = await create_api_key(
        db_session, ApiKeyCreate(name="naive", scopes=["read"], expires_at=in_an_hour)
    )

    assert row.expires_at == in_an_hour
    assert await authenticate_named_key(db_session, plaintext) is not None
