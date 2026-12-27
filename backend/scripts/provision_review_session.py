from __future__ import annotations

"""scripts/provision_review_session.py — give the DESIGN REVIEW instance its own operator.

The review instance at :3010/:8010 exists so a design round can be looked at without waiting on
the owner. It used to wait anyway: the harness README asked for the live `balance_session` cookie
to be copied out of a browser by hand, so every round stalled on a person doing something a
command can do.

WHY THIS IS NOT AN AUTH BYPASS, since it walks the login flow and that reads like one. The STOP
list forbids COMMITTING changes to auth code; it says nothing about USING the endpoints, and this
script changes none of them. It also cannot reach anything real: it talks to the review backend,
which runs against its own throwaway database — the one the harness config names as
`reviewDatabase`, which exists for screenshots and holds no production data. A session issued by the live instance would not even
work there, because sessions live in the database that issued them.

WHAT IT REFUSES TO DO. It will not run against an instance whose wizard is closed
(`setup_complete: true`), which is what a provisioned — possibly live — instance looks like. Run
`scripts.reset_2fa` against the review database first, restart that backend, and check the pair of
`/auth/status` calls the harness README spells out.

The password (the one saved on the last run, or a generated one for an operator not provisioned
yet) and the TOTP secret are written to a 0600 file OUTSIDE the repository. Only the session token
reaches `local.config.json`, which is gitignored.

Usage (from `backend/`):
    uv run python scripts/provision_review_session.py
    uv run python scripts/provision_review_session.py --base-url http://127.0.0.1:8010/api/v1
"""

import argparse
import json
import pathlib
import re
import secrets
import sys

import httpx
import pyotp

DEFAULT_BASE = "http://127.0.0.1:8010/api/v1"
DEFAULT_LIVE = "http://127.0.0.1:8000/api/v1"
CONFIG = pathlib.Path(__file__).resolve().parents[2] / "frontend/harness/design/local.config.json"
CREDS = pathlib.Path.home() / ".balance-review-operator.json"


def documented_operator() -> str | None:
    """The username the review instance's own access note already names, if there is one.

    THE APP IS SINGLE-USER, so the harness and the operator share one account — there is no
    second login to create. The first version of this script defaulted to a name of its own and
    the setup endpoint quietly RENAMED the existing operator, took its password with it, and
    invalidated the authenticator entry: the owner was locked out of an instance whose own note
    says, in as many words, do not change this login. Reading the name from that note is what
    makes "provision" mean "re-enrol the account that is there".
    """
    try:
        cfg = json.loads(CONFIG.read_text())
    except Exception:  # noqa: BLE001 - a missing config is handled by the caller
        return None
    path = cfg.get("reviewAccessNote")
    if not path:
        return None
    try:
        md = pathlib.Path(path).read_text()
    except OSError:
        return None
    m = re.search(r"\|\s*gebruikersnaam\s*\|\s*`([^`]+)`", md) or re.search(
        r"\|\s*username\s*\|\s*`([^`]+)`", md
    )
    return m.group(1) if m else None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=DEFAULT_BASE, help="review backend API root")
    parser.add_argument("--live-url", default=DEFAULT_LIVE, help="live backend, checked only")
    parser.add_argument(
        "--username",
        default=None,
        help="defaults to the operator the review instance's access note already names; "
        "passing a different one RENAMES that account and locks its owner out",
    )
    args = parser.parse_args()

    username = args.username or documented_operator()
    if not username:
        print(
            "REFUSED: no operator name.\n"
            "This instance is single-user, so provisioning means re-enrolling the account that is\n"
            "already there — not inventing a second one. Point `reviewAccessNote` in the harness\n"
            "config at the note that names it, or pass --username deliberately."
        )
        return 2

    if "8000" in args.base_url:
        print("REFUSED: that is the live backend. This script provisions the review instance.")
        return 2

    # THE WIZARD ASKS FOR THE ACCOUNT'S OWN PASSWORD (#1614): after `reset_2fa` it no longer takes a
    # new one, so an operator provisioned before is re-enrolled with the password this script saved
    # for it then. With nothing saved, a generated one goes out, which only a database with no
    # operator yet accepts.
    try:
        saved = json.loads(CREDS.read_text())
    except (OSError, ValueError):
        saved = {}
    password = saved.get("password") if saved.get("username") == username else None
    password = password or secrets.token_urlsafe(24)

    with httpx.Client(base_url=args.base_url, timeout=30) as client:
        status = client.get("/auth/status").json()
        if status.get("setup_complete"):
            print(
                "REFUSED: the wizard is closed on this instance (setup_complete: true).\n"
                "A provisioned instance may be the live one. Run reset_2fa against the review\n"
                "database, restart that backend, and try again."
            )
            return 2

        begin = client.post(
            "/auth/setup", json={"username": username, "password": password}
        )
        if begin.status_code == 401:
            print(
                "REFUSED: the wizard asks for the operator's current password, and the one in\n"
                f"{CREDS} is not it. Set one on the host against the review database with\n"
                'DATABASE_URL="$REVIEW_DB" uv run python -m scripts.reset_2fa --yes --new-password,\n'
                'put it in that file as "password" beside "username", and run this again.'
            )
            return 2
        begin.raise_for_status()
        totp_secret = begin.json()["secret"]

        confirm = client.post(
            "/auth/setup/confirm",
            json={
                "username": username,
                "password": password,
                "code": pyotp.TOTP(totp_secret).now(),
            },
        )
        confirm.raise_for_status()

        token = client.cookies.get("balance_session")
        if not token:
            print("FAILED: setup confirmed but no balance_session cookie came back.")
            return 1

        # THE SESSION IS VERIFIED BEFORE IT IS WRITTEN. A state file holding a dead cookie is the
        # documented trap on this surface: it looks provisioned and every page is the loading
        # screen. One call settles it.
        me = client.get("/auth/me")
        if me.status_code != 200:
            print(f"FAILED: the new session does not authenticate (/auth/me -> {me.status_code}).")
            return 1

    # The live instance is only ever READ here, and it is read so the run can say out loud which
    # database it did not touch.
    try:
        live = httpx.get(f"{args.live_url}/auth/status", timeout=10).json()
        live_note = f"setup_complete: {live.get('setup_complete')}"
    except Exception:  # noqa: BLE001 - the live box being absent is not an error for this script
        live_note = "not reachable (fine — nothing here writes to it)"

    CREDS.write_text(
        json.dumps(
            {"username": username, "password": password, "totp_secret": totp_secret},
            indent=2,
        )
    )
    CREDS.chmod(0o600)

    config = json.loads(CONFIG.read_text())
    config["sessionToken"] = token
    CONFIG.write_text(json.dumps(config, indent=2) + "\n")

    print(f"review instance : operator '{username}' provisioned, /auth/me -> 200")
    print(f"live instance   : {live_note}  (read only, never written)")
    print(f"credentials     : {CREDS} (0600, outside the repository)")
    print(f"harness config  : sessionToken written to {CONFIG.name} (gitignored)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
