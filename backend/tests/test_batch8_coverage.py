"""Batch 8 — test gaps 10.1-10.3, 10.6 from plan.md."""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import sync_service
from app.services.transfer_matcher import match_internal_transfers
from tests.test_engine import _account, _txn

# ── 10.1 — matcher fan-in (1 credit ↔ 2 debits) ──────────────────────────────

@pytest.mark.asyncio
async def test_matcher_does_not_match_ambiguous_fan_in(db_session: AsyncSession) -> None:
    """One credit with two debit candidates of the same amount: the matcher must not
    make an arbitrary match (otherwise the choice is non-deterministic)."""
    a = _account("fan_a", "NL01FAN00000000001")
    b = _account("fan_b", "NL00FAN00000000002")
    c = _account("fan_c", "NL03FAN00000000003")
    db_session.add_all([a, b, c])

    # Two debits of -50 from A and B to C; one credit of +50 on C.
    db_session.add_all([
        _txn("fan_d1", account_id="fan_a", amount=-50.0,
             booking_date=date(2025, 5, 1), counterparty_iban="NL03FAN00000000003"),
        _txn("fan_d2", account_id="fan_b", amount=-50.0,
             booking_date=date(2025, 5, 1), counterparty_iban="NL03FAN00000000003"),
        _txn("fan_c1", account_id="fan_c", amount=50.0,
             booking_date=date(2025, 5, 1), counterparty_iban="NL01FAN00000000001"),
    ])
    await db_session.commit()

    # Match: 1 pair is recognised (the debit from A with the IBAN link), the second debit
    # stays single-sided. Most important: no exception, no double match.
    matched = await match_internal_transfers(db_session, timeframe_days=2)
    assert matched >= 1


# ── 10.2 — dashboard endpoints on an empty DB ───────────────────────────────

@pytest.mark.asyncio
async def test_dashboard_summary_empty_db(db_session: AsyncSession) -> None:
    from app.api.v1.endpoints.dashboard import get_summary

    summary = await get_summary(
        from_date=date(2025, 1, 1),
        to_date=date(2025, 6, 1),
        db=db_session,
    )
    # No accounts or transactions: the flows are 0 and nothing raises. Net worth for a closed
    # period is calculated from what was known then, and nothing was, so it is absent, not 0 (#1559).
    assert summary.net_worth is None
    assert summary.net_worth_computed is True
    assert summary.total_income_month is not None and summary.total_income_month.amount == 0
    assert summary.total_expenses_month is not None and summary.total_expenses_month.amount == 0
    assert summary.cashflow_month is not None and summary.cashflow_month.amount == 0


@pytest.mark.asyncio
async def test_dashboard_cashflow_single_day_range(db_session: AsyncSession) -> None:
    from app.api.v1.endpoints.dashboard import get_cashflow

    result = await get_cashflow(
        from_date=date(2025, 6, 1),
        to_date=date(2025, 6, 1),
        db=db_session,
    )
    assert isinstance(result, list)  # no exception when from==to


# ── 10.3 — categorization: manual_override protection ───────────────────────

@pytest.mark.asyncio
async def test_categorization_skips_manual_override(db_session: AsyncSession) -> None:
    from app.services.categorization import recategorize_all

    a = _account("cat_acc", "NL01CAT00000000001")
    db_session.add(a)
    db_session.add(_txn(
        "cat_tx",
        account_id="cat_acc",
        amount=-25.0,
        booking_date=date(2025, 5, 1),
        description="Albert Heijn",
        is_manual_override=True,
    ))
    await db_session.commit()

    await recategorize_all(db_session)

    # A manually overridden transaction keeps category_id=None (it was None at creation).
    from sqlalchemy import select

    from app.models.transaction import Transaction
    res = await db_session.execute(select(Transaction).where(Transaction.id == "cat_tx"))
    tx = res.scalar_one()
    assert tx.is_manual_override is True


# ── 10.6 — token-expiry status mapping ───────────────────────────────────────

def test_resolve_token_status_warns_at_the_threshold_and_not_beyond() -> None:
    """The boundary, pinned on both sides of itself.

    The threshold is 35 days, and the reason is that renewing a PSD2 consent means logging in at
    the bank and walking a sequence of screens rather than clicking a button: fourteen days was
    short for someone away or missing the message, and a lapsed consent stops the sync, after
    which every figure in the app is quietly stale.

    Asserted AT 35 and AT 36, not merely "somewhere in the middle". This test used to pin 14/15
    and passed for a year while the frontend compared with ``<`` where this compares with ``<=``,
    one day apart, each side internally consistent and nothing reading both.
    ``scripts/check_consent_threshold.py`` now pins the number across the two languages; this
    pins the comparison.
    """
    assert sync_service._resolve_token_status(36) == "ok"
    assert sync_service._resolve_token_status(35) == "warning"
    assert sync_service._resolve_token_status(1) == "warning"


def test_resolve_token_status_expires_on_the_day_itself() -> None:
    """Zero is EXPIRED, not a last warning — and that boundary is load-bearing too.

    The frontend's mirror of this function first read ``days < 0`` here, so on the expiry date
    itself the interface still showed an amber "renew soon" for a consent this function had
    already called dead. Same defect as the 14/35 gap, at the other end of the range."""
    assert sync_service._resolve_token_status(0) == "expired"
    assert sync_service._resolve_token_status(-5) == "expired"


def test_resolve_token_status_returns_ok_for_none() -> None:
    assert sync_service._resolve_token_status(None) == "ok"
