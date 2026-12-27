"""The consent asked of a bank is the bank's own maximum, not a fixed 90 days (#1038).

`start_auth` asked `valid_days=90` whatever the bank; Rabobank NL grants 180, so its readers
re-authorised twice as often as needed, and `list-aspsps` reduced the bank list to names so the
figure the provider sends (`maximum_consent_validity`, seconds) was lost on the way. Now the
client asks the bank's maximum before `POST /auth`, falls back to 90 when the bank does not say,
and the list route carries the figure beside each name.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient

from app.api.v1.endpoints import sync as sync_endpoints
from app.services.enable_banking import DEFAULT_CONSENT_DAYS, EnableBankingClient

pytestmark = pytest.mark.asyncio

ASPSPS = {
    "aspsps": [
        {"name": "ING", "country": "NL", "maximum_consent_validity": 7776000},
        {"name": "Rabobank", "country": "NL", "maximum_consent_validity": 15552000},
        {"name": "Silentbank", "country": "NL"},
    ]
}


def _client_with(monkeypatch: pytest.MonkeyPatch) -> tuple[EnableBankingClient, dict]:
    """A real client whose two provider calls are stubbed: `/aspsps` answers the list above and
    `POST /auth` records the body it was given."""
    posted: dict = {}
    client = EnableBankingClient.__new__(EnableBankingClient)
    client._app_id = "test-app-id"

    async def fake_get(path: str, **params: object) -> dict:
        assert path == "/aspsps"
        return ASPSPS

    async def fake_post(path: str, json: dict) -> dict:
        posted.update(json)
        return {"url": "https://bank.example/auth"}

    monkeypatch.setattr(client, "_get", fake_get)
    monkeypatch.setattr(client, "_post", fake_post)
    return client, posted


def _days_asked(posted: dict) -> int:
    until = datetime.fromisoformat(posted["access"]["valid_until"])
    return round((until - datetime.now(tz=UTC)) / timedelta(days=1))


@pytest.mark.parametrize(("bank", "days"), [("ING", 90), ("Rabobank", 180), ("Silentbank", DEFAULT_CONSENT_DAYS), ("Unknownbank", DEFAULT_CONSENT_DAYS)])
async def test_the_bank_s_own_maximum_is_asked(monkeypatch: pytest.MonkeyPatch, bank: str, days: int) -> None:
    client, posted = _client_with(monkeypatch)

    assert await client.consent_days(bank, "NL") == days
    await client.start_auth(aspsp_name=bank, aspsp_country="NL", redirect_url="https://x/api/v1/sync/callback")

    assert _days_asked(posted) == days


async def test_a_caller_that_names_a_number_gets_that_number(monkeypatch: pytest.MonkeyPatch) -> None:
    client, posted = _client_with(monkeypatch)

    await client.start_auth(aspsp_name="Rabobank", aspsp_country="NL", redirect_url="https://x/cb", valid_days=30)

    assert _days_asked(posted) == 30


async def test_the_list_route_carries_the_figure_beside_each_name(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    class _Listing:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return None

        async def _get(self, path: str, **_: object) -> dict:
            return ASPSPS

    monkeypatch.setattr(sync_endpoints, "EnableBankingClient", _Listing)

    body = (await client.get("/api/v1/sync/list-aspsps?country=NL")).json()

    assert body["aspsps"] == ["ING", "Rabobank", "Silentbank"]
    assert body["consent_days"] == {"ING": 90, "Rabobank": 180, "Silentbank": None}
