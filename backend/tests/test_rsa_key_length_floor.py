"""An RSA key shorter than 2048 bits is refused at upload and not used when it is loaded (#1791).

The upload checked that the key parses and is RSA (#1106), not how long it is, and the client signed
with whatever the file held. 2048 bits is the floor now, in both places: the upload answers 422 with
the reason and stores nothing, and a shorter key already in place (uploaded before, or copied by
hand) is refused where the client loads it, with one log line and no signature, the way a missing
key file is (#1099).
"""

from __future__ import annotations

import io
import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from httpx import AsyncClient

from app.api.v1.endpoints import system as system_endpoint
from app.core import config as config_module
from app.core.config import get_settings
from app.services import enable_banking
from app.services.enable_banking import EnableBankingCertError, EnableBankingClient


def _pem(bits: int) -> bytes:
    return rsa.generate_private_key(public_exponent=65537, key_size=bits).private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )


@pytest.fixture(scope="module")
def short_key() -> bytes:
    return _pem(1024)


@pytest.fixture(scope="module")
def floor_key() -> bytes:
    return _pem(2048)


@pytest.fixture
def cert_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """The settings' key path, and the upload's `.env` and certificate directory, all under tmp."""
    fake_env = tmp_path / ".env"
    fake_env.write_text("SECRET_KEY=existing\nENABLE_BANKING_APP_ID=test-app-id\n", encoding="utf-8")
    certs = tmp_path / "certs"
    certs.mkdir()
    monkeypatch.setattr(system_endpoint, "ENV_FILE", fake_env)
    monkeypatch.setattr(system_endpoint, "CERTS_DIR", certs)
    monkeypatch.setattr(config_module, "BASE_DIR", tmp_path)
    settings = get_settings()
    previous = settings.ENABLE_BANKING_CERT_PATH
    path = certs / "balance.pem"
    object.__setattr__(settings, "ENABLE_BANKING_CERT_PATH", path)
    yield path
    object.__setattr__(settings, "ENABLE_BANKING_CERT_PATH", previous)


async def _upload(client: AsyncClient, pem: bytes) -> Any:
    files = {"file": ("balance.pem", io.BytesIO(pem), "application/x-pem-file")}
    return await client.post("/api/v1/system/cert", files=files)


# ── At upload ─────────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_1024_bit_key_is_refused_at_upload_and_not_stored(
    client: AsyncClient, cert_path: Path, short_key: bytes
) -> None:
    response = await _upload(client, short_key)

    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert detail["code"] == "cert.key_too_short"  # the settings section's sentence for it (#1794)
    assert "1024" in detail["message"]
    assert "2048" in detail["message"]
    assert not cert_path.exists()


@pytest.mark.asyncio
async def test_a_2048_bit_key_is_accepted_at_upload(
    client: AsyncClient, cert_path: Path, floor_key: bytes
) -> None:
    response = await _upload(client, floor_key)

    assert response.status_code == 200, response.text
    assert cert_path.read_bytes() == floor_key


# ── When the client loads it ──────────────────────────────────────────────────────────────────


def test_a_1024_bit_key_in_place_is_refused_when_loaded_and_never_signs(
    cert_path: Path, short_key: bytes, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    signed: list[int] = []  # one entry per signature; never the token, which would print on a failure
    real_encode = enable_banking.jwt.encode

    def counted(*args: Any, **kwargs: Any) -> str:
        signed.append(1)
        return real_encode(*args, **kwargs)

    monkeypatch.setattr(enable_banking.jwt, "encode", counted)
    cert_path.write_bytes(short_key)

    with (
        caplog.at_level(logging.WARNING, logger=enable_banking.__name__),
        pytest.raises(EnableBankingCertError) as caught,
    ):
        EnableBankingClient()

    assert "1024" in str(caught.value)
    assert "2048" in str(caught.value)
    assert "Settings" in str(caught.value)
    refusals = [r for r in caplog.records if r.name == enable_banking.__name__]
    assert len(refusals) == 1
    assert "1024" in refusals[0].getMessage()

    # The one path every signature takes refuses it too, whoever calls it.
    with pytest.raises(EnableBankingCertError):
        enable_banking._make_jwt("app-1791", short_key)
    assert signed == []


def test_a_2048_bit_key_in_place_loads_and_signs(cert_path: Path, floor_key: bytes) -> None:
    cert_path.write_bytes(floor_key)

    client = EnableBankingClient()

    assert client._headers()["Authorization"].startswith("Bearer ")


@pytest.mark.asyncio
async def test_the_test_call_says_why_before_it_reaches_the_bank(
    client: AsyncClient, cert_path: Path, short_key: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    # `list-aspsps` is the "Test the key" call: it reads the key before the handler runs (#1099),
    # so a key too short to use is a 400 with the sentence, not a provider error. The bank is a
    # stub: a key that got past the load must not reach the real one from a test.
    asked: list[str] = []

    async def bank(self: EnableBankingClient, path: str, **params: Any) -> Any:
        asked.append(path)
        return {"aspsps": []}

    monkeypatch.setattr(EnableBankingClient, "_get", bank)
    cert_path.write_bytes(short_key)

    response = await client.get("/api/v1/sync/list-aspsps?country=NL")

    assert asked == []
    assert response.status_code == 400, response.text
    detail = response.json()["detail"]
    assert detail["code"] == "sync.cert_missing"
    assert "2048" in detail["message"]
