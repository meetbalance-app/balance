"""TXN-1 (#2825): the search finds a shipped category by the name the list shows, not only its stored one.

The list's category cell prints `categoryNames.<id>` in the screen's language, so a shipped
category reads "Groceries" on an English screen while its stored name is the Dutch "Boodschappen"
(`app/data/shipped_categories.py`). `transaction_search._finds` matched `Category.name` only, so a
reader who typed the name they could see found nothing. It now also matches the shipped English
name by the row's id, folded the way every other field is.
"""
from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.data.shipped_categories import SHIPPED_ENGLISH_NAMES
from app.models.account import Account
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio


async def _ids(client: AsyncClient, search: str) -> set[str]:
    response = await client.get(
        "/api/v1/transactions",
        params={"search": search, "exclude_internal": "false", "page_size": 100},
    )
    assert response.status_code == 200, response.text
    return {item["id"] for item in response.json()["items"]}


async def test_a_category_is_found_by_the_name_the_list_shows(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(
        Account(
            id="acc_a13",
            iban="NL22ABNA0555000888",
            name="Betaal",
            balance=0.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
        )
    )
    db_session.add(
        Transaction(
            id="t_a13_row",
            account_id="acc_a13",
            booking_date=date(2026, 10, 3),
            amount=-23.45,
            currency="EUR",
            counterparty_name="AH 1234 AMSTERDAM",
            description="Betaalautomaat 12:01 pasnr 001",
            category_id="cat_groceries",
            is_manual_override=False,
            is_internal_transfer=False,
        )
    )
    await db_session.commit()

    # Control: the stored (Dutch) name finds the row.
    assert await _ids(client, "boodschappen") == {"t_a13_row"}

    shown = SHIPPED_ENGLISH_NAMES["cat_groceries"]  # what en.json's categoryNames.cat_groceries prints
    found = await _ids(client, shown.lower())
    assert found == {"t_a13_row"}, (
        f"an English reader sees the category column say {shown!r} and searches {shown.lower()!r}: "
        f"the list answers {sorted(found)} (nothing), while the same search under the stored Dutch "
        "name 'boodschappen' finds the row; the search should match the name the reader is shown"
    )
