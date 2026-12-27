"""Audit (finance, 13 Nov 2026), #2826 APP-1: a category edit or a pin reaches Safe to spend at once.

`detect_recurring_expenses` keeps its answer: until the database's next write where it is watched
(`core/write_stamp`, #2827 F2), for ten minutes (`_RECURRING_CACHE_TTL_SECONDS`) where it is not, as
in these tests. Its scope leaves out a category excluded from cash flow (#1714), and it reads a
pinned counterparty (`force_detect`). `PATCH /categories/{id}`, `POST /dashboard/recurring/pin` and
`DELETE /dashboard/recurring/overrides/...` change that and never cleared the kept answer (only
accounts, transactions, the import and the two syncs did), so Safe to spend kept a bill the reader
had just excluded and missed one just pinned. Each test compares the answer right after the change
with the answer once the cache is cleared: they must be the same figure.
"""
from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.recurring_expenses import invalidate_recurring_cache

pytestmark = pytest.mark.asyncio

_NOW = datetime(2026, 6, 5, 12, 0, tzinfo=ZoneInfo("Europe/Amsterdam"))


async def _ledger(db: AsyncSession) -> None:
    db.add_all([
        Category(id="cat_audit_soft", name="Audit software", is_excluded_from_cashflow=False),
        Account(id="acc_audit", iban="NL00AUDT0000000001", name="Current", balance=2000.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True),
    ])
    await db.flush()
    rows = []
    for k in range(1, 13):
        month = 6 - k
        year = 2026 if month >= 1 else 2025
        month = month if month >= 1 else month + 12
        day = date(year, month, 10)
        rows.append(Transaction(
            id=f"txn_audit_soft_{k}", account_id="acc_audit", booking_date=day, value_date=day,
            amount=-30.0, currency="EUR", counterparty_name="Softco", counterparty_iban="NL00SOFT0000000001",
            sepa_mandate_ref="MND-SOFT", category_id="cat_audit_soft", is_internal_transfer=False,
        ))
        rows.append(Transaction(
            id=f"txn_audit_gym_{k}", account_id="acc_audit", booking_date=day, value_date=day,
            amount=-20.0, currency="EUR", counterparty_name="Gymco", counterparty_iban="NL00GYMC0000000001",
            sepa_mandate_ref="MND-GYM", is_internal_transfer=False,
        ))
    db.add_all(rows)
    await db.commit()


async def test_excluding_a_category_reaches_safe_to_spend_at_once(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    with time_machine.travel(_NOW, tick=False):
        invalidate_recurring_cache()
        await _ledger(db_session)
        before = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
        assert sorted(b["label"] for b in before["bills"]) == ["Gymco", "Softco"], before["bills"]

        patched = await client.patch(
            "/api/v1/categories/cat_audit_soft", json={"is_excluded_from_cashflow": True}
        )
        assert patched.status_code == 200, patched.text
        right_after = (await client.get("/api/v1/dashboard/safe-to-spend")).json()

        invalidate_recurring_cache()
        fresh = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
        assert [b["label"] for b in fresh["bills"]] == ["Gymco"], fresh["bills"]

        # The defect: the bill of the category just excluded is still set aside.
        assert (right_after["upcoming_bills"], right_after["safe_to_spend"]) == (
            fresh["upcoming_bills"], fresh["safe_to_spend"]
        ), (
            f"right after the change: bills {right_after['upcoming_bills']}, safe "
            f"{right_after['safe_to_spend']}; once the cache is cleared: bills "
            f"{fresh['upcoming_bills']}, safe {fresh['safe_to_spend']}"
        )


async def test_pinning_a_counterparty_reaches_safe_to_spend_at_once(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """`POST /dashboard/recurring/pin` promises "the detection engine always includes it", and runs
    `_refresh_flags` "so the pinned transactions reflect the new type immediately" -- but that
    refresh, and every reader after it, is answered from the ten-minute cache."""
    with time_machine.travel(_NOW, tick=False):
        invalidate_recurring_cache()
        await _ledger(db_session)
        # A third charge, paid twice only (April and May), which the detector does not list.
        for k, month in enumerate((4, 5)):
            day = date(2026, month, 12)
            db_session.add(Transaction(
                id=f"txn_audit_new_{k}", account_id="acc_audit", booking_date=day, value_date=day,
                amount=-40.0, currency="EUR", counterparty_name="Newco",
                counterparty_iban="NL00NEWC0000000001", is_internal_transfer=False,
            ))
        await db_session.commit()
        before = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
        pinned = await client.post("/api/v1/dashboard/recurring/pin", json={
            "tab": "fixed", "counterparty_iban": "NL00NEWC0000000001", "label": "Newco",
        })
        assert pinned.status_code in (200, 204), pinned.text
        right_after = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
        invalidate_recurring_cache()
        fresh = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
        assert fresh["upcoming_bills"] != before["upcoming_bills"], (before, fresh)
        assert right_after["upcoming_bills"] == fresh["upcoming_bills"], (
            f"before the pin {before['upcoming_bills']}, right after it {right_after['upcoming_bills']}, "
            f"once the cache is cleared {fresh['upcoming_bills']}"
        )


async def test_unpinning_a_counterparty_reaches_safe_to_spend_at_once(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Taking the pin away again: the counterparty the detector only listed for the pin leaves."""
    with time_machine.travel(_NOW, tick=False):
        invalidate_recurring_cache()
        await _ledger(db_session)
        for k, month in enumerate((4, 5)):
            day = date(2026, month, 12)
            db_session.add(Transaction(
                id=f"txn_audit_new_{k}", account_id="acc_audit", booking_date=day, value_date=day,
                amount=-40.0, currency="EUR", counterparty_name="Newco",
                counterparty_iban="NL00NEWC0000000001", is_internal_transfer=False,
            ))
        await db_session.commit()
        pinned = await client.post("/api/v1/dashboard/recurring/pin", json={
            "tab": "fixed", "counterparty_iban": "NL00NEWC0000000001", "label": "Newco",
        })
        assert pinned.status_code in (200, 204), pinned.text
        with_pin = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
        unpinned = await client.delete(
            "/api/v1/dashboard/recurring/overrides/iban/NL00NEWC0000000001"
        )
        assert unpinned.status_code == 204, unpinned.text
        right_after = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
        invalidate_recurring_cache()
        fresh = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
        assert fresh["upcoming_bills"] != with_pin["upcoming_bills"], (with_pin, fresh)
        assert right_after["upcoming_bills"] == fresh["upcoming_bills"], (
            f"with the pin {with_pin['upcoming_bills']}, right after taking it away "
            f"{right_after['upcoming_bills']}, once the cache is cleared {fresh['upcoming_bills']}"
        )
