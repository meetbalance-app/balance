"""Web Push notification service (X8).

Sends push notifications via VAPID/Web Push to all active subscriptions
that have the relevant trigger enabled.

Trigger types:
  budget          — spending category ≥ 90% of monthly budget
  sync_error      — last sync ended with errors or token expired
  token_expiry    — Enable Banking session expires within 3 days
  large_debit     — single debit ≥ configurable threshold (default 500 of the base currency)
  daily_alerts    — daily digest of active dashboard alerts
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import env_file_path, get_settings
from app.core.currency_sign import sign_of
from app.core.money import Money
from app.models.push_subscription import PushSubscription
from app.schemas.money import money_text
from app.services.outbound_destination import RefusedDestination, check_destination, host_listed

if TYPE_CHECKING:
        from app.schemas.dashboard import Alert

logger = logging.getLogger(__name__)

TRIGGER_BUDGET = "budget"
TRIGGER_SYNC_ERROR = "sync_error"
TRIGGER_TOKEN_EXPIRY = "token_expiry"  # noqa: S105 — trigger-type identifier, not a secret
TRIGGER_LARGE_DEBIT = "large_debit"
TRIGGER_DAILY_ALERTS = "daily_alerts"
TRIGGER_MONTHLY_REPORT = "monthly_report"
TRIGGER_UPCOMING_BILL = "upcoming_bill"
TRIGGER_BANK_DISCONNECT = "bank_disconnect"

ALLOWED_PUSH_TRIGGERS: tuple[str, ...] = (
    TRIGGER_LARGE_DEBIT,
    TRIGGER_BUDGET,
    TRIGGER_UPCOMING_BILL,
    TRIGGER_BANK_DISCONNECT,
    TRIGGER_TOKEN_EXPIRY,
    TRIGGER_SYNC_ERROR,
    TRIGGER_DAILY_ALERTS,
    TRIGGER_MONTHLY_REPORT,
)
DEFAULT_PUSH_TRIGGERS = ",".join(ALLOWED_PUSH_TRIGGERS)


def normalize_push_triggers(triggers: str) -> str:
    parts = [part.strip() for part in triggers.split(",") if part.strip()]
    if not parts:
        raise ValueError("At least one push trigger is required.")

    seen: set[str] = set()
    normalized: list[str] = []
    for part in parts:
        if part not in ALLOWED_PUSH_TRIGGERS:
            raise ValueError(f"Unsupported push trigger '{part}'.")
        if part in seen:
            continue
        seen.add(part)
        normalized.append(part)
    return ",".join(normalized)


def _get_vapid_claims() -> dict[str, str]:
    settings = get_settings()
    return {
        "sub": settings.VAPID_SUBJECT,
    }


def auto_generate_vapid_keys() -> None:
    """Generate a new VAPID key pair and persist it to the .env file.

    Called at startup when PUSH_NOTIFICATIONS_ENABLED is True but no VAPID keys
    are configured.  Uses py_vapid (bundled with pywebpush) to generate an EC P-256
    key pair, then writes VAPID_PRIVATE_PEM_B64, VAPID_PUBLIC_PEM_B64, and
    VAPID_APPLICATION_SERVER_KEY to the project .env so the values survive restarts.
    """
    from py_vapid import Vapid

    vapid = Vapid()
    vapid.generate_keys()

    priv_pem: bytes = vapid.private_pem()
    pub_pem: bytes = vapid.public_pem()

    priv_b64 = base64.b64encode(priv_pem).decode()
    pub_b64 = base64.b64encode(pub_pem).decode()
    app_server_key = vapid.public_key.public_bytes(
        encoding=__import__("cryptography.hazmat.primitives.serialization", fromlist=["Encoding", "PublicFormat"]).Encoding.X962,
        format=__import__("cryptography.hazmat.primitives.serialization", fromlist=["Encoding", "PublicFormat"]).PublicFormat.UncompressedPoint,
    )
    app_server_key_b64 = base64.urlsafe_b64encode(app_server_key).rstrip(b"=").decode()

    env_path = env_file_path()
    if not env_path.exists():
        env_path.touch(mode=0o600)

    content = env_path.read_text(encoding="utf-8")
    updates = {
        "VAPID_PRIVATE_PEM_B64": priv_b64,
        "VAPID_PUBLIC_PEM_B64": pub_b64,
        "VAPID_APPLICATION_SERVER_KEY": app_server_key_b64,
    }
    for key, value in updates.items():
        import re as _re
        if _re.search(rf"^{key}\s*=", content, _re.MULTILINE):
            content = _re.sub(rf"^{key}\s*=.*$", f"{key}={value}", content, flags=_re.MULTILINE)
        else:
            content += f"\n{key}={value}\n"

    env_path.write_text(content, encoding="utf-8")
    env_path.chmod(0o600)



def _load_vapid() -> tuple[object, str] | None:
    """Return (Vapid instance, public_key_b64) or None if not configured."""
    settings = get_settings()
    if not settings.VAPID_PRIVATE_PEM_B64 or not settings.PUSH_NOTIFICATIONS_ENABLED:
        return None
    try:
        from py_vapid import Vapid

        priv_pem = base64.b64decode(settings.VAPID_PRIVATE_PEM_B64).decode()
        vapid = Vapid.from_pem(priv_pem.encode())
        return vapid, settings.VAPID_APPLICATION_SERVER_KEY
    except Exception as exc:
        logger.warning("Failed to load VAPID keys: %s", exc)
        return None


# The browsers' push services a Balance Cloud tenant posts to (cloud #849), and nothing else: its
# network reaches only the hosts an egress allow-list names, and this list is that list's push part.
# FCM (Chrome and most Chromium browsers), Mozilla autopush, Apple web push, Windows WNS (Edge).
# `*.` is one label below the domain, and only where the vendor names a set of hosts: Apple asks
# that `*.push.apple.com` be allowed, and WNS answers from a regional host of notify.windows.com.
CLOUD_PUSH_SERVICE_HOSTS = (
    "fcm.googleapis.com",
    "updates.push.services.mozilla.com",
    "*.push.apple.com",
    "*.notify.windows.com",
)
CLOUD_PUSH_REFUSED = (
    "Balance Cloud sends web push only to the browsers' own push services (Google, Mozilla, Apple "
    "and Microsoft), and this subscription names another address."
)


def is_cloud_push_service(host: str) -> bool:
    """Whether ``host`` is one of `CLOUD_PUSH_SERVICE_HOSTS` (a `*.` entry: exactly one label more)."""
    return host_listed(host, CLOUD_PUSH_SERVICE_HOSTS)


def check_endpoint(endpoint: str) -> None:
    """`check_destination` for the address requests, which pywebpush posts with, sends to (#2165);
    on a cloud tenant its host must also be one of `CLOUD_PUSH_SERVICE_HOSTS` (#849)."""
    import requests  # it ends a host at a '\' that urlsplit reads past

    try:
        url = requests.Request("POST", endpoint).prepare().url or ""
    except requests.RequestException:  # its message is the endpoint, token and all
        raise RefusedDestination(
            "The endpoint is no address the push client can read, which is not allowed as a destination."
        ) from None
    if get_settings().BALANCE_DEPLOYMENT == "cloud" and not is_cloud_push_service(urlsplit(url).hostname or ""):
        raise RefusedDestination(CLOUD_PUSH_REFUSED)
    check_destination(url)


def _post_push(endpoint: str, keys: dict, payload: str, vapid: object) -> None:
    import requests
    from pywebpush import webpush

    from app.services.outbound_destination import connections_judged

    with requests.Session() as session, connections_judged():
        # No redirect (#1993): the first 3xx raises; its address was never judged; each connect is (#2221).
        session.max_redirects = 0
        webpush(
            subscription_info={"endpoint": endpoint, "keys": keys},
            data=payload,
            vapid_private_key=vapid,
            vapid_claims=_get_vapid_claims(),
            requests_session=session,
            timeout=10,  # seconds (#1983): the default, None, waits for ever
        )


async def send_push(
    db: AsyncSession,
    trigger: str,
    title: str,
    body: str,
    url: str = "/",
) -> tuple[int, int]:
    """Send a push notification to all active subscriptions with this trigger.

    Returns (sent, total) where total is the number of active subscriptions
    that matched the trigger (before delivery attempts).
    """
    vapid_tuple = _load_vapid()
    if vapid_tuple is None:
        return 0, 0

    vapid, _pub_key = vapid_tuple

    result = await db.execute(
        select(PushSubscription).where(PushSubscription.is_active.is_(True))
    )
    subscriptions = result.scalars().all()

    sent = 0
    total = 0
    failed_ids: list[int] = []

    payload = json.dumps({"title": title, "body": body, "url": url, "trigger": trigger})

    for sub in subscriptions:
        enabled_triggers = [t.strip() for t in sub.triggers.split(",") if t.strip()]
        # "test" bypasses the per-subscription filter: every active subscription receives it.
        if trigger != "test" and trigger not in enabled_triggers:
            continue

        total += 1
        try:
            # Judged before every send (#1779), kept active; the endpoint holds its token, never logged.
            await asyncio.to_thread(check_endpoint, sub.endpoint)
        except ValueError as exc:
            logger.warning("Push to subscription %d not sent: %s", sub.id, exc)
            continue
        try:
            await asyncio.to_thread(_post_push, sub.endpoint, sub.keys, payload, vapid)
            sent += 1
        except Exception as exc:  # WebPushException or network error
            # The kind and the push service's own status only (#2021): a network error's text is the
            # endpoint, token and all. 410/404 → gone; 403 → VAPID key mismatch (permanent).
            status_code = getattr(getattr(exc, "response", None), "status_code", None)
            logger.warning(
                "Push to subscription %d failed: %s, status %s", sub.id, type(exc).__name__, status_code
            )
            if status_code in (403, 404, 410):
                failed_ids.append(sub.id)

    if failed_ids:
        for sub_id in failed_ids:
            sub_obj = await db.get(PushSubscription, sub_id)
            if sub_obj:
                sub_obj.is_active = False
        await db.commit()

    if sent:
        logger.info("Sent push notification '%s' to %d subscription(s)", trigger, sent)

    return sent, total


def amount_text(amount: Money) -> str:
    """`amount` as a notification writes it (#1850): "-$12.50", "€1234.00", "JPY 500"."""
    minus = "-" if amount.amount < 0 else ""
    return f"{minus}{sign_of(amount.currency)}{money_text(Money(abs(amount.amount), amount.currency))}"


def upcoming_bill_body(bill: Alert) -> str:
    """The text of an `upcoming_bill` notification: the estimate in the base, or "?" without one."""
    estimate = amount_text(bill.amount) if isinstance(bill.amount, Money) else "?"
    return f"{bill.label}: ~{estimate} expected {bill.deadline}"


def alert_detail(alert: Alert) -> str | None:
    """What the mail, the channels and the push say after an alert's label (#2156), or None."""
    if alert.message:
        return alert.message
    if not isinstance(alert.limit, Money):
        return None
    limit = amount_text(alert.limit)
    if alert.kind == "budget_pace" and alert.amount is None and alert.pct is not None:
        return f"On pace for at least {alert.pct:.0f}% of {limit}: a planned payment has no exchange rate."
    if not isinstance(alert.amount, Money):
        return None
    amount = amount_text(alert.amount)
    pct = f" ({alert.pct:.0f}%)" if alert.pct is not None else ""
    if alert.kind == "budget_overrun":
        return f"Spent {amount} of {limit}{pct}."
    if alert.kind == "budget_pace":
        return f"Projected {amount} of {limit} this month{pct}."
    if alert.kind == "subscription_anomaly":
        return f"Charged {amount} against a usual {limit}."
    if alert.kind == "low_balance":
        return f"Balance {amount} below threshold {limit}."
    return None


def _build_daily_alert_payload(alerts: list[Alert]) -> tuple[str, str]:
    critical = [alert for alert in alerts if alert.severity == "critical"]
    warnings = [alert for alert in alerts if alert.severity == "warning"]

    if critical:
        title = f"Balance alerts: {len(critical)} critical, {len(warnings)} warning"
    else:
        title = f"Balance alerts: {len(warnings)} warning"

    lines: list[str] = []
    for alert in alerts[:3]:
        detail = alert_detail(alert)
        lines.append(f"{alert.label}: {detail}" if detail else alert.label)
    if len(alerts) > 3:
        lines.append(f"+{len(alerts) - 3} more")

    body = " | ".join(lines) if lines else "Open the dashboard for details"
    return title, body


async def notify_sync_error(db: AsyncSession, detail: str) -> None:
    await send_push(
        db,
        TRIGGER_SYNC_ERROR,
        title="Sync failed",
        body=detail,
        url="/settings",
    )


async def notify_token_expiry(db: AsyncSession, bank_name: str, days_left: int) -> None:
    await send_push(
        db,
        TRIGGER_TOKEN_EXPIRY,
        title="Bank connection expiring soon",
        body=f"{bank_name} — {days_left} day{'s' if days_left != 1 else ''} remaining",
        url="/settings",
    )


async def notify_daily_alert_digest(db: AsyncSession, alerts: list[Alert]) -> None:
    if not alerts:
        return
    title, body = _build_daily_alert_payload(alerts)
    await send_push(
        db,
        TRIGGER_DAILY_ALERTS,
        title=title,
        body=body,
        url="/",
    )
