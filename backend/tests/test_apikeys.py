"""Tests for named API keys (H2)."""
from __future__ import annotations

from datetime import UTC

import pytest
from fastapi import HTTPException
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import _enforce_api_key_scope
from app.schemas.api_key import ApiKeyCreate
from app.services.api_key_service import authenticate_named_key, create_api_key
from tests.test_auth_flow import _complete_setup


async def test_create_and_list_api_key(client: AsyncClient) -> None:
    resp = await client.post("/api/v1/apikeys", json={"name": "mijn-script", "scopes": ["read"]})
    assert resp.status_code == 201
    data = resp.json()
    assert data["name"] == "mijn-script"
    assert data["scopes"] == ["read"]
    assert len(data["key_prefix"]) >= 8
    assert "plaintext_key" in data
    assert len(data["plaintext_key"]) >= 32

    resp2 = await client.get("/api/v1/apikeys")
    assert resp2.status_code == 200
    names = [k["name"] for k in resp2.json()]
    assert "mijn-script" in names


async def test_delete_api_key(client: AsyncClient) -> None:
    resp = await client.post("/api/v1/apikeys", json={"name": "te-verwijderen", "scopes": []})
    assert resp.status_code == 201
    key_id = resp.json()["id"]

    resp2 = await client.delete(f"/api/v1/apikeys/{key_id}")
    assert resp2.status_code == 204

    resp3 = await client.get("/api/v1/apikeys")
    ids = [k["id"] for k in resp3.json()]
    assert key_id not in ids


async def test_delete_nonexistent_returns_404(client: AsyncClient) -> None:
    resp = await client.delete("/api/v1/apikeys/99999")
    assert resp.status_code == 404


async def test_duplicate_name_returns_409(client: AsyncClient) -> None:
    await client.post("/api/v1/apikeys", json={"name": "dubbel", "scopes": ["read"]})
    resp = await client.post("/api/v1/apikeys", json={"name": "dubbel", "scopes": ["write"]})
    assert resp.status_code == 409


async def test_invalid_scope_returns_422(client: AsyncClient) -> None:
    resp = await client.post(
        "/api/v1/apikeys", json={"name": "bad-scope", "scopes": ["superuser"]}
    )
    assert resp.status_code == 422


async def test_authenticate_named_key(db_session: AsyncSession) -> None:
    key, plaintext = await create_api_key(db_session, ApiKeyCreate(name="test-auth", scopes=["read"]))
    found = await authenticate_named_key(db_session, plaintext)
    assert found is not None
    assert found.id == key.id
    assert found.last_used_at is not None


async def test_authenticate_wrong_key_returns_none(db_session: AsyncSession) -> None:
    result = await authenticate_named_key(db_session, "totaal-verkeerde-sleutel")
    assert result is None


async def test_key_used_via_header(client: AsyncClient, db_session: AsyncSession) -> None:
    """A named API key in the X-API-Key header authorises a GET request, and another key does not.

    Before setup the gate lets every request through without reading a key, so this one runs with
    an account and no cookie: only the key can open the route (#2013)."""
    await _complete_setup(client)
    _key, plaintext = await create_api_key(db_session, ApiKeyCreate(name="header-test", scopes=["read"]))
    client.cookies.clear()

    assert (await client.get("/api/v1/accounts", headers={"X-API-Key": plaintext})).status_code == 200
    assert (await client.get("/api/v1/accounts", headers={"X-API-Key": "not-a-key"})).status_code == 401
    assert (await client.get("/api/v1/accounts")).status_code == 401


async def test_expired_key_is_rejected(db_session: AsyncSession) -> None:
    from datetime import datetime
    past = datetime(2020, 1, 1, tzinfo=UTC)
    key, plaintext = await create_api_key(
        db_session,
        ApiKeyCreate(name="verlopen", scopes=["read"], expires_at=past),
    )
    result = await authenticate_named_key(db_session, plaintext)
    assert result is None


async def test_read_scope_blocks_write(client: AsyncClient) -> None:
    """_enforce_api_key_scope blocks write operations without the write scope."""
    # A read-only key may not write.
    with pytest.raises(HTTPException) as exc_info:
        _enforce_api_key_scope("PATCH", "/api/v1/transactions/abc", ["read"])
    assert exc_info.value.status_code == 403

    # A read-only key may read.
    _enforce_api_key_scope("GET", "/api/v1/transactions", ["read"])  # no exception


async def test_write_scope_allows_write(client: AsyncClient) -> None:
    """The write scope lets write operations through; the sync scope guards the sync trigger."""
    # Write scope → may write.
    _enforce_api_key_scope("PATCH", "/api/v1/transactions/abc", ["read", "write"])

    # Without the sync scope → the sync trigger is blocked.
    with pytest.raises(HTTPException) as exc_info:
        _enforce_api_key_scope("POST", "/api/v1/sync/trigger", ["read", "write"])
    assert exc_info.value.status_code == 403

    # With the sync scope → the sync trigger is allowed.
    _enforce_api_key_scope("POST", "/api/v1/sync/trigger", ["read", "sync"])

    # The admin scope is required for system endpoints.
    with pytest.raises(HTTPException) as exc_info:
        _enforce_api_key_scope("PUT", "/api/v1/system/config", ["read", "write"])
    assert exc_info.value.status_code == 403
    _enforce_api_key_scope("PUT", "/api/v1/system/config", ["admin"])
