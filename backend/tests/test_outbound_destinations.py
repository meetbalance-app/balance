"""Where a saved address may send the server: Apprise channels and the Ollama address (#1768, #1730).

Both are typed by the owner and fetched by the server later. A save is refused (422) when the
address points into 169.254.0.0/16 (or its IPv6 counterpart fe80::/10), or at this app itself —
loopback, or the unspecified address that reaches the same host, on the backend's or the
frontend's port. A name is resolved and every address it gives is judged. A local Ollama on its
own port and one on the LAN stay allowed. The Ollama base address carries no query or fragment,
since the path the client appends would land inside it.

#1993: a metadata service outside link-local (100.100.100.200, fd00:ec2::254) is refused, and so is
an IPv6 address that carries one of the refused IPv4 addresses (NAT64, 6to4, IPv4-compatible); the
ranges around them stay allowed. An Apprise URL is judged on the host Apprise connects to, which
after a second '@' is not the host the URL's own parse finds. A channel and a web push follow no
redirect: the address a 3xx names was never judged.

#2104: a Teredo address (2001::/32, its server and its client) and the NAT64 local-use prefix
(64:ff9b:1::/48) lead to an IPv4 address too. A channel target is one Apprise URL, since Apprise
sends to every URL it splits a target into, and a key file Apprise downloads is judged too.
"""

from __future__ import annotations

import base64
import ipaddress
import os
import socket
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.push_subscription import PushSubscription
from app.services import llm_providers, push_notifications
from app.services import notification_channels as channel_service
from app.services.llm_providers import _ollama_base
from app.services.outbound_destination import (
    RefusedDestination,
    check_address,
    check_apprise_target,
    check_destination,
)

# A neighbour on the local network: the case these tests are about, not a host of ours.
_LAN = "192.168.1.20"  # balance:allow-host

# Names the test resolves itself, so no lookup leaves the machine.
_NAMES = {
    "metadata.example.test": ["169.254.169.254"],
    "self.example.test": ["127.0.0.1"],
    "dual.example.test": ["192.0.2.30", "169.254.10.10"],  # balance:allow-host — synthetic
    "ollama.lan.example.test": [_LAN],
    "hooks.example.test": ["203.0.113.10"],
    "nat64.example.test": ["64:ff9b::a9fe:a9fe"],
    "teredo.example.test": ["2001:0:cb00:710a::5601:5601"],
}

# Every address #1993 names, as a host in a URL: a metadata service outside link-local, and
# 169.254.169.254 (or 100.100.100.200) inside an IPv6 form that leads to it.
WRAPPED_AND_METADATA = [
    "100.100.100.200",
    "[fd00:ec2::254]",
    "[64:ff9b::a9fe:a9fe]",
    "[64:ff9b::6464:64c8]",
    "[2002:a9fe:a9fe::]",
    "[::a9fe:a9fe]",
    "[::169.254.169.254]",
    "nat64.example.test",
    # #2104: the NAT64 local-use prefix, and a Teredo address's server and (inverted) client.
    "[64:ff9b:1::a9fe:a9fe]",
    "[64:ff9b:1::6464:64c8]",
    "[2001:0:a9fe:a9fe::]",
    "[2001:0:cb00:710a::5601:5601]",
    "teredo.example.test",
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
        if name == "localhost" or name.isdigit() or _is_literal(name):
            return real(host, port, *args, **kwargs)  # answered on this machine, no lookup
        raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)


# (address, allowed) — an Ollama server address as the settings screen saves it.
OLLAMA_TABLE = [
    ("http://127.0.0.1:11434", True),
    ("http://localhost:11434", True),
    (f"http://{_LAN}:11434", True),
    ("http://ollama.lan.example.test:11434", True),
    ("https://hooks.example.test/ollama", True),
    ("http://unknown-host.example.test:11434", True),
    ("http://169.254.169.254/", False),
    ("http://169.254.169.254:11434", False),
    ("http://2852039166/", False),
    ("http://[fe80::1]:11434", False),
    ("http://[fe80::1%25eth9]:11434", False),
    ("http://[::ffff:169.254.169.254]/", False),
    ("http://metadata.example.test/", False),
    ("http://dual.example.test:11434", False),
    ("http://127.0.0.1:8000", False),
    ("http://localhost:8000/api/v1", False),
    ("http://127.0.0.1:3000", False),
    ("http://127.0.0.2:3000", False),
    ("http://[::1]:8000", False),
    ("http://0.0.0.0:3000", False),
    ("http://self.example.test:8000", False),
    (f"http://{_LAN}:11434/?", False),
    (f"http://{_LAN}:11434#", False),
    *((f"http://{host}/", False) for host in WRAPPED_AND_METADATA),
    # Loopback on a port none of this app's services listens on, and the ranges around the two
    # metadata addresses (a Tailscale host, a LAN host), stay allowed (#1993's recorded choice).
    ("http://127.0.0.1:9443", True),
    ("http://100.100.100.201:11434", True),  # balance:allow-host — beside the metadata host
    ("http://[fd00:ec2::253]:11434", True),  # balance:allow-host — beside the metadata host
    ("http://[64:ff9b::cb00:710a]:11434", True),
    ("http://[2002:cb00:710a::]:11434", True),
    ("http://[64:ff9b:1::cb00:710a]:11434", True),
    ("http://[2001:0:cb00:710a::39cc:9bf8]:11434", True),
]

# #2104: Apprise splits a target on commas, spaces and line breaks and sends to every URL in it,
# and it skips text before a URL; the check judged the target as one string.
SEVERAL_URLS = [
    "json://203.0.113.10/,json://127.0.0.1:8000/",
    "json://hooks.example.test/hook,json://169.254.169.254/latest/",
    "json://hooks.example.test/hook json://169.254.169.254/latest/",
    "json://hooks.example.test/hook\njson://169.254.169.254/latest/",
    "json://hooks.example.test/a, json://hooks.example.test/b",
    "http:x json://169.254.169.254/",
]

# #2104: fcm's `keyfile` is a file Apprise downloads when it is a web address, read as the plugin
# reads it: any case, after a ';', unquoted twice, its host after the first '@'.
FETCHED_KEYFILES = [
    "fcm://myproject/device1?keyfile=http://169.254.169.254/x.json",
    "fcm://p/d?keyfile=http://169.254.169.254/latest/meta-data/key.json",
    "fcm://myproject/device1?keyfile=https://127.0.0.1:8000/key.json",
    "fcm://myproject/device1?keyfile=http://metadata.example.test/key.json",
    "fcm://myproject/device1?KeyFile=http://169.254.169.254/x.json",
    "fcm://myproject/device1?mode=oauth2;keyfile=http://169.254.169.254/x.json",
    "fcm://myproject/device1?keyfile=http%253A%252F%252F169.254.169.254%252Fx.json",
    "fcm://myproject/device1?keyfile=http://a@169.254.169.254@203.0.113.10/x.json",
]

# (target URL, allowed) — an Apprise channel URL as the notifications screen saves it.
APPRISE_TABLE = [
    ("discord://webhook_id/webhook_token", True),
    ("json://hooks.example.test/hook", True),
    ("json://127.0.0.1:11434/hook", True),
    (f"json://{_LAN}:8080/hook", True),
    ("gotify://hooks.example.test/balance", True),
    ("json://169.254.169.254/", False),
    ("jsons://169.254.169.254/latest/meta-data", False),
    ("json://metadata.example.test/", False),
    ("json://127.0.0.1:8000/api/v1/system/config", False),
    ("json://localhost:3000/render/report-pdf", False),
    ("form://[::1]:8000/", False),
    ("mailto://alerts@127.0.0.1:3000", False),
    ("json://100.100.100.200/", False),
    ("json://[2002:a9fe:a9fe::]/", False),
    ("json://hook:secret@hooks.example.test/hook", True),
    # Apprise connects to the host after the FIRST '@', the URL's own parse names the last one.
    ("json://a@127.0.0.1:8000@203.0.113.10/", False),
    ("json://a@169.254.169.254@203.0.113.10/latest/", False),
    # Apprise also reads a host after more than two slashes, where the URL's own parse finds none.
    ("json:////169.254.169.254/", False),
    # The server a query names is reached on the port Apprise reads, here before the second '@'.
    ("mailto://a@203.0.113.10:3000@198.51.100.7?smtp=127.0.0.1", False),
    # A `port` in the query outranks the URL's own, and the plugin reads it as Python's int() does.
    ("json://127.0.0.1/?port=8000", False),
    ("json://127.0.0.1/?port=8_000", False),
    ("json://a@127.0.0.1@203.0.113.10/?port=8000", False),
    ("mailto://a@203.0.113.10?smtp=127.0.0.1&port=3000", False),
    ("json://127.0.0.1/?port=11434", True),
    *((target, False) for target in SEVERAL_URLS),
    # A comma that does not start another URL stays inside the one URL.
    ("json://hooks.example.test/hook?x=a,b", True),
    ("mailto://a@203.0.113.10?to=b@example.test,c@example.test", True),
    *((target, False) for target in FETCHED_KEYFILES),
    # A key file another scheme names is refused, and one on this machine (#2171); one elsewhere is not.
    ("fcm://myproject/device1?keyfile=ftp://203.0.113.10/key.json", False),
    ("fcm://myproject/device1?keyfile=https://hooks.example.test/key.json", True),
    ("fcm://myproject/device1?keyfile=/etc/balance/fcm-key.json", False),
    ("fcm://myproject/device1?keyfile=file:///etc/balance/fcm-key.json", False),
]

# Stored before the rule read the query's port: the send is refused before any connect.
QUERY_PORT_TARGETS = ["json://127.0.0.1/?port=8000", "mailto://a@203.0.113.10?smtp=127.0.0.1&port=3000"]

CONFIG = "/api/v1/system/config"
CHANNELS = "/api/v1/notifications/channels"
MODELS = "/api/v1/assistant/models"


@pytest.mark.asyncio
@pytest.mark.parametrize(("address", "allowed"), OLLAMA_TABLE)
async def test_the_ollama_address_is_judged_when_it_is_saved(
    client: AsyncClient, address: str, allowed: bool
) -> None:
    response = await client.put(CONFIG, json={"assistant_ollama_url": address})
    assert response.status_code == (200 if allowed else 422), response.text


@pytest.mark.asyncio
@pytest.mark.parametrize(("target", "allowed"), APPRISE_TABLE)
async def test_a_channel_address_is_judged_when_it_is_saved(
    client: AsyncClient, target: str, allowed: bool
) -> None:
    response = await client.post(CHANNELS, json={"name": "Channel", "target_url": target})
    assert response.status_code == (201 if allowed else 422), response.text


@pytest.mark.asyncio
async def test_a_channel_address_is_judged_when_it_is_changed(client: AsyncClient) -> None:
    created = await client.post(CHANNELS, json={"name": "Channel", "target_url": "json://hooks.example.test/hook"})
    assert created.status_code == 201, created.text
    channel_id = created.json()["id"]

    refused = await client.patch(f"{CHANNELS}/{channel_id}", json={"target_url": "json://169.254.169.254/"})
    assert refused.status_code == 422, refused.text
    kept = await client.patch(f"{CHANNELS}/{channel_id}", json={"target_url": f"json://{_LAN}/hook"})
    assert kept.status_code == 200, kept.text


@pytest.mark.asyncio
@pytest.mark.parametrize(("address", "allowed"), OLLAMA_TABLE)
async def test_the_model_list_asks_only_an_allowed_ollama_address(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, address: str, allowed: bool
) -> None:
    asked: list[str] = []

    async def list_models(provider: str, api_key: str) -> list[str]:
        asked.append(api_key)
        return ["llama3.1:latest"]

    monkeypatch.setattr(llm_providers, "list_models", list_models)
    response = await client.post(MODELS, json={"provider": "ollama", "api_key": address})

    if allowed:
        assert response.status_code == 200, response.text
        assert asked == [address]
    else:
        assert response.status_code == 422, response.text
        assert asked == [], "the server was asked before the address was judged"


@pytest.mark.parametrize("address", [f"http://{_LAN}:11434/?", f"http://{_LAN}:11434#", "http://h:11434/v1?x=1"])
def test_the_ollama_base_refuses_a_query_or_a_fragment(address: str) -> None:
    with pytest.raises(ValueError):
        _ollama_base(address)


@pytest.mark.parametrize(
    ("address", "base"),
    [
        (f"http://{_LAN}:11434/", f"http://{_LAN}:11434"),
        ("http://127.0.0.1:11434", "http://127.0.0.1:11434"),
        ("", llm_providers.OLLAMA_DEFAULT_URL),
    ],
)
def test_the_ollama_base_keeps_a_plain_address(address: str, base: str) -> None:
    assert _ollama_base(address) == base


def test_a_stored_ollama_address_with_a_query_turns_the_provider_off(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "ASSISTANT_PROVIDER", "ollama", raising=False)
    monkeypatch.setattr(settings, "ASSISTANT_MODEL", "llama3.1", raising=False)
    monkeypatch.setattr(settings, "ASSISTANT_OLLAMA_URL", f"http://{_LAN}:11434/?", raising=False)

    assert llm_providers.active_config() is None


@pytest.mark.asyncio
async def test_the_frontend_port_the_settings_name_is_the_apps_own(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An instance whose frontend is not on :3000 names its port in REPORT_PDF_RENDER_URL."""
    monkeypatch.setattr(
        get_settings(), "REPORT_PDF_RENDER_URL", "http://127.0.0.1:3010/render/report-pdf", raising=False
    )
    response = await client.post(CHANNELS, json={"name": "Channel", "target_url": "json://127.0.0.1:3010/"})
    assert response.status_code == 422, response.text


@pytest.mark.filterwarnings("ignore:'imghdr' is deprecated:DeprecationWarning")
@pytest.mark.parametrize("target", QUERY_PORT_TARGETS)
def test_a_stored_channel_is_judged_on_its_query_port_before_a_send(target: str, network_brake: list[str]) -> None:
    with pytest.raises(RefusedDestination, match="this app itself"):
        channel_service._send_to_apprise_url(target, title="Balance", body="One warning.")

    assert network_brake == [], "the send reached a port of this app"


def test_a_target_of_several_urls_is_refused_on_save() -> None:
    with pytest.raises(ValueError, match="one Apprise URL"):
        channel_service.validate_target_url("json://203.0.113.10/,json://127.0.0.1:8000/")


@pytest.mark.filterwarnings("ignore:'imghdr' is deprecated:DeprecationWarning")
@pytest.mark.parametrize("target", SEVERAL_URLS)
def test_a_stored_target_of_several_urls_is_refused_before_a_send(target: str, network_brake: list[str]) -> None:
    with pytest.raises(ValueError, match="one Apprise URL"):
        channel_service._send_to_apprise_url(target, title="Balance", body="One warning.")

    assert network_brake == [], "the send reached a URL the check never judged"


@pytest.mark.filterwarnings("ignore:'imghdr' is deprecated:DeprecationWarning")
def test_the_send_refuses_more_than_one_loaded_url_on_its_own(
    monkeypatch: pytest.MonkeyPatch, network_brake: list[str]
) -> None:
    """The second lock: what Apprise loaded is counted, whatever the check before it read."""
    monkeypatch.setattr(channel_service, "check_apprise_target", lambda _url: None)

    with pytest.raises(ValueError, match="one Apprise URL"):
        channel_service._send_to_apprise_url(
            "json://203.0.113.10/,json://127.0.0.1:8000/", title="Balance", body="One warning."
        )

    assert network_brake == [], "the send reached a URL the check never judged"


def test_a_key_file_on_the_metadata_address_is_refused() -> None:
    with pytest.raises(RefusedDestination, match="link-local"):
        check_apprise_target("fcm://myproject/device1?keyfile=http://169.254.169.254/x.json")


@pytest.mark.filterwarnings("ignore:'imghdr' is deprecated:DeprecationWarning")
@pytest.mark.parametrize("target", FETCHED_KEYFILES)
def test_a_stored_key_file_is_judged_before_a_send(target: str, network_brake: list[str]) -> None:
    with pytest.raises(RefusedDestination):
        channel_service._send_to_apprise_url(target, title="Balance", body="One warning.")

    assert network_brake == [], "the send downloaded a key file the check never judged"


@pytest.mark.parametrize("host", WRAPPED_AND_METADATA)
@pytest.mark.parametrize("port", ["", ":11434"])
def test_a_metadata_address_is_refused_in_every_form(host: str, port: str) -> None:
    with pytest.raises(RefusedDestination, match="link-local|metadata"):
        check_destination(f"https://{host}{port}/")


def test_the_nat64_local_use_prefix_is_judged_on_its_ipv4_address() -> None:
    with pytest.raises(RefusedDestination, match="link-local"):
        check_address("64:ff9b:1::a9fe:a9fe", 80)


# A Teredo server, a Teredo client and the NAT64 local-use prefix around 127.0.0.1.
@pytest.mark.parametrize("host", ["2001:0:7f00:1::", "2001:0:cb00:710a::80ff:fffe", "64:ff9b:1::7f00:1"])
def test_a_wrapped_loopback_on_the_apps_port_is_the_app_itself(host: str) -> None:
    with pytest.raises(RefusedDestination, match="this app itself"):
        check_address(host, 8000)
    check_address(host, 11434)


# ── No redirect after the check (#1993) ──────────────────────────────────────

#: Where the server below sends every request on: the metadata address, which no check judged.
_METADATA_URL = "http://169.254.169.254/latest/meta-data/"


class _Redirects(BaseHTTPRequestHandler):
    """A destination that passes the check and answers every POST with a 307 to `_METADATA_URL`."""

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.send_response(307)
        self.send_header("Location", _METADATA_URL)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *_args: object) -> None:
        return None


@pytest.fixture
def redirecting_port() -> Iterator[int]:
    """The port of a `_Redirects` server on loopback; the kernel picks it, so it is none of ours."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Redirects)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server.server_address[1]
    server.shutdown()
    server.server_close()
    thread.join()


@pytest.mark.filterwarnings("ignore:'imghdr' is deprecated:DeprecationWarning")
def test_a_channel_does_not_follow_a_redirect(
    redirecting_port: int, network_brake: list[str]
) -> None:
    # `redirect=yes` is the URL's own switch; it does not turn following back on.
    hook = f"json://127.0.0.1:{redirecting_port}/hook"
    for target in (hook, f"{hook}?redirect=yes"):
        with pytest.raises(RuntimeError, match="did not deliver"):
            channel_service._send_to_apprise_url(target, title="Balance", body="One warning.")

    assert network_brake == [], "the channel followed the redirect to the metadata address"


def _push_keys() -> dict[str, str]:
    """A browser's subscription keys: a P-256 public key and a 16-byte secret."""
    public = ec.generate_private_key(ec.SECP256R1()).public_key()
    point = public.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return {
        "p256dh": base64.urlsafe_b64encode(point).rstrip(b"=").decode(),
        "auth": base64.urlsafe_b64encode(os.urandom(16)).rstrip(b"=").decode(),
    }


@pytest.mark.asyncio
async def test_a_web_push_does_not_follow_a_redirect(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    redirecting_port: int,
    network_brake: list[str],
) -> None:
    from py_vapid import Vapid

    vapid = Vapid()
    vapid.generate_keys()
    monkeypatch.setattr(push_notifications, "_load_vapid", lambda: (vapid, "server-key"))
    db_session.add(
        PushSubscription(
            endpoint=f"http://127.0.0.1:{redirecting_port}/push/abc",
            keys=_push_keys(),
            user_agent="pytest",
            triggers="sync_error",
        )
    )
    await db_session.commit()

    sent, total = await push_notifications.send_push(
        db_session, "sync_error", title="Sync failed", body="b"
    )

    assert (sent, total) == (0, 1)
    assert network_brake == [], "the push followed the redirect to the metadata address"

@pytest.mark.parametrize(
    "host",
    [
        "64:ff9b::7f00:1",
        "64:ff9b::a00:1",
        "64:ff9b::a9fe:a9fe",
        "64:ff9b::6464:64c8",
    ]
)
def test_nat64_well_known_prefix_refused_under_public_only_if_embedded_ipv4_not_public(host: str) -> None:
    with pytest.raises(RefusedDestination):
        check_address(host, 443, public_only=True)

def test_nat64_well_known_prefix_allowed_under_public_only_if_embedded_ipv4_public() -> None:
    # 8.8.8.8 is public
    check_address("64:ff9b::808:808", 443, public_only=True)

def test_nat64_local_use_prefix_refused_under_public_only() -> None:
    with pytest.raises(RefusedDestination):
        check_address("64:ff9b:1::808:808", 443, public_only=True)
