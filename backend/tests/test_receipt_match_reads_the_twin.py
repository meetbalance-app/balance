"""A receipt's automatic match reads the payment's twin, not the float column (#1852 PR3b).

The band is two hundredths either side of the receipt, edge included (#1737), at each currency's
own decimals: a yen has none, a dinar three. Every case is also checked against the float rule it
replaces, `abs(abs(amount) - receipt) <= 0.02 + 1e-9` on money out, so the match is the same.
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


def _float_rule(paid: float, receipt: str) -> bool:
    return paid < 0 and abs(abs(paid) - float(receipt)) <= 0.02 + 1e-9


@pytest.mark.parametrize(
    ("paid", "currency", "receipt", "shown"),
    [
        (-1000.0, "JPY", "1000", "JPY"),
        (-1001.0, "JPY", "1000", "JPY"),
        (-1000.0, "JPY", "1000.00", None),
        # Smaller than the receipt by more than the band: the band's upper bound keeps it out.
        (-998.0, "JPY", "1000", "JPY"),
        (-10.025, "KWD", "10.005", "KWD"),
        (-10.026, "KWD", "10.005", "KWD"),
        (-10.004, "KWD", "10.024", None),
        (-20.05, "USD", "20.03", "USD"),
        (-20.06, "USD", "20.03", "USD"),
        (-20.01, "usd", "20.03", None),
        (-20.0, "USD", "19.97", None),
        (-20.00, "USD", "20.03", "USD"),
        (20.03, "USD", "20.03", "USD"),
        (-0.01, "EUR", "0.01", "EUR"),
        (0.0, "EUR", "0.01", "EUR"),
        # Inside the band but money IN: only the sign filter keeps a refund of a cent out.
        (0.01, "EUR", "0.01", "EUR"),
    ],
)
async def test_the_match_is_the_float_rule(
    db_session: AsyncSession, paid: float, currency: str, receipt: str, shown: str | None
) -> None:
    db_session.add(Account(id="acc-twin", iban="NL00TEST0001852001", name="Betaal", balance=0.0,
                           currency="EUR", is_active=True, is_manual=True,
                           manual_account_kind="checking"))
    db_session.add(Transaction(id="pay-twin", account_id="acc-twin", booking_date=DAY, amount=paid,
                               currency=currency, counterparty_name="Shop", description="Shop",
                               is_internal_transfer=False, is_manual_override=False))
    await db_session.commit()
    match = await receipt_ocr._find_auto_match_transaction(
        amount=Decimal(receipt), receipt_date=DAY, session=db_session, currency=shown
    )
    assert (match is not None) == _float_rule(paid, receipt)
