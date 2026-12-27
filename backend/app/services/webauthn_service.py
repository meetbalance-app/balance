from __future__ import annotations

import json
import logging
import secrets
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, cast

from sqlalchemy import CursorResult, delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.auth import (
    AuthUser,
    AuthWebAuthnChallenge,
    AuthWebAuthnCredential,
)

# The webauthn library (with its OpenSSL, ASN.1 and CBOR bindings, about 5 MiB) is imported in the
# functions that run a ceremony, not at every start: most starts see no passkey (#2291).
if TYPE_CHECKING:
    from webauthn.helpers.structs import AuthenticatorTransport, PublicKeyCredentialDescriptor

logger = logging.getLogger(__name__)

CHALLENGE_TTL_SECONDS = 300


class PasskeyAlreadyRegisteredError(ValueError):
    """A credential id already on record: refused, never written over (#2020)."""


def _utcnow() -> datetime:
    return datetime.now(tz=UTC).replace(tzinfo=None)


def _serialize_transports(transports: list[str] | None) -> str | None:
    if not transports:
        return None
    cleaned = sorted({item.strip() for item in transports if isinstance(item, str) and item.strip()})
    if not cleaned:
        return None
    return ",".join(cleaned)


def _deserialize_transports(raw: str | None) -> list[AuthenticatorTransport] | None:
    from webauthn.helpers.structs import AuthenticatorTransport

    if not raw:
        return None
    parsed: list[AuthenticatorTransport] = []
    for item in raw.split(","):
        value = item.strip()
        if not value:
            continue
        try:
            parsed.append(AuthenticatorTransport(value))
        except ValueError:
            continue
    return parsed or None


def _credential_id_from_payload(credential: dict[str, Any]) -> str:
    raw = credential.get("id")
    if not isinstance(raw, str) or not raw:
        raise ValueError("Missing passkey credential id.")
    return raw


async def _prune_expired_challenges(db: AsyncSession, user_id: int) -> None:
    await db.execute(
        delete(AuthWebAuthnChallenge).where(
            AuthWebAuthnChallenge.user_id == user_id,
            AuthWebAuthnChallenge.expires_at <= _utcnow(),
        )
    )


async def _create_challenge(
    db: AsyncSession,
    *,
    user_id: int,
    ceremony_type: str,
    challenge: bytes,
    rp_id: str,
    origin: str,
) -> AuthWebAuthnChallenge:
    from webauthn.helpers import bytes_to_base64url

    challenge_row = AuthWebAuthnChallenge(
        id=secrets.token_urlsafe(24),
        user_id=user_id,
        ceremony_type=ceremony_type,
        challenge=bytes_to_base64url(challenge),
        rp_id=rp_id,
        origin=origin,
        created_at=_utcnow(),
        expires_at=_utcnow() + timedelta(seconds=CHALLENGE_TTL_SECONDS),
    )
    db.add(challenge_row)
    await db.flush()
    return challenge_row


async def _consume_challenge(
    db: AsyncSession,
    *,
    user_id: int,
    challenge_id: str,
    ceremony_type: str,
) -> AuthWebAuthnChallenge:
    row = await db.get(AuthWebAuthnChallenge, challenge_id)
    if row is None:
        raise ValueError("WebAuthn challenge not found.")
    if row.user_id != user_id or row.ceremony_type != ceremony_type:
        await db.delete(row)
        await db.flush()
        raise ValueError("WebAuthn challenge does not match this session.")
    if row.expires_at <= _utcnow():
        await db.delete(row)
        await db.flush()
        raise ValueError("WebAuthn challenge expired.")
    # SPENT BY ONE CONDITIONAL DELETE (#1721): of two requests carrying one challenge, only the one
    # whose DELETE removed the row goes on. The row read above stays in hand, out of the session.
    spent = cast(
        CursorResult[Any],
        await db.execute(
            delete(AuthWebAuthnChallenge)
            .where(AuthWebAuthnChallenge.id == challenge_id)
            .execution_options(synchronize_session=False)
        ),
    )
    db.expunge(row)
    if spent.rowcount != 1:
        raise ValueError("WebAuthn challenge not found.")
    return row


async def discard_challenge(db: AsyncSession, challenge_id: str) -> None:
    """Spend the challenge of a ceremony that failed (#1379; a registration too since #2125).

    ``_consume_challenge`` deletes the row before the response is checked, but a failed check makes
    the endpoint roll back, and the rollback put the row back: the challenge stood for the rest of
    its five minutes, open to another try. Every verify endpoint calls this after its rollback, so a
    failure spends the challenge as surely as a success does.
    """
    await db.execute(delete(AuthWebAuthnChallenge).where(AuthWebAuthnChallenge.id == challenge_id))


async def begin_registration(
    db: AsyncSession,
    *,
    user: AuthUser,
    rp_id: str,
    origin: str,
) -> dict[str, object]:
    from webauthn import generate_registration_options, options_to_json
    from webauthn.helpers import base64url_to_bytes
    from webauthn.helpers.structs import (
        AuthenticatorSelectionCriteria,
        PublicKeyCredentialDescriptor,
        ResidentKeyRequirement,
        UserVerificationRequirement,
    )

    await _prune_expired_challenges(db, user.id)

    credentials = (
        await db.execute(
            select(AuthWebAuthnCredential).where(AuthWebAuthnCredential.user_id == user.id)
        )
    ).scalars().all()

    exclude_credentials: list[PublicKeyCredentialDescriptor] = []
    for stored in credentials:
        try:
            exclude_credentials.append(
                PublicKeyCredentialDescriptor(
                    id=base64url_to_bytes(stored.credential_id),
                    transports=_deserialize_transports(stored.transports),
                )
            )
        except Exception:
            # A stored credential id that won't decode is dropped from the exclude list;
            # log it (no secret material) so an operator can see a corrupt row.
            logger.warning("Skipping undecodable passkey credential id=%s (registration).", stored.id)
            continue

    challenge = secrets.token_bytes(32)
    options = generate_registration_options(
        rp_id=rp_id,
        rp_name="Balance",
        user_name=user.username,
        user_id=str(user.id).encode("utf-8"),
        user_display_name=user.username,
        challenge=challenge,
        timeout=60_000,
        # No attachment: a separate key (USB, NFC, a phone by QR code) registers too (#2020).
        authenticator_selection=AuthenticatorSelectionCriteria(
            # REQUIRED so the passkey is discoverable and signs in without allowCredentials.
            resident_key=ResidentKeyRequirement.REQUIRED,
            user_verification=UserVerificationRequirement.REQUIRED,
        ),
        exclude_credentials=exclude_credentials or None,
    )

    challenge_row = await _create_challenge(
        db,
        user_id=user.id,
        ceremony_type="registration",
        challenge=challenge,
        rp_id=rp_id,
        origin=origin,
    )

    return {
        "challenge_id": challenge_row.id,
        "options": json.loads(options_to_json(options)),
    }


async def finish_registration(
    db: AsyncSession,
    *,
    user: AuthUser,
    challenge_id: str,
    credential: dict[str, Any],
) -> dict[str, object]:
    from webauthn import verify_registration_response
    from webauthn.helpers import base64url_to_bytes, bytes_to_base64url

    challenge_row = await _consume_challenge(
        db,
        user_id=user.id,
        challenge_id=challenge_id,
        ceremony_type="registration",
    )

    try:
        verified = verify_registration_response(
            credential=credential,
            expected_challenge=base64url_to_bytes(challenge_row.challenge),
            expected_rp_id=challenge_row.rp_id,
            expected_origin=challenge_row.origin,
            require_user_verification=True,
        )
    except Exception as exc:
        # Any failure: a crafted attestation also raises a plain TypeError or KeyError (#2125).
        raise ValueError("Passkey registration could not be verified.") from exc

    credential_id = bytes_to_base64url(verified.credential_id)

    existing = (
        await db.execute(
            select(AuthWebAuthnCredential.id).where(
                AuthWebAuthnCredential.credential_id == credential_id
            )
        )
    ).first()
    if existing is not None:
        raise PasskeyAlreadyRegisteredError("This passkey is already registered.")

    transports: list[str] | None = None
    response_obj = credential.get("response")
    if isinstance(response_obj, dict):
        raw_transports = response_obj.get("transports")
        if isinstance(raw_transports, list):
            transports = [item for item in raw_transports if isinstance(item, str)]

    device_type_raw = getattr(verified, "credential_device_type", None)
    device_type: str | None = None
    if device_type_raw is not None:
        enum_value = getattr(device_type_raw, "value", None)
        device_type = str(enum_value if enum_value is not None else device_type_raw)

    # Two finishes at once both pass the check above; the unique id refuses the second here (#2114).
    try:
        async with db.begin_nested():
            db.add(
                AuthWebAuthnCredential(
                    user_id=user.id,
                    credential_id=credential_id,
                    credential_public_key=verified.credential_public_key,
                    sign_count=int(verified.sign_count),
                    transports=_serialize_transports(transports),
                    device_type=device_type,
                    backed_up=bool(getattr(verified, "credential_backed_up", False)),
                )
            )
    except IntegrityError as exc:
        raise PasskeyAlreadyRegisteredError("This passkey is already registered.") from exc

    return {
        "verified": True,
        "credential_id": credential_id,
    }


async def begin_authentication(
    db: AsyncSession,
    *,
    user: AuthUser,
    rp_id: str,
    origin: str,
    credential_id_hint: str | None,
) -> dict[str, object]:
    from webauthn import generate_authentication_options, options_to_json
    from webauthn.helpers import base64url_to_bytes
    from webauthn.helpers.structs import PublicKeyCredentialDescriptor, UserVerificationRequirement

    await _prune_expired_challenges(db, user.id)

    stored_credentials = (
        await db.execute(
            select(AuthWebAuthnCredential).where(AuthWebAuthnCredential.user_id == user.id)
        )
    ).scalars().all()
    if not stored_credentials:
        raise ValueError("No passkey registered for this account.")

    selected_credentials = stored_credentials
    if credential_id_hint:
        hinted = [c for c in stored_credentials if c.credential_id == credential_id_hint]
        if hinted:
            selected_credentials = hinted

    allow_credentials: list[PublicKeyCredentialDescriptor] = []
    for stored in selected_credentials:
        try:
            allow_credentials.append(
                PublicKeyCredentialDescriptor(
                    id=base64url_to_bytes(stored.credential_id),
                    transports=_deserialize_transports(stored.transports),
                )
            )
        except Exception:
            logger.warning("Skipping undecodable passkey credential id=%s (authentication).", stored.id)
            continue

    if not allow_credentials:
        raise ValueError("No usable passkey credential found.")

    challenge = secrets.token_bytes(32)
    options = generate_authentication_options(
        rp_id=rp_id,
        challenge=challenge,
        timeout=60_000,
        allow_credentials=allow_credentials,
        user_verification=UserVerificationRequirement.REQUIRED,
    )

    challenge_row = await _create_challenge(
        db,
        user_id=user.id,
        ceremony_type="authentication",
        challenge=challenge,
        rp_id=rp_id,
        origin=origin,
    )

    return {
        "challenge_id": challenge_row.id,
        "options": json.loads(options_to_json(options)),
    }


async def finish_authentication(
    db: AsyncSession,
    *,
    user: AuthUser,
    challenge_id: str,
    credential: dict[str, Any],
) -> dict[str, object]:
    from webauthn import verify_authentication_response
    from webauthn.helpers import base64url_to_bytes
    from webauthn.helpers.exceptions import WebAuthnException

    challenge_row = await _consume_challenge(
        db,
        user_id=user.id,
        challenge_id=challenge_id,
        ceremony_type="authentication",
    )

    credential_id = _credential_id_from_payload(credential)
    stored = (
        await db.execute(
            select(AuthWebAuthnCredential).where(
                AuthWebAuthnCredential.user_id == user.id,
                AuthWebAuthnCredential.credential_id == credential_id,
            )
        )
    ).scalar_one_or_none()
    if stored is None:
        raise ValueError("Unknown passkey credential.")

    try:
        verified = verify_authentication_response(
            credential=credential,
            expected_challenge=base64url_to_bytes(challenge_row.challenge),
            expected_rp_id=challenge_row.rp_id,
            expected_origin=challenge_row.origin,
            credential_public_key=stored.credential_public_key,
            credential_current_sign_count=stored.sign_count,
            require_user_verification=True,
        )
    except WebAuthnException as exc:
        # Every refusal, not only a bad signature: a malformed assertion (InvalidJSONStructure)
        # escaped as a 500, past the endpoint that spends a failed ceremony's challenge (#1379).
        raise ValueError("Passkey authentication failed.") from exc

    stored.sign_count = int(verified.new_sign_count)
    stored.last_used_at = _utcnow()
    # The backup flags follow the authenticator, not the day the passkey was added (#1379).
    stored.device_type = verified.credential_device_type.value
    stored.backed_up = verified.credential_backed_up

    return {
        "verified": True,
        "credential_id": credential_id,
    }


async def begin_login(
    db: AsyncSession,
    *,
    rp_id: str,
    origin: str,
) -> dict[str, object]:
    """Passwordless login: a discoverable-credential authentication challenge with no user
    context (empty allowCredentials, so the authenticator offers its resident passkey). User
    verification is required, so the authenticator's biometric/PIN is the second factor — a
    successful assertion is a complete two-factor login.
    """
    from webauthn import generate_authentication_options, options_to_json
    from webauthn.helpers.structs import UserVerificationRequirement

    # Single-user app: the one account owns any passkey.
    user = (await db.execute(select(AuthUser).limit(1))).scalar_one_or_none()
    if user is None:
        raise ValueError("No account is set up.")
    await _prune_expired_challenges(db, user.id)

    has_credential = (
        await db.execute(
            select(AuthWebAuthnCredential.id)
            .where(AuthWebAuthnCredential.user_id == user.id)
            .limit(1)
        )
    ).first() is not None
    if not has_credential:
        raise ValueError("No passkey registered for this account.")

    challenge = secrets.token_bytes(32)
    options = generate_authentication_options(
        rp_id=rp_id,
        challenge=challenge,
        timeout=60_000,
        user_verification=UserVerificationRequirement.REQUIRED,
    )
    challenge_row = await _create_challenge(
        db,
        user_id=user.id,
        # Reuse the existing "authentication" ceremony type (the DB CHECK constraint allows
        # only registration/authentication). A login is an authentication ceremony; the unique
        # challenge_id + the required passkey assertion keep the flows safely separate.
        ceremony_type="authentication",
        challenge=challenge,
        rp_id=rp_id,
        origin=origin,
    )
    return {
        "challenge_id": challenge_row.id,
        "options": json.loads(options_to_json(options)),
    }


async def finish_login(
    db: AsyncSession,
    *,
    challenge_id: str,
    credential: dict[str, Any],
) -> AuthUser:
    """Verify a passwordless-login assertion and return the authenticated user. Enforces user
    verification (so the passkey is a full 2-factor login) and the signature-counter advance
    (cloned-authenticator detection). The caller issues the session on success.
    """
    from webauthn import verify_authentication_response
    from webauthn.helpers import base64url_to_bytes
    from webauthn.helpers.exceptions import WebAuthnException

    credential_id = _credential_id_from_payload(credential)
    stored = (
        await db.execute(
            select(AuthWebAuthnCredential).where(
                AuthWebAuthnCredential.credential_id == credential_id
            )
        )
    ).scalar_one_or_none()
    if stored is None:
        raise ValueError("Unknown passkey credential.")

    challenge_row = await _consume_challenge(
        db,
        user_id=stored.user_id,
        challenge_id=challenge_id,
        ceremony_type="authentication",
    )

    try:
        verified = verify_authentication_response(
            credential=credential,
            expected_challenge=base64url_to_bytes(challenge_row.challenge),
            expected_rp_id=challenge_row.rp_id,
            expected_origin=challenge_row.origin,
            credential_public_key=stored.credential_public_key,
            credential_current_sign_count=stored.sign_count,
            require_user_verification=True,
        )
    except WebAuthnException as exc:
        raise ValueError("Passkey authentication failed.") from exc

    stored.sign_count = int(verified.new_sign_count)
    stored.last_used_at = _utcnow()
    stored.device_type = verified.credential_device_type.value
    stored.backed_up = verified.credential_backed_up

    user = await db.get(AuthUser, stored.user_id)
    if user is None:
        raise ValueError("Account not found.")
    return user
