"""Sending a web push does not hold the event loop (#2113, item 8).

pywebpush and requests are synchronous, and `send_push` called `webpush` straight from its async
body, so a push service that took its ten seconds to answer stalled every other request of the
backend for those ten seconds, per subscription. The post now runs in a worker thread, as the
destination check before it already did. The stand-in `webpush` sleeps half a second while a task
beside the send ticks every twenty milliseconds: on the loop it cannot tick until the send is done.
"""
from __future__ import annotations

import asyncio
import sys
import time
import types
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.push_subscription import PushSubscription
from app.services import push_notifications as push

pytestmark = pytest.mark.asyncio

_SLOW_S = 0.5


async def test_a_slow_push_service_leaves_the_loop_free(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_session.add(
        PushSubscription(
            endpoint="https://push.invalid/slow",
            keys={"p256dh": "test-p256dh", "auth": "test-auth"},
            user_agent="pytest",
            triggers="sync_error",
            is_active=True,
        )
    )
    await db_session.commit()

    posted: list[tuple[float, float, dict[str, Any]]] = []

    def slow_webpush(**kwargs: Any) -> None:
        start = time.monotonic()
        time.sleep(_SLOW_S)
        posted.append((start, time.monotonic(), kwargs))

    fake = types.ModuleType("pywebpush")
    fake.webpush = slow_webpush
    monkeypatch.setitem(sys.modules, "pywebpush", fake)
    monkeypatch.setattr(push, "_load_vapid", lambda: ("vapid-object", "app-server-key"))

    ticks: list[float] = []

    async def tick() -> None:
        while True:
            ticks.append(time.monotonic())
            await asyncio.sleep(0.02)

    ticker = asyncio.create_task(tick())
    try:
        sent, total = await push.send_push(db_session, "sync_error", title="t", body="b")
    finally:
        ticker.cancel()

    assert (sent, total) == (1, 1)
    assert len(posted) == 1
    start, end, kwargs = posted[0]
    during = [t for t in ticks if start < t < end]
    assert len(during) >= 5, f"the loop ticked {len(during)} times during a {_SLOW_S}s push"
    # The call itself is unchanged: the same session without redirects and the same time limit.
    assert kwargs["timeout"] == 10
    assert kwargs["requests_session"].max_redirects == 0
    assert kwargs["subscription_info"]["endpoint"] == "https://push.invalid/slow"
