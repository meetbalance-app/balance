"""Audit (finance, 13 Nov 2026): the forecast takes a bill paid from savings off the payment accounts.

The forecast card's answer is the payment-account balance projected to month end (the owner's ruling
of 2026-08-04): `build_month_forecast` adds the forecast's `expected_net_remaining` to the buffer
Safe to spend computes, "so the two cards cannot disagree about what is on the accounts". Safe to
spend leaves out a bill paid from savings, a broker or a loan (#2006, `accounts_the_buffer_never_reaches`):
it comes off an account the buffer does not hold. The forecast's `upcoming_fixed`
(`_dashboard_helpers.build_month_forecast`, `bills_due` without `counts=`) keeps it, so the projected
payment-account balance drops by a bill that never leaves the payment accounts.
"""
from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.recurring_expenses import invalidate_recurring_cache

pytestmark = pytest.mark.asyncio

_NOW = datetime(2026, 6, 5, 12, 0, tzinfo=ZoneInfo("Europe/Amsterdam"))


async def test_a_bill_paid_from_savings_leaves_the_projected_payment_balance_alone(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    with time_machine.travel(_NOW, tick=False):
        invalidate_recurring_cache()
        db_session.add_all([
            Account(id="acc_audit_chk", iban="NL00AUDC0000000001", name="Current", balance=2000.0,
                    currency="EUR", is_active=True, is_manual=False, is_own_account=True),
            Account(id="acc_audit_sav", iban="NL00AUDS0000000001", name="Savings", balance=5000.0,
                    currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                    manual_account_kind="savings"),
        ])
        await db_session.flush()
        rows = []
        for k in range(1, 13):
            month = 6 - k
            year, month = (2026, month) if month >= 1 else (2025, month + 12)
            day = date(year, month, 10)
            # An insurance premium debited from the SAVINGS account on the 10th.
            rows.append(Transaction(
                id=f"txn_audit_ins_{k}", account_id="acc_audit_sav", booking_date=day, value_date=day,
                amount=-100.0, currency="EUR", counterparty_name="Insureco",
                counterparty_iban="NL00INSU0000000001", sepa_mandate_ref="MND-INS",
                is_internal_transfer=False,
            ))
        db_session.add_all(rows)
        await db_session.commit()

        safe = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
        forecast = (await client.get("/api/v1/dashboard/forecast")).json()

    # Safe to spend: the premium comes off savings, so nothing of it is set aside against the buffer.
    assert safe["buffer"] == 2000.0
    assert safe["upcoming_bills"] == 0.0, safe["bills"]
    assert forecast["current_balance"] == 2000.0
    # The forecast lists it (fine: it is the household's bill) ...
    assert [u["label"] for u in forecast["upcoming_recurring"]] == ["Insureco"]
    # ... but the payment accounts end the month where they are: nothing else moves them.
    assert forecast["projected_balance"] == 2000.0, (
        f"projected payment-account balance {forecast['projected_balance']} where the buffer is "
        f"{forecast['current_balance']} and the only bill leaves savings "
        f"(expected_net_remaining {forecast['expected_net_remaining']})"
    )


@pytest.mark.parametrize(
    ("months_25th", "safe_bills", "projected"),
    [((1, 4, 7, 10), 130.0, 2845.83), (tuple(range(1, 11)), 115.0, 2773.83)],
    ids=["quarterly-part-not-due", "monthly-part-due"],
)
async def test_the_forecast_sets_against_the_payment_accounts_what_safe_to_spend_does(
    client: AsyncClient, db_session: AsyncSession, months_25th: tuple[int, ...], safe_bills: float, projected: float
) -> None:
    """One payee, 130 on the 1st from savings and 100 on the 25th from the payment account. Safe to
    spend weighs its reading over the payment account's bills only (#2006, #2656) and sets the whole
    aside; the forecast gave back the savings part of the reading weighed over every account, so it
    set nothing against the payment accounts and projected 130 more than Safe to spend kept back."""
    from tests.test_fixed_costs_set_aside_what_is_due import _SAVINGS, _safe_to_spend
    from tests.test_recurring_never_lowers_what_is_set_aside import _booked, _first_and_25th

    await _booked(db_session, _first_and_25th(months_25th, first_from=_SAVINGS))

    safe = await _safe_to_spend(client, "2026-11-01 12:00:00")
    with time_machine.travel("2026-11-01 12:00:00", tick=False):
        forecast = (await client.get("/api/v1/dashboard/forecast")).json()

    assert safe["upcoming_bills"] == pytest.approx(safe_bills)
    assert forecast["current_balance"] == pytest.approx(3000.0)
    assert forecast["projected_balance"] == pytest.approx(projected)
