"""SimpleFIN Bridge client (#1795): the protocol, and nothing of the ledger.

The reader brings their own SimpleFIN Bridge subscription; Balance holds no SimpleFIN account and
is never an intermediary. The protocol (2.0, https://www.simplefin.org/protocol.html):

1. The setup token the reader pastes is the base64 of a claim URL.
2. One ``POST`` to that URL answers with the access URL, ``https://user:pass@host/path``. After it
   the setup token no longer works: a 403 there means someone claimed it first, and the reader is
   told the token may have leaked, so they can disable it at the bridge.
3. ``GET {access URL}/accounts?version=2`` with HTTP Basic auth, and ``start-date`` / ``end-date``
   (Unix time, the end exclusive), ``pending=1``, ``account=`` and ``balances-only=1``. A 403 means
   the access was revoked or disabled; the answer's ``errlist`` is shown to the reader, cleaned.

HTTPS only, certificates verified, a timeout and a size bound (`MAX_ANSWER_BYTES`, #1998) on every
call, no redirect followed. Only SimpleFIN Bridge's own hosts are spoken to (#1993), and only where
the outbound rules allow (`outbound_destination`): a token or an access URL naming another host is
refused unsent. Every address such a host resolves to must be public (#2344, ``public_only`` in
`outbound_destination`): on the check before each call and again on each connect, which goes to an
address judged (DNS rebinding). The URL a request goes to is rebuilt on the bridge's own origin from
`BRIDGE_HOSTS`, so no host a token or a stored access URL names is ever the one asked.

THE ACCESS URL IS A BANK SECRET. This module never logs a URL, never quotes an HTTP library's error
text (it can carry the URL) and chains no exception that could: a failure is a `SimpleFinError`
whose message is a sentence written here. The credentials never ride in a request's URL either:
they are taken out of it and sent as the Basic auth header.
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from functools import partial
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote, urlsplit, urlunsplit

from app.core.money import decimal_from_json, to_float_for_unconverted
from app.core.redaction import redact_sensitive_text
from app.services.outbound_destination import (
    RefusedDestination,
    check_destination,
    judged_transport,
)

if TYPE_CHECKING:
    import httpx

logger = logging.getLogger(__name__)

#: Every call ends within this, connect and read alike.
TIMEOUT_SECONDS = 30.0
#: The most of one answer read (#1998): some 80,000 rows of `/accounts`; more is refused unread.
MAX_ANSWER_BYTES = 32 * 1024 * 1024
#: A setup token is the base64 of one URL; anything longer is not one.
_MAX_TOKEN_CHARS = 2048
#: SimpleFIN Bridge's hosts, the only ones a claim or an access URL may name; the catalogue's row.
BRIDGE_HOSTS = frozenset({"beta-bridge.simplefin.org", "bridge.simplefin.org"})
#: The port SimpleFIN Bridge expects (443).
BRIDGE_PORT = 443
#: How much of one `errlist` message reaches the reader.
_MAX_MESSAGE_CHARS = 300
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")

# The error codes a route answers with, and the frontend maps to a sentence.
SETUP_INVALID = "simplefin.token_invalid"
SETUP_CLAIMED = "simplefin.token_claimed"
DESTINATION_REFUSED = "simplefin.destination_refused"
UNREACHABLE = "simplefin.unreachable"
PROVIDER_ERROR = "simplefin.provider_error"
ACCESS_REVOKED = "simplefin.access_revoked"
PAYMENT_REQUIRED = "simplefin.payment_required"


class SimpleFinError(Exception):
    """A SimpleFIN call that did not give what it asked for. ``code`` is one of the codes above;
    the message is a sentence for the reader and never carries a URL or a credential."""

    def __init__(self, code: str, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


@dataclass(frozen=True)
class ErrorEntry:
    """One `errlist` entry, its message cleaned (`clean_message`)."""

    code: str
    message: str
    conn_id: str | None = None
    account_id: str | None = None


@dataclass(frozen=True)
class Connection:
    """One bank connection at the bridge: an institution and the accounts it holds."""

    conn_id: str
    name: str
    org_url: str | None = None


@dataclass(frozen=True)
class SimpleFinAccount:
    """One account as SimpleFIN states it. Amounts arrive as strings and are read as floats
    (ADR-0003); a balance that does not read is None, never a zero."""

    id: str
    name: str
    conn_id: str | None
    currency: str
    balance: float | None
    balance_date: datetime | None
    transactions: list[dict[str, Any]] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class AccountSet:
    """What one ``/accounts`` call answered."""

    accounts: list[SimpleFinAccount]
    connections: list[Connection]
    errors: list[ErrorEntry]


def clean_message(text: object) -> str:
    """A message from the bridge, fit to show: no control character, no credential, no URL
    userinfo (the log redaction's own rules, `redact_sensitive_text`), and a bounded length."""
    return redact_sensitive_text(_CONTROL_CHARS.sub(" ", str(text)), max_length=_MAX_MESSAGE_CHARS)


def read_amount(value: object) -> float | None:
    """`read_amount_exact` as the float the sync computes with (ADR-0003 until #1849), through the
    money core's one conversion (#1848); None where it reads no amount, or one past what a float
    holds."""
    exact = read_amount_exact(value)
    if exact is None:
        return None
    try:
        return to_float_for_unconverted(exact)
    except ValueError:
        return None


def read_amount_exact(value: object) -> Decimal | None:
    """A SimpleFIN amount (a numeric string; a number, where a bridge sends one) read into a
    `Decimal`, exactly (#1848), or None when it is not a finite number."""
    try:
        return decimal_from_json(value)
    except (TypeError, ValueError):
        return None


def read_moment(value: object) -> datetime | None:
    """A SimpleFIN timestamp (Unix seconds) as an aware UTC moment, or None for 0 or nonsense."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        seconds = int(float(str(value)))
    except (ValueError, OverflowError):
        return None
    if seconds <= 0:
        return None
    try:
        return datetime.fromtimestamp(seconds, tz=UTC)
    except (OverflowError, OSError, ValueError):
        return None


def claim_url_of(setup_token: str) -> str:
    """The claim URL a setup token carries, or `SimpleFinError(SETUP_INVALID)`."""
    text = "".join(str(setup_token).split())
    refused = SimpleFinError(
        SETUP_INVALID,
        "This is not a SimpleFIN setup token. Copy the whole token SimpleFIN Bridge shows after "
        "'Create setup token' and paste it again.",
    )
    if not text or len(text) > _MAX_TOKEN_CHARS:
        raise refused
    standard = text.replace("-", "+").replace("_", "/")
    try:
        decoded = base64.b64decode(standard + "=" * (-len(standard) % 4), validate=True)
        url = decoded.decode("ascii").strip()
    except (binascii.Error, ValueError):
        raise refused from None
    parts = _https_parts(url, refused)
    if parts.username or parts.password:
        raise refused
    return url


def _https_parts(url: str, refused: SimpleFinError) -> Any:
    """`urlsplit(url)` when it is an https URL with a host and no whitespace, else `refused`."""
    if any(ch.isspace() for ch in url):
        raise refused
    try:
        parts = urlsplit(url)
        host = parts.hostname
        # A port that does not parse raises here rather than inside the HTTP library.
        port = parts.port
    except ValueError:
        raise refused from None
    if port not in (None, BRIDGE_PORT):
        raise SimpleFinError(
            DESTINATION_REFUSED,
            f"SimpleFIN is only spoken to on port {BRIDGE_PORT}.",
        )
    if not parts.scheme:
        raise refused
    if parts.scheme.lower() != "https":
        raise SimpleFinError(
            DESTINATION_REFUSED,
            "SimpleFIN is only spoken to over https, and this address is not https.",
        )
    if not host:
        raise refused
    return parts


def split_access_url(access_url: str) -> tuple[str, str, str]:
    """(base URL without credentials, user, password) of an access URL; `SimpleFinError` when it is
    not an https URL carrying both."""
    refused = SimpleFinError(
        PROVIDER_ERROR, "SimpleFIN answered the claim with something that is not an access URL."
    )
    parts = _https_parts(access_url.strip(), refused)
    if not parts.username or parts.password is None:
        raise refused
    netloc = parts.hostname if ":" not in parts.hostname else f"[{parts.hostname}]"
    if parts.port is not None:
        netloc = f"{netloc}:{parts.port}"
    base = urlunsplit(("https", netloc, parts.path.rstrip("/"), "", ""))
    return base, unquote(parts.username), unquote(parts.password)


async def _allowed(url: str) -> str:
    """The URL rebuilt on SimpleFIN Bridge's own origin, when it is https, its host is one of
    `BRIDGE_HOSTS`, every address that host resolves to is public (``public_only``, #2344) and
    `outbound_destination` allows it (in a thread); `SimpleFinError(DESTINATION_REFUSED)` otherwise.
    The host of the URL returned is the constant from `BRIDGE_HOSTS`, never the one passed in, and
    it carries no userinfo or fragment: the URL a request may be sent to."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    origin = next((f"https://{known}" for known in sorted(BRIDGE_HOSTS) if known == host), None)
    if origin is None:
        # Detectable without the address (a bank secret, and a name the reader chose): cloud #849.
        logger.warning("SimpleFIN: the address given names a host other than SimpleFIN Bridge; refused unsent.")
        raise SimpleFinError(
            DESTINATION_REFUSED,
            "SimpleFIN is only spoken to at SimpleFIN Bridge over https, and this address is not there.",
        )
    if parts.port is not None:
        origin = f"{origin}:{parts.port}"
    safe = f"{origin}{parts.path}" + (f"?{parts.query}" if parts.query else "")
    try:
        await asyncio.to_thread(partial(check_destination, safe, public_only=True))
    except RefusedDestination as exc:
        # The message names the rule, never the address.
        raise SimpleFinError(DESTINATION_REFUSED, str(exc)) from None
    return safe


def _client() -> httpx.AsyncClient:
    # Imported here and not at the top: the HTTP client is not loaded at boot for a feature an
    # install may never use (`scripts/check_boot_import_graph.py`).
    import httpx

    return httpx.AsyncClient(
        timeout=httpx.Timeout(TIMEOUT_SECONDS), transport=judged_transport(public_only=True, verify=True), follow_redirects=False
    )


def _unreachable(stage: str, exc: Exception) -> SimpleFinError:
    # The class name only: an HTTP library's error text can carry the URL.
    logger.warning("SimpleFIN %s failed: %s", stage, type(exc).__name__)
    return SimpleFinError(
        UNREACHABLE, "SimpleFIN could not be reached. Try again later; nothing was changed."
    )


async def _body(response: httpx.Response) -> bytes:
    """The streamed answer's body, read no further than `MAX_ANSWER_BYTES` (#1998)."""
    declared = response.headers.get("content-length", "")
    size = int(declared) if declared.isdigit() else 0
    body = bytearray()
    if size <= MAX_ANSWER_BYTES:
        async for chunk in response.aiter_bytes():
            body += chunk
            if len(body) > MAX_ANSWER_BYTES:
                break
    if max(size, len(body)) > MAX_ANSWER_BYTES:
        logger.warning("SimpleFIN answered more than %d bytes; the answer was not read.", MAX_ANSWER_BYTES)
        raise SimpleFinError(
            PROVIDER_ERROR, "SimpleFIN answered with more than one answer may hold; nothing was stored."
        )
    return bytes(body)


async def claim(setup_token: str) -> str:
    """Exchange a setup token for the access URL: one POST, after which the token is spent."""
    import httpx

    url = await _allowed(claim_url_of(setup_token))
    try:
        async with _client() as client, client.stream("POST", url) as response:
            body = await _body(response)
    except RefusedDestination as exc:
        raise SimpleFinError(DESTINATION_REFUSED, str(exc)) from None
    except httpx.HTTPError as exc:
        raise _unreachable("claim", exc) from None
    if response.status_code == 403:
        logger.warning("SimpleFIN refused the claim (403).")
        raise SimpleFinError(
            SETUP_CLAIMED,
            "SimpleFIN refused this setup token: it does not exist or it was already claimed. If "
            "you did not claim it yourself, someone else may have — the token may have leaked. "
            "Disable it at SimpleFIN Bridge, then create a new one.",
            status_code=403,
        )
    if not response.is_success:
        logger.warning("SimpleFIN claim answered %d.", response.status_code)
        raise SimpleFinError(
            PROVIDER_ERROR,
            f"SimpleFIN answered the claim with HTTP {response.status_code}; nothing was stored.",
            status_code=response.status_code,
        )
    access_url = body.decode("utf-8", "replace").strip()
    base, _user, _password = split_access_url(access_url)
    await _allowed(base)
    return access_url


async def fetch_accounts(
    access_url: str,
    *,
    start: datetime | None = None,
    end: datetime | None = None,
    balances_only: bool = False,
    account_ids: tuple[str, ...] = (),
) -> AccountSet:
    """``GET /accounts?version=2`` for the window [start, end), pending rows included."""
    import httpx

    split_base, user, password = split_access_url(access_url)
    base = await _allowed(split_base)
    params: list[tuple[str, str | int | float | bool | None]] = [("version", "2")]
    if start is not None:
        params.append(("start-date", str(int(start.timestamp()))))
    if end is not None:
        params.append(("end-date", str(int(end.timestamp()))))
    params.append(("balances-only", "1") if balances_only else ("pending", "1"))
    params.extend(("account", account_id) for account_id in account_ids)
    try:
        async with _client() as client, client.stream(
            "GET",
            f"{base}/accounts",
            params=params,
            auth=httpx.BasicAuth(user, password),
            headers={"Accept": "application/json"},
        ) as response:
            body = await _body(response)
    except RefusedDestination as exc:
        raise SimpleFinError(DESTINATION_REFUSED, str(exc)) from None
    except httpx.HTTPError as exc:
        raise _unreachable("accounts", exc) from None
    if response.status_code == 403:
        logger.warning("SimpleFIN refused the access URL (403): the connection is revoked or disabled.")
        raise SimpleFinError(
            ACCESS_REVOKED,
            "SimpleFIN refused access: the connection was revoked or disabled at SimpleFIN Bridge. "
            "Syncing has stopped. Disconnect, create a new setup token and connect again.",
            status_code=403,
        )
    if response.status_code == 402:
        logger.warning("SimpleFIN answered 402: the subscription needs payment.")
        raise SimpleFinError(
            PAYMENT_REQUIRED,
            "SimpleFIN Bridge asks for payment: the subscription has lapsed. Renew it at SimpleFIN "
            "Bridge; the next sync picks up where this one stopped.",
            status_code=402,
        )
    if not response.is_success:
        logger.warning("SimpleFIN /accounts answered %d.", response.status_code)
        raise SimpleFinError(
            PROVIDER_ERROR,
            f"SimpleFIN answered HTTP {response.status_code}; the next sync tries again.",
            status_code=response.status_code,
        )
    try:
        payload = json.loads(body)
    except ValueError:
        payload = None
    if not isinstance(payload, dict):
        logger.warning("SimpleFIN /accounts answered a body that is not a JSON object.")
        raise SimpleFinError(
            PROVIDER_ERROR, "SimpleFIN answered with something that could not be read."
        )
    return parse_account_set(payload)


def parse_account_set(payload: dict[str, Any]) -> AccountSet:
    """The answer of ``/accounts`` as data: version 2's ``errlist`` and ``connections``, and
    version 1's string ``errors`` and per-account ``org`` read the same way."""
    errors: list[ErrorEntry] = []
    for entry in payload.get("errlist") or []:
        if isinstance(entry, dict):
            errors.append(
                ErrorEntry(
                    code=str(entry.get("code") or "gen"),
                    message=clean_message(entry.get("msg") or entry.get("message") or ""),
                    conn_id=_text(entry.get("conn_id")),
                    account_id=_text(entry.get("account_id")),
                )
            )
    for entry in payload.get("errors") or []:
        if isinstance(entry, str) and entry.strip():
            errors.append(ErrorEntry(code="gen", message=clean_message(entry)))

    connections: dict[str, Connection] = {}
    for entry in payload.get("connections") or []:
        if isinstance(entry, dict) and _text(entry.get("conn_id")):
            conn_id = str(entry["conn_id"])
            connections[conn_id] = Connection(
                conn_id=conn_id,
                name=clean_message(entry.get("name") or entry.get("org_id") or conn_id)[:120],
                org_url=_text(entry.get("org_url")),
            )

    accounts: list[SimpleFinAccount] = []
    for entry in payload.get("accounts") or []:
        if not isinstance(entry, dict) or not _text(entry.get("id")):
            continue
        account_conn = _text(entry.get("conn_id"))
        org = entry.get("org")
        if account_conn is None and isinstance(org, dict):
            # Version 1 names the institution on every account instead.
            account_conn = _text(org.get("id")) or _text(org.get("domain")) or _text(org.get("name"))
            if account_conn is not None and account_conn not in connections:
                connections[account_conn] = Connection(
                    conn_id=account_conn,
                    name=clean_message(org.get("name") or org.get("domain") or account_conn)[:120],
                    org_url=_text(org.get("url")),
                )
        transactions = [row for row in entry.get("transactions") or [] if isinstance(row, dict)]
        extra = entry.get("extra")
        accounts.append(
            SimpleFinAccount(
                id=str(entry["id"]),
                name=str(entry.get("name") or "").strip() or str(entry["id"]),
                conn_id=account_conn,
                currency=str(entry.get("currency") or "").strip(),
                balance=read_amount(entry.get("balance")),
                balance_date=read_moment(entry.get("balance-date")),
                transactions=transactions,
                extra=extra if isinstance(extra, dict) else {},
            )
        )
    return AccountSet(accounts=accounts, connections=list(connections.values()), errors=errors)


def _text(value: object) -> str | None:
    if value is None or isinstance(value, (dict, list)):
        return None
    text = str(value).strip()
    return text or None
