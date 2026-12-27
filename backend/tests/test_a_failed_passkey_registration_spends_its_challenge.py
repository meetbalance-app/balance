"""#2125 — a failed passkey registration spends its challenge, as a passed one does.

The service deletes the challenge before it checks the attestation, and on a failed check the
registration endpoint rolled back, which put the row back: the challenge stood for the rest of its
five minutes, and a second attestation on it registered a passkey. That was the owner's decision
of 24 September 2026, made for a client retry that #1583 removed; on #1379 (5 October 2026) he
decided that a failed registration spends its challenge. A malformed credential, or a crafted
attestation statement the library refuses with a plain TypeError, escaped as a 500, past the
endpoint, and kept its challenge the same way.

Every ceremony is real: an ES256 key made in the test and an attestation built byte for byte as an
authenticator builds one, verified by the unmocked library through the routes.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable

import cbor2
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url

from app.api.v1.endpoints import auth as auth_endpoints
from app.core.config import get_settings
from tests.test_passkeys_answer_their_own_origin_and_take_a_separate_key import (
    OWN,
    RP_ID,
    _passkeys,
    _registration,
    _registration_options,
    _seed_passkey,
    _signed_in,
)

pytestmark = pytest.mark.asyncio

VERIFY = "/api/v1/auth/webauthn/register/verify"
KNOWN_ID = b"known-id"


@pytest.fixture(autouse=True)
def _installed_rp_id(monkeypatch: pytest.MonkeyPatch, db_session: AsyncSession) -> None:
    monkeypatch.setattr(get_settings(), "WEBAUTHN_RP_ID", RP_ID)
    monkeypatch.setattr(get_settings(), "WEBAUTHN_ORIGIN", "")
    auth_endpoints._login_history.clear()


def _challenge(options: dict[str, object]) -> str:
    body = options["options"]
    assert isinstance(body, dict)
    return str(body["challenge"])


def _for_another_site(challenge_b64: str) -> dict[str, object]:
    """A correct attestation in every byte but the RP ID hash, which names another site."""
    credential = _registration(
        ec.generate_private_key(ec.SECP256R1()),
        challenge_b64=challenge_b64,
        cred_id=b"wrong-site",
        origin=OWN,
    )
    response = credential["response"]
    assert isinstance(response, dict)
    attestation = cbor2.loads(base64url_to_bytes(response["attestationObject"]))
    attestation["authData"] = (
        hashlib.sha256(b"other.example").digest() + attestation["authData"][32:]
    )
    return {
        **credential,
        "response": {**response, "attestationObject": bytes_to_base64url(cbor2.dumps(attestation))},
    }


def _malformed(challenge_b64: str) -> dict[str, object]:
    """No rawId: the library's parser refuses it before any check (it escaped as a 500)."""
    credential = _for_another_site(challenge_b64)
    del credential["rawId"]
    return credential


def _packed_text_sig(challenge_b64: str) -> dict[str, object]:
    """Correct but for a packed statement whose signature is CBOR text: a plain TypeError."""
    credential = _registration(
        ec.generate_private_key(ec.SECP256R1()),
        challenge_b64=challenge_b64,
        cred_id=b"text-sig",
        origin=OWN,
    )
    response = credential["response"]
    assert isinstance(response, dict)
    attestation = cbor2.loads(base64url_to_bytes(response["attestationObject"]))
    attestation["fmt"], attestation["attStmt"] = "packed", {"alg": -7, "sig": "text"}
    return {
        **credential,
        "response": {**response, "attestationObject": bytes_to_base64url(cbor2.dumps(attestation))},
    }


def _known_id(challenge_b64: str) -> dict[str, object]:
    return _registration(
        ec.generate_private_key(ec.SECP256R1()),
        challenge_b64=challenge_b64,
        cred_id=KNOWN_ID,
        origin=OWN,
    )


@pytest.mark.parametrize(
    ("failing", "status"),
    [(_for_another_site, 400), (_malformed, 400), (_packed_text_sig, 400), (_known_id, 409)],
    ids=["wrong-attestation", "malformed-credential", "packed-text-sig", "known-credential-id"],
)
async def test_a_failed_registration_spends_its_challenge(
    client: AsyncClient,
    db_session: AsyncSession,
    failing: Callable[[str], dict[str, object]],
    status: int,
) -> None:
    """The issue's case: a failed registration, then a correct one on the same challenge."""
    secret, csrf = await _signed_in(client)
    await _seed_passkey(db_session, ec.generate_private_key(ec.SECP256R1()), KNOWN_ID)
    options = await _registration_options(client, secret, csrf, origin=OWN)
    challenge_b64 = _challenge(options)
    headers = {"X-CSRF-Token": csrf, "Origin": OWN}

    failed = await client.post(
        VERIFY,
        headers=headers,
        json={"challenge_id": options["challenge_id"], "credential": failing(challenge_b64)},
    )
    assert failed.status_code == status, failed.text

    correct = _registration(
        ec.generate_private_key(ec.SECP256R1()),
        challenge_b64=challenge_b64,
        cred_id=b"second-try",
        origin=OWN,
    )
    retried = await client.post(
        VERIFY, headers=headers, json={"challenge_id": options["challenge_id"], "credential": correct}
    )

    assert retried.status_code == 400, retried.text
    assert "challenge" in retried.json()["detail"]
    assert [row.credential_id for row in await _passkeys(db_session)] == [
        bytes_to_base64url(KNOWN_ID)
    ]


async def test_a_passed_registration_spends_its_challenge(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The other outcome, which already held: a second key on a challenge that registered one."""
    secret, csrf = await _signed_in(client)
    options = await _registration_options(client, secret, csrf, origin=OWN)
    challenge_b64 = _challenge(options)
    headers = {"X-CSRF-Token": csrf, "Origin": OWN}

    def _key(cred_id: bytes) -> dict[str, object]:
        return _registration(
            ec.generate_private_key(ec.SECP256R1()),
            challenge_b64=challenge_b64,
            cred_id=cred_id,
            origin=OWN,
        )

    first = await client.post(
        VERIFY, headers=headers, json={"challenge_id": options["challenge_id"], "credential": _key(b"first")}
    )
    assert first.status_code == 200, first.text
    second = await client.post(
        VERIFY, headers=headers, json={"challenge_id": options["challenge_id"], "credential": _key(b"second")}
    )

    assert second.status_code == 400, second.text
    assert [row.credential_id for row in await _passkeys(db_session)] == [bytes_to_base64url(b"first")]
