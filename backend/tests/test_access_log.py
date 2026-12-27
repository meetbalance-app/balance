"""The access-log middleware emits one WARNING line for failed/slow requests, and stays
silent for healthy fast ones — so a misbehaving endpoint is visible in the logs."""
from __future__ import annotations

import logging

import pytest


@pytest.mark.asyncio
async def test_access_log_warns_on_4xx(client, caplog) -> None:
    with caplog.at_level(logging.WARNING, logger="app.access"):
        resp = await client.get("/nope-xyz-does-not-exist")
    assert resp.status_code == 404
    lines = [r.getMessage() for r in caplog.records if r.name == "app.access"]
    # A path no route answers is not written: the line names a route's template only (#2021).
    assert any("GET (no route) -> 404" in m and "request_id=" in m for m in lines), lines


@pytest.mark.asyncio
async def test_access_log_silent_on_healthy_skip_path(client, caplog) -> None:
    with caplog.at_level(logging.WARNING, logger="app.access"):
        resp = await client.get("/health")
    assert resp.status_code == 200
    assert [r for r in caplog.records if r.name == "app.access"] == []
