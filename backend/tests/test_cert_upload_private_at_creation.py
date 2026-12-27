"""The uploaded key file is private from the moment it exists (#1100).

The upload wrote the PEM with `write_bytes` and `chmod`'ed it to 0600 afterwards — the order the
repo refuses elsewhere (`local_files.py`: "a key file that is briefly world-readable is a key file
that leaked, and the window is not something a later chmod can close"). The mode now goes in the
`os.open` call. Measured two ways: with `os.chmod` made a no-op the file is STILL 0600, so the mode
came from creation and not from the repair; and `Path.write_bytes` is never asked to write under
the certificate directory at all.
"""

from __future__ import annotations

import io
import os
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from httpx import AsyncClient

from app.api.v1.endpoints import system as system_endpoint
from app.core import config as config_module
from app.core.config import get_settings

PEM = (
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


def _upload():
    return {"file": ("balance.pem", io.BytesIO(PEM.encode("utf-8")), "application/x-pem-file")}


@pytest.mark.asyncio
async def test_the_mode_comes_from_creation_not_from_a_later_chmod(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(os, "chmod", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(system_endpoint.os, "chmod", lambda *_args, **_kwargs: None)

    response = await client.post("/api/v1/system/cert", files=_upload())

    assert response.status_code == 200, response.text
    target = system_endpoint.CERTS_DIR / "balance.pem"
    assert (target.stat().st_mode & 0o777) == 0o600


@pytest.mark.asyncio
async def test_write_bytes_is_never_asked_to_write_a_key(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    certs = system_endpoint.CERTS_DIR
    real = Path.write_bytes

    def guarded(self: Path, data: bytes, *args: object, **kwargs: object) -> int:
        if certs in self.resolve().parents:
            raise AssertionError(f"write_bytes under the certificate directory: {self}")
        return real(self, data, *args, **kwargs)

    monkeypatch.setattr(Path, "write_bytes", guarded)

    response = await client.post("/api/v1/system/cert", files=_upload())

    assert response.status_code == 200, response.text
    assert (certs / "balance.pem").read_text(encoding="utf-8").startswith("-----BEGIN")
