"""The two legs of a transfer are in one currency (#1343).

Measured before the change: EUR -100 on a current account was linked as a transfer to an unrelated
USD +100 on an own dollar account — the pair was found on the bare number — and that USD credit,
real income, left every income total as an internal transfer.
"""
from __future__ import annotations

from datetime import date, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.transfer_matcher import match_internal_transfers

pytestmark = pytest.mark.asyncio

IBAN_EUR = "NL00CURCHK0000013431"
IBAN_USD = "NL00CURUSD0000013432"
_D = date(2026, 5, 10)
_NEXT = date(2026, 5, 11)
_CREATED = datetime(2026, 1, 1, 12, 0)


async def _seed(db: AsyncSession, *, credit_currency: str) -> None:
    db.add_all([
        Account(id="eur1343", iban=IBAN_EUR, name="Current", balance=0.0, currency="EUR",
                is_active=True, is_manual=False, is_own_account=True, created_at=_CREATED),
        Account(id="usd1343", iban=IBAN_USD, name="Dollar", balance=0.0, currency=credit_currency,
                is_active=True, is_manual=False, is_own_account=True, created_at=_CREATED),
    ])
    await db.flush()
    db.add_all([
        Transaction(id="out1343", account_id="eur1343", booking_date=_D, value_date=_D, amount=-100.0,
                    currency="EUR", counterparty_iban=IBAN_USD, counterparty_name="Dollar"),
        Transaction(id="in1343", account_id="usd1343", booking_date=_NEXT, value_date=_NEXT, amount=100.0,
                    currency=credit_currency, counterparty_iban=None, counterparty_name="Client Ltd"),
    ])
    await db.commit()
    await match_internal_transfers(db, timeframe_days=2, adjust_manual_balances=False)
    await db.commit()


async def test_a_dollar_credit_is_not_the_other_leg_of_a_euro_debit(db_session: AsyncSession) -> None:
    await _seed(db_session, credit_currency="USD")
    credit = await db_session.get(Transaction, "in1343")
    assert credit is not None
    await db_session.refresh(credit)
    assert credit.is_internal_transfer is False, "real income stays income"


async def test_the_same_figure_in_one_currency_still_pairs(db_session: AsyncSession) -> None:
    await _seed(db_session, credit_currency="EUR")
    credit = await db_session.get(Transaction, "in1343")
    assert credit is not None
    await db_session.refresh(credit)
    assert credit.is_internal_transfer is True
