"""Trusted-proxy-aware client IP resolution for rate-limiting and audit.

Shared so public endpoints key their throttles on the genuine client IP rather than the
reverse proxy's (behind a proxy, ``request.client.host`` is always the proxy, collapsing
a per-IP limit into one global bucket). ``X-Forwarded-For`` is trusted **only** when the
direct peer is a configured trusted proxy: a trusted proxy appends the peer it observed to
the RIGHT of any client-supplied header, so the right-most hop that is not itself a trusted
proxy is the genuine client — using the left-most entry would let a client spoof its IP.
"""
from __future__ import annotations

import contextlib
import ipaddress
import logging
from functools import lru_cache

from fastapi import Request

from app.core.config import get_settings

logger = logging.getLogger(__name__)

_IpNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network
_IpAddress = ipaddress.IPv4Address | ipaddress.IPv6Address

#: The IPv4-mapped block, which the frontend proxy (Node's ``BlockList``) reads as IPv4 itself.
_EVERY_IPV4_MAPPED = ipaddress.IPv6Network("::ffff:0:0/96")


def trusts_every_address(net: _IpNetwork) -> bool:
    """A range of every address, judged by what it trusts (#2019): a ``/0``, or an IPv6 range
    holding the IPv4-mapped block, which trusts every IPv4 peer."""
    return net.prefixlen == 0 or (net.version == 6 and _EVERY_IPV4_MAPPED.subnet_of(net))


@lru_cache(maxsize=8)
def _parse_trusted_proxies(raw: str) -> tuple[_IpNetwork, ...]:
    nets: list[_IpNetwork] = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            net = ipaddress.ip_network(part, strict=False)
        except ValueError:
            continue
        if trusts_every_address(net):
            # A RANGE OF EVERY ADDRESS IS NEVER A PROXY (#1383): any visitor could name their host.
            logger.warning("TRUSTED_PROXY_IPS: '%s' would trust every address; it is ignored.", part)
            continue
        nets.append(net)
    return tuple(nets)


def _is_trusted_proxy(ip: str, nets: tuple[_IpNetwork, ...]) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    # One address in both forms, as the frontend proxy reads it: a dual-stack listener hands an IPv4
    # peer over as ::ffff:a.b.c.d (#2122), and an entry may be written in either form (#2154).
    other: _IpAddress | None = (
        addr.ipv4_mapped
        if isinstance(addr, ipaddress.IPv6Address)
        else ipaddress.IPv6Address(f"::ffff:{addr}")
    )
    return any(addr in net or (other is not None and other in net) for net in nets)


def resolve_client_ip(request: Request) -> str:
    """Return the genuine client IP for rate-limiting/audit, trusting ``X-Forwarded-For``
    only when the direct peer is a configured trusted proxy. Falls back to the direct
    peer, or ``"unknown"`` when no peer is available."""
    peer = (request.client.host if request.client else "") or ""
    nets = _parse_trusted_proxies(get_settings().TRUSTED_PROXY_IPS)
    if peer and nets and _is_trusted_proxy(peer, nets):
        forwarded = request.headers.get("x-forwarded-for", "")
        hops = [hop.strip() for hop in forwarded.split(",") if hop.strip()]
        for hop in reversed(hops):
            if not _is_trusted_proxy(hop, nets):
                return hop
    return peer or "unknown"


def rate_key(address: str) -> str:
    """What a per-client brake counts an address under: an IPv4 address as itself, an IPv6 one
    as its /64, which one machine usually holds whole, and an IPv4-mapped one as its IPv4 address.
    Anything that is no address counts as itself. The waitlist (#2080) and the sign-in brakes.
    """
    try:
        found = ipaddress.ip_address(address)
    except ValueError:
        return address
    if isinstance(found, ipaddress.IPv6Address):
        if found.ipv4_mapped is not None:
            return str(found.ipv4_mapped)
        return str(ipaddress.IPv6Network((found, 64), strict=False))
    return str(found)


def network_key(address: str, *, ipv4_bits: int = 24) -> str:
    """The network a per-network brake counts an address under: an IPv6 address as its /48, an
    IPv4 one as its /``ipv4_bits`` (the sign-in brake's /24, #2939; at 32 the address itself), an
    IPv4-mapped one as its IPv4 address. Anything that is no address counts as itself.

    A /48 is what one site is usually given, so an address stepped through its /64s gets no fresh
    budget: the sign-in brake's networks and the sync and assistant limits (#2835).
    """
    try:
        found = ipaddress.ip_address(address)
    except ValueError:
        return address
    if isinstance(found, ipaddress.IPv6Address) and found.ipv4_mapped is not None:
        found = found.ipv4_mapped
    bits = ipv4_bits if found.version == 4 else 48
    if bits == found.max_prefixlen:
        return str(found)
    return str(ipaddress.ip_network(f"{found}/{bits}", strict=False))


def bypassed(request: Request, proxies: list[str]) -> bool:
    """Whether ``proxies`` name an address and none of the trusted hops ``resolve_client_ip`` walks
    is one of them (#2083); a visitor's own copy of one stands left of where the walk stops."""
    wanted = _parse_trusted_proxies(",".join(proxies))
    if not wanted:
        return False
    peer = (request.client.host if request.client else "") or ""
    nets = _parse_trusted_proxies(get_settings().TRUSTED_PROXY_IPS)
    hops = [hop.strip() for hop in request.headers.get("x-forwarded-for", "").split(",") if hop.strip()]
    for hop in [peer, *reversed(hops)]:
        if not _is_trusted_proxy(hop, nets):
            return True
        if _is_trusted_proxy(hop, wanted):
            return False
    return True


def forwarded_headers_trusted(request: Request) -> bool:
    """Whether this request's ``X-Forwarded-Host`` / ``X-Forwarded-Proto`` may be believed.

    The peer test ``resolve_client_ip`` applies to ``X-Forwarded-For`` (#1116): the two decide the
    passkey RP ID and origin (``auth.py``) and the cookie's ``Secure`` flag (``deps.py``), and a
    peer outside ``TRUSTED_PROXY_IPS`` could bind a passkey to a host of its choice. The bundled
    frontend proxy is loopback, trusted by default, and states what it observed unless ITS peer is
    trusted (``frontend/lib/proxy-headers.mjs``); a caller on the backend port directly is held to
    this test. A connection that arrived on a loopback address is that proxy's, whatever client
    uvicorn's own proxy headers (on in the unit, trusting 127.0.0.1) put there (#2166).
    """
    peer = (request.client.host if request.client else "") or ""
    local = str((request.scope.get("server") or ("",))[0] or "")
    with contextlib.suppress(ValueError):
        if ipaddress.ip_address(local).is_loopback:
            peer = local
    nets = _parse_trusted_proxies(get_settings().TRUSTED_PROXY_IPS)
    return bool(peer and nets and _is_trusted_proxy(peer, nets))


# THE TWO ENTRIES A SAVE CAN NEVER REMOVE: the bundled frontend proxy, loopback to the backend.
# Off the list, every visitor shares the rate-limit bucket `127.0.0.1`, the passkey RP ID becomes
# the proxy's rewritten Host, and the cookie loses `Secure` (#1116).
LOOPBACK_ENTRIES: tuple[str, str] = ("127.0.0.1", "::1")


class TrustedProxiesError(ValueError):
    """A TRUSTED_PROXY_IPS value the server refuses, with the reason a reader can act on."""


def normalise_trusted_proxies(raw: str, requester_ip: str | None) -> str:
    """The canonical TRUSTED_PROXY_IPS for a value saved from the screen — loopback first, always.

    Server-side, not only in the screen: a PUT that omits the loopback entries comes back with them
    put back, and additions are what a save can change. Refused, with the reason: an entry that is
    not an address or a CIDR; a range of every address (`trusts_every_address`); and any range that
    contains the requester's own resolved address, in either form — a proxy trusted about the visitor's
    host is the last thing a visitor should be able to make of themselves.
    """
    additions: list[str] = []
    seen: set[str] = set(LOOPBACK_ENTRIES)
    requester = None
    if requester_ip:
        try:
            requester = ipaddress.ip_address(requester_ip)
        except ValueError:
            requester = None
    # The saver in both forms the frontend proxy reads as one address (#2019).
    forms = [requester] if requester is not None else []
    if isinstance(requester, ipaddress.IPv4Address):
        forms.append(ipaddress.IPv6Address(f"::ffff:{requester}"))
    elif requester is not None and requester.ipv4_mapped is not None:
        forms.append(requester.ipv4_mapped)
    for part in raw.split(","):
        entry = part.strip()
        if not entry:
            continue
        try:
            net = ipaddress.ip_network(entry, strict=False)
        except ValueError as exc:
            raise TrustedProxiesError(f"'{entry}' is not an IP address or a CIDR range.") from exc
        if trusts_every_address(net):
            raise TrustedProxiesError(f"'{entry}' would trust every address on the internet.")
        canonical = str(net.network_address) if net.num_addresses == 1 else str(net)
        if canonical in seen:
            continue
        if any(form.version == net.version and form in net for form in forms):
            raise TrustedProxiesError(
                f"'{entry}' contains your own address ({requester}); a range that trusts the "
                "person saving it is not a proxy."
            )
        seen.add(canonical)
        additions.append(canonical)
    return ",".join([*LOOPBACK_ENTRIES, *additions])
