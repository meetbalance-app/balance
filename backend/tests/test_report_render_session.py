from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.services.report_render_session import (
    consume_render_session,
    create_render_session,
)

pytestmark = pytest.mark.asyncio


async def test_render_session_is_single_use_and_ttl_bounded() -> None:
    token = create_render_session({"hello": "world"})
    assert consume_render_session(token) == {"hello": "world"}
    # Single-use: a second read returns nothing.
    assert consume_render_session(token) is None
    # Unknown id returns nothing.
    assert consume_render_session("nope") is None
    # Already-expired session is not returned.
    expired = create_render_session({"x": 1}, ttl_seconds=-1)
    assert consume_render_session(expired) is None


async def test_render_session_endpoint_returns_and_consumes(client: AsyncClient) -> None:
    payload = {"config": {"widgets": []}, "resolved_widgets": [], "template_name": "Test"}
    token = create_render_session(payload)

    ok = await client.get(f"/api/v1/reports/render-sessions/{token}")
    assert ok.status_code == 200
    assert ok.json() == payload

    # Consumed on first read → second fetch is a 404.
    gone = await client.get(f"/api/v1/reports/render-sessions/{token}")
    assert gone.status_code == 404

    missing = await client.get("/api/v1/reports/render-sessions/does-not-exist")
    assert missing.status_code == 404
