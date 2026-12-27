"""ntfy was removed (the owner, 17 October 2026): no new ntfy channel, and one saved before
still lists and fails on its own.

1. A new channel to an ntfy address is refused, by the plugin Apprise parses it to: the `ntfy` and
   `ntfys` schemes and a pasted `https://ntfy.sh/...` alike; the type `ntfy` is no longer one.
2. A channel saved before the removal still lists, masked, and a send over it stores the refusal as
   its `last_error`, sends nothing and leaves the other channels sending.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.notification_channel import NotificationChannel
from app.services import notification_channels as channel_service

pytestmark = pytest.mark.asyncio

NTFY_ADDRESSES = ["ntfy://balance-alerts", "ntfys://ntfy.example.com/balance-alerts", "https://ntfy.sh/balance-alerts"]


# 1. No new ntfy channel.


@pytest.mark.parametrize("target_url", NTFY_ADDRESSES)
async def test_a_new_ntfy_channel_is_refused(client: AsyncClient, target_url: str) -> None:
    response = await client.post(
        "/api/v1/notifications/channels",
        json={"name": "Phone", "target_url": target_url, "triggers": "sync_error"},
    )
    assert response.status_code == 422, response.text
    assert channel_service.NTFY_REMOVED in response.text


async def test_the_ntfy_type_is_no_longer_one(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/notifications/channels",
        json={
            "name": "Phone",
            "channel_type": "ntfy",
            "target_url": "discord://webhook_id/webhook_token",
            "triggers": "sync_error",
        },
    )
    assert response.status_code == 422, response.text


# 2. A channel saved before the removal.


async def test_an_old_ntfy_channel_lists_and_fails_on_its_own(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import apprise
    from apprise.plugins.ntfy import NotifyNtfy

    db_session.add(
        NotificationChannel(
            name="Old phone",
            channel_type="ntfy",
            target_encrypted=channel_service.encrypt_channel_target("ntfys://ntfy.example.com/balance-alerts"),
            triggers="sync_error",
            is_active=True,
        )
    )
    await db_session.commit()
    created = await client.post(
        "/api/v1/notifications/channels",
        json={"name": "Ops room", "target_url": "discord://webhook_id/webhook_token", "triggers": "sync_error"},
    )
    assert created.status_code == 201, created.text

    listed = await client.get("/api/v1/notifications/channels")
    assert listed.status_code == 200, listed.text
    old = next(c for c in listed.json() if c["name"] == "Old phone")
    assert old["channel_type"] == "ntfy"
    assert old["target_masked"] == "ntfys://***"

    # Nothing reaches ntfy, and the other channel is sent as before.
    ntfy_sends: list[str] = []
    monkeypatch.setattr(NotifyNtfy, "send", lambda self, *a, **k: ntfy_sends.append("ntfy") or True)
    delivered: list[str] = []

    def _notify(self: apprise.Apprise, *args: object, **kwargs: object) -> bool:
        delivered.extend(type(server).__name__ for server in self)
        return True

    monkeypatch.setattr(apprise.Apprise, "notify", _notify)
    monkeypatch.setattr(channel_service, "check_apprise_target", lambda target_url: None)

    sent = await channel_service.dispatch_apprise_notification(
        db_session, trigger="sync_error", title="Sync failed", body="A bank did not sync."
    )

    assert sent == 1
    assert ntfy_sends == []
    assert delivered == ["NotifyDiscord"]
    rows = {row.name: row for row in (await db_session.execute(select(NotificationChannel))).scalars()}
    assert rows["Old phone"].last_error == channel_service.NTFY_REMOVED
    assert rows["Ops room"].last_error is None
