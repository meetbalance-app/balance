from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.merchant import Merchant, MerchantAlias
from app.models.transaction import Transaction


@pytest.mark.asyncio
async def test_transactions_list_prefers_specific_name_over_generic_canonical(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    account = Account(
        id="acc_txn_merchant_display",
        iban="NL90ABNA0123456710",
        name="Merchant Display",
        balance=1000.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
    )
    db_session.add(account)
    await db_session.flush()

    gemeente = Merchant(
        clean_name="Gemeente",
        category_id="cat_uncategorized",
        source="test",
    )
    city = Merchant(
        clean_name="City",
        category_id="cat_uncategorized",
        source="test",
    )
    db_session.add_all([gemeente, city])
    await db_session.flush()

    db_session.add_all(
        [
            MerchantAlias(
                merchant_id=gemeente.id,
                category_id="cat_uncategorized",
                search_string="gemeente voorbeeldstad",
                alias_type="name",
                source="test",
            ),
            MerchantAlias(
                merchant_id=city.id,
                category_id="cat_uncategorized",
                search_string="city clinics voorbeeldstad",
                alias_type="name",
                source="test",
            ),
        ]
    )

    db_session.add_all(
        [
            Transaction(
                id="0610140000000001",
                account_id=account.id,
                booking_date=date(2026, 6, 10),
                value_date=date(2026, 6, 10),
                amount=-2.5,
                currency="EUR",
                counterparty_name="BEA, Apple Pay | BNG*Gemeente Voorbeeldstad,PAS301 | NR:CT000001, 10.06.26/14:00 | VOORBEELDSTAD",
                description="BEA, Apple Pay | BNG*Gemeente Voorbeeldstad,PAS301 | NR:CT000001, 10.06.26/14:00 | VOORBEELDSTAD",
                is_internal_transfer=False,
                is_manual_override=False,
            ),
            Transaction(
                id="0610135300000002",
                account_id=account.id,
                booking_date=date(2026, 6, 10),
                value_date=date(2026, 6, 10),
                amount=-100.0,
                currency="EUR",
                counterparty_name="BEA, Apple Pay | City Clinics Voorbeeldstad,PAS301 | NR:AB12CD, 10.06.26/13:53 | VOORBEELDSTAD",
                description="BEA, Apple Pay | City Clinics Voorbeeldstad,PAS301 | NR:AB12CD, 10.06.26/13:53 | VOORBEELDSTAD",
                is_internal_transfer=False,
                is_manual_override=False,
            ),
        ]
    )
    await db_session.commit()

    response = await client.get(
        "/api/v1/transactions",
        params={"from_date": "2026-06-10", "to_date": "2026-06-10", "page_size": 100},
    )

    assert response.status_code == 200
    items_by_id = {item["id"]: item for item in response.json()["items"]}

    assert items_by_id["0610140000000001"]["merchant_clean_name"] == "Gemeente Voorbeeldstad"
    assert items_by_id["0610135300000002"]["merchant_clean_name"] == "City Clinics Voorbeeldstad"
