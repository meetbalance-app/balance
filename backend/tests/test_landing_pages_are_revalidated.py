"""A browser asks for a landing page again after an update, and keeps the hashed assets.

The landing sent its pages with no Cache-Control, and a page names the build's assets by their
content hash: a browser that kept an old page kept the old build, and an update of the site could go
unseen until a hard refresh. Every file outside ``assets/`` is now revalidated; the assets, whose
names change with their content, are not.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app import landing_static


def _client(tmp_path: Path) -> AsyncClient:
    dist = tmp_path / "dist"
    (dist / "nl").mkdir(parents=True)
    (dist / "assets").mkdir()
    (dist / "index.html").write_text("<!doctype html><title>Balance</title>", encoding="utf-8")
    (dist / "nl" / "index.html").write_text("<!doctype html><title>Balance</title>", encoding="utf-8")
    (dist / "og-founding-en.png").write_bytes(b"\x89PNG")
    (dist / "assets" / "main-abc123.js").write_text("export {};", encoding="utf-8")
    app = landing_static._build_app(str(dist))
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://landing")


@pytest.mark.parametrize("path", ["/", "/nl/", "/nl/not-a-page", "/og-founding-en.png"])
async def test_a_page_is_asked_for_again(tmp_path: Path, path: str) -> None:
    async with _client(tmp_path) as http:
        resp = await http.get(path)

    assert resp.status_code == 200
    assert resp.headers["cache-control"] == "no-cache"


async def test_an_unchanged_page_answers_304_and_still_says_no_cache(tmp_path: Path) -> None:
    async with _client(tmp_path) as http:
        first = await http.get("/")
        again = await http.get("/", headers={"if-none-match": first.headers["etag"]})

    assert again.status_code == 304
    assert again.headers["cache-control"] == "no-cache"


async def test_a_hashed_asset_stays_cacheable(tmp_path: Path) -> None:
    async with _client(tmp_path) as http:
        resp = await http.get("/assets/main-abc123.js")

    assert resp.status_code == 200
    assert "no-cache" not in resp.headers.get("cache-control", "")
