"""The row limit a block drew with is the limit its stamp names (#1269 rule 47).

The panel offers 10 · 25 · 50 · all; the server applied its own bounds quietly — 1..5000 in general,
2..24 a side on the money flow, 25 by default for the top merchants — so "all" on a flow drew 24 and
nothing said so, and a block with no limit set lit no chip at all. The stamp now carries
`applied_limit`, and a limit the bounds changed is said as a warning naming the block — not
attributed to it, because the canvas draws an attributed warning in place of the chart.

On the wire, the same seed and route as `test_report_scope.py`.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.test_report_scope import _no_setup, _preview_body, _seed

pytestmark = pytest.mark.asyncio


async def _resolve(client: AsyncClient, key: str, dims: list[str], metrics: list[str], limit: Any) -> tuple[dict, list[str]]:
    body = _preview_body(key, dims, metrics)
    if limit is not None:
        body["config_json"]["widgets"][0]["datasource"]["filters"]["limit"] = limit
    response = await client.post("/api/v1/reports/preview", json=body)
    assert response.status_code == 200, response.text
    payload = response.json()
    return payload["resolved_widgets"][0], payload["warnings"]


async def test_all_on_a_money_flow_is_stamped_as_the_24_it_drew(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _no_setup(monkeypatch)
    await _seed(db_session)

    widget, warnings = await _resolve(client, "money_flow", ["source", "target"], ["amount"], 5000)
    assert widget["question"]["applied_limit"] == 24
    said = [w for w in warnings if "24 rows drawn where 5000 were asked" in w]
    assert len(said) == 1, warnings
    # Not attributed to the block: the canvas would draw an attributed warning INSTEAD of the flow.
    assert not said[0].endswith("(widget_id=w1)")


async def test_a_limit_inside_the_bounds_is_stamped_as_asked_and_says_nothing(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _no_setup(monkeypatch)
    await _seed(db_session)

    widget, warnings = await _resolve(client, "top_merchants", ["merchant"], ["amount"], 10)
    assert widget["question"]["applied_limit"] == 10
    assert not [w for w in warnings if "rows drawn where" in w]


async def test_no_limit_asked_is_stamped_as_the_datasource_default(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The case that lit no chip: nothing asked, a default applied, and nobody told."""
    await _no_setup(monkeypatch)
    await _seed(db_session)

    merchants, _ = await _resolve(client, "top_merchants", ["merchant"], ["amount"], None)
    assert merchants["question"]["applied_limit"] == 25
    flow, _ = await _resolve(client, "money_flow", ["source", "target"], ["amount"], None)
    assert flow["question"]["applied_limit"] == 8
