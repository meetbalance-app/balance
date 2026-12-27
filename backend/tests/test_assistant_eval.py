"""Eval harness for the deterministic assistant parser (F1 quality gate).

A curated set of natural-language questions with their expected intent (and, where
relevant, period/entity). The local parser is the assistant's deterministic oracle,
so this runs with no LLM and guards against regressions in intent classification as
we keep iterating on the copilot. Failures print the full mismatch list + accuracy.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import assistant as assistant_service

_TODAY = date(2026, 6, 20)
_FIXTURES = json.loads((Path(__file__).parent / "fixtures" / "assistant_eval.json").read_text())


async def _seed_eval(db: AsyncSession) -> None:
    """A representative single-user dataset so entity resolution has things to match."""
    db.add(
        Account(
            id="acc_main", iban="NL00EVAL0000000001", name="Main", balance=2500.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
            savings_goal=5000.0,
        )
    )
    db.add_all([
        Category(id="cat_e_groceries", name="Groceries", monthly_budget=300.0),
        Category(id="cat_e_rent", name="Rent", monthly_budget=1200.0),
        Category(id="cat_e_transport", name="Transport"),
        Category(id="cat_e_restaurants", name="Restaurants"),
        Category(id="cat_e_energy", name="Energy"),
    ])
    await db.flush()

    def txn(tid, day, amount, cat, name):
        return Transaction(
            id=tid, account_id="acc_main", booking_date=day, value_date=day, amount=amount,
            currency="EUR", category_id=cat, counterparty_name=name, is_internal_transfer=False,
        )

    db.add_all([
        txn("e1", date(2026, 6, 3), -90.0, "cat_e_groceries", "Albert Heijn"),
        txn("e2", date(2026, 5, 9), -85.0, "cat_e_groceries", "Albert Heijn"),
        txn("e3", date(2026, 6, 7), -1200.0, "cat_e_rent", "Landlord BV"),
        txn("e4", date(2026, 6, 11), -45.0, "cat_e_transport", "Shell"),
        txn("e5", date(2026, 6, 14), -16.0, None, "Netflix"),
        txn("e6", date(2026, 6, 5), 2600.0, None, "Employer BV"),
    ])
    await db.commit()


@pytest.mark.asyncio
async def test_assistant_eval_accuracy(db_session: AsyncSession) -> None:
    await _seed_eval(db_session)

    failures: list[str] = []
    for case in _FIXTURES:
        q = case["q"]
        query = await assistant_service.parse_question_local(db_session, q, today=_TODAY)
        # intent: null asserts the parser correctly declines off-topic / nonsense input.
        if case["intent"] is None:
            if query is not None:
                failures.append(f"{q!r}: expected not-understood but got {query.intent!r}")
            continue
        if query is None:
            failures.append(f"{q!r}: not understood (expected {case['intent']})")
            continue
        if query.intent != case["intent"]:
            failures.append(f"{q!r}: intent {query.intent!r} != expected {case['intent']!r}")
            continue
        if "period" in case and query.period_label != case["period"]:
            failures.append(f"{q!r}: period {query.period_label!r} != expected {case['period']!r}")
            continue
        if "days" in case:
            span = (query.date_to - query.date_from).days + 1
            if span != case["days"] or query.date_to != _TODAY:
                failures.append(f"{q!r}: window {span}d ending {query.date_to} != expected {case['days']}d ending {_TODAY}")
                continue
        if "from" in case and query.date_from.isoformat() != case["from"]:
            failures.append(f"{q!r}: from {query.date_from.isoformat()} != expected {case['from']}")
            continue
        if "to" in case and query.date_to.isoformat() != case["to"]:
            failures.append(f"{q!r}: to {query.date_to.isoformat()} != expected {case['to']}")
            continue
        if "entity" in case:
            ent = (query.entity or "").lower()
            if case["entity"].lower() not in ent:
                failures.append(f"{q!r}: entity {query.entity!r} missing {case['entity']!r}")

    total = len(_FIXTURES)
    passed = total - len(failures)
    accuracy = passed / total * 100
    report = "\n".join(failures)
    print(f"\n[assistant eval] parser accuracy {accuracy:.0f}% ({passed}/{total})")
    assert not failures, (
        f"Assistant parser accuracy {accuracy:.0f}% ({passed}/{total}). Mismatches:\n{report}"
    )
