"""Mailing a report leaves the event loop free while the mail server talks (#2174, item 1).

`send_report_email` is a coroutine, but it ran the whole SMTP conversation — the destination
check, the connect, STARTTLS, the login and the send — on the event loop itself, so a slow mail
server held every other request of the backend until it answered. The alert mail and the waitlist
already hand that work to a thread; the report mail now does too.
"""

from __future__ import annotations

import asyncio
import smtplib
import time
from datetime import UTC, datetime

import pytest

from app.core.config import get_settings
from app.services import report_mailer

pytestmark = pytest.mark.asyncio


class _SlowSMTP:
    """A mail server that takes half a second to answer the connect, as a slow one does."""

    sent: list[str] = []

    def __init__(self, host: str, port: int, timeout: float | None = None) -> None:
        time.sleep(0.5)

    def __enter__(self) -> _SlowSMTP:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def ehlo(self) -> None: ...

    def starttls(self, **_kwargs: object) -> None: ...

    def login(self, *_args: object) -> None: ...

    def sendmail(self, _sender: str, to: list[str], _message: str) -> dict[str, object]:
        _SlowSMTP.sent.extend(to)
        return {}


async def test_another_coroutine_runs_while_the_report_mail_waits_for_the_server(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = get_settings()
    # An IP literal from TEST-NET-3: the destination rule judges it without a name lookup.
    monkeypatch.setattr(settings, "SMTP_HOST", "203.0.113.25", raising=False)
    monkeypatch.setattr(settings, "SMTP_PORT", 587, raising=False)
    monkeypatch.setattr(settings, "SMTP_USER", "", raising=False)
    monkeypatch.setattr(settings, "SMTP_PASS", "", raising=False)
    _SlowSMTP.sent = []
    monkeypatch.setattr(smtplib, "SMTP", _SlowSMTP)
    order: list[str] = []

    async def mail() -> None:
        delivery = await report_mailer.send_report_email(
            recipient_email="reader@example.test",
            report_name="Monthly",
            generated_at=datetime(2026, 9, 1, tzinfo=UTC),
            custom_message=None,
            attachment_name="monthly.pdf",
            pdf_bytes=b"%PDF-1.4",
        )
        assert delivery.provider == "smtp"
        order.append("mail")

    async def trivial() -> None:
        order.append("trivial")

    # The mail starts first: on the loop it runs to its end before the trivial one gets a turn.
    await asyncio.gather(asyncio.create_task(mail()), asyncio.create_task(trivial()))

    assert order == ["trivial", "mail"]
    assert _SlowSMTP.sent == ["reader@example.test"]
