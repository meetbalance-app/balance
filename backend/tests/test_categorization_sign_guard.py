"""The engine never files a payment OUT under income, whichever stage proposed it.

Her ruling of 12 August, and the measurement that redirected it. She expected the memory to be the
source — it answers at certainty 1.0 and has no sign test, so one positive payment from a party
teaches it to answer income for every later one. Counted on the live database, of 182 negative
transactions sitting in the income subtree:

    176  put there by the MODEL
      6  put there by the memory
      0  set by hand

So a check on the memory alone would have caught one in thirty. The refusal sits where a stage
becomes the ANSWER, which is the one place both sources pass through, and the model's own fallback
gets the same treatment on the way out.

What is NOT tested here: whether the model's other guesses are any good. Only the contradiction.
"""
from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.categorization_governance import CategorizationDecision
from app.models.category import Category
from app.models.category_memory import CategoryMemory
from app.models.rule import Rule
from app.models.transaction import Transaction
from app.services.categorization import apply_categorization, load_income_category_ids
from app.services.category_memory import normalize_name


@pytest.mark.asyncio
async def test_the_income_set_is_the_tree_and_not_a_name_prefix(db_session: AsyncSession) -> None:
    """`cat_salary` is income and its id says nothing about that — only the parent link does."""
    ids = await load_income_category_ids(db_session)
    assert "cat_income" in ids
    assert "cat_salary" in ids, "an id-prefix rule would miss this one, and one in the tree does"
    assert "cat_groceries" not in ids


@pytest.mark.asyncio
async def test_a_memory_hit_does_not_file_a_payment_out_as_income(
    db_session: AsyncSession,
) -> None:
    """The memory answers at 1.0 and has no sign test; the engine refuses it anyway."""
    name = "Green Solutions Unlimited"
    day = today_local()
    db_session.add(
        Account(
            id="acc_sign", iban="NL91TESTSIGN00001", name="Sign test", balance=0.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db_session.add(
        CategoryMemory(
            key_kind="name", key_value=normalize_name(name) or "", category_id="cat_income_other"
        )
    )
    out = Transaction(
        id="t_sign_out", account_id="acc_sign", booking_date=day, value_date=day,
        amount=-3146.0, currency="EUR", counterparty_name=name,
        category_id="cat_uncategorized",
    )
    incoming = Transaction(
        id="t_sign_in", account_id="acc_sign", booking_date=day, value_date=day,
        amount=3146.0, currency="EUR", counterparty_name=name,
        category_id="cat_uncategorized",
    )
    db_session.add_all([out, incoming])
    await db_session.commit()

    await apply_categorization(db_session, [out, incoming])
    await db_session.commit()

    income_ids = await load_income_category_ids(db_session)
    assert out.category_id not in income_ids, "a payment out was filed as income"
    assert incoming.category_id == "cat_income_other", "the direction it agrees with still stands"


@pytest.mark.asyncio
async def test_the_refusal_is_recorded_rather_than_silent(db_session: AsyncSession) -> None:
    """A rejected stage keeps its evidence in the trace — the engine says what it declined.

    Until #1018 this test asserted only that the income subtree exists, which is a fact about the
    seed and not about the engine. The trace layer `rejected_sign_contradiction` is written where a
    stage is refused for its direction (`_collect_deterministic_evidence`), and the decision row
    keeps the whole trace under `explanation_json["stage_trace"]` — so the assertion reads it back.
    """
    rows = await db_session.execute(select(Category.id).where(Category.parent_id == "cat_income"))
    assert set(rows.scalars().all()), "the income subtree must exist for the rule to read"

    name = "DWR Notarissen"
    day = today_local()
    db_session.add(
        Account(
            id="acc_sign_trace", iban="NL91TESTSIGN00002", name="Sign trace", balance=0.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db_session.add(
        CategoryMemory(
            key_kind="name", key_value=normalize_name(name) or "", category_id="cat_income_other"
        )
    )
    out = Transaction(
        id="t_trace_out", account_id="acc_sign_trace", booking_date=day, value_date=day,
        amount=-1188.70, currency="EUR", counterparty_name=name, category_id="cat_uncategorized",
    )
    incoming = Transaction(
        id="t_trace_in", account_id="acc_sign_trace", booking_date=day, value_date=day,
        amount=1188.70, currency="EUR", counterparty_name=name, category_id="cat_uncategorized",
    )
    db_session.add_all([out, incoming])
    await db_session.commit()

    await apply_categorization(db_session, [out, incoming])
    await db_session.commit()

    def _layers(transaction_id: str) -> list[str]:
        # `_trace_step` files the layer under `detail`, beside the stage's own detail keys.
        return [
            (step.get("detail") or {}).get("layer")
            for step in (decisions[transaction_id].explanation_json.get("stage_trace") or [])
        ]

    decisions = {
        row.transaction_id: row
        for row in (
            await db_session.execute(
                select(CategorizationDecision).where(
                    CategorizationDecision.transaction_id.in_(["t_trace_out", "t_trace_in"])
                )
            )
        ).scalars()
    }
    assert "rejected_sign_contradiction" in _layers("t_trace_out"), (
        "the payment out was refused income, and the trace must say so"
    )
    assert "rejected_sign_contradiction" not in _layers("t_trace_in"), (
        "money in under income is the direction the guard agrees with; nothing to record"
    )


@pytest.mark.asyncio
async def test_a_refund_lands_where_the_rule_puts_it(db_session: AsyncSession) -> None:
    """Money IN under a spending category is not a contradiction (#1018, owner decision 12 Sep).

    Before this the guard was symmetric and refused every positive amount outside the income
    subtree, so a refund the reader's own rule knew as Boodschappen fell to the default and was
    booked as Overige inkomsten — against the rule, and against what reports and envelopes expect.
    Red on the symmetric guard; the same rule on the ordinary payment is the unchanged behaviour,
    pinned beside it.
    """
    day = today_local()
    db_session.add(
        Account(
            id="acc_refund", iban="NL91TESTSIGN00003", name="Refund", balance=0.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db_session.add(
        Rule(
            pattern="albert heijn", match_field="counterparty_name",
            category_id="cat_groceries", priority=50, is_active=True,
        )
    )
    refund = Transaction(
        id="t_refund", account_id="acc_refund", booking_date=day, value_date=day,
        amount=12.50, currency="EUR", counterparty_name="Albert Heijn 1234",
        category_id="cat_uncategorized",
    )
    payment = Transaction(
        id="t_payment", account_id="acc_refund", booking_date=day, value_date=day,
        amount=-42.10, currency="EUR", counterparty_name="Albert Heijn 1234",
        category_id="cat_uncategorized",
    )
    db_session.add_all([refund, payment])
    await db_session.commit()

    await apply_categorization(db_session, [refund, payment])
    await db_session.commit()

    assert refund.category_id == "cat_groceries", "the refund goes where the rule puts it, not to income"
    assert payment.category_id == "cat_groceries"


@pytest.mark.asyncio
async def test_a_rule_at_an_income_category_still_refuses_a_payment_out(
    db_session: AsyncSession,
) -> None:
    """The direction that survives #1018: a reader's rule cannot file money OUT as income either."""
    day = today_local()
    db_session.add(
        Account(
            id="acc_rule_income", iban="NL91TESTSIGN00004", name="Rule income", balance=0.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db_session.add(
        Rule(
            pattern="green solutions", match_field="counterparty_name",
            category_id="cat_salary", priority=50, is_active=True,
        )
    )
    out = Transaction(
        id="t_rule_out", account_id="acc_rule_income", booking_date=day, value_date=day,
        amount=-3146.0, currency="EUR", counterparty_name="Green Solutions Unlimited",
        category_id="cat_uncategorized",
    )
    db_session.add(out)
    await db_session.commit()

    await apply_categorization(db_session, [out])
    await db_session.commit()

    income_ids = await load_income_category_ids(db_session)
    assert out.category_id not in income_ids, "a payment out was filed as income by a rule"
