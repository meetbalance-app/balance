"""The landing server (:3100) forwards exactly the two public prefixes to the loopback
backend and serves everything else statically. See app/landing_static.py.

The upstream client is stubbed via ``app.state.upstream_client`` so nothing binds a port: the
stub records the outgoing request (method/url/headers) the backend would have received.
"""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from starlette.applications import Starlette

from app import landing_static


class _RecordingClient:
    """Stand-in for the httpx.AsyncClient on app.state; records what the proxy forwarded."""

    def __init__(self, responder: Callable[[], httpx.Response]) -> None:
        self.calls: list[SimpleNamespace] = []
        self._responder = responder

    async def request(self, method, url, *, headers=None, content=None):  # noqa: ANN001
        self.calls.append(
            SimpleNamespace(method=method, url=url, headers=dict(headers or []), content=content)
        )
        return self._responder()


#: The six prefixes the landing site is actually built into, each with its OWN index.html. The
#: fixture gives each a distinct marker so a test can say WHICH document came back — the whole
#: point of #820, where a typo under a locale prefix answered 200 with the English one.
LOCALE_PREFIXES = ("", "nl", "de", "founding", "founding/nl", "founding/de")


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    d = tmp_path / "dist"
    d.mkdir()
    for prefix in LOCALE_PREFIXES:
        target = d.joinpath(*prefix.split("/")) if prefix else d
        target.mkdir(parents=True, exist_ok=True)
        (target / "index.html").write_text(
            f"<!doctype html><title>Balance landing</title><!--marker:{prefix or 'root'}-->"
        )
    (d / "assets").mkdir()
    return d


def _ok() -> httpx.Response:
    return httpx.Response(200, json={"status": "ok"})


def _app_with(dist: Path, responder: Callable[[], httpx.Response]) -> tuple[object, _RecordingClient]:
    app = landing_static._build_app(str(dist))
    client = _RecordingClient(responder)
    app.state.upstream_client = client  # bypass lifespan; inject the stub directly
    return app, client


def _http(app: object) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://landing")


async def test_waitlist_prefix_proxies_and_appends_xff(dist: Path) -> None:
    app, client = _app_with(dist, _ok)
    async with _http(app) as http:
        resp = await http.post(
            "/api/v1/waitlist/signups",
            json={"email": "a@b.example"},
            headers={"x-forwarded-for": "203.0.113.9"},
        )

    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}
    assert len(client.calls) == 1
    call = client.calls[0]
    assert call.method == "POST"
    # Full path preserved, not rewritten.
    assert call.url == "http://127.0.0.1:8000/api/v1/waitlist/signups"
    # X-Forwarded-For arrives intact, with the landing peer appended as a second hop.
    hops = [h.strip() for h in call.headers["x-forwarded-for"].split(",")]
    assert hops[0] == "203.0.113.9"
    assert len(hops) == 2


@pytest.mark.parametrize(
    ("peer", "forwarded"),
    [
        # A visitor: the landing states what IT observed — the Host it was asked for, and plain
        # http, the scheme of its own listener.
        ("203.0.113.9", {"x-forwarded-host": "landing", "x-forwarded-proto": "http"}),
        # A trusted proxy in front (loopback here, by default): it saw the real edge, so its pass.
        ("127.0.0.1", {"x-forwarded-host": "evil.example", "x-forwarded-proto": "https"}),
    ],
)
async def test_the_forwarded_host_and_scheme_are_the_landings_own_unless_its_peer_is_trusted(
    dist: Path, peer: str, forwarded: dict[str, str]
) -> None:
    """#2019: a visitor's ``X-Forwarded-Host`` and ``-Proto`` went to the backend verbatim, and the
    backend believes them from the landing, a loopback peer it trusts. The frontend proxy has
    replaced them since #1116 (``proxy-headers.mjs::buildForwardedHeaders``); this is its rule."""
    app, client = _app_with(dist, _ok)
    transport = ASGITransport(app=app, client=(peer, 40000))
    async with AsyncClient(transport=transport, base_url="http://landing") as http:
        await http.post(
            "/api/v1/waitlist/signups",
            json={"email": "a@b.example"},
            headers={"x-forwarded-host": "evil.example", "x-forwarded-proto": "https"},
        )

    [call] = client.calls
    assert {name: call.headers.get(name) for name in forwarded} == forwarded


async def test_founding_prefix_proxies(dist: Path) -> None:
    app, client = _app_with(dist, _ok)
    async with _http(app) as http:
        resp = await http.post("/api/v1/founding/survey", json={"amount": 60, "locale": "en"})

    assert resp.status_code == 200
    assert len(client.calls) == 1
    assert client.calls[0].url == "http://127.0.0.1:8000/api/v1/founding/survey"


async def test_query_string_preserved(dist: Path) -> None:
    # The unsubscribe token lives in the query string — it must reach the backend verbatim.
    app, client = _app_with(dist, _ok)
    async with _http(app) as http:
        await http.get("/api/v1/waitlist/unsubscribe?token=12.abcdef")

    assert client.calls[0].url == "http://127.0.0.1:8000/api/v1/waitlist/unsubscribe?token=12.abcdef"


async def test_other_api_path_is_a_404_and_never_proxied(dist: Path) -> None:
    """#2080: it answered 200 with the landing's index.html, so a route that must not exist on the
    public origin — the waitlist's own screen under /api/v1/system — looked as if it did. A plain
    404, never JSON: the public smoke check reads a JSON answer as the private API exposed."""
    app, client = _app_with(dist, _ok)
    async with _http(app) as http:
        for method, path in (("GET", "/api/v1/other/thing"), ("GET", "/api/v1/system/waitlist"),
                             ("POST", "/api/v1/system/waitlist/launch-mail"), ("GET", "/api/")):
            resp = await http.request(method, path)
            assert resp.status_code == 404, path
            assert "json" not in resp.headers.get("content-type", ""), path
            assert "Balance landing" not in resp.text, path

    assert client.calls == []  # never proxied


async def test_near_miss_prefix_not_proxied(dist: Path) -> None:
    # A path that merely shares the leading string (different segment) must not proxy.
    app, client = _app_with(dist, _ok)
    async with _http(app) as http:
        resp = await http.get("/api/v1/waitlisting/x")

    assert client.calls == []
    assert resp.status_code == 404


async def _raw_get(app: Starlette, raw_path: str) -> int:
    """GET `raw_path` the way uvicorn hands it to the app: `path` percent-decoded, and nothing folded.

    httpx removes dot segments before a request leaves the client, so a test through it never
    sends the path the public site receives (#1705). This goes one level under it.
    """
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET",
        "scheme": "http", "path": unquote(raw_path), "raw_path": raw_path.encode(),
        "query_string": b"", "root_path": "", "headers": [(b"host", b"landing")],
        "client": ("203.0.113.9", 40000), "server": ("landing", 80),
    }
    sent: list[dict] = []

    async def receive() -> dict:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict) -> None:
        sent.append(message)

    await app(scope, receive, send)
    return next(m["status"] for m in sent if m["type"] == "http.response.start")


@pytest.mark.parametrize("raw_path", [
    "/api/v1/waitlist/%2e%2e/%2e%2e/%2e%2e/health",
    "/api/v1/waitlist/../../../health",
    "/api/v1/waitlist/%2e%2e/accounts",
    "/api/v1/founding/%2E%2E/%2E%2E/%2E%2E/docs",
    "/api/v1/waitlist/..%2f..%2f..%2fhealth",
    "/api/v1/waitlist/..%5c..%5c..%5chealth",
])
async def test_a_dot_segment_is_refused_and_never_forwarded(dist: Path, raw_path: str) -> None:
    # The two prefixes are matched as text; `..` after them walked out to /health and the login
    # routes from the public origin (#1705).
    app, client = _app_with(dist, _ok)
    assert await _raw_get(app, raw_path) == 400
    assert client.calls == []


async def test_a_raw_path_inside_the_prefix_is_still_forwarded(dist: Path) -> None:
    app, client = _app_with(dist, _ok)
    assert await _raw_get(app, "/api/v1/waitlist/signups") == 200
    assert [c.url for c in client.calls] == ["http://127.0.0.1:8000/api/v1/waitlist/signups"]


MB = 1024 * 1024
#: The most body bytes the frontend proxy forwards to a route without a limit of its own (#1758).
FRONTEND_DEFAULT_LIMIT = 16 * MB


async def _raw_post(app: Starlette, *, total: int, chunked: bool = False) -> tuple[int, int]:
    """POST `total` bytes to the waitlist and return (status, body bytes the app read).

    The body is produced as the app asks for it, 64 KiB at a time, so nothing it does not read is
    ever made. With `chunked`, the request declares no length, as a chunked upload reaches the app.
    """
    length = [(b"transfer-encoding", b"chunked")] if chunked else [
        (b"content-length", str(total).encode())
    ]
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST",
        "scheme": "http", "path": "/api/v1/waitlist/signups",
        "raw_path": b"/api/v1/waitlist/signups", "query_string": b"", "root_path": "",
        "headers": [(b"host", b"landing"), (b"content-type", b"application/json"), *length],
        "client": ("203.0.113.9", 40000), "server": ("landing", 80),
    }
    step = 64 * 1024
    read = 0
    sent: list[dict] = []

    async def receive() -> dict:
        nonlocal read
        if read >= total:
            return {"type": "http.disconnect"}
        chunk = min(step, total - read)
        read += chunk
        return {"type": "http.request", "body": b"\0" * chunk, "more_body": read < total}

    async def send(message: dict) -> None:
        sent.append(message)

    await app(scope, receive, send)
    status = next(m["status"] for m in sent if m["type"] == "http.response.start")
    return status, read


async def test_a_declared_body_over_the_limit_is_refused_before_it_is_read(dist: Path) -> None:
    # The landing is the public origin; a body was read whole into memory before it was forwarded.
    app, client = _app_with(dist, _ok)
    status, read = await _raw_post(app, total=50 * MB)
    assert status == 413
    assert read == 0
    assert client.calls == []


async def test_a_chunked_body_is_cut_off_at_the_limit(dist: Path) -> None:
    app, client = _app_with(dist, _ok)
    status, read = await _raw_post(app, total=50 * MB, chunked=True)
    assert status == 413
    assert read <= FRONTEND_DEFAULT_LIMIT + 64 * 1024
    assert client.calls == []


async def test_a_chunked_body_within_the_limit_is_forwarded_whole(dist: Path) -> None:
    app, client = _app_with(dist, _ok)
    status, read = await _raw_post(app, total=MB, chunked=True)
    assert status == 200
    assert read == MB
    assert [len(c.content) for c in client.calls] == [MB]


def test_the_landing_limit_is_the_frontend_proxys_default() -> None:
    """One limit for a body on either public proxy: `DEFAULT_BODY_LIMIT` in the frontend's."""
    source = (Path(__file__).resolve().parents[2] / "frontend" / "lib" / "proxy-headers.mjs").read_text()
    assert "const DEFAULT_BODY_LIMIT = 16 * MB;" in source
    assert landing_static._MAX_BODY_BYTES == FRONTEND_DEFAULT_LIMIT


async def test_backend_down_returns_502_without_leaking(dist: Path) -> None:
    def _boom() -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    app, _client = _app_with(dist, _boom)
    async with _http(app) as http:
        resp = await http.post("/api/v1/waitlist/signups", json={})

    assert resp.status_code == 502
    body = resp.text.lower()
    assert "traceback" not in body
    assert "connection refused" not in body
    assert "connecterror" not in body


@pytest.mark.anyio
@pytest.mark.parametrize("prefix", LOCALE_PREFIXES)
async def test_a_typo_keeps_the_reader_in_their_own_language(dist: Path, prefix: str) -> None:
    """A soft 404 answers with the index of the prefix the reader was IN (#820).

    It answered with the ROOT index for every prefix, so `/founding/nl/<typo>` returned 200 carrying
    the English document and `lang="en"` — a reader who mistypes inside the Dutch site was handed
    the English one, and told nothing. The status stays 200 because that is the SPA contract this
    class exists for; what changes is which document it is.
    """
    app, _ = _app_with(dist, _ok)
    path = f"/{prefix}/definitely-not-a-page" if prefix else "/definitely-not-a-page"
    async with _http(app) as client:
        response = await client.get(path)

    assert response.status_code == 200
    assert f"<!--marker:{prefix or 'root'}-->" in response.text


@pytest.mark.anyio
async def test_an_unbuilt_prefix_falls_back_up_the_chain(dist: Path) -> None:
    """A prefix with no index of its own gets the nearest one ABOVE it, not the root's.

    `/founding/nl/deeper/typo` has no `deeper/index.html`, so the walk climbs to `founding/nl`.
    This is what makes the fix derived rather than a list of six names: a locale added tomorrow is
    covered without this file learning about it.
    """
    app, _ = _app_with(dist, _ok)
    async with _http(app) as client:
        response = await client.get("/founding/nl/deeper/still-not-a-page")

    assert response.status_code == 200
    assert "<!--marker:founding/nl-->" in response.text


@pytest.mark.anyio
async def test_a_missing_asset_is_still_a_real_404(dist: Path) -> None:
    """The carve-out that stops a broken build hiding behind an index page."""
    app, _ = _app_with(dist, _ok)
    async with _http(app) as client:
        response = await client.get("/assets/nope.js")

    assert response.status_code == 404


@pytest.mark.anyio
async def test_an_over_long_segment_falls_back_instead_of_raising(dist: Path) -> None:
    """A path the filesystem refuses to look at is skipped, not turned into a 500 (#820).

    `Path.resolve()` does NOT touch the filesystem for a path that is merely too long, so it
    returned happily and the `stat()` behind `is_file()` raised ENAMETOOLONG one line later —
    outside the `try` that was supposed to cover it. The reader got a 500 and the server logged the
    whole requested path. Starlette maps that errno to a 404 for its own lookup; the fallback has
    to do the same one level down.

    The segment is 300 characters, comfortably over NAME_MAX (255) on every filesystem this runs
    on, while the total path stays short enough that nothing else objects.
    """
    app, _ = _app_with(dist, _ok)
    async with _http(app) as client:
        resp = await client.get(f"/founding/nl/{'a' * 300}/typo")

    assert resp.status_code == 200
    assert "<!--marker:founding/nl-->" in resp.text


@pytest.mark.anyio
async def test_a_crafted_path_cannot_walk_out_of_the_dist_root(dist: Path) -> None:
    """The containment clause, which nothing exercised before (#820).

    httpx strips a literal `..` from a URL before sending, so the encoded form is what reaches the
    ASGI app — decoded to `../typo` by the time the walk sees it. Without the clause the fallback
    serves the index one level ABOVE the dist root; in production that is
    `/opt/balance/landing/index.html`, a document the site does not publish.
    """
    outside = dist.parent / "index.html"
    outside.write_text("<!doctype html><!--marker:OUTSIDE-THE-DIST-ROOT-->")

    app, _ = _app_with(dist, _ok)
    async with _http(app) as client:
        resp = await client.get("/%2e%2e/typo")

    assert "OUTSIDE-THE-DIST-ROOT" not in resp.text
    if resp.status_code == 200:
        assert "<!--marker:root-->" in resp.text


@pytest.mark.anyio
async def test_the_walk_is_capped_and_the_cap_changes_no_real_answer(
    dist: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A crafted URL cannot make the fallback do unbounded blocking work (#820).

    Every candidate costs one ``resolve()`` plus one ``stat()``, done synchronously inside the
    event loop of the process that also proxies the waitlist and founding endpoints. Uncapped, a
    URL of a few hundred segments blocked it for a fifth of a second — measured on this box at 600
    segments.

    COUNTING THE LOOKUPS, NOT THE SECONDS. A timing assertion on a shared runner is a coin toss,
    and an assertion on the answer alone proves nothing: the cap deliberately changes no answer,
    because the dist is two levels deep and every candidate above that cannot exist either way.
    What the cap changes is how many times the walk asks the filesystem, so that is what this
    counts — it goes red the moment the slice comes off.
    """
    assert len(max(LOCALE_PREFIXES, key=len).split("/")) <= landing_static._MAX_FALLBACK_DEPTH, (
        "the cap must not be below the deepest prefix the site is actually built into"
    )

    real_resolve = Path.resolve
    seen: list[int] = []

    def counting_resolve(self: Path, *args: object, **kwargs: object) -> Path:
        seen.append(1)
        return real_resolve(self, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", counting_resolve)

    app, _ = _app_with(dist, _ok)
    async with _http(app) as client:
        seen.clear()
        deep = await client.get("/" + "/".join(["a"] * 400) + "/typo")
        deep_lookups = len(seen)
        real = await client.get("/founding/de/typo")

    # One per candidate, plus the root resolve the handler does once before the loop. The bound is
    # generous on purpose: what matters is that it does not grow with the URL.
    assert deep_lookups <= landing_static._MAX_FALLBACK_DEPTH + 3, (
        f"the walk made {deep_lookups} filesystem lookups for a 400-segment URL; "
        f"the cap is {landing_static._MAX_FALLBACK_DEPTH}"
    )
    assert deep.status_code == 200
    assert "<!--marker:root-->" in deep.text
    assert "<!--marker:founding/de-->" in real.text
