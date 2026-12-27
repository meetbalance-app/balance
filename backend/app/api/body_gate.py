"""A request body under /api/v1 is read only after the request is authenticated (#1758).

FastAPI reads a request's body — a JSON document, a whole multipart upload — before it runs the
route's dependencies, so `enforce_auth` answered only once the body had arrived. This middleware
runs that same `enforce_auth` first, for every `/api/v1` request that declares a body, and answers
a refusal itself: the body of a request without a valid session or token is never read. A request
it accepts goes on untouched, and the route's own `enforce_auth` still runs, so nothing here can
let in what the route would refuse.

The open routes (`_is_open_auth_path`) and `OPTIONS` pass straight through without opening a
database session: `enforce_auth` lets them in whatever the database says.
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi.exception_handlers import http_exception_handler
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import Request
from starlette.types import ASGIApp, Receive, Scope, Send

from app.api.deps import _is_open_auth_path, enforce_auth, get_db

_API_PREFIX = "/api/v1/"


def _declares_body(scope: Scope) -> bool:
    for name, value in scope["headers"]:
        if name == b"transfer-encoding" or (name == b"content-length" and value.strip() != b"0"):
            return True
    return False


class BodyAuthGate:
    """Answers an unauthenticated `/api/v1` request with a body before the body is read."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or not scope["path"].startswith(_API_PREFIX)
            or scope["method"] == "OPTIONS"
            or not _declares_body(scope)
        ):
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        if _is_open_auth_path(request.url.path):
            await self.app(scope, receive, send)
            return
        owner = scope["app"]
        # The database the routes get: a test's override of `get_db` included.
        provider = owner.dependency_overrides.get(get_db, get_db)
        try:
            async with asynccontextmanager(provider)() as db:
                await enforce_auth(request, db)
        except StarletteHTTPException as exc:
            # The app's own handler, so the refusal is the answer the route would have given.
            handler = owner.exception_handlers.get(StarletteHTTPException, http_exception_handler)
            response = await handler(request, exc)
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)
