"""The memory after a sync keeps a row's own filing (#1742, the second of its three steps).

Measured before the change: `bootstrap_from_consistent_history` wrote a group's majority under the
keys of one sample row, whatever that row itself was filed under. Five rows through one payment
IBAN, all filed by hand: the first a restaurant under dining, four shops under shopping. Four to
one passed the 80% consensus, and the restaurant's name was remembered as shopping — the next
visit there would be filed as shopping. A key is now written only when the rows that carry it hold
the category; a key its rows carry under two categories stays unwritten, as before (R8, #1354).
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.category_memory import bootstrap_from_consistent_history, lookup_category

pytestmark = pytest.mark.asyncio

_PAYMENT_IBAN = "NL55PSPX0000017420"


async def test_the_memory_keeps_a_rows_own_filing_after_the_bootstrap(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Five rows through one payment IBAN, all filed by hand: the restaurant under dining, four
    shops under shopping. The group is four to one, and the bootstrap wrote shopping under the keys
    of its first row, the restaurant's."""
    db_session.add(
        Account(id="acc_1742", iban="NL00MEMO0000017420", name="Current", balance=0.0, currency="EUR",
                is_active=True, is_manual=False)
    )
    await db_session.flush()
    filings = [
        ("m1742_0", "Proefkeuken Zuid", "cat_dining"),
        ("m1742_1", "Kledingzaak Noord", "cat_shopping"),
        ("m1742_2", "Boekhandel Oost", "cat_shopping"),
        ("m1742_3", "Tuincentrum West", "cat_shopping"),
        ("m1742_4", "Speelgoedwinkel Centrum", "cat_shopping"),
    ]
    for day, (tid, name, _category) in enumerate(filings, start=1):
        db_session.add(
            Transaction(id=tid, account_id="acc_1742", booking_date=date(2026, 6, day), amount=-20.0,
                        currency="EUR", counterparty_name=name, counterparty_iban=_PAYMENT_IBAN,
                        description=name, is_internal_transfer=False, is_manual_override=False)
        )
    await db_session.commit()
    for tid, _name, category in filings:
        filed = await client.patch(f"/api/v1/transactions/{tid}", json={"category_id": category})
        assert filed.status_code == 200, filed.text
    assert await lookup_category(db_session, _PAYMENT_IBAN, "Proefkeuken Zuid") == "cat_dining"

    await bootstrap_from_consistent_history(db_session)
    await db_session.commit()

    assert await lookup_category(db_session, _PAYMENT_IBAN, "Proefkeuken Zuid") == "cat_dining"
    assert await lookup_category(db_session, _PAYMENT_IBAN, "Boekhandel Oost") == "cat_shopping"
