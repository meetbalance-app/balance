"""Short-lived, single-use store for headless report-render payloads (Phase B).

The scheduler (or an on-demand endpoint) computes a report's full render payload server-side
— config + resolved widget datasets + cover metadata — and stashes it here under a
high-entropy, single-use, TTL-bounded id. The bundled headless Chromium then navigates to the
frontend render page, which fetches the payload back over loopback by that id (and the entry
is deleted on first read). No user session or cookie is ever involved; the id is the capability.

In-memory by design: the app is single-process, the scheduler that creates the session and the
loopback fetch that consumes it run in the SAME process. Cleared between tests in conftest.
"""
from __future__ import annotations

import secrets
import time
from typing import Any

# id -> (expires_at_monotonic, payload)
_SESSIONS: dict[str, tuple[float, dict[str, Any]]] = {}

DEFAULT_TTL_SECONDS = 300.0


def _purge_expired(now: float) -> None:
    for key in [key for key, (expires_at, _) in _SESSIONS.items() if now > expires_at]:
        _SESSIONS.pop(key, None)


def create_render_session(payload: dict[str, Any], *, ttl_seconds: float = DEFAULT_TTL_SECONDS) -> str:
    """Store a render payload and return its opaque single-use id."""
    now = time.monotonic()
    _purge_expired(now)
    token = secrets.token_urlsafe(32)
    _SESSIONS[token] = (now + ttl_seconds, payload)
    return token


def consume_render_session(token: str) -> dict[str, Any] | None:
    """Return the payload for a token and delete it (single-use). None if missing/expired."""
    entry = _SESSIONS.pop(token, None)
    if entry is None:
        return None
    expires_at, payload = entry
    if time.monotonic() > expires_at:
        return None
    return payload


def reset_render_sessions() -> None:
    """Clear all sessions (used to isolate tests)."""
    _SESSIONS.clear()
