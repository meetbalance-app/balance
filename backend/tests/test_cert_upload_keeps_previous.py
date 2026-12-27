"""A certificate upload keeps the key it replaces (#1097).

The upload goes out the moment a file is chosen — the screen has no Save button — and it used to
`os.replace` the new PEM over the working one with nothing left to go back to. `.env` gets a copy
before every rewrite; the key did not. Now the previous PEM is renamed to `<name>.prev-<stamp>`
beside it, 0600 as it was, and the newest three of those are kept.
"""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from httpx import AsyncClient

from app.api.v1.endpoints import system as system_endpoint
from app.core import config as config_module
from app.core.config import get_settings


def _pem() -> str:
    return (
        rsa.generate_private_key(public_exponent=65537, key_size=2048)
        .private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
        .decode("utf-8")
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


async def _upload(client: AsyncClient, pem: str) -> None:
    files = {"file": ("balance.pem", io.BytesIO(pem.encode("utf-8")), "application/x-pem-file")}
    response = await client.post("/api/v1/system/cert", files=files)
    assert response.status_code == 200, response.text


@pytest.mark.asyncio
async def test_the_second_upload_leaves_the_first_key_beside_it(client: AsyncClient) -> None:
    first, second = _pem(), _pem()
    await _upload(client, first)
    await _upload(client, second)

    certs = system_endpoint.CERTS_DIR
    previous = sorted(certs.glob("balance.pem.prev-*"))
    assert len(previous) == 1
    assert previous[0].read_text(encoding="utf-8") == first
    assert (previous[0].stat().st_mode & 0o777) == 0o600
    assert (certs / "balance.pem").read_text(encoding="utf-8") == second


@pytest.mark.asyncio
async def test_the_first_upload_has_nothing_to_keep(client: AsyncClient) -> None:
    await _upload(client, _pem())
    assert list(system_endpoint.CERTS_DIR.glob("balance.pem.prev-*")) == []


@pytest.mark.asyncio
async def test_the_ring_holds_the_newest_three(client: AsyncClient) -> None:
    pems = [_pem() for _ in range(5)]
    for pem in pems:
        await _upload(client, pem)

    previous = sorted(system_endpoint.CERTS_DIR.glob("balance.pem.prev-*"))
    assert len(previous) == system_endpoint.PEM_PREVIOUS_KEEP == 3
    # The stamp sorts chronologically, so the oldest kept copy is the second upload: the first
    # was pruned when the fifth arrived.
    assert [p.read_text(encoding="utf-8") for p in previous] == pems[1:4]
