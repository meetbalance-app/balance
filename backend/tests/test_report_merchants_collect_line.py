"""Her §5's collect line under a merchants table — `de overige N — Bedrag: € X` — needs an honest
count (#255 of `sjablonen opgemaakt`, template 10).

MEASURED 13 September 2026 on the review instance: a merchants table capped at five drew five rows
and no collect line at all. `_dataset_top_merchants` cut its own rows (`sorted_states[:limit]`,
default 25) BEFORE the generic path measured `total_rows = len(dataset)` and the whole-dataset
totals, so the planner reported a top-25 as a population of 25, the document computed zero omitted
rows, and the line the template is drawn with never printed. The fixture holds more merchants than
the cut, so only a count taken before the cut reads as the whole.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.test_report_templates import _seed_account, _txn

MERCHANTS = 30


async def _seed(db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)
    account = await _seed_account(db_session)
    db_session.add_all(
        [
            _txn(
                txn_id=f"txn_merchant_{i:02d}",
                account_id=account.id,
                booking_date=date(2026, 1, 1 + (i % 28)),
                amount=-(10.0 + i),
                category_id="cat_groceries",
                counterparty_name=f"Merchant {i:02d}",
            )
            for i in range(MERCHANTS)
        ]
    )
    await db_session.commit()


def _body(filters: dict[str, Any]) -> dict[str, Any]:
    return {
        "from_date": "2026-01-01",
        "to_date": "2026-01-31",
        "locale": "en",
        "runtime_filters": {},
        "config_json": {
            "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 12, "h": 7}],
            "widgets": [
                {
                    "id": "w1",
                    "type": "table",
                    "datasource": {
                        "key": "top_merchants_by_volume",
                        "dimensions": ["merchant"],
                        "metrics": ["amount", "transaction_count"],
                        "filters": {"exclude_internal": True, **filters},
                    },
                }
            ],
        },
    }


async def _widget(client: AsyncClient, filters: dict[str, Any]) -> dict[str, Any]:
    response = await client.post("/api/v1/reports/preview", json=_body(filters))
    assert response.status_code == 200, response.text
    widget: dict[str, Any] = response.json()["resolved_widgets"][0]
    return widget


@pytest.mark.parametrize(("filters", "shown"), [({}, 25), ({"limit": 5}, 5)])
async def test_a_capped_merchants_table_still_counts_and_sums_every_merchant(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    filters: dict[str, Any],
    shown: int,
) -> None:
    await _seed(db_session, monkeypatch)
    widget = await _widget(client, filters)
    assert len(widget["dataset"]) == shown, "the cut itself is unchanged"
    # THE POPULATION, not the page: the document draws `total_rows - len(dataset)` as the
    # collect line's count, and a population equal to the page prints no line at all.
    assert widget["total_rows"] == MERCHANTS
    # AND THE WHOLE'S WORTH, measured before the cut: the collect line names what the omitted
    # merchants were worth, which the page cannot add up from the rows it was handed.
    whole = sum(10.0 + i for i in range(MERCHANTS))
    assert widget["question"]["totals"]["amount"] == pytest.approx(whole)
    # The page keeps the largest first — the cut takes the tail, never the head.
    assert widget["dataset"][0]["merchant"] == f"Merchant {MERCHANTS - 1:02d}"
