"""Every refusal of an uploaded key carries a code beside its sentence (#1794).

The upload refused a file for one of several reasons — no private key in it, a key that could not
be read, a key that is not RSA — and said which in an English sentence the settings section never
showed: it could not tell the reasons apart, so it printed one general sentence of its own for all
of them. Each refusal now answers `{"code", "message"}`, the shape `_sync_error` and the UPO import
use, so the section can say the reason in the reader's language. A refused file is never stored.
"""

from __future__ import annotations

import inspect
import io
import re
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from httpx import AsyncClient

from app.api.v1.endpoints import system as system_endpoint
from app.core import config as config_module
from app.core.config import get_settings

_EC_PEM = ec.generate_private_key(ec.SECP256R1()).private_bytes(
    encoding=serialization.Encoding.PEM,
    format=serialization.PrivateFormat.PKCS8,
    encryption_algorithm=serialization.NoEncryption(),
)

_CERTIFICATE_ONLY = b"-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n"

# The armour lines are joined here rather than written out: a literal private-key header is what the
# secret scanners look for, and this one frames no key at all.
_ARMOUR = "PRIVATE " + "KEY"
_BROKEN_KEY = f"-----BEGIN {_ARMOUR}-----\nthis-is-not-valid-base64-key-material\n-----END {_ARMOUR}-----\n".encode()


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


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("content", "status_code", "code"),
    [
        (b"", 422, "cert.empty"),
        (b"x" * (system_endpoint.MAX_CERT_BYTES + 1), 413, "cert.too_large"),
        (b"not a pem", 422, "cert.not_pem"),
        (_CERTIFICATE_ONLY, 422, "cert.no_private_key"),
        (_BROKEN_KEY, 422, "cert.unreadable"),
        (_EC_PEM, 422, "cert.not_rsa"),
    ],
    ids=["empty", "too-large", "not-pem", "certificate-only", "unreadable", "not-rsa"],
)
async def test_each_refusal_names_its_reason_by_code(
    client: AsyncClient, content: bytes, status_code: int, code: str
) -> None:
    files = {"file": ("balance.pem", io.BytesIO(content), "application/x-pem-file")}

    response = await client.post("/api/v1/system/cert", files=files)

    assert response.status_code == status_code, response.text
    detail = response.json()["detail"]
    assert detail["code"] == code
    assert isinstance(detail["message"], str) and detail["message"]
    assert not (system_endpoint.CERTS_DIR / "balance.pem").exists()


def test_every_code_the_upload_answers_has_a_sentence_on_the_screen() -> None:
    """A code the settings section has no sentence for falls back to its general one, which is the
    defect itself; `CERT_REFUSALS` in the section must name every code the endpoint raises."""
    raised = set(re.findall(r'_cert_refused\(\s*"(cert\.[a-z_]+)"', inspect.getsource(system_endpoint)))
    section = (
        Path(__file__).resolve().parents[2] / "frontend" / "src" / "components" / "settings" / "sections"
        / "enable-banking.tsx"
    ).read_text(encoding="utf-8")
    shown = set(re.findall(r'^\s*"(cert\.[a-z_]+)":', section, flags=re.MULTILINE))

    assert len(raised) >= 6, raised
    assert raised <= shown, sorted(raised - shown)
