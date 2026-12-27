"""#1744 — the first whole month, per scope, from the server.

A month counts only when the ledger reaches its 1st (#1538, #1622). The rule is on the server
(`observed_months`), and the server reads it per scope: the dashboard's figures on the cashflow
filter, the envelope board on its spend filters. The screens beside those figures applied it
themselves, to `/transactions/date-range`, which counts every account: a hand-kept account with
older bookings made a month whole there that the cashflow figures had only seen part of. So the
server now says, per scope, which month is the first whole one, and the screens read that.

The ledger below: a hand-kept account from 10 January, a linked account from 15 March, and on the
linked account one booking of 1 February in a category left out of the totals. The date range
starts on 10 January; the cashflow figures see the linked account only and nothing left out, so
from 15 March, and their first whole month is April; the board counts the hand-kept account too, so
its first whole month is February.

A per-day figure on the cashflow filter asks for a day, not a month (#1975): the spending pulse on
both surfaces divided by the days from the date range's 10 January. The route names the cashflow's
first day beside its first whole month, 15 March here, and those cards read it.
"""
from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio

YEAR = 2025


async def _seed(db: AsyncSession) -> None:
    db.add_all([
        Account(id="acc_fw_linked", iban="NL00FWLM0000017441", name="Current", balance=0.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True),
        Account(id="acc_fw_manual", iban="NL00FWLM0000017442", name="Cash", balance=0.0,
                currency="EUR", is_active=True, is_manual=True, is_own_account=True),
        Category(id="cat_fw_out", name="Left out 1744", is_excluded_from_cashflow=True),
    ])
    await db.flush()
    db.add_all([
        Transaction(id="t_fw_manual", account_id="acc_fw_manual", booking_date=date(YEAR, 1, 10),
                    amount=-20.0, currency="EUR", category_id="cat_groceries"),
        Transaction(id="t_fw_out", account_id="acc_fw_linked", booking_date=date(YEAR, 2, 1),
                    amount=-50.0, currency="EUR", category_id="cat_fw_out"),
        Transaction(id="t_fw_linked", account_id="acc_fw_linked", booking_date=date(YEAR, 3, 15),
                    amount=-30.0, currency="EUR", category_id="cat_groceries"),
    ])
    await db.commit()


async def test_each_scope_names_its_own_first_whole_month(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)
    date_range = (await client.get("/api/v1/transactions/date-range")).json()
    assert date_range["earliest"] == f"{YEAR}-01-10"

    response = await client.get("/api/v1/dashboard/first-whole-month")
    assert response.status_code == 200
    assert response.json() == {
        "cashflow": f"{YEAR}-04-01",
        "spend": f"{YEAR}-02-01",
        "cashflow_first_day": f"{YEAR}-03-15",
        "cashflow_first_spend_day": f"{YEAR}-03-15",
    }


async def test_an_empty_ledger_has_no_whole_month(client: AsyncClient) -> None:
    response = await client.get("/api/v1/dashboard/first-whole-month")
    assert response.status_code == 200
    assert response.json() == {
        "cashflow": None, "spend": None, "cashflow_first_day": None, "cashflow_first_spend_day": None,
    }
