"""Real-verifier WebAuthn test — drives a passwordless assertion through the ACTUAL
``py_webauthn`` verifier, not a mock.

The other WebAuthn tests (`test_webauthn_service.py`) monkeypatch `verify_authentication_response`
away, so the signature check, RP-ID-hash check, challenge match and sign-count anti-replay were
never exercised (deferred-issues.md). This test mints a software
ES256 authenticator with `cryptography` + `cbor2`, seeds a passkey whose stored public key is the
matching COSE key, and runs the real `finish_login` roundtrip — proving the real verifier accepts a
valid assertion (advancing the sign counter) and rejects a tampered signature, a wrong challenge and
a replayed sign count. The replay case holds only while the service hands the verifier the STORED
count, so a spy on the real verifier records the count it was given.

No WebAuthn implementation code is touched — this only exercises the existing, unmodified verifier.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

import cbor2
import pytest
import webauthn
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from webauthn.helpers import bytes_to_base64url

from app.models.auth import AuthUser, AuthWebAuthnCredential
from app.services import webauthn_service

pytestmark = pytest.mark.asyncio

RP_ID = "localhost"
ORIGIN = "http://localhost:3000"
_CRED_ID = bytes_to_base64url(b"real-verifier-cred")


async def _seed_user(db: AsyncSession) -> AuthUser:
    user = AuthUser(username="owner", password_hash="dummy_hash")
    db.add(user)
    await db.flush()
    return user


def _cose_public_key(priv: ec.EllipticCurvePrivateKey) -> bytes:
    """Encode the P-256 public key as the COSE_Key (ES256) CBOR map py_webauthn stores/reads."""
    nums = priv.public_key().public_numbers()
    return cbor2.dumps(
        {1: 2, 3: -7, -1: 1, -2: nums.x.to_bytes(32, "big"), -3: nums.y.to_bytes(32, "big")}
    )


async def _seed_passkey(
    db: AsyncSession, user: AuthUser, priv: ec.EllipticCurvePrivateKey
) -> None:
    db.add(
        AuthWebAuthnCredential(
            user_id=user.id,
            credential_id=_CRED_ID,
            credential_public_key=_cose_public_key(priv),
            sign_count=0,
        )
    )
    await db.flush()


def _make_assertion(
    priv: ec.EllipticCurvePrivateKey,
    *,
    challenge_b64: str,
    sign_count: int = 1,
    tamper_signature: bool = False,
    flags: int = 0x05,
) -> dict[str, object]:
    """Produce a WebAuthn authentication credential the way a real authenticator would: build
    authenticatorData (UP|UV flags by default) + clientDataJSON, sign their concatenation with
    ES256."""
    rp_id_hash = hashlib.sha256(RP_ID.encode()).digest()
    # UP (0x01) | UV (0x04): user verification satisfied. BE (0x08) | BS (0x10): the backup flags.
    auth_data = rp_id_hash + bytes([flags]) + sign_count.to_bytes(4, "big")
    client_data = json.dumps(
        {"type": "webauthn.get", "challenge": challenge_b64, "origin": ORIGIN},
        separators=(",", ":"),
    ).encode()
    signature = priv.sign(auth_data + hashlib.sha256(client_data).digest(), ec.ECDSA(hashes.SHA256()))
    if tamper_signature:
        signature = signature[:-1] + bytes([signature[-1] ^ 0xFF])
    return {
        "id": _CRED_ID,
        "rawId": _CRED_ID,
        "type": "public-key",
        "response": {
            "clientDataJSON": bytes_to_base64url(client_data),
            "authenticatorData": bytes_to_base64url(auth_data),
            "signature": bytes_to_base64url(signature),
            "userHandle": None,
        },
        "clientExtensionResults": {},
    }


async def _begin(db: AsyncSession) -> tuple[str, str]:
    """Start a login ceremony; return (challenge_id, base64url challenge for clientDataJSON)."""
    result = await webauthn_service.begin_login(db, rp_id=RP_ID, origin=ORIGIN)
    return result["challenge_id"], result["options"]["challenge"]


async def test_real_verifier_accepts_valid_assertion_and_advances_sign_count(
    db_session: AsyncSession,
) -> None:
    priv = ec.generate_private_key(ec.SECP256R1())
    user = await _seed_user(db_session)
    await _seed_passkey(db_session, user, priv)

    challenge_id, challenge_b64 = await _begin(db_session)
    credential = _make_assertion(priv, challenge_b64=challenge_b64, sign_count=1)

    authed = await webauthn_service.finish_login(
        db_session, challenge_id=challenge_id, credential=credential
    )
    assert authed.id == user.id

    stored = (
        await db_session.execute(
            select(AuthWebAuthnCredential).where(AuthWebAuthnCredential.credential_id == _CRED_ID)
        )
    ).scalar_one()
    assert stored.sign_count == 1  # advanced 0 → 1 by the real verifier
    assert stored.last_used_at is not None


async def test_real_verifier_rejects_a_tampered_signature(db_session: AsyncSession) -> None:
    priv = ec.generate_private_key(ec.SECP256R1())
    user = await _seed_user(db_session)
    await _seed_passkey(db_session, user, priv)

    challenge_id, challenge_b64 = await _begin(db_session)
    credential = _make_assertion(priv, challenge_b64=challenge_b64, tamper_signature=True)

    with pytest.raises(ValueError, match="authentication failed"):
        await webauthn_service.finish_login(
            db_session, challenge_id=challenge_id, credential=credential
        )


async def test_real_verifier_rejects_a_wrong_challenge(db_session: AsyncSession) -> None:
    priv = ec.generate_private_key(ec.SECP256R1())
    user = await _seed_user(db_session)
    await _seed_passkey(db_session, user, priv)

    challenge_id, _ = await _begin(db_session)
    # Sign over a DIFFERENT challenge than the one the server stored → challenge mismatch.
    bogus_challenge = bytes_to_base64url(b"not-the-real-challenge-0000000000")
    credential = _make_assertion(priv, challenge_b64=bogus_challenge)

    with pytest.raises(ValueError, match="authentication failed"):
        await webauthn_service.finish_login(
            db_session, challenge_id=challenge_id, credential=credential
        )


async def _stored(db: AsyncSession) -> AuthWebAuthnCredential:
    return (
        await db.execute(
            select(AuthWebAuthnCredential).where(AuthWebAuthnCredential.credential_id == _CRED_ID)
        )
    ).scalar_one()


async def test_every_sign_in_stores_the_backup_state_the_authenticator_reports(
    db_session: AsyncSession,
) -> None:
    """The backup flags follow the passkey, not the day it was added (#1379).

    They were written at registration and never again, so a passkey a password manager synced
    afterwards still read "this device only" in Settings, and one whose sync was switched off still
    read "synced". Driven through the real verifier, with the flags in authenticatorData.
    """
    priv = ec.generate_private_key(ec.SECP256R1())
    user = await _seed_user(db_session)
    await _seed_passkey(db_session, user, priv)  # as registered: no device type, not backed up

    challenge_id, challenge_b64 = await _begin(db_session)
    synced = _make_assertion(priv, challenge_b64=challenge_b64, sign_count=1, flags=0x05 | 0x08 | 0x10)
    await webauthn_service.finish_login(db_session, challenge_id=challenge_id, credential=synced)
    stored = await _stored(db_session)
    assert (stored.device_type, stored.backed_up) == ("multi_device", True)

    challenge_id, challenge_b64 = await _begin(db_session)
    unsynced = _make_assertion(priv, challenge_b64=challenge_b64, sign_count=2, flags=0x05 | 0x08)
    await webauthn_service.finish_login(db_session, challenge_id=challenge_id, credential=unsynced)
    stored = await _stored(db_session)
    assert (stored.device_type, stored.backed_up) == ("multi_device", False)


async def test_a_malformed_assertion_is_a_failed_sign_in_not_a_crash(db_session: AsyncSession) -> None:
    """Any refusal from py_webauthn is a failed ceremony (#1379).

    Only ``InvalidAuthenticationResponse`` was caught. An assertion without its ``rawId`` raises
    ``InvalidJSONStructure`` (a sibling, not a subclass), which escaped the endpoint as a 500, past
    the handler that spends a failed ceremony's challenge.
    """
    priv = ec.generate_private_key(ec.SECP256R1())
    user = await _seed_user(db_session)
    await _seed_passkey(db_session, user, priv)
    challenge_id, _ = await _begin(db_session)

    with pytest.raises(ValueError, match="authentication failed"):
        await webauthn_service.finish_login(
            db_session, challenge_id=challenge_id, credential={"id": _CRED_ID}
        )


async def test_a_replayed_sign_count_is_refused_against_the_stored_count(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The sign-count anti-replay named above, driven end to end.

    py_webauthn refuses an assertion whose counter does not move past the one it is handed, so the
    check protects nothing unless the service hands it the count stored with the passkey. The spy
    wraps the real verifier and records that count; the second assertion repeats the counter the
    first one stored and is refused.
    """
    priv = ec.generate_private_key(ec.SECP256R1())
    user = await _seed_user(db_session)
    await _seed_passkey(db_session, user, priv)

    real_verify = webauthn.verify_authentication_response
    handed: list[int] = []

    def spy(**kwargs: Any) -> Any:
        handed.append(kwargs["credential_current_sign_count"])
        return real_verify(**kwargs)

    monkeypatch.setattr(webauthn, "verify_authentication_response", spy)

    challenge_id, challenge_b64 = await _begin(db_session)
    first = _make_assertion(priv, challenge_b64=challenge_b64, sign_count=5)
    await webauthn_service.finish_login(db_session, challenge_id=challenge_id, credential=first)
    assert (await _stored(db_session)).sign_count == 5

    challenge_id, challenge_b64 = await _begin(db_session)
    replay = _make_assertion(priv, challenge_b64=challenge_b64, sign_count=5)
    with pytest.raises(ValueError, match="authentication failed"):
        await webauthn_service.finish_login(db_session, challenge_id=challenge_id, credential=replay)

    assert handed == [0, 5], "the verifier is handed the count stored with the passkey"
    assert (await _stored(db_session)).sign_count == 5, "a refused replay moves no counter"
