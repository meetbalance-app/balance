from __future__ import annotations

import os
from collections.abc import AsyncGenerator

from fastapi import Depends, Request, Response, status
from fastapi.exceptions import HTTPException
from fastapi.routing import iter_route_contexts
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.routing import Match

from app.core import security
from app.core.client_ip import forwarded_headers_trusted
from app.core.config import get_settings
from app.core.database import AsyncSessionLocal
from app.models.auth import AuthSession, AuthUser
from app.services import app_lock, auth_service

#: The session cookie's name over plain http (SEC-AUTH-3): no prefix, since a browser refuses a
#: `__Host-` cookie without `Secure`, and plain http gets no `Secure`.
SESSION_COOKIE_NAME = "balance_session"
#: Its name wherever the cookie carries `Secure`: the `__Host-` prefix makes the browser keep it only
#: with `Secure`, `Path=/` and no `Domain`, so no sibling host and no plain-http answer can set it,
#: or overwrite it to sign the browser out (SEC-AUTH-3).
SECURE_SESSION_COOKIE_NAME = "__Host-balance_session"
#: The browser's device token (SEC-AUTH-1), under the same rule: the `__Host-` name where it
#: carries `Secure`, the plain one over plain http.
DEVICE_COOKIE_NAME = "balance_device"
SECURE_DEVICE_COOKIE_NAME = "__Host-balance_device"
#: How long a device token keeps its browser's lane after the sign-in that set it.
DEVICE_COOKIE_DAYS = 90

# Open paths under /api/v1 that require no session (bootstrap + OAuth callback).
_OPEN_AUTH_PREFIXES = (
    "/api/v1/auth/status",
    "/api/v1/auth/setup",
    "/api/v1/auth/login",
    # Passwordless passkey login (discoverable credentials) — no session yet. Only the
    # /login sub-path is open; register/authenticate still require a session.
    "/api/v1/auth/webauthn/login",
    "/api/v1/auth/demo-login",
    # Signing out with a session that has already ended (#1778). The route checks the CSRF token
    # of a live session itself; `/logout-all` is not under this prefix and stays behind the gate.
    "/api/v1/auth/logout",
    # A one-time reset link's token is the credential (the reader has lost the password); only the
    # check and the reset itself, both POST with the token in the body.
    "/api/v1/auth/password-reset",
    "/api/v1/sync/callback",
    "/api/v1/waitlist",
    "/api/v1/founding",
)
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
# A named key's scope by route template, never by path text: a path parameter spells anything (#2018).
_SYNC_SCOPE_ROUTES = frozenset({"/api/v1/sync/trigger"})
# Starting a bank link is a write: the open callback writes a bank session with the state it issues.
_WRITE_SCOPE_GETS = frozenset({"/api/v1/sync/connect"})
_ADMIN_SCOPE_PREFIXES = ("/api/v1/system/", "/api/v1/apikeys")
# Connecting SimpleFIN or forgetting its access picks the bank feed: more than a write (#1993).
_ADMIN_SCOPE_ROUTES = frozenset({"/api/v1/simplefin/connect", "/api/v1/simplefin"})
# What a LOCKED session may still ask (#2270), by method and exact path, and nothing else: the lock
# screen's own profile and CSRF token, the passkey unlock, and the lock itself. The open paths above
# (the status, signing out, signing in) come before the session and stay open.
_APP_LOCK_PASSES = frozenset(
    {
        ("GET", "/api/v1/auth/me"),
        ("POST", "/api/v1/auth/webauthn/authenticate/options"),
        ("POST", "/api/v1/auth/webauthn/authenticate/verify"),
        ("POST", "/api/v1/auth/app-lock"),
    }
)
APP_LOCKED = "auth.app_locked"


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    FastAPI dependency: yields a database session per request.

    Usage in route handlers:
        from fastapi import Depends
        from sqlalchemy.ext.asyncio import AsyncSession
        from app.api.deps import get_db

        @router.get("/")
        async def my_route(db: AsyncSession = Depends(get_db)):
            ...
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


async def get_overlay_db() -> AsyncGenerator[AsyncSession, None]:
    """Alias for get_db — the old DEMO_MODE overlay is removed."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


async def require_api_token(request: Request, db: AsyncSession = Depends(get_db)) -> None:
    """Defense-in-depth auth dependency (item 1.1).

    Sensitive routers (such as ``/system/*``: writing config, cert upload, restart,
    DB download) use this dependency as an extra layer. When no ``API_TOKEN``
    is configured the gate is open (dev/tests). If there is a token, access is
    allowed for (a) the logged-in browser SPA via a valid session cookie, or
    (b) machines with the ``API_TOKEN`` as bearer. CSRF on state-changing
    methods is already enforced by ``enforce_auth``.
    """
    settings = get_settings()
    if not settings.API_TOKEN:
        return
    if _machine_token_ok(request):
        return
    session = await get_current_session(request, db)
    if session is not None:
        return
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Missing or invalid bearer token.",
    )


#
# Two API-auth roles, deliberately kept SEPARATE (do not converge — plan item D7,
# closed 2026-06-25): (1) the machine ``API_TOKEN`` env var — a single shared secret,
# no scopes/expiry, zero DB dependency, for ops/monitoring (Prometheus scrapes
# ``/metrics``, restart scripts); (2) named ``api_keys`` rows — multi-key, scoped,
# revocable, auditable, for user-facing automation. Converging would force a DB lookup
# onto every ``/metrics`` scrape and add auth-surface risk for ~no benefit.

def _machine_token_ok(request: Request) -> bool:
    """Machine-token role: a valid ``API_TOKEN`` bearer (ops/monitoring — Prometheus,
    scripts). Single shared secret, no scopes, no DB. See the two-role note above."""
    settings = get_settings()
    if not settings.API_TOKEN:
        return False
    return security.constant_time_equals(
        request.headers.get("authorization", ""), f"Bearer {settings.API_TOKEN}"
    )


def _is_demo_subprocess() -> bool:
    """True inside the seeded demo instance (a known-credentials, fake-data sandbox)."""
    return get_settings().DEMO_INSTANCE and bool(os.environ.get("BALANCE_DEMO_SUBPROCESS"))


def _extract_named_key(request: Request) -> str | None:
    """Get the named API key from the X-API-Key header or Bearer (when not a machine token)."""
    explicit = request.headers.get("x-api-key", "")
    if explicit:
        return explicit
    # Use Bearer only if it is NOT the machine token.
    auth = request.headers.get("authorization", "")
    if auth.startswith("Bearer ") and not _machine_token_ok(request):
        candidate = auth[len("Bearer "):]
        settings = get_settings()
        # Guard once more: if API_TOKEN is set and matches, do not treat it as a named key.
        if settings.API_TOKEN and security.constant_time_equals(auth, f"Bearer {settings.API_TOKEN}"):
            return None
        return candidate
    return None


def _is_open_auth_path(path: str) -> bool:
    return any(path == p or path.startswith(p + "/") for p in _OPEN_AUTH_PREFIXES)


def _route_template(request: Request) -> str | None:
    """The template of the route the request reaches, or None. Matched here: the body gate asks
    before routing, and ``scope["route"].path`` holds only its own router's part (``/connect``)."""
    for route in iter_route_contexts(request.app.routes):
        if route.matches(request.scope)[0] == Match.FULL:
            return route.path
    return None


def _enforce_api_key_scope(method: str, route: str | None, scopes: list[str]) -> None:
    """Raises 403 if the named API key lacks the scope ``route`` (a template) asks of ``method``:
    GET /sync/connect → write, other safe methods → read, POST /sync/trigger → sync, writes under
    /system/ or /apikeys and SimpleFIN's connect and disconnect → admin, other writes → write."""
    if route in _WRITE_SCOPE_GETS:
        if "write" not in scopes:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="API key requires the 'write' scope to start a bank link.",
            )
        return

    if method in _SAFE_METHODS:
        if "read" not in scopes:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="API key requires the 'read' scope.",
            )
        return

    if route in _SYNC_SCOPE_ROUTES:
        if "sync" not in scopes:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="API key requires the 'sync' scope for sync trigger.",
            )
        return

    if route in _ADMIN_SCOPE_ROUTES:
        if "admin" not in scopes:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="API key requires the 'admin' scope to connect or disconnect SimpleFIN.",
            )
        return

    if route is not None and route.startswith(_ADMIN_SCOPE_PREFIXES):
        if "admin" not in scopes:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="API key requires the 'admin' scope for system management.",
            )
        return

    if "write" not in scopes:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="API key requires the 'write' scope for write operations.",
        )


async def get_current_session(request: Request, db: AsyncSession) -> AuthSession | None:
    """Valid session from the cookie, or ``None``."""
    return await auth_service.get_valid_session(db, presented_session_token(request))


async def enforce_auth(request: Request, db: AsyncSession = Depends(get_db)) -> None:
    """Global auth gate on all /api/v1 routes.

    Order: open paths → machine API_TOKEN → named API key → session cookie.
    State-changing methods require CSRF unless the call goes via an API key.
    """
    path = request.url.path
    if not await auth_service.is_setup_complete(db):
        # Bootstrap routes (/auth/setup*, /auth/status, /auth/login*, /sync/callback) MUST stay
        # open before first-time setup — there is no user to authenticate against yet. But in
        # PRODUCTION do NOT open the rest of the API in that window: an internet-facing fresh
        # install would otherwise expose every endpoint. Require the machine API_TOKEN for
        # non-bootstrap routes. Dev/test stay fully open so the suite (which never creates a
        # user) stays green.
        if _is_open_auth_path(path) or request.method == "OPTIONS":
            return
        # Dev/test, and the demo sandbox (deliberately known-credentials, no TOTP, separate
        # fake-data DB), stay fully open during the setup window — only a REAL production
        # install must lock it down. Without this the demo (which runs ENVIRONMENT=production
        # without TOTP, so setup is "incomplete" by design) would 401 on every call.
        if (
            get_settings().ENVIRONMENT != "production"
            or _is_demo_subprocess()
            or _machine_token_ok(request)
        ):
            return
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Setup is not complete; authentication required.",
        )
    if _is_open_auth_path(path) or request.method == "OPTIONS":
        return
    if _machine_token_ok(request):
        return

    # Named API key (X-API-Key header or Bearer when it is not a machine token).
    raw_key = _extract_named_key(request)
    if raw_key:
        from app.services.api_key_service import authenticate_named_key
        api_key = await authenticate_named_key(db, raw_key)
        if api_key is not None:
            request.state.api_key_id = api_key.id
            request.state.api_key_scopes = api_key.scopes
            _enforce_api_key_scope(request.method, _route_template(request), api_key.scopes)
            return
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key."
        )

    session = await get_current_session(request, db)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required."
        )
    request.state.session_id = session.id
    request.state.user_id = session.user_id  # before CSRF: a refused write's log names it (#2096)
    if request.method not in _SAFE_METHODS:
        csrf = request.headers.get("x-csrf-token", "")
        if not csrf or not security.constant_time_equals(csrf, session.csrf_token):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="CSRF token is missing or invalid.",
            )
    # THE SERVER HOLDS THE APP LOCK (#2270): a session whose screen is locked reads and changes
    # nothing until a passkey unlocks it. Machine tokens and named keys are no session and pass above.
    if (request.method, path) not in _APP_LOCK_PASSES and await app_lock.is_locked(
        db, session.token_hash
    ):
        raise HTTPException(
            status_code=status.HTTP_423_LOCKED,
            detail={"code": APP_LOCKED, "message": "The app is locked; unlock it to go on."},
            headers={"X-App-Locked": "1"},
        )


async def require_user(request: Request, db: AsyncSession = Depends(get_db)) -> AuthUser:
    """Dependency that yields the logged-in user (for /auth/me etc.)."""
    session = await get_current_session(request, db)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required."
        )
    user = await db.get(AuthUser, session.user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required."
        )
    request.state.session_id = session.id
    request.state.user_id = user.id
    return user


def _request_is_https(request: Request) -> bool:
    # Believed only from a trusted proxy (#1116): the Secure flag on the session cookie follows
    # the request line unless a peer in TRUSTED_PROXY_IPS says the edge was https.
    forwarded = ""
    if forwarded_headers_trusted(request):
        forwarded = request.headers.get("x-forwarded-proto", "").split(",", 1)[0].strip().lower()
    if forwarded:
        return forwarded == "https"
    return request.url.scheme.lower() == "https"


def _session_cookie_is_secure(request: Request) -> bool:
    return get_settings().SESSION_COOKIE_SECURE and _request_is_https(request)


def session_cookie_name(request: Request) -> str:
    """The one rule (SEC-AUTH-3): `__Host-balance_session` exactly where the cookie carries `Secure`
    (`SESSION_COOKIE_SECURE` on and a request that came over https), `balance_session` elsewhere."""
    return SECURE_SESSION_COOKIE_NAME if _session_cookie_is_secure(request) else SESSION_COOKIE_NAME


def presented_session_token(request: Request) -> str:
    """The session token this request's browser holds, read under this request's name alone.

    Over https a `balance_session` cookie is never believed, the one an install before SEC-AUTH-3
    set included: any sibling host or plain-http answer can set that name. The update therefore asks
    every https browser to sign in once, and that sign-in deletes the old cookie.
    """
    return request.cookies.get(session_cookie_name(request), "")


def presented_session_tokens(request: Request) -> list[str]:
    """Every session token the browser holds, under either name: what a sign-in ends (#1767)."""
    names = (SECURE_SESSION_COOKIE_NAME, SESSION_COOKIE_NAME)
    return [raw for raw in (request.cookies.get(name, "") for name in names) if raw]


def set_session_cookie(response: Response, raw_token: str, request: Request) -> None:
    settings = get_settings()
    secure = _session_cookie_is_secure(request)
    response.set_cookie(
        session_cookie_name(request),
        raw_token,
        max_age=settings.SESSION_ABSOLUTE_TIMEOUT_MINUTES * 60,
        httponly=True,
        secure=secure,
        samesite="strict",
        path="/",
    )
    if secure and request.cookies.get(SESSION_COOKIE_NAME):
        response.delete_cookie(SESSION_COOKIE_NAME, path="/")  # the name before SEC-AUTH-3


def presented_device_token(request: Request) -> str:
    """The device token this browser holds, under this request's name alone."""
    name = SECURE_DEVICE_COOKIE_NAME if _session_cookie_is_secure(request) else DEVICE_COOKIE_NAME
    return request.cookies.get(name, "")


def set_device_cookie(response: Response, token: str, request: Request) -> None:
    """The device token after a completed sign-in: signed, HttpOnly, host-only, `Path=/`, and the
    `__Host-` name with `Secure` wherever the session cookie has them (SEC-AUTH-1, SEC-AUTH-3)."""
    secure = _session_cookie_is_secure(request)
    response.set_cookie(
        SECURE_DEVICE_COOKIE_NAME if secure else DEVICE_COOKIE_NAME,
        token,
        max_age=DEVICE_COOKIE_DAYS * 86_400,
        httponly=True,
        secure=secure,
        samesite="strict",
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    """Both names: the `__Host-` one is deleted only by a `Secure` answer with `Path=/`."""
    response.delete_cookie(SECURE_SESSION_COOKIE_NAME, path="/", secure=True, httponly=True, samesite="strict")
    response.delete_cookie(SESSION_COOKIE_NAME, path="/")
