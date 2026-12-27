from __future__ import annotations

"""Authentication endpoints: setup, login, 2FA, session management.

Open paths (no session required): ``/auth/status``, ``/auth/setup*``,
``/auth/login*``. These exceptions live in :data:`app.api.deps._OPEN_AUTH_PREFIXES`.
"""

import asyncio
import base64
import hashlib
import hmac
import logging
import math
import secrets
import time
from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from urllib.parse import SplitResult, urlsplit

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.exceptions import HTTPException
from sqlalchemy import delete as sa_delete
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    DEVICE_COOKIE_DAYS,
    SESSION_COOKIE_NAME,
    _is_demo_subprocess,
    clear_session_cookie,
    get_current_session,
    get_db,
    presented_device_token,
    presented_session_token,
    presented_session_tokens,
    require_user,
    session_cookie_name,
    set_device_cookie,
    set_session_cookie,
)
from app.core import password_policy, security
from app.core.client_ip import forwarded_headers_trusted, network_key, rate_key, resolve_client_ip
from app.core.config import get_settings
from app.core.pending_totp import sign_pending_totp, verify_pending_totp
from app.models.auth import AuthSession, AuthUser, AuthWebAuthnCredential
from app.schemas.auth import (
    AuthSessionRead,
    AuthStatus,
    ChangePasswordRequest,
    LoginChallengeResponse,
    LoginRequest,
    MeResponse,
    PasswordResetCheckRequest,
    PasswordResetCheckResponse,
    PasswordResetRequest,
    RecoveryCodesResponse,
    RecoveryCodesStatus,
    RegenerateRecoveryCodesRequest,
    SetupBeginResponse,
    SetupConfirmRequest,
    SetupConfirmResponse,
    SetupRequest,
    StepUpRequest,
    TotpReenrollBeginRequest,
    TotpReenrollBeginResponse,
    TotpReenrollConfirmRequest,
    TotpVerifyRequest,
    WebAuthnAuthenticationOptionsRequest,
    WebAuthnAuthenticationVerifyRequest,
    WebAuthnCeremonyOptionsResponse,
    WebAuthnCredentialRead,
    WebAuthnRegisterOptionsRequest,
    WebAuthnRegistrationVerifyRequest,
    WebAuthnResetCredentialsRequest,
    WebAuthnVerifyResponse,
)
from app.services import (
    api_key_service,
    app_lock,
    auth_service,
    backup_health,
    backup_recovery_key,
    password_reset_service,
    session_device,
    webauthn_service,
)
from app.services.connection_status import visit_bypasses_the_proxy

logger = logging.getLogger(__name__)
# One line per security event, on a logger of its own (#2029): the kind, the client and, where known,
# the user. `user=`, not `username=`: the redaction filter masks every `*name=` field.
_security_logger = logging.getLogger("app.security")
_SECURITY_EVENT_LEVELS = {
    "account_locked": logging.WARNING,
    "login_brake": logging.WARNING,
    "login_global_brake": logging.WARNING,
    "password_reset_check": logging.INFO,
    "password_reset_done": logging.WARNING,
    "password_reset_refused": logging.WARNING,
    "setup_refused": logging.WARNING,
    "setup_token_checked": logging.INFO,
    "setup_token_expired": logging.WARNING,
    "setup_token_refused": logging.WARNING,
    "setup_token_not_configured": logging.WARNING,
    "step_up_refused": logging.WARNING,
    "sign_out": logging.INFO,
    "sign_out_everywhere": logging.INFO,
    "sign_out_others": logging.INFO,
}

router = APIRouter()

_LOGIN_RATE_LIMIT = 10
_LOGIN_RATE_WINDOW_S = 60
_login_history: dict[str, deque[float]] = {}


def _check_login_rate(client_ip: str) -> bool:
    now = time.monotonic()
    cutoff = now - _LOGIN_RATE_WINDOW_S
    for ip in [ip for ip, h in _login_history.items() if not h or h[-1] < cutoff]:
        if ip != client_ip:
            del _login_history[ip]
    history = _login_history.setdefault(client_ip, deque())
    while history and history[0] < cutoff:
        history.popleft()
    if len(history) >= _LOGIN_RATE_LIMIT:
        return False
    history.append(now)
    return True


# The sign-in's password step brakes the client, never the account (SEC-AUTH-1): a wrong name and a
# wrong password count the same against the address that sent them, and at half the account's limit,
# rounded up, that address is refused for the lockout's minutes. The account's own count lived on
# the password step too, so a guesser with the right name locked its owner out from a few addresses,
# and the lock, which a wrong name never set, confirmed the name. Wrong authenticator codes, which
# only the right password reaches, still lock the account.
_failed_passwords: dict[str, list[float]] = {}  # address -> [wrong passwords, end of their wait]


def _address_share() -> int:
    return (get_settings().LOGIN_MAX_FAILED_ATTEMPTS + 1) // 2


def _refuse_a_failing_address(request: Request) -> None:
    entry = _failed_passwords.get(_brake_key(request))
    if entry is not None and entry[0] >= _address_share() and entry[1] > time.monotonic():
        _security_event(request, "login_brake")
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many wrong passwords from this address. Try again later.",
        )


def _count_a_failed_password(request: Request) -> str:
    now = time.monotonic()
    for ip in [ip for ip, entry in _failed_passwords.items() if entry[1] <= now]:
        del _failed_passwords[ip]
    address = _brake_key(request)
    entry = _failed_passwords.setdefault(address, [0, 0.0])
    entry[0] += 1
    entry[1] = now + get_settings().LOGIN_LOCKOUT_MINUTES * 60
    return address


# The address's brake does not slow guesses spread over many addresses, and the account's lock,
# which did, was a lockout of the owner for anyone with the name. Instead, one count of every wrong
# name and wrong password at sign-in, from any address, bounds the password checks of the whole
# installation. Once the count reaches the account's limit, password checks take turns on one
# next-allowed time (`_next_turn`), one per interval of 1 second doubling with the count up to
# `_INSTALLATION_DELAY_MAX_S`. An attempt whose turn is at most that far away books it and waits for
# it before anything is read; one whose turn is further away is answered 429 at once and books
# nothing. Both happen before the password and the name are looked at, so a right and a wrong
# password, a known and an unknown name, get the same answer at the same time.
#
# THE TRADE-OFF, DECIDED: under a distributed attack, password sign-in pauses for everyone, the
# owner included, and the installation never checks more than one password per interval. The
# owner's way in stays open beside it: passkey sign-in and the reset link never take a turn, are
# never refused by it, and the 429 says so. Where no passkey is registered, the 429 says to ask for
# a reset link instead. Every 429 of the brake writes a `login_global_brake` line without a name.
#
# Per network (an IPv4 /24, an IPv6 /48) a run adds at most an address's share to the count, and at
# most `_SIGN_INS_IN_FLIGHT_PER_PREFIX_MAX` password sign-ins of that network are in flight, so
# one network holds a bounded share of the turns. A completed sign-in, by password and code or by
# passkey, or a quiet spell of the lockout's minutes starts the count again.
_INSTALLATION_DELAY_MAX_S = 10
_installation_failures: list[float] = [0, 0.0]  # [wrong passwords in the run, time of the last]
_prefix_shares: dict[str, int] = {}  # network -> wrong passwords it put on the count this run
_next_turn: list[float] = [0.0]  # the earliest moment the next password check may run
# A network that has put its share on the count takes turns on a clock of its own (one check per
# `_NETWORK_INTERVAL_S`), so guesses from inside one /24 or /48, which never reach the count's
# limit, are bounded too; another network does not wait for it.
_NETWORK_INTERVAL_S = 10
_network_turns: dict[str, float] = {}  # network past its share -> the earliest moment of its next check

_SIGN_INS_IN_FLIGHT_PER_PREFIX_MAX = 2
_sign_ins_in_flight: dict[str, int] = {}  # network -> its password sign-ins in flight


def _prefix_key(request: Request) -> str:
    """The network a sign-in is counted under: an IPv4 /24, an IPv6 /48 (an IPv4-mapped one as
    its IPv4 address)."""
    return network_key(_client_ip(request))


def _start_the_installation_count_again() -> None:
    _installation_failures[:] = [0, 0.0]
    _prefix_shares.clear()
    _next_turn[0] = 0.0
    _network_turns.clear()


def _installation_interval() -> float:
    """Seconds between two password checks now; 0 below the account's limit."""
    if time.monotonic() - _installation_failures[1] >= get_settings().LOGIN_LOCKOUT_MINUTES * 60:
        _start_the_installation_count_again()  # a quiet spell: a new run
    over = int(_installation_failures[0]) - get_settings().LOGIN_MAX_FAILED_ATTEMPTS
    return 0.0 if over < 0 else float(min(_INSTALLATION_DELAY_MAX_S, 2 ** min(over, 16)))


def _claim_a_turn(request: Request) -> float | None:
    """The seconds this attempt waits for its booked turn, or ``None`` (nothing booked) when the
    installation's next free turn, or its network's once the network has used its share, lies
    further away than the cap."""
    interval = _installation_interval()
    prefix = _prefix_key(request)
    past_its_share = _prefix_shares.get(prefix, 0) >= _address_share()
    if not interval and not past_its_share:
        return 0.0
    now = time.monotonic()
    wait = max(0.0, _next_turn[0] - now) if interval else 0.0
    if past_its_share:
        wait = max(wait, _network_turns.get(prefix, 0.0) - now)
    if wait > _INSTALLATION_DELAY_MAX_S:
        return None
    if interval:
        _next_turn[0] = now + wait + interval
    if past_its_share:
        _network_turns[prefix] = now + wait + _NETWORK_INTERVAL_S
    return wait


async def _refuse_while_sign_in_is_busy(request: Request, db: AsyncSession) -> None:
    """The brake's 429: the same for any password and any name; it points at the way in that stays."""
    has_passkey = (await db.execute(select(AuthWebAuthnCredential.id).limit(1))).first() is not None
    _security_event(request, "login_global_brake", audit="busy" if has_passkey else "busy_no_passkey")
    retry = max(1, math.ceil(_next_turn[0] - time.monotonic() - _INSTALLATION_DELAY_MAX_S))
    message = (
        "Sign-in with a password is busy after many wrong attempts. Sign in with your passkey, "
        "use a recovery link, or try again in a minute."
        if has_passkey
        else "Sign-in with a password is busy after many wrong attempts. Try again in a minute, "
        "or ask for a recovery link."
    )
    raise HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail={"code": "login.busy", "message": message},
        headers={"Retry-After": str(retry)},
    )


async def _wait_before_the_check(seconds: float) -> None:
    await asyncio.sleep(seconds)


def _count_an_installation_failure(request: Request) -> None:
    """Count a wrong name or password, within its network's share of the run."""
    _installation_interval()  # a quiet spell before this failure starts a new run
    prefix = _prefix_key(request)
    share = _prefix_shares.get(prefix, 0)
    _installation_failures[1] = time.monotonic()
    if share >= _address_share():
        return
    _prefix_shares[prefix] = share + 1
    _installation_failures[0] += 1
    if _installation_failures[0] == get_settings().LOGIN_MAX_FAILED_ATTEMPTS:
        _security_event(request, "login_global_brake", audit="engaged")


@contextmanager
def _a_sign_in_in_flight(request: Request) -> Iterator[None]:
    """At most a few password sign-ins of one network at once, so one network holds a bounded share
    of the turns; one more is refused at once, before any check."""
    prefix = _prefix_key(request)
    if _sign_ins_in_flight.get(prefix, 0) >= _SIGN_INS_IN_FLIGHT_PER_PREFIX_MAX:
        _security_event(request, "login_global_brake", audit="in_flight")
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many sign-ins at once. Try again in a moment.",
            headers={"Retry-After": "1"},
        )
    _sign_ins_in_flight[prefix] = _sign_ins_in_flight.get(prefix, 0) + 1
    try:
        yield
    finally:
        left = _sign_ins_in_flight[prefix] - 1
        if left:
            _sign_ins_in_flight[prefix] = left
        else:
            del _sign_ins_in_flight[prefix]


# The installation's bound keeps password sign-in refused for as long as an attack lasts. A browser
# that completed a sign-in holds a signed device token (`_sign_device_token`, the
# `__Host-balance_device` cookie over https): its password sign-ins take no turn and add nothing to
# the installation's count, so the owner on their usual browser keeps password sign-in. The lane
# has its own small limit, `_DEVICE_LANE_MAX` sign-ins per lockout's minutes, past which the browser
# takes turns like any other, and the address's brake and rate hold there as everywhere. A reset
# link, which asks the second factor too, sets the token for the new password as a sign-in does. A token whose signature, shape, expiry, account or
# credential stamp is wrong counts as no token: that browser takes turns like any other.
_DEVICE_LANE_MAX = 5
_device_attempts: dict[str, deque[float]] = {}  # device id -> its password sign-ins in the window


#: Characters of a device lane token's id (SEC-AUTH-1): 16 random bytes in hex.
_DEVICE_ID_HEX = 32


def _sign_device_token(user_id: int, stamp: str, ttl_seconds: int) -> str:
    """A browser's device token, set after a completed sign-in (SEC-AUTH-1).

    Format: ``base64(uid:expiry:device_id:stamp)`` + ``.`` + ``hex(hmac_sha256)`` under a key of its
    own (``device-lane:`` before the body), so no challenge or other token signed with the
    `SECRET_KEY` passes for one, nor one for them. The stamp is the password hash's
    `security.credential_stamp`: a new password and signing out everywhere void every device token.
    """
    expiry = int(datetime.now(UTC).timestamp()) + ttl_seconds
    payload = f"{user_id}:{expiry}:{secrets.token_hex(_DEVICE_ID_HEX // 2)}:{stamp}"
    body = base64.urlsafe_b64encode(payload.encode("utf-8")).decode("utf-8")
    return f"{body}.{_device_sig(body)}"


def _verify_device_token(token: str) -> tuple[int, str, str] | None:
    """``(user_id, device_id, stamp)`` of a device token, or ``None``: a bad signature, a token of
    another shape or one past its expiry counts as no token at all."""
    try:
        body, signature = token.split(".", 1)
    except ValueError:
        return None
    if not security.constant_time_equals(signature, _device_sig(body)):
        return None
    try:
        payload = base64.urlsafe_b64decode(body.encode("utf-8")).decode("utf-8")
        uid_str, expiry_str, device_id, stamp = payload.split(":")
        user_id, expiry = int(uid_str), int(expiry_str)
    except (ValueError, UnicodeDecodeError):
        return None
    if len(device_id) != _DEVICE_ID_HEX or not set(device_id) <= set("0123456789abcdef"):
        return None
    if datetime.now(UTC).timestamp() > expiry:
        return None
    return user_id, device_id, stamp


def _device_sig(body: str) -> str:
    secret = get_settings().SECRET_KEY.encode("utf-8")
    return hmac.new(secret, b"device-lane:" + body.encode("utf-8"), hashlib.sha256).hexdigest()


def _known_device(request: Request, user: AuthUser) -> str | None:
    """The device id of this browser's valid device token for `user`, or ``None``."""
    token = presented_device_token(request)
    verified = _verify_device_token(token) if token else None
    if verified is None:
        return None
    user_id, device_id, stamp = verified
    if user_id != user.id or not security.constant_time_equals(
        stamp, security.credential_stamp(user.password_hash)
    ):
        return None
    return device_id


def _a_turn_in_the_device_lane(device_id: str) -> bool:
    """True, and the sign-in counted, while the lane has room; past its limit the browser takes
    turns like any other, so a full lane slows it only where the installation is braked."""
    now = time.monotonic()
    cutoff = now - get_settings().LOGIN_LOCKOUT_MINUTES * 60
    for key in [key for key, h in _device_attempts.items() if not h or h[-1] < cutoff]:
        del _device_attempts[key]
    history = _device_attempts.setdefault(device_id, deque())
    while history and history[0] < cutoff:
        history.popleft()
    if len(history) >= _DEVICE_LANE_MAX:
        return False
    history.append(now)
    return True


def _set_the_device_cookie(response: Response, request: Request, user: AuthUser) -> None:
    token = _sign_device_token(
        user.id, security.credential_stamp(user.password_hash), DEVICE_COOKIE_DAYS * 86_400
    )
    set_device_cookie(response, token, request)


# The password->TOTP challenge is a stateless HMAC with a 300s TTL. To stop a leaked
# challenge from being replayed for many TOTP guesses, we track it in-process: a
# challenge is spent once it yields a session, and is invalidated after a few failed
# TOTP attempts (per-account lockout remains the primary brute-force control). Single
# process / single worker, so an in-memory map is sufficient and clears on restart
# (challenges also expire in 300s).
# Deliberately below LOGIN_MAX_FAILED_ATTEMPTS (5) so a leaked challenge dies before the
# account itself locks out.
_CHALLENGE_TTL_S = 300
_CHALLENGE_MAX_ATTEMPTS = 3
_spent_challenges: dict[str, float] = {}  # token -> expiry (monotonic)
_challenge_fail_counts: dict[str, list[float]] = {}  # token -> [fail_count, expiry]


def _prune_challenge_state(now: float) -> None:
    for tok in [t for t, exp in _spent_challenges.items() if exp < now]:
        del _spent_challenges[tok]
    for tok in [t for t, v in _challenge_fail_counts.items() if v[1] < now]:
        del _challenge_fail_counts[tok]


def _challenge_is_spent(token: str) -> bool:
    now = time.monotonic()
    _prune_challenge_state(now)
    exp = _spent_challenges.get(token)
    return exp is not None and exp >= now


def _record_challenge_failure(token: str) -> None:
    now = time.monotonic()
    _prune_challenge_state(now)
    entry = _challenge_fail_counts.setdefault(token, [0, now + _CHALLENGE_TTL_S])
    entry[0] += 1
    if entry[0] >= _CHALLENGE_MAX_ATTEMPTS:
        _spent_challenges[token] = now + _CHALLENGE_TTL_S


def _spend_challenge(token: str) -> None:
    now = time.monotonic()
    _prune_challenge_state(now)
    _spent_challenges[token] = now + _CHALLENGE_TTL_S
    _challenge_fail_counts.pop(token, None)


def _claim_challenge(token: str) -> bool:
    """Check the challenge and take it in the same step (#1721); False when it is spent or taken.

    No await stands between the check and the mark, so of two requests carrying one challenge the
    second finds it taken while the first is still verifying its code. A refused code hands it back
    through `_release_challenge`, to be counted like any failure; a sign-in keeps it spent.
    """
    if _challenge_is_spent(token):
        return False
    _spent_challenges[token] = time.monotonic() + _CHALLENGE_TTL_S
    return True


def _release_challenge(token: str) -> None:
    _spent_challenges.pop(token, None)


def _client_ip(request: Request) -> str:
    """The real client IP for the audit and the session list: the shared resolver (#1379, #1383)."""
    return resolve_client_ip(request)


def _brake_key(request: Request) -> str:
    """What the sign-in brakes count under: the address, an IPv6 one by its /64 (`rate_key`).

    One machine on IPv6 usually holds a whole /64; counted by the exact address, it had a fresh
    budget for every try.
    """
    return rate_key(_client_ip(request))


def _user_agent(request: Request) -> str | None:
    return request.headers.get("user-agent")


def _security_event(
    request: Request, kind: str, username: str | None = None, audit: str | None = None
) -> None:
    fields = f"kind={kind} client={_client_ip(request)!r}"
    if username:
        fields += f" user={username!r}"
    if audit:
        fields += f" audit={audit}"
    _security_logger.log(_SECURITY_EVENT_LEVELS[kind], "security event %s", fields)


def _serialised_origin(scheme: str, host: str, seen: SplitResult) -> str:
    try:
        port = seen.port
    except ValueError:
        port = None
    default_port = 80 if scheme == "http" else 443
    host = f"[{host}]" if ":" in host else host
    return f"{scheme}://{host}" + (f":{port}" if port not in (None, default_port) else "")


def _request_origin(request: Request) -> str:
    cfg = get_settings()
    configured = cfg.WEBAUTHN_ORIGIN.strip()
    if configured:
        # As a browser sends it (#2146): scheme and host in lower case, no path, no default port.
        written = urlsplit(configured.lower())
        if not (written.scheme and written.hostname):
            return configured
        return _serialised_origin(written.scheme, written.hostname, written)
    # THE HOST IS THE RP ID'S (#2020), so a subdomain's page passes no ceremony: only the port comes
    # from the request, and on a loopback name the scheme, where a browser allows a passkey over http.
    seen = request.headers.get("origin", "").strip()
    if not seen:
        # The forwarded host and scheme only from a trusted proxy (#1116); the bundled proxy states
        # what IT observed (frontend/lib/proxy-headers.mjs), so a visitor's copy stops there.
        proto = request.url.scheme
        host = ""
        if forwarded_headers_trusted(request):
            proto = request.headers.get("x-forwarded-proto", proto).split(",", 1)[0].strip() or proto
            host = request.headers.get("x-forwarded-host", "").split(",", 1)[0].strip()
        if not host:
            host = request.headers.get("host", request.url.netloc)
        seen = f"{proto}://{host}"
    rp_id = _request_rp_id(request)
    parsed = urlsplit(seen)
    loopback = rp_id == "localhost" or rp_id.endswith(".localhost")
    scheme = "http" if loopback and parsed.scheme == "http" else "https"
    return _serialised_origin(scheme, rp_id, parsed)


def _request_rp_id(request: Request) -> str:
    cfg = get_settings()
    configured = cfg.WEBAUTHN_RP_ID.strip().lower()
    if configured:
        return configured  # a host name has no case, and a browser sends it lower-cased (#2114)
    forwarded_host = ""
    if forwarded_headers_trusted(request):  # see _request_origin
        forwarded_host = request.headers.get("x-forwarded-host", "").split(",", 1)[0].strip()
    host = forwarded_host or request.headers.get("host", "") or request.url.netloc
    host = host.strip()
    if not host:
        if request.url.hostname:
            return request.url.hostname
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Could not determine RP ID.")

    # Handle IPv6 host notation ([::1]:8000) and regular host:port values.
    if host.startswith("[") and "]" in host:
        rp_id = host[1:host.index("]")]
    else:
        rp_id = host.rsplit(":", 1)[0] if ":" in host else host

    parsed = urlsplit(f"https://{rp_id}")
    final_rp_id = (parsed.hostname or rp_id).strip()
    if not final_rp_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Could not determine RP ID.")
    return final_rp_id


async def _step_code_ok(db: AsyncSession, user: AuthUser, code: str) -> bool:
    """The account's current authenticator code, accepted ONCE (#1353).

    The login's rule for the step-ups: a 30-second step is spent once, checked and marked in one
    statement by `auth_service.spend_totp_step` (#1379), so two requests with one code cannot pass.
    """
    if not user.totp_secret:
        return False
    step = security.verify_totp_step(security.decrypt_secret(user.totp_secret), code)
    return step is not None and await auth_service.spend_totp_step(db, user, step)


async def _require_step_up(
    request: Request,
    db: AsyncSession,
    user: AuthUser,
    current_password: str | None,
    totp_code: str | None,
    *,
    refused_event: str,
    refusal_status: int = status.HTTP_401_UNAUTHORIZED,
    counts_toward_lock: bool = False,
    code_required: bool = True,
) -> None:
    """The step-up adding a passkey asks (#1353), for the acts #1759 puts behind it.

    The password and the current authenticator code, braked by the login's per-IP limit, the code
    accepted once (`_step_code_ok`), a refusal written to the login audit as `refused_event`. A
    route the frontend calls through its own request layer answers 403, where a 401 would read as
    an ended session. With `counts_toward_lock` (a new password, #2014) a refusal counts toward the
    login's lock and a pass clears it, as a sign-in's does (#2114); a locked account is refused
    before anything is checked. Without `code_required`, the password alone (no code yet).
    """
    _enforce_login_rate(request, user.username)
    if counts_toward_lock and auth_service.is_locked(user):
        raise HTTPException(
            status_code=status.HTTP_423_LOCKED,
            detail="Account temporarily locked after too many failed attempts.",
        )
    password_ok = current_password is not None and security.verify_password(
        user.password_hash, current_password
    )
    passed = password_ok and (
        not code_required or (totp_code is not None and await _step_code_ok(db, user, totp_code))
    )
    if not passed:
        if counts_toward_lock:
            await auth_service.register_failed_attempt(db, user)
        await auth_service.record_audit(
            db, username=user.username, event=refused_event, success=False,
            ip_address=_client_ip(request), user_agent=_user_agent(request),
        )
        await db.commit()
        _security_event(request, "step_up_refused", user.username, refused_event)
        raise HTTPException(
            status_code=refusal_status, detail="Password or authenticator code is incorrect."
        )
    if counts_toward_lock:
        await auth_service.reset_failed_attempts(db, user)


async def _reissue_session(
    request: Request, response: Response, db: AsyncSession, user: AuthUser
) -> None:
    """A passed re-confirmation — a step-up or a passkey unlock — issues a new session token (#1767).

    The session the request ran in (`require_user` names it) is revoked and the cookie names the
    new one; its CSRF token stays, so the open screen goes on working. Without a session there is
    nothing to replace; one that ended while the request ran answers 401 (#2142).
    """
    session_id = getattr(request.state, "session_id", None)
    if session_id is None:
        return
    renewed = await auth_service.reissue_session(
        db, user, session_id, _client_ip(request), _user_agent(request)
    )
    if renewed is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required."
        )
    set_session_cookie(response, renewed[0], request)


async def _session_stamp(request: Request, db: AsyncSession) -> str:
    """This session's CSRF token as a stamp: a reissue keeps it, another device has its own."""
    session = await db.get(AuthSession, request.state.session_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required."
        )
    return security.credential_stamp(session.csrf_token)


async def _drop_passkeys(db: AsyncSession, user: AuthUser) -> None:
    """Every passkey of the account (#1353, the owner's decision of 23 September 2026).

    A passkey signs in on its own, so "sign out everywhere" and a new password left a way in
    standing for anyone who had added one. Both now take the passkeys with them; the reader adds
    them again from Settings.
    """
    await db.execute(sa_delete(AuthWebAuthnCredential).where(AuthWebAuthnCredential.user_id == user.id))


def _enforce_login_rate(request: Request, username: str | None = None) -> None:
    if not _check_login_rate(_brake_key(request)):
        _security_event(request, "login_brake", username)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many attempts. Max {_LOGIN_RATE_LIMIT} per {_LOGIN_RATE_WINDOW_S}s.",
        )


def _refuse_a_guessable_password(password: str, username: str) -> None:
    code = password_policy.refusal(password, username)
    if code is not None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": code, "message": password_policy.MESSAGES[code]},
        )


def _refuse_a_braked_setup(request: Request, user: AuthUser) -> None:
    """The setup's account brake (#2628): 429 with `Retry-After` while the account's wait runs.

    Whatever address asks: guesses spread over many addresses meet one wait, which never outlasts
    the lockout's minutes. Where setup asks a token (SETUP_TOKEN, every cloud installation) only
    its holder reaches the password at all, so the owner is held up at most that long by their own
    mistakes. Where none is asked (self-hosted without SETUP_TOKEN) a guesser can keep the wait
    running with a wrong guess per ceiling, as the sign-in's lock would; SETUP_TOKEN closes that.
    """
    left = auth_service.setup_brake_seconds_left(user)
    if left:
        _security_event(request, "login_brake", user.username)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "code": "setup.account_braked",
                "message": "Too many wrong passwords for this account. Try again in a few minutes.",
            },
            headers={"Retry-After": str(left)},
        )


def _refuse_a_locked_account(user: AuthUser) -> None:
    """The account's own brake, which counts a wrong password from any address."""
    if auth_service.is_locked(user):
        raise HTTPException(
            status_code=status.HTTP_423_LOCKED,
            detail="Account temporarily locked after too many failed attempts.",
        )


async def _refuse_in_demo() -> None:
    """An act on the whole account does not exist in the demo subprocess (#1572).

    Every visitor there signs in as the one demo user (`demo_login`), so the account's other
    sessions are strangers' and its password is published: "sign out everywhere" signed every
    visitor out, a session's id was enough to end another visitor's, and a new password locked
    every later visitor out until the nightly reset. The setup pair is here for the same reason:
    the demo user has no authenticator, so setup never counts as complete there, and `/setup`
    wrote any new password it was handed, with no session at all. 403 and a sentence rather than the
    404 `/system` answers: these routes exist on every install and the app's own screens call them.
    """
    if _is_demo_subprocess():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Not available in the demo."
        )


# The header the setup screen sends the welcome link's token in (#2467); a header, so that it never
# rides in a URL a proxy or an access log keeps.
SETUP_TOKEN_HEADER = "X-Setup-Token"  # noqa: S105 - a header name, not a secret


# What a refusal of the setup token says, by its code (#2467, #2623): the security event and the
# message. The token itself is in none of them.
_SETUP_TOKEN_REFUSALS = {
    "setup.token_not_configured": (
        "setup_token_not_configured",
        "This installation has no setup token configured; setup stays closed.",
    ),
    "setup.token_required": (
        "setup_token_refused",
        "This installation is set up from its welcome link only.",
    ),
    "setup.token_expired": (
        "setup_token_expired",
        "This activation link has expired. Request a new one.",
    ),
}


def _setup_token_demanded() -> bool:
    """True when setup asks a token until it is finished (#2628): SETUP_TOKEN set, or a cloud tenant."""
    settings = get_settings()
    return bool(settings.SETUP_TOKEN) or settings.BALANCE_DEPLOYMENT == "cloud"


def _setup_token_expired(now: datetime) -> bool:
    """True once SETUP_TOKEN_EXPIRES_AT lies in the past (#2623); unset never expires.

    ISO 8601, read as UTC when it names no offset (`2026-10-30T12:00:00Z`). A value that does not
    parse fails closed, as expired, with a warning that says so and never names the value:
    a typo in it must not leave a welcome link valid for ever.
    """
    raw = get_settings().SETUP_TOKEN_EXPIRES_AT.strip()
    if not raw:
        return False
    try:
        expires = datetime.fromisoformat(raw)
    except ValueError:
        logger.warning("The activation link's expiry time is not an ISO 8601 time; the link counts as expired.")
        return True
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=UTC)
    return now >= expires


def _setup_token_refusal(request: Request) -> str | None:
    """The refusal code for this request's setup token, or None when it opens setup.

    Called only while setup is unfinished (no account, or one without confirmed 2FA) and a token
    is demanded. The token is compared before the
    expiry, so only its holder learns that the link expired; anyone else reads "welcome link only".
    """
    expected = get_settings().SETUP_TOKEN
    if not expected:
        return "setup.token_not_configured"
    if not security.constant_time_equals(request.headers.get(SETUP_TOKEN_HEADER, ""), expected):
        return "setup.token_required"
    if _setup_token_expired(datetime.now(UTC)):
        return "setup.token_expired"
    return None


def _refuse_the_setup_token(request: Request, code: str) -> HTTPException:
    """Count the refusal toward the per-address brake (429 past it), log its event, and answer 403."""
    _enforce_login_rate(request)
    event, message = _SETUP_TOKEN_REFUSALS[code]
    _security_event(request, event)
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail={"code": code, "message": message})


async def _require_the_setup_token(request: Request, db: AsyncSession = Depends(get_db)) -> None:
    """While no account exists, a configured SETUP_TOKEN is the one way into setup (#2467).

    A hosted tenant is reachable from its first start at a hostname anyone can guess, and the
    first visitor to finish setup owned it. With SETUP_TOKEN set, a request
    without it, or with another, is refused before the route runs, so a probe changes nothing; a
    refusal counts toward the sign-in's per-address brake, so a flood of them is cut off at 429.
    Until setup is finished the token is asked as well as the account's own password (#2628): a
    first run cut short or a 2FA reset (#1614) leaves an account whose password setup checks, and
    without the token anyone could guess at it from as many addresses as they hold. Once 2FA is
    confirmed the token opens nothing, so a welcome link that leaks later is void.
    The token is compared in constant time and never logged; the refusal is a security event.

    A cloud tenant (`BALANCE_DEPLOYMENT=cloud`) started without a SETUP_TOKEN fails closed (#2230):
    no account can be set up there at all, rather than one for its first visitor. The hosting side
    always sets the token; a stack that forgot it gets a refusal of its own, braked and logged the
    same way, and setup opens once the token is configured. A self-hosted installation is unchanged.

    The token can carry an end (#2623): past SETUP_TOKEN_EXPIRES_AT the right token is refused as
    `setup.token_expired`, and the hosting side mails a new link.
    """
    if not _setup_token_demanded():
        return
    user = await auth_service.get_user(db)
    if user is not None and user.totp_enabled:
        return  # setup is done: the route answers 409
    await _refuse_without_the_setup_token_or_its_grant(request, db, user)


async def _setup_token_refusal_or_grant(
    request: Request, db: AsyncSession, user: AuthUser | None
) -> str | None:
    """`_setup_token_refusal`, but an unfinished account's spent `full` reset link opens it too.

    A `full` link resets 2FA and so leaves an unfinished setup (#2628); the hosting side mails no
    welcome link after it, so the link's own token, for an hour after it was spent or after the last
    `/setup` it let through, stands in for the setup token (`password_reset_service.opens_setup`). With no account there is no link.
    """
    code = _setup_token_refusal(request)
    if code is None or user is None:
        return code
    if await password_reset_service.opens_setup(db, request.headers.get(SETUP_TOKEN_HEADER, "")):
        return None
    return code


async def _refuse_without_the_setup_token_or_its_grant(
    request: Request, db: AsyncSession, user: AuthUser | None
) -> None:
    """`refuse_without_the_setup_token` for the setup steps, on the account `user` they read."""
    if not _setup_token_demanded():
        return
    code = await _setup_token_refusal_or_grant(request, db, user)
    if code is not None:
        raise _refuse_the_setup_token(request, code)


def refuse_without_the_setup_token(request: Request) -> None:
    """Raise the setup token's refusal (403, braked, logged) unless this request carries it.

    For a caller that has found no account, or one whose setup is unfinished: setup itself (#2628),
    and `/system/restore` onto an installation nobody has claimed yet (#2625), whose crafted database would otherwise bring its own account in
    on the machine `API_TOKEN` alone. Where no token is demanded (self-hosted without SETUP_TOKEN,
    whose setup is open to its first visitor anyway) it lets the request through.
    """
    if not _setup_token_demanded():
        return
    code = _setup_token_refusal(request)
    if code is not None:
        raise _refuse_the_setup_token(request, code)


@router.get(
    "/status",
    response_model=AuthStatus,
    summary="Authentication status",
    description="Open endpoint. Returns whether setup is complete, whether the current session is valid, and the logged-in username.",
)
async def auth_status(
    request: Request, db: AsyncSession = Depends(get_db)
) -> AuthStatus:
    """Return whether setup is complete and whether the session is authenticated."""
    user = await auth_service.get_user(db)
    is_demo_subprocess = _is_demo_subprocess()
    setup_complete = user is not None and (user.totp_enabled or is_demo_subprocess)
    # CAPTURED BEFORE THE TOUCH (#403). get_current_session commits a session idle-touch, and
    # when a long writer holds the SQLite lock, the touch's guard rolls back — which expires
    # every instance in this request's dependency-shared session. `user` was loaded above;
    # reading its attributes AFTER the touch is then a sync lazy load on an expired instance,
    # which the async engine answers with MissingGreenlet: a 500 on exactly the endpoint the
    # frontend's auth gate cannot explain. The guard deliberately refreshes only the AuthSession
    # it returns, not every instance a caller may hold — so the caller holds values, not rows.
    username_value = user.username if user else None
    totp_enabled_value = bool(user and user.totp_enabled)
    authenticated = False
    username: str | None = None
    if setup_complete:
        session = await get_current_session(request, db)
        if session is not None:
            authenticated = True
            username = username_value
    settings = get_settings()
    hosted = settings.BALANCE_DEPLOYMENT == "cloud"
    forgot_password_url = settings.FORGOT_PASSWORD_URL or None if hosted else None
    return AuthStatus(
        setup_complete=setup_complete,
        authenticated=authenticated,
        username=username,
        totp_enabled=totp_enabled_value,
        demo_instance=is_demo_subprocess,
        forgot_password_url=forgot_password_url,
        hosted=hosted,
        setup_token_required=not setup_complete and _setup_token_demanded(),
    )


@router.post(
    "/setup/check",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Check the activation link's setup token",
    description=(
        "Open endpoint, until setup is finished. Whether the setup token in `X-Setup-Token` opens "
        "setup, before the setup screen shows: 204 when it does; 403 `setup.token_required` "
        "without it or with another, `setup.token_expired` past `SETUP_TOKEN_EXPIRES_AT`, "
        "`setup.token_not_configured` on a cloud installation without one; 409 "
        "`setup.already_complete` once the account's 2FA is confirmed. Rate-limited with the "
        "sign-in, 10 per "
        "60 seconds per address, every call counted."
    ),
    responses={
        403: {"description": "Not the installation's setup token, or it expired"},
        409: {"description": "Setup is finished"},
        429: {"description": "Too many attempts"},
    },
    dependencies=[Depends(_refuse_in_demo)],
)
async def setup_check(request: Request, db: AsyncSession = Depends(get_db)) -> Response:
    """Answer whether the activation link's token opens setup (#2623); the token is never logged."""
    _enforce_login_rate(request)
    user = await auth_service.get_user(db)
    if user is not None and user.totp_enabled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "setup.already_complete", "message": "This installation is already set up."},
        )
    if _setup_token_demanded():
        code = await _setup_token_refusal_or_grant(request, db, user)
        if code is not None:
            event, message = _SETUP_TOKEN_REFUSALS[code]
            _security_event(request, event)
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail={"code": code, "message": message}
            )
    _security_event(request, "setup_token_checked")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _setup_claimed() -> HTTPException:
    """The 409 of the second of two first runs at once (#2623): the first has the account now."""
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "code": "setup.already_claimed",
            "message": "Another setup created the account a moment ago.",
        },
    )


async def _hold_the_setup_lock(db: AsyncSession) -> None:
    """Serialise this setup step (#2623); a database it cannot serialise on refuses setup (#2625).

    A wait for the lock past its timeout on PostgreSQL refuses this step, 503 `setup.busy` (#2632).
    """
    try:
        await auth_service.hold_the_write_lock(db)
    except auth_service.SetupLockBusy as exc:
        logger.warning("Setup step refused: another setup step held the setup lock too long.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "setup.busy",
                "message": "Another setup step is still running. Try again in a moment.",
            },
            headers={"Retry-After": str(max(1, auth_service.SETUP_LOCK_TIMEOUT_MS // 1000))},
        ) from exc
    except auth_service.SetupLockUnavailable as exc:
        logger.error("Setup refused: the database cannot serialise the setup steps.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "setup.database_unsupported",
                "message": "Setup needs SQLite or PostgreSQL; this database cannot run it safely.",
            },
        ) from exc


@router.post(
    "/setup",
    response_model=SetupBeginResponse,
    summary="Start initial user setup",
    description=(
        "Creates the first user and starts TOTP enrollment (409 after setup is complete). When the "
        "account already exists (a first run cut short, or after the host-side 2FA reset), its "
        "current password is required and attempts are rate-limited to 10 per 60 seconds per IP; "
        "an IP with as many wrong passwords as half of the sign-in's lockout limit (rounded up) is "
        "refused for the lockout's minutes (429), and the account itself is never locked here. "
        "From the sign-in's lockout limit of wrong setup passwords on, from any address, each one "
        "makes the next password check wait, from 30 seconds doubling up to the lockout's minutes "
        "(429 `setup.account_braked`, with `Retry-After`); a finished setup or a 2FA reset clears "
        "it. "
        "A new account's password is refused (422, `detail.code`) when it is on the shipped list of "
        "common and leaked passwords (`password.common`), its letters alone, or its letters and "
        "digits, are the username's or \"balance\" (`password.guessable`), or it is shorter than "
        "12 characters without the spaces at its start and end (`password.short`). An existing "
        "account's password is not judged again; a new username that it spells is refused with "
        "`username.spelled_by_password`, unless it spells the account's current username too. "
        "When the installation has a setup token (`SETUP_TOKEN`) and setup is unfinished (no "
        "account yet, or one whose 2FA is not confirmed, as after a 2FA reset), a request without "
        "it in `X-Setup-Token` is refused (403, `setup.token_required`) before any password is "
        "checked; a cloud installation (`BALANCE_DEPLOYMENT=cloud`) without a setup token "
        "refuses setup until it is finished (403, `setup.token_not_configured`); past "
        "`SETUP_TOKEN_EXPIRES_AT` the token is refused as `setup.token_expired` (403); refusals "
        "count toward the per-IP rate limit (429). Of two first runs at once the second is refused "
        "(409, `setup.already_claimed`). On a database other than SQLite or PostgreSQL setup is "
        "refused (503, `setup.database_unsupported`); on PostgreSQL a step that waited 15 seconds "
        "for another setup step's lock is refused (503, `setup.busy`, with `Retry-After`)."
    ),
    responses={
        401: {"description": "Not the account's current password"},
        403: {"description": "Setup unfinished, and not the installation's setup token"},
        409: {"description": "Setup already complete, or another first run created the account"},
        422: {
            "description": "Invalid request, a common, leaked or guessable password, or a new "
            "username the account's password spells"
        },
        429: {
            "description": "Too many attempts, too many wrong passwords from this IP, or the "
            "account's setup brake (`setup.account_braked`)"
        },
        503: {
            "description": "A database the setup steps cannot be serialised on, or another setup "
            "step held the setup lock past its timeout (`setup.busy`)"
        },
    },
    dependencies=[Depends(_refuse_in_demo), Depends(_require_the_setup_token)],
)
async def setup_begin(
    payload: SetupRequest, request: Request, db: AsyncSession = Depends(get_db)
) -> SetupBeginResponse:
    """Create the user and start TOTP enrollment; an account that exists needs its own password."""
    seen = await auth_service.get_user(db)
    if seen is not None and seen.totp_enabled:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Setup is already complete.")
    if seen is None:
        _refuse_a_guessable_password(payload.password, payload.username.strip())
    else:
        # A braked address or account is refused before it queues on the write lock (#2625, #2628).
        _enforce_login_rate(request)
        _refuse_a_failing_address(request)
        _refuse_a_braked_setup(request, seen)
    # ONE CLAIM (#2623): what the request saw is read again under the write lock, so of two first
    # runs at once the second finds the first's account and stops, rather than restarting its
    # enrollment with a password it may hold as well.
    await _hold_the_setup_lock(db)
    user = await auth_service.get_user(db, fresh=True)
    if user is not None and user.totp_enabled:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Setup is already complete.")
    if seen is None and user is not None:
        raise _setup_claimed()
    # THE TOKEN UNTIL SETUP IS DONE (#2628), asked again on this read under the lock (#2625).
    await _refuse_without_the_setup_token_or_its_grant(request, db, user)
    if seen is not None and user is None:
        # The account it saw is gone (a reset between the reads, #2625): this is a first run now,
        # so it meets a first run's password list before it inserts.
        _refuse_a_guessable_password(payload.password, payload.username.strip())
    if user is None:
        try:
            user = await auth_service.create_user(db, payload.username, payload.password)
        except IntegrityError as exc:  # another database's isolation let a second first run through
            await db.rollback()
            raise _setup_claimed() from exc
    else:
        # THE ACCOUNT'S OWN PASSWORD (#1614): a first run cut short or an account `reset_2fa` dropped
        # here restarts enrollment only for the password it has, braked per address (above, #2146),
        # audited, and not judged by the list (#2027), since it is not new. A new name it spells is
        # refused unless it spelled the old one (#2103); lost: `--new-password`. A wrong password
        # never locks the account (#2625): the address and account setup brakes (#2628) slow it.
        _refuse_a_failing_address(request)
        _refuse_a_braked_setup(request, user)
        if not security.verify_password(user.password_hash, payload.password):
            _count_a_failed_password(request)
            await auth_service.register_failed_setup_attempt(db, user)
            await auth_service.record_audit(
                db, username=payload.username, event="setup_refused", success=False,
                ip_address=_client_ip(request), user_agent=_user_agent(request),
            )
            await db.commit()
            _security_event(request, "setup_refused", user.username)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials."
            )
        _failed_passwords.pop(_brake_key(request), None)
        user.failed_attempts = 0
        user.locked_until = None
        name = payload.username.strip()
        new_pair = not password_policy.spells_username(payload.password, user.username)
        if new_pair and password_policy.spells_username(payload.password, name):
            code = password_policy.SPELLED_NAME  # its remedy is another name (#2146)
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={"code": code, "message": password_policy.MESSAGES[code]},
            )
        user.username = name
        # A spent `full` link's grant counts its hour from the last step it let through (#2628).
        if _setup_token_demanded():
            await password_reset_service.renew_setup_grant(
                db, request.headers.get(SETUP_TOKEN_HEADER, "")
            )
    _secret, uri = await auth_service.begin_totp_enrollment(db, user)
    await db.commit()
    return SetupBeginResponse(provisioning_uri=uri, secret=_secret)


@router.post(
    "/setup/confirm",
    response_model=SetupConfirmResponse,
    summary="Confirm 2FA enrollment",
    description="Verifies the first TOTP code, completes setup, logs in, and returns the recovery codes **once**, and, also once, the backups' recovery key when the installation has none yet (#2081). Rate-limited to 10 attempts per 60 seconds per IP; wrong passwords brake the IP and the account's setup brake as at `/setup`, counted together with `/setup`'s, and never lock the account. The setup token is asked as at `/setup`; on a database other than SQLite or PostgreSQL setup is refused (503), and on PostgreSQL a step that waited 15 seconds for another setup step's lock is refused (503, `setup.busy`).",
    responses={
        400: {"description": "Invalid TOTP code"},
        401: {"description": "Invalid credentials"},
        403: {"description": "Setup unfinished, and not the installation's setup token"},
        409: {"description": "Setup already complete"},
        429: {
            "description": "Too many attempts, too many wrong passwords from this IP, or the "
            "account's setup brake (`setup.account_braked`)"
        },
        503: {
            "description": "A database the setup steps cannot be serialised on, or another setup "
            "step held the setup lock past its timeout (`setup.busy`)"
        },
    },
    dependencies=[Depends(_refuse_in_demo), Depends(_require_the_setup_token)],
)
async def setup_confirm(
    payload: SetupConfirmRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> SetupConfirmResponse:
    """Confirm 2FA enrollment, log in and return recovery codes, and a new recovery key, once."""
    seen = await auth_service.get_user(db)
    if seen is not None and seen.totp_enabled:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Setup is already complete.")
    # The same password check and brakes as `/setup` (#1614, #2146, #2628): no oracle as often as asked.
    _enforce_login_rate(request)
    _refuse_a_failing_address(request)
    if seen is not None:
        _refuse_a_braked_setup(request, seen)
    # ONE CONFIRM (#2623): two confirms at once both read "not complete"; under the write lock the
    # second reads the first's and stops, so the recovery codes the first just showed stay valid.
    await _hold_the_setup_lock(db)
    user = await auth_service.get_user(db, fresh=True)
    if user is not None and user.totp_enabled:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Setup is already complete.")
    # As at `/setup`, on what the lock's read found (#2628).
    await _refuse_without_the_setup_token_or_its_grant(request, db, user)
    _refuse_a_failing_address(request)
    if user is not None:
        _refuse_a_braked_setup(request, user)
    if user is None or not security.verify_password(user.password_hash, payload.password):
        # Never an account lock before 2FA is confirmed (#2625): `/setup`'s two brakes (#2628).
        _count_a_failed_password(request)
        if user is not None:
            await auth_service.register_failed_setup_attempt(db, user)
        await auth_service.record_audit(
            db, username=payload.username, event="setup_refused", success=False,
            ip_address=_client_ip(request), user_agent=_user_agent(request),
        )
        await db.commit()
        _security_event(request, "setup_refused", user.username if user is not None else None)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials."
        )
    _failed_passwords.pop(_brake_key(request), None)
    try:
        codes = await auth_service.confirm_totp_enrollment(db, user, payload.code)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    await auth_service.reset_failed_attempts(db, user)
    await password_reset_service.drop_ended(db)  # a spent `full` link opens setup no more (#2628)
    # The backups' recovery key, only in this answer (#2081); a setup after a 2FA reset keeps its own.
    recovery = None if await backup_recovery_key.made_at(db) else await backup_recovery_key.make(db)
    await _end_the_presented_sessions(request, db)
    raw_token, _session = await auth_service.create_session(
        db, user, _client_ip(request), _user_agent(request)
    )
    await auth_service.record_audit(
        db, username=user.username, event="setup_complete", success=True,
        ip_address=_client_ip(request), user_agent=_user_agent(request),
    )
    await db.commit()
    set_session_cookie(response, raw_token, request)
    if recovery is not None and (database := backup_health.database_path()) is not None:
        await asyncio.to_thread(
            backup_recovery_key.seal_copies, database.parent, get_settings().SECRET_KEY, recovery[1]
        )
    return SetupConfirmResponse(recovery_codes=codes, recovery_key=recovery[0] if recovery else None)


@router.post(
    "/login",
    response_model=LoginChallengeResponse,
    summary="Step 1: password login",
    description="Verify password. On success a temporary challenge token is issued for the 2FA step. Rate-limited to 10 attempts per 60 seconds per IP. A wrong name and a wrong password answer the same and never lock the account: at half the account's limit (rounded up) one IP is refused for the lockout's minutes, and past the limit from all networks together the installation checks one password per interval (1 s doubling to 10 s): an attempt waits at most 10 s for its turn, and one whose turn is further away is answered 429 (`login.busy`) at once; a passkey and a reset link are never braked. At most 2 sign-ins at once per network (/24, /48). Only wrong 2FA codes lock the account.",
    responses={401: {"description": "Invalid credentials"}, 423: {"description": "Account locked"}, 429: {"description": "Too many attempts, too many wrong passwords from this IP, too many sign-ins at once, or password sign-in busy (`login.busy`)"}},
)
async def login(
    payload: LoginRequest, request: Request, db: AsyncSession = Depends(get_db)
) -> LoginChallengeResponse:
    """Step 1: verify password. On success issue a 2FA challenge."""
    _enforce_login_rate(request)
    _refuse_a_failing_address(request)
    with _a_sign_in_in_flight(request):
        user = await auth_service.get_user(db)
        # Right or wrong, any name: the lane, the turn or the 429 is decided before the password
        # and the name are looked at (SEC-AUTH-1).
        device = _known_device(request, user) if user is not None else None
        if device is not None and not _a_turn_in_the_device_lane(device):
            device = None
        if device is None:
            wait = _claim_a_turn(request)
            if wait is None:
                await _refuse_while_sign_in_is_busy(request, db)
            elif wait:
                await _wait_before_the_check(wait)
        invalid = HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials."
        )
        if user is None or not user.totp_enabled:
            raise invalid
        # The lock first, and one verification for any name: neither answer nor time tells it (#2015).
        if auth_service.is_locked(user):
            await db.commit()
            raise HTTPException(
                status_code=status.HTTP_423_LOCKED,
                detail="Account temporarily locked after too many failed attempts.",
            )
        # One verification for any name, a name not the account's on a hash no password matches, and
        # one answer and one count against the address for a wrong name and a wrong password
        # (SEC-AUTH-1): neither tells the name, and neither locks the account.
        normalized_username = payload.username.strip()
        password_ok = False
        if security.constant_time_equals(user.username, normalized_username):
            password_ok = security.verify_password(user.password_hash, payload.password)
        else:
            security.verify_password_of_no_one(payload.password)
        if not password_ok:
            _count_a_failed_password(request)
            if device is None:
                _count_an_installation_failure(request)
            await auth_service.record_audit(
                db, username=normalized_username, event="login_password", success=False,
                ip_address=_client_ip(request), user_agent=_user_agent(request),
            )
            await db.commit()
            raise invalid
        _failed_passwords.pop(_brake_key(request), None)
        if security.password_needs_rehash(user.password_hash):
            await auth_service.set_password(db, user, payload.password)
        await db.commit()
        challenge = security.sign_login_challenge(
            user.id, security.credential_stamp(user.password_hash)
        )
        return LoginChallengeResponse(challenge=challenge)


@router.post(
    "/login/totp",
    response_model=MeResponse,
    summary="Step 2: TOTP verification",
    description="Verify the 2FA code (or recovery code) and create a session cookie. Rate-limited to 10 attempts per 60 seconds per IP.",
    responses={401: {"description": "Verification failed"}, 423: {"description": "Account locked"}},
)
async def login_totp(
    payload: TotpVerifyRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> MeResponse:
    """Step 2: verify TOTP or recovery code and create a session."""
    _enforce_login_rate(request)
    verified = security.verify_login_challenge(payload.challenge)
    invalid = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED, detail="Verification failed."
    )
    # Checked and taken in one step (#1721), so a second request with it is refused here.
    if verified is None or not _claim_challenge(payload.challenge):
        raise invalid
    user = await db.get(AuthUser, verified[0])
    # A challenge issued before a new password or signing out everywhere stays spent (#2015).
    if (
        user is None
        or not user.totp_enabled
        or not user.totp_secret
        or not security.constant_time_equals(
            verified[1], security.credential_stamp(user.password_hash)
        )
    ):
        raise invalid
    if auth_service.is_locked(user):
        _release_challenge(payload.challenge)
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_423_LOCKED,
            detail="Account temporarily locked after too many failed attempts.",
        )

    ok = False
    if payload.code:
        try:
            secret = security.decrypt_secret(user.totp_secret)
        except ValueError:
            # The stored TOTP secret can't be decrypted — SECRET_KEY was changed without a
            # rotation. Surface a clean 5xx (not a "wrong code" 401) and point the operator at
            # the fix, instead of leaking an unhandled 500 from the global handler.
            logger.error(
                "Cannot decrypt the stored 2FA seed; the server key likely changed without a "
                "rotation. The fix is in docs/self-hosting/locked-out.md, 'Changed or lost' "
                "(rotate the key on the host, or reset 2FA)."
            )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Two-factor verification is temporarily unavailable due to a server "
                "configuration problem.",
            ) from None
        step = security.verify_totp_step(secret, payload.code)
        # Single-use: accept only a valid code whose time-step is strictly newer than the last
        # one consumed, so a code can't be replayed within its 30s window. Checked and spent in
        # one conditional UPDATE (#1379), so two requests with one code cannot both sign in.
        ok = step is not None and await auth_service.spend_totp_step(db, user, step)
    by_recovery_code = False
    if not ok and payload.recovery_code:
        ok = by_recovery_code = await auth_service.consume_recovery_code(db, user, payload.recovery_code)
    if not ok:
        await auth_service.register_failed_attempt(db, user)
        _release_challenge(payload.challenge)
        _record_challenge_failure(payload.challenge)
        await auth_service.record_audit(
            db, username=user.username, event="login_totp", success=False,
            ip_address=_client_ip(request), user_agent=_user_agent(request),
        )
        await db.commit()
        if auth_service.is_locked(user):
            _security_event(request, "account_locked", user.username)
        raise invalid

    await auth_service.reset_failed_attempts(db, user)
    _start_the_installation_count_again()  # a completed sign-in (SEC-AUTH-1)
    _spend_challenge(payload.challenge)
    # A sign-in ends the session the browser brought with it, if any (#1767).
    await _end_the_presented_sessions(request, db)
    raw_token, session = await auth_service.create_session(
        db, user, _client_ip(request), _user_agent(request)
    )
    await auth_service.record_audit(
        db, username=user.username, event="login_recovery" if by_recovery_code else "login",
        success=True, ip_address=_client_ip(request), user_agent=_user_agent(request),
    )
    await db.commit()
    set_session_cookie(response, raw_token, request)
    _set_the_device_cookie(response, request, user)  # this browser's lane (SEC-AUTH-1)
    return MeResponse(
        username=user.username, totp_enabled=user.totp_enabled, csrf_token=session.csrf_token
    )


@router.get(
    "/me",
    response_model=MeResponse,
    summary="Current logged-in user",
    description="Returns the username, TOTP status and CSRF token of the active session.",
    responses={401: {"description": "Not logged in"}},
)
async def me(
    request: Request, db: AsyncSession = Depends(get_db), user: AuthUser = Depends(require_user)
) -> MeResponse:
    """Return the current session's username, TOTP status and CSRF token."""
    # Same #403 capture as auth_status: `user` arrived via require_user BEFORE the second
    # get_current_session call below, so a touch rollback there would expire it and the reads
    # in the return would be the MissingGreenlet 500. The session's own attributes are safe —
    # the guard refreshes the object it returns.
    username_value = user.username
    totp_enabled_value = user.totp_enabled
    session = await get_current_session(request, db)
    csrf = session.csrf_token if session else ""
    return MeResponse(username=username_value, totp_enabled=totp_enabled_value, csrf_token=csrf)


@router.post(
    "/webauthn/register/options",
    response_model=WebAuthnCeremonyOptionsResponse,
    summary="Create passkey registration options",
    description=(
        "Creates a one-time WebAuthn registration challenge and returns the browser options payload. "
        "The password and the current authenticator code are verified first (a step-up); a refusal "
        "is written to the login audit. On an installation behind a proxy (TRUSTED_PROXY_IPS names "
        "one outside the machine) a request that did not come through it is refused first."
    ),
    responses={
        401: {"description": "Password or authenticator code incorrect"},
        403: {"description": "Behind a proxy, and this request did not come through it"},
    },
)
async def webauthn_register_options(
    payload_in: WebAuthnRegisterOptionsRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(require_user),
) -> WebAuthnCeremonyOptionsResponse:
    """Create a one-time WebAuthn registration challenge — after a step-up (#1353).

    A passkey signs in on its own, so adding one is asked with the two factors the reader holds,
    like new recovery codes: rate-limited, the code used once, a refusal audited.
    """
    if visit_bypasses_the_proxy(request):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Passkeys work through your own domain, not through this address.",
        )
    _enforce_login_rate(request, user.username)
    password_ok = security.verify_password(user.password_hash, payload_in.current_password)
    if not (password_ok and await _step_code_ok(db, user, payload_in.totp_code)):
        await auth_service.record_audit(
            db, username=user.username, event="passkey_add_refused", success=False,
            ip_address=_client_ip(request), user_agent=_user_agent(request),
        )
        await db.commit()
        _security_event(request, "step_up_refused", user.username, "passkey_add_refused")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Password or authenticator code is incorrect.",
        )
    payload = await webauthn_service.begin_registration(
        db,
        user=user,
        rp_id=_request_rp_id(request),
        origin=_request_origin(request),
    )
    await _reissue_session(request, response, db, user)
    await db.commit()
    return WebAuthnCeremonyOptionsResponse.model_validate(payload)


@router.post(
    "/webauthn/register/verify",
    response_model=WebAuthnVerifyResponse,
    summary="Verify passkey registration",
    description=(
        "Verifies the browser registration response and stores the credential server-side. A "
        "credential id already on record is refused, never written over."
    ),
    responses={
        400: {"description": "Registration verification failed"},
        409: {"description": "Passkey already registered"},
    },
)
async def webauthn_register_verify(
    payload: WebAuthnRegistrationVerifyRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(require_user),
) -> WebAuthnVerifyResponse:
    """Verify the browser registration response and store the credential."""
    try:
        result = await webauthn_service.finish_registration(
            db,
            user=user,
            challenge_id=payload.challenge_id,
            credential=payload.credential,
        )
    except ValueError as exc:
        await db.rollback()
        # A failed registration spends its challenge too (#2125): the rollback had put it back.
        await webauthn_service.discard_challenge(db, payload.challenge_id)
        await db.commit()
        known = isinstance(exc, webauthn_service.PasskeyAlreadyRegisteredError)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT if known else status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    # A new way in is written down (#1353): adding a passkey left no trace in the login audit.
    await auth_service.record_audit(
        db, username=user.username, event="passkey_added", success=True,
        ip_address=_client_ip(request), user_agent=_user_agent(request),
    )
    await db.commit()
    return WebAuthnVerifyResponse.model_validate(result)


@router.post(
    "/webauthn/authenticate/options",
    response_model=WebAuthnCeremonyOptionsResponse,
    summary="Create passkey authentication options",
    description="Creates a one-time WebAuthn authentication challenge for unlocking.",
    responses={400: {"description": "No usable credential"}},
)
async def webauthn_authenticate_options(
    payload: WebAuthnAuthenticationOptionsRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(require_user),
) -> WebAuthnCeremonyOptionsResponse:
    """Create a one-time WebAuthn authentication challenge for unlocking."""
    try:
        result = await webauthn_service.begin_authentication(
            db,
            user=user,
            rp_id=_request_rp_id(request),
            origin=_request_origin(request),
            credential_id_hint=payload.credential_id,
        )
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    await db.commit()
    return WebAuthnCeremonyOptionsResponse.model_validate(result)


@router.post(
    "/webauthn/authenticate/verify",
    response_model=WebAuthnVerifyResponse,
    summary="Verify passkey authentication",
    description=(
        "Verifies a WebAuthn assertion using the stored credential public key. Rate-limited to 10 "
        "attempts per 60 seconds per IP, with the sign-in; a failure is written to the login audit."
    ),
    responses={
        400: {"description": "Authentication verification failed"},
        429: {"description": "Too many attempts"},
    },
)
async def webauthn_authenticate_verify(
    payload: WebAuthnAuthenticationVerifyRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(require_user),
) -> WebAuthnVerifyResponse:
    """Verify a WebAuthn assertion against the stored credential; a passed unlock renews the session."""
    username = user.username  # read before a failure's rollback expires the row
    _enforce_login_rate(request, username)  # each failure writes an audit row (#2146)
    try:
        result = await webauthn_service.finish_authentication(
            db,
            user=user,
            challenge_id=payload.challenge_id,
            credential=payload.credential,
        )
    except ValueError as exc:
        await db.rollback()
        # A failed unlock spends its challenge (#1379): the rollback had put it back.
        await webauthn_service.discard_challenge(db, payload.challenge_id)
        await auth_service.record_audit(
            db, username=username, event="passkey_unlock_refused", success=False,
            ip_address=_client_ip(request), user_agent=_user_agent(request),
        )
        await db.commit()
        _security_event(request, "step_up_refused", username, "passkey_unlock_refused")
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    await _reissue_session(request, response, db, user)
    await db.commit()
    return WebAuthnVerifyResponse.model_validate(result)


@router.post(
    "/webauthn/login/options",
    response_model=WebAuthnCeremonyOptionsResponse,
    summary="Passkey login step 1: options",
    description="Open endpoint. Creates a discoverable-credential WebAuthn challenge so a passkey can log in without a password. Rate-limited.",
    responses={400: {"description": "No passkey or no account"}, 429: {"description": "Too many attempts"}},
)
async def webauthn_login_options(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> WebAuthnCeremonyOptionsResponse:
    """Open: create a discoverable-credential passkey login challenge."""
    _enforce_login_rate(request)
    try:
        result = await webauthn_service.begin_login(
            db,
            rp_id=_request_rp_id(request),
            origin=_request_origin(request),
        )
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    await db.commit()
    return WebAuthnCeremonyOptionsResponse.model_validate(result)


@router.post(
    "/webauthn/login/verify",
    response_model=MeResponse,
    summary="Passkey login step 2: verify + session",
    description="Open endpoint. Verifies a passkey assertion (user verification required = two factors) and creates a session cookie. Rate-limited.",
    responses={401: {"description": "Passkey login failed"}, 429: {"description": "Too many attempts"}},
)
async def webauthn_login_verify(
    payload: WebAuthnAuthenticationVerifyRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> MeResponse:
    """Open: verify a passkey assertion and issue a session (passwordless login)."""
    _enforce_login_rate(request)
    try:
        user = await webauthn_service.finish_login(
            db,
            challenge_id=payload.challenge_id,
            credential=payload.credential,
        )
    except ValueError as exc:
        await db.rollback()
        # A failed sign-in spends its challenge (#1379): the rollback had put it back.
        await webauthn_service.discard_challenge(db, payload.challenge_id)
        await auth_service.record_audit(
            db, username="(passkey)", event="login_passkey", success=False,
            ip_address=_client_ip(request), user_agent=_user_agent(request),
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Passkey login failed."
        ) from exc

    # A passkey is a full passwordless sign-in, so it must not bypass the mandatory-2FA design:
    # refuse it unless the account's 2FA is fully enrolled. This closes the window after a
    # host-side 2FA reset (totp_enabled=False, setup incomplete) during which a surviving passkey
    # could otherwise log straight in, and any state where setup is not complete.
    if not user.totp_enabled:
        await auth_service.record_audit(
            db, username=user.username, event="login_passkey", success=False,
            ip_address=_client_ip(request), user_agent=_user_agent(request),
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Passkey sign-in is unavailable until two-factor setup is complete.",
        )

    _start_the_installation_count_again()  # a completed sign-in (SEC-AUTH-1)
    await _end_the_presented_sessions(request, db)
    raw_token, session = await auth_service.create_session(
        db, user, _client_ip(request), _user_agent(request)
    )
    await auth_service.record_audit(
        db, username=user.username, event="login_passkey", success=True,
        ip_address=_client_ip(request), user_agent=_user_agent(request),
    )
    await db.commit()
    set_session_cookie(response, raw_token, request)
    _set_the_device_cookie(response, request, user)  # this browser's lane (SEC-AUTH-1)
    return MeResponse(
        username=user.username, totp_enabled=user.totp_enabled, csrf_token=session.csrf_token
    )


@router.delete(
    "/webauthn/credentials",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete every passkey",
    description=(
        "Deletes every passkey of the current user, on every device. The password and the current "
        "authenticator code are verified first (a step-up); the deletion and a refusal are both "
        "written to the login audit (#1583). One passkey is deleted by its id instead."
    ),
    responses={401: {"description": "Password or authenticator code incorrect"}},
)
async def webauthn_reset_credentials(
    payload_in: WebAuthnResetCredentialsRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(require_user),
) -> None:
    """Delete every passkey of the user — the reader's explicit choice, after a step-up (#1583).

    This took every device's passkey on a session alone and wrote nothing down, and the app called
    it by itself whenever a registration failed. It now asks the two factors that adding a passkey
    asks, braked and single-use like the other step-ups, and either outcome leaves a row in the
    login audit.
    """
    _enforce_login_rate(request, user.username)
    password_ok = security.verify_password(user.password_hash, payload_in.current_password)
    if not (password_ok and await _step_code_ok(db, user, payload_in.totp_code)):
        await auth_service.record_audit(
            db, username=user.username, event="passkeys_delete_all_refused", success=False,
            ip_address=_client_ip(request), user_agent=_user_agent(request),
        )
        await db.commit()
        _security_event(request, "step_up_refused", user.username, "passkeys_delete_all_refused")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Password or authenticator code is incorrect.",
        )
    await _drop_passkeys(db, user)
    await auth_service.record_audit(
        db, username=user.username, event="passkeys_deleted_all", success=True,
        ip_address=_client_ip(request), user_agent=_user_agent(request),
    )
    await _reissue_session(request, response, db, user)
    await db.commit()


@router.get(
    "/webauthn/credentials",
    response_model=list[WebAuthnCredentialRead],
    summary="List passkeys",
    description=(
        "Every passkey registered for the current user, oldest first: device type, backup "
        "state, transports, when it was added and when it last unlocked the app. No name "
        "column, and no key material (#1084)."
    ),
)
async def webauthn_list_credentials(
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(require_user),
) -> list[WebAuthnCredentialRead]:
    """List the user's passkeys, oldest first — what the settings list shows (#1084)."""
    rows = (
        (
            await db.execute(
                select(AuthWebAuthnCredential)
                .where(AuthWebAuthnCredential.user_id == user.id)
                .order_by(AuthWebAuthnCredential.created_at, AuthWebAuthnCredential.id)
            )
        )
        .scalars()
        .all()
    )
    return [
        WebAuthnCredentialRead(
            id=row.id,
            credential_id=row.credential_id,
            device_type=row.device_type,
            backed_up=bool(row.backed_up),
            transports=[item for item in (row.transports or "").split(",") if item],
            created_at=row.created_at,
            last_used_at=row.last_used_at,
        )
        for row in rows
    ]


@router.delete(
    "/webauthn/credentials/{credential_row_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete one passkey",
    description=(
        "Deletes one passkey by its row id; the others stay. A browser whose app lock used "
        "this passkey falls back to the password on its next unlock. The password and the current "
        "authenticator code are verified first (a step-up); a refusal is written to the login audit."
    ),
    responses={
        401: {"description": "Password or authenticator code incorrect"},
        404: {"description": "No such passkey for this user"},
    },
)
async def webauthn_delete_credential(
    credential_row_id: int,
    payload_in: StepUpRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(require_user),
) -> None:
    """Delete one of the user's passkeys (#1084), after a step-up (#1759). Not yours, or gone
    already: the same 404."""
    row = await db.get(AuthWebAuthnCredential, credential_row_id)
    if row is None or row.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Passkey not found.")
    await _require_step_up(
        request, db, user, payload_in.current_password, payload_in.totp_code,
        refused_event="passkey_delete_refused",
    )
    await db.delete(row)
    await auth_service.record_audit(
        db, username=user.username, event="passkey_deleted", success=True,
        ip_address=_client_ip(request), user_agent=_user_agent(request),
    )
    await _reissue_session(request, response, db, user)
    await db.commit()


async def _end_the_presented_sessions(request: Request, db: AsyncSession) -> None:
    """A sign-in ends the session the browser brought with it (#1767), under either cookie name:
    over https the name before SEC-AUTH-3 is no longer read, and its session ends here too."""
    for raw in presented_session_tokens(request):
        await auth_service.revoke_presented_session(db, raw)


def _clear_this_browser(response: Response) -> None:
    """The session cookie goes, and the browser's copies of the signed-in data with it.

    Every way out that ends this browser's session answers with this (#1763, #1778): its HTTP
    cache, and its storage for this origin — the persisted query cache, the worker's Cache Storage
    and its registration. The frontend empties the first two itself; this reaches whatever else the
    origin stored, in a browser that honours the header (a secure context).
    """
    clear_session_cookie(response)
    response.headers["Clear-Site-Data"] = '"cache", "storage"'


@router.post(
    "/app-lock",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Lock this session",
    description=(
        "The app lock came down on this browser: from now on this session answers 423 on every "
        "route but the lock screen's own (`GET /me`, the passkey unlock, this one) and the open "
        "ones, such as signing out. A passed passkey unlock issues a new, unlocked session."
    ),
    responses={403: {"description": "CSRF token missing or invalid"}},
)
async def lock_the_app(
    request: Request, db: AsyncSession = Depends(get_db), _user: AuthUser = Depends(require_user)
) -> Response:
    """Lock the session the request runs in (#2270)."""
    session = await db.get(AuthSession, request.state.session_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required."
        )
    await app_lock.lock(db, session)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Log out",
    description=(
        "Revokes the current session and deletes the session cookie. A cookie whose session has "
        "already ended (revoked, idle or expired) is deleted as well."
    ),
    responses={403: {"description": "CSRF token missing or invalid for a live session"}},
)
async def logout(
    request: Request, response: Response, db: AsyncSession = Depends(get_db)
) -> Response:
    """Revoke the current session and clear the session cookie.

    ON THE OPEN LIST, SO IT CHECKS A LIVE SESSION'S CSRF TOKEN ITSELF (#1778). A session that had
    already ended — revoked from another device, idle or past its term — was answered 401 by the
    gate, and the browser was never asked to clear its copies. A live session is ended only with its
    CSRF token, as the gate asked; a cookie that names no live session is simply deleted. A request
    with no session cookie at all ends nothing and is asked to clear nothing: the cookie is
    SameSite=Strict, so that is what a request from another site looks like.
    """
    session = await get_current_session(request, db)
    if session is not None:
        request.state.user_id = session.user_id  # the access log's subject, a refusal's too (#2096)
        csrf = request.headers.get("x-csrf-token", "")
        if not csrf or not security.constant_time_equals(csrf, session.csrf_token):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="CSRF token is missing or invalid."
            )
        await auth_service.revoke_session(db, session)
        await db.commit()
        user = await db.get(AuthUser, session.user_id)
        _security_event(request, "sign_out", user.username if user else None)
    # Only the cookie under this request's own name clears the browser (SEC-AUTH-3): over https a
    # `balance_session` may be a sibling host's plant, so it is expired on its own, with no
    # Clear-Site-Data and the `__Host-` cookie untouched.
    if presented_session_token(request):
        _clear_this_browser(response)
    elif session_cookie_name(request) != SESSION_COOKIE_NAME and request.cookies.get(SESSION_COOKIE_NAME):
        response.delete_cookie(SESSION_COOKIE_NAME, path="/")
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.post(
    "/logout-all",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Terminate all sessions",
    description=(
        "Revokes all active sessions of the user (including other devices), every passkey and every "
        "API key, and ends every open reset link. The password and the current authenticator code are verified first (a step-up); "
        "a refusal is written to the login audit."
    ),
    responses={401: {"description": "Password or authenticator code incorrect"}},
    dependencies=[Depends(_refuse_in_demo)],
)
async def logout_all(
    payload_in: StepUpRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(require_user),
) -> Response:
    """Every session, this one too, every passkey and every API key end, after a step-up (#1759)."""
    await _require_step_up(
        request, db, user, payload_in.current_password, payload_in.totp_code,
        refused_event="logout_all_refused",
    )
    await auth_service.revoke_all_sessions(db, user)
    # The same password under a new salt moves the stamp a sign-in challenge carries (#2015).
    await auth_service.set_password(db, user, payload_in.current_password)
    await _drop_passkeys(db, user)
    # A named API key signs in without the password or a code as well, so it goes too (#1584).
    await api_key_service.revoke_all_api_keys(db)
    # So does a reset link still open: it would set a password while the owner thinks all is shut.
    await password_reset_service.end_all(db)
    await auth_service.record_audit(
        db, username=user.username, event="logout_all", success=True,
        ip_address=_client_ip(request), user_agent=_user_agent(request),
    )
    await db.commit()
    _security_event(request, "sign_out_everywhere", user.username)
    # This device's session is among the ones that ended (#1778).
    _clear_this_browser(response)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.post(
    "/logout-others",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Sign out the other devices",
    description=(
        "Revokes every session of the user but the one making this request, which stays signed in "
        "with its cookie. Passkeys and API keys are left alone, so no step-up is asked, as signing "
        "one other device out by its id asks none (#2123)."
    ),
    dependencies=[Depends(_refuse_in_demo)],
)
async def logout_others(
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(require_user),
) -> Response:
    """The offer after a new second factor (#2123, ASVS V7.4.3): every other session ends."""
    await auth_service.revoke_all_sessions(db, user, except_id=request.state.session_id)
    await db.commit()
    _security_event(request, "sign_out_others", user.username)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/sessions",
    response_model=list[AuthSessionRead],
    summary="List signed-in devices",
    description=(
        "Every session of the current user that is still valid — not revoked, not expired, not "
        "idle past its window — newest first, with the device its user agent names and whether "
        "it is the one making this request (#1087). Revoked and expired sessions are not listed: "
        "a device that is already out has nothing to sign out of."
    ),
)
async def list_sessions(
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(require_user),
) -> list[AuthSessionRead]:
    """The user's live sessions, newest first, the current one marked (#1087)."""
    # CAPTURED BEFORE THE TOUCH (#403): a touch rolled back under a lock expires the user.
    user_id = user.id
    current = await get_current_session(request, db)
    now = auth_service._utcnow()
    rows = (
        (
            await db.execute(
                select(AuthSession)
                .where(
                    AuthSession.user_id == user_id,
                    AuthSession.revoked_at.is_(None),
                    AuthSession.expires_at > now,
                    AuthSession.idle_expires_at > now,
                )
                .order_by(AuthSession.created_at.desc(), AuthSession.id.desc())
            )
        )
        .scalars()
        .all()
    )
    if _is_demo_subprocess():
        # EVERY DEMO VISITOR IS THE ONE DEMO USER (#1572), so the user's other sessions there are
        # strangers' devices, with their address and their browser. The caller gets their own row
        # and nothing else, and no row at all when there is no current session to point at.
        rows = [row for row in rows if current is not None and row.id == current.id]
    return [
        AuthSessionRead(
            id=row.id,
            device=session_device.describe_user_agent(row.user_agent),
            user_agent=row.user_agent,
            ip_address=row.ip_address,
            created_at=row.created_at,
            last_seen_at=row.last_seen_at,
            current=current is not None and row.id == current.id,
        )
        for row in rows
    ]


@router.delete(
    "/sessions/{session_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Sign one device out",
    description=(
        "Revokes one session by its id — a lost phone, signed out from the laptop. Signing out "
        "the session that makes this request is allowed and clears its cookie, the same as "
        "logging out (#1087)."
    ),
    responses={404: {"description": "No such live session for this user"}},
    dependencies=[Depends(_refuse_in_demo)],
)
async def revoke_one_session(
    session_id: int,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(require_user),
) -> Response:
    """Sign one device out (#1087). Not yours, gone, or already out: the same 404."""
    row = await db.get(AuthSession, session_id)
    if row is None or row.user_id != user.id or row.revoked_at is not None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found.")
    await auth_service.revoke_session(db, row)
    await db.commit()
    _security_event(request, "sign_out", user.username)
    # The path's id, not row.id (#403): a touch rolled back under a lock expires the row, and the
    # device is already signed out by then, so a failure here would be a 500 for a done job.
    current = await get_current_session(request, db)
    if current is None or current.id == session_id:
        # This device signed itself out, and the sign-out after it carries no cookie (#1778).
        _clear_this_browser(response)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.post(
    "/change-password",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Change password",
    description=(
        "Changes the password. A new password on the shipped list of common and leaked passwords "
        "(`password.common`), one whose letters alone, or letters and digits, are the username's or "
        "\"balance\" (`password.guessable`), or one shorter than 12 characters without the spaces "
        "at its start and end (`password.short`), is refused first (422, `detail.code`), "
        "before anything is checked or counted. The password and the current authenticator code "
        "are verified next (a step-up); a refusal is written to the login audit and counts toward "
        "the account lock. "
        "All other sessions, every passkey and every API key are revoked and every open reset link "
        "ends; this session goes on under a new token."
    ),
    responses={
        401: {"description": "Password or authenticator code incorrect"},
        422: {"description": "Invalid request, or a common, leaked or guessable new password"},
        423: {"description": "Account locked"},
    },
    dependencies=[Depends(_refuse_in_demo)],
)
async def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(require_user),
) -> Response:
    """Change the password after a step-up (#2014); all other sessions, every passkey and every
    API key are revoked, and this session gets a new token."""
    # Before the step-up (#2027): a refused new password spends no code and counts toward no lock.
    _refuse_a_guessable_password(payload.new_password, user.username)
    await _require_step_up(
        request, db, user, payload.current_password, payload.totp_code,
        refused_event="change_password", counts_toward_lock=True,
    )
    # ONE COMMIT (#1961): a revocation that failed after a committed password left it changed.
    await auth_service.set_password(db, user, payload.new_password)
    await auth_service.revoke_all_sessions(db, user, except_id=request.state.session_id)
    await _drop_passkeys(db, user)
    await api_key_service.revoke_all_api_keys(db)
    # A reset link minted before would set another password over the one just chosen.
    await password_reset_service.end_all(db)
    await auth_service.record_audit(
        db, username=user.username, event="change_password", success=True,
        ip_address=_client_ip(request), user_agent=_user_agent(request),
    )
    await _reissue_session(request, response, db, user)
    await db.commit()
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


# The hosting side mints a token on the host (`scripts.password_reset_token`) and mails the link;
# these two open routes spend it. Every token that cannot be spent (unknown, expired, spent,
# replaced, dead after MAX_FAILURES wrong second factors) gets the one answer below, and no answer
# carries the token or tells which of those it was.
def _reset_link_refused() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail={
            "code": "password_reset.invalid_link",
            "message": "This reset link cannot be used. Ask for a new one.",
        },
    )


async def _live_reset_link(
    request: Request, db: AsyncSession, token: str
) -> tuple[password_reset_service.LiveToken, AuthUser]:
    _enforce_login_rate(request)
    live = await password_reset_service.find_live(db, token)
    user = await auth_service.get_user(db) if live is not None else None
    if live is None or user is None:
        _security_event(request, "password_reset_refused", audit="invalid_link")
        raise _reset_link_refused()
    return live, user


def _asks_second_factor(live: password_reset_service.LiveToken, user: AuthUser) -> bool:
    return live.scope == "password" and user.totp_enabled


@router.post(
    "/password-reset/check",
    response_model=PasswordResetCheckResponse,
    summary="Check a reset link",
    description=(
        "Open endpoint. What a one-time reset link's token resets (`password`, or `full`: a new "
        "password and 2FA set up again) and whether it asks the second factor. A token that cannot "
        "be used, for whatever reason, gets the same 400 (`password_reset.invalid_link`). "
        "Rate-limited with the sign-in, 10 per 60 seconds per address."
    ),
    responses={400: {"description": "The link cannot be used"}, 429: {"description": "Too many attempts"}},
    dependencies=[Depends(_refuse_in_demo)],
)
async def password_reset_check(
    payload: PasswordResetCheckRequest, request: Request, db: AsyncSession = Depends(get_db)
) -> PasswordResetCheckResponse:
    live, user = await _live_reset_link(request, db, payload.token)
    _security_event(request, "password_reset_check", audit=live.scope)
    return PasswordResetCheckResponse(scope=live.scope, needs_second_factor=_asks_second_factor(live, user))


@router.post(
    "/password-reset",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Reset the password from a one-time link",
    description=(
        "Open endpoint. Sets a new password with a one-time reset link's token. The app's password "
        "rule applies first (422, `detail.code`), before anything is counted. A `password` link on "
        "an account with 2FA asks the current authenticator code (`totp_code`, once per 30-second "
        "step) or an unused recovery code (`recovery_code`, spent); a wrong one counts toward the "
        "account lock and on the link, which dies after 5. 2FA stays; the passkeys go, as with "
        "every new password (#1353). A `full` link asks no second factor and resets 2FA as the host's `scripts.reset_2fa` does: the setup "
        "wizard enrols it again, and where setup asks a setup token the spent `full` link's token "
        "(`X-Setup-Token`) opens that wizard for an hour from the spend or from the last `/setup` it let through, never past a day from the spend, until a newer link, a finished setup, a revoke on the host (`scripts.password_reset_token revoke`) or the host's `scripts.reset_2fa` ends it (#2628). Either way every session ends and every API key is revoked, and the "
        "link and every other one are spent. A token that cannot be used gets the same 400 "
        "(`password_reset.invalid_link`)."
    ),
    responses={
        400: {"description": "The link cannot be used"},
        401: {"description": "The second factor is missing or wrong"},
        422: {"description": "Invalid request, or a common, leaked or guessable new password"},
        423: {"description": "Account locked"},
        429: {"description": "Too many attempts"},
    },
    dependencies=[Depends(_refuse_in_demo)],
)
async def password_reset(
    payload: PasswordResetRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> Response:
    """A new password from a one-time link (the reader lost it; the hosting side mailed the link)."""
    live, user = await _live_reset_link(request, db, payload.token)
    # Before the second factor (#2027): a refused new password spends no code and counts nothing.
    _refuse_a_guessable_password(payload.new_password, user.username)
    by_recovery_code = reserved = False
    if _asks_second_factor(live, user):
        _refuse_a_locked_account(user)
        if not payload.totp_code and not payload.recovery_code:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={
                    "code": "password_reset.second_factor_required",
                    "message": "Enter the code from your authenticator app or a recovery code.",
                },
            )
        # The attempt is taken, and committed, before any code is checked: requests at once cannot
        # read the same count and each get a guess beyond the link's limit.
        if not await password_reset_service.reserve_attempt(db, live):
            await db.rollback()
            _security_event(request, "password_reset_refused", audit="invalid_link")
            raise _reset_link_refused()
        await db.commit()
        reserved = True
        # The account's lock read again after the attempt is held: another request's wrong code
        # may have locked it since this one loaded the account.
        await db.refresh(user, attribute_names=["failed_attempts", "locked_until"])
        if auth_service.is_locked(user):
            await password_reset_service.release_attempt(db, live)
            await db.commit()
            # Another request with this link locked the account meanwhile: requests at once on
            # one link are worth a line, though a refusal while locked otherwise writes none.
            _security_event(request, "password_reset_refused", user.username, audit="locked_meanwhile")
            _refuse_a_locked_account(user)
        ok = False
        # One guess per attempt: a TOTP code when one is given, else the recovery code.
        if payload.totp_code:
            try:
                ok = await _step_code_ok(db, user, payload.totp_code)
            except ValueError:
                ok = False  # an undecryptable secret: no code passes (a full-scope link resets it)
        elif payload.recovery_code:
            ok = by_recovery_code = await auth_service.consume_recovery_code(
                db, user, payload.recovery_code
            )
        if not ok:
            await auth_service.register_failed_attempt(db, user)
            await auth_service.record_audit(
                db, username=user.username, event="password_reset", success=False,
                ip_address=_client_ip(request), user_agent=_user_agent(request),
            )
            await db.commit()
            _security_event(request, "password_reset_refused", user.username, audit="second_factor")
            if auth_service.is_locked(user):
                _security_event(request, "account_locked", user.username)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={
                    "code": "password_reset.second_factor_wrong",
                    "message": "That code is not right.",
                },
            )
    # Spent in one conditional UPDATE: of two requests with one link only one goes on. The loser
    # gives back what it spent of the second factor with the rollback.
    if not await password_reset_service.spend(db, live, reserved=reserved):
        await db.rollback()
        _security_event(request, "password_reset_refused", audit="invalid_link")
        raise _reset_link_refused()
    # ONE COMMIT (#1961): the password, the 2FA reset and every revocation stand or fall together.
    await auth_service.set_password(db, user, payload.new_password)
    if live.scope == "full":
        await password_reset_service.clear_two_factor(db, user)
    else:
        # A passkey signs in on its own: a new password takes them all, as every other (#1353).
        await _drop_passkeys(db, user)
        await auth_service.revoke_all_sessions(db, user)
        await api_key_service.revoke_all_api_keys(db)
        user.failed_attempts = 0
        user.locked_until = None
    await auth_service.record_audit(
        db, username=user.username,
        event="password_reset_full" if live.scope == "full" else (
            "password_reset_recovery" if by_recovery_code else "password_reset"
        ),
        success=True, ip_address=_client_ip(request), user_agent=_user_agent(request),
    )
    await db.commit()
    _security_event(request, "password_reset_done", user.username, audit=live.scope)
    # The new password moved the stamp and with it every lane; this browser, which just proved the
    # link and the second factor, gets one, so the owner signs in while sign-in is busy (SEC-AUTH-1).
    _set_the_device_cookie(response, request, user)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get(
    "/recovery-codes",
    response_model=RecoveryCodesStatus,
    summary="Recovery codes left",
    description=(
        "How many single-use recovery codes are still unused, and how many the current set holds. "
        "A count, never the codes: they are shown once, at setup or after a regeneration."
    ),
)
async def recovery_codes_status(
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(require_user),
) -> RecoveryCodesStatus:
    """The count a reader checks on the day the phone is gone (#1068)."""
    remaining, total = await auth_service.count_recovery_codes(db, user)
    return RecoveryCodesStatus(remaining=remaining, total=total)


@router.post(
    "/recovery-codes/regenerate",
    response_model=RecoveryCodesResponse,
    summary="New recovery codes",
    description=(
        "Replaces the recovery-code set. Both the password and the current authenticator code are "
        "verified first; the old codes stop working at once; the new ones are returned once, like "
        "at setup. Written to the login audit."
    ),
    responses={401: {"description": "Password or authenticator code incorrect"}},
)
async def regenerate_recovery_codes(
    payload: RegenerateRecoveryCodesRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(require_user),
) -> RecoveryCodesResponse:
    """A new set of codes, behind the two factors the reader holds (#1068)."""
    _enforce_login_rate(request, user.username)
    password_ok = security.verify_password(user.password_hash, payload.current_password)
    totp_ok = password_ok and await _step_code_ok(db, user, payload.totp_code)
    if not (password_ok and totp_ok):
        await auth_service.record_audit(
            db, username=user.username, event="recovery_codes_regenerate_refused", success=False,
            ip_address=_client_ip(request), user_agent=_user_agent(request),
        )
        await db.commit()
        _security_event(request, "step_up_refused", user.username, "recovery_codes_regenerate_refused")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Password or authenticator code is incorrect.",
        )
    codes = await auth_service.regenerate_recovery_codes(db, user)
    await auth_service.record_audit(
        db, username=user.username, event="recovery_codes_regenerated", success=True,
        ip_address=_client_ip(request), user_agent=_user_agent(request),
    )
    await _reissue_session(request, response, db, user)
    await db.commit()
    return RecoveryCodesResponse(recovery_codes=codes)


@router.post(
    "/totp/re-enroll/begin",
    response_model=TotpReenrollBeginResponse,
    summary="New authenticator: begin",
    description=(
        "Issues a new authenticator secret — as a QR and as text — behind the password and the "
        "current code, or a recovery code where the old phone is gone (#1235). Nothing is written: "
        "the old secret keeps working until the first code from the new app is confirmed, so a "
        "reader who scans and then loses the phone is not locked out. The pending secret travels "
        "encrypted inside a signed token that expires after ten minutes. Written to the login audit, "
        "as `totp_reenroll_recovery` when a recovery code was the second factor."
    ),
    responses={401: {"description": "Password, code or recovery code incorrect"}},
)
async def totp_reenroll_begin(
    payload: TotpReenrollBeginRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(require_user),
) -> TotpReenrollBeginResponse:
    """A new secret behind two factors; the account's secret stays until the confirm (#1235)."""
    _enforce_login_rate(request, user.username)
    password_ok = security.verify_password(user.password_hash, payload.current_password)
    second_ok = by_recovery_code = False
    if password_ok and payload.totp_code:
        # Spent, like every other step-up's code (#1379).
        second_ok = await _step_code_ok(db, user, payload.totp_code)
    if password_ok and not second_ok and payload.recovery_code:
        # Spent by this as the second factor, which is what it is for; the audit names it (#2146).
        second_ok = by_recovery_code = await auth_service.consume_recovery_code(
            db, user, payload.recovery_code
        )
    if not (password_ok and second_ok):
        await auth_service.record_audit(
            db, username=user.username, event="totp_reenroll_refused", success=False,
            ip_address=_client_ip(request), user_agent=_user_agent(request),
        )
        await db.commit()
        _security_event(request, "step_up_refused", user.username, "totp_reenroll_refused")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Password, authenticator code or recovery code is incorrect.",
        )
    secret = security.generate_totp_secret()
    session_stamp = await _session_stamp(request, db)
    await auth_service.record_audit(
        db, username=user.username,
        event="totp_reenroll_recovery" if by_recovery_code else "totp_reenroll_begun", success=True,
        ip_address=_client_ip(request), user_agent=_user_agent(request),
    )
    await _reissue_session(request, response, db, user)
    await db.commit()
    return TotpReenrollBeginResponse(
        provisioning_uri=security.totp_provisioning_uri(secret, user.username, auth_service.ISSUER),
        secret=secret,
        token=sign_pending_totp(
            user.id, session_stamp, security.credential_stamp(user.totp_secret or ""), secret
        ),
    )


@router.post(
    "/totp/re-enroll/confirm",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="New authenticator: confirm",
    description=(
        "The first code from the new app: when it is right, the new secret replaces the old one "
        "and the old app stops working (#1235). The passkeys stay — that is a separate factor. "
        "Written to the login audit."
    ),
    responses={401: {"description": "Token expired or not yours, or the code is wrong"}},
)
async def totp_reenroll_confirm(
    payload: TotpReenrollConfirmRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(require_user),
) -> None:
    """Replace the secret on the first right code from the new app (#1235)."""
    _enforce_login_rate(request, user.username)
    pending = verify_pending_totp(
        payload.token,
        user_id=user.id,
        session_stamp=await _session_stamp(request, db),
        stamp=security.credential_stamp(user.totp_secret or ""),
    )
    step = security.verify_totp_step(pending, payload.code) if pending is not None else None
    if pending is None or step is None:
        await auth_service.record_audit(
            db, username=user.username, event="totp_reenroll_refused", success=False,
            ip_address=_client_ip(request), user_agent=_user_agent(request),
        )
        await db.commit()
        _security_event(request, "step_up_refused", user.username, "totp_reenroll_refused")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="The code is wrong, or the new authenticator has expired — start again.",
        )
    user.totp_secret = security.encrypt_secret(pending)
    user.totp_enabled = True
    # Spent as a login spends one (#1379); the mark only moves forward, and an older step leaves it
    # standing without refusing the confirm — the begin may have spent this very step.
    await auth_service.spend_totp_step(db, user, step)
    await auth_service.record_audit(
        db, username=user.username, event="totp_reenrolled", success=True,
        ip_address=_client_ip(request), user_agent=_user_agent(request),
    )
    await db.commit()


@router.post(
    "/demo-login",
    response_model=MeResponse,
    summary="Demo instance single-step login",
    description="Only available on demo subprocess instances. Logs in with demo/balance without TOTP.",
    responses={403: {"description": "Not a demo instance"}},
)
async def demo_login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> MeResponse:
    """Single-step login for the demo instance (no TOTP required)."""
    if not _is_demo_subprocess():
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not a demo instance.")
    user = await auth_service.get_user(db)
    if user is None or not security.verify_password(user.password_hash, payload.password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials.")
    raw_token, session = await auth_service.create_session(db, user, ip_address=_client_ip(request), user_agent=_user_agent(request))
    await db.commit()
    set_session_cookie(response, raw_token, request)
    return MeResponse(username=user.username, totp_enabled=user.totp_enabled, csrf_token=session.csrf_token)
