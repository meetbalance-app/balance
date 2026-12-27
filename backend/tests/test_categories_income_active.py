"""Coverage for GET /categories/income-active — the salary-cycle income picker.

Only categories that are net-positive over the look-back window (real income)
and have a non-internal incoming transaction are returned; expense categories
that only saw a one-off refund, and categories whose only inflow is an internal
transfer, are excluded.
"""
from __future__ import annotations

from datetime import timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction


@pytest.mark.asyncio
async def test_income_active_categories_filters_to_net_positive(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    today = today_local()
    recent = today - timedelta(days=30)

    db_session.add(
        Account(
            id="acc_income_active",
            iban="NL91TESTINCOMEACT",
            name="Income-active test account",
            balance=0.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
            is_own_account=True,
        )
    )
    db_session.add_all(
        [
            Category(id="cat_inc_active", name="Income Active", color="#5f8068", icon="tag", parent_id="cat_income"),
            # A spending category that is net-positive for a while (reimbursements) — not income (#1338).
            Category(id="cat_exp_reimbursed", name="Reimbursed", color="#b5786b", icon="tag"),
            Category(id="cat_exp_refund", name="Expense Refund", color="#b5786b", icon="tag"),
            Category(id="cat_xfer_only", name="Transfer Only", color="#5f8f86", icon="tag"),
        ]
    )
    db_session.add_all(
        [
            # Net-positive income category → included.
            Transaction(id="t_inc_1", account_id="acc_income_active", booking_date=recent,
                        value_date=recent, amount=2000.0, currency="EUR",
                        category_id="cat_inc_active", is_internal_transfer=False),
            # Expense category with a one-off refund but net-negative → excluded.
            Transaction(id="t_exp_1", account_id="acc_income_active", booking_date=recent,
                        value_date=recent, amount=-500.0, currency="EUR",
                        category_id="cat_exp_refund", is_internal_transfer=False),
            Transaction(id="t_exp_2", account_id="acc_income_active", booking_date=recent,
                        value_date=recent, amount=30.0, currency="EUR",
                        category_id="cat_exp_refund", is_internal_transfer=False),
            # A spending category, net-positive: the kind says it is not income → excluded (#1338).
            Transaction(id="t_reimb_1", account_id="acc_income_active", booking_date=recent,
                        value_date=recent, amount=40.0, currency="EUR",
                        category_id="cat_exp_reimbursed", is_internal_transfer=False),
            # Only inflow is an internal transfer → excluded.
            Transaction(id="t_xfer_1", account_id="acc_income_active", booking_date=recent,
                        value_date=recent, amount=5000.0, currency="EUR",
                        category_id="cat_xfer_only", is_internal_transfer=True),
        ]
    )
    await db_session.commit()

    resp = await client.get("/api/v1/categories/income-active?months=12")
    assert resp.status_code == 200
    ids = {c["id"] for c in resp.json()}
    assert "cat_inc_active" in ids
    assert "cat_exp_refund" not in ids
    assert "cat_xfer_only" not in ids
    assert "cat_exp_reimbursed" not in ids
