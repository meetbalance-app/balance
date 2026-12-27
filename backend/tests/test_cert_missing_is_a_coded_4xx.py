"""A missing or unreadable key file is a 400 `sync.cert_missing`, not a 500 (#1099).

`EnableBankingClient.__init__` read the PEM with `read_bytes()`, and the routes opened the client
OUTSIDE their `try` — so on the one install that has nothing else to say what is missing, a fresh
one without a certificate, `GET /sync/list-aspsps` was a bare 500 with a traceback in the log,
while the docs and the errors page promised a coded error with a sentence. The constructor now
raises `EnableBankingCertError` (an `EnableBankingError`, so every background job that already
catches those logs the sentence instead of a stack), and the two entry routes read the file
before the handler runs and answer 400 with the code and the setting to fix.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from httpx import AsyncClient

from app.core.config import get_settings
from app.services.enable_banking import (
    EnableBankingCertError,
    EnableBankingClient,
    EnableBankingError,
)

pytestmark = pytest.mark.asyncio


@pytest.fixture
def missing_cert(tmp_path: Path) -> Iterator[Path]:
    settings = get_settings()
    previous = settings.ENABLE_BANKING_CERT_PATH
    path = tmp_path / "certs" / "balance.pem"
    object.__setattr__(settings, "ENABLE_BANKING_CERT_PATH", path)
    yield path
    object.__setattr__(settings, "ENABLE_BANKING_CERT_PATH", previous)


async def test_list_aspsps_answers_400_with_the_code_and_the_setting(client: AsyncClient, missing_cert: Path) -> None:
    response = await client.get("/api/v1/sync/list-aspsps?country=NL")

    assert response.status_code == 400, response.text
    detail = response.json()["detail"]
    assert detail["code"] == "sync.cert_missing"
    assert "Settings" in detail["message"]
    assert str(missing_cert) in detail["message"]


async def test_connect_answers_the_same_before_issuing_a_state(client: AsyncClient, missing_cert: Path) -> None:
    response = await client.get("/api/v1/sync/connect?aspsp_name=Testbank&aspsp_country=NL")

    assert response.status_code == 400, response.text
    assert response.json()["detail"]["code"] == "sync.cert_missing"


async def test_the_client_raises_a_provider_error_subclass_not_a_file_error(missing_cert: Path) -> None:
    with pytest.raises(EnableBankingCertError) as caught:
        EnableBankingClient()

    assert isinstance(caught.value, EnableBankingError)
    assert isinstance(caught.value.__cause__, FileNotFoundError)
    assert str(missing_cert) in str(caught.value)
