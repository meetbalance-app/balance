from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints._dashboard_helpers import detect_income_categories
from app.core.timezone import today_local
from app.models.account import Account
from app.services.fx_health import has_foreign_currency
from tests.test_engine import _txn


@pytest.mark.asyncio
async def test_has_foreign_currency(db_session: AsyncSession) -> None:
    db_session.add(
        Account(id="eur", iban="NL00TEST0000000001", name="EUR", balance=100.0, currency="EUR", is_active=True)
    )
    await db_session.flush()
    assert await has_foreign_currency(db_session) is False

    db_session.add(
        Account(id="usd", iban="NL00TEST0000000002", name="USD", balance=50.0, currency="usd", is_active=True)
    )
    await db_session.flush()
    assert await has_foreign_currency(db_session) is True  # case-insensitive


@pytest.mark.asyncio
async def test_has_foreign_currency_manual_asset(db_session: AsyncSession) -> None:
    """A foreign-currency MANUAL ASSET (with only EUR accounts/investments) must arm the FX
    refresh — otherwise its rate is never fetched (the old `has_foreign_currency` gated only
    Account + Investment) and its value cannot be answered on the assets page or in net worth.
    Regression for R2-d (the gating hole).

    THE INACTIVE CASE FLIPPED, and deliberately (#272). It used to assert that an inactive foreign
    asset must NOT arm the refresh, reasoning that it is not in net worth — true, and beside the
    point. `currencies_valued_without_a_rate` has no such filter, so that asset's currency still
    BLOCKED the nightly snapshot while nothing armed the refresh that would load its rate: the
    block became permanent and the log said it once a night. Whether a row counts toward a total
    and whether its currency needs a rate are two different questions."""
    from app.models.manual_asset import ManualAsset

    db_session.add(
        Account(id="eur", iban="NL00TEST0000000010", name="EUR", balance=100.0, currency="EUR", is_active=True)
    )
    await db_session.flush()
    assert await has_foreign_currency(db_session) is False  # only an EUR account so far

    # An INACTIVE foreign asset DOES arm the refresh: it is not in net worth, but its currency is
    # held, and the set that blocks the snapshot does not filter on is_active either.
    db_session.add(
        ManualAsset(id="ma_off", name="Old bond", current_value=500.0, currency="USD", is_active=False)
    )
    await db_session.flush()
    assert await has_foreign_currency(db_session) is True

    # An ACTIVE foreign asset arms it.
    db_session.add(
        ManualAsset(id="ma_usd", name="US treasury", current_value=1000.0, currency="USD", is_active=True)
    )
    await db_session.flush()
    assert await has_foreign_currency(db_session) is True


@pytest.mark.asyncio
async def test_detect_income_categories(db_session: AsyncSession) -> None:
    db_session.add(
        Account(id="a", iban="NL00TEST0000000003", name="A", balance=0.0, currency="EUR", is_active=True)
    )
    await db_session.flush()
    today = today_local()

    # cat_salary: recurring positive across 4 distinct months -> income.
    for i in range(4):
        t = _txn(f"sal_{i}", "a", 2500.0, today - timedelta(days=i * 31))
        t.category_id = "cat_salary"
        db_session.add(t)
    # cat_groceries: net negative with one small refund -> NOT income.
    for i in range(4):
        t = _txn(f"gro_{i}", "a", -300.0, today - timedelta(days=i * 31))
        t.category_id = "cat_groceries"
        db_session.add(t)
    refund = _txn("gro_refund", "a", 25.0, today)
    refund.category_id = "cat_groceries"
    db_session.add(refund)
    await db_session.flush()

    # cat_shopping: a positive row every month and net-positive (a regular reimbursement) — but a
    # spending category, and the kind decides what income is (#1338).
    for i in range(4):
        t = _txn(f"reimb_{i}", "a", 40.0, today - timedelta(days=i * 31))
        t.category_id = "cat_shopping"
        db_session.add(t)
    await db_session.flush()

    cats = await detect_income_categories(db_session)
    assert "cat_salary" in cats
    assert "cat_groceries" not in cats
    assert "cat_shopping" not in cats
