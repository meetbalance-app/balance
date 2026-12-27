"""Behavioral tests for the WebAuthn service — previously the service logic
had zero coverage (the endpoint test mocked the whole service away). These exercise the real
challenge lifecycle, the passwordless-login guards, and the finish_login logic (sign_count
advance, user resolution, single-use/replay). The cryptographic assertion check itself is
py_webauthn's responsibility, so only that verify boundary is mocked — by a fake that records
what the service asked it, so the boundary is checked from our side."""
from __future__ import annotations

import types
from collections.abc import Callable

import pytest
import webauthn
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from webauthn.helpers import base64url_to_bytes
from webauthn.helpers.exceptions import InvalidAuthenticationResponse
from webauthn.helpers.structs import CredentialDeviceType

from app.models.auth import AuthUser, AuthWebAuthnChallenge, AuthWebAuthnCredential
from app.services import webauthn_service

pytestmark = pytest.mark.asyncio

RP_ID = "localhost"
ORIGIN = "http://localhost:3000"


async def _seed_user(db: AsyncSession) -> AuthUser:
    user = AuthUser(username="owner", password_hash="dummy_hash")
    db.add(user)
    await db.flush()
    return user


async def _seed_passkey(db: AsyncSession, user: AuthUser, credential_id: str = "cred_abc") -> None:
    db.add(
        AuthWebAuthnCredential(
            user_id=user.id, credential_id=credential_id,
            credential_public_key=b"\x01\x02", sign_count=5,
        )
    )
    await db.flush()


# ── begin_login guards ────────────────────────────────────────────────────────

async def test_begin_login_without_account_fails(db_session: AsyncSession) -> None:
    with pytest.raises(ValueError, match="account"):
        await webauthn_service.begin_login(db_session, rp_id=RP_ID, origin=ORIGIN)


async def test_begin_login_without_passkey_fails(db_session: AsyncSession) -> None:
    await _seed_user(db_session)
    with pytest.raises(ValueError, match="passkey"):
        await webauthn_service.begin_login(db_session, rp_id=RP_ID, origin=ORIGIN)


async def test_begin_login_returns_discoverable_uv_options(db_session: AsyncSession) -> None:
    user = await _seed_user(db_session)
    await _seed_passkey(db_session, user)

    result = await webauthn_service.begin_login(db_session, rp_id=RP_ID, origin=ORIGIN)
    options = result["options"]
    assert options["userVerification"] == "required"
    # Discoverable: no allowCredentials restriction, so the authenticator offers its passkey.
    assert not options.get("allowCredentials")
    # A single-use login challenge was stored (reuses the "authentication" ceremony type).
    challenge = await db_session.get(AuthWebAuthnChallenge, result["challenge_id"])
    assert challenge is not None and challenge.ceremony_type == "authentication"


# ── finish_login logic (verify boundary mocked) ───────────────────────────────

async def _new_login_challenge(db: AsyncSession, user: AuthUser) -> str:
    result = await webauthn_service.begin_login(db, rp_id=RP_ID, origin=ORIGIN)
    return result["challenge_id"]


async def _what_the_challenge_binds(db: AsyncSession, challenge_id: str) -> tuple[bytes, str, str]:
    """The challenge bytes, rp_id and origin the stored row holds — read BEFORE finish_login,
    which consumes the row."""
    row = await db.get(AuthWebAuthnChallenge, challenge_id)
    assert row is not None
    return base64url_to_bytes(row.challenge), row.rp_id, row.origin


def _recording_verifier(calls: list[dict[str, object]]) -> Callable[..., types.SimpleNamespace]:
    """py_webauthn's verifier, standing in — and KEEPING WHAT IT WAS ASKED.

    `lambda **_` stood here, which accepts anything: a finish_login that passed the wrong origin,
    dropped user verification or handed over a fresh counter went green, because the one boundary
    this file mocks was never looked at. The cryptography stays py_webauthn's (and
    `test_webauthn_real_verifier.py`'s); what the service passes INTO it is ours, and is checked.
    """

    def verify(**kwargs: object) -> types.SimpleNamespace:
        calls.append(kwargs)
        # A synced passkey, as an assertion reports it: backup-eligible and backed up (#1379).
        return types.SimpleNamespace(
            new_sign_count=9,
            credential_device_type=CredentialDeviceType.MULTI_DEVICE,
            credential_backed_up=True,
        )

    return verify


def _assert_asked_about(
    call: dict[str, object], challenge: bytes, rp_id: str, origin: str
) -> None:
    """The verifier was asked about THIS challenge and THIS passkey, with user verification."""
    assert call["expected_challenge"] == challenge
    assert call["expected_rp_id"] == rp_id == RP_ID
    assert call["expected_origin"] == origin == ORIGIN
    assert call["credential_public_key"] == b"\x01\x02"
    assert call["credential_current_sign_count"] == 5  # the stored count, so a regression is seen
    assert call["require_user_verification"] is True  # a passkey login is a full second factor


async def test_finish_login_unknown_credential_fails(db_session: AsyncSession) -> None:
    user = await _seed_user(db_session)
    await _seed_passkey(db_session, user)
    challenge_id = await _new_login_challenge(db_session, user)
    with pytest.raises(ValueError, match="Unknown passkey"):
        await webauthn_service.finish_login(
            db_session, challenge_id=challenge_id, credential={"id": "does_not_exist"}
        )


async def test_finish_login_success_advances_sign_count(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = await _seed_user(db_session)
    await _seed_passkey(db_session, user, credential_id="cred_abc")
    challenge_id = await _new_login_challenge(db_session, user)
    bound = await _what_the_challenge_binds(db_session, challenge_id)

    calls: list[dict[str, object]] = []
    monkeypatch.setattr(
        webauthn, "verify_authentication_response", _recording_verifier(calls)
    )
    result = await webauthn_service.finish_login(
        db_session, challenge_id=challenge_id, credential={"id": "cred_abc"}
    )
    assert result.id == user.id
    (call,) = calls
    _assert_asked_about(call, *bound)
    assert call["credential"] == {"id": "cred_abc"}

    stored = (
        await db_session.execute(
            select(AuthWebAuthnCredential).where(AuthWebAuthnCredential.credential_id == "cred_abc")
        )
    ).scalar_one()
    assert stored.sign_count == 9  # advanced from 5
    assert stored.last_used_at is not None


async def test_finish_login_challenge_is_single_use(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = await _seed_user(db_session)
    await _seed_passkey(db_session, user, credential_id="cred_abc")
    challenge_id = await _new_login_challenge(db_session, user)
    bound = await _what_the_challenge_binds(db_session, challenge_id)
    calls: list[dict[str, object]] = []
    monkeypatch.setattr(
        webauthn, "verify_authentication_response", _recording_verifier(calls)
    )
    await webauthn_service.finish_login(
        db_session, challenge_id=challenge_id, credential={"id": "cred_abc"}
    )
    _assert_asked_about(calls[0], *bound)
    # Replaying the same challenge is rejected — it was consumed.
    with pytest.raises(ValueError, match="challenge"):
        await webauthn_service.finish_login(
            db_session, challenge_id=challenge_id, credential={"id": "cred_abc"}
        )
    # Refused before the verifier: a replay never gets as far as a signature check.
    assert len(calls) == 1


async def test_finish_login_rejects_failed_assertion(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = await _seed_user(db_session)
    await _seed_passkey(db_session, user, credential_id="cred_abc")
    challenge_id = await _new_login_challenge(db_session, user)

    def _raise(**_: object) -> None:
        raise InvalidAuthenticationResponse("counter regression / tampered")

    monkeypatch.setattr(webauthn, "verify_authentication_response", _raise)
    with pytest.raises(ValueError, match="authentication failed"):
        await webauthn_service.finish_login(
            db_session, challenge_id=challenge_id, credential={"id": "cred_abc"}
        )


async def test_an_unlock_stores_the_backup_state_it_was_given(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The unlock path refreshes the backup flags as the sign-in does (#1379).

    Seeded as registration left it — no device type, not backed up — and asserted as a synced
    passkey reports itself: the stored flags follow the assertion, not the day it was added.
    """
    user = await _seed_user(db_session)
    await _seed_passkey(db_session, user, credential_id="cred_abc")
    begun = await webauthn_service.begin_authentication(
        db_session, user=user, rp_id=RP_ID, origin=ORIGIN, credential_id_hint=None
    )
    monkeypatch.setattr(
        webauthn, "verify_authentication_response", _recording_verifier([])
    )
    await webauthn_service.finish_authentication(
        db_session, user=user, challenge_id=str(begun["challenge_id"]), credential={"id": "cred_abc"}
    )

    stored = (
        await db_session.execute(
            select(AuthWebAuthnCredential).where(AuthWebAuthnCredential.credential_id == "cred_abc")
        )
    ).scalar_one()
    assert (stored.device_type, stored.backed_up) == ("multi_device", True)
