"""`GET /first-screen`: the dashboard's first-screen reads answered in one request (#2696).

A cold load fires about twenty reads at once and they queue on the one event loop. This route
answers the reads the page names inside one request, in the order named.

A FEW PARTS AT A TIME, NOT ONE AFTER ANOTHER (#2827, F6): on a short ledger Python's own time
dominates and the fan-out only adds overhead, but on a long one most of a read is SQLite's, which
runs in the driver's thread outside the event loop. One part at a time then leaves that time
unoverlapped, and the bundle was slower than the fan-out it replaced (an invented 5-year ledger on
two CPUs: 3.9 s one after another against 2.9 s all at once). `PART_CONCURRENCY` parts run at once,
each on a session of its own as in the fan-out; the answer keeps the order the page named. The
board's parts (below) have a gate of their own, `BOARD_CONCURRENCY`.

EACH PART IS ITS OWN ROUTE, NOT A COPY OF IT: dispatched in-process through the whole application
(middleware, the `/api/v1` session gate, its router's own gate, the route's refusals, the same
serialisation) with this request's headers, so its answer is the route's own bytes. A part that is
not a 200 with JSON is reported by its status alone, and the page reads it on its own.

ONLY THE FIRST SCREEN'S PATHS AND THE BOARD'S, ONLY GET: any other path is a 400 and never
dispatched, so nothing is reachable that the same session could not read already. The route takes
`require_user`. The board's paths are the reads of the cards below the fold, which the page bundles
once each just after the first screen is in (#2696).
"""

from __future__ import annotations

import asyncio
import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response
from starlette.types import ASGIApp, Message, Scope

from app.api.deps import require_user
from app.models.auth import AuthUser
from app.services import first_screen_memos

logger = logging.getLogger(__name__)

router = APIRouter()

FIRST_SCREEN_PATHS = frozenset(
    {
        "/api/v1/preferences",
        "/api/v1/region",
        "/api/v1/system/config",
        "/api/v1/accounts",
        "/api/v1/transactions/date-range",
        "/api/v1/activity/recent",
        "/api/v1/sync/status",
        "/api/v1/questions/strip",
        "/api/v1/dashboard/alerts",
        "/api/v1/dashboard/insights",
        "/api/v1/dashboard/safe-to-spend",
        "/api/v1/assets",
        "/api/v1/dashboard/summary",
        "/api/v1/dashboard/first-whole-month",
        "/api/v1/dashboard/net-worth-history",
        "/api/v1/dashboard/net-worth-entries",
        "/api/v1/system/fx/rates",
        "/api/v1/categories",
        "/api/v1/dashboard/financial-health",
        "/api/v1/dashboard/categories",
        "/api/v1/dashboard/daily-spend",
    }
)
# The board's cards below the fold (#2696). Not the update check: it waits on GitHub.
BOARD_PATHS = frozenset(
    {
        "/api/v1/accounts/summary",
        "/api/v1/transactions",
        "/api/v1/transactions/summary",
        "/api/v1/dashboard/recurring",
        "/api/v1/dashboard/forecast",
        "/api/v1/dashboard/income-sources",
        "/api/v1/dashboard/savings-goals",
        "/api/v1/dashboard/currency-exposure",
        "/api/v1/dashboard/multi-category-trend",
        "/api/v1/dashboard/cashflow",
        "/api/v1/investments",
        "/api/v1/investments/summary",
        "/api/v1/budgets/envelopes",
    }
)
BUNDLED_PATHS = FIRST_SCREEN_PATHS | BOARD_PATHS
MAX_PARTS = 32
MAX_PART_LENGTH = 512
# How many parts run at once: enough to overlap one part's SQLite time with another's Python, few
# enough that a short ledger keeps the gain of not fanning out (measured in the PR of #2827, F6).
PART_CONCURRENCY = 3
# The board's parts, a gate of their own (#2696): two at a time measured fastest, all at once
# slowest (every part opens a connection of its own).
BOARD_CONCURRENCY = 2


def _part_scope(request: Request, path: str, query: bytes) -> Scope:
    """A GET of `path` from this request's client and headers; its request id ties the part to the bundle."""
    outer = request.scope
    request_id = getattr(request.state, "request_id", None)
    headers = [(k, v) for k, v in outer["headers"] if k != b"x-request-id"]
    if isinstance(request_id, str) and request_id:
        headers.append((b"x-request-id", request_id.encode("ascii")))
    root_path = outer.get("root_path", "")
    return {
        "type": "http",
        # 2.4: a response does not listen for a disconnect while it streams (it never comes here).
        "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": outer.get("http_version", "1.1"),
        "method": "GET",
        "scheme": outer.get("scheme", "http"),
        "server": outer.get("server"),
        "client": outer.get("client"),
        "root_path": root_path,
        "path": root_path + path,
        "raw_path": (root_path + path).encode("ascii"),
        "query_string": query,
        "headers": headers,
        "state": {},
        "extensions": {},
    }


async def _dispatch(app: ASGIApp, scope: Scope) -> tuple[int, bytes | None]:
    """Run one GET through the application; its status, and its body when that is 200 JSON."""
    started = False
    status_code = 0
    content_type = b""
    chunks: list[bytes] = []
    never = asyncio.Event()

    async def receive() -> Message:
        nonlocal started
        if not started:
            started = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await never.wait()
        return {"type": "http.disconnect"}  # pragma: no cover - never set

    async def send(message: Message) -> None:
        nonlocal status_code, content_type
        if message["type"] == "http.response.start":
            status_code = message["status"]
            for key, value in message.get("headers", []):
                if key.lower() == b"content-type":
                    content_type = value
        elif message["type"] == "http.response.body":
            chunks.append(message.get("body", b""))

    await app(scope, receive, send)
    if status_code != 200 or not content_type.startswith(b"application/json"):
        return status_code or 500, None
    return 200, b"".join(chunks)


@router.get("", response_class=Response)
async def first_screen(
    request: Request,
    part: Annotated[list[str], Query(max_length=MAX_PARTS)],
    _user: AuthUser = Depends(require_user),
) -> Response:
    """Each named read's answer, in the order named: `{"parts": [{"status", "body"?}, ...]}`."""
    app: Any = request.scope["app"]
    gate = asyncio.Semaphore(PART_CONCURRENCY)
    board_gate = asyncio.Semaphore(BOARD_CONCURRENCY)
    # Each memo once, not side by side in the parts that missed it (#2973).
    reads_a_memo = [
        len(wanted) <= MAX_PART_LENGTH and wanted.isascii() and wanted.partition("?")[0] in first_screen_memos.READERS
        for wanted in part
    ]
    memos = first_screen_memos.filling() if any(reads_a_memo) else None

    async def answer(wanted: str, reads_memo: bool) -> bytes:
        path, _, query = wanted.partition("?")
        if len(wanted) > MAX_PART_LENGTH or path not in BUNDLED_PATHS or not query.isascii():
            return b'{"status":400}'
        if reads_memo and memos is not None:
            await asyncio.wait({memos})
        async with gate if path in FIRST_SCREEN_PATHS else board_gate:
            try:
                status_code, body = await _dispatch(app, _part_scope(request, path, query.encode("ascii")))
            except Exception as exc:  # noqa: BLE001 - one part's failure is that part's 500, not the bundle's
                logger.warning("first-screen part %s failed: %s", path, type(exc).__name__)
                status_code, body = 500, None
        if body is None:
            return b'{"status":%d}' % status_code
        return b'{"status":200,"body":' + body + b"}"

    pieces = await asyncio.gather(
        *(answer(wanted, memo) for wanted, memo in zip(part, reads_a_memo, strict=True))
    )
    return Response(b'{"parts":[' + b",".join(pieces) + b"]}", media_type="application/json")
