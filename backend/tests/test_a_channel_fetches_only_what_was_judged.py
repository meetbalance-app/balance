"""What an Apprise channel makes the server fetch is judged too, not only its host (#2141).

Beside the host a channel URL names, an Apprise plugin downloads files its query names and sends to
an address such a file names. Four places reached an address the destination check never judged:

1. A file the query names other than fcm's key file: a `template=` (discord, slack, telegram,
   workflows), vapid's `subfile=`, an email's PGP key (`pgppub=`, `pgpkey=`, `pgpprv=`).
2. A redirect on such a download: the plugin's own redirect switch was off, the file's was not.
3. fcm's signed token request, which goes to the `token_uri` written inside the key file.
4. A server the query names after a ';', which Apprise splits a query on as it does on '&'.

And since #2188:

5. A web push channel (`vapid://`): Apprise 2.x posts to the endpoint its subscription file names.
   It is refused before Apprise makes the plugin, so neither file is ever loaded.
6. Matrix's server discovery: `matrixs://` asks the host's `.well-known` file for its homeserver
   and goes there. The send turns discovery off, so a channel asks only the server it names.
7. Bluesky's DID resolution: `bsky://` logs in, password and all, at the server a DID document
   names (`serviceEndpoint`), and a `did:web` document is fetched from the DID's own host. The
   send judges every request the plugin makes before it is made.

And since #2171 (item 12):

8. A file on this machine the query names (`template=`, `keyfile=`, `subfile=`, `pgppub=`, ...):
   Apprise read it as the service's user and sent on what it held. Refused before Apprise makes the
   plugin; a provider's template name (sendgrid, onesignal, ...) is no file and passes.
"""

from __future__ import annotations

import base64
import io
import ipaddress
import json
import os
import socket
import threading
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from httpx import AsyncClient

from app.services import notification_channels as channel_service
from app.services.outbound_destination import RefusedDestination, check_apprise_target

# Apprise loads every plugin on first use, and one imports `imghdr`; the ini filter that makes
# first-party deprecations errors matches the module prefix `app`, which `apprise` shares.
pytestmark = pytest.mark.filterwarnings("ignore:'imghdr' is deprecated:DeprecationWarning")

# Names the test resolves itself, so no lookup leaves the machine.
_NAMES = {
    "hooks.example.test": ["203.0.113.10"],
    "metadata.example.test": ["169.254.169.254"],
    "matrix.example.test": ["203.0.113.20"],
    "pds.example.test": ["203.0.113.30"],
}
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
        if name == "localhost" or name.isdigit() or _is_literal(name):
            return real(host, port, *args, **kwargs)  # answered on this machine, no lookup
        raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)


# ── 1. Every file a plugin downloads ─────────────────────────────────────────

# A file the query names, read as the plugin reads it: any case, after a ';', unquoted twice.
FETCHED_FILES = [
    "discord://1234/abcd?template=http://169.254.169.254/t.json",
    "slack://T1JJ3T3L2/A1BRTD4JD/TIiajkdnlazkcOXrIdevi7FQ?template=http://169.254.169.254/t.json",
    "tgram://123456789:abcdefg_hijklmnop/12315544?template=http://169.254.169.254/t.json",
    "workflow://host:443/workflow1/signature?template=http://169.254.169.254/t.json",
    "vapid://user@hooks.example.test/sub?subfile=http://169.254.169.254/s.json",
    "vapid://user@hooks.example.test/sub?keyfile=https://127.0.0.1:8000/k.pem",
    "mailto://a@203.0.113.10?pgp=yes&pgppub=http://169.254.169.254/k.asc",
    "mailto://a@203.0.113.10?pgpkey=http://metadata.example.test/k.asc",
    "mailto://a@203.0.113.10?pgpprv=http://169.254.169.254/k.asc",
    "discord://1234/abcd?Template=http://169.254.169.254/t.json",
    "discord://1234/abcd?x=1;template=http://169.254.169.254/t.json",
    "discord://1234/abcd?template=http%253A%252F%252F169.254.169.254%252Ft.json",
    "discord://1234/abcd?template=ftp://203.0.113.10/t.json",
]


@pytest.mark.parametrize("target", FETCHED_FILES)
def test_every_file_a_plugin_downloads_is_judged(target: str) -> None:
    with pytest.raises(RefusedDestination):
        check_apprise_target(target)


@pytest.mark.parametrize(
    "target",
    [
        "discord://1234/abcd?template=https://hooks.example.test/t.json",
        "mailto://a@203.0.113.10?pgp=yes&pgppub=https://hooks.example.test/key.asc",
    ],
)
def test_a_file_elsewhere_passes(target: str) -> None:
    check_apprise_target(target)


@pytest.mark.asyncio
@pytest.mark.parametrize("target", FETCHED_FILES)
async def test_a_channel_naming_such_a_file_is_refused_on_save(client: AsyncClient, target: str) -> None:
    response = await client.post(CHANNELS, json={"name": "Channel", "target_url": target})
    assert response.status_code == 422, response.text


def test_a_stored_template_is_judged_before_a_send(network_brake: list[str]) -> None:
    with pytest.raises(RefusedDestination, match="link-local"):
        channel_service._send_to_apprise_url(FETCHED_FILES[0], title="Balance", body="One warning.")

    assert network_brake == [], "the send downloaded a template the check never judged"


# ── 2. No redirect on a download ─────────────────────────────────────────────

#: Where the server below sends every request on: the metadata address, which no check judged.
_METADATA_URL = "http://169.254.169.254/latest/meta-data/key.json"


class _Redirects(BaseHTTPRequestHandler):
    """A file host that passes the check and answers every request with a 307 to `_METADATA_URL`."""

    def _redirect(self) -> None:
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.send_response(307)
        self.send_header("Location", _METADATA_URL)
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_GET = do_POST = _redirect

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


@pytest.fixture
def vapid_key(tmp_path: Path) -> Path:
    """A vapid private key on this machine, so a send would go on to load the subscriptions."""
    key = tmp_path / "vapid.pem"
    key.write_bytes(
        ec.generate_private_key(ec.SECP256R1()).private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return key


# A file each plugin downloads from the redirecting host; `redirect=yes` on the channel's own URL is
# the plugin's switch, not the file's. A vapid channel downloads none: it is refused (section 5).
DOWNLOADS = [
    "fcm://myproject/device1?keyfile=http://127.0.0.1:{port}/key.json",
    "fcm://myproject/device1?keyfile=http://127.0.0.1:{port}/key.json&redirect=yes",
    "discord://1234/abcd?template=http://127.0.0.1:{port}/template.json",
]


@pytest.mark.parametrize("target", DOWNLOADS)
def test_a_download_does_not_follow_a_redirect(
    target: str, redirecting_port: int, network_brake: list[str]
) -> None:
    with pytest.raises(RuntimeError, match="did not deliver"):
        channel_service._send_to_apprise_url(
            target.format(port=redirecting_port), title="Balance", body="One warning."
        )

    assert network_brake == [], "the download followed the redirect to the metadata address"


def test_a_file_that_asks_to_follow_a_redirect_is_refused(
    redirecting_port: int, network_brake: list[str]
) -> None:
    """The file's own `redirect=yes` (its URL quoted inside the channel's) would outrank the default."""
    keyfile = f"http%3A%2F%2F127.0.0.1%3A{redirecting_port}%2Fkey.json%3Fredirect%3Dyes"
    with pytest.raises(RefusedDestination, match="redirect"):
        channel_service._send_to_apprise_url(
            f"fcm://myproject/device1?keyfile={keyfile}", title="Balance", body="One warning."
        )

    assert network_brake == [], "the download followed the redirect to the metadata address"


# ── 3. fcm's token request goes where the key file says ─────────────────────


class _TokenServer(BaseHTTPRequestHandler):
    """A token endpoint that passes the check: it counts the requests and refuses each one."""

    asked: list[str] = []

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.asked.append(self.path)
        self.send_response(500)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *_args: object) -> None:
        return None


@pytest.fixture
def token_port() -> Iterator[int]:
    _TokenServer.asked = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _TokenServer)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server.server_address[1]
    server.shutdown()
    server.server_close()
    thread.join()


class _KeyFile(BaseHTTPRequestHandler):
    """A file host that passes the check and hands out `body`: a key file on this machine is
    refused (section 8), so the key comes as a download."""

    body = b""

    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(self.body)))
        self.end_headers()
        self.wfile.write(self.body)

    def log_message(self, *_args: object) -> None:
        return None


@pytest.fixture
def key_file() -> Iterator[Callable[[str], str]]:
    """Serves a service-account key file for project `myproject`, as Google hands one out, that
    names `token_uri`; gives the address the channel downloads it from."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _KeyFile)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def serve(token_uri: str) -> str:
        private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
        _KeyFile.body = json.dumps(
            {
                "type": "service_account",
                "project_id": "myproject",
                "private_key_id": "k1",
                "private_key": private_key.decode(),
                "client_email": "balance@myproject.iam.gserviceaccount.test",
                "token_uri": token_uri,
            }
        ).encode()
        return f"http://127.0.0.1:{server.server_address[1]}/key.json"

    yield serve
    server.shutdown()
    server.server_close()
    thread.join()


@pytest.mark.parametrize(
    ("token_uri", "rule"),
    [
        ("http://169.254.169.254/token", "link-local"),
        ("http://metadata.example.test/token", "link-local"),
        ("http://127.0.0.1:8000/api/v1/token", "this app itself"),
        # requests ends the host at a backslash, urlsplit reads past it: judged as requests reads it.
        ("http://169.254.169.254\\@203.0.113.10/token", "link-local"),
        ("http://169.254.169.254\\.x/token", "link-local"),
        ("http://127.0.0.1:8000\\@hooks.example.test/token", "this app itself"),
    ],
)
def test_a_key_file_naming_a_refused_token_address_is_refused_before_the_request(
    key_file: Callable[[str], str], token_uri: str, rule: str, network_brake: list[str]
) -> None:
    key_url = key_file(token_uri)

    with pytest.raises(RefusedDestination, match=rule):
        channel_service._send_to_apprise_url(
            f"fcm://myproject/device1?keyfile={key_url}", title="Balance", body="One warning."
        )

    assert network_brake == [], "the signed token request went to an address the check refuses"


def test_an_allowed_token_address_is_asked(
    key_file: Callable[[str], str], token_port: int, network_brake: list[str]
) -> None:
    key_url = key_file(f"http://127.0.0.1:{token_port}/token")

    with pytest.raises(RuntimeError, match="did not deliver"):
        channel_service._send_to_apprise_url(
            f"fcm://myproject/device1?keyfile={key_url}", title="Balance", body="One warning."
        )

    assert _TokenServer.asked == ["/token"]


@pytest.mark.parametrize("switch", ["", "&redirect=yes"])
def test_the_token_request_does_not_follow_a_redirect(
    key_file: Callable[[str], str], redirecting_port: int, switch: str, network_brake: list[str]
) -> None:
    key_url = key_file(f"http://127.0.0.1:{redirecting_port}/token")

    with pytest.raises(RuntimeError, match="did not deliver"):
        channel_service._send_to_apprise_url(
            f"fcm://myproject/device1?keyfile={key_url}{switch}", title="Balance", body="One warning."
        )

    assert network_brake == [], "the token request followed the redirect to the metadata address"


# ── 4. A server the query names, read as Apprise reads the query ────────────

# Apprise splits a query on ';' as on '&', lower-cases the key and unquotes the value twice.
SERVERS_AS_APPRISE_READS_THEM = [
    "mailto://a@203.0.113.10?x=1;smtp=127.0.0.1&port=3000",
    "mailtos://a@203.0.113.10?x=1;SMTP=169.254.169.254",
    "mailto://a@203.0.113.10?smtp=127%252E0%252E0%252E1&port=3000",
    "xmpp://user:pass@203.0.113.10?x=1;xmpp=127.0.0.1:8000",
]


@pytest.mark.parametrize("target", SERVERS_AS_APPRISE_READS_THEM)
def test_a_server_the_query_names_is_judged_as_apprise_reads_it(target: str) -> None:
    with pytest.raises(RefusedDestination):
        check_apprise_target(target)


@pytest.mark.parametrize(
    "target",
    ["mailto://a@203.0.113.10?x=1;smtp=127.0.0.1&port=587", "mailto://a@203.0.113.10?x=1;smtp=198.51.100.7"],
)
def test_a_mail_server_elsewhere_passes(target: str) -> None:
    check_apprise_target(target)


@pytest.mark.asyncio
@pytest.mark.parametrize("target", SERVERS_AS_APPRISE_READS_THEM)
async def test_a_channel_naming_such_a_server_is_refused_on_save(client: AsyncClient, target: str) -> None:
    response = await client.post(CHANNELS, json={"name": "Channel", "target_url": target})
    assert response.status_code == 422, response.text


def test_a_stored_server_after_a_semicolon_is_judged_before_a_send(network_brake: list[str]) -> None:
    with pytest.raises(RefusedDestination, match="this app itself"):
        channel_service._send_to_apprise_url(
            SERVERS_AS_APPRISE_READS_THEM[0], title="Balance", body="One warning."
        )

    assert network_brake == [], "the mail went to a port of this app"


# ── 5. A web push channel is refused before anything loads (#2188) ──────────

# Where a vapid subscription file can send the push (Apprise 2.x posts to the endpoint written in
# it): this app's ports, the metadata address, and the backslash form requests reads as the first.
VAPID_ENDPOINTS = [
    "https://127.0.0.1:8000/x",
    "https://127.0.0.1:3000/x",
    "https://169.254.169.254/x",
    "https://169.254.169.254\\@203.0.113.10/x",
]


def _subscription(endpoint: str) -> dict[str, Any]:
    """One browser's web push subscription as a browser hands it out: its endpoint and its keys."""
    public = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    return {
        "endpoint": endpoint,
        "keys": {
            "p256dh": base64.urlsafe_b64encode(public).rstrip(b"=").decode(),
            "auth": base64.urlsafe_b64encode(os.urandom(16)).rstrip(b"=").decode(),
        },
    }


@pytest.mark.parametrize("endpoint", VAPID_ENDPOINTS)
def test_a_vapid_channel_is_refused_before_anything_loads(
    endpoint: str,
    tmp_path: Path,
    vapid_key: Path,
    network_brake: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from apprise.plugins.vapid import NotifyVapid

    made: list[object] = []
    make = NotifyVapid.__init__

    def recorded(self: Any, *args: Any, **kwargs: Any) -> None:
        made.append(self)
        make(self, *args, **kwargs)

    monkeypatch.setattr(NotifyVapid, "__init__", recorded)
    subfile = tmp_path / "subscriptions.json"
    subfile.write_text(json.dumps({"sub": _subscription(endpoint)}))

    with pytest.raises(RefusedDestination, match="web push"):
        channel_service._send_to_apprise_url(
            f"vapid://user@hooks.example.test/sub?keyfile={vapid_key}&subfile={subfile}&verify=no",
            title="Balance",
            body="One warning.",
        )

    assert made == [], "Apprise made the vapid plugin, which loads the key and the subscriptions"
    assert network_brake == [], "the push went to an address its subscription file names"


@pytest.mark.parametrize(
    "target",
    [
        "vapid://user@hooks.example.test/sub",
        "VAPID://user@hooks.example.test/sub?subfile=file:///etc/balance/subscriptions.json",
        "  Vapid://user@hooks.example.test/sub",
    ],
)
def test_a_vapid_target_is_refused_in_any_case(target: str) -> None:
    with pytest.raises(RefusedDestination, match="web push"):
        check_apprise_target(target)


@pytest.mark.asyncio
async def test_a_vapid_channel_is_refused_on_save_with_the_reason(client: AsyncClient) -> None:
    response = await client.post(
        CHANNELS, json={"name": "Channel", "target_url": "vapid://user@hooks.example.test/sub"}
    )
    assert response.status_code == 422, response.text
    assert "web push" in response.json()["detail"]


# ── 6. A server a channel discovers is never asked (#2188) ─────────────────


@pytest.fixture
def answered(monkeypatch: pytest.MonkeyPatch) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Hosts the test answers inside requests, a JSON page per path and 404 elsewhere, and the
    requests they got. Any other host goes to the real transport, where the network brake stands."""
    import requests
    from requests.adapters import HTTPAdapter
    from requests.structures import CaseInsensitiveDict

    pages: dict[str, dict[str, Any]] = {}
    asked: list[str] = []
    real_send = HTTPAdapter.send

    def send(self: HTTPAdapter, request: Any, *args: Any, **kwargs: Any) -> Any:
        parts = urlsplit(request.url)
        if parts.hostname not in pages:
            return real_send(self, request, *args, **kwargs)
        asked.append(f"{request.method} {parts.hostname}{parts.path}")
        page = pages[parts.hostname].get(parts.path)
        response = requests.Response()
        response.status_code = 404 if page is None else 200
        response.headers = CaseInsensitiveDict({"Content-Type": "application/json"})
        response.raw = io.BytesIO(json.dumps(page or {}).encode())
        response.url, response.request, response.encoding = request.url, request, "utf-8"
        return response

    monkeypatch.setattr(HTTPAdapter, "send", send)
    return pages, asked


# The homeserver a `.well-known` file names, which Apprise 1.13 also follows over http.
DISCOVERED_SERVERS = ["https://169.254.169.254", "https://127.0.0.1:8000", "http://127.0.0.1:3000"]


@pytest.mark.parametrize("server", DISCOVERED_SERVERS)
def test_a_matrix_channel_asks_only_the_server_its_url_names(
    server: str, answered: tuple[dict[str, dict[str, Any]], list[str]], network_brake: list[str]
) -> None:
    pages, asked = answered
    pages["matrix.example.test"] = {"/.well-known/matrix/client": {"m.homeserver": {"base_url": server}}}

    with pytest.raises(RuntimeError, match="did not deliver"):
        channel_service._send_to_apprise_url(
            "matrixs://user:pass@matrix.example.test/#balance?verify=no",
            title="Balance",
            body="One warning.",
        )

    assert network_brake == [], "the channel went to the server a .well-known file names"
    assert asked, "the channel's own server was never asked"
    assert all(" matrix.example.test/_matrix/" in request for request in asked), asked


# ── 7. Bluesky asks only addresses that were judged (#2188) ─────────────────

_HANDLE = "/xrpc/com.atproto.identity.resolveHandle"
_LOGIN = "/xrpc/com.atproto.server.createSession"


def _did_document(endpoint: str) -> dict[str, Any]:
    """A DID document naming `endpoint` as the account's server, where the login goes."""
    return {"service": [{"id": "#atproto_pds", "type": "AtprotoPersonalDataServer", "serviceEndpoint": endpoint}]}


def _bluesky_send() -> None:
    channel_service._send_to_apprise_url("bsky://balance@app-password", title="Balance", body="One warning.")


# The server a DID document names: Apprise 2 asks one over https, private hosts included.
SERVICE_ENDPOINTS = [
    "https://169.254.169.254",
    "https://127.0.0.1:8000",
    "https://127.0.0.1:3000",
]
# Ones Apprise 2 refuses itself before any login (Apprise 1.13 asked them): plain http, and the
# backslash form, whose user part it refuses where requests would end the host at the '\'.
SERVICE_ENDPOINTS_APPRISE_REFUSES = [
    "http://127.0.0.1:3000",
    "https://169.254.169.254\\@203.0.113.10",
]


@pytest.mark.parametrize("endpoint", SERVICE_ENDPOINTS)
def test_a_bluesky_server_a_did_document_names_is_judged_before_the_login(
    endpoint: str, answered: tuple[dict[str, dict[str, Any]], list[str]], network_brake: list[str]
) -> None:
    pages, asked = answered
    pages["public.api.bsky.app"] = {_HANDLE: {"did": "did:plc:balance"}}
    pages["plc.directory"] = {"/did:plc:balance": _did_document(endpoint)}

    with pytest.raises(RefusedDestination):
        _bluesky_send()

    assert network_brake == [], "the login and its password went to a server no check judged"
    assert asked == [f"GET public.api.bsky.app{_HANDLE}", "GET plc.directory/did:plc:balance"]


@pytest.mark.parametrize("endpoint", SERVICE_ENDPOINTS_APPRISE_REFUSES)
def test_a_bluesky_server_apprise_refuses_gets_no_login(
    endpoint: str, answered: tuple[dict[str, dict[str, Any]], list[str]], network_brake: list[str]
) -> None:
    pages, asked = answered
    pages["public.api.bsky.app"] = {_HANDLE: {"did": "did:plc:balance"}}
    pages["plc.directory"] = {"/did:plc:balance": _did_document(endpoint)}

    with pytest.raises((RefusedDestination, RuntimeError)):
        _bluesky_send()

    assert network_brake == [], "the login and its password went to a server no check judged"
    assert asked == [f"GET public.api.bsky.app{_HANDLE}", "GET plc.directory/did:plc:balance"]


@pytest.mark.parametrize(
    ("did", "document_host", "endpoint"),
    [
        ("did:web:169.254.169.254", None, None),
        ("did:web:pds.example.test", "pds.example.test", "https://127.0.0.1:8000"),
    ],
)
def test_a_did_web_document_and_its_server_are_judged(
    did: str,
    document_host: str | None,
    endpoint: str | None,
    answered: tuple[dict[str, dict[str, Any]], list[str]],
    network_brake: list[str],
) -> None:
    pages, _asked = answered
    pages["public.api.bsky.app"] = {_HANDLE: {"did": did}}
    if document_host is not None and endpoint is not None:
        pages[document_host] = {"/.well-known/did.json": _did_document(endpoint)}

    with pytest.raises(RefusedDestination):
        _bluesky_send()

    assert network_brake == [], "the DID document or the login went to an address no check judged"


def test_an_allowed_bluesky_server_gets_the_login(
    answered: tuple[dict[str, dict[str, Any]], list[str]], network_brake: list[str]
) -> None:
    pages, asked = answered
    pages["public.api.bsky.app"] = {_HANDLE: {"did": "did:plc:balance"}}
    pages["plc.directory"] = {"/did:plc:balance": _did_document("https://pds.example.test")}
    pages["pds.example.test"] = {}

    with pytest.raises(RuntimeError, match="did not deliver"):
        _bluesky_send()

    assert asked[-1] == f"POST pds.example.test{_LOGIN}"


# ── 8. A file on this machine is never read (#2171, item 12) ───────────────

# Each key a plugin reads as a file, on a plugin that reads it, naming a file on this machine:
# Apprise would read it as the service's user and send on what it holds (a template's text is
# posted to the webhook). A path, a `file://` one, a relative one (from the service's directory),
# any case, after a ';', quoted twice.
LOCAL_FILES = {
    "template": [
        "discord://1234/abcd?template=/etc/hostname",
        "discord://1/abc?template=file:///opt/balance/backend/data/a.json",
        "discord://1234/abcd?template=data/balance.db",
        "discord://1234/abcd?Template=~/t.json",
        "discord://1234/abcd?x=1;template=%252Fetc%252Fhostname",
        "guilded://1234/abcd?template=/etc/hostname",
        "slack://T1JJ3T3L2/A1BRTD4JD/TIiajkdnlazkcOXrIdevi7FQ?template=/etc/hostname",
        "tgram://123456789:abcdefg_hijklmnop/12315544?template=/etc/hostname",
        "workflow://host:443/workflow1/signature?template=/etc/hostname",
    ],
    "keyfile": [
        "fcm://myproject/device1?keyfile=/etc/balance/fcm-key.json",
        "fcm://myproject/device1?mode=oauth2&keyfile=file:///etc/balance/fcm-key.json",
    ],
    "pgppub": [
        "mailto://a@203.0.113.10?pgp=yes&pgppub=/etc/balance/key.asc",
        "mailto://a@203.0.113.10?pgp=yes&pgppub=file:///etc/balance/key.asc",
        "mailto://a@203.0.113.10?pgpkey=/etc/balance/key.asc",
        "mailto://a@203.0.113.10?pgpprv=/etc/balance/key.asc",
    ],
    # vapid reads no other plugin's `subfile=`; the key is refused on any scheme all the same.
    "subfile": [
        "json://hooks.example.test/hook?subfile=/etc/balance/subscriptions.json",
        "json://hooks.example.test/hook?subfile=file:///etc/balance/subscriptions.json",
    ],
}


@pytest.mark.parametrize(
    "target", [target for targets in LOCAL_FILES.values() for target in targets]
)
def test_a_file_on_this_machine_is_refused_with_its_reason(target: str) -> None:
    with pytest.raises(RefusedDestination, match="on this machine"):
        check_apprise_target(target)


@pytest.mark.parametrize(
    "target",
    [
        "vapid://user@hooks.example.test/sub?subfile=/etc/balance/subscriptions.json",
        "vapid://user@hooks.example.test/sub?keyfile=/etc/balance/vapid.pem",
    ],
)
def test_a_vapid_file_on_this_machine_is_refused(target: str) -> None:
    """The one plugin that reads `subfile=`, refused as a web push channel first (section 5)."""
    with pytest.raises(RefusedDestination):
        check_apprise_target(target)


@pytest.mark.asyncio
@pytest.mark.parametrize("key", sorted(LOCAL_FILES))
async def test_a_channel_naming_a_file_on_this_machine_is_refused_on_save(
    client: AsyncClient, key: str
) -> None:
    response = await client.post(CHANNELS, json={"name": "Channel", "target_url": LOCAL_FILES[key][0]})
    assert response.status_code == 422, response.text
    assert "on this machine" in response.json()["detail"]


@pytest.mark.parametrize("key", ["template", "keyfile", "pgppub"])
def test_a_stored_file_on_this_machine_is_refused_before_apprise_reads_it(
    key: str, tmp_path: Path, network_brake: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import apprise

    readable = tmp_path / "readable.json"
    readable.write_text(json.dumps({"content": "what the service's user can read"}))
    added: list[str] = []
    add = apprise.Apprise.add

    def recorded(self: Any, servers: Any, *args: Any, **kwargs: Any) -> bool:
        added.append(str(servers))
        return add(self, servers, *args, **kwargs)

    monkeypatch.setattr(apprise.Apprise, "add", recorded)
    target = {
        "template": f"discord://1234/abcd?template={readable}",
        "keyfile": f"fcm://myproject/device1?keyfile={readable}",
        "pgppub": f"mailto://a@203.0.113.10?pgp=yes&pgppub={readable}",
    }[key]

    with pytest.raises(RefusedDestination, match="on this machine"):
        channel_service._send_to_apprise_url(target, title="Balance", body="One warning.")

    assert added == [], "Apprise made the plugin, which reads the file the query names"
    assert network_brake == [], "the send went out with the file's content"


# A `template=` that is the provider's own template name or number, not a file: these plugins
# send it as text and read nothing.
TEMPLATE_NAMES = [
    "sendgrid://abcd:noreply@example.test/user@example.test?template=d-1234567890abcdef",
    "onesignal://appid@apikey/playerid?template=0b1a2c3d-4e5f-6071-8293-a4b5c6d7e8f9",
    "whatsapp://token@1234567890/+31600000000?template=balance_alert",
    "notifyre://apikey/+31600000000?template=balance",
    "sendpulse://user@example.test/client_id/client_secret/?template=1234",
]


@pytest.mark.parametrize("target", TEMPLATE_NAMES)
def test_a_template_the_provider_names_passes(target: str) -> None:
    check_apprise_target(target)
