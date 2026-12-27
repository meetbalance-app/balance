"""Which addresses a destination may point at (#1768, #1730, #1779, #1993).

An Apprise channel URL, the Ollama server address, the mail server (`SMTP_HOST`) and a web push
endpoint are set by the owner (or the owner's browser) and contacted by the server later. Two kinds of destination are refused:

- a cloud metadata service: link-local (169.254.0.0/16, fe80::/10), 100.100.100.200 and
  fd00:ec2::254 (the ranges around these two, Tailscale and LAN hosts, stay allowed), also inside
  an IPv6 form that leads to the IPv4 one: mapped, compatible, 6to4, Teredo, NAT64 (both prefixes);
- this app itself: an address of this machine — loopback, the unspecified address, or one held by
  any of its interfaces — on the port of one of its own services: the backend and the frontend,
  the demo's two backends and its frontend, the landing, and the ports REPORT_PDF_RENDER_URL and
  the bank redirect address name. The frontend listens on every interface, so its LAN address
  reaches it like loopback does.

A name is resolved and every address it gives is judged, so a numeric spelling or a DNS name that
leads into either kind is refused like the literal. Allowed by choice: a name that does not resolve
(the sender could not reach it either), and loopback or the LAN on any other port (a local Ollama
or mail server). An Apprise target is one URL, judged on the host and port Apprise's own parser
reads (after a second '@' not the host the URL names) and on a server or a download its query
names; one naming a file on this machine (#2171), or a web push one (`vapid://`), is refused.

It is judged on save and again before every send: a channel stored before a rule existed, or an
address written to `.env` by hand, never passed the first; every send judges each connect too
(#2221, #2241: DNS rebinding), in `connections_judged` or, on httpx, through `judged_transport`.
A destination that is only ever a service on the internet (SimpleFIN Bridge, #2344) is held to
public addresses as well (``public_only``), on the check and on every connect: no loopback,
private, link-local, shared, multicast, reserved or unspecified address, in any IPv6 form either.
On a Balance Cloud tenant (``BALANCE_DEPLOYMENT=cloud``, #2244) every destination is held to that
rule, on the check and on every connect: the hosting network behind a tenant (the internal
overlay, other tenants, the hosting side's LAN) is not the tenant's LAN. The one exception is an
address the hosting side sets in the environment and the tenant cannot (``hosting_side``: the
shared report renderer, which sits on the tenant's own network, and the mail server when
``SMTP_HOST_HOSTING_SIDE`` says it is the hosting side's, `hosting_side_mail_server`). A
self-hosted box is unchanged.
The lookup blocks (an async caller uses a thread).

Behind an egress proxy (``BALANCE_EGRESS_PROXY``, cloud #849) the tenant's network reaches the
internet only through that proxy. `export_egress_proxy` names it in the process's proxy variables,
so every HTTP client that reads them (httpx, requests, urllib) goes through it; `judged_transport`
takes it explicitly. The proxy's own address is the hosting side's: a connect to it is judged
with ``hosting_side``. The mail server is no HTTP destination and is unchanged. The destination
behind the proxy is judged on its name before every request (each hop of a redirect too) by
`judge_behind_proxy`: `judged_transport`, and in a send every request requests sends. A name that
resolves here is judged on every address; one that does not is left to the proxy's resolver (the
tenant's network may resolve no public name), and on a cloud tenant the host must be on
`cloud_egress_hosts` either way; the proxy holds its own allow-list and refuses what is not public
itself, a rebinding name included (fails closed too).
A refusal is a `RefusedDestination`, whose message names the rule, never the address.
"""
from __future__ import annotations

import asyncio
import functools
import ipaddress
import os
import socket
import sys
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from app.core.config import get_settings

if TYPE_CHECKING:
    import httpx

_LINK_LOCAL = (ipaddress.ip_network("169.254.0.0/16"), ipaddress.ip_network("fe80::/10"))
_METADATA = (ipaddress.ip_address("100.100.100.200"), ipaddress.ip_address("fd00:ec2::254"))
_NAT64 = (ipaddress.ip_network("64:ff9b::/96"), ipaddress.ip_network("64:ff9b:1::/48"))
# The backend's and frontend's ports (install.sh) and the demo's (main.py); the landing's is LANDING_PORT.
# A moved frontend's port is in REPORT_PDF_RENDER_URL and the bank redirect address, read below.
_BACKEND_PORT = 8000
_FRONTEND_PORT = 3000
# The demo's two backends, one per household (#1822, `main.DEMO_BACKENDS`), and its one frontend.
_DEMO_BACKEND_PORTS = (8100, 8101)
_DEMO_FRONTEND_PORT = 3001
_DEFAULT_PORTS = {"http": 80, "https": 443}
# Query keys (any case) naming the server an Apprise 1.13 or 2.0 plugin connects to instead of the
# URL's host, then a file it reads (`pgpkey`: 1.13 only), but a provider's template on these schemes.
_APPRISE_SERVER_PARAMS = frozenset({"smtp", "xmpp"})
_APPRISE_FILE_PARAMS = ("keyfile", "subfile", "template", "pgppub", "pgpkey", "pgpprv")
_APPRISE_TEMPLATE_NAMES = frozenset({"sendgrid", "onesignal", "whatsapp", "notifyre", "sendpulse"})


_CLOUD_REFUSAL = (
    "The address is not a public internet address (it is loopback, a private or local network, "
    "or a reserved range), and a cloud instance reaches only the public internet."
)


class RefusedDestination(ValueError):
    """A destination the rule above refuses; the message names the rule, not the address."""


_SEND: ContextVar[list[RefusedDestination] | None] = ContextVar("outbound_send", default=None)
# The host and port a send names as the hosting side's (`connections_judged`), or None.
_SEND_HOSTING_SIDE: ContextVar[tuple[str, int] | None] = ContextVar("outbound_send_hosting_side", default=None)


def egress_proxy() -> tuple[str, str, int] | None:
    """(URL, host, port) of the egress proxy (``BALANCE_EGRESS_PROXY``), or None without one."""
    url = get_settings().BALANCE_EGRESS_PROXY
    if not url:
        return None
    parts = urlsplit(url)
    return url, parts.hostname or "", parts.port or 0


def export_egress_proxy() -> None:
    """With an egress proxy, the process's proxy variables name it, so an HTTP client that reads
    them goes through it; only loopback and the report renderer's host (the hosting side's, on the
    tenant's own network) bypass it. Without one nothing changes. Called once, at boot."""
    proxy = egress_proxy()
    if proxy is None:
        return
    settings = get_settings()
    bypass = ["localhost", "127.0.0.1", "::1"]
    for url in (getattr(settings, "REPORT_RENDERER_URL", ""), settings.REPORT_PDF_RENDER_URL):
        try:
            host = urlsplit((url or "").strip()).hostname
        except ValueError:
            continue
        if host and host not in bypass:
            bypass.append(host)
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        os.environ[name] = proxy[0]
    for name in ("NO_PROXY", "no_proxy"):
        os.environ[name] = ",".join(bypass)


def hosting_side_mail_server() -> tuple[str, int] | None:
    """The mail server (``SMTP_HOST`` and ``SMTP_PORT``) when it is the hosting side's own:
    ``SMTP_HOST_HOSTING_SIDE`` on a cloud tenant, where every SMTP_* value comes from the process
    environment alone and the customer sets none. Its address may then be a private one, judged
    with ``hosting_side`` on the check and on every connect. None otherwise: the rule stays."""
    settings = get_settings()
    if settings.BALANCE_DEPLOYMENT != "cloud" or not settings.SMTP_HOST_HOSTING_SIDE:
        return None
    if not settings.SMTP_HOST.strip():
        return None
    return settings.SMTP_HOST, settings.SMTP_PORT


def _connects_to(host: str, port: int, named: tuple[str, int] | None) -> bool:
    """Whether a connect to ``host`` (a name or an address) on ``port`` goes to ``named`` (a host
    and a port): its port, and its name or an address its name resolves to."""
    if named is None or named[1] != port:
        return False
    host = host.strip().strip("[]").lower()
    named_host = named[0].strip().strip("[]").lower()
    if host == named_host:
        return True
    try:
        address = ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        return False
    return address in _addresses(named_host)


def _is_the_proxy(host: str, port: int) -> bool:
    """Whether a connect to ``host`` (a name or an address) on ``port`` goes to the egress proxy."""
    proxy = egress_proxy()
    return _connects_to(host, port, None if proxy is None else (proxy[1], proxy[2]))


def _port_of(url: str) -> int | None:
    try:
        return urlsplit(url.strip()).port
    except ValueError:
        return None


def _own_ports() -> set[int]:
    settings = get_settings()
    ports = {
        _BACKEND_PORT,
        _FRONTEND_PORT,
        *_DEMO_BACKEND_PORTS,
        _DEMO_FRONTEND_PORT,
        settings.LANDING_PORT,
    }
    for url in (settings.REPORT_PDF_RENDER_URL, settings.ENABLE_BANKING_REDIRECT_URL):
        port = _port_of(url or "")
        if port is not None:
            ports.add(port)
    return ports


def _is_this_machine(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Loopback, the unspecified address, or an address one of this machine's interfaces holds.

    The last is asked of the kernel: a socket binds only to an address the machine holds. It binds
    to port 0 and is closed at once; nothing is sent.
    """
    if address.is_loopback or address.is_unspecified:
        return True
    family = socket.AF_INET6 if address.version == 6 else socket.AF_INET
    try:
        with socket.socket(family, socket.SOCK_STREAM) as probe:
            probe.bind((str(address), 0))
    except OSError:
        return False
    return True


def _addresses(host: str) -> list[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    try:
        # A literal (an IPv6 zone included) is judged as written, whatever the resolver says.
        candidates = [ipaddress.ip_address(host.split("%", 1)[0])]
    except ValueError:
        try:
            infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
        except (OSError, UnicodeError):
            return []
        candidates = []
        for *_, sockaddr in infos:
            try:
                candidates.append(ipaddress.ip_address(str(sockaddr[0]).split("%", 1)[0]))
            except ValueError:
                continue
    judged: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    for address in candidates:
        judged.append(address)
        if isinstance(address, ipaddress.IPv6Address):
            # The IPv4 address an IPv6 form leads to: mapped, 6to4, Teredo, NAT64, IPv4-compatible.
            judged.extend(address.teredo or ())
            embedded = address.ipv4_mapped if address.ipv4_mapped is not None else address.sixtofour
            nat64 = any(address in network for network in _NAT64)
            if embedded is None and (nat64 or 1 < int(address) <= 0xFFFFFFFF):
                embedded = ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
            if embedded is not None:
                judged.append(embedded)
    return judged


def check_address(
    host: str, port: int | None, *, public_only: bool = False, hosting_side: bool = False
) -> None:
    """Raise ``RefusedDestination`` saying why ``host`` on ``port`` may not be a destination;
    return when it may. For a destination that is a host and a port, as the mail server is. With
    ``public_only`` every address must also be public (`_is_public`), for a destination that is
    only ever a service on the internet (SimpleFIN Bridge, #2344). On a cloud tenant every address
    must be public (#2244) unless ``hosting_side``: an address only the hosting side sets."""
    host = host.strip().strip("[]")
    if not host:
        return
    cloud = not hosting_side and get_settings().BALANCE_DEPLOYMENT == "cloud"
    for address in _addresses(host):
        if cloud and not _is_public(address):
            raise RefusedDestination(_CLOUD_REFUSAL)
        if any(address in network for network in _LINK_LOCAL):
            raise RefusedDestination(
                "The address leads to a link-local network (169.254.0.0/16 or fe80::/10), "
                "which is not allowed as a destination."
            )
        if address in _METADATA:
            raise RefusedDestination(
                "The address is a cloud metadata service's, which is not allowed as a destination."
            )
        if port in _own_ports() and _is_this_machine(address):
            raise RefusedDestination(
                f"The address leads to this app itself (port {port} on this machine), "
                "which is not allowed as a destination."
            )
        if public_only and not _is_public(address):
            raise RefusedDestination(
                "The address is not a public internet address (it is loopback, a private or local "
                "network, or a reserved range), which is not allowed as this destination."
            )


def check_destination(url: str, *, public_only: bool = False) -> None:
    """Raise ``RefusedDestination`` saying why ``url`` may not be a destination; return when it
    may. ``public_only`` as in `check_address`."""
    parts = urlsplit(url.strip())
    host = parts.hostname
    if not host:
        return
    port = _port_of(url)
    if port is None:
        port = _DEFAULT_PORTS.get(parts.scheme.lower())
    check_address(host, port, public_only=public_only)


_NOT_ON_THE_ALLOW_LIST = (
    "The destination is not one of the services a cloud instance may reach (its egress allow-list)."
)


def host_listed(host: str, listed: Iterable[str]) -> bool:
    """Whether ``host`` is one of ``listed``, where a ``*.`` entry is exactly one label more."""
    host = host.strip().strip("[]").lower().rstrip(".")
    for allowed in listed:
        if allowed.startswith("*."):
            label, _, rest = host.partition(".")
            if label and rest == allowed[2:]:
                return True
        elif host == allowed:
            return True
    return False


def cloud_egress_hosts() -> tuple[str, ...]:
    """The hosts a cloud tenant's judged sends may reach behind the egress proxy (cloud #849): the
    Apprise presets', the browsers' push services and SimpleFIN Bridge. Read from the services that
    own each list, at the call (they import this module)."""
    from app.services.notification_channels import CLOUD_APPRISE_PRESETS
    from app.services.push_notifications import CLOUD_PUSH_SERVICE_HOSTS
    from app.services.simplefin import BRIDGE_HOSTS

    presets = tuple(host for _, hosts in CLOUD_APPRISE_PRESETS.values() for host in hosts)
    return (*presets, *CLOUD_PUSH_SERVICE_HOSTS, *sorted(BRIDGE_HOSTS))


def judge_behind_proxy(url: str, *, public_only: bool = False) -> None:
    """The destination of a request sent through the egress proxy, judged before it is sent: the
    connect goes to the proxy, so it is judged here, on the name. Every address a name resolves to
    here is judged by `check_destination`, a literal as written; a name that does not resolve here
    is not refused for that alone: the tenant's network may resolve no public name, and the proxy
    resolves it and refuses what is not public itself. On a cloud tenant its host must also be one
    of `cloud_egress_hosts` (the app's own allow-list, beside the proxy's), resolved or not."""
    host = (urlsplit(url.strip()).hostname or "").strip("[]")
    if not host:
        raise RefusedDestination("The address does not resolve here, so it cannot be judged as a destination.")
    check_destination(url, public_only=public_only)
    if get_settings().BALANCE_DEPLOYMENT == "cloud" and not host_listed(host, cloud_egress_hosts()):
        raise RefusedDestination(_NOT_ON_THE_ALLOW_LIST)


def _is_public(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """An address on the public internet: none of loopback, a private network (an IPv6 unique-local
    one included), link-local, the shared address space (100.64.0.0/10), multicast, reserved or the
    unspecified address, the deprecated IPv6 site-local range (fec0::/10, which Python counts
    as global), nor an IPv6 form that is one of these (mapped, 6to4, Teredo or NAT64)."""
    if isinstance(address, ipaddress.IPv6Address) and address in _NAT64[0]:
        embedded_ipv4 = ipaddress.IPv4Address(address.packed[-4:])
        return _is_public(embedded_ipv4)
    return address.is_global and not (
        address.is_multicast
        or address.is_reserved
        or address.is_unspecified
        or address.is_loopback
        or address.is_link_local
        or address.is_private
        or (isinstance(address, ipaddress.IPv6Address) and address.is_site_local)
    )


def _judge_connect(event: str, args: tuple[Any, ...]) -> None:
    """An audit hook: in a send, a socket about to connect (or send UDP) is judged on that address."""
    if event not in ("socket.connect", "socket.sendto"):
        return
    refused = _SEND.get()
    sock, address = args[0], args[-1]
    if refused is None or sock.family not in (socket.AF_INET, socket.AF_INET6) or not isinstance(address, tuple):
        return
    host = address[0].decode("ascii", "replace") if isinstance(address[0], bytes | bytearray) else str(address[0])
    try:
        if not _addresses(host.strip().strip("[]")):  # the connect resolves it again, in C: judge or refuse
            raise RefusedDestination("The address does not resolve here, so it cannot be judged as a destination.")
        port = int(address[1])
        side = _is_the_proxy(host, port) or _connects_to(host, port, _SEND_HOSTING_SIDE.get())
        check_address(host, port, hosting_side=side)
    except RefusedDestination as exc:
        refused.append(exc)
        sock.close()
        raise


def _judge_requests_behind_proxy() -> None:
    """Behind the egress proxy requests connects only to the proxy, so the audit hook never sees
    the destination: in a send, each request requests sends (each hop of a redirect too) is judged
    on its URL first. Outside a send, or without a proxy, nothing changes."""
    from requests.adapters import HTTPAdapter  # Here, not at the top: the boot does not load it.

    send = HTTPAdapter.send

    @functools.wraps(send)
    def judged(self: HTTPAdapter, request: Any, *args: Any, **kwargs: Any) -> Any:
        refused = _SEND.get()
        if refused is not None and egress_proxy() is not None:
            try:
                judge_behind_proxy(request.url or "")
            except RefusedDestination as exc:
                refused.append(exc)
                raise
        return send(self, request, *args, **kwargs)

    # Process-wide like the audit hook, and as inert outside a send: Apprise's plugins post through
    # requests' module functions, so no session of ours can carry the check.
    HTTPAdapter.send = judged  # type: ignore[method-assign]  # the class's own method, wrapped once


@functools.cache
def _hook() -> None:
    sys.addaudithook(_judge_connect)  # once per process, on the first send: it cannot be removed
    _judge_requests_behind_proxy()


@contextmanager
def connections_judged(*, hosting_side: tuple[str, int] | None = None) -> Iterator[list[RefusedDestination]]:
    """Each connect this thread or task makes in it is judged on its address before a byte leaves; a
    refusal raises there and is kept in the list yielded. A thread the sender starts is outside it.
    ``hosting_side`` names a host and port only the hosting side sets (`hosting_side_mail_server`):
    a connect to it is judged as `check_address` judges with ``hosting_side``."""
    _hook()
    refused: list[RefusedDestination] = []
    token = _SEND.set(refused)
    side_token = _SEND_HOSTING_SIDE.set(hosting_side)
    try:
        yield refused
    finally:
        _SEND_HOSTING_SIDE.reset(side_token)
        _SEND.reset(token)


@contextmanager
def judged_send(*, hosting_side: tuple[str, int] | None = None) -> Iterator[None]:
    """``connections_judged`` for one send: a refusal it kept leaves it, even out of an exception group."""
    with connections_judged(hosting_side=hosting_side) as refused:
        try:
            yield
        except Exception:
            if not refused:
                raise
    if refused:
        raise refused[0] from None


def _judged_for_connect(
    host: str, port: int, *, public_only: bool = False, hosting_side: bool = False
) -> list[str]:
    """The addresses ``host`` resolves to, looked up once and each judged on ``port`` (and, with
    ``public_only``, held to public addresses; ``hosting_side`` as in `check_address`): the only
    ones a connect may go to. Empty when the name does not resolve."""
    host = host.strip().strip("[]")
    try:
        ipaddress.ip_address(host.split("%", 1)[0])
        found = [host]
    except ValueError:
        try:
            infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except (OSError, UnicodeError):
            return []
        found = list(dict.fromkeys(str(i[4][0]) for i in infos if i[0] in (socket.AF_INET, socket.AF_INET6)))
    for address in found:
        check_address(address, port, public_only=public_only, hosting_side=hosting_side)
    return found


def judged_transport(
    *, public_only: bool = False, hosting_side: bool = False, **options: Any
) -> httpx.AsyncHTTPTransport:
    """An httpx transport (``options`` are its own) that connects only to an address it judged, for
    an async sender's client; with ``public_only`` only to a public one, and ``hosting_side`` for an
    address only the hosting side sets (both as in `check_address`). The audit
    hook cannot: uvicorn runs on uvloop when it is installed, which resolves and connects in libuv.
    TLS still checks the certificate against the name. Behind the egress proxy (not for a
    ``hosting_side`` address) it goes through the proxy, whose own address is judged as the hosting
    side's, and each request's destination is judged on its name before it is sent."""
    import httpcore  # Here, not at the top: the boot does not load the HTTP client.
    import httpx

    proxy = None if hosting_side else egress_proxy()

    class _JudgedBackend(httpcore.AsyncNetworkBackend):
        def __init__(self, inner: httpcore.AsyncNetworkBackend) -> None:
            self._inner = inner

        async def connect_tcp(
            self,
            host: str,
            port: int,
            timeout: float | None = None,
            local_address: str | None = None,
            socket_options: Iterable[Any] | None = None,
        ) -> httpcore.AsyncNetworkStream:
            failed = httpcore.ConnectError("The name does not resolve.")
            # The proxy is the hosting side's own address; anything else as asked.
            # httpcore connects to the proxy by the name its URL holds, so no lookup is needed here.
            side = hosting_side or (proxy is not None and (host.strip("[]").lower(), port) == (proxy[1].lower(), proxy[2]))
            for address in await asyncio.to_thread(
                _judged_for_connect, host, port, public_only=public_only and not side, hosting_side=side
            ):
                try:
                    return await self._inner.connect_tcp(
                        address, port, timeout=timeout, local_address=local_address, socket_options=socket_options
                    )
                except httpcore.ConnectError as exc:
                    failed = exc
            raise failed

        async def sleep(self, seconds: float) -> None:
            await self._inner.sleep(seconds)

    class _JudgedTransport(httpx.AsyncHTTPTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            if proxy is not None:  # the connect goes to the proxy: the destination is judged here
                await asyncio.to_thread(judge_behind_proxy, str(request.url), public_only=public_only)
            return await super().handle_async_request(request)

    transport = _JudgedTransport(proxy=proxy[0] if proxy is not None else None, **options)
    transport._pool._network_backend = _JudgedBackend(transport._pool._network_backend)
    return transport


def check_apprise_target(url: str) -> None:
    """``check_destination`` for one Apprise URL (Apprise sends to each URL a target splits into),
    for the host and port Apprise parses out of it (a query `port` outranks the URL's, read as int()
    reads it), for a server its query names (on that port or one beside it), and for a file the
    plugin downloads, read as the plugin reads it (unquoted twice). No vapid, no local file."""
    import apprise  # Here, not at the top: the boot does not load Apprise.
    from apprise.utils.parse import GET_SCHEMA_RE, parse_urls

    if parse_urls(url.strip()) != [url.strip()]:
        raise RefusedDestination(
            "The target is not exactly one Apprise URL, which is not allowed as a destination."
        )
    scheme = GET_SCHEMA_RE.match(url.strip())
    schema = scheme.group("schema").lower() if scheme is not None else ""
    if schema == "vapid":
        raise RefusedDestination(
            "A web push channel (vapid://) posts to whatever address its subscription file names, "
            "which no check judges, so it is not allowed as a destination."
        )
    check_destination(url)
    parsed = apprise.URLBase.parse_url(url.strip(), verify_host=False) or {}
    raw_port = parsed.get("port")
    try:
        port = int(raw_port) if raw_port else _port_of(url)
    except (TypeError, ValueError):
        port = _port_of(url)
    check_address(str(parsed.get("host") or ""), port)
    qsd = parsed.get("qsd") or {}
    for key in _APPRISE_SERVER_PARAMS:
        value = apprise.URLBase.unquote(qsd.get(key) or "").strip()
        try:
            named = urlsplit(f"//{value}")
            host, named_port = named.hostname or value, named.port
        except ValueError:
            host, named_port = value, None
        check_address(host, named_port or port)
    for key in _APPRISE_FILE_PARAMS:
        location = apprise.URLBase.unquote(qsd.get(key) or "")
        found = GET_SCHEMA_RE.match(location)
        kind = found.group("schema").lower() if found is not None else "file"
        if not location or (found is None and key == "template" and schema in _APPRISE_TEMPLATE_NAMES):
            continue
        if kind in _DEFAULT_PORTS:
            check_apprise_target(location)
            if (apprise.URLBase.parse_url(location, verify_host=False) or {}).get("redirect"):
                raise RefusedDestination(
                    "A file the target names asks to follow a redirect, whose address no check "
                    "judges, which is not allowed."
                )
        elif kind == "file":
            raise RefusedDestination(
                "A file the target names is on this machine: Apprise would read it as this "
                "service's user and send on what it holds, so it is not allowed."
            )
        else:
            raise RefusedDestination(
                "A file the target names is not a web address, which is not allowed as a "
                "destination."
            )
