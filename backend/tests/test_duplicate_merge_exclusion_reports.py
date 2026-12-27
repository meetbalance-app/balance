"""ADR-0013 part 2b — the report-builder / dashboard-trends / CSV read consumers. A soft-merged
duplicate (``duplicate_of_id`` set) must also be absent from the report builder's datasources,
the income-sources trend, and the dashboard CSV export — the surfaces that build their own
conditions rather than inheriting the exclusion via ``_external_cashflow_filter``. Same shape as
the five money-critical assertions in #82: each asserts the excluded outcome (fail-before the
filter, pass-after). Money stays Float; tolerances use MONEY_EPSILON.
"""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints.dashboard_trends import income_sources_in_base
from app.core.constants import MONEY_EPSILON
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import report_planner
from app.services.report_scope import build_scope

pytestmark = pytest.mark.asyncio

_FROM, _TO = date(2026, 6, 1), date(2026, 6, 30)


async def _account(db: AsyncSession) -> Account:
    acc = Account(
        id="acc_rep", iban="NL00REP00000000001", name="EB account", balance=0.0,
        currency="EUR", is_active=True, is_manual=False, is_own_account=True,
    )
    db.add(acc)
    await db.flush()
    return acc


async def test_income_sources_excludes_merged_duplicate(db_session: AsyncSession):
    acc = await _account(db_session)
    db_session.add_all([
        Transaction(id="inc_keep", account_id=acc.id, booking_date=date(2026, 6, 5),
                    value_date=date(2026, 6, 5), amount=2000.0, currency="EUR",
                    counterparty_name="Employer BV"),
        Transaction(id="inc_dup", account_id=acc.id, booking_date=date(2026, 6, 5),
                    value_date=date(2026, 6, 5), amount=2000.0, currency="EUR",
                    counterparty_name="Employer BV", duplicate_of_id="inc_keep"),
    ])
    await db_session.commit()

    sources = await income_sources_in_base(from_date=_FROM, to_date=_TO, limit=20, db=db_session)
    employer = next(s for s in sources if s.name == "Employer BV")
    assert employer.total is not None
    assert float(employer.total.amount) == pytest.approx(2000.0, abs=MONEY_EPSILON)  # fail-before: 4000
    assert employer.count == 1


async def test_report_top_merchants_excludes_merged_duplicate(db_session: AsyncSession):
    acc = await _account(db_session)
    db_session.add_all([
        Transaction(id="m_keep", account_id=acc.id, booking_date=date(2026, 6, 7),
                    value_date=date(2026, 6, 7), amount=-50.0, currency="EUR",
                    counterparty_name="Merchant X"),
        Transaction(id="m_dup", account_id=acc.id, booking_date=date(2026, 6, 7),
                    value_date=date(2026, 6, 7), amount=-50.0, currency="EUR",
                    counterparty_name="Merchant X", duplicate_of_id="m_keep"),
    ])
    await db_session.commit()

    # Through the real scope, not around it: every transaction datasource now measures a NAMED
    # row set, and a direct call that skipped it would be testing a query the app no longer runs.
    # `spend` is what `top_merchants` carries — it counts every account, so this fixture's single
    # hand-made account is in scope and the duplicate clause is still the only thing at work here.
    scoped = await build_scope(db_session, "spend")
    rows = await report_planner._dataset_top_merchants(
        db=db_session, from_date=_FROM, to_date=_TO,
        dimensions=["merchant"], metrics=["amount"], merged_filters={},
        scoped=scoped,
    )
    # Only one merchant was seeded → one aggregate row; its amount is the single survivor's
    # spend, not both (fail-before: 100).
    assert len(rows) == 1
    assert abs(float(rows[0]["amount"])) == pytest.approx(50.0, abs=MONEY_EPSILON)


# NOTE: the dashboard CSV export (`export_transactions_csv`) also had its query filtered for
# duplicate_of_id, but an end-to-end test is blocked by a PRE-EXISTING, unrelated bug — its row
# serialization reads `txn.entry_reference`, which is not a Transaction attribute, so it
# AttributeErrors on the first row regardless of duplicates. Flagged separately; not fixed here.
