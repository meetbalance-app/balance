"""The category breakdown's schema says where the board withheld a ceiling (#2117, item 3).

`budget_used_pct_rollup` was a non-null `float` defaulting to 0, while the endpoint sets it to the
board's percentage, a NaN sent as null where the board withheld the ceiling (no exchange rate,
#1954); `board_spent` and `board_budget` said they were null only for a category without a budget.
A client generated from the schema read the rollup as never null and a null board figure as "no
budget". The rollup is now typed nullable, and all three say they are null when a figure is withheld.
The wire itself is pinned by `test_welzijn_and_reports_read_the_board.py` (the withheld ceiling).
"""
from __future__ import annotations

from typing import Any

import pytest

from app.main import app

pytestmark = pytest.mark.asyncio


def _field(name: str) -> dict[str, Any]:
    field: dict[str, Any] = app.openapi()["components"]["schemas"]["CategoryBreakdown"]["properties"][name]
    return field


async def test_the_rollup_percentage_is_nullable() -> None:
    assert {"type": "null"} in _field("budget_used_pct_rollup").get("anyOf", [])


@pytest.mark.parametrize("name", ["budget_used_pct_rollup", "board_spent", "board_budget"])
async def test_each_board_figure_says_it_is_null_when_withheld(name: str) -> None:
    assert "null when a figure is withheld (no exchange rate)" in _field(name)["description"]
