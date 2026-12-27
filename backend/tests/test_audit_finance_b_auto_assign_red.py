"""Auto-assign charged a red envelope's overspend to Ready to assign twice (#2826, APP-4).

Since the floor ruling of 10 September 2026 Ready to assign is ``accounts - sum(max(available, 0))``
(`compute_ready_to_assign`): an envelope at -29 has ALREADY been charged to the pool through the
overspent term. Assigning 29 to it brings it to 0 and leaves the pool where it was. Auto-assign's
cap (`_plan_on_board`) subtracted the whole grant from what is left to distribute, so the part
of a grant that only clears red was charged a second time: the plan stopped short while money stayed
in Ready to assign, and its `applies` ("the total this would take out of Ready to assign") was more
than the pool actually lost. A move is now charged what it costs the pool.
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction

_MONTH = "2026-06"
_RED = "cat_groceries"
_OTHER = "cat_dining"


async def _seed(db: AsyncSession, *, income: float, red_spend: float, other_budgeted: float) -> None:
    """One payment account whose balance is what the bookings left; every seeded category off the
    board but the two under test, each with a June row."""
    db.add(
        Account(
            id="acc_audit_b", iban="NL91AUDITB0000001", name="Payment account",
            balance=round(income - red_spend, 2), currency="EUR",
            is_active=True, is_manual=False, is_own_account=True,
        )
    )
    for cat in (await db.execute(select(Category))).scalars().all():
        cat.monthly_budget = 0.0
    await db.flush()
    for cid, budgeted in ((_RED, 0.0), (_OTHER, other_budgeted)):
        db.add(
            BudgetEnvelope(
                id=f"env_audit_b_{cid}", month_key=_MONTH, category_id=cid,
                opening_balance=0.0, budgeted_amount=budgeted, spent_amount=0.0,
                closing_balance=budgeted, rollover_in=0.0, rollover_out=0.0, status="open",
            )
        )
    db.add_all([
        Transaction(
            id="txn_audit_b_income", account_id="acc_audit_b",
            booking_date=date(2026, 6, 1), value_date=date(2026, 6, 1),
            amount=income, currency="EUR",
        ),
        Transaction(
            id="txn_audit_b_spend", account_id="acc_audit_b",
            booking_date=date(2026, 6, 10), value_date=date(2026, 6, 10),
            amount=-red_spend, currency="EUR", category_id=_RED,
            counterparty_name="Supermarket", is_internal_transfer=False,
        ),
    ])
    await db.commit()


async def _board(client: AsyncClient) -> dict:
    resp = await client.get("/api/v1/budgets/envelopes", params={"month_key": _MONTH})
    assert resp.status_code == 200, resp.text
    return resp.json()


def _available(board: dict) -> dict[str, float]:
    return {i["category_id"]: i["available_amount"] for i in board["items"]}


@pytest.mark.asyncio
async def test_clearing_the_red_costs_the_pool_nothing_so_an_empty_pool_does_not_stop_it(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """129 in, 29 spent on Groceries (no budget), 100 assigned to Dining: the account holds 100,
    Dining holds 100, Groceries is at -29 and Ready to assign is 0. `toTarget` names clearing the
    red as its first step. Typed by hand, +29 on Groceries leaves Ready to assign at 0 (the red was
    already off the pool), so auto-assign may do it with an empty pool: it moved nothing."""
    await _seed(db_session, income=129.0, red_spend=29.0, other_budgeted=100.0)

    before = await _board(client)
    assert _available(before)[_RED] == pytest.approx(-29.0)
    assert before["ready_to_assign"] == pytest.approx(0.0)

    resp = await client.post(
        "/api/v1/budgets/envelopes/auto-assign", json={"month_key": _MONTH, "strategy": "toTarget"}
    )
    assert resp.status_code == 200, resp.text

    after = await _board(client)
    # Correct by the pool's own identity: pool + sum(available) + overspent = accounts (100), so
    # Groceries at 0 and Dining at 100 leave the pool at 0 -- nothing was over-drawn.
    assert after["ready_to_assign"] == pytest.approx(0.0)
    assert _available(after)[_RED] == pytest.approx(0.0), (
        "toTarget left the red standing although clearing it takes nothing from Ready to assign"
    )


@pytest.mark.asyncio
async def test_what_auto_assign_says_it_applies_is_what_leaves_ready_to_assign(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """129 in, 29 spent on Groceries, nothing assigned: the account holds 100 and Ready to assign
    is 100 (Groceries' -29 already came off it). Both envelopes carry a monthly target of 50.
    Groceries needs 79 (29 red + 50), Dining 50: together they take exactly the 100 in the pool
    (Groceries' 79 lowers the pool by 50 only). The plan instead caps the 129 of grants at 100,
    so one envelope stays 29 short and 29 stays in Ready to assign, while `applies` says 100."""
    await _seed(db_session, income=129.0, red_spend=29.0, other_budgeted=0.0)
    for cid in (_RED, _OTHER):
        cat = await db_session.get(Category, cid)
        assert cat is not None
        cat.target_amount = 50.0
        cat.target_type = "monthly"
    await db_session.commit()

    before = await _board(client)
    assert before["ready_to_assign"] == pytest.approx(100.0)

    resp = await client.post(
        "/api/v1/budgets/envelopes/auto-assign", json={"month_key": _MONTH, "strategy": "toTarget"}
    )
    assert resp.status_code == 200, resp.text
    result = resp.json()

    after = await _board(client)
    taken = round(before["ready_to_assign"] - after["ready_to_assign"], 2)
    assert taken == pytest.approx(result["applies"]), (
        f"the plan says it takes {result['applies']} out of Ready to assign; the pool lost {taken}"
    )
    assert after["ready_to_assign"] == pytest.approx(0.0)
    assert _available(after) == {_RED: pytest.approx(50.0), _OTHER: pytest.approx(50.0)}
