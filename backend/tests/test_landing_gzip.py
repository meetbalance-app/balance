"""The landing sends its pages and assets gzipped, and its relayed API answers as they came.

meetbalance.app sent the landing uncompressed (no Content-Encoding, measured with curl on
11 October 2026): mobile Lighthouse about 70, against about 88 with gzip. The relayed waitlist and
founding answers stay uncompressed, since a compressed answer that echoes a visitor's input beside
a secret is how BREACH reads the secret.
"""
from __future__ import annotations

import gzip
from pathlib import Path

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from app import landing_static

PAGE = "<!doctype html><title>Balance</title>" + "<p>Balance keeps your money in view.</p>" * 40
SCRIPT = "export const balance = 1;\n" * 200


class _Upstream:
    """The loopback backend, answering with a body long enough to compress."""

    async def request(self, method: str, url: str, **_: object) -> httpx.Response:
        return httpx.Response(200, json={"echo": "x" * 2000})


def _client(tmp_path: Path) -> AsyncClient:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(PAGE, encoding="utf-8")
    (dist / "assets" / "main.js").write_text(SCRIPT, encoding="utf-8")
    app = landing_static._build_app(str(dist))
    app.state.upstream_client = _Upstream()
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://landing")


@pytest.mark.asyncio
@pytest.mark.parametrize("path, body", [("/", PAGE), ("/assets/main.js", SCRIPT)])
async def test_a_page_and_an_asset_go_out_gzipped(tmp_path: Path, path: str, body: str) -> None:
    async with (
        _client(tmp_path) as client,
        client.stream("GET", path, headers={"Accept-Encoding": "gzip"}) as response,
    ):
        raw = b"".join([chunk async for chunk in response.aiter_raw()])
    assert response.status_code == 200
    assert response.headers["content-encoding"] == "gzip"
    assert "accept-encoding" in response.headers["vary"].lower()
    assert gzip.decompress(raw).decode("utf-8") == body
    assert len(raw) < len(body.encode("utf-8"))
    # The security headers are still on the compressed answer.
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "content-security-policy" in response.headers


@pytest.mark.asyncio
async def test_a_client_that_asks_for_no_gzip_gets_the_plain_page(tmp_path: Path) -> None:
    async with _client(tmp_path) as client:
        response = await client.get("/", headers={"Accept-Encoding": "identity"})
    assert response.status_code == 200
    assert "content-encoding" not in response.headers
    assert response.text == PAGE


@pytest.mark.asyncio
async def test_a_relayed_api_answer_is_never_compressed(tmp_path: Path) -> None:
    async with _client(tmp_path) as client:
        response = await client.get("/api/v1/waitlist/status", headers={"Accept-Encoding": "gzip"})
    assert response.status_code == 200
    assert "content-encoding" not in response.headers
    assert response.json() == {"echo": "x" * 2000}


@pytest.mark.asyncio
async def test_a_range_request_gets_the_plain_bytes_it_asked_for(tmp_path: Path) -> None:
    async with _client(tmp_path) as client:
        response = await client.get(
            "/assets/main.js", headers={"Accept-Encoding": "gzip", "Range": "bytes=0-999"}
        )
    assert response.status_code == 206
    assert "content-encoding" not in response.headers
    assert response.content == SCRIPT.encode("utf-8")[:1000]
