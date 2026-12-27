"""An answer the unhandled-error handler gives carries the security headers too (#2154, item 2).

Starlette answers an exception no handler took in its outermost layer, outside every `http`
middleware, so `_SecurityHeadersMiddleware` never saw that answer: a 500, or the 409 of an
integrity error that arrived wrapped, went out with only its request id, without the content
policy, `nosniff`, the frame and referrer rules and `no-store`. The fault is raised here by the
database dependency, which every `/api/v1` route asks for first, on the real app and its stack.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import IntegrityError

from app.api.deps import get_db
from app.main import app

pytestmark = pytest.mark.asyncio


def _unhandled() -> Exception:
    return RuntimeError("probe fault")


def _wrapped_integrity() -> Exception:
    try:
        raise IntegrityError("INSERT INTO probe", {}, Exception("UNIQUE constraint failed"))
    except IntegrityError as exc:
        try:
            raise RuntimeError("session teardown failed") from exc
        except RuntimeError as wrapped:
            return wrapped


async def _answer(fault: Callable[[], Exception]) -> httpx.Response:
    async def _failing_db() -> AsyncIterator[None]:
        raise fault()
        yield  # pragma: no cover - a generator, as `get_db` is, that fails before it yields

    app.dependency_overrides[get_db] = _failing_db
    try:
        transport = ASGITransport(app=app, raise_app_exceptions=False)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.get("/api/v1/auth/status")
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.parametrize(
    ("fault", "status"), [(_unhandled, 500), (_wrapped_integrity, 409)], ids=["500", "wrapped-409"]
)
async def test_the_handlers_answer_carries_the_security_headers(
    fault: Callable[[], Exception], status: int
) -> None:
    resp = await _answer(fault)

    assert resp.status_code == status
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["Content-Security-Policy"] == (
        "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"
    )
    assert resp.headers["X-Frame-Options"] == "DENY"
    assert resp.headers["Referrer-Policy"] == "no-referrer"
    assert resp.headers["Permissions-Policy"] == "geolocation=(), microphone=(), camera=()"
    assert resp.headers["Cache-Control"] == "no-store"
    assert resp.headers["X-Request-ID"] == resp.json()["request_id"]


async def test_the_handlers_answer_carries_hsts_in_production(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import main

    monkeypatch.setattr(main.settings, "ENVIRONMENT", "production")
    resp = await _answer(_unhandled)

    assert resp.status_code == 500
    assert resp.headers["Strict-Transport-Security"] == "max-age=63072000; includeSubDomains"
