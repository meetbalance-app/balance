"""An uploaded key that is not RSA is refused at upload, with the reason (#1106).

`_make_jwt` signs RS256 and nothing else, so an EC or Ed25519 key parses at upload — the check was
"does `load_pem_private_key` accept it" — and fails at the first bank call as a 502 with the
provider's text, indistinguishable from "the bank is down". The upload now says so, and an RSA
key still lands.
"""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, rsa
from httpx import AsyncClient

from app.api.v1.endpoints import system as system_endpoint
from app.core import config as config_module
from app.core.config import get_settings

pytestmark = pytest.mark.asyncio


def _pem(key: object) -> bytes:
    return key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )


@pytest.fixture(autouse=True)
def _isolate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_env = tmp_path / ".env"
    fake_env.write_text("SECRET_KEY=existing\nENABLE_BANKING_APP_ID=test-app-id\n", encoding="utf-8")
    certs = tmp_path / "certs"
    certs.mkdir()
    monkeypatch.setattr(system_endpoint, "ENV_FILE", fake_env)
    monkeypatch.setattr(system_endpoint, "CERTS_DIR", certs)
    monkeypatch.setattr(config_module, "BASE_DIR", tmp_path)
    object.__setattr__(get_settings(), "ENABLE_BANKING_CERT_PATH", certs / "balance.pem")


async def _upload(client: AsyncClient, pem: bytes):
    files = {"file": ("balance.pem", io.BytesIO(pem), "application/x-pem-file")}
    return await client.post("/api/v1/system/cert", files=files)


@pytest.mark.parametrize(
    "key",
    [
        ec.generate_private_key(ec.SECP256R1()),
        ed25519.Ed25519PrivateKey.generate(),
    ],
    ids=["ec", "ed25519"],
)
async def test_a_key_that_is_not_rsa_is_refused_with_the_reason(client: AsyncClient, key: object) -> None:
    response = await _upload(client, _pem(key))

    assert response.status_code == 422, response.text
    assert "RSA" in response.json()["detail"]["message"]
    assert not (system_endpoint.CERTS_DIR / "balance.pem").exists()


async def test_an_rsa_key_still_lands(client: AsyncClient) -> None:
    response = await _upload(client, _pem(rsa.generate_private_key(public_exponent=65537, key_size=2048)))

    assert response.status_code == 200, response.text
    assert (system_endpoint.CERTS_DIR / "balance.pem").exists()
