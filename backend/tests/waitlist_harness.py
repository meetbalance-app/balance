"""Shared by the waitlist tests (#2080): the landing switched on, and a mail server that records.

A test module imports `landing_on_fixture` and `mail_server_fixture` (or `wire_server_fixture`) and
asks for them by their fixture names, `landing_on` and `mail_server` (or `wire_server`).

The mail server is an IP literal from TEST-NET-3, so the destination rule judges it (#1779) without a
name lookup leaving the machine, and `smtplib.SMTP` is replaced by a recorder that sends nothing.
`wire_server` keeps the real client instead and scripts only the server's replies: its own command
encoding, its reset after a refusal, its close after a 421 and its QUIT then run as they do against a
real server.
"""

from __future__ import annotations

import email
import email.policy
import re
import smtplib
from collections.abc import Iterator
from email.message import EmailMessage
from urllib.parse import parse_qs, urlsplit

import pytest

from app.core.config import get_settings

MAIL_SERVER = "203.0.113.25"


class RecordingSMTP:
    """Stands in for `smtplib.SMTP`: records the server and every message, sends nothing."""

    opened: list[tuple[str, int]] = []
    sent: list[EmailMessage] = []
    refused: set[str] = set()
    down = False
    #: The connection breaks after this many messages, as a server that drops mid-run.
    drops_after: int | None = None

    def __init__(self, host: str, port: int, timeout: float | None = None) -> None:
        if RecordingSMTP.down:
            raise ConnectionRefusedError("the mail server does not answer")
        RecordingSMTP.opened.append((host, port))

    def __enter__(self) -> RecordingSMTP:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def ehlo(self) -> None: ...

    def starttls(self, **_kwargs: object) -> None: ...

    def login(self, *_args: object) -> None: ...

    def sendmail(self, _sender: str, to: list[str], message: str) -> dict[str, object]:
        if RecordingSMTP.drops_after is not None and len(RecordingSMTP.sent) >= RecordingSMTP.drops_after:
            raise smtplib.SMTPServerDisconnected("Connection unexpectedly closed")
        for address in to:
            if address in RecordingSMTP.refused:
                raise smtplib.SMTPRecipientsRefused({address: (550, b"no such mailbox")})
        parsed = email.message_from_string(message, policy=email.policy.default)
        assert isinstance(parsed, EmailMessage)
        RecordingSMTP.sent.append(parsed)
        return {}

    @classmethod
    def to(cls, address: str) -> list[EmailMessage]:
        return [m for m in cls.sent if m["To"] == address]


@pytest.fixture(name="landing_on")
def landing_on_fixture(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The waitlist answers only where the landing is on (#2019); set in the environment, because
    the test database's fixture rebuilds the settings."""
    monkeypatch.setenv("LANDING_PAGE", "true")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture(name="mail_server")
def mail_server_fixture(monkeypatch: pytest.MonkeyPatch, landing_on: None) -> type[RecordingSMTP]:
    monkeypatch.setenv("SMTP_HOST", MAIL_SERVER)
    monkeypatch.setenv("SMTP_FROM", "waitlist@example.test")
    get_settings.cache_clear()
    RecordingSMTP.opened = []
    RecordingSMTP.sent = []
    RecordingSMTP.refused = set()
    RecordingSMTP.down = False
    RecordingSMTP.drops_after = None
    monkeypatch.setattr(smtplib, "SMTP", RecordingSMTP)
    return RecordingSMTP


class _Line:
    """The socket under `WireSMTP`: every command line goes to the client's script."""

    def __init__(self, client: WireSMTP) -> None:
        self.client = client

    def sendall(self, data: bytes) -> None:
        self.client.heard(data.decode("ascii"))

    def close(self) -> None: ...


class WireSMTP(smtplib.SMTP):
    """The real `smtplib.SMTP` over a scripted line: a reply per address to RCPT and to DATA (250
    unless set), and to QUIT. `delivered` holds each recipient whose DATA was taken."""

    delivered: list[str] = []
    rcpt_replies: dict[str, tuple[int, bytes]] = {}
    data_replies: dict[str, tuple[int, bytes]] = {}
    quit_reply: tuple[int, bytes] = (221, b"2.0.0 bye")

    def __init__(self, host: str, port: int, timeout: float | None = None) -> None:
        super().__init__(local_hostname="wire.test")
        self.sock = _Line(self)
        self._command = ""
        self._recipient = ""

    def heard(self, line: str) -> None:
        self._command = line.split(" ", 1)[0].strip().lower()
        if self._command == "rcpt":
            self._recipient = line.split("<", 1)[1].split(">", 1)[0]

    def getreply(self) -> tuple[int, bytes]:
        if self._command == "rcpt":
            return WireSMTP.rcpt_replies.get(self._recipient, (250, b"2.1.5 ok"))
        if self._command == "quit":
            return WireSMTP.quit_reply
        return 250, b"ok"

    def starttls(self, **_kwargs: object) -> tuple[int, bytes]:
        return 220, b"2.0.0 ready"

    def data(self, msg: object) -> tuple[int, bytes]:
        reply = WireSMTP.data_replies.get(self._recipient, (250, b"2.0.0 queued"))
        if reply[0] == 250:
            WireSMTP.delivered.append(self._recipient)
        return reply


@pytest.fixture(name="wire_server")
def wire_server_fixture(monkeypatch: pytest.MonkeyPatch, landing_on: None) -> type[WireSMTP]:
    monkeypatch.setenv("SMTP_HOST", MAIL_SERVER)
    monkeypatch.setenv("SMTP_FROM", "waitlist@example.test")
    get_settings.cache_clear()
    WireSMTP.delivered = []
    WireSMTP.rcpt_replies = {}
    WireSMTP.data_replies = {}
    WireSMTP.quit_reply = (221, b"2.0.0 bye")
    monkeypatch.setattr(smtplib, "SMTP", WireSMTP)
    return WireSMTP


def text_of(message: EmailMessage) -> str:
    part = message.get_body(preferencelist=("plain",))
    assert part is not None
    return str(part.get_content())


def link_in(message: EmailMessage, purpose: str) -> tuple[str, str]:
    """(path with query, token) of the `purpose` link in the plain part of a mail."""
    found = re.search(rf"https://\S+/api/v1/waitlist/{purpose}\?\S+", text_of(message))
    assert found, f"no {purpose} link in the mail"
    url = urlsplit(found.group(0))
    return f"{url.path}?{url.query}", parse_qs(url.query)["token"][0]
