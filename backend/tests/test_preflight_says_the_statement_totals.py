"""The preflight carries the statement's own totals check (#1544).

The reader compares the rows it read with the totals the statement's header states, and the route
builds the preview: a field the route does not pass reaches no screen, which is how #1023 hid
`already_imported` for months. So this goes through the route. A statement that states its totals
carries the check, one row short says which figures it misses and by how much, a card statement
carries its own, and a file that states none carries null.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from tests.test_bank_importers import (
    _ABN_TOTALS_HEADER,
    _ABN_TOTALS_ROWS,
    _ABN_TWO_LINE_HEADER,
    _ICS_SEPTEMBER,
)

pytestmark = pytest.mark.asyncio


async def _preflight(client: AsyncClient, text: str) -> dict:
    response = await client.post(
        "/api/v1/transactions/import/bank/preflight",
        files={"file": ("statement.txt", text.encode("utf-8"), "text/plain")},
    )
    assert response.status_code == 200, response.text
    return response.json()


async def test_a_statement_that_states_its_totals_carries_the_check(client: AsyncClient) -> None:
    body = await _preflight(client, _ABN_TWO_LINE_HEADER + _ABN_TOTALS_HEADER + _ABN_TOTALS_ROWS)
    assert body["totals"] == {
        "stated_out": pytest.approx(512.34),
        "stated_in": pytest.approx(1000.0),
        "opening": pytest.approx(1000.0),
        "closing": pytest.approx(1487.66),
        "adds_up": True,
        "misses": [],
    }


async def test_a_row_short_says_which_totals_it_misses_and_by_how_much(client: AsyncClient) -> None:
    rows = _ABN_TOTALS_ROWS.split("25-04 ")[0]
    body = await _preflight(client, _ABN_TWO_LINE_HEADER + _ABN_TOTALS_HEADER + rows)
    assert body["totals"]["adds_up"] is False
    assert [(m["figure"], m["difference"]) for m in body["totals"]["misses"]] == [
        ("in", pytest.approx(1000.0)),
        ("closing", pytest.approx(1000.0)),
    ]


async def test_a_card_statement_carries_its_totals_too(client: AsyncClient) -> None:
    body = await _preflight(client, _ICS_SEPTEMBER)
    assert body["bank_key"] == "ics_card_text"
    assert body["totals"]["adds_up"] is True
    assert (body["totals"]["opening"], body["totals"]["closing"]) == (
        pytest.approx(-150.0),
        pytest.approx(-133.0),
    )


async def test_a_statement_that_states_no_totals_carries_none(client: AsyncClient) -> None:
    body = await _preflight(client, _ABN_TWO_LINE_HEADER + _ABN_TOTALS_ROWS)
    assert body["totals"] is None
