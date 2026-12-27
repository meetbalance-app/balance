"""A one-time reset link sets a new password, and asks the second factor where the account has one.

The hosting side mints the token on the host (`scripts.password_reset_token`) and mails the link;
the app knows no address. `password` links keep 2FA and ask a code or a recovery code; `full`
links reset 2FA as `scripts.reset_2fa` does. Every link that cannot be spent answers the same,
sessions, API keys and passkeys end with every reset, and no figure outside the auth tables moves.
"""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime, timedelta

import pyotp
import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import auth as auth_endpoints
from app.core.config import get_settings
from app.models.api_key import ApiKey
from app.models.auth import AuthUser, AuthWebAuthnCredential, PasswordResetToken, RecoveryCode
from app.models.base import Base
from app.services import password_reset_service
from tests.test_auth_flow import _confirm_setup

USERNAME = "beheerder"
PASSWORD = "supersecret-pass-123"
NEW_PASSWORD = "a brand new long passphrase 42"
CHECK = "/api/v1/auth/password-reset/check"
RESET = "/api/v1/auth/password-reset"
INVALID = {"code": "password_reset.invalid_link", "message": "This reset link cannot be used. Ask for a new one."}
_AUTH_TABLES = {
    "auth_users", "auth_sessions", "auth_recovery_codes", "auth_webauthn_credentials",
    "auth_webauthn_challenges", "auth_password_reset_tokens", "login_audit", "api_keys",
}

@pytest.fixture(autouse=True)
def _reset_brakes() -> None:
    auth_endpoints._login_history.clear()
    auth_endpoints._spent_challenges.clear()
    auth_endpoints._challenge_fail_counts.clear()


async def _setup(client: AsyncClient, db: AsyncSession) -> tuple[str, list[str]]:
    resp = await client.post("/api/v1/auth/setup", json={"username": USERNAME, "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    secret = resp.json()["secret"]
    resp = await _confirm_setup(client, secret)
    assert resp.status_code == 200, resp.text
    user = (await db.execute(select(AuthUser))).scalars().one()
    db.add(AuthWebAuthnCredential(user_id=user.id, credential_id="cred-1", credential_public_key=b"pk", sign_count=0))
    db.add(ApiKey(name="home-assistant", key_prefix="aaaaaaaaaaaa", key_hash="h" * 64, scopes=["read"], is_active=True))
    await db.commit()
    return secret, resp.json()["recovery_codes"]


async def _issue(db: AsyncSession, scope: str = "password") -> str:
    minted = await password_reset_service.issue(db, scope)
    assert minted is not None
    await db.commit()
    return minted[0]


def _current_code(secret: str) -> str:
    # The setup spent the previous step; the current one is newer.
    return pyotp.TOTP(secret).now()


async def _signs_in(client: AsyncClient, password: str) -> bool:
    client.cookies.clear()
    resp = await client.post("/api/v1/auth/login", json={"username": USERNAME, "password": password})
    auth_endpoints._login_history.clear()
    return resp.status_code == 200 and "challenge" in resp.json()


async def _counts(db: AsyncSession) -> dict[str, int]:
    out = {}
    for table in Base.metadata.sorted_tables:
        if table.name not in _AUTH_TABLES:
            out[table.name] = (await db.execute(select(func.count()).select_from(table))).scalar_one()
    return out


async def test_a_password_link_asks_the_code_keeps_2fa_and_ends_sessions_keys_and_passkeys(
    client: AsyncClient, db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    secret, _codes = await _setup(client, db_session)
    signed_in = dict(client.cookies)
    before = await _counts(db_session)
    token = await _issue(db_session)

    resp = await client.post(CHECK, json={"token": token})
    assert resp.status_code == 200 and resp.json() == {"scope": "password", "needs_second_factor": True}

    resp = await client.post(RESET, json={"token": token, "new_password": NEW_PASSWORD})
    assert resp.status_code == 401 and resp.json()["detail"]["code"] == "password_reset.second_factor_required"

    resp = await client.post(RESET, json={"token": token, "new_password": NEW_PASSWORD, "totp_code": _current_code(secret)})
    assert resp.status_code == 204, resp.text

    db_session.expire_all()
    user = (await db_session.execute(select(AuthUser))).scalars().one()
    assert user.totp_enabled and user.totp_secret
    assert (await db_session.execute(select(func.count()).select_from(AuthWebAuthnCredential))).scalar_one() == 0
    assert (await db_session.execute(select(ApiKey.is_active))).scalar_one() is False
    client.cookies.update(signed_in)
    assert (await client.get("/api/v1/auth/me")).status_code == 401
    assert not await _signs_in(client, PASSWORD)
    assert await _signs_in(client, NEW_PASSWORD)
    # Spent: the same link a second time answers as an unknown one.
    resp = await client.post(CHECK, json={"token": token})
    assert resp.status_code == 400 and resp.json()["detail"] == INVALID
    assert await _counts(db_session) == before
    assert token not in caplog.text


async def test_a_recovery_code_does_and_is_spent(client: AsyncClient, db_session: AsyncSession) -> None:
    _secret, codes = await _setup(client, db_session)
    token = await _issue(db_session)
    resp = await client.post(RESET, json={"token": token, "new_password": NEW_PASSWORD, "recovery_code": codes[0]})
    assert resp.status_code == 204, resp.text
    used = (await db_session.execute(select(func.count()).select_from(RecoveryCode).where(RecoveryCode.used_at.is_not(None)))).scalar_one()
    assert used == 1
    # The spent code opens no second link.
    token = await _issue(db_session)
    resp = await client.post(RESET, json={"token": token, "new_password": PASSWORD + "x", "recovery_code": codes[0]})
    assert resp.status_code == 401 and resp.json()["detail"]["code"] == "password_reset.second_factor_wrong"


async def test_a_replayed_code_is_wrong_and_counts_on_the_link_and_the_account(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    secret, _codes = await _setup(client, db_session)
    token = await _issue(db_session)
    spent = pyotp.TOTP(secret).at(int(time.time()) - 30)  # the step the setup spent
    resp = await client.post(RESET, json={"token": token, "new_password": NEW_PASSWORD, "totp_code": spent})
    assert resp.status_code == 401
    db_session.expire_all()
    row = (await db_session.execute(select(PasswordResetToken))).scalars().one()
    user = (await db_session.execute(select(AuthUser))).scalars().one()
    assert row.failures == 1 and user.failed_attempts == 1
    assert await _signs_in(client, PASSWORD)


async def test_five_wrong_codes_kill_the_link(client: AsyncClient, db_session: AsyncSession) -> None:
    secret, _codes = await _setup(client, db_session)
    token = await _issue(db_session)
    for _ in range(password_reset_service.MAX_FAILURES):
        resp = await client.post(RESET, json={"token": token, "new_password": NEW_PASSWORD, "totp_code": "000000"})
        assert resp.status_code in (401, 423)
    auth_endpoints._login_history.clear()
    resp = await client.post(RESET, json={"token": token, "new_password": NEW_PASSWORD, "totp_code": _current_code(secret)})
    assert resp.status_code == 400 and resp.json()["detail"] == INVALID


async def test_requests_at_once_get_no_guess_past_the_links_cap(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Two requests that both read the link at 4 failures: the reservation lets one through.

    The old shape read the count, checked the code and only then counted the failure, so every
    request in flight got a guess. Two reservations on one row stand in for the parallel requests.
    """
    await _setup(client, db_session)
    token = await _issue(db_session)
    first = await password_reset_service.find_live(db_session, token)
    assert first is not None
    for _ in range(password_reset_service.MAX_FAILURES - 1):
        assert await password_reset_service.reserve_attempt(db_session, first)
    await db_session.commit()
    second = await password_reset_service.find_live(db_session, token)
    assert second is not None  # both requests found the link live, one attempt left
    assert await password_reset_service.reserve_attempt(db_session, first) is True
    assert await password_reset_service.reserve_attempt(db_session, second) is False
    await db_session.commit()
    db_session.expire_all()
    row = (await db_session.execute(select(PasswordResetToken))).scalars().one()
    assert row.failures == password_reset_service.MAX_FAILURES
    # The holder of the last attempt with the right code still spends it, and gives it back.
    assert await password_reset_service.spend(db_session, first, reserved=True) is True
    await db_session.commit()
    db_session.expire_all()
    row = (await db_session.execute(select(PasswordResetToken))).scalars().one()
    assert row.ended_at is not None and row.failures == password_reset_service.MAX_FAILURES - 1


async def test_a_link_is_spent_once_even_by_two_requests_holding_it(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _setup(client, db_session)
    token = await _issue(db_session)
    first = await password_reset_service.find_live(db_session, token)
    second = await password_reset_service.find_live(db_session, token)
    assert first is not None and second is not None
    assert await password_reset_service.spend(db_session, first) is True
    assert await password_reset_service.spend(db_session, second) is False


async def test_the_route_refuses_a_request_another_took_the_last_attempt_from(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The route, not only the service: a refused reservation ends the request before any code.

    Another request takes the link's last attempt between this one's read and its reservation;
    this one carries the right code and still gets the dead link's 400, the password unchanged.
    """
    secret, _codes = await _setup(client, db_session)
    token = await _issue(db_session)
    reserve = password_reset_service.reserve_attempt

    async def another_took_the_last(db: AsyncSession, live: password_reset_service.LiveToken) -> bool:
        await db.execute(update(PasswordResetToken).values(failures=password_reset_service.MAX_FAILURES))
        return await reserve(db, live)

    monkeypatch.setattr(password_reset_service, "reserve_attempt", another_took_the_last)
    resp = await client.post(RESET, json={"token": token, "new_password": NEW_PASSWORD, "totp_code": _current_code(secret)})
    assert resp.status_code == 400, resp.text
    assert resp.json()["detail"] == INVALID
    db_session.expire_all()
    row = (await db_session.execute(select(PasswordResetToken))).scalars().one()
    assert row.ended_at is None
    assert await _signs_in(client, PASSWORD) and not await _signs_in(client, NEW_PASSWORD)


async def test_the_route_refuses_a_link_another_request_spent_first(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The route, not only the service: of two requests with one link, the one that loses `spend`
    sets no password and resets nothing."""
    await _setup(client, db_session)
    token = await _issue(db_session, "full")
    spend = password_reset_service.spend

    async def another_spent_it(
        db: AsyncSession, live: password_reset_service.LiveToken, *, reserved: bool = False
    ) -> bool:
        await db.execute(
            update(PasswordResetToken).values(ended_at=datetime.now(UTC).replace(tzinfo=None))
        )
        await db.commit()
        return await spend(db, live, reserved=reserved)

    monkeypatch.setattr(password_reset_service, "spend", another_spent_it)
    resp = await client.post(RESET, json={"token": token, "new_password": NEW_PASSWORD})
    assert resp.status_code == 400, resp.text
    assert resp.json()["detail"] == INVALID
    db_session.expire_all()
    user = (await db_session.execute(select(AuthUser))).scalars().one()
    assert user.totp_enabled and user.totp_secret  # the full link's 2FA reset did not run
    assert await _signs_in(client, PASSWORD) and not await _signs_in(client, NEW_PASSWORD)


async def test_the_loser_of_spend_keeps_the_readers_recovery_code(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A request that loses `spend` after its recovery code was right rolls back: the code stays unused."""
    _secret, codes = await _setup(client, db_session)
    token = await _issue(db_session)
    spend = password_reset_service.spend

    async def another_spent_it(
        db: AsyncSession, live: password_reset_service.LiveToken, *, reserved: bool = False
    ) -> bool:
        # Uncommitted, in the request's own transaction: what it holds besides goes with its rollback.
        await db.execute(
            update(PasswordResetToken).values(ended_at=datetime.now(UTC).replace(tzinfo=None))
        )
        return await spend(db, live, reserved=reserved)

    monkeypatch.setattr(password_reset_service, "spend", another_spent_it)
    resp = await client.post(RESET, json={"token": token, "new_password": NEW_PASSWORD, "recovery_code": codes[0]})
    assert resp.status_code == 400, resp.text
    assert resp.json()["detail"] == INVALID
    db_session.expire_all()
    used = (await db_session.execute(select(func.count()).select_from(RecoveryCode).where(RecoveryCode.used_at.is_not(None)))).scalar_one()
    assert used == 0


async def test_a_locked_account_gets_423_and_the_link_keeps_its_attempts(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="app.security")
    secret, _codes = await _setup(client, db_session)
    token = await _issue(db_session)
    locked = datetime.now(UTC).replace(tzinfo=None) + timedelta(minutes=15)

    reserve = password_reset_service.reserve_attempt
    taken: list[int] = []

    async def counted(db: AsyncSession, live: password_reset_service.LiveToken) -> bool:
        taken.append(live.id)
        return await reserve(db, live)

    # Locked before the request: refused before an attempt is even taken.
    await db_session.execute(update(AuthUser).values(locked_until=locked))
    await db_session.commit()
    monkeypatch.setattr(password_reset_service, "reserve_attempt", counted)
    resp = await client.post(RESET, json={"token": token, "new_password": NEW_PASSWORD, "totp_code": _current_code(secret)})
    assert resp.status_code == 423, resp.text
    assert taken == []
    assert "audit=locked_meanwhile" not in caplog.text  # a refusal while locked writes none

    # Locked by another request while this one took its attempt: refused, the attempt given back.
    await db_session.execute(update(AuthUser).values(locked_until=None))
    await db_session.commit()

    async def reserve_while_another_locks(db: AsyncSession, live: password_reset_service.LiveToken) -> bool:
        taken = await reserve(db, live)
        await db.execute(update(AuthUser).values(locked_until=locked))
        return taken

    monkeypatch.setattr(password_reset_service, "reserve_attempt", reserve_while_another_locks)
    resp = await client.post(RESET, json={"token": token, "new_password": NEW_PASSWORD, "totp_code": _current_code(secret)})
    assert resp.status_code == 423, resp.text
    # A lock that came while the request held its attempt says requests at once on one link.
    lines = [r.getMessage() for r in caplog.records if r.name == "app.security"]
    assert [line for line in lines if "audit=locked_meanwhile" in line] == [
        f"security event kind=password_reset_refused client='127.0.0.1' user='{USERNAME}' audit=locked_meanwhile"
    ], lines
    db_session.expire_all()
    row = (await db_session.execute(select(PasswordResetToken))).scalars().one()
    assert row.failures == 0 and row.ended_at is None
    assert await _signs_in(client, PASSWORD) is False  # still locked, the password unchanged


async def test_a_reset_clears_the_account_lock(client: AsyncClient, db_session: AsyncSession) -> None:
    secret, _codes = await _setup(client, db_session)
    token = await _issue(db_session)
    await db_session.execute(update(AuthUser).values(failed_attempts=3))
    await db_session.commit()
    resp = await client.post(RESET, json={"token": token, "new_password": NEW_PASSWORD, "totp_code": _current_code(secret)})
    assert resp.status_code == 204, resp.text
    db_session.expire_all()
    user = (await db_session.execute(select(AuthUser))).scalars().one()
    assert user.failed_attempts == 0 and user.locked_until is None


def test_a_full_link_lives_an_hour_at_most_and_a_password_link_a_day() -> None:
    assert password_reset_service.MAX_TTL_MINUTES == {"password": 24 * 60, "full": 60}


async def test_a_link_past_its_scopes_cap_is_refused(db_session: AsyncSession) -> None:
    for scope, minutes in (("full", 61), ("password", 24 * 60 + 1)):
        with pytest.raises(ValueError):
            await password_reset_service.issue(db_session, scope, minutes)


async def test_unknown_expired_replaced_and_spent_links_answer_alike(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _setup(client, db_session)
    expired = await _issue(db_session, "full")
    await db_session.execute(update(PasswordResetToken).values(expires_at=datetime.now(UTC).replace(tzinfo=None) - timedelta(minutes=1)))
    await db_session.commit()
    replaced = await _issue(db_session, "full")
    live = await _issue(db_session, "full")  # ends `replaced`
    answers = []
    for token in ("x" * 43, expired, replaced):
        for path, body in ((CHECK, {"token": token}), (RESET, {"token": token, "new_password": NEW_PASSWORD})):
            resp = await client.post(path, json=body)
            answers.append((resp.status_code, resp.json()["detail"]))
    assert answers == [(400, INVALID)] * 6
    assert (await client.post(CHECK, json={"token": live})).status_code == 200


async def test_an_expired_link_nothing_replaced_is_refused(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    # Only the expiry stands between this link and a reset: it is not ended, nor dead.
    await _setup(client, db_session)
    token = await _issue(db_session, "full")
    await db_session.execute(update(PasswordResetToken).values(expires_at=datetime.now(UTC).replace(tzinfo=None) - timedelta(seconds=1)))
    await db_session.commit()
    row = (await db_session.execute(select(PasswordResetToken))).scalars().one()
    assert row.ended_at is None and row.failures == 0
    resp = await client.post(CHECK, json={"token": token})
    assert (resp.status_code, resp.json()["detail"]) == (400, INVALID)


@pytest.mark.parametrize("route", ["change-password", "logout-all"])
async def test_a_new_password_and_signing_out_everywhere_end_an_open_link(
    route: str, client: AsyncClient, db_session: AsyncSession
) -> None:
    secret, _codes = await _setup(client, db_session)
    token = await _issue(db_session, "password")
    csrf = {"X-CSRF-Token": (await client.get("/api/v1/auth/me")).json()["csrf_token"]}
    body = {"current_password": PASSWORD, "totp_code": _current_code(secret)}
    if route == "change-password":
        body["new_password"] = NEW_PASSWORD
    resp = await client.post(f"/api/v1/auth/{route}", json=body, headers=csrf)
    assert resp.status_code == 204, resp.text
    resp = await client.post(CHECK, json={"token": token})
    assert (resp.status_code, resp.json()["detail"]) == (400, INVALID)


async def test_a_new_link_prunes_the_rows_that_can_no_longer_be_spent(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _setup(client, db_session)
    await _issue(db_session)
    await _issue(db_session)  # ends the first
    expired = await _issue(db_session)  # ends the second; then expires itself, never ended
    await db_session.execute(
        update(PasswordResetToken)
        .where(PasswordResetToken.token_hash == password_reset_service.hash_token(expired))
        .values(expires_at=datetime.now(UTC).replace(tzinfo=None) - timedelta(seconds=1))
    )
    await db_session.commit()
    live = await _issue(db_session)  # the ended two and the expired one go
    db_session.expire_all()
    rows = (await db_session.execute(select(PasswordResetToken))).scalars().all()
    assert [r.token_hash for r in rows] == [password_reset_service.hash_token(live)]
    still_open = await _issue(db_session)  # an open link is only ended, and goes with the next
    db_session.expire_all()
    rows = (await db_session.execute(select(PasswordResetToken).order_by(PasswordResetToken.id))).scalars().all()
    assert [(r.token_hash, r.ended_at is None) for r in rows] == [
        (password_reset_service.hash_token(live), False), (password_reset_service.hash_token(still_open), True),
    ]


async def test_a_full_link_resets_2fa_without_a_code_and_the_wizard_takes_the_new_password(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _setup(client, db_session)
    before = await _counts(db_session)
    token = await _issue(db_session, "full")
    resp = await client.post(CHECK, json={"token": token})
    assert resp.json() == {"scope": "full", "needs_second_factor": False}
    resp = await client.post(RESET, json={"token": token, "new_password": NEW_PASSWORD})
    assert resp.status_code == 204, resp.text
    db_session.expire_all()
    user = (await db_session.execute(select(AuthUser))).scalars().one()
    assert not user.totp_enabled and user.totp_secret is None
    for model in (RecoveryCode, AuthWebAuthnCredential):
        assert (await db_session.execute(select(func.count()).select_from(model))).scalar_one() == 0
    assert (await db_session.execute(select(ApiKey.is_active))).scalar_one() is False
    client.cookies.clear()
    assert (await client.get("/api/v1/auth/status")).json()["setup_complete"] is False
    resp = await client.post("/api/v1/auth/setup", json={"username": USERNAME, "password": PASSWORD})
    assert resp.status_code != 200
    auth_endpoints._login_history.clear()
    resp = await client.post("/api/v1/auth/setup", json={"username": USERNAME, "password": NEW_PASSWORD})
    assert resp.status_code == 200, resp.text
    assert await _counts(db_session) == before


async def test_the_hosts_2fa_reset_ends_an_open_link(client: AsyncClient, db_session: AsyncSession) -> None:
    # Without a code to ask after the 2FA reset, a password link would set a password on its own.
    await _setup(client, db_session)
    token = await _issue(db_session, "password")
    user = (await db_session.execute(select(AuthUser))).scalars().one()
    await password_reset_service.clear_two_factor(db_session, user)
    await db_session.commit()
    resp = await client.post(RESET, json={"token": token, "new_password": NEW_PASSWORD})
    assert (resp.status_code, resp.json()["detail"]) == (400, INVALID)


async def test_a_guessable_password_is_refused_before_anything_counts(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _setup(client, db_session)
    token = await _issue(db_session)
    resp = await client.post(RESET, json={"token": token, "new_password": "password1234", "totp_code": "000000"})
    assert resp.status_code == 422
    db_session.expire_all()
    assert (await db_session.execute(select(PasswordResetToken.failures))).scalar_one() == 0


async def test_the_brake_holds_the_reset_routes(client: AsyncClient, db_session: AsyncSession) -> None:
    await _setup(client, db_session)
    auth_endpoints._login_history.clear()
    statuses = [(await client.post(CHECK, json={"token": "y" * 43})).status_code for _ in range(11)]
    assert statuses[:10] == [400] * 10 and statuses[10] == 429


async def test_no_account_is_no_link(db_session: AsyncSession) -> None:
    assert await password_reset_service.issue(db_session, "password") is None
    assert (await db_session.execute(text("SELECT COUNT(*) FROM auth_password_reset_tokens"))).scalar_one() == 0


async def test_the_sign_in_page_learns_the_recovery_form_on_a_cloud_tenant_only(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert (await client.get("/api/v1/auth/status")).json()["forgot_password_url"] is None
    url = "https://billing.example.com/recover"
    selfhost = get_settings().model_copy(update={"FORGOT_PASSWORD_URL": url})
    monkeypatch.setattr(auth_endpoints, "get_settings", lambda: selfhost)
    assert (await client.get("/api/v1/auth/status")).json()["forgot_password_url"] is None
    cloud = get_settings().model_copy(update={"FORGOT_PASSWORD_URL": url, "BALANCE_DEPLOYMENT": "cloud"})
    monkeypatch.setattr(auth_endpoints, "get_settings", lambda: cloud)
    assert (await client.get("/api/v1/auth/status")).json()["forgot_password_url"] == url


def test_a_cloud_start_takes_the_recovery_form_from_the_environment_and_https_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tests.test_cloud_deployment import _cloud

    monkeypatch.delenv("FORGOT_PASSWORD_URL", raising=False)
    assert _cloud(FORGOT_PASSWORD_URL="https://elsewhere.example.com/").FORGOT_PASSWORD_URL == ""
    monkeypatch.setenv("FORGOT_PASSWORD_URL", "https://billing.example.com/recover")
    assert _cloud().FORGOT_PASSWORD_URL == "https://billing.example.com/recover"
    monkeypatch.setenv("FORGOT_PASSWORD_URL", "http://billing.example.com/recover")
    with pytest.raises(ValueError, match="FORGOT_PASSWORD_URL"):
        _cloud()
