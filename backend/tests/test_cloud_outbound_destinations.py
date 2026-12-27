"""A cloud tenant's destinations reach only the public internet (#2244).

On a self-hosted box a destination on the owner's LAN is a feature: a local Ollama, a mail server
in the house. On a Balance Cloud tenant (`BALANCE_DEPLOYMENT=cloud`) the network behind it is the
hosting side's: the internal overlay, the other tenants, the LAN with the hypervisor and the backup
server. There `outbound_destination` refuses every address that is not public (loopback, private,
link-local, the shared range, unique-local, the unspecified address, in any IPv6 form that leads
to one), after resolving the name and again on every connect, for every destination it judges:
the assistant's Ollama address, the mail server, the notification channels (the webhooks) and a
web push endpoint. The sentence says why. A self-hosted box is unchanged, and so is the one
address only the hosting side sets (the shared report renderer, on the tenant's own network).
"""

from __future__ import annotations

import ipaddress
import logging
import smtplib
import socket
import sys
from datetime import UTC, datetime
from typing import Any

import apprise
import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.notification_channel import NotificationChannel
from app.schemas.dashboard import Alert
from app.services import (
    email_alerts,
    llm_providers,
    outbound_destination,
    report_mailer,
    report_pdf_renderer,
)
from app.services import notification_channels as channel_service
from app.services.outbound_destination import RefusedDestination, check_address, check_destination

pytestmark = [
    # Apprise loads every plugin on first use, and one imports `imghdr` (as in the other suites).
    pytest.mark.filterwarnings("ignore:'imghdr' is deprecated:DeprecationWarning"),
]

WHY = "a cloud instance reaches only the public internet"
CONFIG = "/api/v1/system/config"
CHANNELS = "/api/v1/notifications/channels"

# Public addresses (the documentation ranges are not public to `ipaddress`); the network brake
# keeps any connect to them from leaving the machine.
_PUBLIC = "8.8.8.8"
_PUBLIC6 = "2001:4860:4860::8888"

# Names the test resolves itself, so no lookup leaves the machine.
_NAMES = {
    "public.example.test": [_PUBLIC],
    "internal.example.test": ["10.0.0.5"],  # balance:allow-host
    "render.example.test": ["10.0.9.3"],  # balance:allow-host
    "metadata.example.test": ["169.254.169.254"],
    "mixed.example.test": [_PUBLIC, "172.16.0.9"],  # balance:allow-host
}

# Every range the issue names, as a host, with one address at each edge where an edge is a range's.
NOT_PUBLIC = [
    "0.0.0.0",
    "0.255.255.255",
    "127.0.0.1",
    "127.255.255.254",
    "10.0.0.5",  # balance:allow-host
    "10.255.255.255",  # balance:allow-host
    "172.16.0.1",  # balance:allow-host
    "172.31.255.255",  # balance:allow-host
    "192.168.0.1",  # balance:allow-host
    "192.168.255.255",  # balance:allow-host
    "169.254.169.254",
    "169.254.0.1",  # balance:allow-host
    "100.64.0.1",  # balance:allow-host
    "100.127.255.254",  # balance:allow-host
    "::",
    "::1",
    "fc00::1",  # balance:allow-host
    "fd12:3456:789a::1",  # balance:allow-host
    "fe80::1",
    "febf:ffff::1",  # balance:allow-host
    "fec0::1",
    "feff:ffff:ffff:ffff:ffff:ffff:ffff:ffff",
    # IPv4 inside IPv6: mapped, compatible, NAT64 (both prefixes), 6to4, Teredo.
    "::ffff:10.0.0.5",  # balance:allow-host
    "::ffff:127.0.0.1",
    "::ffff:169.254.169.254",
    "::ffff:192.168.1.20",  # balance:allow-host
    "::10.0.0.5",  # balance:allow-host
    "64:ff9b::a00:5",
    "64:ff9b:1::c0a8:114",
    "2002:a00:5::",
    "2001:0:cb00:710a::f5ff:fffa",
    # A name: resolved, and every address it gives judged.
    "internal.example.test",
    "metadata.example.test",
    "mixed.example.test",
]

# The neighbours just outside the ranges, which are public.
PUBLIC = [
    _PUBLIC,
    _PUBLIC6,
    "1.0.0.1",
    "11.0.0.1",
    "172.15.255.254",
    "172.32.0.1",
    "100.63.255.254",
    "100.128.0.1",
    "169.255.0.1",
    "192.169.0.1",
    "public.example.test",
]

# The LAN ranges a self-hosted box may point at (link-local and metadata stay refused there).
LAN = [
    "127.0.0.1",
    "10.0.0.5",  # balance:allow-host
    "172.16.0.1",  # balance:allow-host
    "192.168.1.20",  # balance:allow-host
    "100.64.0.1",  # balance:allow-host
    "fc00::1",  # balance:allow-host
    "::1",
    "::ffff:192.168.1.20",  # balance:allow-host
    "internal.example.test",
]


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
def cloud(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "BALANCE_DEPLOYMENT", "cloud")


def _url_host(host: str) -> str:
    return f"[{host}]" if ":" in host else host


# ── The rule itself ──────────────────────────────────────────────────────────


@pytest.mark.usefixtures("cloud")
@pytest.mark.parametrize("host", NOT_PUBLIC)
@pytest.mark.parametrize("port", [443, 11434])
def test_a_cloud_tenant_refuses_every_address_that_is_not_public(host: str, port: int) -> None:
    with pytest.raises(RefusedDestination, match=WHY):
        check_address(host, port)
    with pytest.raises(RefusedDestination, match=WHY):
        check_destination(f"http://{_url_host(host)}:{port}/")


@pytest.mark.usefixtures("cloud")
@pytest.mark.parametrize("host", PUBLIC)
def test_a_cloud_tenant_reaches_a_public_address(host: str) -> None:
    check_address(host, 443)
    check_destination(f"https://{_url_host(host)}/")


@pytest.mark.usefixtures("cloud")
def test_the_cloud_refusal_names_the_rule_never_the_address() -> None:
    with pytest.raises(RefusedDestination) as refused:
        check_address("internal.example.test", 587)
    assert "10.0.0.5" not in str(refused.value)  # balance:allow-host
    assert "internal" not in str(refused.value)


@pytest.mark.parametrize("host", LAN)
def test_a_self_hosted_box_still_reaches_its_lan(host: str) -> None:
    check_address(host, 11434)
    check_destination(f"http://{_url_host(host)}:11434/")


def test_a_self_hosted_box_still_refuses_link_local_and_its_own_ports() -> None:
    with pytest.raises(RefusedDestination, match="link-local"):
        check_address("169.254.169.254", 80)
    with pytest.raises(RefusedDestination, match="this app itself"):
        check_address("127.0.0.1", 8000)


# ── On every connect: a name that resolves elsewhere by then (DNS rebinding) ──


@pytest.mark.usefixtures("cloud")
def test_a_connect_in_a_judged_send_is_refused_on_a_private_address() -> None:
    """The audit hook (`connections_judged`), which judges what smtplib, Apprise and pywebpush
    connect to, holds the cloud rule too: the address actually connected to, not the name."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        with (
            outbound_destination.connections_judged() as refused,
            pytest.raises(RefusedDestination, match=WHY),
        ):
            outbound_destination._judge_connect("socket.connect", (sock, ("10.0.0.5", 587)))  # balance:allow-host
        assert len(refused) == 1
        assert sock.fileno() == -1, "the refused socket was left open"


def test_a_connect_in_a_judged_send_on_a_self_hosted_box_reaches_its_lan() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        with outbound_destination.connections_judged() as refused:
            outbound_destination._judge_connect("socket.connect", (sock, ("10.0.0.5", 587)))  # balance:allow-host
        assert refused == []


@pytest.mark.asyncio
@pytest.mark.usefixtures("cloud")
async def test_a_name_that_rebinds_to_a_private_address_is_refused_on_the_connect(
    monkeypatch: pytest.MonkeyPatch, network_brake: list[str]
) -> None:
    """Public when it is checked, private when the client connects: the httpx transport resolves
    once, judges what it found and connects only to that."""
    answers = iter([[_PUBLIC], ["10.0.0.5"]])  # balance:allow-host
    real = socket.getaddrinfo

    def rebinding(host: Any, port: Any, *args: Any, **kwargs: Any) -> Any:
        if host == "rebind.example.test":
            return [
                (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (address, port or 0))
                for address in next(answers)
            ]
        return real(host, port, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", rebinding)
    check_destination("http://rebind.example.test:11434/")  # the check saw a public address

    async with httpx.AsyncClient(transport=outbound_destination.judged_transport()) as client:
        with pytest.raises(RefusedDestination, match=WHY):
            await client.get("http://rebind.example.test:11434/api/tags")
    assert network_brake == []


@pytest.mark.asyncio
@pytest.mark.usefixtures("cloud")
async def test_a_redirect_to_a_private_address_is_refused_on_its_connect(
    monkeypatch: pytest.MonkeyPatch, network_brake: list[str]
) -> None:
    """A client that follows a redirect connects again, and that connect is judged as well."""
    connected: list[str] = []

    class _Stream:
        async def write(self, buffer: bytes, timeout: float | None = None) -> None:
            return None

        async def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
            return (
                b"HTTP/1.1 307 Temporary Redirect\r\nLocation: http://internal.example.test:11434/\r\n"
                b"Content-Length: 0\r\n\r\n"
            )

        async def aclose(self) -> None:
            return None

        def get_extra_info(self, info: str) -> Any:
            return None

    import httpcore

    async def connect_tcp(self: Any, host: str, port: int, **_kwargs: Any) -> Any:
        connected.append(host)
        return _Stream()

    monkeypatch.setattr(httpcore.AnyIOBackend, "connect_tcp", connect_tcp)
    async with httpx.AsyncClient(
        transport=outbound_destination.judged_transport(), follow_redirects=True
    ) as client:
        with pytest.raises(RefusedDestination, match=WHY):
            await client.get("http://public.example.test:11434/")
    assert connected == [_PUBLIC], "the redirect's private address was connected to"
    assert network_brake == []


@pytest.mark.asyncio
@pytest.mark.usefixtures("cloud")
async def test_a_hosting_side_transport_connects_to_the_renderer_on_the_tenants_network(
    monkeypatch: pytest.MonkeyPatch, network_brake: list[str]
) -> None:
    """End to end: the hosting side's transport carries its exemption down to the connect."""
    connected: list[str] = []

    class _Stream:
        async def write(self, buffer: bytes, timeout: float | None = None) -> None:
            return None

        async def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
            return b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n"

        async def aclose(self) -> None:
            return None

        def get_extra_info(self, info: str) -> Any:
            return None

    import httpcore

    async def connect_tcp(self: Any, host: str, port: int, **_kwargs: Any) -> Any:
        connected.append(host)
        return _Stream()

    monkeypatch.setattr(httpcore.AnyIOBackend, "connect_tcp", connect_tcp)
    async with httpx.AsyncClient(transport=outbound_destination.judged_transport(hosting_side=True)) as client:
        response = await client.get("http://render.example.test:8080/render")
    assert response.status_code == 200
    assert connected == ["10.0.9.3"]  # balance:allow-host
    # Without the exemption the same connect is refused.
    async with httpx.AsyncClient(transport=outbound_destination.judged_transport()) as client:
        with pytest.raises(RefusedDestination, match=WHY):
            await client.get("http://render.example.test:8080/render")
    assert connected == ["10.0.9.3"]  # balance:allow-host
    assert network_brake == []


# ── Per destination: the Ollama address ──────────────────────────────────────


# A cloud tenant is offered no Ollama at all (#2328): every address is refused with the hosting
# side's 403 before the destination is judged, a public one included. The private inputs stay, so
# a later change that let an address through would still meet them.
_CLOUD_OLLAMA_REFUSAL = "Balance Cloud offers Anthropic and OpenAI as the assistant's engine, not Ollama."


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "address",
    [
        "http://10.0.0.5:11434",  # balance:allow-host
        "http://192.168.1.20:11434",  # balance:allow-host
        "http://127.0.0.1:11434",
        "http://[fd00::5]:11434",  # balance:allow-host
        "http://internal.example.test:11434",
        "https://public.example.test/ollama",
    ],
)
async def test_a_cloud_tenant_saves_no_ollama_address(client: AsyncClient, cloud: None, address: str) -> None:
    response = await client.put(CONFIG, json={"assistant_ollama_url": address})
    assert response.status_code == 403, response.text
    assert response.json()["detail"] == _CLOUD_OLLAMA_REFUSAL


@pytest.mark.asyncio
async def test_a_self_hosted_box_still_saves_a_lan_ollama(client: AsyncClient) -> None:
    for address in (
        "http://10.0.0.5:11434",  # balance:allow-host
        "http://192.168.1.20:11434",  # balance:allow-host
        "http://internal.example.test:11434",
    ):
        response = await client.put(CONFIG, json={"assistant_ollama_url": address})
        assert response.status_code == 200, response.text


@pytest.fixture
def requests(monkeypatch: pytest.MonkeyPatch) -> list[httpx.Request]:
    """Every HTTP request the server makes, answered here as an Ollama server would."""
    made: list[httpx.Request] = []

    async def handle(self: httpx.AsyncHTTPTransport, request: httpx.Request) -> httpx.Response:
        made.append(request)
        return httpx.Response(200, json={"models": [{"name": "llama3.1:latest"}]})

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle)
    return made


@pytest.mark.asyncio
@pytest.mark.usefixtures("cloud")
async def test_a_stored_private_ollama_address_is_not_asked_on_a_cloud_tenant(
    requests: list[httpx.Request],
) -> None:
    # Main's refusal (#2328) comes first: `_ollama_base` refuses every address on a cloud tenant.
    with pytest.raises(ValueError, match="not offered on Balance Cloud"):
        await llm_providers.list_models("ollama", "http://10.0.0.5:11434")  # balance:allow-host
    assert requests == []


@pytest.mark.asyncio
@pytest.mark.usefixtures("cloud")
async def test_the_destination_check_still_refuses_a_private_ollama_behind_that_refusal(
    requests: list[httpx.Request], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Defence in depth: were the blanket refusal lifted, the destination check behind it still
    # keeps a private Ollama address from being asked.
    monkeypatch.setattr(llm_providers, "_ollama_base", lambda url: url.strip().rstrip("/"))
    with pytest.raises(RefusedDestination, match=WHY):
        await llm_providers.list_models("ollama", "http://10.0.0.5:11434")  # balance:allow-host
    assert requests == []


@pytest.mark.asyncio
async def test_a_stored_lan_ollama_address_is_asked_on_a_self_hosted_box(
    requests: list[httpx.Request],
) -> None:
    assert await llm_providers.list_models("ollama", "http://10.0.0.5:11434") == ["llama3.1:latest"]  # balance:allow-host
    assert [str(r.url) for r in requests] == ["http://10.0.0.5:11434/api/tags"]  # balance:allow-host


# ── Per destination: the mail server ─────────────────────────────────────────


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
    settings = get_settings()
    monkeypatch.setattr(settings, "ALERT_EMAIL_TO", "owner@example.test", raising=False)
    monkeypatch.setattr(settings, "ALERT_EMAIL_ENABLED", True, raising=False)
    monkeypatch.setattr(settings, "SMTP_USER", "", raising=False)
    monkeypatch.setattr(settings, "SMTP_PASS", "", raising=False)
    monkeypatch.setattr(settings, "SMTP_PORT", 587, raising=False)
    return _RecordingSMTP.opened


ALERTS = [
    Alert(id="a1", kind="sync_error", severity="critical", label="Bank", message="Sync failed.")
]


@pytest.mark.asyncio
@pytest.mark.parametrize("host", ["internal.example.test", "10.0.0.25", "127.0.0.1", "fd00::25"])  # balance:allow-host
async def test_a_cloud_tenant_sends_no_mail_through_an_internal_mail_server(
    db_session: AsyncSession,
    cloud: None,
    smtp: list[tuple[str, int]],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    host: str,
) -> None:
    monkeypatch.setattr(get_settings(), "SMTP_HOST", host, raising=False)
    with caplog.at_level(logging.WARNING), pytest.raises(RefusedDestination, match=WHY):
        await email_alerts.send_alert_email(db_session, alerts=ALERTS)
    assert smtp == []


@pytest.mark.asyncio
async def test_a_cloud_tenant_sends_mail_through_a_public_mail_server(
    db_session: AsyncSession,
    cloud: None,
    smtp: list[tuple[str, int]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "SMTP_HOST", "public.example.test", raising=False)
    await email_alerts.send_alert_email(db_session, alerts=ALERTS)
    assert smtp == [("public.example.test", 587)]


@pytest.mark.asyncio
async def test_a_self_hosted_box_still_sends_mail_through_a_lan_mail_server(
    db_session: AsyncSession, smtp: list[tuple[str, int]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "SMTP_HOST", "internal.example.test", raising=False)
    await email_alerts.send_alert_email(db_session, alerts=ALERTS)
    assert smtp == [("internal.example.test", 587)]


# ── The hosting side's own mail server (SMTP_HOST_HOSTING_SIDE) ───────────────


class _ConnectingSMTP(_RecordingSMTP):
    """`_RecordingSMTP` that first raises the audit event a real connect raises, on the address
    ``connect_to`` names or else the first one the host resolves to; nothing is connected."""

    connect_to: str | None = None

    def __init__(self, host: str, port: int, timeout: float | None = None) -> None:
        address = self.connect_to or socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)[0][4][0]
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sys.audit("socket.connect", sock, (address, port))
        super().__init__(host, port, timeout)


@pytest.fixture
def hosting_side_mail(
    cloud: None, smtp: list[tuple[str, int]], monkeypatch: pytest.MonkeyPatch, own_session: None
) -> list[tuple[str, int]]:
    """A cloud tenant whose mail server is the hosting side's relay at a private address. Each send
    is counted in the database first (#2334), in a session of its own: `own_session`."""
    _ConnectingSMTP.connect_to = None
    monkeypatch.setattr(smtplib, "SMTP", _ConnectingSMTP)
    monkeypatch.setattr(get_settings(), "SMTP_HOST", "internal.example.test", raising=False)
    monkeypatch.setattr(get_settings(), "SMTP_HOST_HOSTING_SIDE", True, raising=False)
    return smtp


@pytest.mark.asyncio
async def test_the_hosting_sides_mail_server_at_a_private_address_sends_with_the_setting(
    db_session: AsyncSession, hosting_side_mail: list[tuple[str, int]]
) -> None:
    await email_alerts.send_alert_email(db_session, alerts=ALERTS)
    assert hosting_side_mail == [("internal.example.test", 587)]


@pytest.mark.asyncio
async def test_a_report_is_mailed_through_the_hosting_sides_mail_server(
    hosting_side_mail: list[tuple[str, int]],
) -> None:
    await report_mailer.send_report_email(
        recipient_email="reader@example.test",
        report_name="Monthly",
        generated_at=datetime(2026, 9, 1, tzinfo=UTC),
        custom_message=None,
        attachment_name="monthly.pdf",
        pdf_bytes=b"%PDF-1.4",
    )
    assert hosting_side_mail == [("internal.example.test", 587)]


@pytest.mark.asyncio
async def test_without_the_setting_the_mail_server_at_a_private_address_is_refused(
    db_session: AsyncSession, hosting_side_mail: list[tuple[str, int]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "SMTP_HOST_HOSTING_SIDE", False, raising=False)
    with pytest.raises(RefusedDestination, match=WHY):
        await email_alerts.send_alert_email(db_session, alerts=ALERTS)
    assert hosting_side_mail == []


@pytest.mark.asyncio
async def test_without_the_setting_a_report_is_not_mailed_through_a_private_mail_server(
    hosting_side_mail: list[tuple[str, int]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "SMTP_HOST_HOSTING_SIDE", False, raising=False)
    with pytest.raises(RefusedDestination, match=WHY):
        await report_mailer.send_report_email(
            recipient_email="reader@example.test",
            report_name="Monthly",
            generated_at=datetime(2026, 9, 1, tzinfo=UTC),
            custom_message=None,
            attachment_name="monthly.pdf",
            pdf_bytes=b"%PDF-1.4",
        )
    assert hosting_side_mail == []


@pytest.mark.asyncio
async def test_the_hosting_sides_mail_server_is_judged_again_on_the_connect(
    db_session: AsyncSession, hosting_side_mail: list[tuple[str, int]]
) -> None:
    """Checked at its own address, connected elsewhere (a name that rebinds): the connect is judged
    on the address it goes to, which is not the mail server's, so the send fails visibly."""
    _ConnectingSMTP.connect_to = "10.0.0.6"  # balance:allow-host
    with pytest.raises(RefusedDestination, match=WHY):
        await email_alerts.send_alert_email(db_session, alerts=ALERTS)
    assert hosting_side_mail == []


def test_the_setting_is_inert_on_a_self_hosted_box(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "SMTP_HOST", "internal.example.test", raising=False)
    monkeypatch.setattr(get_settings(), "SMTP_HOST_HOSTING_SIDE", True, raising=False)
    assert outbound_destination.hosting_side_mail_server() is None


@pytest.mark.usefixtures("cloud")
@pytest.mark.parametrize(
    ("named", "connect", "why"),
    [
        (("internal.example.test", 587), ("10.0.0.5", 587), None),  # balance:allow-host
        (("internal.example.test", 587), ("10.0.0.6", 587), WHY),  # balance:allow-host
        (("internal.example.test", 587), ("10.0.0.5", 25), WHY),  # balance:allow-host
        (None, ("10.0.0.5", 587), WHY),  # balance:allow-host
        (("metadata.example.test", 587), ("169.254.169.254", 587), "link-local"),
    ],
)
def test_only_the_named_hosting_side_server_on_its_port_passes_the_connect(
    named: tuple[str, int] | None, connect: tuple[str, int], why: str | None
) -> None:
    """The exception is the mail server's address on its port and nothing else; a metadata
    address stays refused even there."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        with outbound_destination.connections_judged(hosting_side=named) as refused:
            if why is None:
                outbound_destination._judge_connect("socket.connect", (sock, connect))
            else:
                with pytest.raises(RefusedDestination, match=why):
                    outbound_destination._judge_connect("socket.connect", (sock, connect))
        assert len(refused) == (0 if why is None else 1)


# ── Per destination: a notification channel (a webhook) and a web push endpoint ─


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("target", "refusal"),
    [
        ("json://10.0.0.5:8080/hook", WHY),  # balance:allow-host
        ("json://internal.example.test/hook", WHY),
        ("jsons://[fc00::5]/hook", WHY),  # balance:allow-host
        ("form://100.64.0.9/hook", WHY),  # balance:allow-host
        ("mailtos://user:pass@public.example.test?smtp=internal.example.test", WHY),
        # A public address, but no cloud preset: the tenant's egress reaches only the presets' hosts (#849).
        ("json://public.example.test/hook", channel_service.CLOUD_PRESET_ONLY),
        ("discord://webhook_id/webhook_token", None),
    ],
)
async def test_a_cloud_tenant_saves_only_a_public_channel(
    client: AsyncClient, cloud: None, target: str, refusal: str | None
) -> None:
    response = await client.post(CHANNELS, json={"name": "Hook", "target_url": target})
    assert response.status_code == (201 if refusal is None else 422), response.text
    assert refusal is None or refusal in response.json()["detail"]


@pytest.mark.asyncio
async def test_a_self_hosted_box_still_saves_a_lan_channel(client: AsyncClient) -> None:
    response = await client.post(
        CHANNELS, json={"name": "Hook", "target_url": "json://10.0.0.5:8080/hook"}  # balance:allow-host
    )
    assert response.status_code == 201, response.text


@pytest.mark.asyncio
async def test_a_stored_private_channel_is_not_contacted_on_a_cloud_tenant(
    db_session: AsyncSession, cloud: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    notified: list[dict[str, Any]] = []
    monkeypatch.setattr(
        apprise.Apprise, "notify", lambda self, **kwargs: notified.append(kwargs) or True
    )
    channel = NotificationChannel(
        name="Hook",
        channel_type="apprise",
        target_encrypted=channel_service.encrypt_channel_target(
            "json://internal.example.test/hook"
        ),
        triggers="daily_alerts",
        is_active=True,
    )
    db_session.add(channel)
    await db_session.commit()

    sent = await channel_service.dispatch_apprise_notification(
        db_session, trigger="daily_alerts", title="Balance alerts", body="One warning."
    )

    assert sent == 0
    assert notified == []
    await db_session.refresh(channel)
    assert channel.last_error is not None and WHY in channel.last_error


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("endpoint", "allowed"),
    [
        ("https://10.0.0.5/push/abc", False),  # balance:allow-host
        ("https://internal.example.test/push/abc", False),
        # A public address, but no browser's push service: the cloud's egress reaches only those (#849).
        ("https://public.example.test/push/abc", False),
        ("https://fcm.googleapis.com/fcm/send/abc", True),
    ],
)
async def test_a_cloud_tenant_subscribes_only_a_public_push_endpoint(
    client: AsyncClient, cloud: None, monkeypatch: pytest.MonkeyPatch, endpoint: str, allowed: bool
) -> None:
    monkeypatch.setattr(get_settings(), "PUSH_NOTIFICATIONS_ENABLED", True, raising=False)
    response = await client.post(
        "/api/v1/notifications/subscribe",
        json={"endpoint": endpoint, "keys": {"p256dh": "k", "auth": "a"}},
    )
    assert response.status_code == (201 if allowed else 422), response.text


# ── The one address the hosting side sets: the shared report renderer ────────


@pytest.mark.usefixtures("cloud")
def test_the_hosting_sides_renderer_on_the_tenants_network_is_reached() -> None:
    assert outbound_destination._judged_for_connect(
        "render.example.test", 8080, hosting_side=True
    ) == ["10.0.9.3"]  # balance:allow-host
    with pytest.raises(RefusedDestination, match=WHY):
        outbound_destination._judged_for_connect("render.example.test", 8080)
    # Its exemption is from the cloud rule alone: a metadata service stays refused.
    with pytest.raises(RefusedDestination, match="link-local"):
        outbound_destination._judged_for_connect("metadata.example.test", 80, hosting_side=True)


@pytest.mark.asyncio
@pytest.mark.usefixtures("cloud")
async def test_the_renderer_is_sent_to_through_a_hosting_side_transport(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made: list[dict[str, Any]] = []
    real = outbound_destination.judged_transport

    def recording(**kwargs: Any) -> httpx.AsyncHTTPTransport:
        made.append(kwargs)
        return real(**kwargs)

    async def handle(self: httpx.AsyncHTTPTransport, request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"%PDF-1.4", headers={"Content-Type": "application/pdf"})

    monkeypatch.setattr(outbound_destination, "judged_transport", recording)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle)
    await report_pdf_renderer._send_to_hosted_renderer(
        {"html": "<p>x</p>"}, url="http://render.example.test:8080/render", token="t"
    )
    assert made == [{"hosting_side": True}]
