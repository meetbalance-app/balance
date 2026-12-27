"""What is left of a budget and where to save are this month's figures, and the answer says so
(#2108, item 4).

Both answers read the running month's board (and the recurring set as it stands today) whatever
period was asked, but carried the asked period: "how much budget is left in March" came back
labelled March over October's figures, and the cloud copilot narrated it so. The cloud copilot's
`query` tool handed the model the asked period too, so its result now carries the answer's period and
dates. The clock stands at noon on 5 October 2026; each case was red on the code before the change.
"""
from __future__ import annotations

import json
from datetime import date

import pytest
import time_machine
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category
from app.schemas.assistant import AssistantQuery
from app.services import assistant, assistant_agent

pytestmark = pytest.mark.asyncio

NOW = "2026-10-05 12:00:00"


@time_machine.travel(NOW, tick=False)
@pytest.mark.parametrize(("intent", "entity"), [
    ("remaining_budget", None),
    ("remaining_budget", "Boodschappen"),
    ("save_tips", None),
])
async def test_the_answer_is_dated_the_running_month(
    db_session: AsyncSession, intent: str, entity: str | None
) -> None:
    groceries = await db_session.get(Category, "cat_groceries")
    assert groceries is not None
    groceries.monthly_budget = 100.0
    await db_session.commit()

    answer = await assistant.execute_query(
        db_session,
        AssistantQuery(intent=intent, entity=entity, period_label="custom",
                       date_from=date(2026, 3, 1), date_to=date(2026, 3, 31)),
        source="test",
    )

    assert answer.understood is True
    assert (answer.period_label, answer.date_from, answer.date_to) == (
        "this_month", date(2026, 10, 1), date(2026, 10, 5),
    )


async def _query_tool(db: AsyncSession, monkeypatch: pytest.MonkeyPatch, args: dict) -> dict:
    """What the cloud copilot's `query` tool hands the model for ``args``."""
    monkeypatch.setattr("app.services.llm_providers.active_config", lambda: ("openai", "k", "gpt-4o-mini"))
    captured: dict[str, dict] = {}

    async def fake_chat(*_args: object, **kwargs: object) -> str:
        messages = kwargs["messages"]
        assert isinstance(messages, list)
        results = [m for m in messages if str(m["content"]).startswith("TOOL_RESULT")]
        if results:
            captured["r"] = json.loads(str(results[-1]["content"])[len("TOOL_RESULT: "):])
            return json.dumps({"final": {"reply": "ok"}})
        return json.dumps({"tool": "query", "args": args})

    monkeypatch.setattr("app.services.llm_providers.chat_completion", fake_chat)
    await assistant_agent.run_agent(db, [{"role": "user", "content": "q"}], "en")
    return captured["r"]


@time_machine.travel(NOW, tick=False)
@pytest.mark.parametrize("intent", ["remaining_budget", "save_tips"])
@pytest.mark.parametrize("asked", [
    {"period": "last_month"},
    {"period": "custom", "date_from": "2026-03-01", "date_to": "2026-03-31"},
])
async def test_the_query_tool_tells_the_model_the_running_month(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, intent: str, asked: dict
) -> None:
    groceries = await db_session.get(Category, "cat_groceries")
    assert groceries is not None
    groceries.monthly_budget = 100.0
    await db_session.commit()

    result = await _query_tool(db_session, monkeypatch, {"intent": intent, **asked})

    assert result["understood"] is True
    assert result["period"] == "this_month"
    assert (result["date_from"], result["date_to"]) == ("2026-10-01", "2026-10-05")


@time_machine.travel(NOW, tick=False)
async def test_an_answer_about_the_asked_period_keeps_it(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = await _query_tool(db_session, monkeypatch, {"intent": "expense_total", "period": "last_month"})

    assert result["period"] == "last_month"
    assert (result["date_from"], result["date_to"]) == ("2026-09-01", "2026-09-30")
