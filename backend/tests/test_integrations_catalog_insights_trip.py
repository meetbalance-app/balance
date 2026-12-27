"""The AI provider's row under Settings → External services names what "Why?" on Insights sends.

`insight_why.finding_facts` hands the provider a recognised trip as a country, a number of days and
a number of payments, with sharing off (#1589). The row is the inventory of what leaves the box,
and a country is none of "the totals worked out here", so the row names each field the trip
carries: a field added to the trip later fails here until the row names it too.
"""

from __future__ import annotations

from typing import Any

import pytest

from app.services import insight_why
from app.services.integrations_catalog import _CATALOG


async def _a_month_with_a_trip(_db: Any, month: str) -> dict[str, Any]:
    """One finding in the travel category, with the trip the page draws beside it."""
    return {
        "base_currency": "EUR",
        "month": month,
        "categories": [{"id": "cat_travel", "name": "Travel"}],
        "figures": {},
        "findings": [
            {
                "number": 1,
                "kind": "category_above_normal",
                "category_id": "cat_travel",
                "value": 900.0,
                "normal": 300.0,
                "trip": {"country3": "ESP", "days": 9, "payments": 12},
            }
        ],
    }


async def test_the_ai_row_names_every_field_a_trip_sends(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(insight_why.insights_page, "build_month", _a_month_with_a_trip)
    facts = await insight_why.finding_facts(None, "2026-07", 1, share_transactions=False)
    assert facts is not None
    trip = facts["trip"]
    assert isinstance(trip, dict)
    assert trip, "the finding carries no trip, so this test lost its subject"

    row = next(row for row in _CATALOG if row.key == "assistant_ai")
    assert "Insights" in row.data_sent
    for field in trip:
        assert field in row.data_sent, f"the AI provider's row does not say a trip's {field} leaves"
