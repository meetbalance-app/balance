"""A hosted tenant's list of external services names no Ollama server (#2328).

Balance Cloud offers Anthropic and OpenAI as the assistant's engine: the settings screen does not
draw the Ollama option there and the server refuses it. The AI provider's row under Settings →
External services said "your Ollama server (ASSISTANT_OLLAMA_URL)" and "With Ollama, all of it stays
on the server you name" all the same: a server the tenant cannot choose and a setting the tenant
cannot set. A self-hosted box keeps both.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from httpx import AsyncClient

from app.core.config import get_settings


async def _assistant_row(client: AsyncClient) -> dict[str, Any]:
    response = await client.get("/api/v1/system/integrations")
    assert response.status_code == 200
    return next(item for item in response.json()["items"] if item["key"] == "assistant_ai")


async def test_a_cloud_tenant_is_shown_the_two_providers_it_can_choose(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "BALANCE_DEPLOYMENT", "cloud")
    row = await _assistant_row(client)
    assert row["hosts"] == ["api.anthropic.com", "api.openai.com"]
    # The whole row, not one field of it: what is sent still ends on what the provider may read.
    assert "ollama" not in json.dumps(row).lower()
    assert row["data_sent"].endswith("Single transactions only if you let it read them.")


async def test_a_self_hosted_box_still_names_its_ollama_server(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "BALANCE_DEPLOYMENT", "selfhost")
    row = await _assistant_row(client)
    assert row["hosts"] == [
        "api.anthropic.com",
        "api.openai.com",
        "your Ollama server (ASSISTANT_OLLAMA_URL)",
    ]
    assert row["data_sent"].endswith("With Ollama, all of it stays on the server you name.")
