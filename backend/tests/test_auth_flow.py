"""tests/test_auth_flow.py — Sprint 6: setup, login, 2FA, sessions, CSRF, lockout."""
from __future__ import annotations

import sys
import time
from contextlib import asynccontextmanager

import pyotp
import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db
from app.api.v1.endpoints import auth as auth_endpoints
from app.core import security
from app.main import app
from app.models.auth import AuthUser, AuthWebAuthnCredential, LoginAudit
from app.services import auth_service
from tests.conftest import TestAsyncSessionLocal

USERNAME = "beheerder"
PASSWORD = "supersecret-pass-123"


@pytest.fixture(autouse=True)
def _reset_login_rate() -> None:
    """The per-IP rate limiter and the challenge state are module-level; reset between tests."""
    auth_endpoints._login_history.clear()
    auth_endpoints._spent_challenges.clear()
    auth_endpoints._challenge_fail_counts.clear()


async def _confirm_setup(client: AsyncClient, secret: str) -> Response:
    """Confirm the setup with the PREVIOUS step's code, which the setup then spends (#1379).

    Confirmed with the current code, the setup would leave a test nothing to sign in or step up with
    for up to 30 seconds. The previous step is still inside the ±1 window. When the step turns
    between reading the clock and the server's check, that code has left the window: the confirm is
    sent once more with the code of the new previous step.
    """
    for _ in range(2):
        code = pyotp.TOTP(secret).at(int(time.time()) - 30)
        resp = await client.post(
            "/api/v1/auth/setup/confirm",
            json={"username": USERNAME, "password": PASSWORD, "code": code},
        )
        if resp.status_code != 400:
            break
    return resp


async def _accounts_the_routes_read() -> str:
    """Each account row in the database the routes read, for a refused confirm (#2135).

    The confirm refused the password `/setup` had just taken once, on 6 October 2026, and no run
    reproduced it after. The next refusal says whether the row it read is the setup's: its name,
    when it was made, and whether `PASSWORD` opens the hash in the database."""
    provider = app.dependency_overrides.get(get_db)
    if provider is None:
        return "get_db is not overridden: the routes read a database this helper does not open"
    try:
        async with asynccontextmanager(provider)() as db:
            query = select(AuthUser).execution_options(populate_existing=True)
            rows = (await db.execute(query)).scalars().all()
            return "\n".join(
                f"account id={u.id} name={u.username!r} created_at={u.created_at} "
                f"totp_enabled={u.totp_enabled} opened by PASSWORD: "
                f"{security.verify_password(u.password_hash, PASSWORD)}"
                for u in rows
            ) or "no account row"
    except Exception as exc:  # a read that fails must not take the refusal's place in the report
        return f"the account rows could not be read: {exc!r}"


async def _complete_setup(client: AsyncClient) -> tuple[str, list[str]]:
    """Run through the full setup and return ``(totp_secret, recovery_codes)``."""
    resp = await client.post(
        "/api/v1/auth/setup", json={"username": USERNAME, "password": PASSWORD}
    )
    assert resp.status_code == 200, resp.text
    secret = resp.json()["secret"]
    resp = await _confirm_setup(client, secret)
    if resp.status_code != 200:
        pytest.fail(f"the setup's confirm answered {resp.status_code} {resp.text}\n{await _accounts_the_routes_read()}")
    return secret, resp.json()["recovery_codes"]


@pytest.mark.asyncio
async def test_a_refused_setup_confirm_names_the_account_it_read(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What `_complete_setup` says when the confirm refuses the password `/setup` just took (#2135).

    It did, once in six runs under four xdist workers, and nothing reproduced it after. Here the
    account's hash is another password's between the two steps, as it must have been then, and the
    failure names the row the routes read and whether `PASSWORD` opens it."""
    confirm = _confirm_setup

    async def after_the_hash_changed(client: AsyncClient, secret: str) -> Response:
        user = (await db_session.execute(select(AuthUser))).scalar_one()
        user.password_hash = security.hash_password("another-password-entirely")
        await db_session.commit()
        return await confirm(client, secret)

    monkeypatch.setattr(sys.modules[__name__], "_confirm_setup", after_the_hash_changed)
    with pytest.raises(pytest.fail.Exception) as refused:
        await _complete_setup(client)
    assert "401" in str(refused.value)
    assert f"name={USERNAME!r}" in str(refused.value)
    assert "opened by PASSWORD: False" in str(refused.value)


@pytest.mark.asyncio
async def test_status_fresh_install_is_open(client: AsyncClient) -> None:
    resp = await client.get("/api/v1/auth/status")
    assert resp.status_code == 200
    body = resp.json()
    assert body["setup_complete"] is False
    assert body["authenticated"] is False


@pytest.mark.asyncio
async def test_api_open_before_setup(client: AsyncClient) -> None:
    # No user → enforce_auth lets everything through (bootstrap).
    resp = await client.get("/api/v1/accounts")
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_full_setup_then_authenticated(client: AsyncClient) -> None:
    _secret, recovery = await _complete_setup(client)
    assert len(recovery) == 10
    # Cookie is gezet → status meldt authenticated.
    resp = await client.get("/api/v1/auth/status")
    body = resp.json()
    assert body["setup_complete"] is True
    assert body["authenticated"] is True
    assert body["username"] == USERNAME


@pytest.mark.asyncio
async def test_setup_after_setup_is_a_409(client: AsyncClient) -> None:
    await _complete_setup(client)
    resp = await client.post("/api/v1/auth/setup", json={"username": "tweede", "password": PASSWORD})
    assert resp.status_code == 409
    resp = await client.post(
        "/api/v1/auth/setup/confirm", json={"username": USERNAME, "password": PASSWORD, "code": "000000"}
    )
    assert resp.status_code == 409


@pytest.mark.asyncio
async def test_setup_confirm_wrong_totp_rejected(client: AsyncClient) -> None:
    resp = await client.post(
        "/api/v1/auth/setup", json={"username": USERNAME, "password": PASSWORD}
    )
    assert resp.status_code == 200
    resp = await client.post(
        "/api/v1/auth/setup/confirm",
        json={"username": USERNAME, "password": PASSWORD, "code": "000000"},
    )
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_protected_route_requires_session(client: AsyncClient) -> None:
    await _complete_setup(client)
    client.cookies.clear()
    resp = await client.get("/api/v1/accounts")
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_login_two_step_flow(client: AsyncClient) -> None:
    secret, _ = await _complete_setup(client)
    client.cookies.clear()

    resp = await client.post(
        "/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD}
    )
    assert resp.status_code == 200
    challenge = resp.json()["challenge"]

    code = pyotp.TOTP(secret).now()
    resp = await client.post(
        "/api/v1/auth/login/totp", json={"challenge": challenge, "code": code}
    )
    assert resp.status_code == 200
    assert resp.json()["username"] == USERNAME

    resp = await client.get("/api/v1/accounts")
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_login_wrong_password_rejected(client: AsyncClient) -> None:
    await _complete_setup(client)
    client.cookies.clear()
    resp = await client.post(
        "/api/v1/auth/login", json={"username": USERNAME, "password": "wrong-wrong-wrong"}
    )
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_login_wrong_username_does_not_increment_lockout(client: AsyncClient) -> None:
    await _complete_setup(client)
    client.cookies.clear()

    resp = await client.post(
        "/api/v1/auth/login",
        json={"username": "wrong-user", "password": PASSWORD},
    )

    assert resp.status_code == 401

    async with TestAsyncSessionLocal() as db:
        user = await db.scalar(select(AuthUser))
        assert user is not None
        assert user.failed_attempts == 0
        assert user.locked_until is None


@pytest.mark.asyncio
async def test_login_lockout_after_failed_attempts(client: AsyncClient) -> None:
    await _complete_setup(client)
    client.cookies.clear()
    # Wrong codes after the right password lock the account; each from an address of its own, as
    # the per-address rate counts both steps. Wrong passwords lock nothing (SEC-AUTH-1).
    for n in range(5):
        headers = {"X-Forwarded-For": f"203.0.113.{n + 1}"}
        resp = await client.post(
            "/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD}, headers=headers
        )
        assert resp.status_code == 200, resp.text
        resp = await client.post(
            "/api/v1/auth/login/totp",
            json={"challenge": resp.json()["challenge"], "code": "000000"},
            headers=headers,
        )
        assert resp.status_code == 401
    # Locked now, even with the correct password, and for any name.
    for username in (USERNAME, "not-the-owner"):
        resp = await client.post(
            "/api/v1/auth/login", json={"username": username, "password": PASSWORD}
        )
        assert resp.status_code == 423


@pytest.mark.asyncio
async def test_recovery_code_login(client: AsyncClient) -> None:
    _secret, recovery = await _complete_setup(client)
    client.cookies.clear()
    resp = await client.post(
        "/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD}
    )
    challenge = resp.json()["challenge"]
    resp = await client.post(
        "/api/v1/auth/login/totp",
        json={"challenge": challenge, "recovery_code": recovery[0]},
    )
    assert resp.status_code == 200
    # The code is used up → the second time fails.
    client.cookies.clear()
    resp = await client.post(
        "/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD}
    )
    challenge = resp.json()["challenge"]
    resp = await client.post(
        "/api/v1/auth/login/totp",
        json={"challenge": challenge, "recovery_code": recovery[0]},
    )
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_a_sign_in_with_a_recovery_code_is_audited_as_one(client: AsyncClient) -> None:
    """A spent recovery code reads as such in the login audit (#2103, ASVS V16.3.1): it was written
    as a plain `login`, as a code is, so the activity log could not show one being spent."""
    secret, recovery = await _complete_setup(client)
    for second_step in ({"code": pyotp.TOTP(secret).now()}, {"recovery_code": recovery[0]}):
        client.cookies.clear()
        resp = await client.post("/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD})
        assert resp.status_code == 200, resp.text
        resp = await client.post(
            "/api/v1/auth/login/totp", json={"challenge": resp.json()["challenge"], **second_step}
        )
        assert resp.status_code == 200, resp.text

    async with TestAsyncSessionLocal() as db:
        rows = (
            await db.execute(
                select(LoginAudit.event, LoginAudit.username)
                .where(LoginAudit.success.is_(True), LoginAudit.event.like("login%"))
                .order_by(LoginAudit.id)
            )
        ).all()
    assert [tuple(row) for row in rows] == [("login", USERNAME), ("login_recovery", USERNAME)]


@pytest.mark.asyncio
async def test_production_locks_down_pre_setup_but_demo_stays_open(client, monkeypatch) -> None:
    from app.api import deps

    base = deps.get_settings()

    class _Prod:
        ENVIRONMENT = "production"
        DEMO_INSTANCE = False

        def __getattr__(self, name: str) -> object:
            return getattr(base, name)

    monkeypatch.setattr(deps, "get_settings", lambda: _Prod())
    # Fresh install (no user): in production a non-bootstrap route is now locked down…
    assert (await client.get("/api/v1/accounts")).status_code == 401
    # …but the bootstrap routes stay open so the owner can complete setup.
    assert (await client.get("/api/v1/auth/status")).status_code == 200

    # The demo sandbox (known creds, no TOTP) must stay fully open even in production.
    monkeypatch.setattr(deps, "_is_demo_subprocess", lambda: True)
    assert (await client.get("/api/v1/accounts")).status_code == 200


@pytest.mark.asyncio
async def test_totp_code_is_single_use(client: AsyncClient) -> None:
    secret, _recovery = await _complete_setup(client)
    code = pyotp.TOTP(secret).now()

    client.cookies.clear()
    resp = await client.post("/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD})
    challenge = resp.json()["challenge"]
    resp = await client.post("/api/v1/auth/login/totp", json={"challenge": challenge, "code": code})
    assert resp.status_code == 200

    # Replaying the same code (same 30s time-step) is rejected.
    client.cookies.clear()
    resp = await client.post("/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD})
    challenge = resp.json()["challenge"]
    resp = await client.post("/api/v1/auth/login/totp", json={"challenge": challenge, "code": code})
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_csrf_required_for_unsafe_methods(client: AsyncClient) -> None:
    """The gate's own check (#2013): `/auth/logout` is open and checks the token itself, so a gated
    route is the one that shows the gate's. Without the token or with another one a session's DELETE
    is refused; with it, the route answers."""
    await _complete_setup(client)
    csrf = (await client.get("/api/v1/auth/me")).json()["csrf_token"]
    for headers in ({}, {"X-CSRF-Token": "not-the-token"}):
        resp = await client.delete("/api/v1/auth/sessions/999999", headers=headers)
        assert resp.status_code == 403, headers
        assert resp.json()["detail"] == "CSRF token is missing or invalid."
    resp = await client.delete("/api/v1/auth/sessions/999999", headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_logout_with_csrf_revokes_session(client: AsyncClient) -> None:
    secret, _ = await _complete_setup(client)
    me = await client.get("/api/v1/auth/me")
    csrf = me.json()["csrf_token"]
    resp = await client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 204
    # Cookie revoked → protected again.
    resp = await client.get("/api/v1/auth/me")
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_logout_asks_the_browser_to_clear_its_stored_copies(client: AsyncClient) -> None:
    """The sign-out answer names the browser's HTTP cache and its storage for clearing (#1763).

    The frontend empties the persisted query cache and the worker's API caches itself; the header
    asks the browser to do the same for everything the origin stored, where it honours it (a secure
    context).
    """
    await _complete_setup(client)
    csrf = (await client.get("/api/v1/auth/me")).json()["csrf_token"]
    resp = await client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 204
    assert resp.headers.get("clear-site-data") == '"cache", "storage"'


@pytest.mark.asyncio
async def test_change_password_revokes_other_sessions(client: AsyncClient) -> None:
    """Another device's session ends with the new password; with no second session, a change that
    revoked nothing passed this test (#2013)."""
    secret, _ = await _complete_setup(client)
    async with TestAsyncSessionLocal() as db:
        user = (await db.execute(select(AuthUser))).scalars().one()
        other, _ = await auth_service.create_session(db, user, None, None)
        await db.commit()
        assert await auth_service.get_valid_session(db, other) is not None
    me = await client.get("/api/v1/auth/me")
    csrf = me.json()["csrf_token"]
    resp = await client.post(
        "/api/v1/auth/change-password",
        headers={"X-CSRF-Token": csrf},
        json={"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now(), "new_password": "brand-new-pass-456"},
    )
    assert resp.status_code == 204
    # The own session stays valid; the other device's is over.
    resp = await client.get("/api/v1/auth/me")
    assert resp.status_code == 200
    async with TestAsyncSessionLocal() as db:
        assert await auth_service.get_valid_session(db, other) is None


@pytest.mark.asyncio
async def test_webauthn_endpoints_happy_flow(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Ensure config overrides don't interfere with request-derived rpId/origin.
    from app.api.v1.endpoints import auth as auth_endpoints  # noqa: F811
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "WEBAUTHN_RP_ID", "")
    monkeypatch.setattr(get_settings(), "WEBAUTHN_ORIGIN", "")
    secret, _ = await _complete_setup(client)
    me = await client.get("/api/v1/auth/me")
    csrf = me.json()["csrf_token"]

    captured: dict[str, str] = {}

    async def _begin_registration(db, *, user, rp_id: str, origin: str):
        captured["reg_rp_id"] = rp_id
        captured["reg_origin"] = origin
        captured["reg_user"] = user.username
        return {"challenge_id": "reg-123", "options": {"challenge": "abc"}}

    async def _finish_registration(db, *, user, challenge_id: str, credential: dict):
        assert challenge_id == "reg-123"
        assert credential["id"] == "cred-1"
        return {"verified": True, "credential_id": "cred-1"}

    async def _begin_authentication(
        db,
        *,
        user,
        rp_id: str,
        origin: str,
        credential_id_hint: str | None,
    ):
        captured["auth_rp_id"] = rp_id
        captured["auth_origin"] = origin
        captured["auth_hint"] = credential_id_hint or ""
        return {"challenge_id": "auth-123", "options": {"challenge": "def"}}

    async def _finish_authentication(db, *, user, challenge_id: str, credential: dict):
        assert challenge_id == "auth-123"
        assert credential["id"] == "cred-1"
        return {"verified": True, "credential_id": "cred-1"}

    monkeypatch.setattr(auth_endpoints.webauthn_service, "begin_registration", _begin_registration)
    monkeypatch.setattr(auth_endpoints.webauthn_service, "finish_registration", _finish_registration)
    monkeypatch.setattr(auth_endpoints.webauthn_service, "begin_authentication", _begin_authentication)
    monkeypatch.setattr(auth_endpoints.webauthn_service, "finish_authentication", _finish_authentication)

    resp = await client.post(
        "/api/v1/auth/webauthn/register/options",
        headers={"X-CSRF-Token": csrf},
        json={"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now()},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["challenge_id"] == "reg-123"

    resp = await client.post(
        "/api/v1/auth/webauthn/register/verify",
        headers={"X-CSRF-Token": csrf},
        json={"challenge_id": "reg-123", "credential": {"id": "cred-1"}},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["verified"] is True

    resp = await client.post(
        "/api/v1/auth/webauthn/authenticate/options",
        headers={"X-CSRF-Token": csrf},
        json={"credential_id": "cred-1"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["challenge_id"] == "auth-123"

    resp = await client.post(
        "/api/v1/auth/webauthn/authenticate/verify",
        headers={"X-CSRF-Token": csrf},
        json={"challenge_id": "auth-123", "credential": {"id": "cred-1"}},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["verified"] is True

    assert captured["reg_user"] == USERNAME
    assert captured["reg_rp_id"] == "test"
    # The RP ID's host, and https off a loopback name (#2020).
    assert captured["reg_origin"] == "https://test"
    assert captured["auth_rp_id"] == "test"
    assert captured["auth_origin"] == "https://test"
    assert captured["auth_hint"] == "cred-1"


@pytest.mark.asyncio
async def test_webauthn_authentication_options_returns_400_on_service_error(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _complete_setup(client)
    me = await client.get("/api/v1/auth/me")
    csrf = me.json()["csrf_token"]

    async def _failing_begin_authentication(*args, **kwargs):
        raise ValueError("No passkey registered for this account.")

    monkeypatch.setattr(
        auth_endpoints.webauthn_service,
        "begin_authentication",
        _failing_begin_authentication,
    )

    resp = await client.post(
        "/api/v1/auth/webauthn/authenticate/options",
        headers={"X-CSRF-Token": csrf},
        json={},
    )
    assert resp.status_code == 400
    assert "No passkey" in resp.json()["detail"]


# ── The login audit records the real client IP behind a trusted proxy ───────────


@pytest.mark.asyncio
async def test_login_audit_records_forwarded_client_ip(client: AsyncClient) -> None:
    secret, _ = await _complete_setup(client)
    forwarded = "203.0.113.42"
    # The test transport peer is 127.0.0.1 (a trusted proxy by default), so the
    # X-Forwarded-For client IP must flow through to rate-limiting and the audit row.
    resp = await client.post(
        "/api/v1/auth/login",
        json={"username": USERNAME, "password": PASSWORD},
        headers={"X-Forwarded-For": forwarded},
    )
    assert resp.status_code == 200, resp.text
    challenge = resp.json()["challenge"]
    code = pyotp.TOTP(secret).now()
    resp = await client.post(
        "/api/v1/auth/login/totp",
        json={"challenge": challenge, "code": code},
        headers={"X-Forwarded-For": forwarded},
    )
    assert resp.status_code == 200, resp.text

    async with TestAsyncSessionLocal() as session:
        rows = (
            await session.execute(
                select(LoginAudit).where(
                    LoginAudit.event == "login", LoginAudit.success.is_(True)
                )
            )
        ).scalars().all()
    assert rows, "expected a successful login audit row"
    assert rows[-1].ip_address == forwarded


# ── The login challenge is single-use / invalidated after failures ──────────────


@pytest.mark.asyncio
async def test_login_challenge_invalidated_after_repeated_totp_failures(
    client: AsyncClient,
) -> None:
    secret, _ = await _complete_setup(client)
    resp = await client.post(
        "/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD}
    )
    challenge = resp.json()["challenge"]

    # Burn the per-challenge attempt cap with wrong codes (stays below account lockout).
    for _ in range(auth_endpoints._CHALLENGE_MAX_ATTEMPTS):
        bad = await client.post(
            "/api/v1/auth/login/totp",
            json={"challenge": challenge, "code": "000000"},
        )
        assert bad.status_code == 401

    # The challenge is now spent: even the CORRECT code is rejected (the security
    # property — a leaked challenge can't be reused for unbounded TOTP guesses). The
    # account itself is not yet locked (3 < LOGIN_MAX_FAILED_ATTEMPTS); normal re-login
    # via a new challenge is covered by the full-flow login tests above.
    good_code = pyotp.TOTP(secret).now()
    spent = await client.post(
        "/api/v1/auth/login/totp",
        json={"challenge": challenge, "code": good_code},
    )
    assert spent.status_code == 401
    async with TestAsyncSessionLocal() as session:
        user = (await session.execute(select(AuthUser))).scalars().one()
    assert not auth_endpoints.auth_service.is_locked(user)


# ── Passwordless passkey login (open endpoints, issues a session) ───────────────


@pytest.mark.asyncio
async def test_webauthn_login_is_open_and_issues_session(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Seed a set-up account (TOTP enabled, as it is before a passkey can be enrolled) with a
    # passkey directly — no crypto ceremony needed for this flow test.
    user = AuthUser(username=USERNAME, password_hash="dummy_hash", totp_enabled=True)
    db_session.add(user)
    await db_session.flush()
    db_session.add(
        AuthWebAuthnCredential(
            user_id=user.id, credential_id="cred_login", credential_public_key=b"\x01", sign_count=1
        )
    )
    await db_session.commit()

    # Step 1: options is an OPEN endpoint — reachable with no session (a user exists, so
    # enforce_auth is no longer in bootstrap mode; a session-gated route would 401 here).
    opts = await client.post("/api/v1/auth/webauthn/login/options")
    assert opts.status_code == 200, opts.text
    challenge_id = opts.json()["challenge_id"]

    # A session-gated passkey route is NOT open (contrast) — 401 without a session.
    gated = await client.post(
        "/api/v1/auth/webauthn/authenticate/options", json={"credential_id": None}
    )
    assert gated.status_code == 401

    # Step 2: verify issues a session (mock the crypto boundary; finish_login returns the user).
    async def _finish_login(db: AsyncSession, *, challenge_id: str, credential: dict) -> AuthUser:
        return user

    monkeypatch.setattr(auth_endpoints.webauthn_service, "finish_login", _finish_login)
    verify = await client.post(
        "/api/v1/auth/webauthn/login/verify",
        json={"challenge_id": challenge_id, "credential": {"id": "cred_login"}},
    )
    assert verify.status_code == 200, verify.text
    assert verify.json()["username"] == USERNAME
    assert verify.json()["csrf_token"]  # a session was created
    # The passkey login is now an authenticated session.
    status_resp = await client.get("/api/v1/auth/status")
    assert status_resp.json()["authenticated"] is True


@pytest.mark.asyncio
async def test_webauthn_login_refused_until_2fa_is_enrolled(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C55: a passkey must not sign in while 2FA setup is incomplete.

    After a host-side ``reset_2fa`` the account is left with ``totp_enabled=False`` until the
    operator finishes the wizard. A surviving passkey would otherwise mint a full session in
    that window, bypassing the mandatory-2FA design.
    """
    user = AuthUser(username=USERNAME, password_hash="dummy_hash", totp_enabled=False)
    db_session.add(user)
    await db_session.flush()
    db_session.add(
        AuthWebAuthnCredential(
            user_id=user.id, credential_id="cred_reset", credential_public_key=b"\x01", sign_count=1
        )
    )
    await db_session.commit()

    opts = await client.post("/api/v1/auth/webauthn/login/options")
    challenge_id = opts.json()["challenge_id"]

    async def _finish_login(db: AsyncSession, *, challenge_id: str, credential: dict) -> AuthUser:
        return user  # the assertion itself verifies; only the 2FA gate should refuse

    monkeypatch.setattr(auth_endpoints.webauthn_service, "finish_login", _finish_login)
    verify = await client.post(
        "/api/v1/auth/webauthn/login/verify",
        json={"challenge_id": challenge_id, "credential": {"id": "cred_reset"}},
    )

    assert verify.status_code == 403, verify.text
    assert "two-factor setup" in verify.json()["detail"]
    # No session may have been issued.
    status_resp = await client.get("/api/v1/auth/status")
    assert status_resp.json()["authenticated"] is False
