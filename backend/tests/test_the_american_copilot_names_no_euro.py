"""The copilot on the American demo names no euro (#1849, #1850, #1851): its answers, its chips, its
digest, and everything it sends a provider.

The walk of `test_the_american_demo_shows_no_euro.py` reads the screens; the copilot answered every
question there with `currency: "EUR"`, and its grounding brief and its digest wrote the euro's sign in
front of dollar figures ("net worth €114,516"), whatever the base. This asks the American household
what a reader asks, and runs the agent's tools through a provider that only records what it is sent.
"""

from __future__ import annotations

import json
import re
from typing import Any

import pytest
from httpx import AsyncClient

from tests.test_the_american_demo_shows_no_euro import (  # noqa: F401 — the fixtures, used by name
    _the_settings_go_with_the_test,
    american_demo,
    euro_in,
)

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _each_walk_has_its_own_minute(monkeypatch: pytest.MonkeyPatch) -> None:
    """Twenty questions a walk, three days a test: one process would reach the per-minute limit."""
    from app.api.v1.endpoints import assistant as endpoints

    monkeypatch.setattr(endpoints, "_chat_rate_history", {})

_QUESTIONS = (
    "How am I doing financially?",
    "Summarize my month",
    "Why was last month so expensive?",
    "Where can I save money?",
    "How much did I spend on groceries last month?",
    "How much does my rent cost?",
    "Where did my money go this month?",
    "Who did I pay the most this year?",
    "How much did I earn last month?",
    "How much did I save this month?",
    "What is my net worth?",
    "What was my biggest expense this year?",
    "How much do my subscriptions cost?",
    "How much can I safely spend?",
    "Which bills are coming up?",
    "What is my balance?",
    "How will this month end?",
    "How much budget do I have left?",
    "How has my net worth changed?",
    "Where does my income come from?",
)


async def test_the_american_copilot_names_no_euro(
    american_demo: AsyncClient,  # noqa: F811 — the fixture imported above, requested by name
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One household a day (its seed is most of the time): the answers, chips and digest over HTTP,
    then what the agent sends a provider."""
    await _the_answers_chips_and_digest_are_in_dollars(american_demo)
    await _what_the_agent_sends_a_provider_is_in_dollars(american_demo, monkeypatch)


async def _the_answers_chips_and_digest_are_in_dollars(american_demo: AsyncClient) -> None:  # noqa: F811 — as above
    found: dict[str, list[tuple[str, str]]] = {}
    for question in _QUESTIONS:
        response = await american_demo.post("/api/v1/assistant/ask", json={"question": question, "locale": "en"})
        assert response.status_code == 200, f"{question}: {response.text[:300]}"
        answer = response.json()
        assert answer["currency"] == "USD", question
        found[question] = euro_in(answer)
    for path in (
        "/api/v1/assistant/suggestions",
        "/api/v1/assistant/digest?period=week",
        "/api/v1/assistant/digest?period=month",
    ):
        response = await american_demo.get(path)
        assert response.status_code == 200, f"{path}: {response.text[:300]}"
        found[path] = euro_in(response.json())
    named = {place: where for place, where in found.items() if where}
    assert not named, f"the American copilot names the euro: {named}"


_TOOLS = (
    {"tool": "holdings", "args": {}},
    {"tool": "affordability", "args": {"amount": 250}},
    {"tool": "affordability", "args": {"amount": 75.5, "recurring": True}},
    {"tool": "recurring", "args": {}},
    {"tool": "explain", "args": {"period": "last_month"}},
    {"tool": "category_variation", "args": {}},
    {"tool": "breakdown", "args": {"period": "last_3_months"}},
    {"tool": "chart", "args": {"intent": "net_worth", "period": "this_year"}},
)
_MORE_TOOLS = (
    {"tool": "insights", "args": {}},
    {"tool": "query", "args": {"intent": "top_merchants", "period": "this_year"}},
    {"tool": "query", "args": {"intent": "safe_to_spend", "period": "this_month"}},
    {"tool": "compare", "args": {"intent": "expense_total", "period_a": "last_month", "period_b": "last_year"}},
    {"tool": "chart", "args": {"intent": "expense_total", "period": "this_year"}},
    {"tool": "transactions", "args": {"order": "amount", "limit": 5}},
)


async def _what_the_agent_sends_a_provider_is_in_dollars(
    american_demo: AsyncClient,  # noqa: F811 — the fixture imported above, requested by name
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The system prompt with its grounding brief, and every tool result, as the provider receives
    them; and the chat's own answer. Nothing leaves the test: the provider is a recorder."""
    monkeypatch.setattr("app.services.llm_providers.active_config", lambda: ("openai", "k", "gpt-4o-mini"))
    sent: list[dict[str, Any]] = []

    for tools in (_TOOLS, _MORE_TOOLS):
        replies = iter([*(json.dumps(call) for call in tools), json.dumps({"final": {"reply": "Done."}})])

        async def provider(*_args: Any, replies: Any = replies, **kwargs: Any) -> str:
            sent.append({"system": kwargs["system"], "messages": [dict(m) for m in kwargs["messages"]]})
            return str(next(replies))

        sent.clear()
        monkeypatch.setattr("app.services.llm_providers.chat_completion", provider)
        response = await american_demo.post(
            "/api/v1/assistant/chat",
            json={"messages": [{"role": "user", "content": "How am I doing?"}], "locale": "en"},
        )
        assert response.status_code == 200, response.text
        assert response.json()["source"] == "llm"
        assert not euro_in(response.json()), euro_in(response.json())
        # A tool the demo's sharing setting refuses answers with an error, which names no amount.
        results = [m["content"] for m in sent[-1]["messages"] if m["content"].startswith("TOOL_")]
        assert len(results) == len(tools), [m["content"][:120] for m in sent[-1]["messages"]]
        assert "Current snapshot (USD)" in sent[0]["system"]
        assert not euro_in({"system": sent[0]["system"], "results": results})
        read = [json.loads(r.removeprefix("TOOL_RESULT: ")) for r in results if r.startswith("TOOL_RESULT: ")]
        assert not _euro_in_any_case(read), _euro_in_any_case(read)


def _euro_in_any_case(body: Any, path: str = "$", currency: str | None = None) -> list[tuple[str, str]]:
    """`euro_in` in any case: "eur" counts as well as "EUR", except as an amount's `unit` beside a
    `currency` that names the base, the token `AssistantRow.unit` and `Insight.unit` keep (#1850)."""
    found: list[tuple[str, str]] = []
    if isinstance(body, dict):
        named = body.get("currency", currency)
        for key, value in body.items():
            if key == "unit" and value == "eur" and isinstance(named, str) and named.upper() != "EUR":
                continue
            found.extend(_euro_in_any_case(value, f"{path}.{key}", named))
    elif isinstance(body, list):
        for item in body:
            found.extend(_euro_in_any_case(item, f"{path}[]", currency))
    elif isinstance(body, str) and re.search(r"€|\beur\b", body, re.IGNORECASE):
        found.append((path, body[:80]))
    return found
