"""Her §26.6: a block whose source was deleted says so — `Geen gegevens · deze categorie bestaat
niet meer` — instead of "no payments in this period", which is the sentence for a period that WAS
measured and held nothing.

The one source a block names by itself is her sparkline's fifth series: one category, by id
(`filters.category_id`, section 30). Accounts are never chosen per block — the report filter
excludes them, and an excluded id that no longer exists excludes nothing — so the category is the
reference that can expire. The renderer has known the reason since #688
(`report-block-notice.tsx`); the planner never produced it (status of 14 September, slice 4 #45,
slice 6 R3.7, slice 8 §6), so the sentence was unreachable.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.test_report_templates import _seed_account, _txn


async def _seed(db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)
    account = await _seed_account(db_session)
    db_session.add(
        _txn(
            txn_id="txn_groceries",
            account_id=account.id,
            booking_date=date(2026, 1, 5),
            amount=-42.5,
            category_id="cat_groceries",
            counterparty_name="Albert Heijn",
        )
    )
    await db_session.commit()


def _body(category_id: str) -> dict[str, Any]:
    return {
        "from_date": "2026-01-01",
        "to_date": "2026-01-31",
        "locale": "nl",
        "runtime_filters": {},
        "config_json": {
            "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 3, "h": 2}],
            "widgets": [
                {
                    "id": "w1",
                    "type": "sparkline",
                    "datasource": {
                        "key": "cashflow_by_category",
                        "dimensions": ["month"],
                        "metrics": ["expense"],
                        "filters": {"category_id": category_id},
                    },
                }
            ],
        },
    }


async def _reason(client: AsyncClient, category_id: str) -> str | None:
    response = await client.post("/api/v1/reports/preview", json=_body(category_id))
    assert response.status_code == 200, response.text
    widget: dict[str, Any] = response.json()["resolved_widgets"][0]
    assert widget["dataset"] == []
    return widget["empty_reason"]


async def test_a_block_on_a_category_that_no_longer_exists_says_so(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _seed(db_session, monkeypatch)
    # No category carries this id (deleted, or never there): the source is gone, not the period.
    assert await _reason(client, "cat_gone_for_good") == "source_deleted"


async def test_a_category_that_exists_but_held_nothing_is_an_empty_period(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _seed(db_session, monkeypatch)
    # A curated category with no payments this month: the period was measured and was empty.
    assert await _reason(client, "cat_transport") == "no_rows"
