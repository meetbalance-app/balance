"""One observation in a value history can be corrected or removed without wiping the rest (#1089).

The owner's decision of 20 September 2026 (A): edit and delete one valuation or snapshot; the
existing `source` column says where a value came from; no free note, no migration. What these pin
is the rule the write endpoints share — the newest observation that remains is the current value
— and the one rule a correction may not break: one observation per date.
"""
from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.test_investment_snapshots import _holding

pytestmark = pytest.mark.asyncio


async def _asset_with_history(client: AsyncClient) -> tuple[str, dict[str, str]]:
    """Creation seeds one observation dated today; two more in 2030 sit above it, so the newest is
    always one of ours and "today" never decides a test."""
    created = (
        await client.post("/api/v1/assets", json={"name": "Art", "kind": "valuable", "current_value": 1000.0})
    ).json()
    asset_id = created["id"]
    for as_of, value in (("2030-03-01", 1200.0), ("2030-06-01", 1500.0)):
        resp = await client.post(f"/api/v1/assets/{asset_id}/valuations", json={"as_of": as_of, "value": value})
        assert resp.status_code == 201, resp.text
    rows = (await client.get(f"/api/v1/assets/{asset_id}/valuations")).json()
    return asset_id, {row["as_of"]: row["id"] for row in rows}


async def _asset_value(client: AsyncClient, asset_id: str) -> float:
    rows = (await client.get("/api/v1/assets")).json()
    return float(next(a for a in rows if a["id"] == asset_id)["current_value"])


async def test_a_typo_in_an_asset_valuation_is_corrected_in_place(client: AsyncClient) -> None:
    asset_id, by_date = await _asset_with_history(client)
    resp = await client.patch(
        f"/api/v1/assets/{asset_id}/valuations/{by_date['2030-06-01']}", json={"value": 1550.0}
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["value"] == 1550.0
    assert resp.json()["source"] == "manual", "the source stays what it was"
    # It was the newest, so the item's figure follows the correction.
    assert await _asset_value(client, asset_id) == pytest.approx(1550.0)
    history = (await client.get(f"/api/v1/assets/{asset_id}/valuations")).json()
    assert len(history) == 3, "corrected, not wiped"


async def test_correcting_an_older_observation_leaves_the_current_value_alone(client: AsyncClient) -> None:
    asset_id, by_date = await _asset_with_history(client)
    resp = await client.patch(
        f"/api/v1/assets/{asset_id}/valuations/{by_date['2030-03-01']}", json={"value": 900.0}
    )
    assert resp.status_code == 200, resp.text
    assert await _asset_value(client, asset_id) == pytest.approx(1500.0)


async def test_deleting_the_newest_promotes_the_one_that_remains(client: AsyncClient) -> None:
    asset_id, by_date = await _asset_with_history(client)
    resp = await client.delete(f"/api/v1/assets/{asset_id}/valuations/{by_date['2030-06-01']}")
    assert resp.status_code == 204, resp.text
    assert await _asset_value(client, asset_id) == pytest.approx(1200.0)
    history = (await client.get(f"/api/v1/assets/{asset_id}/valuations")).json()
    # The rest stays: the March observation and the one creation seeded today.
    assert len(history) == 2 and history[0]["as_of"] == "2030-03-01"
    # Gone is gone.
    assert (await client.delete(f"/api/v1/assets/{asset_id}/valuations/{by_date['2030-06-01']}")).status_code == 404


async def test_moving_an_observation_onto_a_taken_date_is_refused(client: AsyncClient) -> None:
    asset_id, by_date = await _asset_with_history(client)
    resp = await client.patch(
        f"/api/v1/assets/{asset_id}/valuations/{by_date['2030-03-01']}", json={"as_of": "2030-06-01"}
    )
    assert resp.status_code == 409, resp.text
    # A free date is taken, and the date that becomes newest decides the current value.
    resp = await client.patch(
        f"/api/v1/assets/{asset_id}/valuations/{by_date['2030-03-01']}", json={"as_of": "2030-09-01"}
    )
    assert resp.status_code == 200, resp.text
    assert await _asset_value(client, asset_id) == pytest.approx(1200.0)


async def test_a_valuation_of_another_asset_is_not_found(client: AsyncClient) -> None:
    asset_id, by_date = await _asset_with_history(client)
    other = (await client.post("/api/v1/assets", json={"name": "Car", "kind": "vehicle", "current_value": 5000.0})).json()
    resp = await client.patch(
        f"/api/v1/assets/{other['id']}/valuations/{by_date['2030-06-01']}", json={"value": 1.0}
    )
    assert resp.status_code == 404
    assert (await client.delete(f"/api/v1/assets/{other['id']}/valuations/{by_date['2030-06-01']}")).status_code == 404
    assert await _asset_value(client, asset_id) == pytest.approx(1500.0)


async def test_a_snapshot_is_corrected_deleted_and_promoted_the_same_way(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    investment_id = await _holding(db_session, value=1000.0)
    await db_session.commit()
    ids: dict[str, str] = {}
    # Dates before today (#1565): in 2030 every row was newer than any figure the holding could
    # carry, which hid the case where it is not.
    for snapshot_date, value in (("2025-03-01", 1200.0), ("2025-06-01", 1500.0)):
        resp = await client.post(
            f"/api/v1/investments/{investment_id}/snapshots",
            json={"snapshot_date": snapshot_date, "value_eur": value},
        )
        assert resp.status_code == 201, resp.text
        ids[snapshot_date] = resp.json()["id"]

    resp = await client.patch(
        f"/api/v1/investments/{investment_id}/snapshots/{ids['2025-06-01']}", json={"value_eur": 1600.0}
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["source"] == "manual"
    holdings = (await client.get("/api/v1/investments")).json()
    assert next(h for h in holdings if h["id"] == investment_id)["current_value"] == pytest.approx(1600.0)

    resp = await client.patch(
        f"/api/v1/investments/{investment_id}/snapshots/{ids['2025-03-01']}", json={"snapshot_date": "2025-06-01"}
    )
    assert resp.status_code == 409

    resp = await client.delete(f"/api/v1/investments/{investment_id}/snapshots/{ids['2025-06-01']}")
    assert resp.status_code == 204
    holdings = (await client.get("/api/v1/investments")).json()
    assert next(h for h in holdings if h["id"] == investment_id)["current_value"] == pytest.approx(1200.0)


async def test_a_backdated_valuation_does_not_replace_the_figure_stated_today(client: AsyncClient) -> None:
    """#1341, the asset side: already safe, because creating an asset and a PATCH of its value each
    write a valuation row dated today, so a valuation for an earlier date is never the newest. This
    pins that, so the investment-side fault cannot arrive here by a change to the seeding."""
    from datetime import timedelta

    from app.core.timezone import now_local

    created = (
        await client.post("/api/v1/assets", json={"name": "Boat", "kind": "vehicle", "current_value": 1000.0})
    ).json()
    asset_id = created["id"]
    patched = await client.patch(f"/api/v1/assets/{asset_id}", json={"current_value": 2000.0})
    assert patched.status_code == 200, patched.text
    last_year = (now_local().date() - timedelta(days=365)).isoformat()
    resp = await client.post(f"/api/v1/assets/{asset_id}/valuations", json={"as_of": last_year, "value": 800.0})
    assert resp.status_code == 201, resp.text
    assert await _asset_value(client, asset_id) == 2000.0
