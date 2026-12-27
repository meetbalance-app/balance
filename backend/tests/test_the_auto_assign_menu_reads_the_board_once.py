"""The auto-assign menu reads the month once for all eight lines (#1597).

The preview planned its eight strategies one after another, and each walked the board, read what is
still coming and measured Ready to assign from nothing, though none of the three depends on the
strategy. They share those steps now, and every line is still the plan its strategy makes when it
is asked for on its own, compared with a tolerance as money is (ADR-0003).
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Awaitable, Callable
from datetime import date
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import budget_envelopes, budget_planned

pytestmark = pytest.mark.asyncio

_MONTH = "2026-06"


def _envelope(month: str, category_id: str, budgeted: float) -> BudgetEnvelope:
    return BudgetEnvelope(
        id=f"env_1597_{category_id}_{month}", month_key=month, category_id=category_id,
        opening_balance=0.0, budgeted_amount=budgeted, spent_amount=0.0, closing_balance=budgeted,
        rollover_in=0.0, rollover_out=0.0, status="open",
    )


def _booking(tid: str, day: date, amount: float, category_id: str | None) -> Transaction:
    return Transaction(
        id=f"txn_1597_{tid}", account_id="acc_1597_auto", booking_date=day, value_date=day,
        amount=amount, currency="EUR", category_id=category_id,
    )


async def test_the_menu_reads_the_month_once_and_every_line_is_its_own_plan(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_session.add(Account(id="acc_1597_auto", iban="NL91AUTO0000015971", name="Payment account",
                           balance=1000.0, currency="EUR", is_active=True, is_manual=False,
                           is_own_account=True))
    # Two envelopes with a target, in this month and the one before, and nothing else on the board.
    for category in (await db_session.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
        if category.id in ("cat_groceries", "cat_dining"):
            category.target_type = "monthly"
            category.target_amount = 300.0 if category.id == "cat_groceries" else 50.0
    for month, groceries, dining in (("2026-05", 250.0, 80.0), (_MONTH, 100.0, 120.0)):
        db_session.add_all([_envelope(month, "cat_groceries", groceries), _envelope(month, "cat_dining", dining)])
    db_session.add_all([
        _booking("groceries", date(2026, 5, 9), -210.0, "cat_groceries"),
        _booking("dining", date(2026, 5, 12), -60.0, "cat_dining"),
        _booking("income", date(2026, 6, 1), 1000.0, None),
    ])
    await db_session.commit()

    reads: Counter[str] = Counter()

    def counted(name: str, real: Callable[..., Awaitable[Any]]) -> Callable[..., Awaitable[Any]]:
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            reads[name] += 1
            return await real(*args, **kwargs)

        return wrapper

    monkeypatch.setattr(
        budget_envelopes, "month_rows_and_walk", counted("walk", budget_envelopes.month_rows_and_walk)
    )
    monkeypatch.setattr(
        budget_envelopes, "compute_ready_to_assign", counted("pool", budget_envelopes.compute_ready_to_assign)
    )
    monkeypatch.setattr(
        budget_planned, "planned_for_month", counted("planned", budget_planned.planned_for_month)
    )

    response = await client.get("/api/v1/budgets/envelopes/auto-assign", params={"month_key": _MONTH})
    assert response.status_code == 200, response.text
    options = response.json()["options"]

    assert reads == {"walk": 1, "planned": 1, "pool": 1}
    assert [option["strategy"] for option in options] == list(budget_envelopes.AUTO_ASSIGN_STRATEGIES)
    assert any(abs(option["wanted"]) > 0.005 for option in options), "a menu that moves money"
    # EVERY LINE IS THE PLAN ITS STRATEGY MAKES ON ITS OWN: the figures did not change.
    for option in options:
        alone = await budget_envelopes.plan_auto_assign(
            db_session, month_key=_MONTH, strategy=option["strategy"]
        )
        assert option["applies"] == float(alone.applies.amount), option["strategy"]
        assert option["wanted"] == float(alone.wanted.amount), option["strategy"]
