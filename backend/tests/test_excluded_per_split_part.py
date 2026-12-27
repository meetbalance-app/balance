"""Exclude from totals works per split part, not through the parent (#1342).

The envelope's spend left excluded categories out with a clause on the PARENT's category, while it
sums split parts one by one. So a split whose parent sat in an excluded category dropped its parts
in other categories — the envelope counted 30 where 90 was right — and a part filed under an
excluded category counted as spend under a counted parent. The owner's ruling of 24 September 2026:
exclude per part.
"""
from __future__ import annotations

import math
from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.budget_envelopes import month_key_for_date

pytestmark = pytest.mark.asyncio


async def _spent(db: AsyncSession, month: str, category_ids: list[str]) -> dict[str, float]:
    """The board's spend per envelope at the conversion the database holds, as numbers to compare
    (`_sum_spending_for_month_in_base`, #1849); NaN where it is withheld."""
    from app.services import budget_envelopes, exact_figures

    exact = await budget_envelopes._sum_spending_for_month_in_base(
        db, month, category_ids, *await exact_figures.conversion(db)
    )
    return {cid: math.nan if spent is None else float(spent.amount) for cid, spent in exact.items()}

GROC = "cat_groc_1342"
OUT = "cat_out_1342"


async def _seed(db: AsyncSession, *, parent: str, parts: list[tuple[str, float]]) -> str:
    db.add(Account(id="acc_1342", iban="NL00SPLT0000013421", name="Current", balance=0.0, currency="EUR",
                   is_active=True, is_manual=False, is_own_account=True))
    db.add(Category(id=GROC, name="Groceries 1342", monthly_budget=400.0))
    db.add(Category(id=OUT, name="Left out 1342", monthly_budget=0.0, is_excluded_from_cashflow=True))
    await db.flush()
    day = date(today_local().year, today_local().month, 1)
    db.add(Transaction(
        id="t_1342", account_id="acc_1342", booking_date=day, currency="EUR", category_id=parent,
        amount=sum(amount for _, amount in parts),
        splits=[{"category_id": cid, "amount": amount} for cid, amount in parts],
    ))
    await db.flush()
    return month_key_for_date(day)


async def test_an_excluded_parent_keeps_its_other_parts(db_session: AsyncSession) -> None:
    month = await _seed(db_session, parent=OUT, parts=[(OUT, -60.0), (GROC, -90.0)])
    spent = await _spent(db_session, month, [GROC])
    assert spent[GROC] == pytest.approx(90.0)


async def test_an_excluded_part_counts_nowhere(db_session: AsyncSession) -> None:
    month = await _seed(db_session, parent=GROC, parts=[(GROC, -30.0), (OUT, -60.0)])
    spent = await _spent(db_session, month, [GROC, OUT])
    assert spent[GROC] == pytest.approx(30.0)
    assert spent.get(OUT, 0.0) == pytest.approx(0.0)
