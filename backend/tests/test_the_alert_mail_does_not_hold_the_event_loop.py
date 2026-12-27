"""Sending the alert mail does not hold the event loop (#2156, item 2).

smtplib is synchronous, and `send_alert_email` talked to the mail server straight from its async
body: only the destination check before it ran in a thread. A mail server that took its fifteen
seconds per step (connect, STARTTLS, login, send) stalled every other request of the backend for
that long. The conversation now runs in a worker thread. The stand-in server sleeps half a second
when it is connected to while a task beside the send ticks every twenty milliseconds: on the loop
it cannot tick until the send is done.
"""
from __future__ import annotations

import asyncio
import ssl
import time
from typing import Any

import pytest

from app.core.config import get_settings
from app.schemas.dashboard import Alert
from app.services import email_alerts

pytestmark = pytest.mark.asyncio

_SLOW_S = 0.5


class _SlowSmtp:
    """A mail server that takes `_SLOW_S` to answer the connect, and records the conversation."""

    calls: list[tuple[str, Any]] = []
    connected: tuple[float, float] | None = None

    def __init__(self, host: str, port: int, timeout: float) -> None:
        start = time.monotonic()
        time.sleep(_SLOW_S)
        type(self).connected = (start, time.monotonic())
        self.calls.append(("connect", (host, port, timeout)))

    def __enter__(self) -> _SlowSmtp:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.calls.append(("quit", None))

    def ehlo(self) -> None:
        self.calls.append(("ehlo", None))

    def starttls(self, *, context: ssl.SSLContext) -> None:
        self.calls.append(("starttls", context.verify_mode))

    def login(self, user: str, password: str) -> None:
        self.calls.append(("login", user))

    def sendmail(self, from_addr: str, to_addrs: list[str], message: str) -> None:
        self.calls.append(("sendmail", (from_addr, to_addrs, "Checking" in message)))


async def test_a_slow_mail_server_leaves_the_loop_free(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings()
    for attr, value in {
        "SMTP_HOST": "192.0.2.25",
        "SMTP_PORT": 587,
        "SMTP_USER": "mailer@example.test",
        "SMTP_PASS": "not-a-real-password",
        "SMTP_FROM": "mailer@example.test",
        "ALERT_EMAIL_TO": "owner@example.test",
        "ALERT_EMAIL_ENABLED": True,
    }.items():
        monkeypatch.setattr(settings, attr, value, raising=False)
    _SlowSmtp.calls = []
    _SlowSmtp.connected = None
    monkeypatch.setattr(email_alerts.smtplib, "SMTP", _SlowSmtp)
    alert = Alert(id="low:1", kind="low_balance", severity="critical", label="Checking")

    ticks: list[float] = []

    async def tick() -> None:
        while True:
            ticks.append(time.monotonic())
            await asyncio.sleep(0.02)

    ticker = asyncio.create_task(tick())
    try:
        await email_alerts.send_alert_email(None, alerts=[alert])  # type: ignore[arg-type]  # no DB read when alerts are given
    finally:
        ticker.cancel()

    assert _SlowSmtp.connected is not None, "the mail server was never contacted"
    start, end = _SlowSmtp.connected
    during = [t for t in ticks if start < t < end]
    assert len(during) >= 5, f"the loop ticked {len(during)} times during a {_SLOW_S}s connect"
    # The conversation itself is unchanged: verified STARTTLS before the login, then the one mail.
    assert [name for name, _ in _SlowSmtp.calls] == [
        "connect", "ehlo", "starttls", "ehlo", "login", "sendmail", "quit",
    ]
    assert _SlowSmtp.calls[0][1] == ("192.0.2.25", 587, 15)
    assert _SlowSmtp.calls[2][1] == ssl.CERT_REQUIRED
    assert _SlowSmtp.calls[5][1] == ("mailer@example.test", ["owner@example.test"], True)
