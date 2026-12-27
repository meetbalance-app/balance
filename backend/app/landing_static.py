"""Static server for the marketing landing page (LANDING_PAGE=true), plus a tiny
public API proxy for the waitlist/founding endpoints.

Serves the pre-built landing dist over HTTP, only READING it, so the hardened service's read-only
mounts allow it (``vite preview`` writes beside its config). The app lifespan spawns it as a second
uvicorn on ``LANDING_HOST:LANDING_PORT`` (#1596), mirroring the demo instance.

The real backend stays bound to loopback (127.0.0.1:8000), so an off-box reverse proxy (e.g.
Pangolin) cannot reach it directly. To let the public landing submit its waitlist/founding forms
without exposing the whole API, this server forwards *exactly* two path prefixes —
``/api/v1/waitlist/*`` and ``/api/v1/founding/*`` — to the loopback backend. The allowlist is the
code below (two routes); any other ``/api/`` path is a plain 404, never the index page (#2080), and
everything else is served statically. The full ``/api/v1/...`` path is preserved and
``X-Forwarded-For`` is extended with the incoming peer so the backend's
``resolve_client_ip`` (which walks XFF right-to-left, skipping trusted proxies) still sees the
genuine client — provided the operator adds the off-box proxy to ``TRUSTED_PROXY_IPS``.

Every answer carries the app's security headers (#1379): its CSP, with a sha256 per inline script
where the app has a per-request nonce, since a static page cannot mint one. A relayed API answer
keeps the backend's own, but for HSTS: the landing's is its own (#2019).
"""
from __future__ import annotations

import base64
import contextlib
import hashlib
import logging
from collections.abc import AsyncIterator
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath

import httpx
from starlette.applications import Starlette
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.middleware.gzip import GZipMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.client_ip import forwarded_headers_trusted
from app.core.config import get_settings

logger = logging.getLogger(__name__)

LANDING_DIST = get_settings().LANDING_DIST_PATH

# The loopback backend. Hardcoded on purpose — there is no configurable prefix list and no
# configurable upstream; the two routes below ARE the allowlist.
_BACKEND_ORIGIN = "http://127.0.0.1:8000"

# Forward real HTTP verbs for the allowlisted prefixes; the backend enforces which it accepts.
_PROXY_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"]

# Request headers we must not pass through verbatim: Host (httpx sets it from the URL),
# the framing headers (recomputed by httpx), and the forwarded ones (`_forward_headers` sets them).
_DROP_REQUEST_HEADERS = frozenset({
    "host", "content-length", "transfer-encoding", "connection", "keep-alive",
    "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto",
})
# Response headers not relayed: the framing, the encoding (httpx decoded the body already), and the
# backend's HSTS, whose `includeSubDomains` the public origin must not send: it sends its own.
_DROP_RESPONSE_HEADERS = frozenset({
    "content-length", "content-encoding", "transfer-encoding", "connection", "keep-alive",
    "strict-transport-security",
})

# The most body bytes forwarded (#1779): the frontend proxy's default (`DEFAULT_BODY_LIMIT` in
# `frontend/lib/proxy-headers.mjs`, #1758); a waitlist or founding form is a few hundred bytes.
_MAX_BODY_BYTES = 16 * 1024 * 1024
_TOO_LARGE = "Request body too large."


#: How far up the fallback walks: the dist is two levels deep at most, and the cap keeps a crafted
#: URL of hundreds of segments from blocking the event loop with a stat per segment.
_MAX_FALLBACK_DEPTH = 8


class _SPAStaticFiles(StaticFiles):
    """StaticFiles with a client-side-routing fallback to the NEAREST index.html.

    Starlette's StaticFiles RAISES ``HTTPException(404)`` on a missing path (it does not return a
    404 response), so the fallback must catch it. A missing file under ``assets/`` stays a real
    404 — otherwise a broken build would be masked behind index.html.

    The site is built per locale, each prefix with its own ``index.html``: walking the requested
    path's directory chain, deepest first, keeps a typo under ``/founding/nl`` in Dutch (#820), and
    a locale built later is covered without this file learning its name.

    The candidate is resolved and checked to be inside the dist root before it is served, so a
    crafted path cannot walk out of it — ``StaticFiles`` already refuses those, and this must not
    reintroduce what it prevents.
    """

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await self._page_or_nearest_index(path, scope)
        # A page names the build's assets by content hash: revalidated, so an update is seen at
        # once; the hashed assets stay cacheable.
        if not path.startswith("assets/"):
            response.headers["Cache-Control"] = "no-cache"
        return response

    async def _page_or_nearest_index(self, path: str, scope: Scope) -> Response:
        try:
            return await super().get_response(path, scope)
        except HTTPException as exc:
            if exc.status_code != 404 or path.startswith("assets/"):
                raise
            root = Path(self.directory or "").resolve()
            parts = PurePosixPath(path).parts[:-1][:_MAX_FALLBACK_DEPTH]
            for depth in range(len(parts), -1, -1):
                candidate = root.joinpath(*parts[:depth]) / "index.html"
                try:
                    resolved = candidate.resolve()
                    if resolved.is_file() and (
                        resolved == root / "index.html" or root in resolved.parents
                    ):
                        return FileResponse(resolved)
                except OSError:
                    # Skipped, and the walk climbs on. `is_file()` stays inside: for a path that is
                    # too long, `resolve()` stats nothing and the stat raised ENAMETOOLONG here.
                    continue
            raise


#: The script types a browser executes. A JSON-LD block is data that no ``script-src`` governs, so
#: it gets no hash; neither does a script with ``src``, which ``'self'`` already covers.
_EXECUTABLE_SCRIPT_TYPES = frozenset({"", "text/javascript", "application/javascript", "module"})


class _InlineScripts(HTMLParser):
    """The text of every inline script a browser would run, exactly as the page carries it."""

    def __init__(self) -> None:
        super().__init__()
        self.bodies: list[str] = []
        self._body: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        found = dict(attrs)
        kind = (found.get("type") or "").strip().lower()
        if tag == "script" and "src" not in found and kind in _EXECUTABLE_SCRIPT_TYPES:
            self._body = []

    def handle_data(self, data: str) -> None:
        if self._body is not None:
            self._body.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._body is not None:
            self.bodies.append("".join(self._body))
            self._body = None


def _content_security_policy(dist: Path) -> str:
    """The app's CSP (``frontend/src/lib/csp.ts``) for pages that cannot mint a nonce (#1379).

    The app allows its inline scripts by a nonce minted per request. These pages are files, so each
    inline script is allowed by its sha256 instead — today one, the language redirect in
    ``landing/index.html`` — read from the pages actually served, when the server starts: every
    deploy restarts it after a rebuild. ``worker-src`` drops the app's ``blob:`` (nothing here
    starts a worker), and ``style-src`` stays unset as in the app, because the prerendered markup
    carries hundreds of inline style attributes.
    """
    hashes: set[str] = set()
    for page in sorted(dist.rglob("*.html")) if dist.is_dir() else []:
        parser = _InlineScripts()
        parser.feed(page.read_text(encoding="utf-8"))
        parser.close()
        for body in parser.bodies:
            digest = base64.b64encode(hashlib.sha256(body.encode("utf-8")).digest()).decode("ascii")
            hashes.add(f"'sha256-{digest}'")
    return "; ".join([
        "frame-ancestors 'none'",
        "base-uri 'none'",
        "object-src 'none'",
        " ".join(["script-src 'self'", *sorted(hashes)]),
        "connect-src 'self'",
        "worker-src 'self'",
        "form-action 'self'",
    ])


class _SecurityHeaders:
    """Adds the landing's security headers to every answer that does not carry its own."""

    def __init__(self, app: ASGIApp, headers: dict[str, str]) -> None:
        self.app = app
        self.headers = headers

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for key, value in self.headers.items():
                    headers.setdefault(key, value)
            await send(message)

        await self.app(scope, receive, send_with_headers)


def _forward_headers(request: Request) -> list[tuple[str, str]]:
    """Copy the request headers minus the hop-by-hop set, appending the incoming peer to
    ``X-Forwarded-For``; ``X-Forwarded-Host`` and ``-Proto`` are what the landing observed unless
    its peer is a trusted proxy (#2019), the frontend proxy's rule (``buildForwardedHeaders``)."""
    peer = request.client.host if request.client else ""
    existing = request.headers.get("x-forwarded-for", "")
    xff = f"{existing}, {peer}" if existing and peer else (existing or peer)
    headers = [
        (key, value)
        for key, value in request.headers.items()
        if key.lower() not in _DROP_REQUEST_HEADERS
    ]
    if xff:
        headers.append(("x-forwarded-for", xff))
    trusted = forwarded_headers_trusted(request)
    observed = {
        "x-forwarded-host": request.headers.get("host", ""),
        "x-forwarded-proto": request.url.scheme,
    }
    for name, value in observed.items():
        headers.append((name, (request.headers.get(name) if trusted else None) or value))
    return headers


def _relay_response(upstream: httpx.Response) -> Response:
    """Relay the backend response, dropping framing/encoding headers (Starlette recomputes them
    from the already-decoded body)."""
    headers = {
        key: value
        for key, value in upstream.headers.items()
        if key.lower() not in _DROP_RESPONSE_HEADERS
    }
    return Response(content=upstream.content, status_code=upstream.status_code, headers=headers)


async def _bounded_body(request: Request) -> bytes | None:
    """The body, or ``None`` past ``_MAX_BODY_BYTES`` (#1779): a declared length over it is refused
    unread, and a body without one is given up at the limit, so no more than that is held."""
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > _MAX_BODY_BYTES:
        return None
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > _MAX_BODY_BYTES:
            return None
    return bytes(body)


async def _proxy(request: Request) -> Response:
    """Forward an allowlisted request to the loopback backend, preserving the full path/query."""
    # THE PREFIX IS A STRING MATCH ON A PATH NOBODY NORMALISED (#1705). The server has already
    # decoded `%2e%2e` into `..` and `%2f` into `/`, and httpx folds the dots only when it builds the
    # outgoing URL: `/api/v1/waitlist/../../../health` reached `/health` from the public origin. A
    # `..` segment is never forwarded. Read from the scope: `request.url` writes a `\` as `%5C`.
    if ".." in request.scope["path"].replace("\\", "/").split("/"):
        return PlainTextResponse("Bad Request", status_code=400)
    url = f"{_BACKEND_ORIGIN}{request.url.path}"
    if request.url.query:
        url = f"{url}?{request.url.query}"
    body = await _bounded_body(request)
    if body is None:
        # The backend's error shape, as the frontend proxy answers the same refusal.
        return JSONResponse(
            {"detail": _TOO_LARGE, "error": {"code": "http_413", "message": _TOO_LARGE}},
            status_code=413,
        )
    client: httpx.AsyncClient = request.app.state.upstream_client
    try:
        upstream = await client.request(
            request.method, url, headers=_forward_headers(request), content=body
        )
    except httpx.HTTPError:
        # Backend unreachable/timeout/reset — never surface the internal error or a traceback.
        # Log the method+path only (never the query string — it can carry an unsubscribe token).
        logger.warning("Landing proxy: backend unreachable for %s %s", request.method, request.url.path)
        return PlainTextResponse("Bad Gateway", status_code=502)
    return _relay_response(upstream)


def _gzip_unless_range(app: ASGIApp) -> ASGIApp:
    """Gzip around ``app``, but a Range request goes past it: GZipMiddleware compresses a 206 whose
    Content-Range still counts the plain file's bytes, so a resumed download stitched corrupt bytes."""
    gzipped = GZipMiddleware(app)

    async def serve(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and any(key == b"range" for key, _ in scope["headers"]):
            await app(scope, receive, send)
            return
        await gzipped(scope, receive, send)

    return serve


async def _not_here(_request: Request) -> Response:
    return PlainTextResponse("Not Found", status_code=404)


@contextlib.asynccontextmanager
async def _lifespan(app: Starlette) -> AsyncIterator[None]:
    async with httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=2.0)) as client:
        app.state.upstream_client = client
        yield


def _build_app(dist: str) -> Starlette:
    # check_dir=False so importing this module never requires the dist to exist (e.g. in
    # tests/CI); main.py only spawns the server after confirming LANDING_DIST_PATH is a directory.
    # The two proxy routes precede the rest, so only those exact prefixes proxy; any other /api/
    # path is a 404, and everything else falls through to the static SPA.
    headers = {
        "Content-Security-Policy": _content_security_policy(Path(dist)),
        "X-Frame-Options": "DENY",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
    }
    # HSTS in production, as the app sends it (#1379), but without `includeSubDomains`: the landing
    # is the public origin, and from there the flag would hold every host under the domain to https,
    # a box read over plain http on the LAN included.
    if get_settings().ENVIRONMENT == "production":
        headers["Strict-Transport-Security"] = "max-age=63072000"

    async def _server_error(_request: Request, _exc: Exception) -> Response:
        return PlainTextResponse("Internal Server Error", status_code=500, headers=headers)

    static = _SPAStaticFiles(directory=dist, html=True, check_dir=False)
    return Starlette(
        lifespan=_lifespan,
        # Around every answer, soft-404 and missing asset included; a relayed one keeps its own set
        # (HSTS dropped) by setdefault. A 500 goes out beside it: its handler sets them (#2171).
        middleware=[Middleware(_SecurityHeaders, headers=headers)],
        exception_handlers={Exception: _server_error},
        routes=[
            Route("/api/v1/waitlist/{path:path}", _proxy, methods=_PROXY_METHODS),
            Route("/api/v1/founding/{path:path}", _proxy, methods=_PROXY_METHODS),
            Route("/api/{path:path}", _not_here, methods=_PROXY_METHODS),
            # Gzip for the pages and assets only, never the relayed API answers: a compressed answer
            # that echoes what a visitor sent beside a secret is how BREACH reads the secret. The site
            # went out uncompressed, about 70 on mobile Lighthouse against about 88 with gzip.
            Mount("/", app=_gzip_unless_range(static), name="landing"),
        ],
    )


app = _build_app(str(LANDING_DIST))
