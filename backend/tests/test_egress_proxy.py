"""Behind the egress proxy (cloud #849): every outbound HTTP(S) call goes through it.

A Balance Cloud tenant's network reaches the internet only through a forward proxy the hosting side
sets as ``BALANCE_EGRESS_PROXY``. These tests run a stand-in proxy on loopback, which records each
request line and answers CONNECT with 403 (no tunnel leaves this machine), and check: the proxy's
own address is the hosting side's and is not refused on a cloud tenant; the destination behind it
is still judged before anything is sent, each hop of a redirect too; SimpleFIN, web push and
Apprise go through it and fail visibly (and redacted) when it refuses; without the setting nothing
changes. The narrowed cloud destinations (Apprise presets, push services, SimpleFIN Bridge) too.
"""
from __future__ import annotations

import base64
import logging
import os
import socket
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx
import pytest
import requests
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.models.notification_channel import NotificationChannel
from app.models.push_subscription import PushSubscription
from app.services import notification_channels as channel_service
from app.services import outbound_destination, push_notifications, simplefin
from app.services.outbound_destination import RefusedDestination
from app.services.simplefin import SimpleFinError
from tests.test_hosted_report_renderer import _cloud

pytestmark = [
    # Apprise loads every plugin on first use, and one imports `imghdr` (as in the other suites).
    pytest.mark.filterwarnings("ignore:'imghdr' is deprecated:DeprecationWarning"),
]

WHY = "a cloud instance reaches only the public internet"
_PROXY_VARIABLES = ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "NO_PROXY", "no_proxy")

# Names the test resolves itself, so no lookup leaves the machine; any other name does not resolve.
# Three hosts of the cloud allow-list resolve to a public address, as they do on the internet.
_NAMES = {
    "public.example.test": ["8.8.8.8"],
    "discord.com": ["8.8.8.8"],
    "fcm.googleapis.com": ["8.8.8.8"],
    "beta-bridge.simplefin.org": ["8.8.8.8"],
    "internal.example.test": ["10.0.0.5"],  # balance:allow-host
}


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
        if name in ("localhost", "127.0.0.1"):
            return real(host, port, *args, **kwargs)
        raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)


@pytest.fixture(autouse=True)
def proxy_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each test starts without proxy variables, and whatever it exports is undone after it."""
    for name in _PROXY_VARIABLES:
        monkeypatch.setenv(name, "")  # recorded as it was, so the undo also removes one set later
        monkeypatch.delenv(name)


@pytest.fixture
def cloud(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "BALANCE_DEPLOYMENT", "cloud")


class _Proxy(BaseHTTPRequestHandler):
    seen: list[str]

    def log_message(self, *_args: Any) -> None:
        pass

    def _answer(self, status: int, headers: dict[str, str] | None = None) -> None:
        self.server.seen.append(self.requestline)  # type: ignore[attr-defined]  # set on the server by the fixture
        self.send_response(status)
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")

    def do_GET(self) -> None:  # noqa: N802 — the name BaseHTTPRequestHandler calls
        if self.path.endswith("/redirect"):
            self._answer(302, {"Location": "http://internal.example.test/"})
        else:
            self._answer(200)

    def do_POST(self) -> None:  # noqa: N802 — the name BaseHTTPRequestHandler calls
        self._answer(200)

    def do_CONNECT(self) -> None:  # noqa: N802 — the name BaseHTTPRequestHandler calls; no tunnel leaves this machine
        self._answer(403)


@pytest.fixture
def proxy(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """A stand-in egress proxy on loopback, set as ``BALANCE_EGRESS_PROXY`` and exported; the
    request lines it saw."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Proxy)
    server.seen = []  # type: ignore[attr-defined]  # the stand-in's own record, not a server attribute
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setattr(
        get_settings(), "BALANCE_EGRESS_PROXY", f"http://127.0.0.1:{server.server_address[1]}"
    )
    outbound_destination.export_egress_proxy()
    try:
        yield server.seen  # type: ignore[attr-defined]  # set just above
    finally:
        server.shutdown()
        server.server_close()


# ── The setting ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("given", "kept"),
    [
        ("", ""),
        ("  ", ""),
        ("http://egress-proxy:3128", "http://egress-proxy:3128"),
        ("http://10.0.8.2:3128/", "http://10.0.8.2:3128"),  # balance:allow-host
    ],
)
def test_the_egress_proxy_setting_is_an_http_host_and_port(given: str, kept: str) -> None:
    assert Settings.validate_egress_proxy(given) == kept


@pytest.mark.parametrize(
    "given",
    [
        "egress-proxy:3128",
        "https://egress-proxy:3128",
        "socks5://egress-proxy:1080",
        "http://egress-proxy",
        "http://user:secret@egress-proxy:3128",
        "http://egress-proxy:3128/path",
        "http://egress-proxy:3128?x=1",
        "http://egress-proxy:99999",
        "http://egress-proxy:0",
    ],
)
def test_any_other_egress_proxy_setting_refuses_the_start(given: str) -> None:
    with pytest.raises(ValueError, match="BALANCE_EGRESS_PROXY must be http://host:port") as refused:
        Settings.validate_egress_proxy(given)
    assert "secret" not in str(refused.value)


def test_a_cloud_tenant_takes_the_egress_proxy_from_the_environment_only(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The proxy's address is trusted as the hosting side's: on cloud a line in /data/.env or a
    saved setting (a keyword, as get_settings() lays the database's rows over the rest) never
    reaches it; a self-hosted box still reads its .env."""
    monkeypatch.delenv("BALANCE_EGRESS_PROXY", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("BALANCE_EGRESS_PROXY=http://own-proxy.example.org:3128\n")
    assert _cloud(_env_file=env_file).BALANCE_EGRESS_PROXY == ""
    assert _cloud(BALANCE_EGRESS_PROXY="http://own-proxy.example.org:3128").BALANCE_EGRESS_PROXY == ""
    assert Settings(_env_file=env_file).BALANCE_EGRESS_PROXY == "http://own-proxy.example.org:3128"
    monkeypatch.setenv("BALANCE_EGRESS_PROXY", "http://egress-proxy:3128")
    assert _cloud(_env_file=env_file).BALANCE_EGRESS_PROXY == "http://egress-proxy:3128"
    monkeypatch.setenv("BALANCE_EGRESS_PROXY", "https://egress-proxy:3128")
    with pytest.raises(ValueError, match="BALANCE_EGRESS_PROXY must be http://host:port"):
        _cloud()


def test_without_an_egress_proxy_no_proxy_variable_is_set() -> None:
    assert get_settings().BALANCE_EGRESS_PROXY == ""
    outbound_destination.export_egress_proxy()
    assert not any(name in os.environ for name in _PROXY_VARIABLES)


def test_the_egress_proxy_is_exported_and_only_loopback_and_the_renderer_bypass_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "BALANCE_EGRESS_PROXY", "http://egress-proxy:3128")
    monkeypatch.setattr(get_settings(), "REPORT_PDF_RENDER_URL", "http://renderer:3000/render", raising=False)
    outbound_destination.export_egress_proxy()
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        assert os.environ[name] == "http://egress-proxy:3128"
    for name in ("NO_PROXY", "no_proxy"):
        assert os.environ[name].split(",") == ["localhost", "127.0.0.1", "::1", "renderer"]


# ── The proxy is the hosting side's; the destination behind it is still judged ──


@pytest.mark.usefixtures("cloud")
def test_a_send_through_the_proxy_reaches_a_public_destination(proxy: list[str]) -> None:
    with outbound_destination.connections_judged() as refused:
        response = requests.get("http://discord.com/hook", timeout=5)
    assert response.status_code == 200
    assert refused == []
    assert proxy == ["GET http://discord.com/hook HTTP/1.1"]


@pytest.mark.usefixtures("cloud")
def test_a_send_through_the_proxy_to_an_internal_destination_is_refused_unsent(proxy: list[str]) -> None:
    with outbound_destination.connections_judged() as refused, pytest.raises(RefusedDestination, match=WHY):
        requests.get("http://internal.example.test/hook", timeout=5)
    assert len(refused) == 1
    assert proxy == []


@pytest.mark.usefixtures("cloud")
def test_a_redirect_through_the_proxy_to_an_internal_destination_is_refused_at_its_hop(
    proxy: list[str],
) -> None:
    with outbound_destination.connections_judged() as refused, pytest.raises(RefusedDestination, match=WHY):
        requests.get("http://discord.com/redirect", timeout=5)
    assert len(refused) == 1
    assert proxy == ["GET http://discord.com/redirect HTTP/1.1"]


UNRESOLVED = "does not resolve here"
OFF_THE_LIST = "egress allow-list"


@pytest.fixture
def no_public_names(monkeypatch: pytest.MonkeyPatch) -> None:
    """The tenant's network as the hosting side may give it: a resolver that knows no public name
    (only loopback answers), so only the proxy can resolve one."""
    real = socket.getaddrinfo

    def getaddrinfo(host: Any, port: Any, *args: Any, **kwargs: Any) -> Any:
        if (host.decode() if isinstance(host, bytes) else host) in ("localhost", "127.0.0.1"):
            return real(host, port, *args, **kwargs)
        raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)


@pytest.mark.usefixtures("cloud", "no_public_names")
@pytest.mark.parametrize("host", ["discord.com", "api.telegram.org", "fcm.googleapis.com"])
def test_a_listed_host_the_tenant_cannot_resolve_goes_to_the_proxy(proxy: list[str], host: str) -> None:
    """The proxy resolves it and refuses what is not public itself."""
    with outbound_destination.connections_judged() as refused:
        response = requests.get(f"http://{host}/hook", timeout=5)
    assert response.status_code == 200
    assert refused == []
    assert proxy == [f"GET http://{host}/hook HTTP/1.1"]


@pytest.mark.usefixtures("cloud", "no_public_names")
@pytest.mark.parametrize("host", ["public.example.test", "unknown.example.test", "discord.com.evil.test"])
def test_an_unlisted_host_the_tenant_cannot_resolve_is_refused_unsent(proxy: list[str], host: str) -> None:
    with outbound_destination.connections_judged() as refused, pytest.raises(RefusedDestination, match=OFF_THE_LIST):
        requests.get(f"http://{host}/hook", timeout=5)
    assert len(refused) == 1
    assert proxy == []


def test_a_self_hosted_box_leaves_a_name_it_cannot_resolve_to_the_proxy(proxy: list[str]) -> None:
    with outbound_destination.connections_judged() as refused:
        response = requests.get("http://unknown.example.test/hook", timeout=5)
    assert response.status_code == 200
    assert refused == []
    assert proxy == ["GET http://unknown.example.test/hook HTTP/1.1"]


@pytest.mark.parametrize("deployment", ["cloud", "selfhost"])
@pytest.mark.parametrize(
    ("url", "why"),
    [
        ("http://169.254.169.254/latest/meta-data", "link-local"),
        ("http://[fd00:ec2::254]/", "metadata"),
        ("http://[::ffff:169.254.169.254]/", "link-local"),
    ],
)
def test_a_literal_behind_the_proxy_is_judged_as_written(
    monkeypatch: pytest.MonkeyPatch, proxy: list[str], deployment: str, url: str, why: str
) -> None:
    monkeypatch.setattr(get_settings(), "BALANCE_DEPLOYMENT", deployment)
    why = WHY if deployment == "cloud" else why  # the cloud rule is judged first there
    with outbound_destination.connections_judged() as refused, pytest.raises(RefusedDestination, match=why):
        requests.get(url, timeout=5)
    assert len(refused) == 1
    assert proxy == []


@pytest.mark.usefixtures("cloud")
def test_a_listed_host_that_resolves_here_to_an_internal_address_is_still_refused(
    monkeypatch: pytest.MonkeyPatch, proxy: list[str]
) -> None:
    """A name that does resolve here is judged on every address it gives, listed or not."""
    monkeypatch.setitem(_NAMES, "discord.com", ["8.8.8.8", "10.0.0.5"])  # balance:allow-host
    with outbound_destination.connections_judged() as refused, pytest.raises(RefusedDestination, match=WHY):
        requests.get("http://discord.com/hook", timeout=5)
    assert len(refused) == 1
    assert proxy == []


def test_without_a_proxy_a_connect_to_a_name_that_does_not_resolve_is_still_refused() -> None:
    """Without a proxy nothing changes: the connect itself resolves, so it is judged or refused."""
    with (
        socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock,
        outbound_destination.connections_judged() as refused,
        pytest.raises(RefusedDestination, match=UNRESOLVED),
    ):
        outbound_destination._judge_connect("socket.connect", (sock, ("unknown.example.test", 443)))
    assert len(refused) == 1


@pytest.mark.usefixtures("cloud")
def test_a_send_through_the_proxy_to_a_public_host_off_the_allow_list_is_refused_unsent(proxy: list[str]) -> None:
    with outbound_destination.connections_judged() as refused, pytest.raises(RefusedDestination, match=OFF_THE_LIST):
        requests.get("http://public.example.test/hook", timeout=5)
    assert len(refused) == 1
    assert proxy == []


def test_a_self_hosted_box_behind_a_proxy_keeps_any_public_destination(proxy: list[str]) -> None:
    with outbound_destination.connections_judged() as refused:
        response = requests.get("http://public.example.test/hook", timeout=5)
    assert response.status_code == 200
    assert refused == []
    assert proxy == ["GET http://public.example.test/hook HTTP/1.1"]


@pytest.mark.parametrize(
    ("host", "listed"),
    [
        ("discord.com", True),
        ("api.telegram.org", True),
        ("hooks.slack.com", True),
        ("api.pushover.net", True),
        ("fcm.googleapis.com", True),
        ("web.push.apple.com", True),
        ("bridge.simplefin.org", True),
        ("beta-bridge.simplefin.org", True),
        ("discord.com.evil.test", False),
        ("evil.discord.com", False),
        ("public.example.test", False),
    ],
)
def test_the_cloud_allow_list_is_the_three_services_lists(host: str, listed: bool) -> None:
    assert outbound_destination.host_listed(host, outbound_destination.cloud_egress_hosts()) is listed


def test_without_a_proxy_a_send_is_judged_on_its_connect_as_before(network_brake: list[str]) -> None:
    """The request hook is inert without a proxy: the audit hook judges the connect, as always."""
    with outbound_destination.connections_judged() as refused, pytest.raises(requests.RequestException):
        requests.get("http://127.0.0.1:9/", timeout=2)
    assert refused == []


@pytest.mark.usefixtures("cloud")
async def test_a_judged_transport_goes_through_the_proxy(proxy: list[str]) -> None:
    async with httpx.AsyncClient(transport=outbound_destination.judged_transport(public_only=True)) as client:
        response = await client.get("http://beta-bridge.simplefin.org/models")
    assert response.status_code == 200
    assert proxy == ["GET http://beta-bridge.simplefin.org/models HTTP/1.1"]


@pytest.mark.usefixtures("cloud")
async def test_a_judged_transport_refuses_an_internal_destination_before_the_proxy(proxy: list[str]) -> None:
    async with httpx.AsyncClient(transport=outbound_destination.judged_transport()) as client:
        with pytest.raises(RefusedDestination, match=WHY):
            await client.get("http://internal.example.test/models")
    assert proxy == []


@pytest.mark.usefixtures("cloud")
@pytest.mark.parametrize(
    ("url", "why"),
    [("http://unknown.example.test/models", OFF_THE_LIST), ("http://public.example.test/models", OFF_THE_LIST)],
)
async def test_a_judged_transport_refuses_what_is_off_the_allow_list_resolved_or_not(
    proxy: list[str], url: str, why: str
) -> None:
    async with httpx.AsyncClient(transport=outbound_destination.judged_transport(public_only=True)) as client:
        with pytest.raises(RefusedDestination, match=why):
            await client.get(url)
    assert proxy == []


@pytest.mark.usefixtures("cloud", "no_public_names")
async def test_a_judged_transport_leaves_a_listed_name_the_tenant_cannot_resolve_to_the_proxy(
    proxy: list[str],
) -> None:
    async with httpx.AsyncClient(transport=outbound_destination.judged_transport(public_only=True)) as client:
        response = await client.get("http://bridge.simplefin.org/models")
    assert response.status_code == 200
    assert proxy == ["GET http://bridge.simplefin.org/models HTTP/1.1"]


@pytest.mark.usefixtures("cloud")
async def test_a_hosting_side_transport_does_not_go_through_the_proxy(proxy: list[str]) -> None:
    """The report renderer sits on the tenant's own network: it is reached directly."""
    port = int(get_settings().BALANCE_EGRESS_PROXY.rsplit(":", 1)[1])
    async with httpx.AsyncClient(transport=outbound_destination.judged_transport(hosting_side=True)) as client:
        response = await client.get(f"http://127.0.0.1:{port}/render")
    assert response.status_code == 200
    assert proxy == ["GET /render HTTP/1.1"], "the hosting side's own address went through the proxy"


# ── SimpleFIN ────────────────────────────────────────────────────────────────

_USER, _PASSWORD = "user123", "pass456secret"


@pytest.mark.usefixtures("cloud")
async def test_simplefin_goes_through_the_proxy_and_a_refusal_there_is_visible(
    proxy: list[str], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING, logger="app.services.simplefin")
    with pytest.raises(SimpleFinError) as failed:
        await simplefin.fetch_accounts(f"https://{_USER}:{_PASSWORD}@beta-bridge.simplefin.org/simplefin")
    assert failed.value.code == simplefin.UNREACHABLE
    assert proxy == ["CONNECT beta-bridge.simplefin.org:443 HTTP/1.1"]
    assert "SimpleFIN /accounts failed" in caplog.text or "failed: ProxyError" in caplog.text
    assert _PASSWORD not in caplog.text and _USER not in caplog.text


@pytest.mark.usefixtures("cloud")
async def test_a_simplefin_address_off_the_bridge_is_refused_unsent_and_logged(
    proxy: list[str], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING, logger="app.services.simplefin")
    with pytest.raises(SimpleFinError) as refused:
        await simplefin.fetch_accounts(f"https://{_USER}:{_PASSWORD}@bridge.elsewhere.test/simplefin")
    assert refused.value.code == simplefin.DESTINATION_REFUSED
    assert proxy == []
    assert "a host other than SimpleFIN Bridge" in caplog.text
    assert "elsewhere" not in caplog.text and _PASSWORD not in caplog.text


# ── Web push ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("host", "listed"),
    [
        ("fcm.googleapis.com", True),
        ("FCM.googleapis.com.", True),
        ("updates.push.services.mozilla.com", True),
        ("web.push.apple.com", True),
        ("wns2-db5p.notify.windows.com", True),
        ("push.apple.com", False),
        ("a.b.push.apple.com", False),
        ("fcm.googleapis.com.evil.test", False),
        ("evilfcm.googleapis.com", False),
        ("public.example.test", False),
        ("", False),
    ],
)
def test_the_cloud_push_services_are_the_browsers_own(host: str, listed: bool) -> None:
    assert push_notifications.is_cloud_push_service(host) is listed


@pytest.mark.usefixtures("cloud")
def test_a_push_endpoint_off_the_push_services_is_refused_on_a_cloud_tenant() -> None:
    with pytest.raises(RefusedDestination, match="browsers' own push services"):
        push_notifications.check_endpoint("https://public.example.test/push/abc")
    push_notifications.check_endpoint("https://fcm.googleapis.com/fcm/send/abc")


def test_a_self_hosted_box_keeps_any_public_push_endpoint() -> None:
    push_notifications.check_endpoint("https://public.example.test/push/abc")


def _push_keys() -> dict[str, str]:
    public = ec.generate_private_key(ec.SECP256R1()).public_key()
    point = public.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return {
        "p256dh": base64.urlsafe_b64encode(point).rstrip(b"=").decode(),
        "auth": base64.urlsafe_b64encode(os.urandom(16)).rstrip(b"=").decode(),
    }


async def test_a_push_goes_through_the_proxy_and_a_refusal_there_is_logged_not_fatal(
    db_session: AsyncSession,
    cloud: None,
    monkeypatch: pytest.MonkeyPatch,
    proxy: list[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    from py_vapid import Vapid

    vapid = Vapid()
    vapid.generate_keys()
    monkeypatch.setattr(push_notifications, "_load_vapid", lambda: (vapid, "server-key"))
    subscription = PushSubscription(
        endpoint="https://fcm.googleapis.com/fcm/send/secret-token",
        keys=_push_keys(),
        user_agent="pytest",
        triggers="sync_error",
    )
    db_session.add(subscription)
    await db_session.commit()

    sent, total = await push_notifications.send_push(db_session, "sync_error", title="Sync failed", body="b")

    assert (sent, total) == (0, 1)
    assert proxy == ["CONNECT fcm.googleapis.com:443 HTTP/1.0"] or proxy == [
        "CONNECT fcm.googleapis.com:443 HTTP/1.1"
    ]
    assert "ProxyError" in caplog.text
    assert "secret-token" not in caplog.text
    await db_session.refresh(subscription)
    assert subscription.is_active, "a refusal at the proxy unsubscribed the browser"


# ── Apprise ──────────────────────────────────────────────────────────────────


@pytest.mark.usefixtures("cloud")
@pytest.mark.parametrize(
    "target",
    [
        "discord://webhook_id/webhook_token",
        "https://discord.com/api/webhooks/1234/abcd",
        "tgram://123456789:abcdefg_hijklmnop/987",
        "slack://T1JJ3T3L2/A1BRTD4JD/TIiajkdnlazkcOXrIdevi7FQ",
        "pover://uQiRzpo4DXghDmr9QzzfQu27cmVRsG@azGDORePK8gMaC0QOYAMyEEuzJnyUi",
    ],
)
def test_a_cloud_tenant_keeps_the_preset_services(target: str) -> None:
    assert channel_service.validate_target_url(target) == target


@pytest.mark.usefixtures("cloud")
@pytest.mark.parametrize(
    "target", ["json://public.example.test/hook", "gotify://public.example.test/token", "mailto://user:pw@gmail.com"]
)
def test_a_cloud_tenant_refuses_any_other_service_with_a_clear_message(target: str) -> None:
    with pytest.raises(ValueError) as refused:
        channel_service.validate_target_url(target)
    assert str(refused.value) == channel_service.CLOUD_PRESET_ONLY
    assert "Discord, Telegram, Slack, Pushover" in channel_service.CLOUD_PRESET_ONLY


def test_a_self_hosted_box_keeps_every_apprise_service() -> None:
    assert channel_service.validate_target_url("json://public.example.test/hook") == "json://public.example.test/hook"


async def test_a_stored_channel_off_the_presets_fails_visibly_on_a_cloud_tenant(
    db_session: AsyncSession, cloud: None
) -> None:
    channel = NotificationChannel(
        name="Hook",
        channel_type="apprise",
        target_encrypted=channel_service.encrypt_channel_target("json://public.example.test/hook"),
        triggers="daily_alerts",
        is_active=True,
    )
    db_session.add(channel)
    await db_session.commit()

    sent = await channel_service.dispatch_apprise_notification(
        db_session, trigger="daily_alerts", title="Balance alerts", body="One warning."
    )

    assert sent == 0
    await db_session.refresh(channel)
    assert channel.last_error == channel_service.CLOUD_PRESET_ONLY


async def test_a_preset_channel_goes_through_the_proxy(
    db_session: AsyncSession, cloud: None, proxy: list[str]
) -> None:
    channel = NotificationChannel(
        name="Discord",
        channel_type="apprise",
        target_encrypted=channel_service.encrypt_channel_target("discord://webhook_id/webhook_token"),
        triggers="daily_alerts",
        is_active=True,
    )
    db_session.add(channel)
    await db_session.commit()

    sent = await channel_service.dispatch_apprise_notification(
        db_session, trigger="daily_alerts", title="Balance alerts", body="One warning."
    )

    assert sent == 0
    assert proxy and all(line.startswith("CONNECT discord.com:443 ") for line in proxy)
    await db_session.refresh(channel)
    assert channel.last_error
    assert "webhook_token" not in channel.last_error
