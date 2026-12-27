"""Mint a valid login session for the existing user — host-local administration.

For host-local use (debugging, dashboard inspection) when you have host/DB
access but do not want to go through the password+TOTP flow. This does not
weaken online security: creating a session requires access to this machine and
the database, not to the network.

Usage:
  cd /opt/balance/backend
  uv run python -m scripts.issue_dev_session

Prints the raw session token. Set it as the `balance_session` cookie in the
browser (domain = your Balance host) to browse as the logged-in user; over https the cookie is
`__Host-balance_session` instead, host-only, with `Secure` and `Path=/` (SEC-AUTH-3).
"""

from __future__ import annotations

import asyncio

from app.core.database import AsyncSessionLocal
from app.services import auth_service


async def run() -> int:
    async with AsyncSessionLocal() as db:
        user = await auth_service.get_user(db)
        if user is None:
            print("ERROR: no user exists yet; complete the setup first.")
            return 1
        raw_token, session = await auth_service.create_session(
            db, user, ip_address="127.0.0.1", user_agent="issue_dev_session"
        )
        await auth_service.record_audit(
            db,
            username=user.username,
            event="dev_session_issued",
            success=True,
            ip_address="127.0.0.1",
            user_agent="issue_dev_session",
        )
        await db.commit()
        print("Session created for user:", user.username)
        print("Cookie name: balance_session")
        print("Over https  : __Host-balance_session, host-only, with Secure and Path=/")
        print("Cookie value:", raw_token)
        print("CSRF token   :", session.csrf_token)
        print("Expires      :", session.expires_at, "(absolute, UTC)")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run()))
