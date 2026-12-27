"""The legacy single AI key goes only to the provider it was saved for (#1960).

`ASSISTANT_API_KEY` predates the per-provider keys and holds whichever provider the copilot was set
up with, the one in `ASSISTANT_PROVIDER`. `llm_providers.provider_key` handed it to EVERY provider
that had no key of its own, so on an OpenAI install "Load models" with Anthropic chosen posted the
OpenAI key to api.anthropic.com. `model_proposals.proposals_key` already kept to the right rule; the
two now share it, and a provider without a key of its own gets "No API key configured." with
nothing sent.

Measured here:

- the issue's case through the endpoint: provider openai, only the legacy key, models loaded for
  anthropic, and no request leaves the box;
- the provider the key was saved for still gets it there, and so does the copilot (`active_config`);
- the rule over every provider and an empty or differently written `ASSISTANT_PROVIDER`: an empty
  one names no provider, so the legacy key serves none;
- `proposals_key` answers what `provider_key` answers for Anthropic, in every one of those cases.

Every outgoing request is recorded at httpx's network transport, below `list_models`, so a request
that reached for a provider is seen whatever function sent it. The ASGI transport the test client
talks to the app through is a different class and passes untouched.
"""

from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest
from httpx import AsyncClient

from app.core.config import get_settings
from app.services import llm_providers, model_proposals

LEGACY = "sk-legacy-for-openai"


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str | None]]:
    """Every request that would leave the box, as (url, the key it carried), answered with an empty
    model list instead of being sent."""
    requests: list[tuple[str, str | None]] = []

    async def record(_transport: object, request: httpx.Request) -> httpx.Response:
        key = request.headers.get("x-api-key") or request.headers.get("authorization")
        requests.append((str(request.url), key))
        return httpx.Response(200, json={"data": []}, request=request)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", record)
    return requests


@pytest.fixture
def legacy_client(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> AsyncClient:
    """The app on an install whose copilot runs on OpenAI with nothing but the old single key. Set
    after `client`, whose database reset rebuilds the settings."""
    settings = get_settings()
    monkeypatch.setattr(settings, "ASSISTANT_PROVIDER", "openai")
    monkeypatch.setattr(settings, "ASSISTANT_API_KEY", LEGACY)
    monkeypatch.setattr(settings, "ASSISTANT_API_KEY_ANTHROPIC", "")
    monkeypatch.setattr(settings, "ASSISTANT_API_KEY_OPENAI", "")
    monkeypatch.setattr(settings, "ASSISTANT_MODEL", "")
    return client


@pytest.mark.asyncio
async def test_loading_anthropic_models_sends_the_openai_key_nowhere(
    legacy_client: AsyncClient, sent: list[tuple[str, str | None]]
) -> None:
    resp = await legacy_client.post("/api/v1/assistant/models", json={"provider": "anthropic"})

    assert resp.status_code == 200, resp.text
    assert sent == [], f"the legacy key left for another provider: {[url for url, _ in sent]}"
    assert resp.json() == {"models": [], "error": "No API key configured."}


@pytest.mark.asyncio
async def test_the_provider_it_was_saved_for_still_gets_it(
    legacy_client: AsyncClient, sent: list[tuple[str, str | None]]
) -> None:
    resp = await legacy_client.post("/api/v1/assistant/models", json={"provider": "openai"})

    assert resp.status_code == 200, resp.text
    assert resp.json()["error"] is None
    assert sent == [("https://api.openai.com/v1/models", f"Bearer {LEGACY}")]
    assert llm_providers.active_config() == ("openai", LEGACY, llm_providers.DEFAULT_MODELS["openai"])


@pytest.mark.asyncio
async def test_a_key_typed_for_the_request_is_the_one_sent(
    legacy_client: AsyncClient, sent: list[tuple[str, str | None]]
) -> None:
    resp = await legacy_client.post(
        "/api/v1/assistant/models", json={"provider": "anthropic", "api_key": "sk-ant-typed"}
    )

    assert resp.json()["error"] is None
    assert sent == [("https://api.anthropic.com/v1/models?limit=100", "sk-ant-typed")]


def _settings(provider: str, **keys: str) -> SimpleNamespace:
    base = {"ASSISTANT_PROVIDER": provider, "ASSISTANT_API_KEY": LEGACY,
            "ASSISTANT_API_KEY_ANTHROPIC": "", "ASSISTANT_API_KEY_OPENAI": ""}
    base.update(keys)
    return SimpleNamespace(**base)


@pytest.mark.parametrize(
    ("settings", "anthropic", "openai"),
    [
        pytest.param(_settings("openai"), "", LEGACY, id="saved-for-openai"),
        pytest.param(_settings("anthropic"), LEGACY, "", id="saved-for-anthropic"),
        pytest.param(_settings(" OpenAI "), "", LEGACY, id="provider-written-differently"),
        pytest.param(_settings(""), "", "", id="no-provider-names-no-one"),
        pytest.param(_settings("ollama"), "", "", id="on-box-provider-has-no-key"),
        pytest.param(_settings("openai", ASSISTANT_API_KEY_ANTHROPIC=" sk-ant "), "sk-ant", LEGACY,
                     id="own-key-wins"),
        pytest.param(_settings("anthropic", ASSISTANT_API_KEY_OPENAI="sk-o"), LEGACY, "sk-o",
                     id="own-key-beside-the-legacy-one"),
        pytest.param(_settings("openai", ASSISTANT_API_KEY=" "), "", "", id="blank-legacy-key"),
    ],
)
def test_one_rule_for_the_copilot_and_the_proposals(
    settings: SimpleNamespace, anthropic: str, openai: str
) -> None:
    assert llm_providers.provider_key(settings, "anthropic") == anthropic
    assert llm_providers.provider_key(settings, "openai") == openai
    assert llm_providers.provider_key(settings, "ollama") == ""
    assert model_proposals.proposals_key(settings) == anthropic
