"""Recurring costs follow the same exclusions as the rest (#1714, the owner's decision of
28 September 2026).

`detect_recurring_expenses` read every payment out, while the report blocks for fixed costs and
subscriptions (scope `spend`) leave three kinds out: a category excluded from cash flow, a booking
left out of the totals, and a payment to an own account, also one the reader marked "no transfer".
So `/recurring` (which the subscriptions card reads) listed four charges where the report listed
one, and Safe to spend set all four aside as bills. Every calendar day is derived from
`today_local()`: a payment on the 10th of each of the twelve months before the running one, so each
charge is due again this month.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.report_planner import _dataset_for_widget
from app.services.report_scope import ReportFilter, scope_for_datasource

pytestmark = pytest.mark.asyncio

_SAVINGS_IBAN = "NL00TEST0000001714"
#: name: (counterparty IBAN, amount, the row's own fields).
_CHARGES: dict[str, tuple[str, float, dict[str, Any]]] = {
    # The control: an ordinary direct debit, in every list.
    "Fitclub": ("NL00GYMS0000001714", 30.0, {}),
    # A category the reader excluded from cash flow.
    "Bouwdepot Bank": ("NL00BDEP0000001714", 250.0, {"category_id": "cat_1714_excluded"}),
    # A booking left out of the totals on its own.
    "Leaseco": ("NL00LEAS0000001714", 120.0, {"excluded_from_reports": True}),
    # A standing order to the reader's own savings account, marked no transfer.
    "Own savings": (_SAVINGS_IBAN, 500.0, {"is_manual_override": True}),
}


def _tenth(months_back: int) -> date:
    first = today_local().replace(day=1)
    for _ in range(months_back):
        first = (first - timedelta(days=1)).replace(day=1)
    return first.replace(day=10)


async def _ledger(db: AsyncSession) -> None:
    db.add_all([
        Category(id="cat_1714_excluded", name="Bouwdepot 1714", is_excluded_from_cashflow=True),
        Account(id="acc_1714", iban="NL00CURR0000001714", name="Current", balance=5000.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True),
        Account(id="acc_1714_savings", iban=_SAVINGS_IBAN, name="Savings", balance=1000.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                manual_account_kind="savings"),
    ])
    await db.flush()
    db.add_all([
        Transaction(
            id=f"txn_1714_{iban[4:8]}_{k}", account_id="acc_1714", booking_date=_tenth(k),
            value_date=_tenth(k), amount=-amount, currency="EUR", counterparty_name=name,
            counterparty_iban=iban, sepa_mandate_ref=f"MND-{iban[4:8]}", is_internal_transfer=False,
            **fields,
        )
        for name, (iban, amount, fields) in _CHARGES.items()
        for k in range(1, 13)
    ])
    await db.commit()


async def _report_items(db: AsyncSession) -> set[str]:
    items: set[str] = set()
    for datasource in ("fixed_costs", "subscriptions"):
        scoped = await scope_for_datasource(db, datasource, report_filter=ReportFilter.from_config(None))
        rows = await _dataset_for_widget(
            db=db, datasource_key=datasource, from_date=today_local().replace(day=1),
            to_date=today_local(), dimensions=["item"], metrics=["monthly_equivalent"],
            merged_filters={}, scoped=scoped,
        )
        items |= {str(row.get("item") or "") for row in rows}
    return items


async def test_the_three_kinds_the_report_leaves_out_are_out_of_every_recurring_list(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session)

    recurring = (await client.get("/api/v1/dashboard/recurring")).json()
    bills = (await client.get("/api/v1/dashboard/safe-to-spend")).json()["bills"]
    report = await _report_items(db_session)

    ibans = {row["counterparty_iban"] for row in recurring}
    assert ibans == {"NL00GYMS0000001714"}, f"/recurring and the subscriptions card: {ibans}"
    assert [bill["label"] for bill in bills] == ["Fitclub"], "Safe to spend's fixed costs"
    assert report == {"Fitclub"}, "the report block"
