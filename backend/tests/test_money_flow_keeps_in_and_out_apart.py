"""The household money flow shows per category what came in and what went out (#1686).

On the first day of a ledger the block read "Drawdown € 81.90 · Total in € 81.90 · Uncategorized
€ 81.90" while € 75 had come in and € 156.90 had gone out: `_dataset_money_flow` netted each
category's income against its spending, so a category with both landed on one side with the
difference. The owner's decision of 1 October 2026: in and out apart, in two columns, no netting.
A category with both is now a source of the hub with what came in and a target of it with what
went out; the hub still balances, through the same Drawdown or Retained tail as before.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.report_planner import _dataset_for_widget

pytestmark = pytest.mark.asyncio

_FROM = date(2026, 6, 1)
_TO = date(2026, 6, 30)


def _txn(tid: str, amount: float, category_id: str | None) -> Transaction:
    return Transaction(
        id=tid, account_id="a_1686", booking_date=date(2026, 6, 5), value_date=date(2026, 6, 5),
        amount=amount, currency="EUR", category_id=category_id, counterparty_name="Shop",
        is_internal_transfer=False,
    )


async def _flows(db: AsyncSession, rows: list[Transaction]) -> list[dict[str, Any]]:
    db.add_all([
        Account(id="a_1686", iban="NL00FLOW0000001686", name="Main", balance=0.0, currency="EUR",
                is_active=True, is_manual=False, is_own_account=True),
        Category(id="c_1686_groc", name="Groceries 1686", monthly_budget=0.0),
    ])
    await db.flush()
    db.add_all(rows)
    await db.commit()
    return await _dataset_for_widget(
        db=db, datasource_key="money_flow", from_date=_FROM, to_date=_TO,
        dimensions=["source", "target"], metrics=["amount"], merged_filters={},
    )


def _amount(flows: list[dict[str, Any]], source: str, target: str) -> Decimal | None:
    found = [row["amount"] for row in flows if row["source"].strip() == source and row["target"].strip() == target]
    assert len(found) <= 1, (source, target, found)
    return Decimal(str(found[0])) if found else None


async def test_seventy_five_in_and_one_fifty_six_ninety_out_are_both_shown(db_session: AsyncSession) -> None:
    flows = await _flows(db_session, [_txn("in75", 75.0, None), _txn("out15690", -156.90, None)])

    assert _amount(flows, "Uncategorized", "Income") == Decimal("75.00")
    assert _amount(flows, "Income", "Uncategorized") == Decimal("156.90")
    # The hub still balances: what was spent beyond what came in came out of what was there.
    assert _amount(flows, "Drawdown", "Income") == Decimal("81.90")
    into = sum(Decimal(str(r["amount"])) for r in flows if r["target"].strip() == "Income")
    out = sum(Decimal(str(r["amount"])) for r in flows if r["source"].strip() == "Income")
    assert into == out == Decimal("156.90")


async def test_each_end_carries_the_categorys_id(db_session: AsyncSession) -> None:
    flows = await _flows(db_session, [_txn("r1", 75.0, "c_1686_groc"), _txn("s1", -156.90, "c_1686_groc")])

    (came_in,) = [r for r in flows if r["source"] == "Groceries 1686"]
    (went_out,) = [r for r in flows if r["target"] == "Groceries 1686"]
    assert came_in["source_category_id"] == went_out["target_category_id"] == "c_1686_groc"
    assert Decimal(str(came_in["amount"])) == Decimal("75.00")
    assert Decimal(str(went_out["amount"])) == Decimal("156.90")


async def test_a_category_with_one_side_stays_on_that_side(db_session: AsyncSession) -> None:
    flows = await _flows(db_session, [_txn("s2", -40.0, "c_1686_groc"), _txn("in2", 100.0, None)])

    assert _amount(flows, "Income", "Groceries 1686") == Decimal("40.00")
    assert _amount(flows, "Groceries 1686", "Income") is None
    assert _amount(flows, "Uncategorized", "Income") == Decimal("100.00")
    assert _amount(flows, "Income", "Retained") == Decimal("60.00")
