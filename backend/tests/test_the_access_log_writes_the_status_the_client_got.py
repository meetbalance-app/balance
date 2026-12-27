"""The access line of a request that failed with an exception writes the status the client got
(#2154, item 3).

An exception no handler took passes the access-log middleware on its way to the unhandled-error
handler, and the middleware wrote `-> 500` for every one. But the handler answers an integrity
error that arrived wrapped with a 409, so the journal said 500 for a refused change the client saw
as a conflict, and a bare integrity error, which the inner handler answers, already said 409. The
fault is raised by the database dependency, which every `/api/v1` route asks for first.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import IntegrityError

from app.api.deps import get_db
from app.main import app

pytestmark = pytest.mark.asyncio

_ROUTE = "/api/v1/auth/status"


def _integrity() -> Exception:
    return IntegrityError("INSERT INTO probe", {}, Exception("UNIQUE constraint failed"))


def _wrapped_integrity() -> Exception:
    try:
        raise _integrity()
    except IntegrityError as exc:
        try:
            raise RuntimeError("session teardown failed") from exc
        except RuntimeError as wrapped:
            return wrapped


def _unhandled() -> Exception:
    return RuntimeError("probe fault")


@pytest.mark.parametrize(
    ("fault", "status"),
    [(_wrapped_integrity, 409), (_integrity, 409), (_unhandled, 500)],
    ids=["wrapped-integrity", "bare-integrity", "unhandled"],
)
async def test_the_access_line_writes_the_status_the_client_got(
    fault: Callable[[], Exception], status: int, caplog: pytest.LogCaptureFixture
) -> None:
    async def _failing_db() -> AsyncIterator[None]:
        raise fault()
        yield  # pragma: no cover - a generator, as `get_db` is, that fails before it yields

    app.dependency_overrides[get_db] = _failing_db
    try:
        transport = ASGITransport(app=app, raise_app_exceptions=False)
        with caplog.at_level(logging.WARNING, logger="app.access"):
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                resp = await client.get(_ROUTE)
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert resp.status_code == status
    lines = [r.getMessage() for r in caplog.records if r.name == "app.access"]
    assert len(lines) == 1, lines
    assert f"request GET {_ROUTE} -> {status} in " in lines[0]
    assert "(failed, " in lines[0]
