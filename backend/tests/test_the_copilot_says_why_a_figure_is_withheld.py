"""The cloud copilot is told why a figure is withheld, not that every null is a missing rate (#2168, item 3).

The final prompt told the model that "a null figure in a TOOL_RESULT ... is an amount held in a
currency with no exchange rate". But `biggest_change` and `compare_spending` answer null when the
month they set against comes before the ledger's first whole month, `savings_rate` when there is no
income and `time_to_goal` when no pace is measured, so the reader of a ledger that began this month
was told about a rate that does not exist. The query tool now hands each null its reason
(`withheld_reason`) and the prompt explains each one. The clock stands at noon on 12 October 2026;
each case was red on the code before the change.
"""
from __future__ import annotations

import json
import re
from datetime import date

import pytest
import time_machine
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services import assistant_agent

pytestmark = pytest.mark.asyncio

NOW = "2026-10-12 12:00:00"


async def _ledger_that_began_this_month(db: AsyncSession, *, currency: str = "EUR") -> None:
    db.add(Account(id="acc_2168_null", iban="NL91ABNA0000021684", name="Payment 2168n", balance=1000.0,
                   currency=currency, is_active=True, is_manual=False, is_own_account=True))
    await db.flush()
    db.add(Transaction(id="t2168_null", account_id="acc_2168_null", booking_date=date(2026, 10, 10),
                       value_date=date(2026, 10, 10), amount=-40.0, currency=currency,
                       category_id="cat_groceries", counterparty_name="Shop 2168n", is_internal_transfer=False))
    await db.commit()


async def _query_result(db: AsyncSession, monkeypatch: pytest.MonkeyPatch, args: dict) -> dict:
    """What the query tool hands the model for ``args``."""
    monkeypatch.setattr("app.services.llm_providers.active_config", lambda: ("openai", "k", "gpt-4o-mini"))
    captured: dict[str, dict] = {}

    async def fake_chat(*_args: object, **kwargs: object) -> str:
        messages = kwargs["messages"]
        assert isinstance(messages, list)
        results = [m for m in messages if str(m["content"]).startswith("TOOL_RESULT")]
        if results:
            captured["result"] = json.loads(str(results[-1]["content"])[len("TOOL_RESULT: "):])
            return json.dumps({"final": {"reply": "Answered."}})
        return json.dumps({"tool": "query", "args": args})

    monkeypatch.setattr("app.services.llm_providers.chat_completion", fake_chat)
    await assistant_agent.run_agent(db, [{"role": "user", "content": "ask"}], "en")
    return captured["result"]


def _meaning(reason: str) -> str:
    """What the final prompt says a null with ``reason`` means: the clause that names it."""
    prompt = assistant_agent._final_stream_system("en")
    clause = re.search(rf"`{reason}`[^;.]*", prompt)
    assert clause is not None, f"the prompt does not explain {reason}"
    return clause.group(0)


@time_machine.travel(NOW, tick=False)
@pytest.mark.parametrize(("intent", "period"), [("biggest_change", "this_month"), ("compare_spending", "this_month")])
async def test_a_month_the_ledger_never_reached_is_no_missing_rate(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, intent: str, period: str
) -> None:
    await _ledger_that_began_this_month(db_session)

    result = await _query_result(db_session, monkeypatch, {"intent": intent, "period": period})

    assert result["value"] is None
    assert result["withheld_reason"] == "no_history"
    assert "rate" not in _meaning("no_history")


@time_machine.travel(NOW, tick=False)
async def test_a_currency_without_a_rate_is_still_named_so(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    # "XYZ" is a currency no test database holds a rate for.
    await _ledger_that_began_this_month(db_session, currency="XYZ")

    result = await _query_result(db_session, monkeypatch, {"intent": "expense_total", "period": "this_month"})

    assert result["value"] is None
    assert result["withheld_reason"] == "no_rate"
    assert "exchange rate" in _meaning("no_rate")


@time_machine.travel(NOW, tick=False)
async def test_no_income_is_its_own_reason(db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    await _ledger_that_began_this_month(db_session)

    result = await _query_result(db_session, monkeypatch, {"intent": "savings_rate", "period": "this_month"})

    assert result["value"] is None
    assert result["withheld_reason"] == "no_income"
    assert "rate" not in _meaning("no_income").replace("savings rate", "")


@time_machine.travel(NOW, tick=False)
async def test_a_measured_figure_carries_no_reason(db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    await _ledger_that_began_this_month(db_session)

    result = await _query_result(db_session, monkeypatch, {"intent": "expense_total", "period": "this_month"})

    assert result["value"] == 40.0
    assert "withheld_reason" not in result


async def test_every_reason_the_tool_gives_is_explained() -> None:
    for reason in {"no_rate", "not_measured", *assistant_agent._NULL_REASONS.values()}:
        assert _meaning(reason)
