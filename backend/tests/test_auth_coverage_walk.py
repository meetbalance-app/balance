"""Every route the app serves is under `enforce_auth`, or is on a closed list that says why (#1040).

`enforce_auth` hangs on the `/api/v1` include (`main.py`), so every route under that prefix
inherits it structurally — and no test walked the route tree to say so: `test_founding.py`
measures the founding prefix, the handful of routes declared directly on `app` were measured by
nobody. This walk reads `app.routes` and asks, per route, whether `enforce_auth` is in its
dependant tree. What is not is compared against a CLOSED list: `/health` and `/metrics` (a
liveness probe and a scrape endpoint, the second behind the machine-token middleware), the
static mounts, and in dev/test the framework's own docs. A new route that reaches the client
without the gate, or a listed one that quietly gained it, is a red test and a sentence to write.

The count is a FLOOR in the sense the other floors here carry: the list is exact, never
"at least". Shown able to fail: an extra `@app.get("/probe")` with no dependency turns it red,
naming the path.
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute
from starlette.routing import Mount, Route

from app.api import later_routers
from app.api.deps import _OPEN_AUTH_PREFIXES, _is_open_auth_path, enforce_auth
from app.main import app

#: Routes that are deliberately outside `enforce_auth`, each with the reason it stays there.
OPEN_BY_DESIGN: dict[str, str] = {
    "/health": "liveness probe; a load balancer cannot log in",
    "/metrics": "Prometheus scrape; the bearer-token middleware guards it when API_TOKEN is set",
    "/api/cloud/background": "the hosting side's waker (#2208); its own CLOUD_STATUS_TOKEN, which opens nothing else",
    "/api/version": "which build is running (#3037): the build's commit and date or \"unknown\", nothing else",
}

#: Framework routes FastAPI mounts only outside production: `docs_url` and `openapi_url` are None
#: there, and the PUBLIC `/api/openapi.json` gives way to the authed one `main.py` declares under
#: `ENVIRONMENT == "production"` — which this suite, running as test, cannot see and does not claim.
FRAMEWORK_OUTSIDE_PRODUCTION = {"/api/docs", "/api/docs/oauth2-redirect", "/docs/oauth2-redirect", "/api/openapi.json"}

#: `deps._OPEN_AUTH_PREFIXES`, written out (#1379). Compared literally, so a prefix changed in the
#: code AND in security.md together — which `test_docs_mechanical_claims.py` accepts, because it
#: only checks that the two agree — is still a red test here.
OPEN_PREFIXES = (
    "/api/v1/auth/status",
    "/api/v1/auth/setup",
    "/api/v1/auth/login",
    "/api/v1/auth/webauthn/login",
    "/api/v1/auth/demo-login",
    "/api/v1/auth/logout",
    "/api/v1/auth/password-reset",
    "/api/v1/sync/callback",
    "/api/v1/waitlist",
    "/api/v1/founding",
)

#: Every /api/v1 route `enforce_auth` lets through with no credential at all — each one the open
#: prefixes reach — with the reason it has to answer before there is a session (#1379). A route
#: added under an open prefix is open by where it was declared; this makes that a sentence to write.
OPEN_API_PATHS: dict[str, str] = {
    "/api/v1/auth/status": "the login screen asks whether setup is done and who is signed in",
    "/api/v1/auth/setup": "first run: there is no account to sign in with yet",
    "/api/v1/auth/setup/confirm": "first run: the first authenticator code confirms the account",
    "/api/v1/auth/setup/check": "first run: whether the activation link's token still opens setup",
    "/api/v1/auth/login": "the password step of signing in",
    "/api/v1/auth/login/totp": "the second step of signing in, before a session exists",
    "/api/v1/auth/webauthn/login/options": "passwordless passkey login: the challenge",
    "/api/v1/auth/webauthn/login/verify": "passwordless passkey login: the assertion that issues the session",
    "/api/v1/auth/demo-login": "the demo's one-click login; 403 unless demo mode is on",
    "/api/v1/auth/logout": "signing out with a session that already ended; a live one needs its CSRF token",
    "/api/v1/auth/password-reset/check": "a one-time reset link's page asks what the link resets; the token is the credential",
    "/api/v1/auth/password-reset": "a one-time reset link sets a new password; the reader has lost the old one",
    "/api/v1/sync/callback": "the bank's redirect back; SameSite=Strict keeps the cookie off a cross-site redirect",
    "/api/v1/waitlist/signups": "the public landing's signup form",
    "/api/v1/waitlist/confirm": "the confirmation link in the waitlist's mail and the request its page sends (#2080)",
    "/api/v1/waitlist/unsubscribe": "the unsubscribe link in an email, and the one-click POST a mail program sends",
    "/api/v1/founding/survey": "the landing's anonymous price survey",
}


def _calls(dependant: Dependant) -> set[object]:
    found: set[object] = set()
    stack = [dependant]
    while stack:
        node = stack.pop()
        if node.call is not None:
            found.add(node.call)
        stack.extend(node.dependencies)
    return found


def _walk(application: FastAPI) -> tuple[dict[str, bool], list[str]]:
    """(path -> guarded?) for every route the app serves, and the mounts, in declaration order.

    FastAPI (0.128+) keeps an included router as ONE entry in `app.routes` and resolves its
    routes lazily, with the include's dependencies folded into each effective context's
    dependant — which is exactly where `enforce_auth` on the `/api/v1` include lands. The walk
    reads those contexts, so it measures what the app serves, not what a file declares.
    """
    # The routers a start leaves waiting (`later_routers`) included first: the walk reads them all.
    later_routers.include_the_rest()
    routes: dict[str, bool] = {}
    mounts: list[str] = []
    for route in application.routes:
        if isinstance(route, APIRoute):
            routes[route.path] = enforce_auth in _calls(route.dependant)
        elif isinstance(route, Mount):
            mounts.append(route.path)
        elif hasattr(route, "effective_route_contexts"):
            for context in route.effective_route_contexts():
                dependant = getattr(context, "dependant", None)
                routes[context.path] = dependant is not None and enforce_auth in _calls(dependant)
        elif isinstance(route, Route):
            # Starlette-level routes (the framework's docs) carry no dependant at all.
            routes[route.path] = False
    return routes, mounts


def test_every_api_v1_route_inherits_the_gate() -> None:
    routes, _ = _walk(app)
    api = {path: guarded for path, guarded in routes.items() if path.startswith("/api/v1/")}
    assert len(api) > 100, "the walk found too few routes to be reading the real app"
    unguarded = sorted(path for path, guarded in api.items() if not guarded)
    assert unguarded == [], f"/api/v1 routes outside enforce_auth: {unguarded}"


def test_what_is_outside_the_gate_is_exactly_the_closed_list() -> None:
    routes, mounts = _walk(app)
    outside = {path for path, guarded in routes.items() if not guarded and not path.startswith("/api/v1/")}
    outside -= FRAMEWORK_OUTSIDE_PRODUCTION
    assert outside == set(OPEN_BY_DESIGN), (
        f"routes outside enforce_auth that the closed list does not name: "
        f"{sorted(outside - set(OPEN_BY_DESIGN))}; listed but now guarded or gone: "
        f"{sorted(set(OPEN_BY_DESIGN) - outside)}"
    )
    # The mounts are static files (the PWA assets, the landing) — named so a new mount is a finding.
    assert mounts == [] or all(m.startswith("/static") or m.startswith("/api/static") for m in mounts), mounts


def test_the_app_level_api_routes_carry_the_gate_themselves() -> None:
    """Scalar and its script sit on `app`, not on the router, and carry the gate themselves."""
    routes, _ = _walk(app)
    on_app = {path: guarded for path, guarded in routes.items() if path.startswith("/api/") and not path.startswith("/api/v1/")}
    on_app = {
        p: g for p, g in on_app.items() if p not in FRAMEWORK_OUTSIDE_PRODUCTION and p not in OPEN_BY_DESIGN
    }
    assert on_app, "expected at least the Scalar route on the app itself"
    assert all(on_app.values()), f"app-level API routes without enforce_auth: {[p for p, g in on_app.items() if not g]}"


def test_the_walk_can_fail() -> None:
    """A route added without the gate is named — the walk is not a tautology over an empty set."""
    probe = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @probe.get("/probe")
    async def _probe() -> dict[str, bool]:  # pragma: no cover - never called
        return {"ok": True}

    routes, _ = _walk(probe)
    assert routes == {"/probe": False}


def test_the_open_prefixes_are_exactly_the_written_list() -> None:
    assert _OPEN_AUTH_PREFIXES == OPEN_PREFIXES


def test_the_routes_served_without_a_session_are_exactly_the_closed_list() -> None:
    routes, _ = _walk(app)
    open_paths = {path for path in routes if path.startswith("/api/v1/") and _is_open_auth_path(path)}
    assert open_paths == set(OPEN_API_PATHS), (
        f"routes open without a session that the closed list does not name: "
        f"{sorted(open_paths - set(OPEN_API_PATHS))}; listed but no longer open or gone: "
        f"{sorted(set(OPEN_API_PATHS) - open_paths)}"
    )
