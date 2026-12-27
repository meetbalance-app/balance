"""Insights with AI is a switch on the settings screen, so `/system/config` carries it (brief §12).

`ASSISTANT_INSIGHTS` has been DB-managed since the Insights page's "Why?" was built, and no schema
and no endpoint named it: the only way to switch it on was by hand, in `.env` or in `app_settings`.
The settings row saves through the Assistant section's one Save, a PUT to `/system/config`, so the
path is asserted here end to end, down to the endpoint the switch opens.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.app_setting import AppSetting
from app.services.settings_store import set_setting_overrides

CONFIG = "/api/v1/system/config"
WHY = "/api/v1/assistant/insight-why"
MONTH = "2026-06"
ANSWER = "Bread ran above your normal this month."


@pytest.mark.asyncio
async def test_get_reads_it_off_by_default(client: AsyncClient) -> None:
    response = await client.get(CONFIG)
    assert response.status_code == 200, response.text
    assert response.json()["assistant_insights"] is False


@pytest.mark.asyncio
async def test_put_lands_in_app_settings_and_get_reads_it_back(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    response = await client.put(CONFIG, json={"assistant_insights": True})
    assert response.status_code == 200, response.text
    assert response.json()["assistant_insights"] is True

    row = await db_session.get(AppSetting, "ASSISTANT_INSIGHTS")
    assert row is not None
    assert row.value == "true"
    assert (await client.get(CONFIG)).json()["assistant_insights"] is True

    # And back off: a switch that only goes one way is a setting nobody can undo.
    assert (await client.put(CONFIG, json={"assistant_insights": False})).status_code == 200
    assert (await client.get(CONFIG)).json()["assistant_insights"] is False


@pytest.mark.asyncio
async def test_the_switch_is_what_opens_why(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A working provider, and "Why?" refused until the settings screen saves the switch on."""
    # Stored the way the screen stores it, so the reload that follows the PUT keeps the provider.
    await set_setting_overrides(
        db_session, {"ASSISTANT_PROVIDER": "ollama", "ASSISTANT_MODEL": "llama3.1"}
    )

    async def build_month(_db: AsyncSession, _month: str | None) -> dict[str, object]:
        return {
            "base_currency": "EUR",
            "month": MONTH,
            "findings": [
                {
                    "number": 1, "kind": "category_above_normal", "category_id": "cat_bread",
                    "value": 508.25, "normal": 412.0, "difference": 96.25, "pct": 23.36,
                }
            ],
            "categories": [{"id": "cat_bread", "name": "Bread"}],
            "figures": {"spent": 1900.0, "income": 3100.0, "over": 1200.0},
        }

    async def chat_completion(*_args: object, **_kwargs: object) -> str:
        return ANSWER

    monkeypatch.setattr("app.services.insights_page.build_month", build_month)
    monkeypatch.setattr("app.services.llm_providers.chat_completion", chat_completion)

    before = await client.post(WHY, json={"month": MONTH, "number": 1})
    assert before.status_code == 409, before.text

    saved = await client.put(CONFIG, json={"assistant_insights": True})
    assert saved.status_code == 200, saved.text
    assert (await client.get("/api/v1/assistant/status")).json()["insights_enabled"] is True

    after = await client.post(WHY, json={"month": MONTH, "number": 1})
    assert after.status_code == 200, after.text
    assert after.json() == {"text": ANSWER}
