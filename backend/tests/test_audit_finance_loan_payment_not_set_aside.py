"""Audit (finance, 13 Nov 2026): Safe to spend sets nothing aside for the monthly payment to a loan account.

A mortgage kept as an account of the `debt` kind with its IBAN (#1021, #1333) is an own account, so
every payment to it is "a payment to an own account" and leaves the recurring scope (#1714,
`report_scope._external_counterparty_clause`). The buffer leaves loan accounts out (`_buffer_conditions`),
so the money does leave the buffer on its day; Safe to spend's own help says it sets aside what is
"still to leave your account before the end of the month". #1714's case was a standing order into
savings, money the reader still has; a loan payment is not money the reader can spend.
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
_MORTGAGE_IBAN = "NL00MORT0000000001"


async def test_the_mortgage_payment_still_to_leave_the_buffer_is_set_aside(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    with time_machine.travel(_NOW, tick=False):
        invalidate_recurring_cache()
        db_session.add_all([
            Account(id="acc_au_chk2", iban="NL00AUCK0000000002", name="Current", balance=3000.0,
                    currency="EUR", is_active=True, is_manual=False, is_own_account=True),
            Account(id="acc_au_mort", iban=_MORTGAGE_IBAN, name="Mortgage", balance=-200000.0,
                    currency="EUR", is_active=True, is_manual=True, is_own_account=True,
                    manual_account_kind="debt", balance_source="user"),
        ])
        await db_session.flush()
        for k in range(1, 13):
            month = 6 - k
            year, month = (2026, month) if month >= 1 else (2025, month + 12)
            day = date(year, month, 28)
            db_session.add(Transaction(
                id=f"txn_au_mort_{k}", account_id="acc_au_chk2", booking_date=day, value_date=day,
                amount=-1200.0, currency="EUR", counterparty_name="Mortgage bank",
                counterparty_iban=_MORTGAGE_IBAN, sepa_mandate_ref="MND-MORT", is_internal_transfer=False,
            ))
        await db_session.commit()
        safe = (await client.get("/api/v1/dashboard/safe-to-spend")).json()

    assert safe["buffer"] == 3000.0
    # The 1,200 leaves the current account on 28 June; nothing else is due.
    assert (safe["upcoming_bills"], safe["safe_to_spend"]) == (1200.0, 1800.0), (
        f"bills {safe['upcoming_bills']} ({[b['label'] for b in safe['bills']]}), "
        f"safe to spend {safe['safe_to_spend']}, monthly burn {safe['monthly_burn']}"
    )
