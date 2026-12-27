"""A 401 or 403 from Enable Banking on a call that carries only our signature is a 400
`sync.key_rejected` that names the app-id and the setting — not a 502 "provider error" (#1106).

Measured on the maintainer's dev box: 2,540 times since August, every call to Enable Banking
answered `401 {"code":401,"message":"Wrong signature"}`, because the uploaded key is not the one
behind the certificate registered under the app-id. The screen showed that as the same red line
as a bank that is down. `list-aspsps` (the "Test the key" call) and `connect` translate it; every
other refusal — a 5xx, a 4xx that is not about the signature — stays `sync.provider_error`.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.api.v1.endpoints import sync as sync_endpoints
from app.services.enable_banking import EnableBankingError

pytestmark = pytest.mark.asyncio


def _client_refusing(status_code: int, body: str):
    class _Refusing:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return None

        async def _get(self, path: str, **_: object):
            raise EnableBankingError(f"Enable Banking API error {status_code} for {path}: {body}", status_code=status_code)

        async def start_auth(self, **_: object) -> str:
            raise EnableBankingError(f"Enable Banking API error {status_code} for /auth: {body}", status_code=status_code)

    return _Refusing


@pytest.mark.parametrize("status_code", [401, 403])
async def test_a_signature_refusal_on_the_test_call_is_key_rejected(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, status_code: int
) -> None:
    monkeypatch.setattr(
        sync_endpoints, "EnableBankingClient", _client_refusing(status_code, '{"code":401,"message":"Wrong signature"}')
    )

    response = await client.get("/api/v1/sync/list-aspsps?country=NL")

    assert response.status_code == 400, response.text
    detail = response.json()["detail"]
    assert detail["code"] == "sync.key_rejected"
    assert "****p-id" in detail["message"], "the app-id is named, masked"
    assert "Wrong signature" in detail["message"], "the provider's own words travel with it"
    assert "Settings" in detail["message"]


async def test_connect_translates_the_same_refusal(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        sync_endpoints, "EnableBankingClient", _client_refusing(401, '{"code":401,"message":"Wrong signature"}')
    )

    response = await client.get("/api/v1/sync/connect?aspsp_name=Testbank&aspsp_country=NL")

    assert response.status_code == 400, response.text
    assert response.json()["detail"]["code"] == "sync.key_rejected"


async def test_every_other_refusal_stays_a_provider_error(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sync_endpoints, "EnableBankingClient", _client_refusing(503, "upstream unavailable"))

    response = await client.get("/api/v1/sync/list-aspsps?country=NL")

    assert response.status_code == 502, response.text
    assert response.json()["detail"]["code"] == "sync.provider_error"
