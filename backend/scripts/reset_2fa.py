from __future__ import annotations

"""scripts/reset_2fa.py — clear the operator's TOTP 2FA so they can re-enroll.

Balance's 2FA is mandatory by design and has no in-app "disable" path, so a locked-out
self-hoster (lost authenticator + recovery codes, or a rotated/mismatched SECRET_KEY that made
the stored TOTP secret undecryptable) otherwise has to hand-edit the auth tables. This host-only
tool encodes the *safe* reset: it drops the account back to the first-run setup wizard with the
password intact — never a partial edit that self-locks (clearing ``totp_secret`` alone leaves
``totp_enabled`` true, which blocks login before the recovery-code branch is even reached).

It grants no new power — anyone who can run it already has a shell on the box — it just replaces
error-prone raw SQL. Not exposed via the API.

Usage (run from backend/, e.g. ``cd /opt/balance/backend``):
    uv run python -m scripts.reset_2fa                  # prompts for confirmation
    uv run python -m scripts.reset_2fa --yes            # no prompt
    uv run python -m scripts.reset_2fa --new-password   # also set a new password, asked twice

After it runs, open the app: it shows the setup wizard — enter your existing password, scan the
new QR, and save the fresh recovery codes. A lock from wrong sign-ins ends with the reset, and so does
the setup a spent full reset link opened (#2628): the wizard asks the setup token again. The wizard asks for the password the account has and
refuses any other (#1614): it used to set whatever password it was handed, which gave the account
to whoever reached the screen before its owner did. Lost the password too? ``--new-password`` sets
one here, on the host, so a lost password still never requires wiping data.
"""

import argparse
import asyncio
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select  # noqa: E402

from app.core import password_policy  # noqa: E402 — after the sys.path line
from app.core.database import AsyncSessionLocal, engine  # noqa: E402
from app.core.security import hash_password  # noqa: E402 — after the sys.path line
from app.models.auth import AuthUser  # noqa: E402
from app.schemas.auth import (  # noqa: E402 — after the sys.path line
    MAX_PASSWORD_LENGTH,
    MIN_PASSWORD_LENGTH,
)
from app.services import password_reset_service  # noqa: E402 — after the sys.path line


async def _reset(new_password: str | None = None) -> int:
    async with AsyncSessionLocal() as db:
        user = (await db.execute(select(AuthUser).limit(1))).scalars().first()
        if user is None:
            print("No user account exists yet — nothing to reset.")
            return 0
        # The app's own rule for a new password (#2103), judged before anything is written.
        refused = None if new_password is None else password_policy.refusal(new_password, user.username)
        if refused is not None:
            print(f"{password_policy.MESSAGES[refused]} Nothing changed.")
            return 1
        if new_password is not None:
            # The wizard takes only the account's own password (#1614); a lost one is set here.
            user.password_hash = hash_password(new_password)
        # The consistent reset, shared with a full-scope reset link: totp_enabled=False re-opens
        # the enrolment, the secret, step and codes go, a lock ends (#1978), and every passkey,
        # session and API key with them, since each signs in on its own (#1584).
        cleared = await password_reset_service.clear_two_factor(db, user)
        # A spent `full` link's grant ends too (#2628): the wizard this reset opens asks the setup
        # token, not a link spent before it. Not in `clear_two_factor`: a full link's own reset runs
        # that right after it is spent, and its grant must stand.
        await password_reset_service.end_setup_grant(db)
        await db.commit()
        username = user.username
        n_passkeys, n_sessions, n_keys = cleared.passkeys, cleared.sessions, cleared.api_keys
    print(
        f"✓ Two-factor authentication reset for '{username}' — {n_passkeys} passkey(s), "
        f"{n_sessions} active session(s) and {n_keys} API key(s) revoked. The password is "
        f"{'set to the one you just typed' if new_password is not None else 'left as-is'}.\n"
        "  Open the app: it will show the setup wizard (where the installation asks a setup token,\n"
        "  through its setup link, /#setup=<the token>, or a full reset link from\n"
        "  scripts.password_reset_token, whose page opens it) — enter the account's password (it takes\n"
        "  no other; lost it? run this again with --new-password), scan the new QR, and save the\n"
        "  fresh recovery codes."
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Reset the operator's TOTP 2FA (drops to the setup wizard, which asks for the "
            "existing password; --new-password sets a new one here)."
        )
    )
    parser.add_argument("--yes", action="store_true", help="Skip the confirmation prompt.")
    parser.add_argument(
        "--new-password",
        action="store_true",
        help="Also set a new password, asked for twice (never passed as an argument).",
    )
    args = parser.parse_args(argv)

    if not args.yes:
        print(
            "This clears the stored TOTP secret and recovery codes and returns the account to the\n"
            "2FA setup wizard, which asks for the account's password (untouched unless you pass\n"
            "--new-password). Anyone with the device's authenticator loses it."
        )
        if input("Reset 2FA now? [y/N] ").strip().lower() not in {"y", "yes"}:
            print("Aborted; nothing changed.")
            return 0

    new_password: str | None = None
    if args.new_password:
        new_password = getpass.getpass("New password: ")
        # The cap too (#2103): no sign-in form takes a longer password.
        if not MIN_PASSWORD_LENGTH <= len(new_password) <= MAX_PASSWORD_LENGTH:
            print(
                f"A password needs {MIN_PASSWORD_LENGTH} to {MAX_PASSWORD_LENGTH} characters; "
                "nothing changed."
            )
            return 1
        if getpass.getpass("New password again: ") != new_password:
            print("The two passwords differ; nothing changed.")
            return 1

    try:
        return asyncio.run(_reset(new_password))
    finally:
        asyncio.run(engine.dispose())


if __name__ == "__main__":
    raise SystemExit(main())
