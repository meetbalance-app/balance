from __future__ import annotations

import asyncio
import html
import json
import logging
import smtplib
import ssl
import uuid
from dataclasses import dataclass
from datetime import datetime
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from app.core.config import get_settings
from app.core.timezone import now_utc
from app.services import brand_colors as bc
from app.services import hosted_mail_limit, outbound_destination
from app.services.outbound_destination import check_address

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class ReportMailDelivery:
    provider: str
    mocked: bool


def _smtp_is_configured() -> bool:
    settings = get_settings()
    return bool(settings.SMTP_HOST)


def _build_email_subject(report_name: str, period_label: str | None = None) -> str:
    """`title - period` on one line (#2026), her section 24; without a period, the plain title.

    WHY THE PERIOD BELONGS IN THE SUBJECT. A recurring delivery puts the same report in the same
    inbox every month; the one thing that tells this month's from last month's, before anything is
    opened, is the window it covers. Her form is `titel - periode`."""
    title = " ".join((report_name or "").split()) or "Balance report"
    window = " ".join((period_label or "").split())
    return f"{title} \u00b7 {window}" if window else title


def _escape(value: str | None) -> str:
    """HTML-safe text for the body: everything the mail quotes from data — a report's name, a
    sentence asked of the frontend, the sender's message. Quotes included."""
    return html.escape(value or "")


def _sanitize_subject(value: str | None) -> str | None:
    """A subject is one line, and the newline is the reason this exists.

    The schema already collapses whitespace on the way in (`report_template.py`), and this repeats
    it at the sink: a header assembled from a string with a CR in it is two headers, and the second
    one is whatever the sender wrote. Two checks for one property is deliberate — the schema guards
    the API, this guards every caller of this function.
    """
    if value is None:
        return None
    return " ".join(value.replace("\r", " ").replace("\n", " ").split()) or None


def _build_email_html(
    *,
    report_name: str,
    generated_at: datetime,
    custom_message: str | None,
    attachment_label: str,
    unsubscribe_note: str | None = None,
    heading: str | None = None,
    body_line: str | None = None,
) -> str:
    generated_label = generated_at.strftime("%Y-%m-%d %H:%M UTC")
    # HER ONE LINE (section 24: "één regel met het moment van bijwerken"), in the reader's words —
    # "Je maandelijkse rapport uit Balance. Cijfers bijgewerkt op 1 september 06:12." — when the
    # dispatcher could ask the frontend for it. Without it the stamp stands as it always did: a
    # missing sentence must never hold a delivery back.
    body_block = (
        f'<p style="margin:0;font-size:14px;line-height:1.5;color:{bc.TEXT_PRIMARY};">{_escape(body_line)}</p>'
        if body_line
        else (
            f'<p style="margin:0;font-size:14px;color:{bc.TEXT_PRIMARY};">{attachment_label} is attached to this email.</p>'
            f'<p style="margin:8px 0 0;font-size:12px;color:{bc.TEXT_MUTED};">Generated: {generated_label}</p>'
        )
    )
    # NOT OPTIONAL -- her section 24: "onderaan stop met deze zending. Die laatste regel is niet
    # optioneel: wie op andermans lijst staat, moet er zelf af kunnen." A one-off share carries no
    # list to leave, so it passes none; a recurring delivery always does.
    unsubscribe_block = (
        f'<p style="margin:6px 0 0;font-size:11px;color:{bc.TEXT_MUTED};">{_escape(unsubscribe_note)}</p>'
        if unsubscribe_note
        else ""
    )
    message_block = ""
    if custom_message:
        escaped_message = _escape(custom_message).replace("\n", "<br />")
        message_block = (
            "<div style='margin:14px 0 0;padding:10px 12px;border-radius:10px;"
            f"border:1px solid {bc.BORDER};background:{bc.WHITE};'>"
            f"<p style='margin:0;font-size:12px;color:{bc.TEXT_MUTED};'>Message</p>"
            f"<p style='margin:6px 0 0;font-size:13px;line-height:1.45;color:{bc.TEXT_PRIMARY};'>{escaped_message}</p>"
            "</div>"
        )

    return f"""
<html>
  <body style="margin:0;padding:0;background:{bc.BG_ELEVATED};font-family:Segoe UI,Arial,sans-serif;">
    <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="padding:20px 12px;">
      <tr>
        <td align="center">
          <table role="presentation" width="560" cellspacing="0" cellpadding="0" style="max-width:560px;background:{bc.WHITE};border:1px solid {bc.BORDER};border-radius:14px;overflow:hidden;">
            <tr>
              <td style="padding:18px 20px;background:{bc.TEXT_PRIMARY};color:{bc.BG_BASE};">
                <p style="margin:0;font-size:11px;letter-spacing:.06em;text-transform:uppercase;color:{bc.BORDER_STRONG};">Balance Report</p>
                <h1 style="margin:6px 0 0;font-size:20px;line-height:1.3;">{_escape(heading or report_name)}</h1>
              </td>
            </tr>
            <tr>
              <td style="padding:18px 20px;">
                {body_block}
                {message_block}
              </td>
            </tr>
            <tr>
              <td style="padding:14px 20px;border-top:1px solid {bc.BORDER};background:{bc.BG_BASE};">
                <p style="margin:0;font-size:11px;color:{bc.TEXT_MUTED};">This message was sent by Balance.</p>
                {unsubscribe_block}
              </td>
            </tr>
          </table>
        </td>
      </tr>
    </table>
  </body>
</html>
"""


def _build_email_text(
    *,
    report_name: str,
    generated_at: datetime,
    custom_message: str | None,
    attachment_label: str,
    unsubscribe_note: str | None = None,
    heading: str | None = None,
    body_line: str | None = None,
) -> str:
    lines = [
        "Balance report",
        "",
        f"Report: {heading or report_name}",
        *(
            ["", body_line]
            if body_line
            else [
                f"Generated: {generated_at.strftime('%Y-%m-%d %H:%M UTC')}",
                "",
                f"{attachment_label} is attached.",
            ]
        ),
    ]
    if unsubscribe_note:
        lines.extend(["", unsubscribe_note])
    if custom_message:
        lines.extend(["", "Message:", custom_message])
    return "\n".join(lines)


def _send_via_smtp(
    *,
    recipient_email: str,
    subject: str,
    html_body: str,
    text_body: str,
    attachment_name: str,
    pdf_bytes: bytes,
    mime_subtype: str = "pdf",
) -> ReportMailDelivery:
    settings = get_settings()
    from_addr = settings.SMTP_FROM or settings.SMTP_USER or "balance@localhost"

    message = MIMEMultipart("mixed")
    message["Subject"] = subject
    message["From"] = from_addr
    message["To"] = recipient_email

    alternatives = MIMEMultipart("alternative")
    alternatives.attach(MIMEText(text_body, "plain", "utf-8"))
    alternatives.attach(MIMEText(html_body, "html", "utf-8"))
    message.attach(alternatives)

    attachment = MIMEApplication(pdf_bytes, _subtype=mime_subtype)
    attachment.add_header("Content-Disposition", "attachment", filename=attachment_name)
    message.attach(attachment)

    # The same rule as every destination (#1779), before and at the connect; a refusal fails the send.
    # The hosting side's own mail server may be a private address (`hosting_side_mail_server`).
    hosting_side = outbound_destination.hosting_side_mail_server()
    check_address(settings.SMTP_HOST, settings.SMTP_PORT, hosting_side=hosting_side is not None)
    try:
        with (
            outbound_destination.judged_send(hosting_side=hosting_side),
            smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=20) as smtp,
        ):
            smtp.ehlo()
            # Verifying: the certificate must name SMTP_HOST before the login sends the password.
            smtp.starttls(context=ssl.create_default_context())
            smtp.ehlo()
            if settings.SMTP_USER and settings.SMTP_PASS:
                smtp.login(settings.SMTP_USER, settings.SMTP_PASS)
            smtp.sendmail(from_addr, [recipient_email], message.as_string())
    except (smtplib.SMTPException, OSError) as exc:
        # Log the exception type only (CodeQL py/clear-text-logging-sensitive-data): the reply can
        # name the mail host. A self-hosted installation keeps the reply in the error it raises.
        logger.warning("SMTP send failed: %s", type(exc).__name__)
        if settings.BALANCE_DEPLOYMENT == "cloud":
            raise RuntimeError("Email delivery failed.") from exc
        raise

    logger.info("Shared report email sent to %s via SMTP", recipient_email)
    return ReportMailDelivery(provider="smtp", mocked=False)


def _write_mock_outbox(
    *,
    recipient_email: str,
    subject: str,
    html_body: str,
    text_body: str,
    attachment_name: str,
    pdf_bytes: bytes,
) -> ReportMailDelivery:
    settings = get_settings()
    outbox_dir = settings.REPORT_SHARE_MOCK_DIR
    outbox_dir.mkdir(parents=True, exist_ok=True)

    stamp = now_utc().strftime("%Y%m%d-%H%M%S")
    uid = uuid.uuid4().hex[:8]
    base = f"share-{stamp}-{uid}"

    metadata = {
        "recipient_email": recipient_email,
        "subject": subject,
        "attachment_name": attachment_name,
        "attachment_size": len(pdf_bytes),
        "created_at": now_utc().isoformat(),
    }

    attachment_ext = attachment_name.rsplit(".", 1)[-1].lower() if "." in attachment_name else "pdf"
    (outbox_dir / f"{base}.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    (outbox_dir / f"{base}.html").write_text(html_body, encoding="utf-8")
    (outbox_dir / f"{base}.txt").write_text(text_body, encoding="utf-8")
    (outbox_dir / f"{base}.{attachment_ext}").write_bytes(pdf_bytes)

    logger.info("Stored mock shared report email in %s", str(outbox_dir))
    return ReportMailDelivery(provider="mock-local", mocked=True)


async def send_report_email(
    *,
    recipient_email: str,
    report_name: str,
    generated_at: datetime,
    custom_message: str | None,
    attachment_name: str,
    pdf_bytes: bytes,
    mime_subtype: str = "pdf",
    period_label: str | None = None,
    unsubscribe_note: str | None = None,
    subject_override: str | None = None,
    body_line: str | None = None,
) -> ReportMailDelivery:
    """Send report email with an attached file, or persist in mock outbox when SMTP is absent.

    ``mime_subtype`` is the MIME application subtype of the attachment (``pdf`` by default,
    or the long Office subtype for an Excel workbook)."""
    # THE SENDER'S OWN LINE WINS, and only when there is one. A recurring delivery has no sender at
    # the keyboard, so it keeps `title · period` — which is what the override is prefilled with
    # in the dialog, so an untouched field sends exactly what the server would have written.
    subject = _sanitize_subject(subject_override) or _build_email_subject(report_name, period_label)
    # The one sentence that describes the attachment: `mime_subtype`, which the dispatcher
    # archives on, decides it, so a workbook the PDF fallback produced does not claim to be a PDF.
    attachment_label = (
        "A PDF copy of your report" if mime_subtype == "pdf" else "An Excel workbook of your report"
    )
    # The heading names the window the way the subject does (her `titel · periode`): the body
    # of a recurring delivery said the report's name and never its month.
    heading = _build_email_subject(report_name, period_label)
    html_body = _build_email_html(
        report_name=report_name,
        generated_at=generated_at,
        custom_message=custom_message,
        attachment_label=attachment_label,
        unsubscribe_note=unsubscribe_note,
        heading=heading,
        body_line=body_line,
    )
    text_body = _build_email_text(
        report_name=report_name,
        generated_at=generated_at,
        custom_message=custom_message,
        attachment_label=attachment_label,
        unsubscribe_note=unsubscribe_note,
        heading=heading,
        body_line=body_line,
    )

    if _smtp_is_configured():
        # Counted against the hosting side's limits, or refused with their sentence (#2334).
        await hosted_mail_limit.reserve(recipient_email)
        # In a thread, as the alert mail does: a slow mail server must not hold every request.
        return await asyncio.to_thread(
            _send_via_smtp,
            recipient_email=recipient_email,
            subject=subject,
            html_body=html_body,
            text_body=text_body,
            attachment_name=attachment_name,
            pdf_bytes=pdf_bytes,
            mime_subtype=mime_subtype,
        )

    return _write_mock_outbox(
        recipient_email=recipient_email,
        subject=subject,
        html_body=html_body,
        text_body=text_body,
        attachment_name=attachment_name,
        pdf_bytes=pdf_bytes,
    )
