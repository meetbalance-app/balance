from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.notification_channel import NotificationChannel
from app.models.push_subscription import PushSubscription
from app.services import notification_channels as channel_service

pytestmark = pytest.mark.asyncio


async def test_create_channel_encrypts_target_and_masks_output(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    payload = {
        "name": "Ops room",
        "target_url": "discord://webhook_id/webhook_token",
        "triggers": "sync_error,token_expiry,daily_alerts",
        "is_active": True,
    }

    response = await client.post("/api/v1/notifications/channels", json=payload)
    assert response.status_code == 201, response.text
    data = response.json()

    assert data["name"] == "Ops room"
    assert data["target_masked"].startswith("discord://")
    assert data["triggers"] == "sync_error,token_expiry,daily_alerts"

    row = (await db_session.execute(select(NotificationChannel))).scalar_one()
    assert row.target_encrypted != payload["target_url"]
    assert payload["target_url"] not in row.target_encrypted


async def test_create_channel_persists_channel_type(client: AsyncClient) -> None:
    payload = {
        "name": "Discord ops",
        "channel_type": "discord",
        "target_url": "discord://webhook_id/webhook_token",
        "triggers": "sync_error,token_expiry,daily_alerts",
        "is_active": True,
    }

    response = await client.post("/api/v1/notifications/channels", json=payload)
    assert response.status_code == 201, response.text
    data = response.json()

    assert data["channel_type"] == "discord"


async def test_create_channel_rejects_invalid_channel_type(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/notifications/channels",
        json={
            "name": "Unknown transport",
            "channel_type": "carrier_pigeon",
            "target_url": "discord://webhook_id/webhook_token",
            "triggers": "sync_error",
        },
    )
    assert response.status_code == 422


async def test_create_channel_rejects_invalid_trigger(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/notifications/channels",
        json={
            "name": "Bad trigger",
            "target_url": "discord://webhook_id/webhook_token",
            "triggers": "sync_error,not_supported",
        },
    )
    assert response.status_code == 422


async def test_channel_test_endpoint_updates_last_error_on_failure(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    create_resp = await client.post(
        "/api/v1/notifications/channels",
        json={
            "name": "Test channel",
            "target_url": "discord://webhook_id/webhook_token",
            "triggers": "sync_error",
        },
    )
    assert create_resp.status_code == 201
    channel_id = create_resp.json()["id"]

    async def _failing_send(_channel: NotificationChannel) -> None:
        raise RuntimeError("simulated delivery failure")

    monkeypatch.setattr(channel_service, "send_test_notification", _failing_send)

    test_resp = await client.post(f"/api/v1/notifications/channels/{channel_id}/test")
    assert test_resp.status_code == 502

    channel = await db_session.get(NotificationChannel, channel_id)
    assert channel is not None
    assert channel.last_error is not None
    assert "simulated delivery failure" in channel.last_error


async def test_channel_test_endpoint_clears_last_error_on_success(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    create_resp = await client.post(
        "/api/v1/notifications/channels",
        json={
            "name": "Recovery channel",
            "target_url": "discord://webhook_id/webhook_token",
            "triggers": "sync_error",
        },
    )
    assert create_resp.status_code == 201
    channel_id = create_resp.json()["id"]

    channel = await db_session.get(NotificationChannel, channel_id)
    assert channel is not None
    channel.last_error = "old error"
    await db_session.commit()

    async def _ok_send(_channel: NotificationChannel) -> None:
        return None

    monkeypatch.setattr(channel_service, "send_test_notification", _ok_send)

    test_resp = await client.post(f"/api/v1/notifications/channels/{channel_id}/test")
    assert test_resp.status_code == 200
    assert test_resp.json()["status"] == "sent"

    refreshed = await db_session.get(NotificationChannel, channel_id)
    assert refreshed is not None
    assert refreshed.last_error is None


async def test_notification_presets_are_listed(client: AsyncClient) -> None:
    response = await client.get("/api/v1/notifications/presets")
    assert response.status_code == 200, response.text

    payload = response.json()
    ids = {item["id"] for item in payload}
    assert {"ops_guardrail", "risk_watch", "reports_only"}.issubset(ids)


async def test_create_channel_with_preset_uses_preset_triggers(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/notifications/channels",
        json={
            "name": "Risk channel",
            "target_url": "discord://webhook_id/webhook_token",
            "preset_id": "risk_watch",
        },
    )
    assert response.status_code == 201, response.text
    payload = response.json()
    assert payload["triggers"] == "budget,large_debit,daily_alerts"


async def test_apply_preset_updates_channel_triggers(client: AsyncClient) -> None:
    create = await client.post(
        "/api/v1/notifications/channels",
        json={
            "name": "Reports channel",
            "target_url": "discord://webhook_id/webhook_token",
            "triggers": "sync_error",
        },
    )
    assert create.status_code == 201, create.text
    channel_id = create.json()["id"]

    apply_resp = await client.post(
        f"/api/v1/notifications/channels/{channel_id}/apply-preset",
        json={"preset_id": "reports_only"},
    )
    assert apply_resp.status_code == 200, apply_resp.text
    assert apply_resp.json()["triggers"] == "monthly_report"


async def test_copilot_digest_reaches_channels_despite_active_push_subscription(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The weekly copilot digest is a channels-only trigger that can never be enabled on a push
    subscription. Regression for item 12: an active web-push subscription must NOT suppress the
    digest on channels (before the fix, the push-union gate returned 0 for copilot_digest)."""
    # A channel that wants the copilot digest.
    create = await client.post(
        "/api/v1/notifications/channels",
        json={
            "name": "Digest channel",
            "target_url": "discord://webhook_id/webhook_token",
            "triggers": channel_service.TRIGGER_COPILOT_DIGEST,
        },
    )
    assert create.status_code == 201, create.text

    # An active push subscription that does NOT list copilot_digest (it cannot).
    db_session.add(
        PushSubscription(
            endpoint="https://example.invalid/push/digest",
            keys={"p256dh": "abc", "auth": "def"},
            user_agent="pytest",
            triggers="sync_error,daily_alerts",
            is_active=True,
        )
    )
    await db_session.commit()

    sends: list[str] = []

    def _capture(target_url: str, *, title: str, body: str, url: str | None = None) -> None:
        sends.append(title)

    monkeypatch.setattr(channel_service, "_send_to_apprise_url", _capture)

    sent = await channel_service.dispatch_apprise_notification(
        db_session,
        trigger=channel_service.TRIGGER_COPILOT_DIGEST,
        title="Weekly digest",
        body="…",
        url="/",
    )
    assert sent == 1  # delivered despite the active push subscription
    assert sends == ["Weekly digest"]


@pytest.mark.parametrize(
    "trigger",
    [
        channel_service.TRIGGER_BANK_DISCONNECT,
        channel_service.TRIGGER_MONTHLY_REPORT,
        channel_service.TRIGGER_UPCOMING_BILL,
        channel_service.TRIGGER_BUDGET,  # the control: the phone carries this one too
    ],
)
async def test_a_phone_subscription_takes_nothing_off_a_channel(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    trigger: str,
) -> None:
    """#1628: a chat channel gets every trigger it lists, whatever a push subscription carries.
    With the phone's default five active, the first three of these reached the channel 0 times."""
    create = await client.post(
        "/api/v1/notifications/channels",
        json={
            "name": "Chat",
            "target_url": "discord://webhook_id/webhook_token",
            "triggers": "bank_disconnect,upcoming_bill,monthly_report,budget",
        },
    )
    assert create.status_code == 201, create.text

    db_session.add(
        PushSubscription(
            endpoint="https://example.invalid/push/phone",
            keys={"p256dh": "abc", "auth": "def"},
            user_agent="pytest",
            triggers="budget,sync_error,token_expiry,large_debit,daily_alerts",
            is_active=True,
        )
    )
    await db_session.commit()

    sends: list[str] = []

    def _capture(target_url: str, *, title: str, body: str, url: str | None = None) -> None:
        sends.append(title)

    monkeypatch.setattr(channel_service, "_send_to_apprise_url", _capture)

    sent = await channel_service.dispatch_apprise_notification(
        db_session, trigger=trigger, title="Event", body="…", url="/"
    )
    assert (sent, sends) == (1, ["Event"])
