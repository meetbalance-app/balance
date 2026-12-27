"""#2020 — a passkey ceremony answers only the dashboard's own origin, a known credential id is
refused, and a separate (roaming) key may be registered.

1. THE ORIGIN. Without `WEBAUTHN_ORIGIN` (the installer writes only `WEBAUTHN_RP_ID`) the expected
   origin was the `Origin` header the request itself carried, so a page on a subdomain of the RP ID
   that sent its own origin along with the options passed the ceremony: a passkey sign-in relayed
   from `https://evil.balance.example` opened a session. The host is now the RP ID's; only the port
   comes from the request.
2. A KNOWN ID. A registration whose credential id was already on the account replaced that row's
   key and set its counter to nought. It is refused with 409, and the row stays as it was.
3. A SEPARATE KEY. The options asked for a platform authenticator only, while the landing and the
   first-run guide promise hardware keys; the owner's decision of 4 October 2026 allows separate
   keys too. The app lock still offers the key this browser registered when it unlocks.

Every ceremony here is real: an ES256 key made in the test, an attestation and an assertion built
byte for byte as an authenticator builds them, verified by the unmocked library through the routes.
"""

from __future__ import annotations

import hashlib
import json

import cbor2
import pyotp
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request
from webauthn.helpers import bytes_to_base64url

from app.api.v1.endpoints import auth as auth_endpoints
from app.core.config import get_settings
from app.models.auth import AuthUser, AuthWebAuthnCredential
from app.services import webauthn_service
from tests.test_auth_flow import PASSWORD, _complete_setup

RP_ID = "balance.example"
OWN = "https://balance.example:3000"
FOREIGN = "https://evil.balance.example"

# authenticatorData flags: user present, user verified, attested credential data.
FLAG_UP, FLAG_UV, FLAG_AT = 0x01, 0x04, 0x40


@pytest.fixture(autouse=True)
def _installed_rp_id(monkeypatch: pytest.MonkeyPatch, db_session: AsyncSession) -> None:
    """What install.sh leaves: the RP ID written, the origin not. After `db_session`, whose reset
    builds the settings anew (`apply_db_overrides`)."""
    monkeypatch.setattr(get_settings(), "WEBAUTHN_RP_ID", RP_ID)
    monkeypatch.setattr(get_settings(), "WEBAUTHN_ORIGIN", "")
    auth_endpoints._login_history.clear()


# ── an authenticator, in software ─────────────────────────────────────────────────────────────


def _cose(priv: ec.EllipticCurvePrivateKey) -> bytes:
    nums = priv.public_key().public_numbers()
    return cbor2.dumps(
        {1: 2, 3: -7, -1: 1, -2: nums.x.to_bytes(32, "big"), -3: nums.y.to_bytes(32, "big")}
    )


def _client_data(kind: str, challenge_b64: str, origin: str) -> bytes:
    return json.dumps(
        {"type": kind, "challenge": challenge_b64, "origin": origin}, separators=(",", ":")
    ).encode()


def _registration(
    priv: ec.EllipticCurvePrivateKey,
    *,
    challenge_b64: str,
    cred_id: bytes,
    origin: str,
    transports: tuple[str, ...] = ("usb", "nfc"),
    attachment: str = "cross-platform",
) -> dict[str, object]:
    """A "none" attestation for RP_ID; by default the shape a USB or NFC key answers with."""
    auth_data = (
        hashlib.sha256(RP_ID.encode()).digest()
        + bytes([FLAG_UP | FLAG_UV | FLAG_AT])
        + (0).to_bytes(4, "big")
        + b"\x00" * 16
        + len(cred_id).to_bytes(2, "big")
        + cred_id
        + _cose(priv)
    )
    cred_id_b64 = bytes_to_base64url(cred_id)
    return {
        "id": cred_id_b64,
        "rawId": cred_id_b64,
        "type": "public-key",
        "authenticatorAttachment": attachment,
        "response": {
            "clientDataJSON": bytes_to_base64url(
                _client_data("webauthn.create", challenge_b64, origin)
            ),
            "attestationObject": bytes_to_base64url(
                cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": auth_data})
            ),
            "transports": list(transports),
        },
        "clientExtensionResults": {},
    }


def _assertion(
    priv: ec.EllipticCurvePrivateKey, *, challenge_b64: str, cred_id_b64: str, origin: str
) -> dict[str, object]:
    auth_data = hashlib.sha256(RP_ID.encode()).digest() + bytes([FLAG_UP | FLAG_UV]) + (1).to_bytes(4, "big")
    client_data = _client_data("webauthn.get", challenge_b64, origin)
    signature = priv.sign(auth_data + hashlib.sha256(client_data).digest(), ec.ECDSA(hashes.SHA256()))
    return {
        "id": cred_id_b64,
        "rawId": cred_id_b64,
        "type": "public-key",
        "response": {
            "clientDataJSON": bytes_to_base64url(client_data),
            "authenticatorData": bytes_to_base64url(auth_data),
            "signature": bytes_to_base64url(signature),
            "userHandle": None,
        },
        "clientExtensionResults": {},
    }


# ── the account, through the routes ───────────────────────────────────────────────────────────


async def _signed_in(client: AsyncClient) -> tuple[str, str]:
    """Set up and signed in; returns (TOTP secret, CSRF token). The setup spent the previous step."""
    secret, _ = await _complete_setup(client)
    return secret, (await client.get("/api/v1/auth/me")).json()["csrf_token"]


async def _registration_options(
    client: AsyncClient, secret: str, csrf: str, *, origin: str
) -> dict[str, object]:
    resp = await client.post(
        "/api/v1/auth/webauthn/register/options",
        headers={"X-CSRF-Token": csrf, "Origin": origin},
        json={"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now()},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _seed_passkey(
    db: AsyncSession, priv: ec.EllipticCurvePrivateKey, cred_id: bytes, *, sign_count: int = 0
) -> AuthWebAuthnCredential:
    user = (await db.execute(select(AuthUser))).scalar_one()
    row = AuthWebAuthnCredential(
        user_id=user.id,
        credential_id=bytes_to_base64url(cred_id),
        credential_public_key=_cose(priv),
        sign_count=sign_count,
    )
    db.add(row)
    await db.commit()
    return row


async def _passkeys(db: AsyncSession) -> list[AuthWebAuthnCredential]:
    db.expire_all()
    return list((await db.execute(select(AuthWebAuthnCredential))).scalars().all())


# ── 1. a ceremony from a foreign origin ───────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_passkey_sign_in_from_a_subdomain_page_is_refused(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The issue's case: the options asked for with the subdomain's own Origin, the assertion signed
    there for the RP ID the passkey belongs to, both relayed to the routes. No session comes back."""
    await _signed_in(client)
    priv = ec.generate_private_key(ec.SECP256R1())
    await _seed_passkey(db_session, priv, b"owners-passkey")
    client.cookies.clear()

    options = await client.post("/api/v1/auth/webauthn/login/options", headers={"Origin": FOREIGN})
    assert options.status_code == 200, options.text
    body = options.json()
    verify = await client.post(
        "/api/v1/auth/webauthn/login/verify",
        headers={"Origin": FOREIGN},
        json={
            "challenge_id": body["challenge_id"],
            "credential": _assertion(
                priv,
                challenge_b64=body["options"]["challenge"],
                cred_id_b64=bytes_to_base64url(b"owners-passkey"),
                origin=FOREIGN,
            ),
        },
    )

    assert verify.status_code == 401, verify.text
    assert "set-cookie" not in verify.headers


@pytest.mark.asyncio
async def test_a_registration_from_a_subdomain_page_is_refused(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    secret, csrf = await _signed_in(client)
    body = await _registration_options(client, secret, csrf, origin=FOREIGN)
    priv = ec.generate_private_key(ec.SECP256R1())

    verify = await client.post(
        "/api/v1/auth/webauthn/register/verify",
        headers={"X-CSRF-Token": csrf, "Origin": FOREIGN},
        json={
            "challenge_id": body["challenge_id"],
            "credential": _registration(
                priv, challenge_b64=body["options"]["challenge"], cred_id=b"planted", origin=FOREIGN
            ),
        },
    )

    assert verify.status_code == 400, verify.text
    assert await _passkeys(db_session) == []


@pytest.mark.asyncio
async def test_the_dashboards_own_origin_signs_in_on_its_port(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The other side of the refusal: the dashboard on the installer's port keeps its passkey."""
    await _signed_in(client)
    priv = ec.generate_private_key(ec.SECP256R1())
    await _seed_passkey(db_session, priv, b"owners-passkey")
    client.cookies.clear()

    options = (
        await client.post("/api/v1/auth/webauthn/login/options", headers={"Origin": OWN})
    ).json()
    verify = await client.post(
        "/api/v1/auth/webauthn/login/verify",
        headers={"Origin": OWN},
        json={
            "challenge_id": options["challenge_id"],
            "credential": _assertion(
                priv,
                challenge_b64=options["options"]["challenge"],
                cred_id_b64=bytes_to_base64url(b"owners-passkey"),
                origin=OWN,
            ),
        },
    )

    assert verify.status_code == 200, verify.text


def _req(**headers: str) -> Request:
    raw = [(k.replace("_", "-").encode(), v.encode()) for k, v in headers.items()]
    return Request(
        {
            "type": "http",
            "method": "POST",
            "scheme": "http",
            "path": "/",
            "headers": raw,
            "client": ("127.0.0.1", 12345),
            "server": ("test", 80),
            "query_string": b"",
        }
    )


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        # The host is the RP ID's whatever the Origin names; the port is the request's.
        ({"origin": FOREIGN}, "https://balance.example"),
        ({"origin": "https://evil.balance.example:3000"}, OWN),
        ({"origin": OWN}, OWN),
        # A browser never names the default port; one that does is the same origin.
        ({"origin": "https://balance.example:443"}, "https://balance.example"),
        # Plain http is no secure context for a passkey off a loopback name.
        ({"origin": "http://balance.example:3000"}, OWN),
        # No Origin header: the port of the host the trusted proxy says was addressed.
        ({"host": "127.0.0.1:8000", "x_forwarded_host": "balance.example:3000"}, OWN),
    ],
)
def test_the_expected_origin_is_the_rp_ids_host_with_the_requests_port(
    headers: dict[str, str], expected: str
) -> None:
    assert auth_endpoints._request_origin(_req(**headers)) == expected


def test_a_loopback_name_keeps_plain_http(monkeypatch: pytest.MonkeyPatch) -> None:
    """A browser allows a passkey on http://localhost, which is where the E2E stack runs."""
    monkeypatch.setattr(get_settings(), "WEBAUTHN_RP_ID", "")
    req = _req(host="127.0.0.1:8000", x_forwarded_host="localhost:3000", origin="http://localhost:3000")
    assert auth_endpoints._request_origin(req) == "http://localhost:3000"


def test_an_origin_the_operator_set_is_taken_as_written(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "WEBAUTHN_ORIGIN", "https://balance.example")
    assert auth_endpoints._request_origin(_req(origin=FOREIGN)) == "https://balance.example"


# ── 2. a known credential id ──────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_known_credential_id_is_refused_and_its_key_stays(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    secret, csrf = await _signed_in(client)
    first = ec.generate_private_key(ec.SECP256R1())
    await _seed_passkey(db_session, first, b"known-id", sign_count=7)
    body = await _registration_options(client, secret, csrf, origin=OWN)
    second = ec.generate_private_key(ec.SECP256R1())

    verify = await client.post(
        "/api/v1/auth/webauthn/register/verify",
        headers={"X-CSRF-Token": csrf, "Origin": OWN},
        json={
            "challenge_id": body["challenge_id"],
            "credential": _registration(
                second, challenge_b64=body["options"]["challenge"], cred_id=b"known-id", origin=OWN
            ),
        },
    )

    assert verify.status_code == 409, verify.text
    [row] = await _passkeys(db_session)
    assert row.credential_public_key == _cose(first)
    assert row.sign_count == 7


@pytest.mark.asyncio
async def test_the_service_refuses_a_known_id_of_the_same_account(db_session: AsyncSession) -> None:
    """The service half, without the route: the id was on this very account, which is the case that
    was overwritten (another account's id was already refused)."""
    user = AuthUser(username="owner", password_hash="dummy_hash")
    db_session.add(user)
    await db_session.flush()
    first = ec.generate_private_key(ec.SECP256R1())
    await _seed_passkey(db_session, first, b"known-id", sign_count=7)
    begun = await webauthn_service.begin_registration(db_session, user=user, rp_id=RP_ID, origin=OWN)
    options = begun["options"]
    assert isinstance(options, dict)

    with pytest.raises(ValueError, match="already registered"):
        await webauthn_service.finish_registration(
            db_session,
            user=user,
            challenge_id=str(begun["challenge_id"]),
            credential=_registration(
                ec.generate_private_key(ec.SECP256R1()),
                challenge_b64=options["challenge"],
                cred_id=b"known-id",
                origin=OWN,
            ),
        )
    [row] = await _passkeys(db_session)
    assert row.credential_public_key == _cose(first)
    assert row.sign_count == 7


# ── 3. a separate key ─────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_the_registration_options_ask_for_no_platform_authenticator(
    client: AsyncClient,
) -> None:
    secret, csrf = await _signed_in(client)
    selection = (await _registration_options(client, secret, csrf, origin=OWN))["options"][
        "authenticatorSelection"
    ]

    assert "authenticatorAttachment" not in selection, selection
    # What made it a passkey stays: discoverable, and verified by the authenticator.
    assert selection["residentKey"] == "required"
    assert selection["userVerification"] == "required"


@pytest.mark.asyncio
async def test_a_separate_key_registers_and_then_unlocks_the_app(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    secret, csrf = await _signed_in(client)
    body = await _registration_options(client, secret, csrf, origin=OWN)
    key = ec.generate_private_key(ec.SECP256R1())
    registered = await client.post(
        "/api/v1/auth/webauthn/register/verify",
        headers={"X-CSRF-Token": csrf, "Origin": OWN},
        json={
            "challenge_id": body["challenge_id"],
            "credential": _registration(
                key, challenge_b64=body["options"]["challenge"], cred_id=b"usb-key", origin=OWN
            ),
        },
    )
    assert registered.status_code == 200, registered.text
    cred_id = registered.json()["credential_id"]
    [row] = await _passkeys(db_session)
    assert row.transports == "nfc,usb"

    # The unlock offers the key this browser registered, as it did for a platform passkey.
    unlock = await client.post(
        "/api/v1/auth/webauthn/authenticate/options",
        headers={"X-CSRF-Token": csrf, "Origin": OWN},
        json={"credential_id": cred_id},
    )
    assert unlock.status_code == 200, unlock.text
    offered = unlock.json()["options"]["allowCredentials"]
    assert [(c["id"], sorted(c["transports"])) for c in offered] == [(cred_id, ["nfc", "usb"])]

    verify = await client.post(
        "/api/v1/auth/webauthn/authenticate/verify",
        headers={"X-CSRF-Token": csrf, "Origin": OWN},
        json={
            "challenge_id": unlock.json()["challenge_id"],
            "credential": _assertion(
                key,
                challenge_b64=unlock.json()["options"]["challenge"],
                cred_id_b64=cred_id,
                origin=OWN,
            ),
        },
    )
    assert verify.status_code == 200, verify.text
    assert verify.json()["verified"] is True
