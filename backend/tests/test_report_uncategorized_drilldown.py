"""#2867: the Uncategorized bar of a category report opens the rows it counted.

The report folds a row without a category into `cat_uncategorized` (`coalesce(Category.id,
"cat_uncategorized")`), so the bar carries that key, while the rows it counted store no category.
The drilldown matched the key literally and opened 0 rows behind a bar that counted two.
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category
from tests.test_report_templates import _seed_account, _txn


async def _seed(db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    account = await _seed_account(db_session)
    db_session.add_all([
        _txn(txn_id="txn_none", account_id=account.id, booking_date=date(2026, 1, 5), amount=-14.0,
             category_id=None, counterparty_name="Kiosk"),
        _txn(txn_id="txn_filed_uncat", account_id=account.id, booking_date=date(2026, 1, 6), amount=-9.0,
             category_id="cat_uncategorized", counterparty_name="Stall"),
        # Outside the selection: a categorised row in the same month.
        _txn(txn_id="txn_groceries", account_id=account.id, booking_date=date(2026, 1, 7), amount=-30.0,
             category_id="cat_groceries", counterparty_name="Shop"),
    ])
    await db_session.commit()


async def _drill(client: AsyncClient, dimensions: list[str], selected: dict[str, str]) -> dict[str, object]:
    resp = await client.post(
        "/api/v1/reports/drilldown",
        json={
            "datasource_key": "cashflow_by_category",
            "widget_id": "w1",
            "dimensions": dimensions,
            "from_date": "2026-01-01",
            "to_date": "2026-01-31",
            "runtime_filters": {"exclude_internal": True},
            "datasource_filters": {},
            "selected_row": selected,
            "limit": 50,
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


async def test_the_uncategorized_bar_opens_the_rows_it_counted(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _seed(db_session, monkeypatch)

    payload = await _drill(client, ["month", "category_id"], {"month": "2026-01", "category_id": "cat_uncategorized"})

    assert sorted(row["id"] for row in payload["rows"]) == ["txn_filed_uncat", "txn_none"], payload
    assert payload["total_rows"] == 2


async def test_a_bar_grouped_by_name_and_id_opens_its_own_rows(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Grouped by name as well, the two kinds are two bars of one id: the rows without a category
    # under "Uncategorized", the rows filed under `cat_uncategorized` under its stored name.
    await _seed(db_session, monkeypatch)
    stored = await db_session.get(Category, "cat_uncategorized")
    assert stored is not None and stored.name != "Uncategorized", "the fixture needs the two names apart"

    unfiled = await _drill(client, ["month", "category", "category_id"],
                           {"month": "2026-01", "category": "Uncategorized", "category_id": "cat_uncategorized"})
    filed = await _drill(client, ["month", "category", "category_id"],
                         {"month": "2026-01", "category": stored.name, "category_id": "cat_uncategorized"})

    assert [row["id"] for row in unfiled["rows"]] == ["txn_none"], unfiled
    assert [row["id"] for row in filed["rows"]] == ["txn_filed_uncat"], filed
