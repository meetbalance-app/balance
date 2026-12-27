"""A yearly subscription stays known until its renewal, not 35 days after it was paid (TIME-4).

Detection reads `lookback_days=400` (every caller keeps the default) and asks two bookings for a
subscription-category charge -- "a subscription-category hint still lowers the bar to 2 (e.g. for
annual charges)" (`recurring_expenses.py`, before `effective_min`). Two yearly charges are 365 days
apart, so both sat inside a 400-day window for only 35 days after the second one. From then until
the next renewal the plan was in no list: the recurring list, Safe to spend, the forecast and the
upcoming-bill alert knew nothing of a renewal four days away. A third year changed nothing, the
year before always fell out. The detector now reads a counterparty seen once in the window with its
booking a yearly cadence before (`_with_the_year_before`).
"""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category
from app.services import alerts
from app.services.recurring_expenses import detect_recurring_expenses, invalidate_recurring_cache
from tests.test_engine import _account, _txn

pytestmark = pytest.mark.asyncio

_IBAN = "NL44PRIM0000000013"
_PAID = (date(2024, 3, 1), date(2025, 3, 1), date(2026, 3, 1))
_RENEWAL = date(2027, 3, 1)


async def _yearly_plan(db: AsyncSession) -> None:
    db.add(Category(id="cat_subscriptions", name="Subscriptions"))
    account = _account("acc_a13_yearly", "NL91SUBS0000000113")
    db.add(account)
    for idx, day in enumerate(_PAID, start=1):
        tx = _txn(
            f"tx_a13_yearly_{idx}", account_id=account.id, amount=-89.0, booking_date=day,
            counterparty_name="Amazon Prime", counterparty_iban=_IBAN, description="Prime yearly",
        )
        tx.category_id = "cat_subscriptions"
        db.add(tx)
    await db.commit()
    invalidate_recurring_cache()


async def _plan(db: AsyncSession, reference: date):
    invalidate_recurring_cache()
    return next((g for g in await detect_recurring_expenses(db, reference=reference) if g.key_value == _IBAN), None)


async def test_a_yearly_plan_is_known_right_after_it_was_paid(db_session: AsyncSession) -> None:
    await _yearly_plan(db_session)
    plan = await _plan(db_session, date(2026, 3, 20))
    # Control: the detector does read a yearly plan, and predicts its renewal.
    assert plan is not None and plan.cadence == "yearly" and plan.next_expected_date == _RENEWAL


async def test_a_yearly_plan_is_still_known_days_before_its_renewal(db_session: AsyncSession) -> None:
    await _yearly_plan(db_session)
    before_renewal = date(2027, 2, 25)

    plan = await _plan(db_session, before_renewal)
    # The upcoming-bill alert looks three days ahead: two days before the renewal it must speak.
    two_days_before = date(2027, 2, 27)
    invalidate_recurring_cache()
    announced = [a for a in await alerts.upcoming_bill_alerts(db_session, two_days_before) if _IBAN in a.id]

    assert plan is not None and plan.cadence == "yearly" and plan.next_expected_date == _RENEWAL, (
        f"on {before_renewal}, four days before the yearly renewal of {_RENEWAL} (paid on "
        f"{', '.join(d.isoformat() for d in _PAID)}), the plan is in no recurring list: the 400-day "
        f"window holds only its last payment, so nothing sets the renewal aside or announces it"
    )
    assert announced, f"no upcoming-bill alert for the yearly renewal on {_RENEWAL}"


async def test_the_cancel_before_renewal_alert_reaches_a_yearly_contract(db_session: AsyncSession) -> None:
    """The notice alert reads the same detection: a yearly contract -- the kind a notice period is
    usually on -- gets no "cancel before X or it renews" while its cancel-by day approaches."""
    from app.models.subscription_profile import SubscriptionProfile

    await _yearly_plan(db_session)
    db_session.add(SubscriptionProfile(
        key_kind="iban", key_value=_IBAN, status="active", billing_cycle="yearly",
        contract_end_date=_RENEWAL, notice_period_days=30,
    ))
    await db_session.commit()

    # Control: right after the payment the group is a detected subscription.
    control = await _plan(db_session, date(2026, 3, 20))
    assert control is not None and control.is_subscription

    ten_days_before_cancel_by = date(2027, 1, 20)  # cancel by 2027-01-30
    invalidate_recurring_cache()
    notice = [a for a in await alerts._subscription_notice_alerts(db_session, ten_days_before_cancel_by) if _IBAN in a.id]
    assert notice, (
        f"the yearly contract renews on {_RENEWAL} with 30 days' notice (cancel by 2027-01-30); on "
        f"{ten_days_before_cancel_by} no cancel-before-renewal alert, the plan is not detected"
    )


async def test_a_payee_seen_once_fifteen_months_before_is_not_made_yearly(db_session: AsyncSession) -> None:
    """The year before counts only a yearly cadence before: one payment 450 days before the only one
    in the window, inside the stretch read further back, is no plan."""
    db_session.add(Category(id="cat_subscriptions", name="Subscriptions"))
    account = _account("acc_a13_once", "NL91SUBS0000000114")
    db_session.add(account)
    for idx, day in enumerate((date(2024, 11, 30), date(2026, 2, 23)), start=1):
        tx = _txn(
            f"tx_a13_once_{idx}", account_id=account.id, amount=-89.0, booking_date=day,
            counterparty_name="Amazon Prime", counterparty_iban=_IBAN, description="Prime yearly",
        )
        tx.category_id = "cat_subscriptions"
        db_session.add(tx)
    await db_session.commit()
    assert await _plan(db_session, date(2026, 12, 1)) is None
