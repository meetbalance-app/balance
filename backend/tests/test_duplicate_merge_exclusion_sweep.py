"""ADR-0013 part 2 — the detection/learning/import sweep. A soft-merged duplicate
(``duplicate_of_id`` set) must also be invisible to the portable data export, the
statement-import duplicate matcher, and recurring-expense detection, so a hidden losing row
cannot be re-exported, be matched against on a fresh import, or inflate a recurring group's
occurrence count. Representative coverage of the sweep; each asserts the excluded outcome, so
it fails before the query filter and passes after. Money stays Float.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import bank_statement_import, data_export, recurring_expenses
from app.services.bank_importers import BankStatementTransaction

pytestmark = pytest.mark.asyncio


async def _account(db: AsyncSession) -> Account:
    acc = Account(
        id="acc_sweep", iban="NL00SWEEP000000001", name="EB account", balance=0.0,
        currency="EUR", is_active=True, is_manual=False, is_own_account=True,
    )
    db.add(acc)
    await db.flush()
    return acc


async def test_data_export_omits_merged_duplicate(db_session):
    acc = await _account(db_session)
    db_session.add_all([
        Transaction(id="t_keep", account_id=acc.id, booking_date=date(2026, 6, 1),
                    value_date=date(2026, 6, 1), amount=-25.0, currency="EUR"),
        Transaction(id="t_dup", account_id=acc.id, booking_date=date(2026, 6, 1),
                    value_date=date(2026, 6, 1), amount=-25.0, currency="EUR",
                    duplicate_of_id="t_keep"),
    ])
    await db_session.commit()

    bundle = await data_export.build_export_bundle(db_session)
    ids = {row["id"] for row in bundle["transactions"]}
    assert "t_keep" in ids
    assert "t_dup" not in ids  # fail-before: the hidden row is exported
    assert bundle["meta"]["transaction_count"] == 1
    assert bundle["meta"]["transaction_total"] == 1


async def test_import_duplicate_matcher_ignores_merged_duplicate(db_session):
    acc = await _account(db_session)
    db_session.add_all([
        Transaction(id="t_keep", account_id=acc.id, booking_date=date(2026, 6, 15),
                    value_date=date(2026, 6, 15), amount=-42.0, currency="EUR"),
        Transaction(id="t_dup", account_id=acc.id, booking_date=date(2026, 6, 15),
                    value_date=date(2026, 6, 15), amount=-42.0, currency="EUR",
                    duplicate_of_id="t_keep"),
    ])
    await db_session.commit()

    incoming = BankStatementTransaction(
        line_number=1, booking_date=date(2026, 6, 15), description_raw="ACME",
        merchant_clean="ACME", amount=Decimal("-42.0"),
    )
    candidates = await bank_statement_import.load_duplicate_candidates(
        db_session, acc.id, [incoming]
    )
    ids = {c.id for c in candidates}
    # A fresh import matches only the survivor, never the hidden duplicate (fail-before: both).
    assert ids == {"t_keep"}


async def test_recurring_detection_excludes_merged_duplicate_from_occurrences(db_session):
    acc = await _account(db_session)
    cat = Category(id="cat_sweep_sub", name="Streaming SWEEP")
    db_session.add(cat)
    await db_session.flush()
    # Four clean monthly charges to one merchant → a recurring group (>= _MIN_OCCURRENCES).
    for month in (2, 3, 4, 5):
        db_session.add(Transaction(
            id=f"t_sub_{month}", account_id=acc.id, booking_date=date(2026, month, 8),
            value_date=date(2026, month, 8), amount=-12.99, currency="EUR",
            category_id=cat.id, counterparty_name="Streamflix BV",
        ))
    # A soft-merged duplicate of the April charge — must NOT count as a 5th occurrence.
    db_session.add(Transaction(
        id="t_sub_dup", account_id=acc.id, booking_date=date(2026, 4, 9),
        value_date=date(2026, 4, 9), amount=-12.99, currency="EUR",
        category_id=cat.id, counterparty_name="Streamflix BV", duplicate_of_id="t_sub_4",
    ))
    await db_session.commit()

    recurring_expenses._recurring_cache.clear()
    groups = await recurring_expenses.detect_recurring_expenses(
        db_session, reference=date(2026, 6, 1)
    )
    streamflix = next(g for g in groups if g.key_value and "streamflix" in g.key_value.lower())
    assert streamflix.occurrences == 4  # fail-before: 5 (the hidden duplicate counted)
