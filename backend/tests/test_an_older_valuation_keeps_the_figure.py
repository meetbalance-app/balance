"""An older valuation beside a newer figure leaves that figure alone, on every path (#1565).

Adding a valuation learned in #1341 that the holding's own figure carries a date too
(`last_valued`), and that a valuation older than it is history. Correcting one, deleting one and
the UPO import had not: each took the newest valuation whatever its date, so on a holding stated
at 10,000 today, correcting January's 8,000 to 8,100 made the figure 8,100, stamped "valued
today". One rule serves all four paths now.

The first four tests put an older valuation beside a figure stated today and check that neither
the figure nor its date moved. The next three pin the date a promoted figure is stamped with and
the rows that still carry it. The last pins the other half of the issue: a new figure typed on
the holding is itself a dated valuation, as it has always been on the asset side.

Every date is counted back from today, so the suite holds on any day.
"""
from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.investment import Investment
from tests.test_investment_snapshots import _holding

pytestmark = pytest.mark.asyncio


def _days_ago(days: int) -> str:
    return (today_local() - timedelta(days=days)).isoformat()


async def _stated_today(client: AsyncClient) -> tuple[str, str]:
    """A holding created at 10,000 through the route the settings screen uses, so its figure is
    stated today: its id, and its `last_valued` as the API reads it."""
    resp = await client.post(
        "/api/v1/investments", json={"name": "World ETF", "kind": "etf", "current_value": 10000.0}
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    return body["id"], body["last_valued"]


async def _valuation(client: AsyncClient, investment_id: str, *, days_ago: int, value: float) -> str:
    resp = await client.post(
        f"/api/v1/investments/{investment_id}/snapshots",
        json={"snapshot_date": _days_ago(days_ago), "value_eur": value},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def _row(client: AsyncClient, investment_id: str) -> dict[str, Any]:
    listed = (await client.get("/api/v1/investments")).json()
    return next(row for row in listed if row["id"] == investment_id)


async def test_adding_an_older_valuation_leaves_the_figure(client: AsyncClient) -> None:
    """The path #1341 already mended, pinned beside the three that were not."""
    investment_id, stated = await _stated_today(client)
    await _valuation(client, investment_id, days_ago=200, value=8000.0)
    row = await _row(client, investment_id)
    assert row["current_value"] == pytest.approx(10000.0)
    assert row["last_valued"] == stated


async def test_correcting_an_older_valuation_leaves_the_figure(client: AsyncClient) -> None:
    investment_id, stated = await _stated_today(client)
    snapshot_id = await _valuation(client, investment_id, days_ago=200, value=8000.0)
    resp = await client.patch(
        f"/api/v1/investments/{investment_id}/snapshots/{snapshot_id}", json={"value_eur": 8100.0}
    )
    assert resp.status_code == 200, resp.text
    # Moving it to another past date is the same kind of correction.
    resp = await client.patch(
        f"/api/v1/investments/{investment_id}/snapshots/{snapshot_id}",
        json={"snapshot_date": _days_ago(150)},
    )
    assert resp.status_code == 200, resp.text
    row = await _row(client, investment_id)
    assert row["current_value"] == pytest.approx(10000.0), "8,100 from the past is not today's figure"
    assert row["last_valued"] == stated


async def test_deleting_an_older_valuation_leaves_the_figure(client: AsyncClient) -> None:
    investment_id, stated = await _stated_today(client)
    older = await _valuation(client, investment_id, days_ago=300, value=7000.0)
    await _valuation(client, investment_id, days_ago=200, value=8000.0)
    resp = await client.delete(f"/api/v1/investments/{investment_id}/snapshots/{older}")
    assert resp.status_code == 204, resp.text
    row = await _row(client, investment_id)
    assert row["current_value"] == pytest.approx(10000.0), "the row left is older than the figure"
    assert row["last_valued"] == stated


async def test_an_older_upo_file_leaves_the_figure(client: AsyncClient) -> None:
    """The import compared the file's newest row with the snapshots only, and there were none."""
    investment_id, stated = await _stated_today(client)
    csv_data = (
        "datum,opgebouwd_kapitaal,verwachte_uitkering_per_maand\n"
        f"{_days_ago(300)},7000.00,500.00\n"
        f"{_days_ago(200)},8000.00,600.00\n"
    )
    resp = await client.post(
        f"/api/v1/investments/{investment_id}/upo-import",
        files={"file": ("upo.csv", csv_data.encode(), "text/csv")},
    )
    assert resp.status_code == 201, resp.text
    assert len(resp.json()) == 2, "the rows are stored as history either way"
    row = await _row(client, investment_id)
    assert row["current_value"] == pytest.approx(10000.0)
    assert row["last_valued"] == stated
    assert row["upo_year"] is None, "an older statement does not stamp its year on the holding"
    assert row["expected_monthly_payout"] is None


async def test_a_promoted_upo_row_is_stamped_with_its_own_date(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A statement was stamped with the day of the import, after which the #1341 rule refused a
    valuation that really was newer than the statement."""
    investment_id = await _holding(db_session)  # no dated figure of its own
    csv_data = f"datum,opgebouwd_kapitaal\n{_days_ago(200)},8000.00\n"
    resp = await client.post(
        f"/api/v1/investments/{investment_id}/upo-import",
        files={"file": ("upo.csv", csv_data.encode(), "text/csv")},
    )
    assert resp.status_code == 201, resp.text
    row = await _row(client, investment_id)
    assert row["current_value"] == pytest.approx(8000.0)
    assert row["last_valued"].startswith(_days_ago(200))

    await _valuation(client, investment_id, days_ago=100, value=9000.0)
    assert (await _row(client, investment_id))["current_value"] == pytest.approx(9000.0)


async def test_deleting_the_figure_hands_it_to_the_row_below_with_that_rows_date(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The other half of the rule: when the row removed WAS the figure, the newest that remains
    takes its place (#1089), and `last_valued` says that row's date, not the day of the delete."""
    investment_id = await _holding(db_session)
    await _valuation(client, investment_id, days_ago=300, value=7000.0)
    newest = await _valuation(client, investment_id, days_ago=200, value=8000.0)
    resp = await client.delete(f"/api/v1/investments/{investment_id}/snapshots/{newest}")
    assert resp.status_code == 204, resp.text
    row = await _row(client, investment_id)
    assert row["current_value"] == pytest.approx(7000.0)
    assert row["last_valued"].startswith(_days_ago(300))


async def test_a_figure_stamped_with_the_day_it_was_typed_still_follows_its_row(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Until #1409 a promotion stamped `last_valued` with the day it was typed, not the row's own
    date, so a figure promoted then reads as newer than its row. Correcting or deleting that row
    must still move the figure, or the date rule would freeze it on a value that is gone."""
    investment_id = await _holding(db_session)
    await _valuation(client, investment_id, days_ago=300, value=7000.0)
    newest = await _valuation(client, investment_id, days_ago=200, value=8000.0)
    held = await db_session.get(Investment, investment_id)
    assert held is not None
    typed_later = datetime.combine(today_local() - timedelta(days=190), time())

    held.last_valued = typed_later
    await db_session.flush()
    resp = await client.patch(
        f"/api/v1/investments/{investment_id}/snapshots/{newest}", json={"value_eur": 8100.0}
    )
    assert resp.status_code == 200, resp.text
    assert (await _row(client, investment_id))["current_value"] == pytest.approx(8100.0)

    held.last_valued = typed_later
    await db_session.flush()
    resp = await client.delete(f"/api/v1/investments/{investment_id}/snapshots/{newest}")
    assert resp.status_code == 204, resp.text
    assert (await _row(client, investment_id))["current_value"] == pytest.approx(7000.0)


async def test_a_new_figure_on_the_holding_is_recorded_as_todays_valuation(client: AsyncClient) -> None:
    """The edit form's PATCH put the value on the holding and nowhere else, so the value history,
    and the net worth read back from it (#1559), never saw it."""
    investment_id, _stated = await _stated_today(client)
    await _valuation(client, investment_id, days_ago=200, value=8000.0)
    snapshots = f"/api/v1/investments/{investment_id}/snapshots"

    resp = await client.patch(f"/api/v1/investments/{investment_id}", json={"current_value": 11000.0})
    assert resp.status_code == 200, resp.text
    today = today_local().isoformat()
    history = (await client.get(snapshots)).json()
    assert [row["snapshot_date"] for row in history] == [today, _days_ago(200)]
    assert history[0]["value_eur"] == pytest.approx(11000.0)
    assert history[0]["source"] == "manual"

    # A second change the same day replaces that row, one observation per date; a PATCH that
    # leaves the value alone records nothing.
    await client.patch(f"/api/v1/investments/{investment_id}", json={"current_value": 11500.0})
    await client.patch(f"/api/v1/investments/{investment_id}", json={"name": "World ETF (acc)"})
    history = (await client.get(snapshots)).json()
    assert [row["snapshot_date"] for row in history] == [today, _days_ago(200)]
    assert history[0]["value_eur"] == pytest.approx(11500.0)

    # The figure stands on a row now, so deleting the older one leaves it where it is.
    resp = await client.delete(f"{snapshots}/{history[1]['id']}")
    assert resp.status_code == 204, resp.text
    assert (await _row(client, investment_id))["current_value"] == pytest.approx(11500.0)
