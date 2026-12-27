"""Email alert notifications (L5).

Sends an email summary of critical/warning alerts when SMTP is configured.
Called by the daily job: silent when SMTP is not configured, raising when a send fails (#2122)."""
from __future__ import annotations

import asyncio
import logging
import smtplib
import ssl
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from html import escape

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.money import Money
from app.core.timezone import today_local
from app.schemas.dashboard import Alert
from app.services import alerts as alerts_service
from app.services import brand_colors as bc
from app.services import hosted_mail_limit, outbound_destination
from app.services.outbound_destination import check_address
from app.services.push_notifications import alert_detail, amount_text
from app.services.sync_service import get_sync_status

logger = logging.getLogger(__name__)

# The screen's words for the sync's keys and a goal's target: a digest has no dictionary (#1973, #2122).
_KEY_WORDS = {
    "alert.label.bankConnection": "Bank connection",
    "alert.label.sync": "Sync",
    "alert.msg.tokenExpired": "The bank connection has expired; link the bank again.",
    "alert.msg.tokenExpiringSoon": "The bank connection expires soon.",
}
_EXPIRING_IN = "alert.msg.tokenExpiringDays:"
_TARGET = "target:"


def _in_words(text: str) -> str:
    if text.startswith(_EXPIRING_IN):
        return f"The bank connection expires in {text.removeprefix(_EXPIRING_IN)} day(s)."
    return _KEY_WORDS.get(text, text)


def _message_in_words(alert: Alert) -> str | None:
    text = alert.message
    if text is None or alert.kind != "goal_risk" or not text.startswith(_TARGET):
        return text and _in_words(text)
    by = text.removeprefix(_TARGET)
    if not isinstance(alert.amount, Money) or not isinstance(alert.limit, Money):
        return f"Behind schedule to reach its target by {by}."
    return (
        f"Behind schedule: {amount_text(alert.amount)} a month against the "
        f"{amount_text(alert.limit)} a month it needs by {by}."
    )


async def collect_active_alerts(db: AsyncSession) -> list[Alert]:
    settings = get_settings()
    found = await alerts_service.detect_alerts(
        db,
        low_balance_threshold=settings.LOW_BALANCE_THRESHOLD,
        sync_status=get_sync_status(),
        reference=today_local(),
    )
    return [
        alert.model_copy(
            update={"label": _in_words(alert.label), "message": _message_in_words(alert)}
        )
        for alert in found
        if alert.severity != "info"
    ]


async def send_alert_email(db: AsyncSession, *, alerts: list[Alert] | None = None) -> None:
    """Send email with current alerts if SMTP is configured and there are alerts."""
    settings = get_settings()
    if not settings.SMTP_HOST or not settings.ALERT_EMAIL_TO or not settings.ALERT_EMAIL_ENABLED:
        return

    rows = alerts if alerts is not None else await collect_active_alerts(db)
    if not rows:
        return

    critical = [a for a in rows if a.severity == "critical"]
    warnings = [a for a in rows if a.severity == "warning"]

    if not critical and not warnings:
        return

    subject = _build_subject(critical, warnings)
    html_body = _build_html(critical, warnings)
    text_body = _build_text(critical, warnings)

    from_addr = settings.SMTP_FROM or settings.SMTP_USER or "balance@localhost"
    to_addr = settings.ALERT_EMAIL_TO

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = from_addr
    msg["To"] = to_addr
    msg.attach(MIMEText(text_body, "plain"))
    msg.attach(MIMEText(html_body, "html"))

    try:
        # The same rule as every destination, before the server is contacted (#1779); the hosting
        # side's own mail server may be a private address (`hosting_side_mail_server`).
        hosting_side = outbound_destination.hosting_side_mail_server() is not None
        await asyncio.to_thread(check_address, settings.SMTP_HOST, settings.SMTP_PORT, hosting_side=hosting_side)
        # Counted against the hosting side's limits, or refused with their sentence (#2334).
        await hosted_mail_limit.reserve(to_addr)
        await asyncio.to_thread(_deliver, settings, from_addr, to_addr, msg.as_string())
        logger.info("Alert email sent to %s (%d critical, %d warnings)", to_addr, len(critical), len(warnings))
    except Exception as exc:
        logger.warning("Failed to send alert email: %s", exc)
        raise


def _deliver(settings: Settings, from_addr: str, to_addr: str, message: str) -> None:
    with (
        outbound_destination.judged_send(hosting_side=outbound_destination.hosting_side_mail_server()),
        smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15) as smtp,
    ):
        smtp.ehlo()
        # A verifying context: the certificate must chain to a trusted authority and name
        # SMTP_HOST, or the handshake fails before the login below sends the password.
        smtp.starttls(context=ssl.create_default_context())
        smtp.ehlo()
        if settings.SMTP_USER and settings.SMTP_PASS:
            smtp.login(settings.SMTP_USER, settings.SMTP_PASS)
        smtp.sendmail(from_addr, [to_addr], message)


def _build_subject(critical: list, warnings: list) -> str:
    if critical:
        return f"[Balance] {len(critical)} critical alert(s) require attention"
    return f"[Balance] {len(warnings)} warning alert(s)"


def _alert_detail(alert: Alert) -> str:
    return alert_detail(alert) or "No details provided."


def _build_text(critical: list[Alert], warnings: list[Alert]) -> str:
    lines = ["Balance Alerts\n" + "=" * 40]
    for a in critical:
        lines.append(f"[CRITICAL] {a.label}: {_alert_detail(a)}")
    for a in warnings:
        lines.append(f"[WARNING]  {a.label}: {_alert_detail(a)}")
    lines.append("\nLog in at your Balance dashboard to review.")
    return "\n".join(lines)


def _build_html(critical: list[Alert], warnings: list[Alert]) -> str:
    # A label and a detail come from data (a category, a counterparty, a bank's message): escaped,
    # so the only tags in the body are the template's own.
    rows = []
    for a in critical:
        rows.append(
            f'<tr><td style="color:{bc.DANGER};font-weight:bold">&#9888; CRITICAL</td>'
            f'<td><strong>{escape(a.label)}</strong><br><span style="color:{bc.TEXT_SECONDARY}">'
            f"{escape(_alert_detail(a))}</span></td></tr>"
        )
    for a in warnings:
        rows.append(
            f'<tr><td style="color:{bc.WARN};font-weight:bold">&#9888; WARNING</td>'
            f'<td><strong>{escape(a.label)}</strong><br><span style="color:{bc.TEXT_SECONDARY}">'
            f"{escape(_alert_detail(a))}</span></td></tr>"
        )
    table = (
        '<table style="border-collapse:collapse;width:100%;font-family:sans-serif;font-size:14px">'
        + "".join(rows)
        + "</table>"
    )
    return f"""
<html><body style="font-family:sans-serif;max-width:600px;margin:0 auto;padding:20px">
<h2 style="color:{bc.BRAND_INK}">Balance — Alert Summary</h2>
{table}
<p style="color:{bc.TEXT_MUTED};font-size:12px;margin-top:24px">
  Log in at your Balance dashboard to review and resolve these alerts.
</p>
</body></html>
"""
