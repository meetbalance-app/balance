"""A new password that is common, leaked or the obvious one is refused (#2027).

ASVS V6.1.2, V6.2.4, V6.2.11 and V6.2.12, the owner's decision of 4 October 2026. Setting up the
account and changing its password checked the length alone, so "Password1234", which the
12-character floor lets through and every list of leaked passwords holds, was accepted, and so were
the username and "Balance2026!". Both routes now refuse, before anything is written or a code is
spent, a password on the shipped list (`backend/app/data/common_passwords.txt.gz`) and one whose
letters alone are the username or "balance", or, for a name without letters, that is the name give
or take punctuation; the check reads a file and asks nothing outside the box. A password already set is not checked again: it signs in, a change asks for it as the current
one, and so does setup after a 2FA reset.
"""
from __future__ import annotations

import gzip
import hashlib
import socket
import time
from pathlib import Path

import pyotp
import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import auth as auth_endpoints
from app.core import password_policy, security
from app.models.auth import AuthUser
from app.schemas.auth import MIN_PASSWORD_LENGTH
from app.services import auth_service
from scripts import reset_2fa
from tests.conftest import TestAsyncSessionLocal

REPO = Path(__file__).resolve().parents[2]
LIST = REPO / "backend" / "app" / "data" / "common_passwords.txt.gz"
NOTICE = LIST.parent / "NOTICE-common-passwords.md"

#: Long enough to be a password itself, so the length rule does not refuse it first.
USERNAME = "huishoudboekje"
PASSWORD = "supersecret-pass-123"
#: A long random password, as a password manager makes one.
RANDOM = "q7Vf-Lm2x!Rb9sKe#4Tz"
#: A name without letters, as a phone number is one: the letters rule has nothing to compare.
NO_LETTERS = "+31612345678"

#: What each new password is refused with: the code a screen reads, or None where the length rule
#: refuses it before the list is read ("password123" is eleven characters).
REFUSED = {
    "password123": None,
    "password1234": password_policy.COMMON,
    "Password1234": password_policy.COMMON,
    "iloveyou1234": password_policy.COMMON,
    # A space before or after is no other password (#2103): it passed the list as one.
    "password1234 ": password_policy.COMMON,
    " Password1234": password_policy.COMMON,
    # Short once the spaces around it are left out (#2142): the length rule counted them, and the
    # list, which holds only what that rule lets through, never sees a core this short.
    " password12 ": "password.short",
    "  qwerty1234": "password.short",
    USERNAME: password_policy.GUESSABLE,
    "Huishoudboekje-2026": password_policy.GUESSABLE,
    "Balance2026!": password_policy.GUESSABLE,
    "B a l a n c e 1 2 3": password_policy.GUESSABLE,
}


@pytest.fixture(autouse=True)
def _reset_login_state() -> None:
    auth_endpoints._login_history.clear()
    auth_endpoints._spent_challenges.clear()
    auth_endpoints._challenge_fail_counts.clear()


@pytest.fixture
def no_network(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    """Every way out of the box refused and recorded: a name lookup, a connect, a datagram."""
    asked: list[object] = []

    def _refuse(*args: object, **_kwargs: object) -> None:
        asked.append(args)
        raise OSError("no network in this test")

    for name in ("getaddrinfo", "gethostbyname", "create_connection"):
        monkeypatch.setattr(socket, name, _refuse)
    for name in ("connect", "connect_ex", "sendto"):
        monkeypatch.setattr(socket.socket, name, _refuse)
    password_policy._common_passwords.cache_clear()
    return asked


def _refused_with(resp: Response, code: str | None) -> None:
    assert resp.status_code == 422, resp.text
    if code is not None:
        assert resp.json()["detail"]["code"] == code, resp.text


async def _set_up(client: AsyncClient, username: str = USERNAME) -> str:
    """Both setup steps; the confirm spends the previous step's code, so the current one is left."""
    resp = await client.post("/api/v1/auth/setup", json={"username": username, "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    secret = str(resp.json()["secret"])
    for _ in range(2):
        code = pyotp.TOTP(secret).at(int(time.time()) - 30)
        resp = await client.post(
            "/api/v1/auth/setup/confirm", json={"username": username, "password": PASSWORD, "code": code}
        )
        if resp.status_code != 400:
            break
    assert resp.status_code == 200, resp.text
    return secret


async def _user(db: AsyncSession) -> AuthUser:
    user = (await db.execute(select(AuthUser))).scalar_one()
    await db.refresh(user)
    return user


@pytest.mark.asyncio
async def test_setup_refuses_a_common_or_obvious_password_and_takes_a_random_one(
    client: AsyncClient, db_session: AsyncSession, no_network: list[object]
) -> None:
    for password, code in REFUSED.items():
        resp = await client.post("/api/v1/auth/setup", json={"username": USERNAME, "password": password})
        _refused_with(resp, code)
        assert (await db_session.execute(select(AuthUser))).scalar_one_or_none() is None, password

    resp = await client.post("/api/v1/auth/setup", json={"username": USERNAME, "password": RANDOM})
    assert resp.status_code == 200, resp.text
    assert security.verify_password((await _user(db_session)).password_hash, RANDOM)
    assert no_network == []


@pytest.mark.asyncio
async def test_a_change_refuses_them_before_the_step_up_and_takes_a_random_one(
    client: AsyncClient, db_session: AsyncSession, no_network: list[object]
) -> None:
    secret = await _set_up(client)
    csrf = {"X-CSRF-Token": (await client.get("/api/v1/auth/me")).json()["csrf_token"]}
    step_before = (await _user(db_session)).last_totp_step
    code = pyotp.TOTP(secret).now()
    for password, refusal in REFUSED.items():
        body = {"current_password": PASSWORD, "totp_code": code, "new_password": password}
        _refused_with(await client.post("/api/v1/auth/change-password", json=body, headers=csrf), refusal)

    # Nothing written, no code spent and nothing counted toward the lock: the next try needs no new code.
    user = await _user(db_session)
    assert security.verify_password(user.password_hash, PASSWORD)
    assert user.last_totp_step == step_before
    assert user.failed_attempts == 0
    body = {"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now(), "new_password": RANDOM}
    resp = await client.post("/api/v1/auth/change-password", json=body, headers=csrf)
    assert resp.status_code == 204, resp.text
    assert security.verify_password((await _user(db_session)).password_hash, RANDOM)
    assert no_network == []


def test_the_check_reads_a_file_and_asks_nothing_outside_the_box(no_network: list[object]) -> None:
    assert password_policy.refusal("Password1234", USERNAME) == password_policy.COMMON
    assert password_policy.refusal("\tpassword1234 \n", USERNAME) == password_policy.COMMON
    assert password_policy.refusal("Huishoudboekje!2026", USERNAME) == password_policy.GUESSABLE
    assert password_policy.refusal(RANDOM, USERNAME) is None
    # A name of digits alone is compared by its digits: it refuses itself and nothing else.
    assert password_policy.refusal("8273!@#9182736", "20262026") is None
    assert password_policy.refusal("2026 2026!", "20262026") == password_policy.GUESSABLE
    assert no_network == []


def test_a_short_password_padded_with_spaces_is_refused() -> None:
    """#2142, item 3: the floor counts the password without the spaces around it, as the list does."""
    assert password_policy.refusal(" password12 ", "x") == "password.short"
    assert password_policy.refusal("  qwerty1234", "x") == "password.short"
    assert password_policy.refusal("\tq7Vf-Lm2x!\n ", "x") == "password.short"
    assert password_policy.refusal("password1234 ", "x") == password_policy.COMMON
    # Twelve without them is enough, and a space inside counts: a passphrase is not padding.
    assert password_policy.refusal(" q7Vf-Lm2x!Rb ", "x") is None
    assert password_policy.refusal("q7Vf Lm2 x!R", "x") is None


@pytest.mark.asyncio
async def test_a_name_without_letters_is_refused_as_the_password_at_setup_and_at_change(
    client: AsyncClient, db_session: AsyncSession, no_network: list[object]
) -> None:
    as_the_name = (NO_LETTERS, "31-6-1234-5678")
    for password in as_the_name:
        resp = await client.post("/api/v1/auth/setup", json={"username": NO_LETTERS, "password": password})
        _refused_with(resp, password_policy.GUESSABLE)
        assert (await db_session.execute(select(AuthUser))).scalar_one_or_none() is None, password

    secret = await _set_up(client, NO_LETTERS)
    csrf = {"X-CSRF-Token": (await client.get("/api/v1/auth/me")).json()["csrf_token"]}
    code = pyotp.TOTP(secret).now()
    for password in as_the_name:
        body = {"current_password": PASSWORD, "totp_code": code, "new_password": password}
        resp = await client.post("/api/v1/auth/change-password", json=body, headers=csrf)
        _refused_with(resp, password_policy.GUESSABLE)
    assert security.verify_password((await _user(db_session)).password_hash, PASSWORD)
    assert no_network == []


@pytest.mark.asyncio
async def test_a_password_set_before_still_signs_in_and_is_the_current_one(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = await _set_up(client)
    # As an install set up before the check has it: a password the check now refuses.
    await auth_service.set_password(db_session, await _user(db_session), "Password1234")
    await db_session.commit()
    csrf = {"X-CSRF-Token": (await client.get("/api/v1/auth/me")).json()["csrf_token"]}

    resp = await client.post("/api/v1/auth/login", json={"username": USERNAME, "password": "Password1234"})
    assert resp.status_code == 200, resp.text
    body = {"current_password": "Password1234", "totp_code": pyotp.TOTP(secret).now(), "new_password": RANDOM}
    resp = await client.post("/api/v1/auth/change-password", json=body, headers=csrf)
    assert resp.status_code == 204, resp.text

    # Setup after a 2FA reset asks for the account's own password, whatever the list says of it.
    await auth_service.set_password(db_session, await _user(db_session), "Balance2026!")
    await db_session.commit()
    monkeypatch.setattr(reset_2fa, "AsyncSessionLocal", TestAsyncSessionLocal)
    assert await reset_2fa._reset() == 0
    db_session.expire_all()
    client.cookies.clear()
    auth_endpoints._login_history.clear()
    resp = await client.post("/api/v1/auth/setup", json={"username": USERNAME, "password": "Balance2026!"})
    assert resp.status_code == 200, resp.text


def test_the_list_is_the_file_its_notice_describes() -> None:
    entries = gzip.decompress(LIST.read_bytes()).decode("utf-8").splitlines()
    notice = NOTICE.read_text(encoding="utf-8")
    assert f"`{hashlib.sha256(LIST.read_bytes()).hexdigest()}`" in notice
    assert f"{len(entries):,}" in notice
    third_party = (REPO / "THIRD-PARTY-NOTICES.md").read_text(encoding="utf-8")
    assert "SecLists" in third_party and LIST.name in third_party
    # ASVS V6.2.4: at least the top 3,000 that the rest of the policy lets through.
    assert len({e for e in entries if len(e) >= MIN_PASSWORD_LENGTH}) >= 3000
    assert entries == [e.casefold() for e in entries]
