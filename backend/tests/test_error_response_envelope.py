from __future__ import annotations

from collections.abc import AsyncGenerator, Callable

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import IntegrityError


@pytest.mark.asyncio
async def test_not_found_response_has_error_envelope_and_request_id(client: AsyncClient) -> None:
    request_id = "req-404-envelope"

    response = await client.get(
        "/api/v1/route-that-does-not-exist",
        headers={"X-Request-ID": request_id},
    )

    assert response.status_code == 404
    payload = response.json()
    assert payload["detail"] == "Not Found"
    assert payload["error"] == {"code": "http_404", "message": "Not Found"}
    assert payload["request_id"] == request_id
    assert response.headers.get("x-request-id") == request_id


@pytest.mark.asyncio
async def test_sync_http_exception_preserves_structured_detail_in_envelope(client: AsyncClient) -> None:
    request_id = "req-sync-envelope"

    response = await client.delete(
        "/api/v1/sync/disconnect/db-only:missing-session",
        headers={"X-Request-ID": request_id},
    )

    assert response.status_code == 404
    payload = response.json()
    assert payload["request_id"] == request_id
    assert payload["detail"]["code"] == "sync.session_not_found"
    assert payload["error"]["code"] == "sync.session_not_found"
    assert payload["error"]["message"] == payload["detail"]["message"]


def _unhandled() -> None:
    raise RuntimeError("probe fault")


def _wrapped_integrity() -> None:
    try:
        raise IntegrityError("INSERT INTO probe", {}, Exception("UNIQUE constraint failed"))
    except IntegrityError as exc:
        raise RuntimeError("session teardown failed") from exc


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("fault", "status_code", "sent"),
    [(_unhandled, 500, "req-500-envelope"), (_unhandled, 500, None), (_wrapped_integrity, 409, None)],
    ids=["unhandled, id sent", "unhandled, id generated", "integrity arrived wrapped"],
)
async def test_an_answer_of_the_unhandled_error_handler_carries_its_request_id_in_the_header(
    fault: Callable[[], None], status_code: int, sent: str | None
) -> None:
    """That handler answers outside the middleware that sets the header (#2122)."""
    from app.api.deps import get_db
    from app.main import app

    async def _broken_db() -> AsyncGenerator[None, None]:
        fault()
        yield

    app.dependency_overrides[get_db] = _broken_db
    try:
        transport = ASGITransport(app=app, raise_app_exceptions=False)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            response = await ac.get("/api/v1/categories", headers={"X-Request-ID": sent} if sent else {})
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert response.status_code == status_code
    request_id = response.json()["request_id"]
    assert response.headers.get("x-request-id") == request_id
    assert request_id == (sent or request_id) and request_id.startswith("req")
