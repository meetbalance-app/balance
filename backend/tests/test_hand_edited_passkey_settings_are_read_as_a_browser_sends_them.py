"""A hand-edited passkey origin or name is read as a browser sends it (#2146, item 4).

`_request_origin` returned `WEBAUTHN_ORIGIN` as written. A browser serialises its origin with the
scheme and host in lower case, no default port and no path, so `https://Balance.Example.com`, a
space around it or a slash behind it failed every ceremony, and an origin of only spaces counted as
one. And Settings -> System read `WEBAUTHN_RP_ID` unstripped where the ceremony strips and
lower-cases it (#2114): a name of only spaces showed as a configured passkey name and raised the
mismatch warning over passkeys that work. Both now read the settings as the ceremony does.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from webauthn.helpers import bytes_to_base64url

from app.api.v1.endpoints import auth as auth_endpoints
from app.core.config import get_settings
from tests.test_passkeys_answer_their_own_origin_and_take_a_separate_key import (
    OWN,
    RP_ID,
    _passkeys,
    _registration,
    _registration_options,
    _req,
    _signed_in,
)
from tests.test_system_connection import URL, _settings
from tests.test_system_connection import _passkeys as _passkeys_of_an_unfinished_setup

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _rp_id_written(monkeypatch: pytest.MonkeyPatch, db_session: AsyncSession) -> None:
    """After `db_session`, whose reset builds the settings anew."""
    monkeypatch.setattr(get_settings(), "WEBAUTHN_RP_ID", RP_ID)
    monkeypatch.setattr(get_settings(), "WEBAUTHN_ORIGIN", "")
    auth_endpoints._login_history.clear()


@pytest.fixture
def no_env_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """`.env` is a file of this test's own, empty: the connection screen reads the certificate there."""
    env = tmp_path / ".env"
    env.write_text("", encoding="utf-8")
    monkeypatch.setenv("BALANCE_ENV_FILE", str(env))
    yield


async def test_a_registration_passes_under_an_origin_with_capitals(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The issue's sentence: with the origin written with capitals a registration verifies."""
    monkeypatch.setattr(get_settings(), "WEBAUTHN_ORIGIN", "https://Balance.Example:3000")
    secret, csrf = await _signed_in(client)
    body = await _registration_options(client, secret, csrf, origin=OWN)
    options = body["options"]
    assert isinstance(options, dict)

    verify = await client.post(
        "/api/v1/auth/webauthn/register/verify",
        headers={"X-CSRF-Token": csrf, "Origin": OWN},
        json={
            "challenge_id": body["challenge_id"],
            "credential": _registration(
                ec.generate_private_key(ec.SECP256R1()),
                challenge_b64=str(options["challenge"]),
                cred_id=b"origin-capitals",
                origin=OWN,
            ),
        },
    )

    assert verify.status_code == 200, verify.text
    assert [row.credential_id for row in await _passkeys(db_session)] == [
        bytes_to_base64url(b"origin-capitals")
    ]


@pytest.mark.parametrize(
    ("written", "expected"),
    [
        ("https://Balance.Example:3000", OWN),
        ("  https://balance.example:3000  ", OWN),
        ("HTTPS://BALANCE.EXAMPLE:3000/", OWN),
        # A browser never names the default port.
        ("https://Balance.Example:443", "https://balance.example"),
        ("http://LocalHost:80", "http://localhost"),
        ("https://[2001:DB8::1]:3000", "https://[2001:db8::1]:3000"),
    ],
)
async def test_the_origin_is_read_as_a_browser_sends_it(
    monkeypatch: pytest.MonkeyPatch, written: str, expected: str
) -> None:
    monkeypatch.setattr(get_settings(), "WEBAUTHN_ORIGIN", written)
    assert auth_endpoints._request_origin(_req(origin=OWN)) == expected


async def test_an_origin_of_spaces_is_no_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    """Then the origin is built from the name and the request's port, as when none is written."""
    monkeypatch.setattr(get_settings(), "WEBAUTHN_ORIGIN", "   ")
    assert auth_endpoints._request_origin(_req(origin=OWN)) == OWN


async def test_a_name_of_spaces_is_no_name_on_the_connection_screen(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, no_env_file: None
) -> None:
    """The issue's sentence: a name of only spaces and one passkey give no name and no warning."""
    _settings(monkeypatch, proxies="127.0.0.1,::1", rp_id="   ")
    await _passkeys_of_an_unfinished_setup(db_session, 1)
    body = (await client.get(URL, headers={"X-Forwarded-Host": "balance.lan"})).json()
    assert body["passkey_name"] == ""
    assert body["passkey_name_mismatch"] is False
    assert body["visit_name"] == "balance.lan"


async def test_a_name_with_capitals_is_shown_as_the_ceremony_uses_it(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, no_env_file: None
) -> None:
    _settings(monkeypatch, proxies="127.0.0.1,::1", rp_id=" Balance.Example ")
    await _passkeys_of_an_unfinished_setup(db_session, 1)
    body = (await client.get(URL, headers={"X-Forwarded-Host": RP_ID})).json()
    assert body["passkey_name"] == RP_ID
    assert body["passkey_name_mismatch"] is False
