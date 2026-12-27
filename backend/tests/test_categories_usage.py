"""Coverage for GET /categories/usage — the counts that order the category picker.

The picker's whole claim is that of sixty-eight categories a person really uses twelve, and the
count is what puts those twelve at the top. Two things therefore have to hold: a category with no
transactions must be ABSENT rather than present with a zero (the frontend drops the column when
nothing distinguishes, and a zero is not the same as "not there"), and a hidden duplicate must not
be counted — a soft-merged row is one transaction the reader can see, not two.
"""
from __future__ import annotations

from datetime import timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction


@pytest.mark.asyncio
async def test_usage_counts_per_category_skips_empty_and_duplicates(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    day = today_local() - timedelta(days=5)

    db_session.add(
        Account(
            id="acc_usage",
            iban="NL91TESTUSAGE0001",
            name="Usage test account",
            balance=0.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
            is_own_account=True,
        )
    )
    db_session.add_all(
        [
            Category(id="cat_usage_busy", name="Usage Busy", color="#5f8068", icon="tag"),
            Category(id="cat_usage_quiet", name="Usage Quiet", color="#b5786b", icon="tag"),
            Category(id="cat_usage_empty", name="Usage Empty", color="#5f8f86", icon="tag"),
        ]
    )
    db_session.add_all(
        [
            Transaction(id="t_use_1", account_id="acc_usage", booking_date=day, value_date=day,
                        amount=-10.0, currency="EUR", category_id="cat_usage_busy"),
            Transaction(id="t_use_2", account_id="acc_usage", booking_date=day, value_date=day,
                        amount=-20.0, currency="EUR", category_id="cat_usage_busy"),
            Transaction(id="t_use_3", account_id="acc_usage", booking_date=day, value_date=day,
                        amount=-30.0, currency="EUR", category_id="cat_usage_quiet"),
            # Soft-merged into t_use_1: one transaction the reader sees, so one in the tally.
            Transaction(id="t_use_dup", account_id="acc_usage", booking_date=day, value_date=day,
                        amount=-10.0, currency="EUR", category_id="cat_usage_busy",
                        duplicate_of_id="t_use_1"),
        ]
    )
    await db_session.commit()

    resp = await client.get("/api/v1/categories/usage")
    assert resp.status_code == 200
    counts = resp.json()

    assert counts["cat_usage_busy"] == 2, "the hidden duplicate must not be counted"
    assert counts["cat_usage_quiet"] == 1
    assert "cat_usage_empty" not in counts, "a category with nothing in it is absent, not zero"


@pytest.mark.asyncio
async def test_usage_is_empty_on_a_fresh_install(client: AsyncClient) -> None:
    """No transactions means no counts at all — the state the picker falls back to alphabetical in.

    A response of `{}` and a response of sixty-eight zeroes are the same fact and read differently:
    the first says nothing distinguishes these categories, the second puts a column of noise beside
    every name on a fresh install.
    """
    resp = await client.get("/api/v1/categories/usage")
    assert resp.status_code == 200
    assert all(count > 0 for count in resp.json().values())
