"""The address the destination check judged is the address a send connects to (#2221, item 1).

The check resolved a name and judged what it got; the sender then resolved the name again when it
connected. A name whose server answers a public address to the first lookup and this machine's to
the next (DNS rebinding) passed the check and reached a refused address: an Apprise channel's
webhook, the Bluesky server a DID document names (the login, password and all) and a web push
endpoint. Every connect a send makes is now judged on the address it goes to.

The resolver below is the rebinding name: the check's own lookups get a public address, every other
lookup gets 127.0.0.1. The refused address is a loopback server of the test's own whose port the
settings name as one of this app's, so the suite's network brake lets the old code through to it.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import io
import ipaddress
import json
import os
import socket
import sys
import threading
from collections.abc import Iterator
from typing import Any
from urllib.parse import urlsplit

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.push_subscription import PushSubscription
from app.services import notification_channels as channel_service
from app.services import outbound_destination, push_notifications
from app.services.outbound_destination import RefusedDestination

pytestmark = pytest.mark.filterwarnings("ignore:'imghdr' is deprecated:DeprecationWarning")

#: What the rebinding name answers the check: a documentation address, nobody's.
_PUBLIC = "203.0.113.10"
#: A public address, for a destination held to public addresses only (SimpleFIN, #2344); the network
#: brake keeps every connect off it.
_GLOBAL = "34.120.0.10"


def _is_literal(name: str) -> bool:
    try:
        ipaddress.ip_address(name.split("%", 1)[0])
    except ValueError:
        return False
    return True


@pytest.fixture(autouse=True)
def rebinding(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every name answers the check's lookup with a public address and any other with 127.0.0.1;
    returns the names the sender looked up after the check."""
    real = socket.getaddrinfo
    after_the_check: list[str] = []

    def getaddrinfo(host: Any, port: Any, *args: Any, **kwargs: Any) -> Any:
        name = host.decode() if isinstance(host, bytes) else str(host)
        if name == "localhost" or _is_literal(name):
            return real(host, port, *args, **kwargs)  # answered on this machine, no lookup
        if sys._getframe(1).f_globals.get("__name__") == outbound_destination.__name__:
            address = _PUBLIC
        else:
            after_the_check.append(name)
            address = "127.0.0.1"
        return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (address, port or 0))]

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    return after_the_check


@pytest.fixture
def own_port(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[int, list[bytes]]]:
    """A loopback server on a port the settings name as this app's (the landing's), and what each
    connection to it sent. It answers nothing and closes, so a sender that got there fails."""
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("127.0.0.1", 0))
    server.listen()
    server.settimeout(0.2)
    port = server.getsockname()[1]
    received: list[bytes] = []
    stop = threading.Event()

    def serve() -> None:
        while not stop.is_set():
            try:
                conn, _ = server.accept()
            except OSError:
                continue
            with conn:
                conn.settimeout(1.0)
                try:
                    received.append(conn.recv(65536))
                except OSError:
                    received.append(b"")

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    monkeypatch.setattr(get_settings(), "LANDING_PORT", port, raising=False)
    yield port, received
    stop.set()
    thread.join()
    server.close()


def test_a_channel_whose_name_rebinds_after_the_check_does_not_reach_this_app(
    own_port: tuple[int, list[bytes]], rebinding: list[str], network_brake: list[str]
) -> None:
    port, received = own_port
    target = f"json://hooks.rebind.example.test:{port}/hook"
    outbound_destination.check_apprise_target(target)  # the check alone sees the public address

    with pytest.raises(Exception) as caught:
        channel_service._send_to_apprise_url(target, title="Balance", body="One warning.")

    assert received == [], "the webhook was posted to the address the name rebound to"
    assert isinstance(caught.value, RefusedDestination) and "this app itself" in str(caught.value)
    assert rebinding == ["hooks.rebind.example.test"], "the sender did not look the name up again"
    assert network_brake == []


@pytest.fixture
def did_pages(monkeypatch: pytest.MonkeyPatch) -> dict[str, dict[str, Any]]:
    """Bluesky's handle and DID lookups, answered inside requests; any other host is connected to."""
    import requests
    from requests.adapters import HTTPAdapter
    from requests.structures import CaseInsensitiveDict

    pages: dict[str, dict[str, Any]] = {}
    real_send = HTTPAdapter.send

    def send(self: HTTPAdapter, request: Any, *args: Any, **kwargs: Any) -> Any:
        parts = urlsplit(request.url)
        if parts.hostname not in pages:
            return real_send(self, request, *args, **kwargs)
        page = pages[parts.hostname].get(parts.path)
        response = requests.Response()
        response.status_code = 404 if page is None else 200
        response.headers = CaseInsensitiveDict({"Content-Type": "application/json"})
        response.raw = io.BytesIO(json.dumps(page or {}).encode())
        response.url, response.request, response.encoding = request.url, request, "utf-8"
        return response

    monkeypatch.setattr(HTTPAdapter, "send", send)
    return pages


def test_the_bluesky_server_whose_name_rebinds_after_the_check_gets_no_login(
    own_port: tuple[int, list[bytes]], did_pages: dict[str, dict[str, Any]], network_brake: list[str]
) -> None:
    port, received = own_port
    did_pages["public.api.bsky.app"] = {"/xrpc/com.atproto.identity.resolveHandle": {"did": "did:plc:balance"}}
    did_pages["plc.directory"] = {
        "/did:plc:balance": {
            "service": [
                {
                    "id": "#atproto_pds",
                    "type": "AtprotoPersonalDataServer",
                    "serviceEndpoint": f"https://pds.rebind.example.test:{port}",  # Apprise 2 asks https only
                }
            ]
        }
    }

    with pytest.raises(Exception) as caught:
        channel_service._send_to_apprise_url("bsky://balance@app-password", title="Balance", body="One warning.")

    assert received == [], "the login and its password went to the address the name rebound to"
    assert isinstance(caught.value, RefusedDestination) and "this app itself" in str(caught.value)
    assert network_brake == []


def _push_keys() -> dict[str, str]:
    public = ec.generate_private_key(ec.SECP256R1()).public_key()
    point = public.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return {
        "p256dh": base64.urlsafe_b64encode(point).rstrip(b"=").decode(),
        "auth": base64.urlsafe_b64encode(os.urandom(16)).rstrip(b"=").decode(),
    }


async def test_a_push_endpoint_whose_name_rebinds_after_the_check_is_not_posted_to(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    own_port: tuple[int, list[bytes]],
    network_brake: list[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    from py_vapid import Vapid

    port, received = own_port
    vapid = Vapid()
    vapid.generate_keys()
    monkeypatch.setattr(push_notifications, "_load_vapid", lambda: (vapid, "server-key"))
    db_session.add(
        PushSubscription(
            endpoint=f"http://push.rebind.example.test:{port}/push/secret-token",
            keys=_push_keys(),
            user_agent="pytest",
            triggers="sync_error",
        )
    )
    await db_session.commit()

    sent, total = await push_notifications.send_push(db_session, "sync_error", title="Sync failed", body="b")

    assert (sent, total) == (0, 1)
    assert received == [], "the push was posted to the address the name rebound to"
    assert "RefusedDestination" in caplog.text
    assert "secret-token" not in caplog.text
    assert network_brake == []


def test_a_connect_outside_a_send_is_not_judged(own_port: tuple[int, list[bytes]]) -> None:
    """The backend's own calls to this machine (the PDF renderer, a local Ollama) are no send."""
    port, received = own_port
    with socket.create_connection(("127.0.0.1", port), timeout=2) as conn:
        conn.sendall(b"ping")

    with outbound_destination.connections_judged() as refused, pytest.raises(
        RefusedDestination, match="this app itself"
    ) as caught:
        socket.create_connection(("127.0.0.1", port), timeout=2)

    assert refused == [caught.value]
    assert str(port) in str(caught.value) and "127.0.0.1" not in str(caught.value)


def test_a_datagram_in_a_send_is_judged_too(own_port: tuple[int, list[bytes]]) -> None:
    port, _received = own_port
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
        udp.sendto(b"outside a send", ("127.0.0.1", port))
        with outbound_destination.connections_judged(), pytest.raises(RefusedDestination, match="this app itself"):
            udp.sendto(b"inside a send", ("127.0.0.1", port))


def test_a_name_the_check_cannot_resolve_is_refused_at_the_connect(
    own_port: tuple[int, list[bytes]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The check's lookup fails (NXDOMAIN, SERVFAIL) while the connect's own lookup, made in C,
    answers this machine: a name that cannot be judged is refused, not let through."""
    port, _received = own_port
    stub = socket.getaddrinfo

    def getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
        if sys._getframe(1).f_globals.get("__name__") == outbound_destination.__name__:
            raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")
        return stub(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(2)
        with outbound_destination.connections_judged() as refused, pytest.raises(RefusedDestination) as caught:
            sock.connect(("localhost", port))

    assert refused == [caught.value]
    assert "localhost" not in str(caught.value)


def test_a_bytes_host_in_a_send_is_judged_as_the_address_it_names(own_port: tuple[int, list[bytes]]) -> None:
    port, _received = own_port
    with (
        socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp,
        outbound_destination.connections_judged() as refused,
        pytest.raises(RefusedDestination, match="this app itself") as caught,
    ):
        udp.sendto(b"inside a send", (b"127.0.0.1", port))

    assert refused == [caught.value]


# ── Every other sender of #1779 (#2241, item 1) ──────────────────────────────
# The Ollama server, SimpleFIN Bridge and the mail server were judged once and then connected to
# by name, which looked the name up again. The two on httpx run on the event loop the service
# runs: uvicorn picks uvloop when it is installed (uvicorn[standard]), and uvloop resolves and
# connects in libuv, where no audit hook sees it. Each of their cases runs on both loops, on
# `localhost`, a name libuv finds this machine for as well.

_LOOPS = ("asyncio", "uvloop")


def _run(loop: str, coro: Any) -> Any:
    if loop == "uvloop":
        import uvloop

        return uvloop.run(coro)
    # Not `asyncio.run`: the suite's loop policy hands out the service's uvloop (#2266).
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        return runner.run(coro)


@pytest.mark.parametrize("loop", _LOOPS)
def test_each_case_runs_on_the_loop_it_names(loop: str) -> None:
    async def running() -> str:
        return type(asyncio.get_running_loop()).__module__

    assert _run(loop, running()).startswith(loop)


@pytest.fixture
def rebinding_after_the_first(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Each name answers its first lookup (the check's) with a public address and every later one
    with 127.0.0.1; returns the names looked up, in order."""
    real = socket.getaddrinfo
    lookups: list[str] = []

    def getaddrinfo(host: Any, port: Any, *args: Any, **kwargs: Any) -> Any:
        name = host.decode() if isinstance(host, bytes) else str(host)
        if _is_literal(name):
            return real(host, port, *args, **kwargs)
        address = _PUBLIC if name not in lookups else "127.0.0.1"
        lookups.append(name)
        return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (address, port or 0))]

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    return lookups


async def _ask_ollama(call: str, base: str) -> Any:
    from app.services import llm_providers

    messages = [{"role": "user", "content": "q"}]
    if call == "chat":
        return await llm_providers.chat_completion("ollama", base, "llama3.1", system="s", messages=messages)
    if call == "models":
        return await llm_providers.list_models("ollama", base)
    return [
        chunk
        async for chunk in llm_providers.stream_completion("ollama", base, "llama3.1", system="s", messages=messages)
    ]


@pytest.mark.parametrize("loop", _LOOPS)
@pytest.mark.parametrize("call", ["chat", "models", "stream"])
def test_an_ollama_server_whose_name_rebinds_after_the_check_is_not_asked(
    call: str,
    loop: str,
    own_port: tuple[int, list[bytes]],
    rebinding_after_the_first: list[str],
    network_brake: list[str],
) -> None:
    port, received = own_port

    with pytest.raises(RefusedDestination, match="this app itself"):
        _run(loop, _ask_ollama(call, f"http://localhost:{port}"))

    assert received == [], "the prompt went to the address the name rebound to"
    assert rebinding_after_the_first == ["localhost", "localhost"], "not the check's lookup and one more"
    assert network_brake == []


@pytest.mark.parametrize("loop", _LOOPS)
@pytest.mark.parametrize("call", ["claim", "accounts"])
def test_simplefin_whose_name_rebinds_after_the_check_is_not_spoken_to(
    call: str,
    loop: str,
    own_port: tuple[int, list[bytes]],
    rebinding_after_the_first: list[str],
    monkeypatch: pytest.MonkeyPatch,
    network_brake: list[str],
) -> None:
    from app.services import simplefin

    port, received = own_port
    # SimpleFIN wants a public address on the check (#2344); a documentation range is not one.
    monkeypatch.setitem(globals(), "_PUBLIC", _GLOBAL)
    monkeypatch.setattr(simplefin, "BRIDGE_HOSTS", frozenset({"localhost"}))
    monkeypatch.setattr(simplefin, "BRIDGE_PORT", port)
    base = f"https://localhost:{port}/simplefin"

    with pytest.raises(simplefin.SimpleFinError) as caught:
        if call == "claim":
            _run(loop, simplefin.claim(base64.b64encode(f"{base}/claim/setup-secret".encode()).decode()))
        else:
            _run(loop, simplefin.fetch_accounts(f"https://user:access-secret@{base.removeprefix('https://')}"))

    assert received == [], "the credentials' handshake went to the address the name rebound to"
    assert caught.value.code == simplefin.DESTINATION_REFUSED
    assert "this app itself" in str(caught.value) and "secret" not in str(caught.value)
    assert network_brake == []


@pytest.mark.parametrize("loop", _LOOPS)
@pytest.mark.parametrize("call", ["claim", "accounts"])
def test_simplefin_whose_name_rebinds_to_loopback_on_any_port_is_not_spoken_to(
    call: str,
    loop: str,
    own_port: tuple[int, list[bytes]],
    rebinding_after_the_first: list[str],
    monkeypatch: pytest.MonkeyPatch,
    network_brake: list[str],
) -> None:
    """#2344: SimpleFIN Bridge is on the internet, so a connect to a non-public address is refused
    on any port, not only on this app's own: here the server's port is no longer one of them."""
    from app.services import simplefin

    port, received = own_port
    monkeypatch.setattr(get_settings(), "LANDING_PORT", 1, raising=False)
    monkeypatch.setitem(globals(), "_PUBLIC", _GLOBAL)
    monkeypatch.setattr(simplefin, "BRIDGE_HOSTS", frozenset({"localhost"}))
    monkeypatch.setattr(simplefin, "BRIDGE_PORT", port)
    base = f"https://localhost:{port}/simplefin"

    with pytest.raises(simplefin.SimpleFinError) as caught:
        if call == "claim":
            _run(loop, simplefin.claim(base64.b64encode(f"{base}/claim/setup-secret".encode()).decode()))
        else:
            _run(loop, simplefin.fetch_accounts(f"https://user:access-secret@{base.removeprefix('https://')}"))

    assert received == [], "the credentials' handshake went to the address the name rebound to"
    assert caught.value.code == simplefin.DESTINATION_REFUSED
    assert "not a public internet address" in str(caught.value) and "secret" not in str(caught.value)
    assert network_brake == []


@pytest.fixture
def ollama_server(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[int, list[bytes]]]:
    """An Ollama on loopback, on a port that is not this app's, reached by the name
    `ollama.example.test`; what each request to it said."""
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("127.0.0.1", 0))
    server.listen()
    server.settimeout(0.2)
    received: list[bytes] = []
    stop = threading.Event()
    body = json.dumps({"models": [{"name": "llama3.1"}]}).encode()

    def serve() -> None:
        while not stop.is_set():
            try:
                conn, _ = server.accept()
            except OSError:
                continue
            with conn:
                conn.settimeout(1.0)
                received.append(conn.recv(65536))
                conn.sendall(
                    b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\n"
                    + f"Content-Length: {len(body)}\r\n\r\n".encode()
                    + body
                )

    real = socket.getaddrinfo

    def getaddrinfo(host: Any, port: Any, *args: Any, **kwargs: Any) -> Any:
        if host in ("ollama.example.test", b"ollama.example.test"):
            return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("127.0.0.1", port or 0))]
        return real(host, port, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    yield server.getsockname()[1], received
    stop.set()
    thread.join()
    server.close()


@pytest.mark.parametrize("loop", _LOOPS)
def test_a_name_the_check_allows_is_still_reached_under_its_own_name(
    loop: str, ollama_server: tuple[int, list[bytes]], network_brake: list[str]
) -> None:
    """The connect goes to the address judged; the request still names the server it asks."""
    port, received = ollama_server

    assert _run(loop, _ask_ollama("models", f"http://ollama.example.test:{port}")) == ["llama3.1"]
    assert len(received) == 1 and f"Host: ollama.example.test:{port}".encode() in received[0]
    assert network_brake == []


@pytest.fixture
def mail_server(monkeypatch: pytest.MonkeyPatch, own_port: tuple[int, list[bytes]]) -> list[bytes]:
    """`SMTP_HOST` is a rebinding name on the test's own server's port; what that server received."""
    port, received = own_port
    settings = get_settings()
    for name, value in (
        ("SMTP_HOST", "smtp.rebind.example.test"),
        ("SMTP_PORT", port),
        ("SMTP_USER", ""),
        ("SMTP_PASS", ""),
        ("ALERT_EMAIL_TO", "owner@example.test"),
        ("ALERT_EMAIL_ENABLED", True),
    ):
        monkeypatch.setattr(settings, name, value, raising=False)
    return received


async def _send_mail(sender: str, db_session: AsyncSession) -> None:
    from datetime import UTC, datetime

    from app.schemas.dashboard import Alert
    from app.services import email_alerts, report_mailer, waitlist

    if sender == "alert":
        alerts = [Alert(id="a1", kind="sync_error", severity="critical", label="Bank", message="Sync failed.")]
        await email_alerts.send_alert_email(db_session, alerts=alerts)
    elif sender == "report":
        await report_mailer.send_report_email(
            recipient_email="reader@example.test",
            report_name="Monthly",
            generated_at=datetime(2026, 9, 1, tzinfo=UTC),
            custom_message=None,
            attachment_name="monthly.pdf",
            pdf_bytes=b"%PDF-1.4",
        )
    else:
        mail = waitlist.Outgoing(
            to="reader@example.test", subject="Confirm", before=("Hello.",), action=None, after=(),
            unsubscribe_url="https://meetbalance.app/api/v1/waitlist/unsubscribe?token=1.x", locale="en",
        )
        try:
            await waitlist.send([mail])
        except waitlist.MailNotSent as exc:
            assert isinstance(exc.__cause__, RefusedDestination)
            raise exc.__cause__ from None


@pytest.mark.parametrize("sender", ["alert", "report", "waitlist"])
async def test_a_mail_server_whose_name_rebinds_after_the_check_is_not_spoken_to(
    sender: str,
    db_session: AsyncSession,
    mail_server: list[bytes],
    rebinding: list[str],
    network_brake: list[str],
) -> None:
    with pytest.raises(RefusedDestination, match="this app itself"):
        await _send_mail(sender, db_session)

    assert mail_server == [], "the mail server's conversation went to the address the name rebound to"
    assert rebinding == ["smtp.rebind.example.test"]
    assert network_brake == []


def test_a_refusal_the_client_swallows_is_what_the_send_raises(own_port: tuple[int, list[bytes]]) -> None:
    """A client that catches the refusal and carries on (an async one wraps it in a group) still
    ends the send with it."""
    port, _received = own_port
    with (
        pytest.raises(RefusedDestination, match="this app itself"),
        outbound_destination.judged_send(),
        contextlib.suppress(ValueError),
    ):
        socket.create_connection(("127.0.0.1", port), timeout=2)
