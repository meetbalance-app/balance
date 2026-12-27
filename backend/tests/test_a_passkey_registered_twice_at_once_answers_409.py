"""#2114, item 3 — two registrations of one credential at once: the second answers 409, not a crash.

`finish_registration` refuses a credential id already on record by reading for it first, then adds
the row. Two finishes running at once both read before either wrote, both passed the check, and
the unique credential id made the second one's commit fail with an IntegrityError: no refusal of
its own, the challenge put back by the rollback, and a generic answer. The insert is now flushed in
a savepoint, and a unique-id conflict there is the same refusal the check gives.

The race is staged by making the check miss a row that is on record, which is what the second of
the two finishes sees: the other one's row committed between its check and its insert. The
ceremonies are real, as in the tests these helpers come from.
"""

from __future__ import annotations

from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from httpx import AsyncClient
from sqlalchemy import false
from sqlalchemy.ext.asyncio import AsyncSession
from webauthn.helpers import bytes_to_base64url

from app.api.v1.endpoints import auth as auth_endpoints
from app.core.config import get_settings
from app.models.auth import AuthUser, AuthWebAuthnCredential
from app.services import webauthn_service
from tests.test_passkeys_answer_their_own_origin_and_take_a_separate_key import (
    OWN,
    RP_ID,
    _cose,
    _passkeys,
    _registration,
    _registration_options,
    _seed_passkey,
    _signed_in,
)

pytestmark = pytest.mark.asyncio

TWIN_ID = b"registered-twice"


@pytest.fixture(autouse=True)
def _installed_rp_id(monkeypatch: pytest.MonkeyPatch, db_session: AsyncSession) -> None:
    monkeypatch.setattr(get_settings(), "WEBAUTHN_RP_ID", RP_ID)
    monkeypatch.setattr(get_settings(), "WEBAUTHN_ORIGIN", "")
    auth_endpoints._login_history.clear()


@pytest.fixture
def check_misses_the_twin(monkeypatch: pytest.MonkeyPatch) -> None:
    """The existence check reads before the other finish's row landed: it finds nothing."""
    real_select = webauthn_service.select

    def _select(*columns: Any) -> Any:
        statement = real_select(*columns)
        if len(columns) == 1 and columns[0] is AuthWebAuthnCredential.id:
            return statement.where(false())
        return statement

    monkeypatch.setattr(webauthn_service, "select", _select)


async def test_the_service_refuses_the_second_of_two_at_once(
    db_session: AsyncSession, check_misses_the_twin: None
) -> None:
    user = AuthUser(username="owner", password_hash="dummy_hash")
    db_session.add(user)
    await db_session.flush()
    twin = ec.generate_private_key(ec.SECP256R1())
    await _seed_passkey(db_session, twin, TWIN_ID, sign_count=3)
    begun = await webauthn_service.begin_registration(db_session, user=user, rp_id=RP_ID, origin=OWN)
    options = begun["options"]
    assert isinstance(options, dict)

    with pytest.raises(webauthn_service.PasskeyAlreadyRegisteredError):
        await webauthn_service.finish_registration(
            db_session,
            user=user,
            challenge_id=str(begun["challenge_id"]),
            credential=_registration(
                ec.generate_private_key(ec.SECP256R1()),
                challenge_b64=options["challenge"],
                cred_id=TWIN_ID,
                origin=OWN,
            ),
        )
    # The session is still usable for the endpoint's own rollback and audit.
    await db_session.rollback()
    [row] = await _passkeys(db_session)
    assert row.credential_public_key == _cose(twin)
    assert row.sign_count == 3


async def test_the_route_answers_409_and_spends_the_challenge(
    client: AsyncClient, db_session: AsyncSession, check_misses_the_twin: None
) -> None:
    secret, csrf = await _signed_in(client)
    twin = ec.generate_private_key(ec.SECP256R1())
    await _seed_passkey(db_session, twin, TWIN_ID, sign_count=3)
    body = await _registration_options(client, secret, csrf, origin=OWN)
    headers = {"X-CSRF-Token": csrf, "Origin": OWN}
    options = body["options"]
    assert isinstance(options, dict)
    challenge_b64 = str(options["challenge"])

    verify = await client.post(
        "/api/v1/auth/webauthn/register/verify",
        headers=headers,
        json={
            "challenge_id": body["challenge_id"],
            "credential": _registration(
                ec.generate_private_key(ec.SECP256R1()),
                challenge_b64=challenge_b64,
                cred_id=TWIN_ID,
                origin=OWN,
            ),
        },
    )

    assert verify.status_code == 409, verify.text
    assert verify.json()["detail"] == "This passkey is already registered."
    [row] = await _passkeys(db_session)
    assert row.credential_public_key == _cose(twin)
    assert row.sign_count == 3
    # The refusal spent the challenge, as every failed registration does (#2125).
    retried = await client.post(
        "/api/v1/auth/webauthn/register/verify",
        headers=headers,
        json={
            "challenge_id": body["challenge_id"],
            "credential": _registration(
                ec.generate_private_key(ec.SECP256R1()),
                challenge_b64=challenge_b64,
                cred_id=b"second-try",
                origin=OWN,
            ),
        },
    )
    assert retried.status_code == 400, retried.text
    assert [r.credential_id for r in await _passkeys(db_session)] == [bytes_to_base64url(TWIN_ID)]
