"""With sharing off, the `query` tool names a shop only when the question names it (#1567).

The setting promises "a shop's name only when your question is about that shop". The `query` branch
of the agent's tool loop put `execute_query`'s rows into its result as they came, and for nine
intents those rows are counterparties the reader never mentioned: the ranked merchants, the biggest
payment, the payers, the recurring charges. These tests drive the agent with a fake provider and
read every message it is handed, so what they check is what would have left the machine.
"""
from __future__ import annotations

import json
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.money import Money, from_float
from app.core.timezone import today_local
from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.schemas.assistant import AssistantAnswer, AssistantQuery, AssistantRow
from app.services import assistant_agent

#: Three synthetic shops, each paid once today, the largest first.
SHOPS = ("Kestrel Provisions", "Umber Hardware", "Vireo Books")
AMOUNTS = (120.0, 80.0, 40.0)


async def _seed(db: AsyncSession) -> None:
    today = today_local()
    db.add(Account(
        id="acc_q1567", iban="NL91TESTQUERY01567", name="Main", balance=1000.0, currency="EUR",
        is_active=True, is_manual=False, is_own_account=True,
    ))
    db.add(Category(id="cat_q1567_shopping", name="Shopping"))
    await db.flush()
    for i, (shop, amount) in enumerate(zip(SHOPS, AMOUNTS, strict=True)):
        db.add(Transaction(
            id=f"tx_q1567_{i}", account_id="acc_q1567", booking_date=today, value_date=today,
            amount=-amount, currency="EUR", counterparty_name=shop, description=f"{shop} purchase",
            category_id="cat_q1567_shopping",
        ))
    await db.commit()


async def _ask(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch, args: dict[str, Any], *, share: bool
) -> tuple[str, list[str]]:
    """Run the agent through one `query` call and a final answer, with the setting as given.

    Returns everything the provider was handed on every call (the system prompt and the messages,
    casefolded) and the row labels of the tool result it received.
    """
    monkeypatch.setattr(get_settings(), "ASSISTANT_SHARE_TRANSACTIONS", share)
    monkeypatch.setattr("app.services.llm_providers.active_config", lambda: ("openai", "k", "m"))
    scripted = [json.dumps({"tool": "query", "args": args}), json.dumps({"final": {"reply": "Done."}})]
    calls: list[tuple[str, list[dict[str, str]]]] = []

    async def fake_chat(*_args: Any, **kwargs: Any) -> str:
        calls.append((kwargs["system"], [dict(m) for m in kwargs["messages"]]))
        return scripted[len(calls) - 1]

    monkeypatch.setattr("app.services.llm_providers.chat_completion", fake_chat)
    result = await assistant_agent.run_agent(db, [{"role": "user", "content": "How is my month?"}], "en")
    assert result.source == "llm" and len(calls) == 2, "the agent did not run as scripted"
    everything = " ".join(system + json.dumps(messages) for system, messages in calls).casefold()
    tool_result = next(m["content"] for m in calls[-1][1] if m["content"].startswith("TOOL_RESULT: "))
    rows = json.loads(tool_result.removeprefix("TOOL_RESULT: "))["rows"]
    return everything, [row["label"] for row in rows]


def _eur(amount: float) -> Money:
    return from_float(amount, "EUR")


def _named(everything: str) -> list[str]:
    return [shop for shop in SHOPS if shop.casefold() in everything]


@pytest.mark.asyncio
@pytest.mark.parametrize("intent", ["top_merchants", "biggest_expense", "last_payment"])
async def test_no_shop_leaves_when_the_question_names_none(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, intent: str
) -> None:
    """The three cases the issue names, on real rows.

    `last_payment` passed before the fix: its payee stands only in the answer's own entity, which
    the tool result does not carry. It is here so that it stays that way.
    """
    await _seed(db_session)
    everything, _labels = await _ask(
        db_session, monkeypatch, {"intent": intent, "period": "this_month"}, share=False
    )
    assert _named(everything) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("intent", ["top_merchants", "biggest_expense"])
async def test_the_rows_go_numbered_off_and_named_on(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, intent: str
) -> None:
    """The rows still reach the provider with the switch off, numbered, and named with it on.

    The second half is the control: it shows these tests see a name when one is sent, so the
    silence above is the gate and not a query that answered nothing.
    """
    await _seed(db_session)
    args = {"intent": intent, "period": "this_month"}
    expected = list(SHOPS) if intent == "top_merchants" else [SHOPS[0]]
    _everything, off = await _ask(db_session, monkeypatch, args, share=False)
    _everything, on = await _ask(db_session, monkeypatch, args, share=True)
    assert off == [f"shop {i}" for i in range(1, len(expected) + 1)]
    assert on == expected


@pytest.mark.asyncio
async def test_the_shop_the_question_names_is_the_only_name_that_goes(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A question about one shop carries that shop, in any case, and the ranking around it stays numbered."""
    await _seed(db_session)
    everything, labels = await _ask(
        db_session, monkeypatch,
        {"intent": "top_merchants", "entity": SHOPS[1].upper(), "period": "this_month"}, share=False,
    )
    assert _named(everything) == [SHOPS[1]]
    assert labels == ["shop 1", SHOPS[1], "shop 2"]


@pytest.mark.asyncio
@pytest.mark.parametrize("intent", sorted(assistant_agent._COUNTERPARTY_QUERY_INTENTS))
async def test_every_intent_in_the_register_goes_numbered(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, intent: str
) -> None:
    """Every intent the code lists, on an answer that names the three shops beside a category.

    Most of these answer only from a recurring history, so the answer is handed in rather than
    seeded: what is under test is the step between an answer and the provider, which is one step
    for every intent. The category row keeps its name, as the envelope rows of `save_tips` do.
    """
    async def answer(_db: AsyncSession, query: AssistantQuery, *, source: str) -> AssistantAnswer:
        rows = [AssistantRow(label=shop, amount=_eur(amount)) for shop, amount in zip(SHOPS, AMOUNTS, strict=True)]
        return AssistantAnswer(
            understood=True, intent=query.intent, value=_eur(240.0), source=source, currency="EUR",
            rows=[*rows, AssistantRow(label="Shopping", amount=_eur(15.0))],
        )

    monkeypatch.setattr("app.services.assistant.execute_query", answer)
    await _seed(db_session)
    everything, labels = await _ask(
        db_session, monkeypatch, {"intent": intent, "period": "this_month"}, share=False
    )
    assert _named(everything) == []
    assert labels == ["shop 1", "shop 2", "shop 3", "Shopping"]


@pytest.mark.asyncio
async def test_a_shop_keeps_its_number_for_the_whole_answer(db_session: AsyncSession) -> None:
    """Two tool calls in one answer: each used to start at "shop 1", so two different shops went by
    one name and the model added them up. The numbering is the answer's, across calls and tools."""
    await _seed(db_session)
    pseudonyms: dict[str, int] = {}
    today = today_local()
    query = AssistantQuery(intent="top_merchants", date_from=today.replace(day=1), date_to=today)
    first = await assistant_agent._query_rows_for_provider(
        db_session, query, [AssistantRow(label=SHOPS[0], amount=_eur(120.0)),
                            AssistantRow(label=SHOPS[1], amount=_eur(80.0))],
        share_transactions=False, pseudonyms=pseudonyms,
    )
    second = await assistant_agent._query_rows_for_provider(
        db_session, query, [AssistantRow(label=SHOPS[2], amount=_eur(40.0)),
                            AssistantRow(label=SHOPS[0], amount=_eur(60.0))],
        share_transactions=False, pseudonyms=pseudonyms,
    )
    split = assistant_agent._breakdown_for_provider(
        [{"label": SHOPS[1], "value": 80.0}, {"label": SHOPS[2], "value": 40.0}],
        share_transactions=False, pseudonyms=pseudonyms,
    )
    assert [row["label"] for row in first] == ["shop 1", "shop 2"]
    assert [row["label"] for row in second] == ["shop 3", "shop 1"]
    assert [slice_["label"] for slice_ in split] == ["shop 2", "shop 3"]
