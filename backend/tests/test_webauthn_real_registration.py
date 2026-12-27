"""Real-verifier WebAuthn REGISTRATION — the half the suite never covered.

`test_webauthn_real_verifier.py` drives a genuine ES256 assertion through the unmocked verifier, so
the LOGIN path is honestly covered. Registration was not: the only `finish_registration` in the
whole suite was a stub in `test_auth_flow.py` returning a canned ``{"verified": True}``. No
attestation object was ever parsed, no COSE key ever decoded, no algorithm allowlist ever consulted.

THAT IS THE FUNCTION THE 3.0 MAJOR ACTUALLY CHANGED. `webauthn` went 2.7.1 → 3.0.0 as a bare
Dependabot merge (`a42b05b3`: pyproject + uv.lock, no code work), and its headline change is that
`default_supported_pub_key_algs` narrowed from nine algorithms to three — [EdDSA, ES256, RS256] —
with EdDSA now FIRST. That allowlist is enforced in `verify_registration_response`, and nowhere
else: `verify_authentication_response` has no algorithm parameter in either version. So the green
suite proved the login path survived the bump and proved nothing whatsoever about the path the
release moved. Issue #294 noticed the same shape from the other side.

Both algorithms are exercised. ES256 because it is what the existing test covers and what
authenticators produced before the reorder; Ed25519 because after it, a fresh platform authenticator
is the more likely to offer Ed25519 — the algorithm this app had no test for at all.

No WebAuthn implementation code is touched. `webauthn_service` is a STOP path and is driven exactly
as it ships.
"""

from __future__ import annotations

import hashlib
import json

import cbor2
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from webauthn.helpers import bytes_to_base64url

from app.models.auth import AuthUser, AuthWebAuthnCredential
from app.services import webauthn_service

pytestmark = pytest.mark.asyncio

RP_ID = "localhost"
ORIGIN = "http://localhost:3000"

# authenticatorData flag bits. UV is not optional here: `finish_registration` passes
# `require_user_verification=True`, so an authenticator that only reports UP is refused.
FLAG_UP = 0x01
FLAG_UV = 0x04
FLAG_AT = 0x40  # attested credential data present — without it there is no public key to store

# COSE_Key label values (RFC 8152). Spelled out rather than inlined: these integers ARE the
# contract with the library's decoder, and a wrong one fails as "unsupported key" three frames deep.
COSE_KTY, COSE_ALG, COSE_CRV, COSE_X, COSE_Y = 1, 3, -1, -2, -3
KTY_OKP, KTY_EC2 = 1, 2
ALG_ES256, ALG_EDDSA = -7, -8
CRV_P256, CRV_ED25519 = 1, 6


async def _seed_user(db: AsyncSession) -> AuthUser:
    user = AuthUser(username="owner", password_hash="dummy_hash")
    db.add(user)
    await db.flush()
    return user


def _cose_es256(priv: ec.EllipticCurvePrivateKey) -> bytes:
    nums = priv.public_key().public_numbers()
    return cbor2.dumps(
        {
            COSE_KTY: KTY_EC2,
            COSE_ALG: ALG_ES256,
            COSE_CRV: CRV_P256,
            COSE_X: nums.x.to_bytes(32, "big"),
            COSE_Y: nums.y.to_bytes(32, "big"),
        }
    )


def _cose_ed25519(priv: ed25519.Ed25519PrivateKey) -> bytes:
    raw = priv.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw
    )
    # OKP has no y coordinate — a five-entry map here is what "unsupported key" looks like.
    return cbor2.dumps({COSE_KTY: KTY_OKP, COSE_ALG: ALG_EDDSA, COSE_CRV: CRV_ED25519, COSE_X: raw})


def _attestation_object(cose_key: bytes, *, cred_id: bytes, flags: int, sign_count: int = 0) -> bytes:
    """A "none"-format attestationObject, byte-for-byte as an authenticator emits one.

    authData is a flat concatenation, and every length below is fixed by the spec rather than by
    us: rpIdHash 32, flags 1, signCount 4 big-endian, then — only when AT is set — aaguid 16,
    credentialIdLength 2 big-endian, the credential id, and the COSE public key.
    """
    auth_data = (
        hashlib.sha256(RP_ID.encode()).digest()
        + bytes([flags])
        + sign_count.to_bytes(4, "big")
        + b"\x00" * 16  # aaguid: all-zero is what a privacy-preserving authenticator reports
        + len(cred_id).to_bytes(2, "big")
        + cred_id
        + cose_key
    )
    return cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": auth_data})


def _registration_credential(
    cose_key: bytes,
    *,
    challenge_b64: str,
    cred_id: bytes,
    flags: int = FLAG_UP | FLAG_UV | FLAG_AT,
    client_data_type: str = "webauthn.create",
    origin: str = ORIGIN,
) -> dict[str, object]:
    client_data = json.dumps(
        {"type": client_data_type, "challenge": challenge_b64, "origin": origin},
        separators=(",", ":"),
    ).encode()
    cred_id_b64 = bytes_to_base64url(cred_id)
    return {
        "id": cred_id_b64,
        "rawId": cred_id_b64,
        "type": "public-key",
        "response": {
            "clientDataJSON": bytes_to_base64url(client_data),
            "attestationObject": bytes_to_base64url(
                _attestation_object(cose_key, cred_id=cred_id, flags=flags)
            ),
            "transports": ["internal"],
        },
        "clientExtensionResults": {},
    }


async def _begin(db: AsyncSession, user: AuthUser) -> tuple[str, str]:
    """Start a registration ceremony; return (challenge_id, base64url challenge)."""
    result = await webauthn_service.begin_registration(db, user=user, rp_id=RP_ID, origin=ORIGIN)
    return result["challenge_id"], result["options"]["challenge"]


async def test_a_real_es256_passkey_registers_and_is_stored(db_session: AsyncSession) -> None:
    """The whole chain unmocked: CBOR parse → authData parse → COSE decode → algorithm allowlist →
    the credential row. Every one of those was previously behind a stub returning `{"verified":
    True}`."""
    priv = ec.generate_private_key(ec.SECP256R1())
    user = await _seed_user(db_session)
    challenge_id, challenge_b64 = await _begin(db_session, user)
    cred_id = b"es256-registration-cred"

    result = await webauthn_service.finish_registration(
        db_session,
        user=user,
        challenge_id=challenge_id,
        credential=_registration_credential(
            _cose_es256(priv), challenge_b64=challenge_b64, cred_id=cred_id
        ),
    )

    assert result["verified"] is True
    # autoflush is off in the test session (conftest.py:99) and the service leaves the commit to
    # its route, so the pending row has to be flushed before it can be read back.
    await db_session.flush()
    stored = (
        await db_session.execute(
            select(AuthWebAuthnCredential).where(AuthWebAuthnCredential.user_id == user.id)
        )
    ).scalar_one()
    # The key came back through the library's own decoder, so this is the real round trip: what an
    # authenticator emitted is what a future assertion will be verified against.
    assert stored.credential_public_key == _cose_es256(priv)
    assert stored.credential_id == result["credential_id"]
    assert stored.transports == "internal"


async def test_a_real_ed25519_passkey_registers(db_session: AsyncSession) -> None:
    """THE ALGORITHM THE REORDER MADE LIKELY, and the one with no coverage at all.

    3.0 puts EdDSA first in `pubKeyCredParams`, so a fresh platform authenticator may now negotiate
    Ed25519 where 2.7.1 would have negotiated ES256. Storage is algorithm-agnostic by design; this
    is the test that proves it rather than assuming it."""
    priv = ed25519.Ed25519PrivateKey.generate()
    user = await _seed_user(db_session)
    challenge_id, challenge_b64 = await _begin(db_session, user)

    result = await webauthn_service.finish_registration(
        db_session,
        user=user,
        challenge_id=challenge_id,
        credential=_registration_credential(
            _cose_ed25519(priv), challenge_b64=challenge_b64, cred_id=b"ed25519-registration-cred"
        ),
    )

    assert result["verified"] is True
    # autoflush is off in the test session (conftest.py:99) and the service leaves the commit to
    # its route, so the pending row has to be flushed before it can be read back.
    await db_session.flush()
    stored = (
        await db_session.execute(
            select(AuthWebAuthnCredential).where(AuthWebAuthnCredential.user_id == user.id)
        )
    ).scalar_one()
    assert stored.credential_public_key == _cose_ed25519(priv)


async def test_registration_refuses_an_authenticator_that_skipped_user_verification(
    db_session: AsyncSession,
) -> None:
    """`finish_registration` passes `require_user_verification=True`, which is the whole point of
    demanding a platform authenticator with UV. Without this test that argument could be dropped and
    nothing would notice."""
    priv = ec.generate_private_key(ec.SECP256R1())
    user = await _seed_user(db_session)
    challenge_id, challenge_b64 = await _begin(db_session, user)

    with pytest.raises(ValueError, match="could not be verified"):
        await webauthn_service.finish_registration(
            db_session,
            user=user,
            challenge_id=challenge_id,
            credential=_registration_credential(
                _cose_es256(priv),
                challenge_b64=challenge_b64,
                cred_id=b"no-uv-cred",
                flags=FLAG_UP | FLAG_AT,  # user present, but never verified
            ),
        )


async def test_registration_refuses_a_wrong_challenge(db_session: AsyncSession) -> None:
    """Challenge binding on the REGISTRATION side. The login test pins the same property for
    assertions; a replayed registration is the one that would plant a key."""
    priv = ec.generate_private_key(ec.SECP256R1())
    user = await _seed_user(db_session)
    challenge_id, _ = await _begin(db_session, user)

    with pytest.raises(ValueError, match="could not be verified"):
        await webauthn_service.finish_registration(
            db_session,
            user=user,
            challenge_id=challenge_id,
            credential=_registration_credential(
                _cose_es256(priv),
                challenge_b64=bytes_to_base64url(b"not-the-real-challenge-000000000"),
                cred_id=b"wrong-challenge-cred",
            ),
        )


async def test_registration_refuses_an_assertion_shaped_client_data(
    db_session: AsyncSession,
) -> None:
    """`webauthn.get` is the LOGIN ceremony type. Accepting it here would let a replayed assertion
    stand in for a registration."""
    priv = ec.generate_private_key(ec.SECP256R1())
    user = await _seed_user(db_session)
    challenge_id, challenge_b64 = await _begin(db_session, user)

    with pytest.raises(ValueError, match="could not be verified"):
        await webauthn_service.finish_registration(
            db_session,
            user=user,
            challenge_id=challenge_id,
            credential=_registration_credential(
                _cose_es256(priv),
                challenge_b64=challenge_b64,
                cred_id=b"wrong-type-cred",
                client_data_type="webauthn.get",
            ),
        )


async def test_registration_refuses_a_foreign_origin(db_session: AsyncSession) -> None:
    """The origin check is what stops a page on another host from driving an enrolment."""
    priv = ec.generate_private_key(ec.SECP256R1())
    user = await _seed_user(db_session)
    challenge_id, challenge_b64 = await _begin(db_session, user)

    with pytest.raises(ValueError, match="could not be verified"):
        await webauthn_service.finish_registration(
            db_session,
            user=user,
            challenge_id=challenge_id,
            credential=_registration_credential(
                _cose_es256(priv),
                challenge_b64=challenge_b64,
                cred_id=b"foreign-origin-cred",
                origin="http://evil.invalid",
            ),
        )


async def test_a_challenge_cannot_be_used_twice(db_session: AsyncSession) -> None:
    """`_consume_challenge` is named for what it must do. If it ever stopped consuming, a captured
    registration payload would stay replayable for the challenge's whole TTL."""
    priv = ec.generate_private_key(ec.SECP256R1())
    user = await _seed_user(db_session)
    challenge_id, challenge_b64 = await _begin(db_session, user)
    credential = _registration_credential(
        _cose_es256(priv), challenge_b64=challenge_b64, cred_id=b"replay-cred"
    )

    await webauthn_service.finish_registration(
        db_session, user=user, challenge_id=challenge_id, credential=credential
    )

    with pytest.raises(ValueError):
        await webauthn_service.finish_registration(
            db_session, user=user, challenge_id=challenge_id, credential=credential
        )


async def test_registration_refuses_an_algorithm_the_3_0_default_dropped(
    db_session: AsyncSession,
) -> None:
    """THE NARROWING ITSELF, made observable.

    ES512 (-36) was in `default_supported_pub_key_algs` under webauthn 2.7.1 and is NOT under 3.0.0,
    which kept only [EdDSA, ES256, RS256]. This test therefore asserts a behaviour that CHANGED
    under the bare Dependabot bump — it would have failed before `a42b05b3` and passes after.

    That makes it the regression guard the bump never got: if a future version widens or narrows the
    default again, or if someone pins `supported_pub_key_algs` on one call site and not the other,
    this is the test that notices. Registration is the only ceremony where the allowlist is
    consulted at all, so it is the only place such a change can be caught."""
    priv = ec.generate_private_key(ec.SECP521R1())
    nums = priv.public_key().public_numbers()
    cose_es512 = cbor2.dumps(
        {
            COSE_KTY: KTY_EC2,
            COSE_ALG: -36,  # ES512 — a real algorithm, simply no longer in the default list
            COSE_CRV: 3,  # P-521
            COSE_X: nums.x.to_bytes(66, "big"),
            COSE_Y: nums.y.to_bytes(66, "big"),
        }
    )
    user = await _seed_user(db_session)
    challenge_id, challenge_b64 = await _begin(db_session, user)

    with pytest.raises(ValueError, match="could not be verified") as excinfo:
        await webauthn_service.finish_registration(
            db_session,
            user=user,
            challenge_id=challenge_id,
            credential=_registration_credential(
                cose_es512, challenge_b64=challenge_b64, cred_id=b"es512-cred"
            ),
        )

    # ASSERT THE CAUSE, not the wrapper. `finish_registration` flattens every library failure into
    # one "could not be verified", so matching that alone would also pass if this key were simply
    # malformed — the test would prove nothing about the allowlist it is named after. The library's
    # own message names the list it checked against.
    cause = str(excinfo.value.__cause__)
    assert "Unsupported credential public key alg" in cause, cause
    assert "-36" in cause, cause
