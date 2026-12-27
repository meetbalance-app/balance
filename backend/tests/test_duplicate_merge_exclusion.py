"""ADR-0013: a soft-merged duplicate (``Transaction.duplicate_of_id`` set → the surviving row)
must be absent from every money figure and listing — the losing row is hidden, so it may not
inflate cashflow, spending, budgets, category totals, the reconcile-derived balance, or the
transaction list. These are the money-critical regression targets; each asserts the *excluded*
figure, so it fails before the caller-side ``duplicate_of_id.is_(None)`` filters and passes after.

Money stays Float; assertions use MONEY_EPSILON. The net-worth-via-manual-balance case (merging a
manual duplicate reduces the account balance, and thus net worth, by its amount) lives with the
merge-endpoint change, which owns that write.
"""
from __future__ import annotations

import math
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints._dashboard_helpers import (
    _cashflow_excluded_category_ids,
    _eb_account_ids,
    _external_cashflow_filter,
    _own_ibans,
)
from app.api.v1.endpoints.accounts import _derived_balance
from app.api.v1.endpoints.transactions import _apply_filters
from app.core.constants import MONEY_EPSILON
from app.core.money import Money
from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import cashflow, exact_figures, money_agg

pytestmark = pytest.mark.asyncio


async def _spent(db: AsyncSession, month: str, category_ids: list[str]) -> dict[str, float]:
    """The board's spend per envelope at the conversion the database holds, as numbers to compare
    (`_sum_spending_for_month_in_base`, #1849); NaN where it is withheld."""
    from app.services import budget_envelopes, exact_figures

    exact = await budget_envelopes._sum_spending_for_month_in_base(
        db, month, category_ids, *await exact_figures.conversion(db)
    )
    return {cid: math.nan if spent is None else float(spent.amount) for cid, spent in exact.items()}

_PERIOD = [
    Transaction.booking_date >= date(2026, 6, 1),
    Transaction.booking_date <= date(2026, 6, 30),
]


async def _seed(db_session: AsyncSession) -> tuple[Account, Category]:
    """One EB payment account, a budgeted category, a real -40 expense (the survivor) and a
    -1000 expense marked as its merged duplicate. Both are external (counterparty not an own
    IBAN) so only the ``duplicate_of_id`` filter can exclude the loser — nothing else."""
    acc = Account(
        id="acc_dup", iban="NL00DUP0000000001", name="EB account", balance=0.0,
        currency="EUR", is_active=True, is_manual=False, is_own_account=True,
    )
    cat = Category(id="cat_dup_groc", name="Groceries DUP", monthly_budget=500.0)
    db_session.add_all([acc, cat])
    await db_session.flush()
    db_session.add_all([
        Transaction(id="t_keep", account_id=acc.id, booking_date=date(2026, 6, 10),
                    value_date=date(2026, 6, 10), amount=-40.0, currency="EUR",
                    category_id=cat.id, counterparty_iban="NL00EXTERNAL000009"),
        # Losing row of a confirmed duplicate → points at the survivor. Must count NOWHERE.
        Transaction(id="t_dup", account_id=acc.id, booking_date=date(2026, 6, 11),
                    value_date=date(2026, 6, 11), amount=-1000.0, currency="EUR",
                    category_id=cat.id, counterparty_iban="NL00EXTERNAL000009",
                    duplicate_of_id="t_keep"),
    ])
    await db_session.commit()
    return acc, cat


async def _cashflow_conditions(db: AsyncSession) -> list:
    """The exact scoping the dashboard summary/categories pass — EB accounts, external party,
    non-excluded categories — into which the duplicate filter is folded via _external_cashflow_filter."""
    eb_ids = await _eb_account_ids(db)
    own_ibans = await _own_ibans(db)
    excluded = await _cashflow_excluded_category_ids(db)
    return _external_cashflow_filter(eb_ids, own_ibans, excluded)


async def test_cashflow_excludes_merged_duplicate(db_session):
    await _seed(db_session)
    conds = await _cashflow_conditions(db_session)
    conversion = await exact_figures.conversion(db_session)
    result = await cashflow.compute_cashflow_in_base(
        db_session,
        base_conditions=[*_PERIOD, *conds],
        base=conversion.base,
        quotes=conversion.quotes,
        coin_prices=conversion.coin_prices,
    )
    # Only the €40 survivor is an expense; the €1000 duplicate is hidden (fail-before: 1040).
    assert result.expenses is not None and result.expenses.amount == 40


async def test_category_and_spending_totals_exclude_merged_duplicate(db_session):
    _, cat = await _seed(db_session)
    conversion = await exact_figures.conversion(db_session)
    conds = await _cashflow_conditions(db_session)
    totals = await money_agg.category_totals_in_base(
        db_session, [*_PERIOD, Transaction.amount < 0, *conds], *conversion, absolute=True
    )
    # Category donut / total spend: €40, not €1040.
    assert totals.get(cat.id) == Money(Decimal(40), "EUR")


async def test_budget_spent_excludes_merged_duplicate(db_session):
    _, cat = await _seed(db_session)
    spent = await _spent(db_session, "2026-06", [cat.id])
    # Envelope Spent counts only the survivor (fail-before: 1040).
    assert spent.get(cat.id, 0.0) == pytest.approx(40.0, abs=MONEY_EPSILON)


async def test_derived_balance_excludes_merged_duplicate(db_session):
    acc, _ = await _seed(db_session)
    total, count = await _derived_balance(db_session, acc.id)
    # Reconcile's derived balance must drop the hidden row, else it diverges from the stored
    # balance once a manual merge reverses it (fail-before: -1040.0, count 2).
    assert float(total.amount) == pytest.approx(-40.0, abs=MONEY_EPSILON)
    assert count == 1


async def test_transaction_list_hides_merged_duplicate_but_merged_only_finds_it(db_session):
    await _seed(db_session)
    base = select(Transaction.id)

    visible = (await db_session.execute(_apply_filters(base, {}))).scalars().all()
    assert "t_keep" in visible
    assert "t_dup" not in visible  # hidden from the normal list (fail-before: present)

    # The recovery surface: merged_only returns ONLY the hidden duplicates so a user can find
    # and undo one without database access.
    hidden = (await db_session.execute(
        _apply_filters(base, {"merged_only": True})
    )).scalars().all()
    assert hidden == ["t_dup"]
