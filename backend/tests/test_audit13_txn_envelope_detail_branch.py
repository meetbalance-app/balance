"""Audit 13 (functional, TXN-8): a budgeted parent's envelope counts its subcategories; its detail lists them.

The board's envelope is the BRANCH (`budget_envelopes.board_subtrees`, #1255): a booking on a
subcategory of a budgeted category counts in that envelope's Spent. The envelope's detail on the
Budgets page asked the list for `category_id: row.category_id` alone, and the list filters on that
category exactly, so the detail of an envelope whose money went out on its subcategories read
"Transactions (0)" under a Spent of 64.20. The board row now names its branch
(`branch_category_ids`) and the detail asks for the envelope's category and every one of them.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio

DETAIL = Path(__file__).resolve().parents[2] / "frontend/src/components/budgets/budgets-envelope-detail.tsx"


async def _ledger(db: AsyncSession) -> None:
    db.add(Category(id="cat_a13_super", name="Supermarkt", color="#123456", icon="tag",
                    is_system=False, parent_id="cat_groceries"))
    # A budgeted grandchild under the unbudgeted Supermarkt (a depth older data has) keeps its own
    # row (`board_subtrees`): nothing counts twice, so its booking is not Groceries'.
    db.add(Category(id="cat_a13_bakery", name="Bakker", color="#123456", icon="tag",
                    is_system=False, parent_id="cat_a13_super", monthly_budget=40.0))
    db.add(
        Account(id="acc_a13b", iban="NL22ABNA0555000555", name="Betaal", balance=0.0,
                currency="EUR", is_active=True, is_manual=False)
    )
    await db.flush()
    db.add(
        Transaction(id="t_a13b", account_id="acc_a13b", booking_date=date(2026, 6, 3),
                    amount=-64.20, currency="EUR", counterparty_name="Jumbo 1234",
                    category_id="cat_a13_super", is_manual_override=True, is_internal_transfer=False)
    )
    db.add(
        Transaction(id="t_a13c", account_id="acc_a13b", booking_date=date(2026, 6, 4),
                    amount=-7.50, currency="EUR", counterparty_name="Bakker Bart",
                    category_id="cat_a13_bakery", is_manual_override=True, is_internal_transfer=False)
    )
    # A subcategory left out of the totals: its Spent does not count it, so its detail lists none of it.
    db.add(Category(id="cat_a13_deposit", name="Statiegeld", color="#123456", icon="tag",
                    is_system=False, parent_id="cat_groceries", is_excluded_from_cashflow=True))
    await db.flush()
    db.add(
        Transaction(id="t_a13e", account_id="acc_a13b", booking_date=date(2026, 6, 6),
                    amount=-250.00, currency="EUR", counterparty_name="Statiegeld",
                    category_id="cat_a13_deposit", is_manual_override=True, is_internal_transfer=False)
    )
    # Another envelope's booking, which the Groceries detail must not list.
    db.add(
        Transaction(id="t_a13d", account_id="acc_a13b", booking_date=date(2026, 6, 5),
                    amount=-30.00, currency="EUR", counterparty_name="Shell",
                    category_id="cat_transport", is_manual_override=True, is_internal_transfer=False)
    )
    await db.commit()


def _detail_categories(source: str) -> str:
    # Past the list's cap of a hundred ids the detail asks in groups (#2904), through the hook that does.
    asked = re.search(r"useNewestOnCategories\(\{(.*?)\}\)", source, re.S)
    assert asked, "the detail asks the list for its rows"
    return asked.group(1)


async def test_the_envelope_detail_lists_what_its_spent_counts(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    source = DETAIL.read_text(encoding="utf-8")
    assert "category_ids: branch" in _detail_categories(source), "the detail asks for the branch"
    assert "const branch = [row.category_id, ...(row.branch_category_ids ?? [])]" in source

    await _ledger(db_session)

    board = (await client.get("/api/v1/budgets/envelopes", params={"month_key": "2026-06"})).json()
    items = {item["category_id"]: item for item in board["items"]}
    groceries = items["cat_groceries"]
    assert groceries["spent_amount"] == pytest.approx(64.20), "sanity: the envelope is the branch"
    assert groceries["branch_category_ids"] == ["cat_a13_super"]
    assert items["cat_a13_bakery"]["spent_amount"] == pytest.approx(7.50), "sanity: its own row"
    assert items["cat_a13_bakery"]["branch_category_ids"] == []

    branch = ",".join(["cat_groceries", *groceries["branch_category_ids"]])
    listed = await client.get(
        "/api/v1/transactions",
        params={"category_ids": branch, "from_date": "2026-06-01", "to_date": "2026-06-30",
                "budget_scope": "true", "page_size": 50, "sort_by": "booking_date", "sort_dir": "desc"},
    )
    assert listed.status_code == 200, listed.text
    ids = [item["id"] for item in listed.json()["items"]]
    assert ids == ["t_a13b"], (
        f"the Groceries envelope reads 64.20 spent in June (a booking on its subcategory Supermarkt); "
        f"its detail must list that booking and none of another envelope's, and lists {ids}"
    )


async def test_the_row_a_write_returns_names_its_branch_too(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The detail redraws from the row an allocate answers with; it names the same branch."""
    await _ledger(db_session)
    one = await client.post(
        "/api/v1/budgets/envelopes/allocate",
        json={"month_key": "2026-06", "category_id": "cat_groceries", "amount": 10},
    )
    assert one.status_code == 200, one.text
    assert one.json()["branch_category_ids"] == ["cat_a13_super"]


# #2924 — the "All of" list of a branch past a hundred ids.


async def test_the_all_of_list_takes_a_branch_past_a_hundred_categories(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The detail's "All of" link names the whole branch; past a hundred ids the list answered 422."""
    await _ledger(db_session)
    branch = ["cat_groceries", "cat_a13_super", *(f"cat_a13_gone_{n:03d}" for n in range(150))]
    params = {"from_date": "2026-06-01", "to_date": "2026-06-30", "sort_by": "booking_date", "sort_dir": "desc"}

    listed = await client.get("/api/v1/transactions", params={**params, "category_ids": ",".join(branch)})
    assert listed.status_code == 200, listed.text
    assert [item["id"] for item in listed.json()["items"]] == ["t_a13b"]

    too_many = ",".join(f"cat_a13_gone_{n:04d}" for n in range(2001))
    refused = await client.get("/api/v1/transactions", params={**params, "category_ids": too_many})
    assert refused.status_code == 422, "a category filter stays bounded by the size of a category list"
    accounts = ",".join(f"acc_{n:03d}" for n in range(101))
    assert (await client.get("/api/v1/transactions", params={"account_ids": accounts})).status_code == 422
