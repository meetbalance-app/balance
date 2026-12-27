"""The cloud copilot's compare tool refuses a period the ledger does not reach (#2108, item 5).

The tool refused a side only when its answer was withheld. A period summed before the ledger's first
row is not withheld but zero, so on a ledger that began on the 10th of this month "this month against
last month" reported a change against last month's measured nothing. `compare_spending` has withheld
that side since #1538, from the cashflow's first whole month (`observed_months.first_whole_month`);
the tool now reads the same floor for two periods. Two entities in one period are left alone: both
sides then cover the same days. The clock stands at noon on 12 October 2026; the first case was red
on the code before the change.
"""
from __future__ import annotations

import json
from datetime import date

import pytest
import time_machine
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services import assistant_agent

pytestmark = pytest.mark.asyncio

NOW = "2026-10-12 12:00:00"
ACCOUNT = "acc_2108_cmp"


async def _ledger(db: AsyncSession, *rows: tuple[str, date, float, str]) -> None:
    db.add(Account(id=ACCOUNT, iban="NL91ABNA0000021082", name="Payment 2108", balance=1000.0,
                   currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    await db.flush()
    db.add_all([
        Transaction(id=txn_id, account_id=ACCOUNT, booking_date=day, value_date=day, amount=amount,
                    currency="EUR", category_id=category_id, counterparty_name="Shop 2108",
                    is_internal_transfer=False)
        for txn_id, day, amount, category_id in rows
    ])
    await db.commit()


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
async def test_last_month_before_the_first_row_is_refused(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _ledger(db_session, ("t2108_c1", date(2026, 10, 10), -40.0, "cat_groceries"))

    cmp = await _compare(db_session, monkeypatch, {
        "intent": "expense_total", "period_a": "this_month", "period_b": "last_month",
    })

    assert "delta" not in cmp
    assert cmp["unanswered_period"] == "last_month"
    assert "refused" in cmp


@time_machine.travel(NOW, tick=False)
async def test_the_earlier_side_is_the_one_named(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Asked the other way round, the period the ledger does not reach is still the one named."""
    await _ledger(db_session, ("t2108_c2", date(2026, 10, 10), -40.0, "cat_groceries"))

    cmp = await _compare(db_session, monkeypatch, {
        "intent": "expense_total", "period_a": "last_month", "period_b": "this_month",
    })

    assert "delta" not in cmp
    assert cmp["unanswered_period"] == "last_month"


@time_machine.travel(NOW, tick=False)
async def test_a_ledger_that_reaches_last_month_compares(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _ledger(
        db_session,
        ("t2108_c3", date(2026, 9, 1), -30.0, "cat_groceries"),
        ("t2108_c4", date(2026, 10, 10), -40.0, "cat_groceries"),
    )

    cmp = await _compare(db_session, monkeypatch, {
        "intent": "expense_total", "period_a": "this_month", "period_b": "last_month",
    })

    assert (cmp["a"]["value"], cmp["b"]["value"], cmp["delta"]) == (40.0, 30.0, 10.0)


@time_machine.travel(NOW, tick=False)
async def test_two_entities_in_one_period_are_not_refused(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _ledger(
        db_session,
        ("t2108_c5", date(2026, 10, 10), -40.0, "cat_groceries"),
        ("t2108_c6", date(2026, 10, 11), -15.0, "cat_transport"),
    )

    cmp = await _compare(db_session, monkeypatch, {
        "intent": "spend_by_category", "entity_a": "Boodschappen", "entity_b": "Transport",
        "period": "this_month",
    })

    assert (cmp["a"]["value"], cmp["b"]["value"], cmp["delta"]) == (40.0, 15.0, 25.0)
