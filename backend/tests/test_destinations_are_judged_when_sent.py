"""A destination is judged when it is used, not only when it is saved (#1779).

The rule of #1768 — no link-local address, and not this machine's own services — was applied when
a notification channel or the Ollama address was saved. A channel stored before that, an address
written to `.env` by hand and the mail server (`SMTP_HOST`) were used as they stood. These store
such a destination past the save-time check, then send, and record what was contacted: nothing,
with a note that names the rule and none of the address's secrets.

The rule also covers every address of this machine, not only loopback: the frontend listens on all
interfaces, so its LAN address on port 3000 reaches it too. A test asks the kernel which address
this machine sends from and uses that. A web push endpoint is judged by the same rule, and so is a
server an Apprise URL names in its query (`smtp=`, `xmpp=`), not only the URL's host.
"""

from __future__ import annotations

import ipaddress
import logging
import smtplib
import socket
import sys
import types
from datetime import UTC, datetime
from typing import Any

import apprise
import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.notification_channel import NotificationChannel
from app.models.push_subscription import PushSubscription
from app.schemas.dashboard import Alert
from app.services import (
    assistant_agent,
    email_alerts,
    llm_providers,
    outbound_destination,
    push_notifications,
    report_mailer,
    waitlist,
)
from app.services import notification_channels as channel_service

pytestmark = [
    pytest.mark.asyncio,
    # Apprise loads every plugin on first use, and one imports `imghdr`; the ini filter that makes
    # first-party deprecations errors matches the module prefix `app`, which `apprise` shares.
    pytest.mark.filterwarnings("ignore:'imghdr' is deprecated:DeprecationWarning"),
]

# Names the test resolves itself, so no lookup leaves the machine.
_NAMES = {
    "metadata.example.test": ["169.254.169.254"],
    "hooks.example.test": ["203.0.113.10"],
    "smtp.example.test": ["203.0.113.25"],
    "ollama.lan.example.test": ["198.51.100.20"],
}
SECRET = "s3cret-hook-token"
CONFIG = "/api/v1/system/config"
CHANNELS = "/api/v1/notifications/channels"


def _is_literal(name: str) -> bool:
    try:
        ipaddress.ip_address(name.split("%", 1)[0])
    except ValueError:
        return False
    return True


@pytest.fixture(autouse=True)
def resolver(monkeypatch: pytest.MonkeyPatch) -> None:
    real = socket.getaddrinfo

    def getaddrinfo(host: Any, port: Any, *args: Any, **kwargs: Any) -> Any:
        name = host.decode() if isinstance(host, bytes) else host
        if name in _NAMES:
            return [
                (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (address, port or 0))
                for address in _NAMES[name]
            ]
        if name == "localhost" or _is_literal(name):
            return real(host, port, *args, **kwargs)  # answered on this machine, no lookup
        raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)


@pytest.fixture
def requests(monkeypatch: pytest.MonkeyPatch) -> list[httpx.Request]:
    """Every HTTP request the server makes, answered here as an Ollama server would."""
    made: list[httpx.Request] = []

    async def handle(self: httpx.AsyncHTTPTransport, request: httpx.Request) -> httpx.Response:
        made.append(request)
        if request.url.path.endswith("/api/tags"):
            return httpx.Response(200, json={"models": [{"name": "llama3.1:latest"}]})
        if request.url.path.endswith("/chat/completions"):
            return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})
        return httpx.Response(200, text="ok")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle)
    return made


class _RecordingSMTP:
    """Stands in for `smtplib.SMTP`: records the server it was opened on and sends nothing."""

    opened: list[tuple[str, int]] = []

    def __init__(self, host: str, port: int, timeout: float | None = None) -> None:
        _RecordingSMTP.opened.append((host, port))

    def __enter__(self) -> _RecordingSMTP:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def ehlo(self) -> None: ...

    def starttls(self, **_kwargs: object) -> None: ...

    def login(self, *_args: object) -> None: ...

    def sendmail(self, *_args: object) -> None: ...


@pytest.fixture
def smtp(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, int]]:
    _RecordingSMTP.opened = []
    monkeypatch.setattr(smtplib, "SMTP", _RecordingSMTP)
    return _RecordingSMTP.opened


def _own_lan_address() -> str:
    """The address this machine sends from on its network: a UDP connect picks the route and
    sends nothing."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.connect(("192.0.2.1", 9))
        return str(probe.getsockname()[0])


# ── The machine's own addresses and services (#1779) ────────────────────────


async def test_the_test_machine_has_an_address_off_loopback() -> None:
    assert not ipaddress.ip_address(_own_lan_address()).is_loopback


@pytest.mark.parametrize("port", [3000, 8000, 3001, 8100, 8101, 3100])
async def test_this_machines_lan_address_on_its_own_services_is_refused(port: int) -> None:
    with pytest.raises(ValueError, match="this app itself"):
        outbound_destination.check_destination(f"http://{_own_lan_address()}:{port}/")


@pytest.mark.parametrize("port", [3001, 8100, 8101, 3100])
async def test_the_demo_and_landing_ports_on_loopback_are_refused(port: int) -> None:
    with pytest.raises(ValueError, match="this app itself"):
        outbound_destination.check_destination(f"http://127.0.0.1:{port}/")


async def test_this_machines_lan_address_on_another_port_stays_allowed() -> None:
    outbound_destination.check_destination(f"http://{_own_lan_address()}:11434")


async def test_a_channel_to_this_machines_lan_address_is_refused_on_save(client: AsyncClient) -> None:
    response = await client.post(
        CHANNELS, json={"name": "Channel", "target_url": f"json://{_own_lan_address()}:3000/"}
    )
    assert response.status_code == 422, response.text


async def test_an_ollama_address_on_this_machines_lan_address_is_refused_on_save(
    client: AsyncClient,
) -> None:
    response = await client.put(CONFIG, json={"assistant_ollama_url": f"http://{_own_lan_address()}:8000"})
    assert response.status_code == 422, response.text


@pytest.mark.parametrize(
    ("body", "allowed"),
    [
        ({"smtp_host": "169.254.169.254"}, False),
        ({"smtp_host": "metadata.example.test"}, False),
        ({"smtp_host": "127.0.0.1", "smtp_port": 8000}, False),
        ({"smtp_host": "HOST", "smtp_port": 3000}, False),
        ({"smtp_host": "smtp.example.test"}, True),
        ({"smtp_host": "127.0.0.1", "smtp_port": 25}, True),
        ({"smtp_host": ""}, True),
    ],
)
async def test_the_mail_server_is_judged_when_it_is_saved(
    client: AsyncClient, body: dict[str, Any], allowed: bool
) -> None:
    if body["smtp_host"] == "HOST":
        body = {**body, "smtp_host": _own_lan_address()}
    response = await client.put(CONFIG, json=body)
    assert response.status_code == (200 if allowed else 422), response.text


# ── A notification channel stored earlier ────────────────────────────────────


async def _stored_channel(db: AsyncSession, target: str) -> NotificationChannel:
    """A channel as one saved before the check existed: written straight to the table."""
    channel = NotificationChannel(
        name="Hook",
        channel_type="apprise",
        target_encrypted=channel_service.encrypt_channel_target(target),
        triggers="daily_alerts",
        is_active=True,
    )
    db.add(channel)
    await db.commit()
    return channel


@pytest.fixture
def notified(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    sent: list[dict[str, Any]] = []

    def notify(self: apprise.Apprise, **kwargs: Any) -> bool:
        sent.append(kwargs)
        return True

    monkeypatch.setattr(apprise.Apprise, "notify", notify)
    return sent


@pytest.mark.parametrize(
    ("target", "reason"),
    [
        (f"json://hook:{SECRET}@169.254.169.254/hook", "link-local"),
        (f"json://hook:{SECRET}@metadata.example.test/hook", "link-local"),
        (f"json://hook:{SECRET}@127.0.0.1:8000/api/v1/system/config", "this app itself"),
    ],
)
async def test_a_stored_channel_that_is_now_refused_is_not_contacted(
    db_session: AsyncSession,
    notified: list[dict[str, Any]],
    caplog: pytest.LogCaptureFixture,
    target: str,
    reason: str,
) -> None:
    channel = await _stored_channel(db_session, target)
    with caplog.at_level(logging.WARNING):
        sent = await channel_service.dispatch_apprise_notification(
            db_session, trigger="daily_alerts", title="Balance alerts", body="One warning."
        )

    assert sent == 0
    assert notified == []
    await db_session.refresh(channel)
    assert channel.last_error is not None and reason in channel.last_error
    assert reason in caplog.text
    assert SECRET not in caplog.text
    assert SECRET not in channel.last_error


async def test_a_stored_channel_that_is_still_allowed_is_sent(
    db_session: AsyncSession, notified: list[dict[str, Any]]
) -> None:
    await _stored_channel(db_session, f"json://hook:{SECRET}@hooks.example.test/hook")
    sent = await channel_service.dispatch_apprise_notification(
        db_session, trigger="daily_alerts", title="Balance alerts", body="One warning."
    )
    assert sent == 1
    assert len(notified) == 1


async def test_the_test_button_on_a_refused_stored_channel_contacts_nothing(
    client: AsyncClient, db_session: AsyncSession, notified: list[dict[str, Any]]
) -> None:
    channel = await _stored_channel(db_session, f"json://hook:{SECRET}@169.254.169.254/hook")
    response = await client.post(f"{CHANNELS}/{channel.id}/test")

    assert response.status_code == 502, response.text
    assert "link-local" in response.json()["detail"]
    assert SECRET not in response.text
    assert notified == []


# ── The Ollama address written to .env by hand ───────────────────────────────


@pytest.fixture
def ollama_by_hand(monkeypatch: pytest.MonkeyPatch) -> Any:
    settings = get_settings()
    monkeypatch.setattr(settings, "ASSISTANT_PROVIDER", "ollama", raising=False)
    monkeypatch.setattr(settings, "ASSISTANT_MODEL", "llama3.1", raising=False)

    def set_address(address: str) -> None:
        monkeypatch.setattr(settings, "ASSISTANT_OLLAMA_URL", address, raising=False)

    return set_address


@pytest.mark.parametrize(
    "address", ["http://169.254.169.254:11434", "http://127.0.0.1:8000", "http://metadata.example.test"]
)
async def test_the_connection_test_does_not_ask_a_refused_ollama_address(
    requests: list[httpx.Request], ollama_by_hand: Any, address: str
) -> None:
    ollama_by_hand(address)
    ok, message = await assistant_agent.test_connection()

    assert ok is False
    assert requests == []
    assert "not allowed as a destination" in message


async def test_the_connection_test_asks_an_allowed_ollama_address(
    requests: list[httpx.Request], ollama_by_hand: Any
) -> None:
    ollama_by_hand("http://ollama.lan.example.test:11434")
    ok, _message = await assistant_agent.test_connection()

    assert ok is True
    assert [str(r.url) for r in requests] == ["http://ollama.lan.example.test:11434/v1/chat/completions"]


@pytest.mark.parametrize(
    "address", ["http://ollama.lan.example.test:11434/?x=1", "http://ollama.lan.example.test:11434/#top"]
)
async def test_the_connection_test_names_a_query_or_fragment_in_the_ollama_address(
    requests: list[httpx.Request], ollama_by_hand: Any, address: str
) -> None:
    """A `?` or `#` turns Ollama off in `active_config`; the test says why, not that none is set (#2069)."""
    ollama_by_hand(address)
    ok, message = await assistant_agent.test_connection()

    assert ok is False
    assert requests == []
    assert "query (?)" in message
    assert "No AI provider" not in message


async def test_the_connection_test_without_an_ollama_model_still_says_none_is_configured(
    requests: list[httpx.Request], ollama_by_hand: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    ollama_by_hand("http://ollama.lan.example.test:11434/?x=1")
    monkeypatch.setattr(get_settings(), "ASSISTANT_MODEL", "", raising=False)
    ok, message = await assistant_agent.test_connection()

    assert ok is False
    assert requests == []
    assert message == "No AI provider is configured."


async def _stream(base: str) -> list[str]:
    return [
        chunk
        async for chunk in llm_providers.stream_completion(
            "ollama", base, "llama3.1", system="s", messages=[{"role": "user", "content": "q"}]
        )
    ]


@pytest.mark.parametrize("call", ["chat", "models", "stream"])
async def test_no_ollama_call_asks_a_refused_address(requests: list[httpx.Request], call: str) -> None:
    base = "http://169.254.169.254:11434"
    with pytest.raises(ValueError, match="link-local"):
        if call == "chat":
            await llm_providers.chat_completion(
                "ollama", base, "llama3.1", system="s", messages=[{"role": "user", "content": "q"}]
            )
        elif call == "models":
            await llm_providers.list_models("ollama", base)
        else:
            await _stream(base)
    assert requests == []


# ── The mail server ──────────────────────────────────────────────────────────


@pytest.fixture
def mail_by_hand(monkeypatch: pytest.MonkeyPatch) -> Any:
    settings = get_settings()
    monkeypatch.setattr(settings, "ALERT_EMAIL_TO", "owner@example.test", raising=False)
    monkeypatch.setattr(settings, "ALERT_EMAIL_ENABLED", True, raising=False)
    monkeypatch.setattr(settings, "SMTP_USER", "", raising=False)
    monkeypatch.setattr(settings, "SMTP_PASS", "", raising=False)

    def set_server(host: str, port: int = 587) -> None:
        monkeypatch.setattr(settings, "SMTP_HOST", host, raising=False)
        monkeypatch.setattr(settings, "SMTP_PORT", port, raising=False)

    return set_server


ALERTS = [Alert(id="a1", kind="sync_error", severity="critical", label="Bank", message="Sync failed.")]


@pytest.mark.parametrize(
    ("host", "port"), [("169.254.169.254", 587), ("metadata.example.test", 25), ("127.0.0.1", 8000)]
)
async def test_alert_mail_is_not_sent_to_a_refused_mail_server(
    db_session: AsyncSession,
    smtp: list[tuple[str, int]],
    mail_by_hand: Any,
    caplog: pytest.LogCaptureFixture,
    host: str,
    port: int,
) -> None:
    mail_by_hand(host, port)
    # The refusal fails the send, and with it the daily job (#2122).
    with caplog.at_level(logging.WARNING), pytest.raises(outbound_destination.RefusedDestination):
        await email_alerts.send_alert_email(db_session, alerts=ALERTS)

    assert smtp == []
    assert "not allowed as a destination" in caplog.text


async def test_alert_mail_is_sent_to_an_allowed_mail_server(
    db_session: AsyncSession, smtp: list[tuple[str, int]], mail_by_hand: Any
) -> None:
    mail_by_hand("smtp.example.test")
    await email_alerts.send_alert_email(db_session, alerts=ALERTS)
    assert smtp == [("smtp.example.test", 587)]


async def _share_report() -> None:
    await report_mailer.send_report_email(
        recipient_email="reader@example.test",
        report_name="Monthly",
        generated_at=datetime(2026, 9, 1, tzinfo=UTC),
        custom_message=None,
        attachment_name="monthly.pdf",
        pdf_bytes=b"%PDF-1.4",
    )


async def test_a_report_is_not_mailed_through_a_refused_mail_server(
    smtp: list[tuple[str, int]], mail_by_hand: Any
) -> None:
    mail_by_hand(_own_lan_address(), 3000)
    with pytest.raises(ValueError, match="this app itself"):
        await _share_report()
    assert smtp == []


async def test_a_report_is_mailed_through_an_allowed_mail_server(
    smtp: list[tuple[str, int]], mail_by_hand: Any
) -> None:
    mail_by_hand("smtp.example.test")
    await _share_report()
    assert smtp == [("smtp.example.test", 587)]


_WAITLIST_MAIL = waitlist.Outgoing(
    to="reader@example.test", subject="Confirm", before=("Hello.",), action=None, after=(),
    unsubscribe_url="https://meetbalance.app/api/v1/waitlist/unsubscribe?token=1.x", locale="en",
)


async def test_a_waitlist_mail_is_not_sent_through_a_refused_mail_server(
    smtp: list[tuple[str, int]], mail_by_hand: Any
) -> None:
    """#2080: the waitlist's mails have a sender of their own, judged by the same rule."""
    mail_by_hand(_own_lan_address(), 3000)
    with pytest.raises(waitlist.MailNotSent):
        await waitlist.send([_WAITLIST_MAIL])
    assert smtp == []


async def test_a_waitlist_mail_is_sent_through_an_allowed_mail_server(
    smtp: list[tuple[str, int]], mail_by_hand: Any
) -> None:
    mail_by_hand("smtp.example.test")
    assert await waitlist.send([_WAITLIST_MAIL]) == [True]
    assert smtp == [("smtp.example.test", 587)]


# ── A server named in an Apprise URL's query ─────────────────────────────────


@pytest.mark.parametrize(
    ("target", "allowed"),
    [
        ("mailtos://user:pass@hooks.example.test?smtp=169.254.169.254", False),
        ("mailtos://user:pass@hooks.example.test?SMTP=metadata.example.test", False),
        ("mailto://user:pass@hooks.example.test:3000?smtp=127.0.0.1", False),
        ("mailtos://user:pass@hooks.example.test?smtp=[fe80::1]:587", False),
        ("xmpps://user:pass@hooks.example.test?xmpp=169.254.169.254", False),
        ("mailtos://user:pass@hooks.example.test?smtp=smtp.example.test", True),
        ("mailto://user:pass@hooks.example.test?smtp=127.0.0.1&to=owner@example.test", True),
        ("json://hooks.example.test/hook?to=169.254.169.254", True),
    ],
)
async def test_a_server_named_in_the_query_is_judged_on_save(
    client: AsyncClient, target: str, allowed: bool
) -> None:
    response = await client.post(CHANNELS, json={"name": "Mail", "target_url": target})
    assert response.status_code == (201 if allowed else 422), response.text


async def test_a_stored_channel_whose_query_names_a_refused_server_is_not_contacted(
    db_session: AsyncSession, notified: list[dict[str, Any]]
) -> None:
    channel = await _stored_channel(
        db_session, f"mailtos://user:{SECRET}@hooks.example.test?smtp=metadata.example.test"
    )
    sent = await channel_service.dispatch_apprise_notification(
        db_session, trigger="daily_alerts", title="Balance alerts", body="One warning."
    )

    assert sent == 0
    assert notified == []
    await db_session.refresh(channel)
    assert channel.last_error is not None and "link-local" in channel.last_error
    assert SECRET not in channel.last_error


# ── Web push subscription endpoints ──────────────────────────────────────────


@pytest.fixture
def pushed(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The endpoints `pywebpush.webpush` was asked to post to; VAPID counts as configured."""
    endpoints: list[str] = []
    fake = types.ModuleType("pywebpush")
    fake.webpush = lambda **kwargs: endpoints.append(kwargs["subscription_info"]["endpoint"])
    monkeypatch.setitem(sys.modules, "pywebpush", fake)
    monkeypatch.setattr(push_notifications, "_load_vapid", lambda: ("vapid-object", "app-server-key"))
    return endpoints


PUSH_KEYS = {"p256dh": "test-p256dh", "auth": "test-auth"}
BACKSLASH_PUSH = "https://169.254.169.254\\@203.0.113.10/wpush/x"


@pytest.mark.parametrize(
    ("endpoint", "allowed"),
    [
        ("https://169.254.169.254/push/abc", False),
        ("https://metadata.example.test/push/abc", False),
        ("http://127.0.0.1:8000/api/v1/system/config", False),
        ("https://hooks.example.test/push/abc", True),
        # #2165, item 3: urlsplit reads the host after the '@'; requests, which pywebpush posts
        # with, ends it at the '\' and connects to the metadata address. A port it cannot read is
        # an address it cannot send to.
        (BACKSLASH_PUSH, False),
        ("https://203.0.113.10:99999/wpush/x", False),
        ("https://203.0.113.10/wpush/x", True),
    ],
)
async def test_a_push_endpoint_is_judged_when_it_is_subscribed(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, endpoint: str, allowed: bool
) -> None:
    monkeypatch.setattr(get_settings(), "PUSH_NOTIFICATIONS_ENABLED", True, raising=False)
    response = await client.post(
        "/api/v1/notifications/subscribe", json={"endpoint": endpoint, "keys": PUSH_KEYS}
    )
    assert response.status_code == (201 if allowed else 422), response.text
    assert allowed or "push/" not in response.text, "the refusal names the endpoint"


async def test_a_stored_push_endpoint_that_is_now_refused_is_not_contacted(
    db_session: AsyncSession, pushed: list[str], caplog: pytest.LogCaptureFixture
) -> None:
    for endpoint in (f"https://169.254.169.254/push/{SECRET}", "https://hooks.example.test/push/ok"):
        db_session.add(PushSubscription(endpoint=endpoint, keys=PUSH_KEYS, user_agent="pytest", triggers="sync_error"))
    await db_session.commit()

    with caplog.at_level(logging.WARNING):
        sent, total = await push_notifications.send_push(db_session, "sync_error", title="Sync failed", body="b")

    assert pushed == ["https://hooks.example.test/push/ok"]
    assert (sent, total) == (1, 2)
    assert "link-local" in caplog.text
    assert SECRET not in caplog.text


@pytest.mark.parametrize(
    "endpoint",
    [f"https://169.254.169.254\\@203.0.113.10/wpush/{SECRET}", f"https://203.0.113.10:99999/wpush/{SECRET}"],
    ids=["backslash-before-the-at", "a-port-requests-cannot-read"],
)
async def test_a_stored_push_endpoint_is_judged_where_requests_sends_it(
    db_session: AsyncSession, pushed: list[str], caplog: pytest.LogCaptureFixture, endpoint: str
) -> None:
    """#2165, item 3: the send judged the endpoint as urlsplit reads it, and requests reads it otherwise."""
    for stored in (endpoint, "https://hooks.example.test/push/ok"):
        db_session.add(PushSubscription(endpoint=stored, keys=PUSH_KEYS, user_agent="pytest", triggers="sync_error"))
    await db_session.commit()

    with caplog.at_level(logging.WARNING):
        sent, total = await push_notifications.send_push(db_session, "sync_error", title="Sync failed", body="b")

    assert pushed == ["https://hooks.example.test/push/ok"]
    assert (sent, total) == (1, 2)
    assert "not sent" in caplog.text
    assert SECRET not in caplog.text
