"""The counts behind the designer's sentence — *Balance sorted {n} of your {total} transactions by
itself* (her answer on #1291, 21 September 2026) — and the boundary between zero and nothing."""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.rule import Rule
from app.models.transaction import Transaction
from app.schemas.categorization import CategorizationMetricsResponse
from app.services.categorization import recategorize_all
from app.services.categorization_governance import sorting_overview, summarize_metrics


def _txn(id_: str, *, category_id: str | None, manual: bool = False, duplicate_of: str | None = None) -> Transaction:
    return Transaction(
        id=id_, account_id="acc1", booking_date=date(2026, 5, 1), amount=-9.0, currency="EUR",
        counterparty_name=f"Party {id_}", category_id=category_id, is_manual_override=manual,
        is_locked_by_user=manual, is_internal_transfer=False, duplicate_of_id=duplicate_of,
    )


@pytest.mark.asyncio
async def test_nothing_to_measure_then_zero_then_the_counts(db_session: AsyncSession) -> None:
    assert await sorting_overview(db_session) == {
        "transactions": 0, "sorted_by_balance": 0, "waiting": 0, "hand_filed": 0,
        "engine_ran": False, "rules": 0, "learned": 0,
    }

    db_session.add(Account(id="acc1", iban="NL91ABNA0417164300", name="acc1", balance=0.0, currency="EUR",
                           is_active=True, is_manual=False, is_own_account=True))
    db_session.add_all([
        _txn("t1", category_id="cat_groceries"),            # Balance filed it
        _txn("t2", category_id="cat_dining"),               # Balance filed it
        _txn("t3", category_id=None),                        # waiting for the reader
        _txn("t4", category_id="cat_uncategorized"),         # the fallback: waiting too
        _txn("t5", category_id="cat_transport", manual=True),  # the reader's own work
        _txn("t6", category_id="cat_groceries", duplicate_of="t1"),  # hidden, counts nowhere
    ])
    db_session.add(Rule(pattern="x", match_field="counterparty_name", category_id="cat_dining", priority=1, is_active=True))
    db_session.add(Rule(pattern="y", match_field="counterparty_name", category_id="cat_dining", priority=1, is_active=False))
    await db_session.commit()

    out = await sorting_overview(db_session)
    # Five rows, one filed by hand: Balance was asked about four, filed two, and two wait.
    assert out["transactions"] == 4 and out["sorted_by_balance"] == 2 and out["waiting"] == 2
    assert out["hand_filed"] == 1 and out["rules"] == 1 and out["learned"] == 0
    assert out["engine_ran"] is False     # a denominator exists, but no decision was ever recorded

    await recategorize_all(db_session)
    await db_session.commit()
    assert (await sorting_overview(db_session))["engine_ran"] is True


@pytest.mark.asyncio
async def test_the_metrics_carry_no_feedback_counts(db_session: AsyncSession) -> None:
    """Nothing read the two feedback counts once the review queue went (#1313): a correction is
    no longer queued for review, and no screen read either count. The window's count still feeds the precision proxy; it is just not sent."""
    metrics = await summarize_metrics(db_session, window_days=30)
    assert "feedback_count" not in metrics and "pending_feedback_count" not in metrics
    fields = CategorizationMetricsResponse.model_fields
    assert "feedback_count" not in fields and "pending_feedback_count" not in fields
    CategorizationMetricsResponse(**metrics)  # the route builds its answer from exactly this
