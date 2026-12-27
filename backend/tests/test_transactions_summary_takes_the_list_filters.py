"""The summary's totals cover the rows the list shows, for every filter the list takes (#2762).

The summary kept its own copy of the list's parameters and had no `exclude_excluded_categories`,
`kpi_scope`, `merged_only` or `import_run_ids`. FastAPI drops a query parameter a route does not
declare without a word, so the totals could describe more rows than the screen above them. Each
case names the rows the list shows under one filter, and the summary must count and total exactly
those. Every row's amount is a different power of two, so a total names the rows it was made of.
The filters the summary already took are held to the same sentence (#2774), the transfer between
two own accounts included, which the net leaves out whatever `exclude_internal` says.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.import_run import ImportRun
from app.models.transaction import Transaction

BANK = "acc_t2762_bank"
HAND = "acc_t2762_hand"
SAVINGS = "acc_t2762_savings"
BANK_IBAN = "NL02ABNA0123452762"
LEFT_OUT_CATEGORY = "cat_t2762_left_out"
RUN = "run_t2762"

PLAIN = "t2762_plain"
IN_LEFT_OUT_CATEGORY = "t2762_left_out_category"
LEFT_OUT_ON_ITS_OWN = "t2762_left_out_row"
SUBSCRIPTION = "t2762_subscription"
FIXED_COST = "t2762_fixed_cost"
MERGED = "t2762_merged"
IMPORTED = "imp_stmt_t2762"
BY_HAND = "manual_t2762"
INCOME = "t2762_income"
INTERNAL = "t2762_internal"

VISIBLE = {
    PLAIN, IN_LEFT_OUT_CATEGORY, LEFT_OUT_ON_ITS_OWN, SUBSCRIPTION, FIXED_COST, IMPORTED, BY_HAND,
    INCOME, INTERNAL,
}


async def _seed(db: AsyncSession) -> None:
    db.add_all([
        Account(id=BANK, iban=BANK_IBAN, name="Bank", balance=0.0, currency="EUR",
                is_active=True, is_manual=False),
        Account(id=HAND, iban="NL03ABNA0123452762", name="Hand", balance=0.0, currency="EUR",
                is_active=True, is_manual=True),
        Account(id=SAVINGS, iban="NL04ABNA0123452762", name="Savings", balance=0.0,
                currency="EUR", is_active=True, is_manual=False),
        Category(id=LEFT_OUT_CATEGORY, name="Left out 2762", is_excluded_from_cashflow=True),
    ])
    await db.flush()
    db.add(ImportRun(id=RUN, created_at=datetime(2026, 5, 1, 9, 0), account_id=BANK,
                     source_format="csv", imported=1))
    await db.flush()

    def row(txn_id: str, day: int, account: str = BANK, sign: int = -1,
            **extra: object) -> Transaction:
        return Transaction(
            id=txn_id, account_id=account, booking_date=date(2026, 5, day),
            value_date=date(2026, 5, day), amount=sign * float(2 ** day), currency="EUR",
            counterparty_name=f"Shop {day}", is_manual_override=False,
            **{"category_id": "cat_groceries", "description": f"Row {txn_id}",
               "is_internal_transfer": False, **extra},
        )

    db.add(row(PLAIN, 1))
    await db.flush()
    db.add_all([
        row(IN_LEFT_OUT_CATEGORY, 2, category_id=LEFT_OUT_CATEGORY),
        row(LEFT_OUT_ON_ITS_OWN, 3, excluded_from_reports=True),
        row(SUBSCRIPTION, 4, is_subscription=True, tags=["work"]),
        row(FIXED_COST, 5, category_id="cat_fixed_costs", tags=["homework"]),
        row(MERGED, 6, duplicate_of_id=PLAIN),
        row(IMPORTED, 7, import_run_id=RUN),
        row(BY_HAND, 8, account=HAND),
        row(INCOME, 9, sign=1, category_id="cat_salary", description="Salary Vermeulen"),
        # A move between two own accounts: the savings account paying into the bank account.
        row(INTERNAL, 10, account=SAVINGS, category_id=None, counterparty_iban=BANK_IBAN,
            is_internal_transfer=True),
    ])
    await db.flush()


CASES = [
    # The four the summary did not take: each fails against its own copy of the parameters.
    pytest.param(
        {"exclude_excluded_categories": "true"},
        VISIBLE - {IN_LEFT_OUT_CATEGORY, LEFT_OUT_ON_ITS_OWN},
        id="exclude_excluded_categories",
    ),
    pytest.param(
        {"kpi_scope": "true"},
        VISIBLE - {IN_LEFT_OUT_CATEGORY, LEFT_OUT_ON_ITS_OWN, BY_HAND, INTERNAL},
        id="kpi_scope",
    ),
    pytest.param({"merged_only": "true"}, {MERGED}, id="merged_only"),
    pytest.param({"import_run_ids": RUN}, {IMPORTED}, id="import_run_ids"),
    # The ones it already took, held to the same sentence.
    pytest.param({"only_subscriptions": "true"}, {SUBSCRIPTION}, id="only_subscriptions"),
    pytest.param({"only_fixed_costs": "true"}, {FIXED_COST}, id="only_fixed_costs"),
    pytest.param({"import_source": "statement_import"}, {IMPORTED}, id="import_source"),
    pytest.param({"import_source": "manual"}, {BY_HAND}, id="import_source_manual"),
    pytest.param({"direction": "credit"}, {INCOME}, id="direction"),
    pytest.param({"account_id": HAND}, {BY_HAND}, id="account_id"),
    pytest.param({"category_ids": LEFT_OUT_CATEGORY}, {IN_LEFT_OUT_CATEGORY}, id="category_ids"),
    pytest.param(
        {"from_date": "2026-05-07", "to_date": "2026-05-08"}, {IMPORTED, BY_HAND}, id="dates"
    ),
    pytest.param(
        {"min_amount": "-200", "max_amount": "-100"}, {IMPORTED}, id="amount_range"
    ),
    # The seven that reached the summary before #2762 and had no case (#2774).
    pytest.param({"account_ids": f"{HAND},{SAVINGS}"}, {BY_HAND, INTERNAL}, id="account_ids"),
    pytest.param(
        {"account_iban": BANK_IBAN}, VISIBLE - {BY_HAND, INTERNAL}, id="account_iban"
    ),
    pytest.param({"category_id": "cat_salary"}, {INCOME}, id="category_id"),
    pytest.param({"kind": "transfers"}, {INTERNAL}, id="kind"),
    pytest.param({"kind": "spending"}, VISIBLE - {INCOME, INTERNAL}, id="kind_spending"),
    # Matched whole: "work" does not find the row tagged "homework".
    pytest.param({"tags": "work"}, {SUBSCRIPTION}, id="tags"),
    pytest.param({"search": "vermeulen"}, {INCOME}, id="search"),
    pytest.param({"exclude_internal": "true"}, VISIBLE - {INTERNAL}, id="exclude_internal"),
]


def _exact(response: Response) -> Any:
    """The body with every number read as a Decimal, so no total passes through a float."""
    assert response.status_code == 200, response.text
    return json.loads(response.text, parse_float=Decimal, parse_int=Decimal)


@pytest.mark.asyncio
@pytest.mark.parametrize(("params", "shown"), CASES)
async def test_the_summary_totals_the_rows_the_list_shows(
    client: AsyncClient, db_session: AsyncSession, params: dict[str, str], shown: set[str]
) -> None:
    await _seed(db_session)
    params = {"exclude_internal": "false", **params}

    listed = _exact(
        await client.get("/api/v1/transactions", params={**params, "page_size": "1000"})
    )
    amounts = [Decimal(item["amount"]) for item in listed["items"]]
    # The net leaves a move between own accounts out, whatever `exclude_internal` says.
    booked = [
        Decimal(item["amount"]) for item in listed["items"] if not item["is_internal_transfer"]
    ]
    # The list itself answers the filter, so the summary is held to a narrowed selection.
    assert {item["id"] for item in listed["items"]} == shown

    summary = _exact(
        await client.get("/api/v1/transactions/summary", params={**params, "sides": "true"})
    )
    assert summary["count"] == len(shown)
    assert summary["counterparties"] == len(shown)
    assert summary["total_abs_base"] == sum((abs(a) for a in amounts), Decimal(0))
    assert summary["net_base"] == sum(booked, Decimal(0))
    # Each side is the same filter with `direction` set, so it narrows these rows, never others.
    sides = summary["sides"]
    counted = sum((side["count"] for side in (sides["credit"], sides["debit"]) if side), Decimal(0))
    assert counted == len(shown)
