"""`toTarget` counted a red refill envelope's overspend twice (#2826, APP-15).

`_needed_to_finish_the_month` adds three claims: the red, then "the target in full", then what is
still coming. For the kinds that read the BALANCE (`refill`, `weeklyRefill`), the target's own
formula is `X - available` (`target_needed_in_base`): with the envelope at -29 that already asks 29
more to reach X. Step 1 added the same 29 again, so one press left the envelope at X + red, above
the very target it was filling to -- and `_overfunded_by` (reduceOverfunding) then offered the same
29 back. The target step now reads the balance step 1 leaves.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.budget_envelopes import EnvelopeRow, _needed_to_finish_the_month

_MONTH = "2026-06"
_RED = "cat_groceries"


def _eur(amount: float) -> Money:
    return Money(Decimal(repr(amount)), "EUR")


@pytest.mark.asyncio
async def test_unit_refill_at_minus_29_needs_129_to_hold_100() -> None:
    """Refill to 100, the envelope at -29, nothing coming: 129 tops the balance up to exactly 100."""
    row = EnvelopeRow(
        envelope=BudgetEnvelope(
            id="env_d", month_key=_MONTH, category_id="cat_d",
            opening_balance=0.0, budgeted_amount=0.0, spent_amount=0.0,
            rollover_in=0.0, rollover_out=0.0, closing_balance=0.0, status="open",
        ),
        category=Category(
            id="cat_d", name="Groceries", monthly_budget=0.0,
            target_amount=100.0, target_type="refill",
        ),
    )
    needed = _needed_to_finish_the_month(
        row, available=_eur(-29.0), coming=_eur(0.0), month_key=_MONTH, base="EUR",
    )
    assert needed is not None
    assert needed.amount == Decimal("129"), (
        f"clear the red (29) then top the balance up to 100 (100): 129 in all; got {needed.amount}"
    )


async def _seed(db: AsyncSession) -> None:
    """1000 in, 29 spent on Groceries (nothing assigned), Groceries with a refill target of 100;
    every other seeded category off the board. Ready to assign is 971: no cap binds."""
    db.add(
        Account(
            id="acc_audit_d", iban="NL91AUDITD0000001", name="Payment account",
            balance=971.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    for cat in (await db.execute(select(Category))).scalars().all():
        cat.monthly_budget = 0.0
    await db.flush()
    cat = await db.get(Category, _RED)
    assert cat is not None
    cat.target_amount = 100.0
    cat.target_type = "refill"
    db.add(
        BudgetEnvelope(
            id="env_audit_d_red", month_key=_MONTH, category_id=_RED,
            opening_balance=0.0, budgeted_amount=0.0, spent_amount=0.0,
            closing_balance=0.0, rollover_in=0.0, rollover_out=0.0, status="open",
        )
    )
    db.add_all([
        Transaction(
            id="txn_audit_d_income", account_id="acc_audit_d",
            booking_date=date(2026, 6, 1), value_date=date(2026, 6, 1),
            amount=1000.0, currency="EUR",
        ),
        Transaction(
            id="txn_audit_d_spend", account_id="acc_audit_d",
            booking_date=date(2026, 6, 10), value_date=date(2026, 6, 10),
            amount=-29.0, currency="EUR", category_id=_RED,
            counterparty_name="Supermarket", is_internal_transfer=False,
        ),
    ])
    await db.commit()


async def _board(client: AsyncClient) -> dict:
    resp = await client.get("/api/v1/budgets/envelopes", params={"month_key": _MONTH})
    assert resp.status_code == 200, resp.text
    return resp.json()


def _item(board: dict) -> dict:
    return next(i for i in board["items"] if i["category_id"] == _RED)


async def _option(client: AsyncClient, strategy: str) -> dict:
    resp = await client.get(
        "/api/v1/budgets/envelopes/auto-assign", params={"month_key": _MONTH, "strategy": strategy}
    )
    assert resp.status_code == 200, resp.text
    return next(o for o in resp.json()["options"] if o["strategy"] == strategy)


@pytest.mark.asyncio
async def test_fill_to_target_tops_a_red_refill_envelope_up_to_its_target_not_past_it(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)
    before = await _board(client)
    assert _item(before)["available_amount"] == pytest.approx(-29.0)
    # The board's own target column: 100 - (-29).
    assert _item(before)["target_needed"] == pytest.approx(129.0)

    # The menu counts what Ready to assign gives up (#2826, APP-4): the 29 of red is already off it,
    # so the 129 the row moves takes 100 out of the pool, never 129, and never 129 + 29.
    option = await _option(client, "toTarget")
    assert option["wanted"] == pytest.approx(100.0) and option["applies"] == pytest.approx(100.0), (
        f"the row moves 129, which takes 100 out of Ready to assign; the menu wants "
        f"{option['wanted']} and applies {option['applies']}"
    )


@pytest.mark.asyncio
async def test_after_fill_to_target_nothing_is_overfunded(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)
    resp = await client.post(
        "/api/v1/budgets/envelopes/auto-assign", json={"month_key": _MONTH, "strategy": "toTarget"}
    )
    assert resp.status_code == 200, resp.text
    after = await _board(client)
    held = _item(after)["available_amount"]
    back = await _option(client, "reduceOverfunding")
    assert held == pytest.approx(100.0) and back["wanted"] == pytest.approx(0.0), (
        f"one press of 'to their target' left the refill-to-100 envelope at {held}, and "
        f"'reduce overfunding' then offers {back['wanted']} back"
    )
