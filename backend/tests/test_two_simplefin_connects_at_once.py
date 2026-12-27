"""Two SimpleFIN connects at once store one access and spend one token (#1998).

`connect` checked that no access was stored, claimed the setup token, and stored the access it got.
Two requests that both passed the check before either stored anything both claimed: the bridge
handed out two accesses, the second request's insert failed on the settings row's key, and the
reader got the generic conflict (a 500 before the app mapped an integrity error to 409) for a
token that was spent on an access nobody holds. The check, the claim and
the write are one step under a lock now, so the second request finds the first one's access and is
refused before it claims anything.

The test builds that moment rather than hoping for it: each request gets a database session of its
own, and the bridge holds a claim until a second one arrives, or half a second has passed.
"""
from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncGenerator
from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import get_db
from app.main import app
from app.models.app_setting import AppSetting
from app.services.simplefin_sync import ACCESS_KEY
from tests.conftest import test_engine
from tests.simplefin_bridge import HOST, SETUP_TOKEN, FakeBridge, install, token_for

SECOND_TOKEN = token_for(f"https://{HOST}/simplefin/claim/the-second-token")


class _GatedWire(httpx.AsyncClient):
    """The client the SimpleFIN module opens, on the transport a test gives it."""

    transport: httpx.MockTransport | None = None

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs["transport"] = _GatedWire.transport
        super().__init__(*args, **kwargs)


def _claims_wait_for_each_other(monkeypatch: pytest.MonkeyPatch, bridge: FakeBridge) -> list[str]:
    """Every client the SimpleFIN module opens talks to `bridge`, and a claim is answered once a
    second one has come in (or after half a second). Returns the claim paths, in arrival order."""
    install(monkeypatch, bridge)
    claims: list[str] = []
    both = asyncio.Event()

    async def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            claims.append(request.url.path)
            if len(claims) == 2:
                both.set()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(both.wait(), timeout=0.5)
        return bridge.handle(request)

    monkeypatch.setattr(_GatedWire, "transport", httpx.MockTransport(handle))
    monkeypatch.setattr(httpx, "AsyncClient", _GatedWire)
    return claims


def _a_session_per_request() -> None:
    sessions = async_sessionmaker(bind=test_engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)

    async def session_per_request() -> AsyncGenerator[AsyncSession, None]:
        async with sessions() as session:
            yield session

    # On the dict itself, as the client fixture clears it when the test ends.
    app.dependency_overrides[get_db] = session_per_request


async def test_two_connects_at_once_store_one_access_and_spend_one_token(
    db_session: AsyncSession, client: AsyncClient, own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge = FakeBridge()
    claims = _claims_wait_for_each_other(monkeypatch, bridge)
    _a_session_per_request()

    answers = await asyncio.gather(
        client.post("/api/v1/simplefin/connect", json={"setup_token": SETUP_TOKEN}),
        client.post("/api/v1/simplefin/connect", json={"setup_token": SECOND_TOKEN}),
        return_exceptions=True,
    )

    statuses = sorted(a.status_code if isinstance(a, httpx.Response) else repr(a) for a in answers)
    assert statuses == [201, 409], statuses
    # The refused request never reached the bridge: its token is still the reader's to use.
    assert len(claims) == 1
    (refused,) = [a for a in answers if isinstance(a, httpx.Response) and a.status_code == 409]
    detail = refused.json()["detail"]
    assert isinstance(detail, dict) and detail["code"] == "simplefin.already_connected", detail
    assert await db_session.get(AppSetting, ACCESS_KEY) is not None
