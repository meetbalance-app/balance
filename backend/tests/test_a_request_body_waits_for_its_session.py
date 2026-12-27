"""A request body under /api/v1 is read only after the request is authenticated (#1758).

FastAPI reads a request's body before it runs the route's dependencies, so `enforce_auth` answered
only once the whole body had arrived. `app/api/body_gate.py` runs the same check first for a
request that declares a body and answers a refusal itself, before the body is read. These drive the
app one level under httpx, with a `receive` that counts the bytes the app takes: none. The
frontend proxy relies on that — it sends a body only once the backend asks for one
(`Expect: 100-continue`), and uvicorn asks when the app first reads.
"""
from __future__ import annotations

import asyncio

import pytest
from httpx import AsyncClient

from app.api.v1.endpoints import auth as auth_endpoints
from app.core.config import get_settings
from app.main import app
from tests.test_auth_flow import PASSWORD, USERNAME, _complete_setup

pytestmark = pytest.mark.asyncio

MB = 1024 * 1024
BOUNDARY = b"gate-test-boundary"
PNG = b"\x89PNG\r\n\x1a\n"


@pytest.fixture(autouse=True)
def _reset_login_state() -> None:
    auth_endpoints._login_history.clear()
    auth_endpoints._spent_challenges.clear()
    auth_endpoints._challenge_fail_counts.clear()


async def _post_counted(
    path: str,
    *,
    total: int,
    chunked: bool = False,
    extra_headers: tuple[tuple[bytes, bytes], ...] = (),
) -> tuple[int, int]:
    """POST a `total`-byte multipart upload to `path` and return (status, body bytes the app read).

    The body is produced as the app asks for it, 64 KiB at a time, so nothing it does not read is
    ever made. With `chunked`, the request declares no length, as a chunked upload reaches the app.
    """
    head = (
        b"--" + BOUNDARY + b"\r\n"
        b'Content-Disposition: form-data; name="file"; filename="receipt.png"\r\n'
        b"Content-Type: image/png\r\n\r\n" + PNG
    )
    tail = b"\r\n--" + BOUNDARY + b"--\r\n"
    filler = total - len(head) - len(tail)
    length = [(b"transfer-encoding", b"chunked")] if chunked else [
        (b"content-length", str(total).encode())
    ]
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST",
        "scheme": "http", "path": path, "raw_path": path.encode(), "query_string": b"",
        "root_path": "",
        "headers": [
            (b"host", b"test"),
            (b"content-type", b"multipart/form-data; boundary=" + BOUNDARY),
            *length,
            *extra_headers,
        ],
        "client": ("127.0.0.1", 40000), "server": ("test", 80),
    }
    step = 64 * 1024
    read = 0
    sent: list[dict] = []
    done = asyncio.Event()
    parts = iter([head, *[b"\0" * step] * (filler // step), b"\0" * (filler % step), tail])
    pending: bytes | None = next(parts)

    async def receive() -> dict:
        nonlocal read, pending
        if pending is None:
            await done.wait()
            return {"type": "http.disconnect"}
        chunk, pending = pending, next(parts, None)
        read += len(chunk)
        return {"type": "http.request", "body": chunk, "more_body": pending is not None}

    async def send(message: dict) -> None:
        sent.append(message)
        if message["type"] == "http.response.body" and not message.get("more_body", False):
            done.set()

    await app(scope, receive, send)
    status = next(m["status"] for m in sent if m["type"] == "http.response.start")
    return status, read


async def test_an_upload_without_a_session_is_refused_before_its_body_is_read(
    client: AsyncClient,
) -> None:
    await _complete_setup(client)
    status, read = await _post_counted("/api/v1/transactions/attachments", total=50 * MB)
    assert status == 401
    assert read == 0


async def test_a_chunked_upload_without_a_session_is_refused_before_its_body_is_read(
    client: AsyncClient,
) -> None:
    await _complete_setup(client)
    status, read = await _post_counted(
        "/api/v1/transactions/attachments", total=50 * MB, chunked=True
    )
    assert status == 401
    assert read == 0


async def test_an_upload_with_a_session_that_is_not_valid_is_refused_unread(
    client: AsyncClient,
) -> None:
    await _complete_setup(client)
    status, read = await _post_counted(
        "/api/v1/transactions/attachments",
        total=50 * MB,
        extra_headers=((b"cookie", b"balance_session=not-a-session"),),
    )
    assert status == 401
    assert read == 0


async def test_the_refusal_is_the_routes_own_answer(client: AsyncClient) -> None:
    # Same status, same envelope, as the route-level refusal of a request without a body.
    await _complete_setup(client)
    client.cookies.clear()
    files = {"file": ("receipt.png", PNG + b"x", "image/png")}
    refused = await client.post("/api/v1/transactions/attachments", files=files)
    assert refused.status_code == 401
    assert refused.json()["detail"] == "Authentication required."
    assert refused.json()["error"]["code"] == "http_401"
    assert refused.headers["x-request-id"]


async def test_an_upload_with_a_session_is_still_stored(client: AsyncClient) -> None:
    await _complete_setup(client)
    csrf = (await client.get("/api/v1/auth/me")).json()["csrf_token"]
    body = PNG + b"\0" * (2 * MB)
    files = {"file": ("receipt.png", body, "image/png")}
    resp = await client.post(
        "/api/v1/transactions/attachments", files=files, headers={"X-CSRF-Token": csrf}
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["file_size"] == len(body)


async def test_an_upload_with_the_machine_token_is_still_stored(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _complete_setup(client)
    client.cookies.clear()
    monkeypatch.setattr(get_settings(), "API_TOKEN", "m" * 40)
    files = {"file": ("receipt.png", PNG + b"x", "image/png")}
    resp = await client.post(
        "/api/v1/transactions/attachments",
        files=files,
        headers={"Authorization": "Bearer " + "m" * 40},
    )
    assert resp.status_code == 201, resp.text


async def test_an_open_route_still_takes_its_body_without_a_session(client: AsyncClient) -> None:
    await _complete_setup(client)
    client.cookies.clear()
    resp = await client.post("/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    assert resp.json()["challenge"]
