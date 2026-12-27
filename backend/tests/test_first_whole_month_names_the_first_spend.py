"""The first-whole-month route names the cashflow's first day with money out (#2150, item 6).

The category trend card counts the months the ledger spans for its empty year, and only once the
ledger holds spending: a year of income alone has no month for the spending trends (her B16 of
5 October 2026). It could see spending only in the two years it shows, so a ledger whose spending
lay further back read "You have none yet". The route names the first day with money out on the
cashflow filter beside the first booking day, and the card reads that.
"""
from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio

YEAR = 2024


async def _seed(db: AsyncSession, *, spend: bool) -> None:
    db.add(Account(id="acc_2150_fs", iban="NL00FSPD0000021506", name="Current", balance=0.0,
                   currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    await db.flush()
    db.add(Transaction(id="t_2150_salary", account_id="acc_2150_fs", booking_date=date(YEAR, 3, 15),
                       amount=2000.0, currency="EUR", category_id="cat_salary"))
    if spend:
        db.add(Transaction(id="t_2150_shop", account_id="acc_2150_fs", booking_date=date(YEAR, 6, 3),
                           amount=-30.0, currency="EUR", category_id="cat_groceries"))
    await db.commit()


async def test_the_first_spend_is_named_beside_the_first_booking(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session, spend=True)
    body = (await client.get("/api/v1/dashboard/first-whole-month")).json()
    assert body["cashflow_first_day"] == f"{YEAR}-03-15"
    assert body["cashflow_first_spend_day"] == f"{YEAR}-06-03"


async def test_a_ledger_of_income_alone_names_no_spend(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session, spend=False)
    body = (await client.get("/api/v1/dashboard/first-whole-month")).json()
    assert body["cashflow_first_day"] == f"{YEAR}-03-15"
    assert body["cashflow_first_spend_day"] is None
