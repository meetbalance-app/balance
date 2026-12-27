"""A receipt exactly two cents off its payment still matches it automatically (#1737).

The band compared `abs(abs(amount) - receipt) <= 0.02` bare, and amounts are floats (ADR-0003):
10.05 - 10.03 is 0.02000000000000135 in binary, so a pair exactly two cents apart fell outside a
two-cent band, the way it did for duplicates before #1344.
"""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import receipt_ocr

DAY = today_local() - timedelta(days=5)


async def _payment(db: AsyncSession, amount: float) -> None:
    db.add(Account(id="acc-1737", iban="NL00TEST0001737001", name="Betaal", balance=0.0,
                   currency="EUR", is_active=True, is_manual=True, manual_account_kind="checking"))
    db.add(Transaction(id="pay-1737", account_id="acc-1737", booking_date=DAY, amount=amount,
                       currency="EUR", counterparty_name="Bakery", description="Bakery",
                       is_internal_transfer=False, is_manual_override=False))
    await db.commit()


@pytest.mark.parametrize(("paid", "receipt"), [(-10.05, 10.03), (-10.03, 10.05), (-49.99, 49.97)])
async def test_two_cents_apart_is_inside_the_band(db_session: AsyncSession, paid: float, receipt: float) -> None:
    await _payment(db_session, paid)
    match = await receipt_ocr._find_auto_match_transaction(
        amount=Decimal(str(receipt)), receipt_date=DAY, session=db_session, currency="EUR"
    )
    assert match is not None and match.id == "pay-1737"


async def test_three_cents_apart_is_not(db_session: AsyncSession) -> None:
    await _payment(db_session, -10.06)
    match = await receipt_ocr._find_auto_match_transaction(
        amount=Decimal("10.03"), receipt_date=DAY, session=db_session, currency="EUR"
    )
    assert match is None
