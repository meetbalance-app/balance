"""Audit 13 (functional, INV): deleting a holding's only valuation leaves the deleted amount.

A holding added through the settings screen (`POST /investments`) gets its figure and
`last_valued`, but no snapshot row (an asset's create seeds one, `assets.create_asset`). The first
valuation typed into its history panel is then the only row, and it is promoted over the figure.
Delete that row (a typo, say) and `_promote_newest_snapshot` finds nothing left, so "the holding's
own figure stands": the figure IS the deleted row's amount. The history panel is empty again, while
the holding, and net worth, keep the amount the reader just removed; the figure it had before is
gone. The asset route, given the same steps, gives the earlier value back.
"""
from __future__ import annotations

from datetime import datetime, time, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.investment import Investment
from app.models.manual_asset import ManualAsset, ManualAssetValuation
from app.services.net_worth import compute_net_worth_in_base

pytestmark = pytest.mark.asyncio


async def test_deleting_the_only_valuation_gives_the_holding_its_earlier_figure_back(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    long_ago = today_local() - timedelta(days=200)
    # What `create_investment` leaves, 200 days ago: the figure and `last_valued`, no snapshot row.
    db_session.add(
        Investment(
            id="inv_audit13_only",
            name="World ETF",
            kind="etf",
            current_value=10000.0,
            currency="EUR",
            is_active=True,
            last_valued=datetime.combine(long_ago, time(10, 0)),
        )
    )
    # The same holding as an asset, created the same day: `create_asset` seeds a valuation row.
    db_session.add(
        ManualAsset(id="ast_audit13_only", name="Painting", kind="valuable", current_value=10000.0, currency="EUR")
    )
    db_session.add(
        ManualAssetValuation(
            id="val_audit13_seed", asset_id="ast_audit13_only", as_of=long_ago, value=10000.0,
            source="manual", created_at=datetime.combine(long_ago, time(10, 0)),
        )
    )
    await db_session.commit()

    today = today_local().isoformat()
    typo = (
        await client.post(
            "/api/v1/investments/inv_audit13_only/snapshots", json={"snapshot_date": today, "value": 120000.0}
        )
    ).json()
    asset_typo = (
        await client.post("/api/v1/assets/ast_audit13_only/valuations", json={"as_of": today, "value": 120000.0})
    ).json()
    assert (await client.delete(f"/api/v1/investments/inv_audit13_only/snapshots/{typo['id']}")).status_code == 204
    assert (await client.delete(f"/api/v1/assets/ast_audit13_only/valuations/{asset_typo['id']}")).status_code == 204

    holding = next(r for r in (await client.get("/api/v1/investments")).json() if r["id"] == "inv_audit13_only")
    asset = next(r for r in (await client.get("/api/v1/assets")).json() if r["id"] == "ast_audit13_only")
    history = (await client.get("/api/v1/investments/inv_audit13_only/snapshots")).json()
    total, _trace = await compute_net_worth_in_base(db_session)

    assert holding["current_value"] == pytest.approx(10000.0), (
        f"the reader typed 120,000.00 as today's valuation of a holding stated at 10,000.00 and deleted "
        f"it again: the holding reads {holding['current_value']:,.2f} under an empty history "
        f"({len(history)} rows) and net worth is {total.amount if total else None} (10,000.00 painting + "
        f"10,000.00 holding = 20000.00 is right); the asset, given the same steps, reads "
        f"{asset['current_value']:,.2f}"
    )
    assert total is not None and total.amount == Decimal("20000.00")


async def test_a_new_figure_set_on_the_holding_and_removed_again_gives_the_earlier_one_back(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    long_ago = today_local() - timedelta(days=90)
    db_session.add(
        Investment(id="inv_audit13_patch", name="Bond fund", kind="fund", current_value=5000.0,
                   currency="EUR", is_active=True, last_valued=datetime.combine(long_ago, time(9, 0)))
    )
    await db_session.commit()

    changed = await client.patch("/api/v1/investments/inv_audit13_patch", json={"current_value": 50000.0})
    assert changed.status_code == 200, changed.text
    history = (await client.get("/api/v1/investments/inv_audit13_patch/snapshots")).json()
    assert sorted((r["snapshot_date"], r["value_eur"]) for r in history) == [
        (long_ago.isoformat(), 5000.0), (today_local().isoformat(), 50000.0)
    ], "the figure it replaced stands in the history, on the day it was true for"
    todays = next(r for r in history if r["snapshot_date"] == today_local().isoformat())
    gone = await client.delete(f"/api/v1/investments/inv_audit13_patch/snapshots/{todays['id']}")
    assert gone.status_code == 204, gone.text
    holding = next(r for r in (await client.get("/api/v1/investments")).json() if r["id"] == "inv_audit13_patch")
    assert holding["current_value"] == pytest.approx(5000.0)


async def test_a_history_older_than_the_figure_does_not_take_its_place_when_a_typo_is_deleted(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    stated = today_local() - timedelta(days=30)
    db_session.add(
        Investment(id="inv_audit13_old", name="Index fund", kind="fund", current_value=8000.0,
                   currency="EUR", is_active=True, last_valued=datetime.combine(stated, time(9, 0)))
    )
    await db_session.commit()
    # An older valuation is history: it leaves the figure, and no copy of the figure is written.
    older = await client.post("/api/v1/investments/inv_audit13_old/snapshots",
                              json={"snapshot_date": (stated - timedelta(days=60)).isoformat(), "value": 6000.0})
    assert older.status_code == 201, older.text
    assert len((await client.get("/api/v1/investments/inv_audit13_old/snapshots")).json()) == 1

    typo = (await client.post("/api/v1/investments/inv_audit13_old/snapshots",
                              json={"snapshot_date": today_local().isoformat(), "value": 80000.0})).json()
    assert (await client.delete(f"/api/v1/investments/inv_audit13_old/snapshots/{typo['id']}")).status_code == 204

    holding = next(r for r in (await client.get("/api/v1/investments")).json() if r["id"] == "inv_audit13_old")
    assert holding["current_value"] == pytest.approx(8000.0), "the figure, not the older history row"
