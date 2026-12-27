"""Every Enable Banking failure through the whole sync: the real client behind a fake wire (#1698).

`test_enable_banking.py` holds the client on its own, and `tests/sync_harness.py` holds the sync with
a double at method level; the two never met. Here the sync runs the REAL `EnableBankingClient`, its
JWT, retries and pagination included, and only the wire is the test's own: an `httpx.MockTransport`
that answers as the bank does and fails, as the table below says, on one call of one account. The
waits the client asks for are recorded and not waited.

Each case runs three syncs through the button's task (`POST /sync/trigger`, which runs `_run_sync`):
a healthy one, the one that fails, and a healthy one again. Per case:

1. the rows and balances the failing sync found stay, unless its answer brought new data;
2. `GET /sync/status` names the account and a reason, with no amount or IBAN anywhere in its text;
3. no exception leaves the task, and the slot is free after it (the next trigger is a 202, not a 409);
4. the healthy sync after it ends in the ledger of a sync that never failed.

WHERE REQUIREMENT 2 APPLIES. A failure that cost the account what it asked for, its balance or its
transactions, must be named, and the other account must still have been asked. A failed session or
details refresh the sync can do without (it keeps the stored consent date and the stored IBAN) is
held the stronger way: the failing sync itself ends in the ledger of a healthy one. Nine cases were
strict xfails here until #1776: a 200 that is not JSON on the session, details or balances call, a
transactions answer without its list, and an amount that is null, on a row or on the balance.
"""

from __future__ import annotations

import copy
import json
import os
import re
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

import httpx
import jwt
import pytest
import time_machine
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import sync as sync_endpoint
from app.core.config import get_settings
from app.core.timezone import local_tz, today_local
from app.services import enable_banking, sync_service
from tests.conftest import _reset_database
from tests.sync_harness import assert_same_ledger, ledger, wire_balance

pytestmark = pytest.mark.asyncio

SESSION_ID = "session-1698"
A_UID, B_UID = "acc-checking", "acc-savings"
A_IBAN, B_IBAN = "NL01BANK0000000001", "NL01BANK0000000003"
SHOP_IBAN, LANDLORD_IBAN, EMPLOYER_IBAN = "NL44RABO0123456789", "NL55ABNA0987654321", "NL66INGB0555555555"
BALANCES = {A_UID: "1234.56", B_UID: "5210.77"}
STORED_UNTIL, REFRESHED_UNTIL = "2099-06-30T00:00:00Z", "2099-11-15T00:00:00Z"


#: The whole module runs on one day at noon (#2134): a run that crossed midnight in the installation's
#: time zone stamped the second sync's balance with the next day, and every `details-*` case failed.
_NOON = datetime.combine(today_local(), time(12, 0), tzinfo=local_tz())


@pytest.fixture(autouse=True)
def _one_day() -> Iterator[None]:
    with time_machine.travel(_NOON, tick=True):
        yield

def _day(days_ago: int) -> str:
    return (today_local() - timedelta(days=days_ago)).isoformat()


def _row(ref: str, amount: str, days_ago: int, name: str, iban: str | None, *, credit: bool = False,
         status: str = "BOOK") -> dict:
    """One transaction as Enable Banking sends it."""
    party, party_account = ("debtor", "debtor_account") if credit else ("creditor", "creditor_account")
    row: dict = {
        "entry_reference": ref,
        "status": status,
        "booking_date": _day(days_ago),
        "value_date": _day(days_ago),
        "transaction_amount": {"amount": amount, "currency": "EUR"},
        "credit_debit_indicator": "CRDT" if credit else "DBIT",
        party: {"name": name},
        "remittance_information": [name],
    }
    if iban:
        row[party_account] = {"iban": iban}
    return row


def _pages(uid: str, changed: str | None) -> list[list[dict]]:
    """The bank's pages for one account: three for the checking account, one for the savings.

    `changed` is how the answer differs from the first one the bank gave: the hold booked under a
    new id, the grocery amount corrected, or its booking date moved."""
    if uid == B_UID:
        return [[
            _row("b-transfer", "257.13", 6, "Betaalrekening", A_IBAN, credit=True),
            _row("b-interest", "1.07", 9, "Rente", None, credit=True),
        ]]
    groceries = _row(
        "a-groceries", "13.34" if changed == "amount" else "12.34", 2 if changed == "date" else 3,
        "Albert Heijn", SHOP_IBAN,
    )
    hotel = (
        _row("a-hotel-booked", "86.20", 0, "Hotel Krasnapolsky", None)
        if changed == "booked"
        else _row("a-hotel-hold", "86.20", 1, "Hotel Krasnapolsky", None, status="PDNG")
    )
    return [
        [groceries, hotel],
        [
            _row("a-transfer", "257.13", 6, "Spaarrekening", B_IBAN),
            _row("a-rent", "975.40", 8, "Woonstichting", LANDLORD_IBAN),
        ],
        [_row("a-salary", "3141.59", 10, "Werkgever BV", EMPLOYER_IBAN, credit=True)],
    ]


#: Every IBAN and amount the bank sends: none may appear in the status's text.
SECRETS = [A_IBAN, B_IBAN, SHOP_IBAN, LANDLORD_IBAN, EMPLOYER_IBAN, *BALANCES.values()] + [
    text
    for value in ("12.34", "13.34", "86.20", "257.13", "975.40", "3141.59", *BALANCES.values())
    for text in (value, repr(float(value)))
]


def _session(*, opaque: bool) -> dict:
    """The stored consent. `opaque`: the checking account's entry carries no IBAN, so every sync
    asks `/accounts/{uid}/details` for it: the only way the details call is made."""
    checking: dict = {"uid": A_UID, "id": A_UID, "name": "Betaalrekening", "currency": "EUR",
                      "cash_account_type": "CACC"}
    if not opaque:
        checking["account_id"] = {"iban": A_IBAN}
    savings = {"uid": B_UID, "id": B_UID, "name": "Spaarrekening", "currency": "EUR",
               "cash_account_type": "SVGS", "account_id": {"iban": B_IBAN}}
    return {"session_id": SESSION_ID, "aspsp": {"name": "Testbank", "country": "NL"},
            "access": {"valid_until": STORED_UNTIL}, "accounts": [checking, savings]}


# ── the table ────────────────────────────────────────────────────────────────────────────────────

REFUSALS = ["401", "403", "410", "expired-session", "429-to-the-end", "500", "502", "503",
            "connect-timeout", "read-timeout", "empty-body", "html-body"]
#: Retried until the attempts run out; every other fault is answered once and not asked again.
RETRIED_TO_THE_END = {"429-to-the-end", "500", "502", "503", "connect-timeout", "read-timeout",
                      "error-on-page-2-of-3"}


@dataclass(frozen=True)
class Case:
    call: str  # session | details | balances | transactions | change
    fault: str

    @property
    def id(self) -> str:
        return f"{self.call}-{self.fault}"

    @property
    def expect(self) -> str:
        """What the failing sync must end in (see the module docstring)."""
        if self.call == "change":
            return "changed"
        if self.fault in {"429-then-200", "amount-as-number"}:
            return "healthy"
        if self.call in {"session", "details"}:
            return "carried"
        return "named"


CASES: list[Case] = []
for _call in ("session", "details", "balances", "transactions"):
    CASES += [Case(_call, fault) for fault in REFUSALS]
    if _call != "session":
        CASES.append(Case(_call, "404"))
    CASES.append(Case(_call, "429-then-200"))
CASES += [Case("balances", "amount-as-number"), Case("balances", "amount-null")]
CASES += [Case("transactions", fault) for fault in ("no-transactions-key", "amount-as-number", "amount-null",
                                                     "error-on-page-2-of-3")]
CASES += [Case("change", kind) for kind in ("booked", "amount", "date")]


# ── the bank on the wire ─────────────────────────────────────────────────────────────────────────


def _json(status: int, body: Any, headers: dict[str, str] | None = None) -> httpx.Response:
    return httpx.Response(status, json=body, headers=headers)


def _reshape_amounts(body: dict, to: Callable[[str], Any]) -> dict:
    body = copy.deepcopy(body)
    for row in body.get("transactions", []):
        row["transaction_amount"]["amount"] = to(row["transaction_amount"]["amount"])
    for balance in body.get("balances", []):
        balance["balance_amount"]["amount"] = to(balance["balance_amount"]["amount"])
    return body


class Bank:
    """Enable Banking as the wire sees it: healthy, except the one call the case names.

    `final` keeps the last answer every call got (a status, or the exception's name), so a case can
    say that a call was retried until it was answered; `problems` collects what the test cannot
    assert from inside a transport: a request to another host, or one without a signed JWT."""

    def __init__(self, *, opaque: bool, changed: str | None = None) -> None:
        self.opaque = opaque
        self.changed = changed
        self.case: Case | None = None
        self.attempts: Counter[tuple[str, str | None, int]] = Counter()
        self.final: dict[tuple[str, str | None, int], int | str] = {}
        self.problems: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.host != "api.enablebanking.com":
            self.problems.append(f"a request left for {request.url.host}")
            raise httpx.ConnectError("not the bank", request=request)
        auth = request.headers.get("authorization", "")
        if not auth.startswith("Bearer ") or jwt.get_unverified_header(auth[7:]).get("kid") != get_settings().ENABLE_BANKING_APP_ID:
            self.problems.append(f"{request.url.path} went without the app's JWT")
        parts = request.url.path.strip("/").split("/")
        uid = parts[1] if parts[0] == "accounts" else None
        call = parts[0] if parts[0] == "sessions" else parts[2]
        call = "session" if call == "sessions" else call
        key_param = request.url.params.get("continuation_key")
        page = int(key_param[1:]) - 1 if key_param else 0
        key = (call, uid, page)
        self.attempts[key] += 1
        try:
            response = self._answer(request, call, uid, page, self.attempts[key])
        except httpx.RequestError as exc:
            self.final[key] = type(exc).__name__
            raise
        self.final[key] = response.status_code
        return response

    def _healthy(self, call: str, uid: str | None, page: int) -> httpx.Response:
        if call == "session":
            return _json(200, {"session_id": SESSION_ID, "status": "AUTHORIZED", "accounts": [A_UID, B_UID],
                               "access": {"valid_until": REFRESHED_UNTIL}})
        if call == "details":
            return _json(200, {"account_id": {"iban": A_IBAN}, "name": "Betaalrekening", "currency": "EUR",
                               "cash_account_type": "CACC"})
        if call == "balances":
            return _json(200, {"balances": wire_balance(BALANCES[str(uid)])})
        pages = _pages(str(uid), self.changed)
        body: dict = {"transactions": pages[page]}
        if page + 1 < len(pages):
            body["continuation_key"] = f"p{page + 2}"
        return _json(200, body)

    def _answer(self, request: httpx.Request, call: str, uid: str | None, page: int, attempt: int) -> httpx.Response:
        healthy = self._healthy(call, uid, page)
        case = self.case
        if (
            case is None
            or case.call != call
            or (uid is not None and uid != A_UID)
            or page != (1 if case.fault == "error-on-page-2-of-3" else 0)
        ):
            return healthy
        fault = case.fault
        if fault in {"401", "403", "404", "410", "expired-session"}:
            status, body = {
                "401": (401, {"message": "Wrong signature"}),
                "403": (403, {"code": "ACCESS_DENIED", "message": "The consent does not cover this call"}),
                # The bank's own text quotes the account: the status may not.
                "404": (404, {"code": "NOT_FOUND", "message": f"Account {A_IBAN} not found"}),
                "410": (410, {"message": "Session is gone"}),
                "expired-session": (401, {"code": "EXPIRED_SESSION", "message": "Session expired"}),
            }[fault]
            return _json(status, body)
        if fault == "429-to-the-end" or (fault == "429-then-200" and attempt == 1):
            return _json(429, {"code": "ASPSP_RATE_LIMIT_EXCEEDED"}, {"Retry-After": "2"})
        if fault in {"500", "502", "503"}:
            return _json(int(fault), {"code": "ASPSP_ERROR", "message": "Upstream failure"})
        if fault == "error-on-page-2-of-3":
            return _json(500, {"code": "ASPSP_ERROR", "message": "Upstream failure"})
        if fault == "connect-timeout":
            raise httpx.ConnectTimeout("connect timed out", request=request)
        if fault == "read-timeout":
            raise httpx.ReadTimeout("read timed out", request=request)
        if fault == "empty-body":
            return httpx.Response(200, content=b"")
        if fault == "html-body":
            return httpx.Response(200, content=b"<!DOCTYPE html><html><body>Maintenance</body></html>",
                                  headers={"content-type": "text/html"})
        if fault == "no-transactions-key":
            return _json(200, {"booked": healthy.json()["transactions"]})
        if fault == "amount-as-number":
            return _json(200, _reshape_amounts(healthy.json(), float))
        if fault == "amount-null":
            return _json(200, _reshape_amounts(healthy.json(), lambda _amount: None))
        return healthy


# ── the wire, the waits and the key ──────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def signing_key(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A real RSA key, so the client signs every request as it does against the bank."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    path = tmp_path_factory.mktemp("eb-key") / "private.pem"
    path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                       serialization.NoEncryption()))
    os.chmod(path, 0o600)
    return path


@pytest.fixture
def wire(monkeypatch: pytest.MonkeyPatch, signing_key: Path) -> Iterator[SimpleNamespace]:
    """Every `httpx.AsyncClient` opened during the test talks to `wire.bank`; the client's waits
    are recorded in `wire.waits` and returned at once.

    Every request carries a JWT the client signs itself. Until #1776 `_make_jwt` parsed the PEM on
    every call, 68 ms a request here (measured 29 September 2026), and this fixture cached the
    tokens; the client now parses the key once."""
    holder = SimpleNamespace(bank=None, waits=[])
    transport = httpx.MockTransport(lambda request: holder.bank(request))

    class OnTheWire(httpx.AsyncClient):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            kwargs.setdefault("transport", transport)
            super().__init__(*args, **kwargs)

    async def no_wait(delay: float) -> None:
        holder.waits.append(delay)

    monkeypatch.setattr(httpx, "AsyncClient", OnTheWire)
    monkeypatch.setattr(enable_banking, "asyncio", SimpleNamespace(sleep=no_wait))
    settings = get_settings().model_copy(update={"ENABLE_BANKING_CERT_PATH": signing_key})
    monkeypatch.setattr(enable_banking, "get_settings", lambda: settings)
    yield holder


# ── one sync through the button ──────────────────────────────────────────────────────────────────


async def _sync(client: AsyncClient, bank: Bank) -> dict:
    """One sync as the button runs it: 202, the task to its end, then the status."""
    bank.attempts.clear()
    bank.final.clear()
    sync_endpoint._trigger_history.clear()
    sync_service._last_sync_at = None
    sync_service._expiry_date = None
    stored = _session(opaque=bank.opaque)
    with (
        patch("app.services.sync_service.load_sessions_db",
              AsyncMock(side_effect=lambda *_a, **_k: [copy.deepcopy(stored)])),
        patch("app.services.sync_service.upsert_session_db", AsyncMock(return_value=None)),
    ):
        response = await client.post("/api/v1/sync/trigger")
    # A 409 here is the slot still held by the sync before this one.
    assert response.status_code == 202, response.text
    status = (await client.get("/api/v1/sync/status")).json()
    assert status["is_syncing"] is False, "the slot is still held after the task ended"
    text = json.dumps(status)
    # A figure standing on its own, not the tail of a timestamp: `10:44:13.345` holds "13.34", and
    # once in three mixed runs the status's clock did (29 September 2026).
    leaked = [secret for secret in SECRETS if re.search(rf"(?<![\d.:]){re.escape(secret)}(?!\d)", text)]
    assert not leaked, f"the status carries an amount or IBAN: {leaked}"
    return status


_REFERENCES: dict[tuple[bool, str | None], dict] = {}


async def _reference(client: AsyncClient, db: AsyncSession, wire: SimpleNamespace, *, opaque: bool,
                     changed: str | None) -> dict:
    """The ledger of two syncs that never failed, on a database of its own; one per bank shape."""
    key = (opaque, changed)
    if key not in _REFERENCES:
        wire.bank = Bank(opaque=opaque, changed=changed)
        await _sync(client, wire.bank)
        await _sync(client, wire.bank)
        _REFERENCES[key] = await ledger(db)
        await _reset_database(db)
    return _REFERENCES[key]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.id) for case in CASES])
async def test_a_bank_failure_through_the_whole_sync(
    case: Case, db_session: AsyncSession, client: AsyncClient, own_session: None, wire: SimpleNamespace
) -> None:
    opaque = case.call == "details"
    changed = case.fault if case.call == "change" else None
    healthy = await _reference(client, db_session, wire, opaque=opaque, changed=None)
    reference = await _reference(client, db_session, wire, opaque=opaque, changed=changed)

    bank = wire.bank = Bank(opaque=opaque)
    await _sync(client, bank)
    before = await ledger(db_session)
    assert_same_ledger(before, healthy, "the first healthy sync")

    if case.call == "change":
        bank.changed = case.fault
    else:
        bank.case = case
    status = await _sync(client, bank)
    after = await ledger(db_session)
    bank.case = None

    if case.expect == "named":
        assert_same_ledger(after, before, "the failing sync")
        assert list(status["account_errors"]) == [A_UID], status["account_errors"]
        assert status["account_errors"][A_UID].strip(), "the account is named without a reason"
        assert bank.final.get(("transactions", B_UID, 0)) == 200, "the other account was not asked"
    elif case.expect == "carried":
        assert_same_ledger(after, healthy, "the failing sync")
        assert status["last_error"] is None, status["last_error"]
        assert status["accounts_synced"] == 2, status
    else:
        assert_same_ledger(after, reference, "the failing sync")
        assert status["account_errors"] == {} and status["last_error"] is None, status
        unanswered = {key: last for key, last in bank.final.items() if last != 200}
        assert not unanswered, f"calls that ended unanswered: {unanswered}"

    if case.call != "change":
        failing = (case.call, None if case.call == "session" else A_UID,
                   1 if case.fault == "error-on-page-2-of-3" else 0)
        if case.fault in RETRIED_TO_THE_END:
            asked = enable_banking._MAX_RETRIES + 1
        elif case.fault == "429-then-200":
            asked = 2
        else:
            asked = 1  # a refusal, or an answer, is not asked again
        assert bank.attempts[failing] == asked, f"{failing} asked {bank.attempts[failing]} times"
        if case.fault.startswith("429"):
            assert 2.0 in wire.waits, f"the bank's Retry-After was not what the client waited: {wire.waits}"

    status = await _sync(client, bank)
    assert status["account_errors"] == {} and status["last_error"] is None, status
    assert_same_ledger(await ledger(db_session), reference, "the healthy sync after it")
    assert not wire.bank.problems, wire.bank.problems
