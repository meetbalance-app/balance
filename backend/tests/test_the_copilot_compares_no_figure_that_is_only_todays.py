"""A figure the copilot only knows as it stands today is dated so, and is never compared across two
periods (#2147, item 2).

Seven answers compute today's figure whatever period was asked (net worth, a balance, the
subscriptions, the biggest change, the bills still due, the forecast and Safe to spend) but carried
the asked period, so "net worth this month against last month" set the running figure against
itself under two labels and the compare tool reported a change of 0. Those answers are now dated as
remaining_budget and save_tips are since #2108, and the compare tool refuses two periods whose
answers come back dated the same. The clock stands at noon on 12 October 2026; each case was red on
the code before the change.
"""
from __future__ import annotations

import json
from datetime import date

import pytest
import time_machine
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.schemas.assistant import AssistantQuery
from app.services import assistant, assistant_agent

pytestmark = pytest.mark.asyncio

NOW = "2026-10-12 12:00:00"
ACCOUNT = "acc_2147_today"


async def _ledger(db: AsyncSession) -> None:
    """A payment account and a ledger that reaches last month's 1st, so no side is refused for that."""
    db.add(Account(id=ACCOUNT, iban="NL91ABNA0000021471", name="Payment 2147", balance=1000.0,
                   currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    await db.flush()
    db.add_all([
        Transaction(id=txn_id, account_id=ACCOUNT, booking_date=day, value_date=day, amount=-40.0,
                    currency="EUR", category_id="cat_groceries", counterparty_name="Shop 2147",
                    is_internal_transfer=False)
        for txn_id, day in (("t2147_a", date(2026, 9, 1)), ("t2147_b", date(2026, 10, 10)))
    ])
    groceries = await db.get(Category, "cat_groceries")
    assert groceries is not None
    groceries.monthly_budget = 100.0
    await db.commit()


@time_machine.travel(NOW, tick=False)
@pytest.mark.parametrize(("intent", "entity", "label", "start"), [
    ("net_worth", None, "today", date(2026, 10, 12)),
    ("account_balance", None, "today", date(2026, 10, 12)),
    ("account_balance", "Payment 2147", "today", date(2026, 10, 12)),
    ("subscriptions_total", None, "this_month", date(2026, 10, 1)),
    ("biggest_change", None, "this_month", date(2026, 10, 1)),
    ("upcoming_bills", None, "this_month", date(2026, 10, 1)),
    ("forecast_month", None, "this_month", date(2026, 10, 1)),
    ("safe_to_spend", None, "this_month", date(2026, 10, 1)),
])
async def test_todays_figure_is_dated_today_whatever_was_asked(
    db_session: AsyncSession, intent: str, entity: str | None, label: str, start: date
) -> None:
    await _ledger(db_session)

    answer = await assistant.execute_query(
        db_session,
        AssistantQuery(intent=intent, entity=entity, period_label="custom",
                       date_from=date(2026, 3, 1), date_to=date(2026, 3, 31)),
        source="test",
    )

    assert answer.understood is True
    assert (answer.period_label, answer.date_from, answer.date_to) == (label, start, date(2026, 10, 12))


async def _compare(db: AsyncSession, monkeypatch: pytest.MonkeyPatch, args: dict) -> dict:
    """What the compare tool hands the model for ``args``."""
    monkeypatch.setattr("app.services.llm_providers.active_config", lambda: ("openai", "k", "gpt-4o-mini"))
    captured: dict[str, dict] = {}

    async def fake_chat(*_args: object, **kwargs: object) -> str:
        messages = kwargs["messages"]
        assert isinstance(messages, list)
        results = [m for m in messages if str(m["content"]).startswith("TOOL_RESULT")]
        if results:
            captured["cmp"] = json.loads(str(results[-1]["content"])[len("TOOL_RESULT: "):])
            return json.dumps({"final": {"reply": "Compared."}})
        return json.dumps({"tool": "compare", "args": args})

    monkeypatch.setattr("app.services.llm_providers.chat_completion", fake_chat)
    await assistant_agent.run_agent(db, [{"role": "user", "content": "compare"}], "en")
    return captured["cmp"]


@time_machine.travel(NOW, tick=False)
@pytest.mark.parametrize("intent", ["net_worth", "remaining_budget", "safe_to_spend", "upcoming_bills"])
async def test_two_periods_of_todays_figure_are_refused(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, intent: str
) -> None:
    await _ledger(db_session)

    cmp = await _compare(db_session, monkeypatch, {
        "intent": intent, "period_a": "this_month", "period_b": "last_month",
    })

    assert "refused" in cmp
    assert "delta" not in cmp and "pct" not in cmp


@time_machine.travel(NOW, tick=False)
async def test_a_figure_of_the_period_asked_still_compares(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _ledger(db_session)

    cmp = await _compare(db_session, monkeypatch, {
        "intent": "expense_total", "period_a": "this_month", "period_b": "last_month",
    })

    assert "refused" not in cmp
    assert (cmp["a"]["value"], cmp["b"]["value"], cmp["delta"]) == (40.0, 40.0, 0.0)
