"""Only the docs pages themselves get the loose content policy (#2113, item 10).

The exemption was matched by prefix, so `/api/scalar.js`, `/api/docsX`, `/api/openapi.jsonX` or any
path under `/api/scalar/` got `frame-ancestors 'none'` alone instead of the strict policy every
other answer carries. It is matched by the exact path now: the Swagger page, the Scalar page and
the schema keep what their UI needs, and nothing else does.
"""
from __future__ import annotations

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio

STRICT = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"


@pytest.mark.parametrize(
    "path",
    ["/api/scalar.js", "/api/docsX", "/api/docs/x", "/api/scalar/x", "/api/openapi.jsonX", "/api/redoc"],
)
async def test_a_path_that_only_starts_like_a_docs_page_gets_the_strict_policy(
    client: AsyncClient, path: str
) -> None:
    resp = await client.get(path)
    assert resp.headers["Content-Security-Policy"] == STRICT, (resp.status_code, path)


@pytest.mark.parametrize("path", ["/api/docs", "/api/scalar", "/api/openapi.json"])
async def test_the_docs_pages_keep_their_policy(client: AsyncClient, path: str) -> None:
    resp = await client.get(path)
    assert resp.status_code == 200
    assert resp.headers["Content-Security-Policy"] == "frame-ancestors 'none'"
