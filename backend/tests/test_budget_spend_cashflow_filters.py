"""BH-05 / BH-02: budget-envelope Spent (and the overspend/pace-alert spend) must exclude the
same non-spend noise the dashboard category total excludes — internal transfers, own-account
transfers, and excluded-from-cashflow categories — or an envelope over-reports spend and fires a
false overspend alert. Manual-account budgeted spend is intentionally still counted (unlike the
dashboard's EnableBanking-only scope). Money stays Float; assertions use MONEY_EPSILON.
"""
from __future__ import annotations

import math
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.core.money import Money
from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import alerts

pytestmark = pytest.mark.asyncio


async def _spent(db: AsyncSession, month: str, category_ids: list[str]) -> dict[str, float]:
    """The board's spend per envelope at the conversion the database holds, as numbers to compare
    (`_sum_spending_for_month_in_base`, #1849); NaN where it is withheld."""
    from app.services import budget_envelopes, exact_figures

    exact = await budget_envelopes._sum_spending_for_month_in_base(
        db, month, category_ids, *await exact_figures.conversion(db)
    )
    return {cid: math.nan if spent is None else float(spent.amount) for cid, spent in exact.items()}


async def _seed_two_own_accounts(db_session: AsyncSession) -> tuple[Account, Account]:
    a = Account(id="acc_bh05_a", iban="NL00BH05AAAA00001", name="EB account", balance=0.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True)
    b = Account(id="acc_bh05_b", iban="NL00BH05BBBB00002", name="Own savings", balance=0.0,
                currency="EUR", is_active=True, is_manual=True, is_own_account=True)
    db_session.add_all([a, b])
    await db_session.flush()
    return a, b


async def test_envelope_and_alert_spend_exclude_internal_and_own_transfers(db_session):
    a, b = await _seed_two_own_accounts(db_session)
    cat = Category(id="cat_bh05_groc", name="Groceries BH05", monthly_budget=200.0)
    db_session.add(cat)
    db_session.add_all([
        # normal external spend — counts
        Transaction(id="t_a", account_id=a.id, booking_date=date(2026, 5, 3),
                    value_date=date(2026, 5, 3), amount=-50.0, currency="EUR",
                    category_id=cat.id, counterparty_iban="NL00EXTERNAL000009"),
        # matcher-flagged internal transfer — must NOT count
        Transaction(id="t_b", account_id=a.id, booking_date=date(2026, 5, 4),
                    value_date=date(2026, 5, 4), amount=-80.0, currency="EUR",
                    category_id=cat.id, is_internal_transfer=True, counterparty_iban=b.iban),
        # own-account transfer, not matcher-flagged — must NOT count (own-IBAN exclusion)
        Transaction(id="t_c", account_id=a.id, booking_date=date(2026, 5, 5),
                    value_date=date(2026, 5, 5), amount=-30.0, currency="EUR",
                    category_id=cat.id, counterparty_iban=b.iban),
    ])
    await db_session.commit()

    # Envelope Spent: only the €50 external spend counts (fail-before: 160 = 50 + 80 + 30).
    spent = await _spent(db_session, "2026-05", [cat.id])
    assert spent[cat.id] == pytest.approx(50.0, abs=MONEY_EPSILON)

    # Overspend/pace-alert spend now uses the SAME filter → identical figure (fail-before: 80 = 50 + 30).
    rows, _ = await alerts._load_budget_spend(db_session, date(2026, 5, 31))
    groc = next(r for r in rows if r.category_id == cat.id)
    # Exact since #1849: Money in the base.
    assert groc.spent_full == Money(Decimal("50.00"), "EUR")
    # Aligned: envelope Spent == alert spend for the same category-month.
    assert float(groc.spent_full.amount) == pytest.approx(spent[cat.id], abs=MONEY_EPSILON)


async def test_envelope_spend_excludes_excluded_from_cashflow_category(db_session):
    a, _ = await _seed_two_own_accounts(db_session)
    excl = Category(id="cat_bh05_excl", name="Own transfers BH05", monthly_budget=100.0,
                    is_excluded_from_cashflow=True)
    db_session.add(excl)
    db_session.add(
        Transaction(id="t_excl", account_id=a.id, booking_date=date(2026, 5, 6),
                    value_date=date(2026, 5, 6), amount=-100.0, currency="EUR",
                    category_id=excl.id, counterparty_iban="NL00EXTERNAL000009"),
    )
    await db_session.commit()

    # A category the user excluded from cashflow contributes nothing to budget spend (fail-before: 100).
    spent = await _spent(db_session, "2026-05", [excl.id])
    assert spent.get(excl.id, 0.0) == pytest.approx(0.0, abs=MONEY_EPSILON)
