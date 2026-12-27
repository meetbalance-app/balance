"""#2825 INV-2 follow-ups: net worth never shows an amount whose valuation was deleted.

Two gaps older than INV-2's repair, found in its review:
- THE SAME DAY. A holding stated today, given a valuation (or a new value) for today and then
  the row deleted, kept the deleted amount: one row per date, so the figure it replaced has no day
  of its own to stand on, and with no row left "the item's own figure stands" was the deleted
  one. The asset route did the same after a value change on the day its seed row was written.
- A CORRECTED DATE. `update_snapshot` moved a back-dated row past the figure without storing the
  figure first, so deleting the moved row left an empty history and the moved row's amount.
"""
from __future__ import annotations

from datetime import datetime, time, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import now_local, today_local
from app.models.investment import Investment
from app.models.investment_snapshot import InvestmentSnapshot
from app.services.net_worth import compute_net_worth_in_base

pytestmark = pytest.mark.asyncio


def _holding(holding_id: str, value: float, stated: datetime) -> Investment:
    return Investment(id=holding_id, name="World ETF", kind="etf", current_value=value, currency="EUR",
                      is_active=True, last_valued=stated)


async def _figure(client: AsyncClient, holding_id: str) -> float:
    return next(r for r in (await client.get("/api/v1/investments")).json() if r["id"] == holding_id)["current_value"]


async def test_a_valuation_typed_and_deleted_on_the_day_the_figure_was_stated(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(_holding("inv_sameday", 10000.0, now_local().replace(tzinfo=None)))
    await db_session.commit()

    typo = (await client.post("/api/v1/investments/inv_sameday/snapshots",
                              json={"snapshot_date": today_local().isoformat(), "value": 120000.0})).json()
    assert (await client.delete(f"/api/v1/investments/inv_sameday/snapshots/{typo['id']}")).status_code == 204

    total, _trace = await compute_net_worth_in_base(db_session)
    figure = await _figure(client, "inv_sameday")
    assert figure == 0.0 and (total is None or total.amount == Decimal("0.00")), (
        f"the valuation of 120,000.00 was deleted, yet the holding reads {figure:,.2f} and net worth "
        f"{total.amount if total else None}"
    )


async def test_a_new_value_set_and_its_row_deleted_on_the_same_day(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(_holding("inv_samepatch", 10000.0, now_local().replace(tzinfo=None)))
    await db_session.commit()

    assert (await client.patch("/api/v1/investments/inv_samepatch", json={"current_value": 50000.0})).status_code == 200
    todays = (await client.get("/api/v1/investments/inv_samepatch/snapshots")).json()
    assert [r["value_eur"] for r in todays] == [50000.0]
    assert (await client.delete(f"/api/v1/investments/inv_samepatch/snapshots/{todays[0]['id']}")).status_code == 204

    total, _trace = await compute_net_worth_in_base(db_session)
    assert await _figure(client, "inv_samepatch") == 0.0
    assert total is None or total.amount == Decimal("0.00")


async def test_an_asset_valued_twice_on_its_first_day_and_the_row_deleted(client: AsyncClient) -> None:
    created = (await client.post("/api/v1/assets", json={
        "name": "Painting", "kind": "valuable", "current_value": 10000.0, "currency": "EUR",
    })).json()
    assert (await client.patch(f"/api/v1/assets/{created['id']}", json={"current_value": 50000.0})).status_code == 200
    rows = (await client.get(f"/api/v1/assets/{created['id']}/valuations")).json()
    assert [r["value"] for r in rows] == [50000.0]
    assert (await client.delete(f"/api/v1/assets/{created['id']}/valuations/{rows[0]['id']}")).status_code == 204

    asset = next(r for r in (await client.get("/api/v1/assets")).json() if r["id"] == created["id"])
    assert asset["current_value"] == 0.0, "the deleted 50,000.00 stayed on the asset"


async def test_a_back_dated_row_moved_to_today_and_deleted_gives_the_figure_back(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    stated = today_local() - timedelta(days=10)
    db_session.add(_holding("inv_moved", 10000.0, datetime.combine(stated, time(9, 0))))
    db_session.add(InvestmentSnapshot(id="snap_moved_old", investment_id="inv_moved",
                                      snapshot_date=stated - timedelta(days=30), value_eur=6000.0, source="manual"))
    await db_session.commit()

    moved = await client.patch("/api/v1/investments/inv_moved/snapshots/snap_moved_old",
                               json={"snapshot_date": today_local().isoformat(), "value": 90000.0})
    assert moved.status_code == 200, moved.text
    assert await _figure(client, "inv_moved") == pytest.approx(90000.0)
    assert (await client.delete("/api/v1/investments/inv_moved/snapshots/snap_moved_old")).status_code == 204

    history = (await client.get("/api/v1/investments/inv_moved/snapshots")).json()
    figure = await _figure(client, "inv_moved")
    assert figure == pytest.approx(10000.0), (
        f"the row moved to today at 90,000.00 was deleted: the holding reads {figure:,.2f} under a history "
        f"of {[(r['snapshot_date'], r['value_eur']) for r in history]}, where its own 10,000.00 of "
        f"{stated.isoformat()} is right"
    )
    assert [(r["snapshot_date"], r["value_eur"]) for r in history] == [(stated.isoformat(), 10000.0)]


async def test_deleting_an_older_row_of_the_same_amount_leaves_the_figure(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    # Review probe: an older row is history (#1341), even when its amount equals the figure.
    stated = today_local() - timedelta(days=10)
    db_session.add(_holding("inv_equal_old", 10000.0, datetime.combine(stated, time(9, 0))))
    await db_session.commit()
    old = (await client.post("/api/v1/investments/inv_equal_old/snapshots",
                             json={"snapshot_date": (stated - timedelta(days=30)).isoformat(), "value": 10000.0})).json()
    assert (await client.delete(f"/api/v1/investments/inv_equal_old/snapshots/{old['id']}")).status_code == 204

    assert await _figure(client, "inv_equal_old") == pytest.approx(10000.0)
