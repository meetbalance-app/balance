#!/usr/bin/env python3
"""A pretend Enable Banking for the browser suite (#1949): loopback only, fixed answers.

`frontend/e2e/enable-banking-roundtrip.spec.ts` links a bank end to end — the bank list, the
consent at the bank, the callback, the stored session and the first sync — against this server
instead of the real API. The backend's client is not touched: only `ENABLE_BANKING_BASE_URL` points
here, and every call still carries the RS256 token the client signs with the key in
`ENABLE_BANKING_CERT_PATH`. This server checks that token against the same key, as the real API
checks it against the certificate registered under the app-id, and answers 401 "Wrong signature"
when it does not hold.

WHAT IT ANSWERS, in the shapes docs/enable-banking-api.md gives: GET /aspsps, POST /auth,
POST /sessions, GET and DELETE /sessions/{id}, and GET /accounts/{uid}/details, /balances and
/transactions (two pages, joined by a continuation key). For the browser it serves the bank's
consent page, GET /consent/{authorization id}, whose button sends the browser to the redirect
address the backend gave with a one-time `code` and the `state` it was given.

NOTHING LEAVES THE BOX. It listens on 127.0.0.1 only, and it refuses a redirect address that is not
on this machine, so the one place it sends a browser is the stack under test.

EVERY SESSION GETS AN ACCOUNT OF ITS OWN, a new IBAN and a new name: deleting a synced account only
hides it, and a sync never brings a hidden account back, so a retried spec that linked the same
account again would sync into a row nobody sees.

It needs PyJWT and cryptography, which the backend carries, so it runs on the backend's interpreter:

    cd backend && uv run --frozen python ../scripts/e2e_mock_bank.py --port N --key PEM --app-id ID

`scripts/e2e_local.sh` starts it on a free port beside the throwaway stack; CI's e2e job on :8099
(plus ten per slot on the self-hosted runner).
"""

from __future__ import annotations

import argparse
import contextlib
import functools
import html
import json
import secrets
import sys
import threading
import uuid
from datetime import UTC, date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import jwt
from cryptography.hazmat.primitives.serialization import load_pem_private_key

BANK = "Balance Mock Bank"
BIC = "MOCKNL2A"
# What a consent may last at this bank: 180 days, in seconds, as `maximum_consent_validity` states it.
CONSENT_SECONDS = 180 * 86400
# The figure every account's /balances answers, closing booked: what the spec reads on the card.
BALANCE = "1234.56"
# The account's bookings, by days before today: one in, two out. Two pages, so the continuation
# key is followed as the sync follows it at a real bank.
BOOKINGS = (
    {"days_ago": 8, "amount": "2500.00", "indicator": "CRDT", "party": "Meadow Payroll", "text": "Salary"},
    {"days_ago": 5, "amount": "52.40", "indicator": "DBIT", "party": "Harbour Grocer", "text": "Groceries"},
    {"days_ago": 3, "amount": "19.99", "indicator": "DBIT", "party": "Lantern Streaming", "text": "Monthly plan"},
)
PAGE_SIZE = 2
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}


def iban(number: int) -> str:
    """A Dutch IBAN with a valid check, on the bank code MOCK: `NLkk MOCK 0000000000`."""
    bban = f"MOCK{number:010d}"
    digits = "".join(str(int(ch, 36)) for ch in f"{bban}NL00")
    return f"NL{98 - int(digits) % 97:02d}{bban}"


def error(status: int, code: str, message: str) -> tuple[int, dict[str, Any]]:
    """The error object the API answers with on every endpoint."""
    return status, {"code": status, "error": code, "message": message}


class Bank:
    """What this bank holds: the authorisations started, the codes issued, the sessions made."""

    def __init__(self, key_path: Path, app_id: str) -> None:
        self.key_path = key_path
        self.app_id = app_id
        self.lock = threading.Lock()
        self.authorisations: dict[str, dict[str, Any]] = {}
        self.codes: dict[str, str] = {}
        self.sessions: dict[str, dict[str, Any]] = {}
        self.accounts: dict[str, dict[str, Any]] = {}
        # A start of its own per process, so a mock started again beside the same database does not
        # hand out an IBAN an earlier one already did.
        self.next_number = secrets.randbelow(10**8) * 100

    def signature_holds(self, authorization: str | None) -> bool:
        """Whether the bearer token is the client's: RS256 under this key, with the documented claims."""
        if not authorization or not authorization.startswith("Bearer "):
            return False
        token = authorization.removeprefix("Bearer ")
        try:
            if jwt.get_unverified_header(token).get("kid") != self.app_id:
                return False
            jwt.decode(
                token,
                _public_key(self.key_path.read_bytes()),
                algorithms=["RS256"],
                audience="api.enablebanking.com",
                issuer="enablebanking.com",
                leeway=30,
            )
        except (jwt.PyJWTError, OSError, ValueError):
            return False
        return True

    def start_auth(self, body: dict[str, Any], origin: str) -> tuple[int, dict[str, Any]]:
        aspsp = body.get("aspsp") or {}
        redirect_url = str(body.get("redirect_url") or "")
        if aspsp.get("name") != BANK:
            return error(404, "ASPSP_NOT_FOUND", f"No bank named {aspsp.get('name')!r}.")
        if urlsplit(redirect_url).hostname not in LOOPBACK_HOSTS:
            return error(400, "REDIRECT_URI_NOT_ALLOWED", "The mock bank only redirects to this machine.")
        authorisation_id = str(uuid.uuid4())
        with self.lock:
            self.authorisations[authorisation_id] = {
                "state": str(body.get("state") or ""),
                "redirect_url": redirect_url,
                "aspsp": {"name": BANK, "country": aspsp.get("country") or "NL"},
                "psu_type": body.get("psu_type") or "personal",
                "valid_until": (body.get("access") or {}).get("valid_until"),
            }
        return 200, {
            "url": f"{origin}/consent/{authorisation_id}",
            "authorization_id": authorisation_id,
            "psu_id_hash": secrets.token_hex(8),
        }

    def approve(self, authorisation_id: str) -> str | None:
        """The redirect address with a fresh one-time code, or None for an unknown authorisation."""
        with self.lock:
            started = self.authorisations.get(authorisation_id)
            if started is None:
                return None
            code = secrets.token_urlsafe(16)
            self.codes[code] = authorisation_id
        separator = "&" if "?" in started["redirect_url"] else "?"
        return started["redirect_url"] + separator + urlencode({"code": code, "state": started["state"]})

    def create_session(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        with self.lock:
            authorisation_id = self.codes.pop(str(body.get("code") or ""), None)
            started = self.authorisations.pop(authorisation_id, None) if authorisation_id else None
            if started is None:
                return error(400, "WRONG_AUTHORIZATION_CODE", "Unknown or already used code.")
            self.next_number += 1
            number = self.next_number
            uid = str(uuid.uuid4())
            account = {
                "uid": uid,
                "account_id": {"iban": iban(number)},
                "all_account_ids": [],
                "account_servicer": {"bic_fi": BIC, "name": BANK},
                "name": f"Everyday account {number % 1000:03d}",
                "details": "Current account",
                "usage": "PRIV",
                "cash_account_type": "CACC",
                "product": "Current account",
                "currency": "EUR",
                "identification_hash": secrets.token_hex(16),
            }
            account["identification_hashes"] = [account["identification_hash"]]
            session_id = str(uuid.uuid4())
            now = datetime.now(UTC).isoformat()
            valid_until = started["valid_until"] or (
                datetime.now(UTC) + timedelta(seconds=CONSENT_SECONDS)
            ).isoformat()
            self.accounts[uid] = {**account, "session_id": session_id}
            self.sessions[session_id] = {
                "uids": [uid],
                "aspsp": started["aspsp"],
                "psu_type": started["psu_type"],
                "access": {"valid_until": valid_until},
                "created": now,
                "closed": None,
            }
        return 200, {
            "session_id": session_id,
            "accounts": [account],
            "aspsp": started["aspsp"],
            "psu_type": started["psu_type"],
            "access": {"valid_until": valid_until},
        }

    def session(self, session_id: str) -> tuple[int, dict[str, Any]]:
        with self.lock:
            held = self.sessions.get(session_id)
            if held is None:
                return error(404, "SESSION_NOT_FOUND", "Unknown session.")
            return 200, {
                "status": "CLOSED" if held["closed"] else "AUTHORIZED",
                "accounts": list(held["uids"]),
                "accounts_data": [
                    {"uid": uid, "identification_hash": self.accounts[uid]["identification_hash"]}
                    for uid in held["uids"]
                ],
                "aspsp": held["aspsp"],
                "psu_type": held["psu_type"],
                "access": held["access"],
                "created": held["created"],
                "authorized": held["created"],
                "closed": held["closed"],
            }

    def close_session(self, session_id: str) -> tuple[int, dict[str, Any]]:
        with self.lock:
            held = self.sessions.get(session_id)
            if held is None:
                return error(404, "SESSION_NOT_FOUND", "Unknown session.")
            held["closed"] = held["closed"] or datetime.now(UTC).isoformat()
        return 200, {"message": "OK"}

    def account(self, uid: str) -> tuple[dict[str, Any] | None, tuple[int, dict[str, Any]] | None]:
        """The account, or the refusal the API gives: unknown, or its session closed."""
        with self.lock:
            held = self.accounts.get(uid)
            if held is None:
                return None, error(404, "ACCOUNT_NOT_FOUND", "Unknown account.")
            if self.sessions[held["session_id"]]["closed"]:
                return None, error(401, "CLOSED_SESSION", "The session of this account is closed.")
            return held, None

    def transactions(self, uid: str, query: dict[str, list[str]]) -> tuple[int, dict[str, Any]]:
        today = datetime.now(UTC).date()
        try:
            date_from = date.fromisoformat(query.get("date_from", [""])[0])
        except ValueError:
            date_from = date.min
        rows = []
        for index, booking in enumerate(BOOKINGS):
            day = (today - timedelta(days=booking["days_ago"])).isoformat()
            if day < date_from.isoformat():
                continue
            party = {"name": booking["party"]}
            rows.append(
                {
                    "entry_reference": f"{uid[:8]}-{index + 1}",
                    "transaction_amount": {"currency": "EUR", "amount": booking["amount"]},
                    "credit_debit_indicator": booking["indicator"],
                    "status": "BOOK",
                    "booking_date": day,
                    "value_date": day,
                    "transaction_date": day,
                    "creditor": party if booking["indicator"] == "DBIT" else None,
                    "debtor": party if booking["indicator"] == "CRDT" else None,
                    "remittance_information": [booking["text"]],
                }
            )
        start = int(query.get("continuation_key", ["0"])[0] or 0)
        following = start + PAGE_SIZE
        return 200, {
            "transactions": rows[start:following],
            "continuation_key": str(following) if following < len(rows) else None,
        }


@functools.lru_cache(maxsize=1)
def _public_key(private_pem: bytes) -> Any:
    return load_pem_private_key(private_pem, password=None).public_key()


class Handler(BaseHTTPRequestHandler):
    bank: Bank

    def log_message(self, format: str, *args: Any) -> None:
        sys.stderr.write(f"[mock-bank] {format % args}\n")

    def _send(self, status: int, body: dict[str, Any] | str, content_type: str = "application/json") -> None:
        payload = (json.dumps(body) if isinstance(body, dict) else body).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        try:
            parsed = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return {}
        return parsed if isinstance(parsed, dict) else {}

    def _signed(self) -> bool:
        if self.bank.signature_holds(self.headers.get("Authorization")):
            return True
        self._send(401, {"code": 401, "message": "Wrong signature"})
        return False

    def do_GET(self) -> None:
        parts = urlsplit(self.path)
        segments = [s for s in parts.path.split("/") if s]
        query = parse_qs(parts.query)
        if segments == ["health"]:
            self._send(200, {"status": "ok"})
            return
        if len(segments) == 2 and segments[0] == "consent":
            self._consent_page(segments[1])
            return
        if len(segments) == 3 and segments[0] == "consent" and segments[2] == "approve":
            location = self.bank.approve(segments[1])
            if location is None:
                self._send(404, "Unknown authorisation.", "text/plain; charset=utf-8")
                return
            self.send_response(302)
            self.send_header("Location", location)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if not self._signed():
            return
        if segments == ["aspsps"]:
            country = query.get("country", ["NL"])[0]
            self._send(200, {"aspsps": [{
                "name": BANK,
                "country": country,
                "bic": BIC,
                "psu_types": ["personal", "business"],
                "maximum_consent_validity": CONSENT_SECONDS,
                "beta": False,
            }]})
        elif len(segments) == 2 and segments[0] == "sessions":
            self._send(*self.bank.session(segments[1]))
        elif len(segments) == 3 and segments[0] == "accounts":
            held, refused = self.bank.account(segments[1])
            if refused is not None:
                self._send(*refused)
            elif segments[2] == "details":
                self._send(200, {k: v for k, v in (held or {}).items() if k != "session_id"})
            elif segments[2] == "balances":
                self._send(200, {"balances": [{
                    "name": "Booked balance",
                    "balance_amount": {"currency": "EUR", "amount": BALANCE},
                    "balance_type": "CLBD",
                    "reference_date": datetime.now(UTC).date().isoformat(),
                }]})
            elif segments[2] == "transactions":
                self._send(*self.bank.transactions(segments[1], query))
            else:
                self._send(*error(404, "NOT_FOUND", "No such endpoint."))
        else:
            self._send(*error(404, "NOT_FOUND", "No such endpoint."))

    def do_POST(self) -> None:
        segments = [s for s in urlsplit(self.path).path.split("/") if s]
        body = self._body()
        if not self._signed():
            return
        if segments == ["auth"]:
            self._send(*self.bank.start_auth(body, f"http://{self.headers.get('Host')}"))
        elif segments == ["sessions"]:
            self._send(*self.bank.create_session(body))
        else:
            self._send(*error(404, "NOT_FOUND", "No such endpoint."))

    def do_DELETE(self) -> None:
        segments = [s for s in urlsplit(self.path).path.split("/") if s]
        if not self._signed():
            return
        if len(segments) == 2 and segments[0] == "sessions":
            self._send(*self.bank.close_session(segments[1]))
        else:
            self._send(*error(404, "NOT_FOUND", "No such endpoint."))

    def _consent_page(self, authorisation_id: str) -> None:
        with self.bank.lock:
            started = self.bank.authorisations.get(authorisation_id)
        if started is None:
            self._send(404, "Unknown authorisation.", "text/plain; charset=utf-8")
            return
        page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{html.escape(BANK)} — consent</title></head>
<body>
<h1>{html.escape(BANK)}</h1>
<p>Balance asks to read your accounts until {html.escape(str(started["valid_until"]))}.</p>
<form method="get" action="/consent/{html.escape(authorisation_id)}/approve">
<button type="submit">Allow access</button>
</form>
</body></html>"""
        self._send(200, page, "text/html; charset=utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--key", type=Path, required=True, help="the PEM the backend signs with")
    parser.add_argument("--app-id", required=True, help="the kid every token must carry")
    args = parser.parse_args()
    Handler.bank = Bank(args.key, args.app_id)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    sys.stderr.write(f"[mock-bank] listening on 127.0.0.1:{args.port}\n")
    with contextlib.suppress(KeyboardInterrupt):
        server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
