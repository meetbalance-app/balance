"""The public landing sends the app's security headers, with hashes where the app has a nonce (#1379).

The landing server sent no security header at all: no CSP, no frame or sniffing protection, on the
one origin this project serves to strangers. The app allows its inline scripts by a nonce minted
per request; these pages are files, so the landing allows its one inline script (the language
redirect in ``landing/index.html``) by its sha256, computed from the pages it serves.
"""
from __future__ import annotations

import base64
import hashlib
import re
from pathlib import Path

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from app import landing_static
from app.core.config import get_settings

APP_CSP = Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "csp.ts"
BACKEND_CSP = "default-src 'none'; frame-ancestors 'none'"

REDIRECT = '\n      (function () { if (location.pathname === "/") location.replace("/nl/"); })();\n    '
JSON_LD = '{"@context": "https://schema.org", "@type": "Organization", "name": "Balance"}'
HOME = (
    '<!doctype html><html lang="en"><head>'
    f"<script>{REDIRECT}</script>"
    f'<script type="application/ld+json">{JSON_LD}</script>'
    '<script type="module" crossorigin src="/assets/main.js"></script>'
    '</head><body style="margin:0"><div id="root"><p style="color:red">Balance</p></div></body></html>'
)


class _Upstream:
    """The loopback backend, answering with a policy of its own."""

    async def request(self, method: str, url: str, **_: object) -> httpx.Response:
        return httpx.Response(
            200, json={"enabled": False}, headers={"content-security-policy": BACKEND_CSP}
        )


def _dist(tmp_path: Path) -> Path:
    dist = tmp_path / "dist"
    (dist / "nl").mkdir(parents=True)
    (dist / "index.html").write_text(HOME, encoding="utf-8")
    (dist / "nl" / "index.html").write_text("<!doctype html><title>Balance</title>", encoding="utf-8")
    return dist


def _client(dist: Path) -> AsyncClient:
    app = landing_static._build_app(str(dist))
    app.state.upstream_client = _Upstream()
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://landing")


def _sha256(text: str) -> str:
    digest = base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode("ascii")
    return f"'sha256-{digest}'"


def _directives(policy: str) -> dict[str, set[str]]:
    parsed: dict[str, set[str]] = {}
    for part in policy.split(";"):
        name, *sources = part.split()
        parsed[name] = set(sources)
    return parsed


async def test_the_inline_script_runs_by_its_hash_and_nothing_else_inline_does(tmp_path: Path) -> None:
    async with _client(_dist(tmp_path)) as http:
        resp = await http.get("/")

    assert resp.status_code == 200
    policy = resp.headers["content-security-policy"]
    # The JSON-LD block is data, which no script-src governs, so it has no hash to carry.
    assert _directives(policy)["script-src"] == {"'self'", _sha256(REDIRECT)}
    assert "unsafe-inline" not in policy
    assert "unsafe-eval" not in policy


@pytest.mark.parametrize("path", ["/", "/nl/", "/nl/not-a-page", "/assets/missing.js"])
async def test_every_answer_carries_the_headers(tmp_path: Path, path: str) -> None:
    async with _client(_dist(tmp_path)) as http:
        resp = await http.get(path)

    assert resp.headers["x-frame-options"] == "DENY"
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["referrer-policy"] == "no-referrer"
    assert "frame-ancestors 'none'" in resp.headers["content-security-policy"]


async def test_a_relayed_api_answer_keeps_the_backends_own_policy(tmp_path: Path) -> None:
    async with _client(_dist(tmp_path)) as http:
        resp = await http.post("/api/v1/founding/survey", json={"amount": 60, "locale": "en"})

    assert resp.status_code == 200
    assert resp.headers["content-security-policy"] == BACKEND_CSP


async def test_in_production_the_landing_sends_hsts_as_the_app_does(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The app sends HSTS in production and the landing sent none, under a heading in security.md
    that said it sends the app's set (#1379). Without ``includeSubDomains``: from the public origin
    that flag would hold every host under the domain to https."""
    monkeypatch.setattr(get_settings(), "ENVIRONMENT", "production")
    async with _client(_dist(tmp_path)) as http:
        resp = await http.get("/nl/")

    assert resp.headers["strict-transport-security"] == "max-age=63072000"


async def test_outside_production_the_landing_sends_no_hsts(tmp_path: Path) -> None:
    async with _client(_dist(tmp_path)) as http:
        resp = await http.get("/nl/")

    assert "strict-transport-security" not in resp.headers


class _UpstreamWithHsts:
    """The loopback backend in production: its HSTS carries ``includeSubDomains`` (``main.py``)."""

    async def request(self, method: str, url: str, **_: object) -> httpx.Response:
        return httpx.Response(
            200,
            json={"status": "ok"},
            headers={
                "content-security-policy": BACKEND_CSP,
                "strict-transport-security": "max-age=63072000; includeSubDomains",
            },
        )


@pytest.mark.parametrize(("environment", "hsts"), [("production", "max-age=63072000"), ("development", None)])
async def test_a_relayed_api_answer_carries_the_landings_own_hsts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, environment: str, hsts: str | None
) -> None:
    """#2019: the backend's HSTS, ``includeSubDomains`` and all, went out on every waitlist and
    founding answer from the public origin — the flag the landing leaves off on purpose."""
    monkeypatch.setattr(get_settings(), "ENVIRONMENT", environment)
    app = landing_static._build_app(str(_dist(tmp_path)))
    app.state.upstream_client = _UpstreamWithHsts()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://landing") as http:
        resp = await http.post("/api/v1/waitlist/signups", json={"email": "a@b.example"})

    assert resp.status_code == 200
    assert resp.headers.get("strict-transport-security") == hsts
    assert resp.headers["content-security-policy"] == BACKEND_CSP


def test_the_landing_policy_is_no_looser_than_the_apps(tmp_path: Path) -> None:
    """Directive for directive, the landing allows nothing the app does not.

    Read from the app's own policy builder, so a directive the app adds or tightens turns this red
    until the landing follows. ``script-src`` is the one the two cannot share: the app's carries a
    nonce, the landing's ``'self'`` and hashes, and nothing else.
    """
    app_policy: dict[str, set[str]] = {}
    source = APP_CSP.read_text(encoding="utf-8")
    for literal in re.findall(r'"((?:[a-z]+-)+(?:src|ancestors|uri|action) [^"]*)"', source):
        name, *sources = literal.split()
        app_policy.setdefault(name, set()).update(sources)
    expected = {"frame-ancestors", "base-uri", "object-src", "connect-src", "worker-src", "form-action"}
    assert expected <= app_policy.keys(), (
        f"read {sorted(app_policy)} from {APP_CSP.name}: has the app's policy builder moved?"
    )

    landing = _directives(landing_static._content_security_policy(_dist(tmp_path)))
    for name, allowed in app_policy.items():
        assert name in landing, f"the app sets {name} and the landing does not"
        extra = sorted(landing[name] - allowed)
        assert not extra, f"{name}: the landing also allows {extra}"
    assert "'self'" in landing["script-src"]
    assert all(src == "'self'" or src.startswith("'sha256-") for src in landing["script-src"])


def test_without_a_build_no_inline_script_is_allowed(tmp_path: Path) -> None:
    """Importing the server never needs the dist, and a missing one hashes nothing."""
    policy = _directives(landing_static._content_security_policy(tmp_path / "not-built"))
    assert policy["script-src"] == {"'self'"}


class _Broken:
    """A fault the proxy does not expect (not an httpx error): the landing answers it with a 500."""

    async def request(self, method: str, url: str, **_: object) -> httpx.Response:
        raise RuntimeError("not an httpx error")


async def test_a_500_carries_the_headers_too(tmp_path: Path) -> None:
    """#2171, item 8: Starlette answers an unhandled error outside every middleware, so the 500 went
    out with none of the landing's headers. The sibling of #2154's for the app."""
    app = landing_static._build_app(str(_dist(tmp_path)))
    app.state.upstream_client = _Broken()
    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://landing"
    ) as client:
        resp = await client.post("/api/v1/waitlist/join", json={})

    assert resp.status_code == 500
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["x-frame-options"] == "DENY"
    assert resp.headers["referrer-policy"] == "no-referrer"
    assert "script-src 'self'" in resp.headers["content-security-policy"]
    assert "not an httpx error" not in resp.text
