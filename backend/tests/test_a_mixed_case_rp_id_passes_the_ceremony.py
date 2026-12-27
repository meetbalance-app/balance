"""#2114, item 4 — a passkey name written with capitals still passes the ceremony.

`_request_rp_id` returned `WEBAUTHN_RP_ID` as written, and `_request_origin` builds the expected
origin from it. A browser sends its origin in lower case and hashes the RP ID it was given, so
`Balance.Example.com` in `.env` failed every ceremony: the origin check and the RP ID hash both
compared against the capitals. A host name is case-insensitive; the setting is read lower-cased and
without the spaces around it.
"""

from __future__ import annotations

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from webauthn.helpers import bytes_to_base64url

from app.api.v1.endpoints import auth as auth_endpoints
from app.core.config import get_settings
from tests.test_passkeys_answer_their_own_origin_and_take_a_separate_key import (
    OWN,
    _passkeys,
    _registration,
    _registration_options,
    _req,
    _signed_in,
)

pytestmark = pytest.mark.asyncio

AS_WRITTEN = " Balance.Example "  # what the helpers' authenticator signs for: balance.example


@pytest.fixture(autouse=True)
def _rp_id_with_capitals(monkeypatch: pytest.MonkeyPatch, db_session: AsyncSession) -> None:
    monkeypatch.setattr(get_settings(), "WEBAUTHN_RP_ID", AS_WRITTEN)
    monkeypatch.setattr(get_settings(), "WEBAUTHN_ORIGIN", "")
    auth_endpoints._login_history.clear()


async def test_the_issue_s_name_gives_a_lower_case_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "WEBAUTHN_RP_ID", "Balance.Example.com")
    request = _req(origin="https://balance.example.com")
    assert auth_endpoints._request_origin(request) == "https://balance.example.com"
    assert auth_endpoints._request_rp_id(request) == "balance.example.com"


async def test_a_registration_passes_under_a_name_with_capitals(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    secret, csrf = await _signed_in(client)
    body = await _registration_options(client, secret, csrf, origin=OWN)
    options = body["options"]
    assert isinstance(options, dict)
    assert options["rp"]["id"] == "balance.example"

    verify = await client.post(
        "/api/v1/auth/webauthn/register/verify",
        headers={"X-CSRF-Token": csrf, "Origin": OWN},
        json={
            "challenge_id": body["challenge_id"],
            "credential": _registration(
                ec.generate_private_key(ec.SECP256R1()),
                challenge_b64=str(options["challenge"]),
                cred_id=b"capitals",
                origin=OWN,
            ),
        },
    )

    assert verify.status_code == 200, verify.text
    assert [row.credential_id for row in await _passkeys(db_session)] == [
        bytes_to_base64url(b"capitals")
    ]
