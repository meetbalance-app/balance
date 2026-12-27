"""tests/test_security_headers.py — Sprint 6 item 6.4: defensive response headers."""
from __future__ import annotations

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_security_headers_present(client: AsyncClient) -> None:
    resp = await client.get("/health")
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["X-Frame-Options"] == "DENY"
    assert resp.headers["Referrer-Policy"] == "no-referrer"
    assert "Permissions-Policy" in resp.headers
    assert "frame-ancestors 'none'" in resp.headers["Content-Security-Policy"]


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/api/docs", "/api/scalar", "/api/openapi.json"])
async def test_docs_may_not_be_framed_and_keep_their_scripts(client: AsyncClient, path: str) -> None:
    """#2031: the docs routes are exempt from the strict policy, which would stop their UI, and
    went out with no policy at all. They get the one directive that stops nothing they load."""
    resp = await client.get(path)
    assert resp.status_code == 200
    assert resp.headers["Content-Security-Policy"] == "frame-ancestors 'none'"
    # The generic headers do stay present.
    assert resp.headers["X-Content-Type-Options"] == "nosniff"


@pytest.mark.asyncio
async def test_no_hsts_in_development(client: AsyncClient) -> None:
    resp = await client.get("/health")
    assert "Strict-Transport-Security" not in resp.headers


@pytest.mark.asyncio
async def test_hsts_in_production(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """The other side of the test above: only the header's absence was measured (#2013)."""
    from app import main

    monkeypatch.setattr(main.settings, "ENVIRONMENT", "production")
    resp = await client.get("/health")
    assert resp.headers["Strict-Transport-Security"] == "max-age=63072000; includeSubDomains"


@pytest.mark.asyncio
async def test_dynamic_api_is_not_cacheable(client: AsyncClient) -> None:
    """Dynamic /api responses must send Cache-Control: no-store so a browser disk cache or
    reverse proxy never serves a stale value (e.g. an old net-worth figure). Binary assets
    (attachment downloads) are excluded so they can still cache."""
    resp = await client.get("/api/v1/auth/status")
    assert resp.headers.get("Cache-Control") == "no-store"
