"""Tokens and names stay out of the log, a push retires only on the push service's word (#2021).

One test per point of the issue:

* a failed web push logged its whole error text, and a network error's text carries the
  subscription's endpoint, which is its token; the subscription was retired when 403, 404 or 410
  stood anywhere in that text, the token included. Now the line names the kind of error and the
  status, and the status is read off the response.
* with ``DEBUG=true`` apprise, urllib3 and requests wrote bot tokens, push endpoints and message
  texts at DEBUG; they log from WARNING up, as httpx does. So do oauthlib and requests_oauthlib,
  which apprise brings in and which write tokens at DEBUG (#2105).
* the access line wrote the path, so a failed or slow counterparty page wrote the counterparty's
  name; it writes the route's template.
* a request id is ``req`` and a uuid4's hex: one plain hex id in eighteen opened letter, letter,
  digit, digit and was masked as an IBAN, one dashed id in thousands as a card, and a masked id
  could not be found again.
* the update check called GitHub with a blocking ``urlopen`` on the event loop; it runs in a thread.
* the sync brake keyed on the direct peer, the frontend proxy, so every device behind it shared one
  bucket; it keys on the client the trusted proxy names.
* ``/assistant/models`` returned up to 160 characters of a model host's error page as they were;
  they pass the redaction filter.
"""
from __future__ import annotations

import asyncio
import json
import logging
import random
import sys
import time
import types
import urllib.request
import uuid
from collections import deque
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi import BackgroundTasks, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import Response

from app.api.v1.endpoints import sync as sync_endpoints
from app.api.v1.endpoints import system as system_endpoint
from app.core.logging import SensitiveDataFilter, configure_logging
from app.main import _RequestIdMiddleware
from app.models.push_subscription import PushSubscription
from app.services import push_notifications as push
from app.services import sync_service

# ── web push ─────────────────────────────────────────────────────────────────────────────────────

#: A push endpoint's last segment is the subscription's token; this one holds "403" and "410".
_TOKEN = "cH5k-4103-x403Zq"
_ENDPOINT = f"https://push.invalid/fcm/send/{_TOKEN}"


class _PushRefused(Exception):
    """pywebpush's WebPushException in the shape `send_push` reads: a message and the response."""

    def __init__(self, status: int, body: str) -> None:
        super().__init__(f"Push failed: {status}\nResponse body:{body}")
        self.response = SimpleNamespace(status_code=status, text=body)


async def _subscription(db: AsyncSession) -> int:
    sub = PushSubscription(
        endpoint=_ENDPOINT,
        keys={"p256dh": "test-p256dh", "auth": "test-auth"},
        user_agent="pytest",
        triggers="budget",
        is_active=True,
    )
    db.add(sub)
    await db.commit()
    await db.refresh(sub)
    return sub.id


def _push_raises(monkeypatch: pytest.MonkeyPatch, exc: Exception) -> None:
    def _webpush(**_kwargs: Any) -> None:
        raise exc

    fake = types.ModuleType("pywebpush")
    fake.webpush = _webpush
    monkeypatch.setitem(sys.modules, "pywebpush", fake)
    monkeypatch.setattr(push, "_load_vapid", lambda: ("vapid-object", "app-server-key"))


async def _is_active(db: AsyncSession, sub_id: int) -> bool:
    db.expire_all()
    stored = (
        await db.execute(select(PushSubscription).where(PushSubscription.id == sub_id))
    ).scalar_one()
    return stored.is_active


@pytest.mark.asyncio
async def test_a_failed_push_logs_the_kind_of_error_and_never_the_endpoint(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A connection error's text is the URL it could not reach: the endpoint, token and all."""
    await _subscription(db_session)
    _push_raises(
        monkeypatch,
        ConnectionError(f"Max retries exceeded with url: /fcm/send/{_TOKEN} (Caused by timeout)"),
    )

    with caplog.at_level(logging.WARNING, logger=push.logger.name):
        await push.send_push(db_session, "budget", title="t", body="b")

    lines = [r.getMessage() for r in caplog.records if r.name == push.logger.name]
    assert any("ConnectionError" in line for line in lines), "the line names the kind of error"
    assert not any(_TOKEN in line for line in lines), "the subscription's token reached the log"


@pytest.mark.asyncio
async def test_a_status_in_the_error_text_does_not_retire_a_subscription(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A network error has no status; the 403 and 410 in its text are the token's."""
    sub_id = await _subscription(db_session)
    _push_raises(monkeypatch, ConnectionError(f"Max retries exceeded with url: /fcm/send/{_TOKEN}"))

    await push.send_push(db_session, "budget", title="t", body="b")

    assert await _is_active(db_session, sub_id) is True


@pytest.mark.asyncio
async def test_a_server_error_whose_body_says_410_does_not_retire_a_subscription(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    sub_id = await _subscription(db_session)
    _push_raises(monkeypatch, _PushRefused(503, "upstream 410 retry later"))

    await push.send_push(db_session, "budget", title="t", body="b")

    assert await _is_active(db_session, sub_id) is True


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [403, 404, 410])
async def test_the_push_service_s_own_status_retires_a_subscription(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    sub_id = await _subscription(db_session)
    _push_raises(monkeypatch, _PushRefused(status, ""))

    await push.send_push(db_session, "budget", title="t", body="b")

    assert await _is_active(db_session, sub_id) is False


# ── the libraries' own loggers ───────────────────────────────────────────────────────────────────

# oauthlib and requests_oauthlib came in with apprise and write tokens at DEBUG (#2105).
_LIBRARIES = (
    "apprise", "urllib3", "urllib3.connectionpool", "requests",
    "oauthlib", "oauthlib.oauth2", "requests_oauthlib", "requests_oauthlib.oauth2_session",
)


@pytest.mark.parametrize("name", _LIBRARIES)
def test_with_debug_on_the_notification_libraries_log_from_warning_up(name: str) -> None:
    """apprise writes a channel's URL (its bot token) and payload at DEBUG; urllib3 writes every
    request line, a push endpoint's token included; oauthlib and requests_oauthlib a token."""
    root = logging.getLogger()
    tracked = [root, *(logging.getLogger(n) for n in (*_LIBRARIES, "uvicorn", "uvicorn.error"))]
    saved = [(lg, list(lg.handlers), lg.level, lg.propagate) for lg in tracked]
    try:
        configure_logging("text", debug=True)
        assert root.isEnabledFor(logging.DEBUG), "the app's own DEBUG lines stay on"
        assert not logging.getLogger(name).isEnabledFor(logging.INFO)
        assert logging.getLogger(name).isEnabledFor(logging.WARNING)
    finally:
        for lg, handlers, level, propagate in saved:
            lg.handlers = handlers
            lg.setLevel(level)
            lg.propagate = propagate


# ── the access line ──────────────────────────────────────────────────────────────────────────────


def _access_lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == "app.access"]


@pytest.mark.asyncio
async def test_the_access_line_names_the_route_not_the_counterparty(client, caplog) -> None:
    with caplog.at_level(logging.WARNING, logger="app.access"):
        resp = await client.get("/api/v1/counterparties/Jansen%20Bakkerij")
    assert resp.status_code == 404

    lines = _access_lines(caplog)
    assert any("GET /api/v1/counterparties/{name} -> 404" in line for line in lines), lines
    assert not any("Jansen" in line for line in lines)


@pytest.mark.asyncio
async def test_a_name_with_a_slash_is_not_written_either(client, caplog) -> None:
    """A name with a slash in it reaches the route too (#1969), and is still a name."""
    with caplog.at_level(logging.WARNING, logger="app.access"):
        resp = await client.get("/api/v1/counterparties/Jansen%2FBakkerij%20Utrecht")
    assert resp.status_code == 404

    lines = _access_lines(caplog)
    assert any("GET /api/v1/counterparties/{name} -> 404" in line for line in lines), lines
    assert not any("Jansen" in line or "Utrecht" in line for line in lines)


# ── the request id ───────────────────────────────────────────────────────────────────────────────


# uuid4s the filter masked in an earlier id format: plain hex opening letter, letter, digit, digit
# read as an IBAN; dashed, groups 1-3 or 4-5 are sixteen Luhn-valid digits and read as a card.
_MASKED_BEFORE = (
    "ab12cdef-0123-4567-89ab-cdef01234567",
    "17612914-6104-4887-844e-3fcd8f0efcf6",
    "39450059-5773-4917-a0b3-ffe784dac03d",
    "c886ed10-2564-4b91-9983-827297771790",
)


def _filtered(message: str) -> str:
    record = logging.LogRecord("app.access", logging.WARNING, __file__, 0, message, None, None)
    SensitiveDataFilter().filter(record)
    return record.getMessage()


@pytest.mark.asyncio
@pytest.mark.parametrize("lookalike", _MASKED_BEFORE)
async def test_the_filtered_access_line_carries_the_request_id_whole(
    client, caplog, monkeypatch, lookalike
) -> None:
    """The id the response hands the user is the id a search of the log finds."""
    monkeypatch.setattr(uuid, "uuid4", lambda: uuid.UUID(lookalike))
    with caplog.at_level(logging.WARNING, logger="app.access"):
        resp = await client.get("/api/v1/counterparties/Jansen%20Bakkerij")

    request_id = resp.headers["x-request-id"]
    lines = [_filtered(line) for line in _access_lines(caplog)]
    assert lines and all(f"request_id={request_id})" in line for line in lines), (request_id, lines)


@pytest.mark.asyncio
async def test_no_generated_request_id_reads_as_a_card_or_an_iban(monkeypatch) -> None:
    """Four thousand uuid4s drawn to look like what the filter masks, through the middleware: half
    mostly digits (a card across groups), half opening letter, letter, digit, digit (an IBAN)."""
    rng = random.Random(2021)
    hexdigits, letters = "0123456789", "abcdef"

    def lookalike(card_shaped: bool) -> uuid.UUID:
        nibbles = [rng.choice(hexdigits if rng.random() < 0.9 else letters) for _ in range(32)]
        if not card_shaped:
            nibbles[:4] = [rng.choice(letters), rng.choice(letters), "1", "2"]
        return uuid.UUID(hex="".join(nibbles), version=4)

    drawn = iter([lookalike(card_shaped=i % 2 == 0) for i in range(4000)])
    monkeypatch.setattr(uuid, "uuid4", lambda: next(drawn))

    middleware = _RequestIdMiddleware(Response())
    sent: list[dict] = []

    async def receive() -> dict:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict) -> None:
        sent.append(message)

    masked = []
    for _ in range(4000):
        scope = {"type": "http", "method": "GET", "path": "/", "headers": [], "query_string": b""}
        sent.clear()
        await middleware(scope, receive, send)
        request_id = dict(sent[0]["headers"])[b"x-request-id"].decode()
        line = f"request GET /api/v1/accounts -> 500 in 12ms (failed, request_id={request_id})"
        if _filtered(line) != line:
            masked.append(_filtered(line))
    assert masked == [], f"{len(masked)} of 4000 masked, e.g. {masked[:3]}"


# ── the update check ─────────────────────────────────────────────────────────────────────────────


class _Release:
    def read(self) -> bytes:
        return json.dumps({"tag_name": "v0.0.1", "html_url": "https://example.invalid/r", "body": ""}).encode()

    def __enter__(self) -> _Release:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


@pytest.mark.asyncio
async def test_the_update_check_asks_github_off_the_event_loop(monkeypatch) -> None:
    """A slow GitHub held every other request for up to five seconds."""
    on_the_loop: list[bool] = []

    def _urlopen(*_args: Any, **_kwargs: Any) -> _Release:
        try:
            asyncio.get_running_loop()
            on_the_loop.append(True)
        except RuntimeError:
            on_the_loop.append(False)
        return _Release()

    monkeypatch.setattr(urllib.request, "urlopen", _urlopen)
    monkeypatch.setattr(system_endpoint, "origin_slug", lambda: "meetbalance-app/balance")

    result = await system_endpoint.check_for_update()

    assert result.latest_version == "0.0.1"
    assert on_the_loop == [False]


# ── the sync brake ───────────────────────────────────────────────────────────────────────────────


def _via_the_proxy(device: str) -> SimpleNamespace:
    """A request the bundled frontend proxy (loopback, trusted) forwards for `device`."""
    return SimpleNamespace(
        client=SimpleNamespace(host="127.0.0.1"), headers={"x-forwarded-for": device}
    )


@pytest.fixture
def empty_brake():
    sync_endpoints._trigger_history.clear()
    yield
    sync_endpoints._trigger_history.clear()


@pytest.mark.asyncio
async def test_the_sync_brake_counts_per_device_behind_the_proxy(
    monkeypatch: pytest.MonkeyPatch, empty_brake: None
) -> None:
    async def _reserved(**_kwargs: Any) -> bool:
        return True

    monkeypatch.setattr(sync_service, "reserve_sync_run", _reserved)
    monkeypatch.setattr(sync_service, "get_sync_status", lambda: sync_service.SyncStatus(
        status="ok", days_until_expiry=10, expiry_date=None, last_sync_at=None,
        accounts_synced=0, is_syncing=True,
    ))
    phone, laptop = _via_the_proxy("192.168.1.20"), _via_the_proxy("192.168.1.21")  # balance:allow-host

    for _ in range(sync_endpoints._TRIGGER_RATE_LIMIT):
        await sync_endpoints.trigger_sync(request=phone, background_tasks=BackgroundTasks())
    with pytest.raises(HTTPException) as refused:
        await sync_endpoints.trigger_sync(request=phone, background_tasks=BackgroundTasks())
    assert refused.value.status_code == 429

    await sync_endpoints.trigger_sync(request=laptop, background_tasks=BackgroundTasks())


@pytest.mark.asyncio
async def test_the_force_sync_brake_counts_per_device_behind_the_proxy(
    monkeypatch: pytest.MonkeyPatch, empty_brake: None
) -> None:
    async def _busy(*_args: Any, **_kwargs: Any) -> None:
        raise sync_service.SyncBusyError()

    monkeypatch.setattr(sync_service, "force_sync_account", _busy)
    sync_endpoints._trigger_history["192.168.1.20"] = deque(  # balance:allow-host
        [time.monotonic()] * sync_endpoints._TRIGGER_RATE_LIMIT
    )

    async def _status_for(device: str) -> int:
        with pytest.raises(HTTPException) as answered:
            await sync_endpoints.force_sync(
                session_id="s1", request=_via_the_proxy(device), db=None,
                account_uid="uid-1", clear=False, from_date=None,
            )
        return answered.value.status_code

    assert await _status_for("192.168.1.20") == 429  # balance:allow-host
    assert await _status_for("192.168.1.21") == 409, "the laptop passes the brake, to a busy slot"  # balance:allow-host


# ── the model host's error text ──────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_model_host_s_error_page_is_filtered_before_it_is_returned(client, monkeypatch) -> None:
    page = (
        "<html><body>Bad gateway: upstream http://admin:hunter2@10.0.0.5/ "  # balance:allow-host
        "contact jan@example.com, api_key=SECRET123</body></html>"
    )

    async def _refused(provider: str, api_key: str) -> list[str]:
        req = httpx.Request("GET", "http://192.168.1.50:11434/api/tags")  # balance:allow-host
        raise httpx.HTTPStatusError("502", request=req, response=httpx.Response(502, text=page, request=req))

    monkeypatch.setattr("app.services.llm_providers.list_models", _refused)
    resp = await client.post("/api/v1/assistant/models", json={"provider": "openai", "api_key": "k"})

    error = resp.json()["error"]
    assert error.startswith("HTTP 502: ")
    for secret in ("hunter2", "jan@example.com", "SECRET123"):
        assert secret not in error
