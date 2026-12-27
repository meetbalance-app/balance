"""Web Push subscription endpoints (X8).

GET  /notifications/vapid-key       — public application server key for browser
POST /notifications/subscribe       — register a push subscription
DELETE /notifications/subscribe     — unregister a subscription (by endpoint)
GET  /notifications/subscriptions   — list active subscriptions (admin)
PATCH /notifications/subscriptions/{id} — update triggers
"""
from __future__ import annotations

import asyncio
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.demo import block_in_demo
from app.api.deps import get_db
from app.core.config import get_settings
from app.core.redaction import redact_sensitive_text
from app.models.notification_channel import NotificationChannel
from app.models.push_subscription import PushSubscription
from app.services import notification_channels as channel_service
from app.services import push_notifications

router = APIRouter()


class PushSubscriptionCreate(BaseModel):
    """Request body to register or refresh a browser Web Push subscription."""

    endpoint: str = Field(description="Browser push service endpoint URL returned by `PushManager.subscribe`.")
    keys: dict[str, str] = Field(
        description="Subscription encryption keys; must contain `p256dh` and `auth` entries.",
    )
    user_agent: str | None = Field(
        default=None,
        description="Optional client user-agent string; falls back to the request header when omitted.",
    )
    triggers: str | None = Field(
        default=None,
        description="Optional comma-separated list of trigger names; defaults to the standard push triggers.",
    )
    preset_id: str | None = Field(
        default=None,
        description="Optional preset identifier used to derive triggers when `triggers` is not supplied.",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "endpoint": "https://fcm.googleapis.com/fcm/send/abc123",
                "keys": {"p256dh": "BNcRdreALRFXTkOOUHK1EtK2wtaz5Ry4YfYCA_0QTpQ", "auth": "tBHItJI5svbpez7KI4CCXg"},
                "user_agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)",
                "triggers": "budget_overrun,low_balance",
                "preset_id": "essentials",
            }
        }
    )


class PushSubscriptionRead(BaseModel):
    """A stored Web Push subscription as returned by the API."""

    id: int = Field(description="Unique identifier of the push subscription.")
    endpoint: str = Field(description="Browser push service endpoint URL for this subscription.")
    user_agent: str | None = Field(description="User-agent string recorded when the subscription was created.")
    triggers: str = Field(description="Comma-separated list of trigger names this subscription receives.")
    is_active: bool = Field(description="Whether the subscription is currently active and eligible to receive pushes.")

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "id": 12,
                "endpoint": "https://fcm.googleapis.com/fcm/send/abc123",
                "user_agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)",
                "triggers": "budget_overrun,low_balance",
                "is_active": True,
            }
        },
    )


class PushSubscriptionDelete(BaseModel):
    """Request body to unregister a Web Push subscription by its endpoint."""

    endpoint: str = Field(description="Browser push service endpoint URL of the subscription to deactivate.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "endpoint": "https://fcm.googleapis.com/fcm/send/abc123",
            }
        }
    )


class PushSubscriptionPatch(BaseModel):
    """Partial update for a Web Push subscription's triggers or active state."""

    triggers: str | None = Field(
        default=None,
        description="New comma-separated list of trigger names; unchanged when omitted.",
    )
    preset_id: str | None = Field(
        default=None,
        description="Preset identifier whose triggers replace the current ones; unchanged when omitted.",
    )
    is_active: bool | None = Field(
        default=None,
        description="New active state for the subscription; unchanged when omitted.",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "triggers": "budget_overrun,sync_error",
                "preset_id": "essentials",
                "is_active": True,
            }
        }
    )


class NotificationChannelCreate(BaseModel):
    """Request body to create an outbound (Apprise) notification channel."""

    name: str = Field(min_length=1, max_length=120, description="Human-readable display name for the channel.")
    channel_type: str = Field(
        default=channel_service.DEFAULT_NOTIFICATION_CHANNEL_TYPE,
        min_length=1,
        max_length=32,
        description="Channel transport type (e.g. the default Apprise transport).",
    )
    target_url: str = Field(
        min_length=3,
        max_length=2048,
        description="Apprise target URL the notification is delivered to; stored encrypted at rest.",
    )
    triggers: str | None = Field(
        default=None,
        max_length=256,
        description="Optional comma-separated list of trigger names; defaults to the standard channel triggers.",
    )
    preset_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=64,
        description="Optional preset identifier used to derive triggers when `triggers` is not supplied.",
    )
    is_active: bool = Field(default=True, description="Whether the channel is active and eligible to dispatch notifications.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "name": "Personal Telegram",
                "channel_type": "apprise",
                "target_url": "tgram://123456789:ABCdefGhIJklMNopQRstuVWxyz/-1001234567890",
                "triggers": "budget_overrun,sync_error",
                "preset_id": "essentials",
                "is_active": True,
            }
        }
    )


class NotificationChannelPatch(BaseModel):
    """Partial update for an outbound notification channel."""

    name: str | None = Field(
        default=None,
        min_length=1,
        max_length=120,
        description="New display name for the channel; unchanged when omitted.",
    )
    channel_type: str | None = Field(
        default=None,
        min_length=1,
        max_length=32,
        description="New channel transport type; unchanged when omitted.",
    )
    target_url: str | None = Field(
        default=None,
        min_length=3,
        max_length=2048,
        description="New Apprise target URL (re-encrypted on update); unchanged when omitted.",
    )
    triggers: str | None = Field(
        default=None,
        max_length=256,
        description="New comma-separated list of trigger names; unchanged when omitted.",
    )
    preset_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=64,
        description="Preset identifier whose triggers replace the current ones; unchanged when omitted.",
    )
    is_active: bool | None = Field(
        default=None,
        description="New active state for the channel; unchanged when omitted.",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "name": "Personal Telegram",
                "channel_type": "apprise",
                "target_url": "tgram://123456789:ABCdefGhIJklMNopQRstuVWxyz/-1001234567890",
                "triggers": "budget_overrun,low_balance",
                "preset_id": "essentials",
                "is_active": True,
            }
        }
    )


class NotificationPresetRead(BaseModel):
    """A predefined bundle of notification triggers offered to the user."""

    id: str = Field(description="Stable identifier of the preset.")
    name: str = Field(description="Human-readable display name of the preset.")
    description: str = Field(description="Short explanation of what the preset covers.")
    triggers: str = Field(description="Comma-separated list of trigger names included in the preset.")
    supports_push: bool = Field(description="Whether the preset's triggers are all valid for Web Push subscriptions.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "essentials",
                "name": "Essentials",
                "description": "Budget overruns, low balances and sync errors.",
                "triggers": "budget_overrun,low_balance,sync_error",
                "supports_push": True,
            }
        }
    )


class NotificationPresetApply(BaseModel):
    """Request body to apply a trigger preset to a channel or subscription."""

    preset_id: str = Field(min_length=1, max_length=64, description="Identifier of the preset whose triggers should be applied.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "preset_id": "essentials",
            }
        }
    )


class NotificationChannelRead(BaseModel):
    """A stored outbound notification channel as returned by the API."""

    id: int = Field(description="Unique identifier of the notification channel.")
    name: str = Field(description="Human-readable display name of the channel.")
    channel_type: str = Field(description="Channel transport type (e.g. the Apprise transport).")
    target_masked: str = Field(description="Masked form of the target URL, safe to display (secrets redacted).")
    triggers: str = Field(description="Comma-separated list of trigger names this channel dispatches.")
    is_active: bool = Field(description="Whether the channel is active and eligible to dispatch notifications.")
    last_error: str | None = Field(description="Last dispatch error message, or null when the last attempt succeeded.")
    created_at: datetime = Field(description="Timestamp when the channel was created.")
    updated_at: datetime = Field(description="Timestamp when the channel was last updated.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": 3,
                "name": "Personal Telegram",
                "channel_type": "apprise",
                "target_masked": "tgram://***",
                "triggers": "budget_overrun,sync_error",
                "is_active": True,
                "last_error": None,
                "created_at": "2026-06-01T08:30:00Z",
                "updated_at": "2026-06-19T14:05:00Z",
            }
        }
    )


def _to_channel_read(channel: NotificationChannel) -> NotificationChannelRead:
    try:
        target_url = channel_service.decrypt_channel_target(channel.target_encrypted)
        target_masked = channel_service.mask_target_url(target_url)
    except ValueError:
        target_masked = "invalid://***"

    return NotificationChannelRead(
        id=channel.id,
        name=channel.name,
        channel_type=channel.channel_type,
        target_masked=target_masked,
        triggers=channel.triggers,
        is_active=channel.is_active,
        last_error=channel.last_error,
        created_at=channel.created_at,
        updated_at=channel.updated_at,
    )


def _preset_triggers_for_push(*, preset_id: str) -> str:
    preset = channel_service.get_notification_preset(preset_id)
    return push_notifications.normalize_push_triggers(preset.triggers)


def _preset_triggers_for_channels(*, preset_id: str) -> str:
    preset = channel_service.get_notification_preset(preset_id)
    return channel_service.normalize_channel_triggers(preset.triggers)


@router.get(
    "/vapid-key",
    summary="VAPID application server public key",
    description="Returns the public key needed for `PushManager.subscribe({ applicationServerKey })`. Empty string when push is not configured.",
)
async def get_vapid_key() -> dict[str, str]:
    """Return the VAPID public key for browser push subscription, or empty when push is disabled."""
    settings = get_settings()
    if not settings.PUSH_NOTIFICATIONS_ENABLED:
        return {"key": "", "enabled": "false"}
    return {
        "key": settings.VAPID_APPLICATION_SERVER_KEY,
        "enabled": "true",
    }


@router.get(
    "/presets",
    response_model=list[NotificationPresetRead],
    summary="List notification trigger presets",
)
async def list_notification_presets() -> list[NotificationPresetRead]:
    """List the available notification trigger presets and whether each supports Web Push."""
    presets = channel_service.list_notification_presets()
    rows: list[NotificationPresetRead] = []
    for preset in presets:
        supports_push = True
        try:
            push_notifications.normalize_push_triggers(preset.triggers)
        except ValueError:
            supports_push = False

        rows.append(
            NotificationPresetRead(
                id=preset.id,
                name=preset.name,
                description=preset.description,
                triggers=preset.triggers,
                supports_push=supports_push,
            )
        )
    return rows


@router.post(
    "/subscribe",
    status_code=status.HTTP_201_CREATED,
    response_model=PushSubscriptionRead,
    summary="Register a Web Push subscription",
    dependencies=[Depends(block_in_demo)],
)
async def subscribe(
    body: PushSubscriptionCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> PushSubscription:
    """Register a new Web Push subscription, or refresh an existing one with the same endpoint."""
    if not get_settings().PUSH_NOTIFICATIONS_ENABLED:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Push notifications are not enabled.")

    if not body.endpoint or not body.keys.get("p256dh") or not body.keys.get("auth"):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Invalid subscription: missing endpoint or keys.")
    # The server posts to the endpoint later: the rule every destination meets (#1779).
    try:
        await asyncio.to_thread(push_notifications.check_endpoint, body.endpoint)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

    existing = await db.execute(
        select(PushSubscription).where(PushSubscription.endpoint == body.endpoint)
    )
    trigger_input = body.triggers
    if body.preset_id is not None and trigger_input is None:
        try:
            trigger_input = _preset_triggers_for_push(preset_id=body.preset_id)
        except ValueError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

    if trigger_input is None:
        trigger_input = push_notifications.DEFAULT_PUSH_TRIGGERS

    try:
        normalized_triggers = push_notifications.normalize_push_triggers(trigger_input)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

    sub = existing.scalar_one_or_none()
    if sub is None:
        ua = body.user_agent or request.headers.get("user-agent", "")[:256]
        sub = PushSubscription(
            endpoint=body.endpoint,
            keys=body.keys,
            user_agent=ua,
            triggers=normalized_triggers,
            is_active=True,
        )
        db.add(sub)
    else:
        sub.keys = body.keys
        sub.triggers = normalized_triggers
        sub.is_active = True

    await db.commit()
    await db.refresh(sub)
    return sub


@router.delete(
    "/subscribe",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Unregister a Web Push subscription",
)
async def unsubscribe(
    body: PushSubscriptionDelete,
    db: AsyncSession = Depends(get_db),
) -> None:
    """Deactivate the Web Push subscription matching the given endpoint."""
    result = await db.execute(
        select(PushSubscription).where(PushSubscription.endpoint == body.endpoint)
    )
    sub = result.scalar_one_or_none()
    if sub is not None:
        sub.is_active = False
        await db.commit()


@router.get(
    "/subscriptions",
    response_model=list[PushSubscriptionRead],
    summary="List all active push subscriptions",
)
async def list_subscriptions(
    db: AsyncSession = Depends(get_db),
) -> list[PushSubscription]:
    """List all currently active Web Push subscriptions."""
    result = await db.execute(
        select(PushSubscription).where(PushSubscription.is_active.is_(True))
    )
    return list(result.scalars().all())


@router.patch(
    "/subscriptions/{sub_id}",
    response_model=PushSubscriptionRead,
    summary="Update triggers for a subscription",
)
async def update_subscription(
    sub_id: int,
    body: PushSubscriptionPatch,
    db: AsyncSession = Depends(get_db),
) -> PushSubscription:
    """Update a push subscription's triggers (directly or via preset) and active state."""
    sub = await db.get(PushSubscription, sub_id)
    if sub is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Subscription not found.")
    if body.preset_id is not None:
        try:
            sub.triggers = _preset_triggers_for_push(preset_id=body.preset_id)
        except ValueError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    if body.triggers is not None:
        try:
            sub.triggers = push_notifications.normalize_push_triggers(body.triggers)
        except ValueError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    if body.is_active is not None:
        sub.is_active = body.is_active
    await db.commit()
    await db.refresh(sub)
    return sub


@router.get(
    "/channels",
    response_model=list[NotificationChannelRead],
    summary="List configured outbound notification channels",
)
async def list_channels(db: AsyncSession = Depends(get_db)) -> list[NotificationChannelRead]:
    """List all configured outbound notification channels with masked target URLs."""
    rows = (
        await db.execute(
            select(NotificationChannel).order_by(desc(NotificationChannel.id))
        )
    ).scalars().all()
    return [_to_channel_read(row) for row in rows]


@router.post(
    "/channels",
    status_code=status.HTTP_201_CREATED,
    response_model=NotificationChannelRead,
    summary="Create an outbound notification channel",
    dependencies=[Depends(block_in_demo)],
)
async def create_channel(
    body: NotificationChannelCreate,
    db: AsyncSession = Depends(get_db),
) -> NotificationChannelRead:
    """Create a new outbound notification channel from the given target URL and triggers."""
    if not body.name.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Channel name cannot be empty.")

    try:
        channel_type = channel_service.normalize_channel_type(body.channel_type)
        target_url = await asyncio.to_thread(channel_service.validate_target_url, body.target_url)
        trigger_input = body.triggers
        if body.preset_id is not None and trigger_input is None:
            trigger_input = _preset_triggers_for_channels(preset_id=body.preset_id)
        if trigger_input is None:
            trigger_input = channel_service.DEFAULT_NOTIFICATION_CHANNEL_TRIGGERS
        triggers = channel_service.normalize_channel_triggers(trigger_input)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

    channel = NotificationChannel(
        name=body.name.strip(),
        channel_type=channel_type,
        target_encrypted=channel_service.encrypt_channel_target(target_url),
        triggers=triggers,
        is_active=body.is_active,
    )
    db.add(channel)
    await db.commit()
    await db.refresh(channel)
    return _to_channel_read(channel)


@router.patch(
    "/channels/{channel_id}",
    response_model=NotificationChannelRead,
    summary="Update an outbound notification channel",
    dependencies=[Depends(block_in_demo)],
)
async def update_channel(
    channel_id: int,
    body: NotificationChannelPatch,
    db: AsyncSession = Depends(get_db),
) -> NotificationChannelRead:
    """Update one or more fields of an existing outbound notification channel."""
    channel = await db.get(NotificationChannel, channel_id)
    if channel is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Notification channel not found.")

    if body.name is not None:
        if not body.name.strip():
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Channel name cannot be empty.")
        channel.name = body.name.strip()
    if body.channel_type is not None:
        try:
            channel.channel_type = channel_service.normalize_channel_type(body.channel_type)
        except ValueError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    if body.target_url is not None:
        try:
            target_url = await asyncio.to_thread(channel_service.validate_target_url, body.target_url)
        except ValueError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
        channel.target_encrypted = channel_service.encrypt_channel_target(target_url)
    if body.preset_id is not None:
        try:
            channel.triggers = _preset_triggers_for_channels(preset_id=body.preset_id)
        except ValueError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    if body.triggers is not None:
        try:
            channel.triggers = channel_service.normalize_channel_triggers(body.triggers)
        except ValueError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    if body.is_active is not None:
        channel.is_active = body.is_active

    await db.commit()
    await db.refresh(channel)
    return _to_channel_read(channel)


@router.post(
    "/channels/{channel_id}/apply-preset",
    response_model=NotificationChannelRead,
    summary="Apply a trigger preset to a notification channel",
)
async def apply_channel_preset(
    channel_id: int,
    body: NotificationPresetApply,
    db: AsyncSession = Depends(get_db),
) -> NotificationChannelRead:
    """Replace a notification channel's triggers with those of the given preset."""
    channel = await db.get(NotificationChannel, channel_id)
    if channel is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Notification channel not found.")

    try:
        channel.triggers = _preset_triggers_for_channels(preset_id=body.preset_id)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

    await db.commit()
    await db.refresh(channel)
    return _to_channel_read(channel)


@router.delete(
    "/channels/{channel_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete an outbound notification channel",
)
async def delete_channel(
    channel_id: int,
    db: AsyncSession = Depends(get_db),
) -> None:
    """Permanently delete an outbound notification channel."""
    channel = await db.get(NotificationChannel, channel_id)
    if channel is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Notification channel not found.")
    await db.delete(channel)
    await db.commit()


@router.post(
    "/channels/{channel_id}/test",
    response_model=dict[str, object],
    summary="Send a test notification to one channel",
    dependencies=[Depends(block_in_demo)],
)
async def test_channel(
    channel_id: int,
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Send a test notification to one channel and record any delivery error."""
    channel = await db.get(NotificationChannel, channel_id)
    if channel is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Notification channel not found.")

    try:
        await channel_service.send_test_notification(channel)
        channel.last_error = None
        await db.commit()
        return {"status": "sent", "channel_id": channel_id}
    except Exception as exc:  # noqa: BLE001
        # Redacted like the reply below (#1616): the settings screen shows it.
        channel.last_error = redact_sensitive_text(str(exc), max_length=1000)
        await db.commit()
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            f"Test notification failed: {redact_sensitive_text(str(exc), max_length=200)}",
        ) from exc


@router.post(
    "/push/test",
    response_model=dict[str, object],
    summary="Send a test web push notification to all active subscriptions",
    description=(
        "Sends a test push notification to every registered and active browser subscription. "
        "Useful for verifying that the VAPID configuration and browser permissions are correct. "
        "Returns the number of subscriptions that received the notification."
    ),
    dependencies=[Depends(block_in_demo)],
)
async def test_push_notification(
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Send a test web push notification to every active subscription and report counts."""
    settings = get_settings()
    if not settings.PUSH_NOTIFICATIONS_ENABLED:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Push notifications are not enabled. Set PUSH_NOTIFICATIONS_ENABLED=true and configure VAPID keys.",
        )

    sent, total = await push_notifications.send_push(
        db,
        trigger="test",
        title="Balance — test notification",
        body="Push notifications are working correctly.",
        url="/",
    )

    return {"status": "ok", "sent": sent, "total": total}
