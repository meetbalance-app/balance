"""scripts/password_reset_token.py — mint or revoke a one-time password-reset token on the host.

The app knows no email address. On Balance Cloud the billing service does: it runs this inside
the tenant's container (as the user `balance`, with the tenant's SECRET_KEY in the environment) and
mails the reader `https://<tenant>/reset-password#token=<token>`. The token travels in the URL's
fragment, which no proxy or access log sees, and the page posts it in a request body.

Usage (from backend/):
    .venv/bin/python -m scripts.password_reset_token issue --scope password [--ttl-minutes 30]
    .venv/bin/python -m scripts.password_reset_token issue --scope full [--ttl-minutes 30]
    .venv/bin/python -m scripts.password_reset_token revoke

`issue` prints exactly one line of JSON on stdout, `{"token": ..., "expires_at": ..., "scope": ...}`
(`expires_at` ISO 8601 in UTC), and nothing else; the token is never logged or written to stderr.
Only its sha256 is stored, and every older token ends. `--scope password` sets a new password and
still asks the account's second factor; `--scope full` resets 2FA as `scripts.reset_2fa` does (the
setup wizard re-enrols it; where setup asks a setup token, the spent link's own token opens that
wizard for an hour, #2628), so the hosting side issues it only after its own identity proof.
A `password` link lives 24 hours at most, a `full` one an hour.
Exit 3 when no account exists. `revoke` ends every open token and a spent `full` link's setup grant
(#2628), records that in the login audit and prints `{"revoked": <n>}`.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import sys
from datetime import UTC
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.database import AsyncSessionLocal, engine  # noqa: E402 — after the sys.path line
from app.services import auth_service, password_reset_service  # noqa: E402 — after the sys.path line

NO_ACCOUNT = 3


async def _issue(scope: str, ttl_minutes: int) -> dict[str, str] | None:
    async with AsyncSessionLocal() as db:
        minted = await password_reset_service.issue(db, scope, ttl_minutes)
        if minted is None:
            return None
        # The login audit holds that a link was minted, and its scope; never the token.
        user = await auth_service.get_user(db)
        await auth_service.record_audit(
            db, username=user.username if user else None, event=f"password_reset_issued_{scope}",
            success=True, ip_address=None, user_agent=None,
        )
        await db.commit()
    token, expires_at = minted
    stamp = expires_at.replace(tzinfo=UTC, microsecond=0).isoformat().replace("+00:00", "Z")
    return {"token": token, "expires_at": stamp, "scope": scope}


async def _revoke() -> int:
    async with AsyncSessionLocal() as db:
        ended = await password_reset_service.end_all(db)
        await password_reset_service.end_setup_grant(db)  # a spent `full` link opens setup no more
        # The login audit holds that the links were ended; how many goes to stdout only, never a token.
        user = await auth_service.get_user(db)
        await auth_service.record_audit(
            db, username=user.username if user else None, event="password_reset_revoked",
            success=True, ip_address=None, user_agent=None,
        )
        await db.commit()
    return ended


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Mint or revoke a one-time password-reset token.")
    commands = parser.add_subparsers(dest="command", required=True)
    issue = commands.add_parser("issue", help="Mint a token; one line of JSON on stdout.")
    issue.add_argument("--scope", choices=password_reset_service.SCOPES, required=True)
    issue.add_argument(
        "--ttl-minutes", type=int, default=password_reset_service.DEFAULT_TTL_MINUTES,
        help="Minutes the token lives: 1 to "
        + ", ".join(f"{m} ({s})" for s, m in password_reset_service.MAX_TTL_MINUTES.items())
        + ".",
    )
    commands.add_parser("revoke", help="End every open token.")
    args = parser.parse_args(argv)
    if args.command == "issue":
        longest = password_reset_service.MAX_TTL_MINUTES[args.scope]
        if not 1 <= args.ttl_minutes <= longest:
            parser.error(f"--ttl-minutes for a {args.scope} link must be 1 to {longest}")

    out = sys.stdout
    try:
        # Whatever else speaks while the database works goes to stderr: stdout is the one line.
        with contextlib.redirect_stdout(sys.stderr):
            if args.command == "revoke":
                answer: dict[str, object] = {"revoked": asyncio.run(_revoke())}
            else:
                minted = asyncio.run(_issue(args.scope, args.ttl_minutes))
                if minted is None:
                    print("No account exists yet: nothing to reset.", file=sys.stderr)
                    return NO_ACCOUNT
                answer = dict(minted)
    finally:
        asyncio.run(engine.dispose())
    out.write(json.dumps(answer) + "\n")
    out.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
