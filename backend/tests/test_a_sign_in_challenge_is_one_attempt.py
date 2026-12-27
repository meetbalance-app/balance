"""Every password step issues a challenge of its own, good for one sign-in (#1778).

The challenge between the password and the second factor was signed over the user and its second of
expiry alone, so two password steps inside one second received the same token, and the single-use
bookkeeping (`_claim_challenge`, keyed on the token) could not tell the two attempts apart. Each
challenge now carries a random nonce: two password steps in the same second give two tokens, and
each signs in once.
"""
from __future__ import annotations

import base64

import pytest
from httpx import AsyncClient

from app.api.v1.endpoints import auth as auth_endpoints
from app.core import pending_totp, security
from tests.test_auth_flow import PASSWORD, USERNAME, _complete_setup

NOW = 1_790_000_000.25


@pytest.fixture(autouse=True)
def _reset_login_state() -> None:
    auth_endpoints._login_history.clear()
    auth_endpoints._spent_challenges.clear()
    auth_endpoints._challenge_fail_counts.clear()


@pytest.fixture
def one_second(monkeypatch: pytest.MonkeyPatch) -> None:
    """The clock the challenge reads stands still: every step below happens in the same second."""
    monkeypatch.setattr(security, "_now_ts", lambda: NOW)


def test_two_challenges_signed_in_one_second_differ(one_second: None) -> None:
    first, second = security.sign_login_challenge(1, "stamp"), security.sign_login_challenge(1, "stamp")
    assert first != second
    assert security.verify_login_challenge(first) == (1, "stamp")
    assert security.verify_login_challenge(second) == (1, "stamp")


def test_a_challenge_without_a_nonce_is_refused(one_second: None) -> None:
    """The earlier shape, `user_id:expiry` under the same key, no longer verifies."""
    body = base64.urlsafe_b64encode(f"1:{int(NOW) + 300}".encode()).decode()
    assert security.verify_login_challenge(f"{body}.{security._challenge_sig(body)}") is None


def test_a_pending_authenticator_token_is_not_a_challenge(one_second: None) -> None:
    """The two tokens share a key; their shapes keep them apart, in both directions."""
    pending = pending_totp.sign_pending_totp(1, "session", "stamp", "JBSWY3DPEHPK3PXP")
    assert security.verify_login_challenge(pending) is None
    challenge = security.sign_login_challenge(1, "stamp")
    assert pending_totp.verify_pending_totp(challenge, user_id=1, session_stamp="session", stamp="stamp") is None


async def _password_step(client: AsyncClient) -> str:
    resp = await client.post("/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    challenge: str = resp.json()["challenge"]
    return challenge


async def _second_step(client: AsyncClient, challenge: str, recovery_code: str) -> int:
    resp = await client.post(
        "/api/v1/auth/login/totp", json={"challenge": challenge, "recovery_code": recovery_code}
    )
    return resp.status_code


@pytest.mark.asyncio
async def test_two_password_steps_in_one_second_are_two_attempts(
    client: AsyncClient, one_second: None
) -> None:
    _, recovery = await _complete_setup(client)
    first = await _password_step(client)
    second = await _password_step(client)
    assert first != second

    # Each signs in once; a second use of either is refused, whatever code it brings.
    assert await _second_step(client, first, recovery[0]) == 200
    assert await _second_step(client, first, recovery[1]) == 401
    assert await _second_step(client, second, recovery[1]) == 200
    assert await _second_step(client, second, recovery[2]) == 401
