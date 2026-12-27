"""A category row carries its id, so the sheet can name it in the reader's language.

MEASURED 14 September 2026 on the review instance (`POST /reports/preview`, `locale: nl`): every
preset table and pie on a Dutch sheet printed `Rent / Mortgage`, `Groceries`, `Uncategorized` —
the STORED name, which is English on every install. The sheet names a curated category by
`categoryNames.<id>` (#912), but the planner put `category_id` on a row only when the block asked
for it, and no preset asks for it (`template-presets.ts`: twelve presets, zero `category_id`).
So the translation existed and nothing reached it.

The id now rides with the name on every dataset that groups by `category`, and the workbook —
which reads its columns off the row keys — leaves it out, so the Excel a reader downloads does
not grow a `Category id` column nobody asked for.

AND THE ID IS THE NAME'S ID. Measured on the review instance the same day, after the id rode
along: a row `category: Uncategorized, category_id: cat_shopping` — 54 transactions still filed
under a category that no longer exists. The name came off the joined category row (absent, so
`Uncategorized`) and the id off the transaction column (the dead id), and the sheet would have
named that row by `categoryNames.cat_shopping` — a category the reader deleted, back under its
curated name, beside a second `Uncategorized` row. The id comes off the same joined row as the
name now. The foreign key (`ondelete=SET NULL`) keeps a whole transaction from carrying a dead
id on an install that enforces it — the review instance's rows predate that — but a SPLIT PART
is JSON no key reaches, so a part filed under a deleted category is the everyday shape of this,
and that is the shape the test seeds.
"""

from __future__ import annotations

import io
from datetime import date
from typing import Any

import pytest
from httpx import AsyncClient
from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category
from app.services.report_workbook import build_builder_xlsx
from tests.test_report_templates import _seed_account, _txn


async def _seed(db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)
    account = await _seed_account(db_session)
    db_session.add_all(
        [
            _txn(
                txn_id="txn_cat_a",
                account_id=account.id,
                booking_date=date(2026, 1, 5),
                amount=-42.5,
                category_id="cat_groceries",
                counterparty_name="Albert Heijn",
            ),
            _txn(
                txn_id="txn_cat_b",
                account_id=account.id,
                booking_date=date(2026, 1, 9),
                amount=-12.0,
                category_id="cat_groceries",
                counterparty_name="Jumbo",
            ),
        ]
    )
    await db_session.commit()


async def _seed_a_deleted_category(db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)
    account = await _seed_account(db_session)
    unfiled = _txn(
        txn_id="txn_cat_none",
        account_id=account.id,
        booking_date=date(2026, 1, 6),
        amount=-20.0,
        category_id=None,
        counterparty_name="Nobody",
    )
    split = _txn(
        txn_id="txn_cat_split",
        account_id=account.id,
        booking_date=date(2026, 1, 7),
        amount=-10.0,
        category_id="cat_groceries",
        counterparty_name="Split shop",
    )
    # No category row carries `cat_gone_for_good`: the reader deleted it, and a split part is
    # JSON the foreign key does not reach, so the part stayed filed under it.
    split.splits = [
        {"category_id": "cat_gone_for_good", "amount": -4.0},
        {"category_id": "cat_groceries", "amount": -6.0},
    ]
    db_session.add_all([unfiled, split])
    await db_session.commit()


def _body(datasource: str, metrics: list[str]) -> dict[str, Any]:
    return {
        "from_date": "2026-01-01",
        "to_date": "2026-01-31",
        "locale": "nl",
        "runtime_filters": {},
        "config_json": {
            "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 12, "h": 7}],
            "widgets": [
                {
                    "id": "w1",
                    "type": "table",
                    # `["category"]` alone — the shape every preset asks in.
                    "datasource": {"key": datasource, "dimensions": ["category"], "metrics": metrics},
                }
            ],
        },
    }


@pytest.mark.parametrize(
    ("datasource", "metrics"),
    [
        ("top_categories_by_spend", ["expense"]),
        ("cashflow_by_category", ["expense"]),
        ("budget_vs_actual_envelope", ["actual"]),
    ],
)
async def test_a_category_row_carries_its_id_without_being_asked(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    datasource: str,
    metrics: list[str],
) -> None:
    await _seed(db_session, monkeypatch)
    response = await client.post("/api/v1/reports/preview", json=_body(datasource, metrics))
    assert response.status_code == 200, response.text
    rows = response.json()["resolved_widgets"][0]["dataset"]
    # The id stands beside the name without the block asking for it — the one key
    # `dimensionCellLabel` and the pie resolve `categoryNames.cat_groceries` by.
    groceries = [row for row in rows if row.get("category_id") == "cat_groceries"]
    assert len(groceries) == 1, rows
    # And the stored name stays as the row's `category`: a name is never guessed.
    stored = (await db_session.execute(select(Category.name).where(Category.id == "cat_groceries"))).scalar_one()
    assert groceries[0]["category"] == stored


@pytest.mark.parametrize(
    "datasource",
    # The two split-aware category datasources a preset table or pie asks.
    ["top_categories_by_spend", "cashflow_by_category"],
)
async def test_a_deleted_category_folds_into_uncategorized_by_name_and_id(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    datasource: str,
) -> None:
    await _seed_a_deleted_category(db_session, monkeypatch)
    response = await client.post("/api/v1/reports/preview", json=_body(datasource, ["expense"]))
    assert response.status_code == 200, response.text
    rows = response.json()["resolved_widgets"][0]["dataset"]
    # The dead id reaches no row: the sheet would name it by `categoryNames.<id>` and print a
    # category the reader deleted.
    assert all(row.get("category_id") != "cat_gone_for_good" for row in rows), rows
    # One row for what is not filed — the rows the join found no category for and the rows with
    # none — under the one id the sheet names `Zonder categorie` by.
    unfiled = [row for row in rows if row.get("category") == "Uncategorized"]
    assert len(unfiled) == 1, rows
    assert unfiled[0]["category_id"] == "cat_uncategorized"
    # And the part's money is in it, not lost: 20 unfiled whole, 4 from the split part.
    assert unfiled[0]["expense"] == pytest.approx(24.0)
    # The other part stays where it was filed.
    groceries = [row for row in rows if row.get("category_id") == "cat_groceries"]
    assert len(groceries) == 1 and groceries[0]["expense"] == pytest.approx(6.0), rows


def test_the_workbook_does_not_grow_a_column_for_the_id() -> None:
    book = load_workbook(
        io.BytesIO(
            build_builder_xlsx(
                base_currency="EUR",
                resolved_widgets=[
                    {
                        "widget_id": "w1",
                        "widget_type": "table",
                        "datasource_key": "top_categories_by_spend",
                        "dataset": [
                            {"category": "Groceries", "category_id": "cat_groceries", "expense": 54.5}
                        ],
                        "total_rows": 1,
                    }
                ],
                title_map={"w1": "Per categorie"},
                report_title="Report",
                period_label="1 – 31 January 2026",
            )
        )
    )
    sheet = book.worksheets[1]
    heads = [sheet.cell(row=3, column=col).value for col in range(1, 4)]
    assert "Category id" not in heads and "category_id" not in heads, heads
    assert heads[:2] == ["Category", "Expense"]
