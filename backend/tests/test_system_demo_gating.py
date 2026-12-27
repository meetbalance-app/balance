"""/system/* exposes host/system introspection (config, version, backups,
restart) and was reachable unauthenticated in the public-demo subprocess -- the demo's
deliberate login-free exemption isn't supposed to extend past the app's own (synthetic)
data. A router-level dependency independently rejects it regardless of what the global
setup-incomplete auth bypass decided upstream."""
from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.api.v1.endpoints import system as system_endpoints

pytestmark = pytest.mark.asyncio


async def test_system_config_reachable_outside_demo(client: AsyncClient) -> None:
    resp = await client.get("/api/v1/system/config")
    assert resp.status_code == 200


async def test_system_config_blocked_inside_demo_subprocess(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(system_endpoints, "_is_demo_subprocess", lambda: True)

    resp = await client.get("/api/v1/system/config")

    assert resp.status_code == 404


async def test_system_merchants_subrouter_also_blocked_inside_demo(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The included system_merchants sub-router must inherit the parent's gating."""
    monkeypatch.setattr(system_endpoints, "_is_demo_subprocess", lambda: True)

    resp = await client.get("/api/v1/system/merchants/stats")

    assert resp.status_code == 404
