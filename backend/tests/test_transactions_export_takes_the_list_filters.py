"""The CSV export holds the rows the list shows, for every filter the list takes (#2753).

The export had no `exclude_excluded_categories`, `kpi_scope`, `only_subscriptions`,
`only_fixed_costs`, `merged_only`, `import_run_ids` or `import_source`. FastAPI drops a query
parameter a route does not declare without a word, so the file held more rows than the screen
it was downloaded from. Each case names the rows the list shows under one filter, and the export
must hold exactly those.
"""

from __future__ import annotations

import csv
import io
from datetime import date, datetime

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.import_run import ImportRun
from app.models.transaction import Transaction

BANK = "acc_t2753_bank"
HAND = "acc_t2753_hand"
LEFT_OUT_CATEGORY = "cat_t2753_left_out"
RUN = "run_t2753"

PLAIN = "t2753_plain"
IN_LEFT_OUT_CATEGORY = "t2753_left_out_category"
LEFT_OUT_ON_ITS_OWN = "t2753_left_out_row"
SUBSCRIPTION = "t2753_subscription"
FIXED_COST = "t2753_fixed_cost"
MERGED = "t2753_merged"
IMPORTED = "imp_stmt_t2753"
BY_HAND = "manual_t2753"

VISIBLE = {
    PLAIN, IN_LEFT_OUT_CATEGORY, LEFT_OUT_ON_ITS_OWN, SUBSCRIPTION, FIXED_COST, IMPORTED, BY_HAND,
}


async def _seed(db: AsyncSession) -> None:
    db.add_all([
        Account(id=BANK, iban="NL02ABNA0123452753", name="Bank", balance=0.0, currency="EUR",
                is_active=True, is_manual=False),
        Account(id=HAND, iban="NL03ABNA0123452753", name="Hand", balance=0.0, currency="EUR",
                is_active=True, is_manual=True),
        Category(id=LEFT_OUT_CATEGORY, name="Left out 2753", is_excluded_from_cashflow=True),
    ])
    await db.flush()
    db.add(ImportRun(id=RUN, created_at=datetime(2026, 5, 1, 9, 0), account_id=BANK,
                     source_format="csv", imported=1))
    await db.flush()

    def row(txn_id: str, day: int, account: str = BANK, **extra: object) -> Transaction:
        return Transaction(
            id=txn_id, account_id=account, booking_date=date(2026, 5, day),
            value_date=date(2026, 5, day), amount=-10.0 - day, currency="EUR",
            description=f"Row {txn_id}", counterparty_name="Shop",
            is_manual_override=False, is_internal_transfer=False,
            **{"category_id": "cat_groceries", **extra},
        )

    db.add(row(PLAIN, 1))
    await db.flush()
    db.add_all([
        row(IN_LEFT_OUT_CATEGORY, 2, category_id=LEFT_OUT_CATEGORY),
        row(LEFT_OUT_ON_ITS_OWN, 3, excluded_from_reports=True),
        row(SUBSCRIPTION, 4, is_subscription=True),
        row(FIXED_COST, 5, category_id="cat_fixed_costs"),
        row(MERGED, 6, duplicate_of_id=PLAIN),
        row(IMPORTED, 7, import_run_id=RUN),
        row(BY_HAND, 8, account=HAND),
    ])
    await db.flush()


CASES = [
    pytest.param({"only_subscriptions": "true"}, {SUBSCRIPTION}, id="only_subscriptions"),
    pytest.param({"only_fixed_costs": "true"}, {FIXED_COST}, id="only_fixed_costs"),
    pytest.param(
        {"exclude_excluded_categories": "true"},
        VISIBLE - {IN_LEFT_OUT_CATEGORY, LEFT_OUT_ON_ITS_OWN},
        id="exclude_excluded_categories",
    ),
    pytest.param(
        {"kpi_scope": "true"},
        VISIBLE - {IN_LEFT_OUT_CATEGORY, LEFT_OUT_ON_ITS_OWN, BY_HAND},
        id="kpi_scope",
    ),
    pytest.param({"merged_only": "true"}, {MERGED}, id="merged_only"),
    pytest.param({"import_run_ids": RUN}, {IMPORTED}, id="import_run_ids"),
    pytest.param({"import_source": "statement_import"}, {IMPORTED}, id="import_source"),
    pytest.param({"import_source": "manual"}, {BY_HAND}, id="import_source_manual"),
]


@pytest.mark.asyncio
@pytest.mark.parametrize(("params", "shown"), CASES)
async def test_the_export_holds_the_rows_the_list_shows(
    client: AsyncClient, db_session: AsyncSession, params: dict[str, str], shown: set[str]
) -> None:
    await _seed(db_session)
    params = {**params, "exclude_internal": "false"}

    listed = await client.get("/api/v1/transactions", params={**params, "page_size": "1000"})
    assert listed.status_code == 200, listed.text
    listed_ids = [item["id"] for item in listed.json()["items"]]

    exported = await client.get("/api/v1/transactions/export", params=params)
    assert exported.status_code == 200, exported.text
    exported_ids = [line["id"] for line in csv.DictReader(io.StringIO(exported.text))]

    # The list itself answers the filter, so the export is held to a narrowed selection.
    assert set(listed_ids) == shown
    assert exported_ids == listed_ids
