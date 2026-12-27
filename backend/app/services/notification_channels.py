from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.redaction import redact_sensitive_text
from app.core.security import NOTIFICATION_CHANNEL_HKDF_INFO, derive_fernet
from app.models.notification_channel import NotificationChannel
from app.schemas.dashboard import Alert
from app.services.outbound_destination import (
    RefusedDestination,
    check_apprise_target,
    check_destination,
    connections_judged,
)
from app.services.push_notifications import alert_detail

logger = logging.getLogger(__name__)

TRIGGER_BUDGET = "budget"
TRIGGER_SYNC_ERROR = "sync_error"
TRIGGER_TOKEN_EXPIRY = "token_expiry"  # noqa: S105 — trigger-type identifier, not a secret
TRIGGER_LARGE_DEBIT = "large_debit"
TRIGGER_DAILY_ALERTS = "daily_alerts"
TRIGGER_MONTHLY_REPORT = "monthly_report"
TRIGGER_UPCOMING_BILL = "upcoming_bill"
TRIGGER_BANK_DISCONNECT = "bank_disconnect"
TRIGGER_COPILOT_DIGEST = "copilot_digest"

CHANNEL_TYPE_APPRISE = "apprise"
CHANNEL_TYPE_CUSTOM = "custom"
CHANNEL_TYPE_DISCORD = "discord"
CHANNEL_TYPE_TELEGRAM = "telegram"
CHANNEL_TYPE_SLACK = "slack"
CHANNEL_TYPE_GOTIFY = "gotify"
CHANNEL_TYPE_EMAIL = "email"
CHANNEL_TYPE_PUSHOVER = "pushover"

ALLOWED_NOTIFICATION_CHANNEL_TYPES: tuple[str, ...] = (
    CHANNEL_TYPE_APPRISE,
    CHANNEL_TYPE_CUSTOM,
    CHANNEL_TYPE_DISCORD,
    CHANNEL_TYPE_TELEGRAM,
    CHANNEL_TYPE_SLACK,
    CHANNEL_TYPE_GOTIFY,
    CHANNEL_TYPE_EMAIL,
    CHANNEL_TYPE_PUSHOVER,
)
DEFAULT_NOTIFICATION_CHANNEL_TYPE = CHANNEL_TYPE_APPRISE

ALLOWED_NOTIFICATION_TRIGGERS: tuple[str, ...] = (
    TRIGGER_BUDGET,
    TRIGGER_SYNC_ERROR,
    TRIGGER_TOKEN_EXPIRY,
    TRIGGER_LARGE_DEBIT,
    TRIGGER_DAILY_ALERTS,
    TRIGGER_MONTHLY_REPORT,
    TRIGGER_UPCOMING_BILL,
    TRIGGER_BANK_DISCONNECT,
    TRIGGER_COPILOT_DIGEST,
)
DEFAULT_NOTIFICATION_CHANNEL_TRIGGERS = (
    f"{TRIGGER_SYNC_ERROR},{TRIGGER_TOKEN_EXPIRY},{TRIGGER_DAILY_ALERTS}"
)


@dataclass(frozen=True, slots=True)
class NotificationPreset:
    id: str
    name: str
    description: str
    triggers: str


_NOTIFICATION_PRESETS: tuple[NotificationPreset, ...] = (
    NotificationPreset(
        id="ops_guardrail",
        name="Ops Guardrail",
        description="Critical operational health: sync failures, token expiry, and daily digest.",
        triggers=f"{TRIGGER_SYNC_ERROR},{TRIGGER_TOKEN_EXPIRY},{TRIGGER_DAILY_ALERTS}",
    ),
    NotificationPreset(
        id="risk_watch",
        name="Risk Watch",
        description="Budget pressure and unusual debits, plus daily digest.",
        triggers=f"{TRIGGER_BUDGET},{TRIGGER_LARGE_DEBIT},{TRIGGER_DAILY_ALERTS}",
    ),
    NotificationPreset(
        id="reports_only",
        name="Reports Only",
        description="Only monthly report delivery events.",
        triggers=TRIGGER_MONTHLY_REPORT,
    ),
    NotificationPreset(
        id="copilot_digest",
        name="Copilot Digest",
        description="A proactive weekly 'what changed / what to watch' recap from the copilot.",
        triggers=TRIGGER_COPILOT_DIGEST,
    ),
    NotificationPreset(
        id="all_events",
        name="All Events",
        description="Every available notification trigger.",
        triggers=",".join(ALLOWED_NOTIFICATION_TRIGGERS),
    ),
)


def _channel_fernet() -> Fernet:
    return derive_fernet(get_settings().SECRET_KEY, NOTIFICATION_CHANNEL_HKDF_INFO)


def validate_target_url(target_url: str) -> str:
    """The cleaned target, or ``ValueError`` when the destination rule refuses it (#1768, #1779,
    #2141). It resolves, so an async caller uses a thread."""
    cleaned = target_url.strip()
    parsed = urlparse(cleaned)
    if not parsed.scheme:
        raise ValueError("Target URL must include a scheme, e.g. discord:// or telegram://")
    check_apprise_target(cleaned)
    _refuse_ntfy(cleaned)  # after the judge: parsing a URL may load what the judge refuses (vapid)
    _refuse_off_the_cloud_presets(cleaned)
    return cleaned


# The Apprise services a Balance Cloud tenant may send to (cloud #849): its network reaches only the
# hosts an egress allow-list names, so only services whose plugin posts to its vendor's own fixed
# hosts. The plugin's protocol: (the name shown, the hosts it posts to, for the cloud allow-list).
# Adding one is one line here and its hosts there. A self-hosted box keeps every Apprise service.
CLOUD_APPRISE_PRESETS: dict[str, tuple[str, tuple[str, ...]]] = {
    "discord": ("Discord", ("discord.com",)),
    "tgram": ("Telegram", ("api.telegram.org",)),
    "slack": ("Slack", ("hooks.slack.com", "hooks.slack-gov.com", "slack.com")),
    "pover": ("Pushover", ("api.pushover.net",)),
}
CLOUD_PRESET_ONLY = (
    "Balance Cloud sends notifications to "
    + ", ".join(name for name, _ in CLOUD_APPRISE_PRESETS.values())
    + " only. Use one of those services' addresses, or delete this channel."
)


def _refuse_off_the_cloud_presets(target_url: str) -> None:
    """On a cloud tenant, a target whose Apprise plugin is not one of `CLOUD_APPRISE_PRESETS` is
    refused (the plugin it parses to, as for ntfy, so a pasted web address of a preset counts)."""
    if get_settings().BALANCE_DEPLOYMENT != "cloud":
        return
    import apprise

    plugin = apprise.Apprise.instantiate(target_url)
    protocol = getattr(plugin, "secure_protocol", None) if plugin is not None else None
    protocols = protocol if isinstance(protocol, tuple | list) else (protocol,)
    if not any(name in CLOUD_APPRISE_PRESETS for name in protocols):
        raise ValueError(CLOUD_PRESET_ONLY)


NTFY_REMOVED = "ntfy is no longer supported. Delete this channel and add one of another kind."


def _refuse_ntfy(target_url: str) -> None:
    """ntfy was removed; Apprise would still send to an ntfy address, its own scheme or a pasted
    web address of the public ntfy server, so the plugin it parses to is what is refused, not a scheme."""
    import apprise
    from apprise.plugins.ntfy import NotifyNtfy

    if isinstance(apprise.Apprise.instantiate(target_url), NotifyNtfy):
        raise ValueError(NTFY_REMOVED)


def normalize_channel_triggers(triggers: str) -> str:
    parts = [part.strip() for part in triggers.split(",") if part.strip()]
    if not parts:
        raise ValueError("At least one trigger is required.")

    seen: set[str] = set()
    normalized: list[str] = []
    for part in parts:
        if part not in ALLOWED_NOTIFICATION_TRIGGERS:
            raise ValueError(f"Unsupported trigger '{part}'.")
        if part in seen:
            continue
        seen.add(part)
        normalized.append(part)

    return ",".join(normalized)


def normalize_channel_type(channel_type: str | None) -> str:
    if channel_type is None:
        return DEFAULT_NOTIFICATION_CHANNEL_TYPE

    cleaned = channel_type.strip().lower()
    if not cleaned:
        return DEFAULT_NOTIFICATION_CHANNEL_TYPE
    if cleaned not in ALLOWED_NOTIFICATION_CHANNEL_TYPES:
        raise ValueError(f"Unsupported channel type '{cleaned}'.")
    return cleaned


def split_channel_triggers(triggers: str) -> set[str]:
    return {part.strip() for part in triggers.split(",") if part.strip()}


def list_notification_presets() -> list[NotificationPreset]:
    return list(_NOTIFICATION_PRESETS)


def get_notification_preset(preset_id: str) -> NotificationPreset:
    cleaned = preset_id.strip().lower()
    for preset in _NOTIFICATION_PRESETS:
        if preset.id == cleaned:
            return preset
    raise ValueError(f"Unknown preset '{preset_id}'.")


def encrypt_channel_target(target_url: str) -> str:
    return _channel_fernet().encrypt(target_url.encode("utf-8")).decode("utf-8")


def decrypt_channel_target(ciphertext: str) -> str:
    try:
        return _channel_fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("Notification target could not be decrypted.") from exc


# Schemes whose host is a server the reader runs; in any other the host may be a token (#2066).
_SCHEMES_SHOWING_HOST = frozenset({
    "gotify", "gotifys", "mailto", "mailtos", "json", "jsons", "xml", "xmls",
    "form", "forms", "apprise", "apprises",
})


def mask_target_url(target_url: str) -> str:
    parsed = urlparse(target_url)
    scheme = parsed.scheme or "target"
    host = parsed.hostname if scheme in _SCHEMES_SHOWING_HOST else None
    return f"{scheme}://{host or '***'}"


def _render_body(body: str, url: str | None) -> str:
    msg = body.strip()
    if url:
        msg = f"{msg}\n\nPath: {url}"
    return msg


def _judging_the_token_address(
    oauth: Any, refused: list[RefusedDestination]
) -> Callable[[str], bool]:
    """fcm's key file names where its signed token request goes (`token_uri`): judged once loaded."""
    import requests  # Apprise's client, which ends a host at a '\' that urlsplit reads past

    load = oauth.load

    def judged(path: str) -> bool:
        if not load(path):
            return False
        try:
            uri = str(oauth.content.get("token_uri", oauth.default_token_uri))
            check_destination(requests.Request("POST", uri).prepare().url or "")
        except RefusedDestination as exc:
            refused.append(exc)
        except requests.RequestException:
            pass  # requests' InvalidURL: it cannot send to the address either
        else:
            return True
        oauth.content = None
        return False

    return judged


def _judging_each_request(
    fetch: Callable[..., Any], refused: list[RefusedDestination]
) -> Callable[..., Any]:
    """Bluesky's requests go where a DID document says (`serviceEndpoint`): each judged first."""
    import requests

    def judged(url: str, *args: Any, **kwargs: Any) -> Any:
        try:
            check_destination(requests.Request("GET", url).prepare().url or "")
        except RefusedDestination as exc:
            refused.append(exc)
        except requests.RequestException:
            pass  # requests cannot send to it either
        else:
            return fetch(url, *args, **kwargs)
        return False, {}

    return judged


def _send_to_apprise_url(
    target_url: str,
    *,
    title: str,
    body: str,
    url: str | None = None,
) -> bool:
    import apprise
    from apprise.plugins.bluesky import NotifyBlueSky
    from apprise.plugins.matrix import NotifyMatrix

    # Judged again before every send (#1779); a refusal is the channel's `last_error`.
    check_apprise_target(target_url)
    # A channel saved before ntfy was removed fails here, as its `last_error`, and sends nothing.
    _refuse_ntfy(target_url)
    _refuse_off_the_cloud_presets(target_url)  # likewise one saved before the cloud presets (#849)
    # No redirect (#1993), a file a plugin downloads included (the asset's default); `redirect=yes` loses.
    app = apprise.Apprise(asset=apprise.AppriseAsset(http_redirects=False))
    if not app.add(target_url):
        raise ValueError("Could not parse Apprise target URL.")
    if len(app) != 1:
        raise ValueError("The target holds more than one Apprise URL, which is not allowed.")
    # Each connect judged on its address (#2221); one plugin is sent in this thread, not a pool.
    with connections_judged() as refused:
        for server in app:
            server.redirects = False
            oauth = getattr(server, "oauth", None)  # fcm's, which took the plugin's switch when made
            if oauth is not None:
                oauth.redirects = False
                oauth.load = _judging_the_token_address(oauth, refused)
            if isinstance(server, NotifyMatrix):
                server.discovery = False  # else it goes where a `.well-known` file says, unjudged (#2188)
            if isinstance(server, NotifyBlueSky):
                server._fetch = _judging_each_request(server._fetch, refused)  # type: ignore[method-assign]  # this one instance's, as oauth.load
        # Plain text, partly from data: declared as text, Apprise escapes it for an HTML channel (email).
        ok = app.notify(
            title=title,
            body=_render_body(body, url),
            body_format=apprise.NotifyFormat.TEXT,
        )
    if refused:
        raise refused[0]
    if not ok:
        raise RuntimeError("Apprise did not deliver any notification.")
    return True


async def send_test_notification(channel: NotificationChannel) -> None:
    target_url = decrypt_channel_target(channel.target_encrypted)
    await asyncio.to_thread(
        _send_to_apprise_url,
        target_url,
        title="Balance test notification",
        body="This is a test notification from Balance.",
        url="/settings#notifications",
    )


async def dispatch_apprise_notification(
    db: AsyncSession,
    *,
    trigger: str,
    title: str,
    body: str,
    url: str | None = None,
) -> int:
    if trigger not in ALLOWED_NOTIFICATION_TRIGGERS:
        raise ValueError(f"Unsupported trigger '{trigger}'.")

    # EACH CHANNEL ANSWERS FOR ITSELF (#1628): what a channel lists is what it gets; push filters in send_push.
    rows = (
        await db.execute(
            select(NotificationChannel).where(
                NotificationChannel.is_active.is_(True),
            )
        )
    ).scalars().all()

    sent = 0
    dirty = False
    for channel in rows:
        if trigger not in split_channel_triggers(channel.triggers):
            continue
        try:
            target_url = decrypt_channel_target(channel.target_encrypted)
            await asyncio.to_thread(
                _send_to_apprise_url,
                target_url,
                title=title,
                body=body,
                url=url,
            )
            sent += 1
            if channel.last_error:
                channel.last_error = None
                dirty = True
        except Exception as exc:  # noqa: BLE001
            # Redacted before it is stored (#1616): the settings screen shows it.
            channel.last_error = redact_sensitive_text(str(exc), max_length=1000)
            dirty = True
            logger.warning(
                "Failed to dispatch notification via channel %s (%s): %s",
                channel.id,
                channel.name,
                exc,
            )

    if dirty:
        await db.commit()
    return sent


def build_alert_digest(alerts: list[Alert]) -> tuple[str, str]:
    critical = [alert for alert in alerts if alert.severity == "critical"]
    warnings = [alert for alert in alerts if alert.severity == "warning"]

    if critical:
        title = f"Balance alerts: {len(critical)} critical, {len(warnings)} warning"
    else:
        title = f"Balance alerts: {len(warnings)} warning"

    lines: list[str] = []
    for alert in alerts:
        sev = "CRITICAL" if alert.severity == "critical" else "WARNING"
        detail = alert_detail(alert) or "No details"
        lines.append(f"[{sev}] {alert.label}: {detail}")

    if not lines:
        lines.append("No active alerts.")

    return title, "\n".join(lines)


async def dispatch_daily_alert_digest(db: AsyncSession, alerts: list[Alert]) -> int:
    if not alerts:
        return 0

    title, body = build_alert_digest(alerts)
    return await dispatch_apprise_notification(
        db,
        trigger=TRIGGER_DAILY_ALERTS,
        title=title,
        body=body,
        url="/",
    )
