"""An amount the app could not send back exactly is refused where it is written (#1850).

`MoneyNumber` sends a total as the JSON number whose value is the exact amount, and refuses one a
double cannot carry rather than send a neighbour (`schemas/money.py`). The assets summary and the
budget board send their totals that way since #1850, while the routes that write their figures
still took any finite number. Measured on n64/d2: an asset of 1e16, a category budget of 1e200 or
an allocation of 1e16 was taken, and the next GET /assets/summary or GET /budgets/envelopes failed
as a whole (500), the board with it, so the reader could not reach the envelope to undo it. The
API fuzzer draws such a figure for an unbounded number more often than not: 67 and 56 of the 124
and 138 numbers drawn for a category's budget and an asset's value were 7e13 or more.

Now each write behind those totals refuses an amount with more than fifteen digits in its
currency's minor units (ten trillion euros, a thousand trillion yen) with 422 and the reason: the
asset, its edit and its valuations through the check every write route shares (`on_grid`), a
category's budget and target, and an envelope's allocation, adjustment and move. An amount at the
edge is taken, and the totals of a few such amounts still go out exactly.
"""

from __future__ import annotations

import json
from decimal import Decimal

import pytest
from httpx import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from tests.conftest import BaseCurrency

pytestmark = pytest.mark.asyncio

#: Past reach in every currency below: sixteen digits of cents, and far past them.
_PAST = (1e16, 8e13, 1e200)


def _refused_past_reach(response: Response) -> bool:
    # Past eighteen digits the amount type itself refuses, before the route reads it on its grid.
    said = ("more than fifteen digits", "at most eighteen digits before the point")
    return response.status_code == 422 and any(words in response.text for words in said)


async def _asset(client: AsyncClient, value: float, currency: str) -> Response:
    return await client.post(
        "/api/v1/assets",
        json={"name": "House", "kind": "property", "current_value": value, "currency": currency},
    )


@pytest.mark.parametrize("value", _PAST)
async def test_an_asset_past_reach_is_refused_and_the_summary_still_answers(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency, value: float
) -> None:
    assert (await _asset(client, 12.34, base_currency.code)).status_code == 201
    refused = await _asset(client, value, base_currency.code)
    assert _refused_past_reach(refused), refused.text
    summary = await client.get("/api/v1/assets/summary")
    assert summary.status_code == 200, summary.text
    assert summary.json()["total_assets"] == 12.34


async def test_an_asset_edit_and_a_valuation_past_reach_are_refused(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    asset = await _asset(client, 100.0, base_currency.code)
    assert asset.status_code == 201, asset.text
    asset_id = asset.json()["id"]
    edited = await client.patch(f"/api/v1/assets/{asset_id}", json={"current_value": 1e16})
    assert _refused_past_reach(edited), edited.text
    valued = await client.post(
        f"/api/v1/assets/{asset_id}/valuations",
        json={"as_of": today_local().isoformat(), "value": 1e16},
    )
    assert _refused_past_reach(valued), valued.text
    assert (await client.get("/api/v1/assets/summary")).status_code == 200


@pytest.mark.parametrize("value", _PAST)
async def test_a_category_budget_past_reach_is_refused_and_the_board_still_answers(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency, value: float
) -> None:
    budget = await client.post("/api/v1/categories", json={"name": "Big", "monthly_budget": value})
    assert _refused_past_reach(budget), budget.text
    target = await client.post("/api/v1/categories", json={"name": "Goal", "target_amount": value})
    assert _refused_past_reach(target), target.text
    food = await client.post("/api/v1/categories", json={"name": "Food", "monthly_budget": 12.34})
    assert food.status_code == 201, food.text
    raised = await client.patch(f"/api/v1/categories/{food.json()['id']}", json={"monthly_budget": value})
    assert _refused_past_reach(raised), raised.text
    board = await client.get("/api/v1/budgets/envelopes", params={"month_key": today_local().strftime("%Y-%m")})
    assert board.status_code == 200, board.text


@pytest.mark.parametrize("value", _PAST)
async def test_an_envelope_allocation_adjustment_or_move_past_reach_is_refused(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency, value: float
) -> None:
    month = today_local().strftime("%Y-%m")
    ids = []
    for name in ("Food", "Rent"):
        made = await client.post("/api/v1/categories", json={"name": name, "monthly_budget": 10.0})
        assert made.status_code == 201, made.text
        ids.append(made.json()["id"])
    allocated = await client.post(
        "/api/v1/budgets/envelopes/allocate", json={"month_key": month, "category_id": ids[0], "amount": value}
    )
    assert _refused_past_reach(allocated), allocated.text
    adjusted = await client.post(
        "/api/v1/budgets/envelopes/adjust", json={"month_key": month, "category_id": ids[0], "amount": -value}
    )
    assert _refused_past_reach(adjusted), adjusted.text
    moved = await client.post(
        "/api/v1/budgets/envelopes/move",
        json={"month_key": month, "from_category_id": ids[0], "to_category_id": ids[1], "amount": value},
    )
    assert _refused_past_reach(moved), moved.text
    board = await client.get("/api/v1/budgets/envelopes", params={"month_key": month})
    assert board.status_code == 200, board.text


# -- At the edge: taken, and sent exactly ---------------------------------------------------------


@pytest.mark.parametrize(
    ("currency", "edge", "past"),
    [
        ("EUR", 9999999999999.99, 10000000000000.0),
        ("JPY", 999999999999999.0, 1000000000000000.0),
        ("KWD", 999999999999.999, 1000000000000.0),
    ],
)
async def test_an_asset_at_the_edge_is_taken_and_one_digit_more_is_not(
    client: AsyncClient, db_session: AsyncSession, currency: str, edge: float, past: float
) -> None:
    taken = await _asset(client, edge, currency)
    assert taken.status_code == 201, taken.text
    assert _refused_past_reach(await _asset(client, past, currency))


async def test_totals_of_amounts_at_the_edge_go_out_exactly(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """PARITY: what the routes take, the two answers send, to the cent."""
    code = base_currency.code
    for value in (9999999999999.99, 9999999999999.99, 0.03):
        assert (await _asset(client, value, code)).status_code == 201
    summary = await client.get("/api/v1/assets/summary")
    assert summary.status_code == 200, summary.text
    assert json.loads(summary.text, parse_float=Decimal)["total_assets"] == Decimal("20000000000000.01")

    month = today_local().strftime("%Y-%m")
    made = await client.post("/api/v1/categories", json={"name": "Big", "monthly_budget": 9999999999999.99})
    assert made.status_code == 201, made.text
    allocated = await client.post(
        "/api/v1/budgets/envelopes/allocate",
        json={"month_key": month, "category_id": made.json()["id"], "amount": 9999999999999.99},
    )
    assert allocated.status_code == 200, allocated.text
    board = await client.get("/api/v1/budgets/envelopes", params={"month_key": month})
    assert board.status_code == 200, board.text
    items = json.loads(board.text, parse_float=Decimal)
    line = next(item for item in items["items"] if item["category_id"] == made.json()["id"])
    assert line["budgeted_amount"] == Decimal("19999999999999.98")
