"""A security event writes one line of its own to the backend's log (#2029, ASVS V16.3.1/V16.3.3).

A locked account, a sign-in refused by the brake (429), a sign-out, signing out everywhere and a
refused step-up were rows in the login audit at most, never a line in the log. Each now writes
exactly one line on the `app.security` logger: its kind, the client's address and, where the
request knows it, the username. The logger has no handler of its own, so the line reaches the log
through the root handlers and their redaction filter, and what it names survives that filter. No
line carries the password, a code, a recovery code, the session token, the CSRF token or the
login challenge that the request held.
"""
from __future__ import annotations

import json
import logging
import time
from collections import deque
from collections.abc import Iterator

import pyotp
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import SESSION_COOKIE_NAME
from app.api.v1.endpoints import auth as auth_endpoints
from app.core.config import get_settings
from app.core.logging import JsonLogFormatter, SensitiveDataFilter
from app.core.redaction import redact_sensitive_text
from app.models.auth import AuthUser, AuthWebAuthnCredential, LoginAudit
from tests.test_auth_flow import PASSWORD, USERNAME, _complete_setup
from tests.test_devices_and_sessions import PHONE_UA, _second_sign_in

pytestmark = pytest.mark.asyncio

SECURITY_LOGGER = "app.security"
CLIENT = "127.0.0.1"  # the address ASGITransport gives every test request
WRONG_PASSWORD = "wrong-password-7xQ"


@pytest.fixture(autouse=True)
def _reset_login_state() -> None:
    auth_endpoints._login_history.clear()
    auth_endpoints._spent_challenges.clear()
    auth_endpoints._challenge_fail_counts.clear()


class _Collect(logging.Handler):
    def __init__(self, lines: list[str]) -> None:
        super().__init__(logging.DEBUG)
        self.lines = lines

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(record.getMessage())


@pytest.fixture
def security_log() -> Iterator[list[str]]:
    """The lines as the code wrote them: a logger's own handlers run before the root's filter."""
    lines: list[str] = []
    handler = _Collect(lines)
    logger = logging.getLogger(SECURITY_LOGGER)
    level = logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        yield lines
    finally:
        logger.removeHandler(handler)
        logger.setLevel(level)


def _lines(written: list[str], kind: str) -> list[str]:
    """The lines of one kind, each of which the redaction filter leaves as it is."""
    lines = [line for line in written if f"kind={kind} " in f"{line} "]
    for line in lines:
        assert redact_sensitive_text(line) == line, f"the redaction filter changes {line!r}"
    return lines


def _assert_holds_none_of(written: list[str], *secrets: str) -> None:
    assert written, "no security line was written at all"
    for secret in secrets:
        assert secret, "an empty secret is in every line and proves nothing"
        assert not [line for line in written if secret in line], f"a security line holds {secret!r}"


async def _csrf(client: AsyncClient) -> str:
    return str((await client.get("/api/v1/auth/me")).json()["csrf_token"])


def _session_token(client: AsyncClient) -> str:
    return str(client.cookies[SESSION_COOKIE_NAME])


def _a_wrong_code(secret: str) -> str:
    """Six digits no step of the server's window (previous, current, next) accepts."""
    totp, now = pyotp.TOTP(secret), int(time.time())
    window = {totp.at(now + offset) for offset in (-60, -30, 0, 30, 60)}
    return next(code for code in ("000000", "111111", "222222") if code not in window)


async def _wrong_codes_from_elsewhere(client: AsyncClient, secret: str, count: int) -> None:
    """The right password and a wrong code, each pair from an address of its own (the rate)."""
    for n in range(count):
        headers = {"X-Forwarded-For": f"203.0.113.{n + 1}"}
        resp = await client.post(
            "/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD}, headers=headers
        )
        assert resp.status_code == 200, resp.text
        resp = await client.post(
            "/api/v1/auth/login/totp",
            json={"challenge": resp.json()["challenge"], "code": _a_wrong_code(secret)},
            headers=headers,
        )
        assert resp.status_code == 401, resp.text


# ── Account locked ────────────────────────────────────────────────────────────


async def test_the_installation_brake_writes_its_start_and_every_refusal_without_a_name(
    client: AsyncClient, security_log: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """SEC-AUTH-1: no wrong password locks the account; guesses from many networks start the
    installation's brake (one `engaged` line) and each of its 429s writes a `busy` line, none of
    them with the name or a password."""

    async def no_wait(_seconds: float) -> None:
        return None

    monkeypatch.setattr(auth_endpoints, "_wait_before_the_check", no_wait)
    await _complete_setup(client)
    client.cookies.clear()
    statuses = []
    for n in range(3 * get_settings().LOGIN_MAX_FAILED_ATTEMPTS):
        resp = await client.post(
            "/api/v1/auth/login",
            json={"username": USERNAME, "password": WRONG_PASSWORD},
            headers={"X-Forwarded-For": f"198.18.{n}.7"},
        )
        statuses.append(resp.status_code)
    resp = await client.post("/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD})
    assert resp.status_code == 429, resp.text
    assert statuses[: get_settings().LOGIN_MAX_FAILED_ATTEMPTS] == [401] * get_settings().LOGIN_MAX_FAILED_ATTEMPTS
    assert set(statuses) == {401, 429}, statuses

    assert _lines(security_log, "account_locked") == []
    lines = _lines(security_log, "login_global_brake")
    assert len([line for line in lines if "audit=engaged" in line]) == 1, lines
    assert len([line for line in lines if "audit=busy_no_passkey" in line]) == statuses.count(429) + 1
    assert not [line for line in lines if "user=" in line], lines
    _assert_holds_none_of(lines, USERNAME, WRONG_PASSWORD, PASSWORD)


async def test_the_code_that_locks_the_account_writes_one_line(
    client: AsyncClient, security_log: list[str]
) -> None:
    secret, recovery = await _complete_setup(client)
    client.cookies.clear()
    await _wrong_codes_from_elsewhere(client, secret, get_settings().LOGIN_MAX_FAILED_ATTEMPTS - 1)
    resp = await client.post("/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    challenge = resp.json()["challenge"]
    wrong_code = _a_wrong_code(secret)
    resp = await client.post("/api/v1/auth/login/totp", json={"challenge": challenge, "code": wrong_code})
    assert resp.status_code == 401, resp.text

    lines = _lines(security_log, "account_locked")
    assert len(lines) == 1, lines
    assert f"client='{CLIENT}'" in lines[0]
    assert f"user='{USERNAME}'" in lines[0]
    _assert_holds_none_of(security_log, WRONG_PASSWORD, PASSWORD, wrong_code, challenge, *recovery)


# ── The login brake ───────────────────────────────────────────────────────────


async def test_a_sign_in_the_brake_refuses_writes_one_line(
    client: AsyncClient, security_log: list[str]
) -> None:
    for _ in range(auth_endpoints._LOGIN_RATE_LIMIT):
        resp = await client.post("/api/v1/auth/login", json={"username": USERNAME, "password": WRONG_PASSWORD})
        assert resp.status_code == 401, resp.text
    assert _lines(security_log, "login_brake") == []
    resp = await client.post("/api/v1/auth/login", json={"username": USERNAME, "password": WRONG_PASSWORD})
    assert resp.status_code == 429, resp.text

    lines = _lines(security_log, "login_brake")
    assert len(lines) == 1, lines
    assert f"client='{CLIENT}'" in lines[0]
    # No one is signed in: the name in the body is the caller's text, and the line leaves it out.
    assert "user=" not in lines[0], lines[0]
    _assert_holds_none_of(security_log, WRONG_PASSWORD)


async def test_an_address_refused_for_its_wrong_passwords_writes_one_line(
    client: AsyncClient, security_log: list[str]
) -> None:
    """The brake on an address's wrong passwords (#2124) is a login brake too, and says so."""
    await _complete_setup(client)
    client.cookies.clear()
    share = (get_settings().LOGIN_MAX_FAILED_ATTEMPTS + 1) // 2
    for _ in range(share):
        resp = await client.post("/api/v1/auth/login", json={"username": USERNAME, "password": WRONG_PASSWORD})
        assert resp.status_code == 401, resp.text
    assert _lines(security_log, "login_brake") == []
    resp = await client.post("/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD})
    assert resp.status_code == 429, resp.text

    lines = _lines(security_log, "login_brake")
    assert len(lines) == 1, lines
    assert f"client='{CLIENT}'" in lines[0]
    assert "user=" not in lines[0], lines[0]
    _assert_holds_none_of(security_log, WRONG_PASSWORD, PASSWORD)


# ── Signing out ───────────────────────────────────────────────────────────────


async def test_a_sign_out_writes_one_line(client: AsyncClient, security_log: list[str]) -> None:
    await _complete_setup(client)
    token = _session_token(client)
    csrf = await _csrf(client)
    resp = await client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 204, resp.text
    # A cookie that names no live session ends nothing: no second sign-out.
    client.cookies.set(SESSION_COOKIE_NAME, token)
    resp = await client.post("/api/v1/auth/logout")
    assert resp.status_code == 204, resp.text

    lines = _lines(security_log, "sign_out")
    assert len(lines) == 1, lines
    assert f"client='{CLIENT}'" in lines[0]
    assert f"user='{USERNAME}'" in lines[0]
    _assert_holds_none_of(security_log, token, csrf, PASSWORD)


async def test_signing_one_device_out_writes_one_line(
    client: AsyncClient, security_log: list[str]
) -> None:
    _, recovery = await _complete_setup(client)
    phone_token = await _second_sign_in(client, recovery[0], PHONE_UA)
    token = _session_token(client)
    csrf = await _csrf(client)
    rows = (await client.get("/api/v1/auth/sessions")).json()
    phone_id = next(row["id"] for row in rows if not row["current"])
    resp = await client.delete(f"/api/v1/auth/sessions/{phone_id}", headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 204, resp.text
    # Gone is gone: the same id again is the route's 404, which ends nothing.
    resp = await client.delete(f"/api/v1/auth/sessions/{phone_id}", headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 404, resp.text

    lines = _lines(security_log, "sign_out")
    assert len(lines) == 1, lines
    assert f"client='{CLIENT}'" in lines[0]
    assert f"user='{USERNAME}'" in lines[0]
    _assert_holds_none_of(security_log, token, phone_token, csrf, PASSWORD, *recovery)


async def test_signing_out_everywhere_writes_one_line(
    client: AsyncClient, security_log: list[str]
) -> None:
    secret, _ = await _complete_setup(client)
    token = _session_token(client)
    csrf = await _csrf(client)
    code = pyotp.TOTP(secret).now()
    resp = await client.post(
        "/api/v1/auth/logout-all",
        json={"current_password": PASSWORD, "totp_code": code},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 204, resp.text

    lines = _lines(security_log, "sign_out_everywhere")
    assert len(lines) == 1, lines
    assert f"client='{CLIENT}'" in lines[0]
    assert f"user='{USERNAME}'" in lines[0]
    assert _lines(security_log, "step_up_refused") == []
    assert _lines(security_log, "sign_out") == []
    _assert_holds_none_of(security_log, token, csrf, PASSWORD, code)


async def test_signing_out_the_other_devices_writes_one_line(
    client: AsyncClient, security_log: list[str]
) -> None:
    """The offer after a new second factor (#2123): one line of its own kind, this device in."""
    _, recovery = await _complete_setup(client)
    phone_token = await _second_sign_in(client, recovery[0], PHONE_UA)
    token = _session_token(client)
    csrf = await _csrf(client)
    resp = await client.post("/api/v1/auth/logout-others", headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 204, resp.text

    lines = _lines(security_log, "sign_out_others")
    assert len(lines) == 1, lines
    assert f"client='{CLIENT}'" in lines[0]
    assert f"user='{USERNAME}'" in lines[0]
    assert _lines(security_log, "sign_out") == []
    assert _lines(security_log, "sign_out_everywhere") == []
    _assert_holds_none_of(security_log, token, phone_token, csrf, PASSWORD, *recovery)


# ── A refused step-up ─────────────────────────────────────────────────────────


async def _a_passkey(db: AsyncSession) -> int:
    user = (await db.execute(select(AuthUser))).scalar_one()
    row = AuthWebAuthnCredential(user_id=user.id, credential_id="cred_phone", credential_public_key=b"\x01")
    db.add(row)
    await db.commit()
    return row.id


# Every act behind the step-up, with the login-audit row its refusal writes. The restore lives in
# system.py and the new API key in api_keys.py; the rest are auth.py's.
_STEP_UPS = [
    ("POST", "/api/v1/auth/logout-all", "logout_all_refused"),
    ("DELETE", "/api/v1/auth/webauthn/credentials/{passkey}", "passkey_delete_refused"),
    ("DELETE", "/api/v1/auth/webauthn/credentials", "passkeys_delete_all_refused"),
    ("POST", "/api/v1/auth/webauthn/register/options", "passkey_add_refused"),
    ("POST", "/api/v1/auth/recovery-codes/regenerate", "recovery_codes_regenerate_refused"),
    ("POST", "/api/v1/auth/totp/re-enroll/begin", "totp_reenroll_refused"),
    ("POST", "/api/v1/apikeys", "api_key_create_refused"),
    ("POST", "/api/v1/system/restore", "restore_refused"),
]


@pytest.mark.parametrize(("method", "path", "audit"), _STEP_UPS, ids=[s[2] for s in _STEP_UPS])
async def test_a_refused_step_up_writes_one_line(
    client: AsyncClient,
    db_session: AsyncSession,
    security_log: list[str],
    method: str,
    path: str,
    audit: str,
) -> None:
    secret, recovery = await _complete_setup(client)
    token = _session_token(client)
    csrf = await _csrf(client)
    passkey = await _a_passkey(db_session)
    # The current code beside a wrong password: refused, and the code is in the request.
    code = pyotp.TOTP(secret).now()
    body = {"current_password": WRONG_PASSWORD, "totp_code": code}
    headers = {"X-CSRF-Token": csrf}
    if path.endswith("/restore"):
        files = {"file": ("backup.db", b"SQLite format 3\x00", "application/octet-stream")}
        resp = await client.post(path, files=files, data=body, headers=headers)
    else:
        if path.endswith("/apikeys"):
            body["name"] = "refused key"
        resp = await client.request(method, path.format(passkey=passkey), json=body, headers=headers)
    assert resp.status_code in (401, 403), resp.text

    lines = _lines(security_log, "step_up_refused")
    assert len(lines) == 1, lines
    assert f"client='{CLIENT}'" in lines[0]
    assert f"user='{USERNAME}'" in lines[0]
    assert f"audit={audit}" in lines[0]
    _assert_holds_none_of(security_log, WRONG_PASSWORD, PASSWORD, code, token, csrf, *recovery)


# ── Three refusals that wrote only an audit row, or nothing (#2103) ───────────


async def test_a_refused_setup_writes_one_line_per_step(
    client: AsyncClient, security_log: list[str]
) -> None:
    # No account yet: the confirm has no account to name.
    resp = await client.post(
        "/api/v1/auth/setup/confirm", json={"username": "someone-else", "password": WRONG_PASSWORD, "code": "000000"}
    )
    assert resp.status_code == 401, resp.text
    lines = _lines(security_log, "setup_refused")
    assert len(lines) == 1, lines
    assert f"client='{CLIENT}'" in lines[0]
    assert "user=" not in lines[0], lines[0]

    # A first run cut short: the account is there, and both steps ask for its password.
    resp = await client.post("/api/v1/auth/setup", json={"username": USERNAME, "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    resp = await client.post("/api/v1/auth/setup", json={"username": "someone-else", "password": WRONG_PASSWORD})
    assert resp.status_code == 401, resp.text
    resp = await client.post(
        "/api/v1/auth/setup/confirm", json={"username": "someone-else", "password": WRONG_PASSWORD, "code": "000000"}
    )
    assert resp.status_code == 401, resp.text

    lines = _lines(security_log, "setup_refused")[1:]
    assert len(lines) == 2, lines
    for line in lines:
        assert f"client='{CLIENT}'" in line
        # The account's own name, never the one the caller typed.
        assert f"user='{USERNAME}'" in line
    _assert_holds_none_of(security_log, WRONG_PASSWORD, PASSWORD, "someone-else")


async def test_a_refused_new_authenticator_confirm_writes_one_line(
    client: AsyncClient, security_log: list[str]
) -> None:
    secret, recovery = await _complete_setup(client)
    token = _session_token(client)
    headers = {"X-CSRF-Token": await _csrf(client)}
    code = pyotp.TOTP(secret).now()
    resp = await client.post(
        "/api/v1/auth/totp/re-enroll/begin",
        json={"current_password": PASSWORD, "totp_code": code},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    pending, new_secret = resp.json()["token"], resp.json()["secret"]
    token = _session_token(client)  # the begin reissues the session
    wrong_code = _a_wrong_code(new_secret)
    resp = await client.post(
        "/api/v1/auth/totp/re-enroll/confirm", json={"token": pending, "code": wrong_code}, headers=headers
    )
    assert resp.status_code == 401, resp.text

    lines = _lines(security_log, "step_up_refused")
    assert len(lines) == 1, lines
    assert f"client='{CLIENT}'" in lines[0]
    assert f"user='{USERNAME}'" in lines[0]
    assert "audit=totp_reenroll_refused" in lines[0]
    _assert_holds_none_of(
        security_log, PASSWORD, code, wrong_code, pending, new_secret, token, headers["X-CSRF-Token"], *recovery
    )


async def test_a_failed_passkey_unlock_writes_one_line_and_an_audit_row(
    client: AsyncClient, db_session: AsyncSession, security_log: list[str]
) -> None:
    _, recovery = await _complete_setup(client)
    token = _session_token(client)
    headers = {"X-CSRF-Token": await _csrf(client)}
    await _a_passkey(db_session)
    resp = await client.post(
        "/api/v1/auth/webauthn/authenticate/options", json={"credential_id": "cred_phone"}, headers=headers
    )
    assert resp.status_code == 200, resp.text
    # An assertion no authenticator made: the ceremony fails, as a wrong passkey's does.
    body = {"challenge_id": resp.json()["challenge_id"], "credential": {"id": "cred_phone"}}
    resp = await client.post("/api/v1/auth/webauthn/authenticate/verify", json=body, headers=headers)
    assert resp.status_code == 400, resp.text

    lines = _lines(security_log, "step_up_refused")
    assert len(lines) == 1, lines
    assert f"client='{CLIENT}'" in lines[0]
    assert f"user='{USERNAME}'" in lines[0]
    assert "audit=passkey_unlock_refused" in lines[0]
    _assert_holds_none_of(security_log, PASSWORD, token, headers["X-CSRF-Token"], *recovery)
    db_session.expire_all()
    audit = (await db_session.execute(select(LoginAudit.event, LoginAudit.success, LoginAudit.username))).all()
    assert [tuple(row) for row in audit if row.event == "passkey_unlock_refused"] == [
        ("passkey_unlock_refused", False, USERNAME)
    ]


# ── The brake inside a signed-in session ──────────────────────────────────────

# Every route that spends from the brake with the account signed in, and a body its schema takes.
# The brake answers first, so nothing in the body is checked.
_STEP = {"current_password": WRONG_PASSWORD, "totp_code": "000000"}
_BRAKED_SIGNED_IN = [
    ("POST", "/api/v1/auth/logout-all", _STEP),
    ("DELETE", "/api/v1/auth/webauthn/credentials/{passkey}", _STEP),
    ("DELETE", "/api/v1/auth/webauthn/credentials", _STEP),
    ("POST", "/api/v1/auth/webauthn/register/options", _STEP),
    ("POST", "/api/v1/auth/change-password", {**_STEP, "new_password": "a brand new passphrase 9Q"}),
    ("POST", "/api/v1/auth/recovery-codes/regenerate", _STEP),
    ("POST", "/api/v1/auth/totp/re-enroll/begin", _STEP),
    ("POST", "/api/v1/auth/totp/re-enroll/confirm", {"token": "not-a-token", "code": "000000"}),
    ("POST", "/api/v1/apikeys", {**_STEP, "name": "braked key"}),
    ("POST", "/api/v1/system/restore", _STEP),
]


@pytest.mark.parametrize(
    ("method", "path", "body"),
    _BRAKED_SIGNED_IN,
    ids=[f"{s[0]} {s[1].removeprefix('/api/v1/')}" for s in _BRAKED_SIGNED_IN],
)
async def test_the_brake_on_a_signed_in_route_names_the_user(
    client: AsyncClient,
    db_session: AsyncSession,
    security_log: list[str],
    method: str,
    path: str,
    body: dict[str, str],
) -> None:
    _, recovery = await _complete_setup(client)
    token = _session_token(client)
    csrf = await _csrf(client)
    passkey = await _a_passkey(db_session)
    auth_endpoints._login_history[CLIENT] = deque([time.monotonic()] * auth_endpoints._LOGIN_RATE_LIMIT)
    headers = {"X-CSRF-Token": csrf}
    if path.endswith("/restore"):
        files = {"file": ("backup.db", b"SQLite format 3\x00", "application/octet-stream")}
        resp = await client.post(path, files=files, data=body, headers=headers)
    else:
        resp = await client.request(method, path.format(passkey=passkey), json=body, headers=headers)
    assert resp.status_code == 429, resp.text

    lines = _lines(security_log, "login_brake")
    assert len(lines) == 1, lines
    assert f"client='{CLIENT}'" in lines[0]
    assert f"user='{USERNAME}'" in lines[0]
    assert _lines(security_log, "step_up_refused") == []
    _assert_holds_none_of(security_log, WRONG_PASSWORD, PASSWORD, token, csrf, *recovery)


# ── The redaction filter ──────────────────────────────────────────────────────


async def test_the_security_logger_writes_through_the_root_handlers() -> None:
    logger = logging.getLogger(SECURITY_LOGGER)
    assert logger.propagate
    assert logger.handlers == []


async def test_the_log_file_holds_the_line_as_written(
    client: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    secret, _ = await _complete_setup(client)
    csrf = await _csrf(client)
    with caplog.at_level(logging.INFO, logger=SECURITY_LOGGER):
        resp = await client.post(
            "/api/v1/auth/logout-all",
            json={"current_password": WRONG_PASSWORD, "totp_code": pyotp.TOTP(secret).now()},
            headers={"X-CSRF-Token": csrf},
        )
    assert resp.status_code == 401, resp.text
    records = [r for r in caplog.records if r.name == SECURITY_LOGGER]
    assert len(records) == 1
    # What `configure_logging` puts on the log file: the redaction filter, then the JSON formatter.
    assert SensitiveDataFilter().filter(records[0])
    written = json.loads(JsonLogFormatter().format(records[0]))
    assert written["logger"] == SECURITY_LOGGER
    assert written["level"] == "WARNING"
    assert written["message"] == (
        f"security event kind=step_up_refused client='{CLIENT}' user='{USERNAME}' "
        "audit=logout_all_refused"
    )
