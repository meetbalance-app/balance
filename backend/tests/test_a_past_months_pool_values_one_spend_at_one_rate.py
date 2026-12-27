"""Audit 13 (finance), #2826 APP-16: a past month's Ready to assign values one spend at one rate.

`compute_ready_to_assign` is ``accounts(stock date) - sum(available) - overspent``. On a past month
the accounts term was the net-worth walk "at that day's quotes" (#1743, #1728,
`budget_rollover.budget_money_as_of`), while the envelopes come from the board's walk at ONE
conversion, today's quotes (`exact_figures.conversion`; docs "The walk is exact since #1849").
A foreign-currency spend in that month was then valued at today's rate on one side of the
subtraction and at the month's rate on the other -- "two different days in one sum", which is
what `budget_rollover.stock_date` says the stock date exists to prevent. The accounts term now
walks the day's balances and values them at the board's conversion.

Fixture (base EUR), chosen so that the answer does NOT depend on which single rate one prefers:
a EUR account holding 3000; a USD account overdrawn to -1250 by one June purchase of 1250 USD on
Groceries (a card used abroad, not yet paid off); Groceries assigned EUR 2000 in June.
At any one rate r (EUR per USD): accounts 3000 - 1250r, Groceries 2000 - 1250r, pool 1000.
June's quote is 1.25 USD/EUR (r = 0.8), today's 1.00 (r = 1). The code took the accounts at
June's quote (3000 - 1000 = 2000) and the spend at today's (Groceries 2000 - 1250 = 750): 1250.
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
from app.models.exchange_rate import ExchangeRate, ExchangeRateHistory
from app.models.transaction import Transaction

_MONTH = "2026-06"
_CAT = "cat_groceries"


async def _seed(db: AsyncSession) -> None:
    db.add_all([
        Account(
            id="acc_audit_d_eur", iban="NL91AUDITD0000003", name="Euro account",
            balance=3000.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        ),
        Account(
            id="acc_audit_d_usd", iban="NL91AUDITD0000002", name="Dollar account",
            balance=-1250.0, currency="USD", is_active=True, is_manual=False, is_own_account=True,
        ),
    ])
    # Today's quote: 1 USD per EUR. June's publications: 1.25 USD per EUR.
    db.add(ExchangeRate(currency="USD", rate=1.0, quote="1", source="ecb"))
    for day in (date(2026, 6, 1), date(2026, 6, 30)):
        db.add(ExchangeRateHistory(currency="USD", day=day, rate=0.8, quote="1.25", source="ecb"))
    for cat in (await db.execute(select(Category))).scalars().all():
        cat.monthly_budget = 0.0
    await db.flush()
    db.add(
        BudgetEnvelope(
            id="env_audit_d_fx", month_key=_MONTH, category_id=_CAT,
            opening_balance=0.0, budgeted_amount=2000.0, spent_amount=0.0,
            closing_balance=2000.0, rollover_in=0.0, rollover_out=0.0, status="open",
        )
    )
    db.add(
        Transaction(
            id="txn_audit_d_fx_out", account_id="acc_audit_d_usd",
            booking_date=date(2026, 6, 10), value_date=date(2026, 6, 10),
            amount=-1250.0, currency="USD", category_id=_CAT,
            counterparty_name="Supermarket abroad", is_internal_transfer=False,
        )
    )
    await db.commit()


@pytest.mark.asyncio
async def test_a_past_months_pool_values_one_spend_at_one_rate(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)
    resp = await client.get("/api/v1/budgets/envelopes", params={"month_key": _MONTH})
    assert resp.status_code == 200, resp.text
    board = resp.json()
    item = next(i for i in board["items"] if i["category_id"] == _CAT)
    assert board["ready_to_assign"] == pytest.approx(1000.0), (
        f"June's pool is {board['ready_to_assign']}: accounts {board.get('accounts_total')} at "
        f"June's quote, Groceries available {item['available_amount']} at today's quote; at any "
        f"one rate it is 1000"
    )
    # R18 on the screen: the pool, the envelopes and the accounts are one sum at one rate.
    assert board["accounts_total"] == pytest.approx(1750.0)
    assert item["available_amount"] == pytest.approx(750.0)
