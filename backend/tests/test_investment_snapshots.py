"""Recording what a holding is worth, by hand, on a date (#161).

WITH PRICE SYNCING GONE (#557) this is not a fallback for holdings without a ticker — it is the
investments feature. The table existed and the only writer was the UPO importer, so a holding
without a pension CSV had no history at all: changing its value meant overwriting `current_value`
and losing what it was before.

The load-bearing assertion is the THIRD one. Storing a row and promoting the newest are the easy
halves; refusing to promote an OLDER observation is the half that decides whether the headline
figure can be walked backwards by someone catching up on entries they forgot.
"""
from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.investment import Investment
from app.models.investment_snapshot import InvestmentSnapshot


async def _holding(db: AsyncSession, *, value: float = 1000.0) -> str:
    inv = Investment(
        id="inv_snaptest",
        name="World ETF",
        kind="etf",
        current_value=value,
        currency="EUR",
        is_active=True,
    )
    db.add(inv)
    await db.flush()
    return inv.id


@pytest.mark.asyncio
async def test_stores_a_dated_snapshot(client: AsyncClient, db_session: AsyncSession) -> None:
    """The row lands with its date, its amount and a source that says who typed it."""
    investment_id = await _holding(db_session)

    resp = await client.post(
        f"/api/v1/investments/{investment_id}/snapshots",
        json={"snapshot_date": "2026-06-19", "value_eur": 12500.0},
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["snapshot_date"] == "2026-06-19"
    assert body["value_eur"] == pytest.approx(12500.0)
    assert body["source"] == "manual"

    history = (await client.get(f"/api/v1/investments/{investment_id}/snapshots")).json()
    assert [row["snapshot_date"] for row in history] == ["2026-06-19"]


@pytest.mark.asyncio
async def test_the_newest_observation_becomes_the_holding_value(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A newer date promotes to `current_value` and stamps `last_valued`."""
    investment_id = await _holding(db_session, value=1000.0)

    await client.post(
        f"/api/v1/investments/{investment_id}/snapshots",
        json={"snapshot_date": "2026-06-19", "value_eur": 12500.0},
    )

    listed = (await client.get("/api/v1/investments")).json()
    holding = next(row for row in listed if row["id"] == investment_id)
    assert holding["current_value"] == pytest.approx(12500.0)
    assert holding["last_valued"] is not None


@pytest.mark.asyncio
async def test_an_older_observation_does_not_walk_the_value_backwards(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Catching up on an entry you forgot must not make March today's answer.

    Promotion is decided by DATE and not by arrival order, so this posts the older figure LAST —
    the order in which a real person remembers. A rule that promoted whatever arrived most
    recently passes both tests above and fails only here.
    """
    investment_id = await _holding(db_session)

    await client.post(
        f"/api/v1/investments/{investment_id}/snapshots",
        json={"snapshot_date": "2026-06-19", "value_eur": 12500.0},
    )
    await client.post(
        f"/api/v1/investments/{investment_id}/snapshots",
        json={"snapshot_date": "2026-03-01", "value_eur": 9000.0},
    )

    listed = (await client.get("/api/v1/investments")).json()
    holding = next(row for row in listed if row["id"] == investment_id)
    assert holding["current_value"] == pytest.approx(12500.0)

    history = (await client.get(f"/api/v1/investments/{investment_id}/snapshots")).json()
    assert [row["snapshot_date"] for row in history] == ["2026-06-19", "2026-03-01"]


@pytest.mark.asyncio
async def test_correcting_a_days_figure_replaces_it(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """One observation per date — a correction overwrites rather than stacking a second row."""
    investment_id = await _holding(db_session)

    await client.post(
        f"/api/v1/investments/{investment_id}/snapshots",
        json={"snapshot_date": "2026-06-19", "value_eur": 12500.0},
    )
    await client.post(
        f"/api/v1/investments/{investment_id}/snapshots",
        json={"snapshot_date": "2026-06-19", "value_eur": 12750.0},
    )

    rows = (
        await db_session.execute(
            select(InvestmentSnapshot).where(
                InvestmentSnapshot.investment_id == investment_id
            )
        )
    ).scalars().all()
    assert len(rows) == 1
    assert rows[0].value_eur == pytest.approx(12750.0)

    listed = (await client.get("/api/v1/investments")).json()
    holding = next(row for row in listed if row["id"] == investment_id)
    assert holding["current_value"] == pytest.approx(12750.0)


@pytest.mark.asyncio
async def test_a_holding_that_does_not_exist_is_a_404(client: AsyncClient) -> None:
    """Not a 500, and not a snapshot orphaned against nothing."""
    resp = await client.post(
        "/api/v1/investments/inv_nope/snapshots",
        json={"snapshot_date": "2026-06-19", "value_eur": 1.0},
    )
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_a_negative_valuation_is_refused(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """`ge=0` on the schema, so a sign slip is a 422 rather than a holding worth minus."""
    investment_id = await _holding(db_session)

    resp = await client.post(
        f"/api/v1/investments/{investment_id}/snapshots",
        json={"snapshot_date": "2026-06-19", "value_eur": -5.0},
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_an_old_upo_file_after_a_newer_hand_valuation_does_not_walk_the_value_back(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The UPO import promotes by DATE too (#1035), the rule the hand route already carried.

    It used to take the newest row of the FILE unconditionally, so an old pension export imported
    after a newer typed valuation set the holding — and the net worth — back to the file's year.
    The rows still land as history; the figure does not move.
    """
    investment_id = await _holding(db_session)
    await client.post(
        f"/api/v1/investments/{investment_id}/snapshots",
        json={"snapshot_date": "2026-06-19", "value_eur": 12500.0},
    )

    csv_data = (
        "datum,opgebouwd_kapitaal,verwachte_uitkering_per_maand\n"
        "2024-01-01,9000.00,600.00\n"
        "2025-01-01,9800.00,640.00\n"
    )
    resp = await client.post(
        f"/api/v1/investments/{investment_id}/upo-import",
        files={"file": ("upo.csv", csv_data.encode(), "text/csv")},
    )
    assert resp.status_code == 201
    assert len(resp.json()) == 2, "the file's rows are stored as history either way"

    listed = (await client.get("/api/v1/investments")).json()
    holding = next(row for row in listed if row["id"] == investment_id)
    assert holding["current_value"] == pytest.approx(12500.0), "June's typed figure is newer than the file"
    assert holding["upo_year"] is None, "an old file does not stamp its year on the holding"
    assert holding["expected_monthly_payout"] is None


@pytest.mark.asyncio
async def test_a_newer_upo_file_still_promotes(client: AsyncClient, db_session: AsyncSession) -> None:
    """The positive half of the same rule: a file newer than the record moves the figure."""
    investment_id = await _holding(db_session)
    await client.post(
        f"/api/v1/investments/{investment_id}/snapshots",
        json={"snapshot_date": "2024-06-19", "value_eur": 8000.0},
    )
    csv_data = "datum,opgebouwd_kapitaal\n2025-01-01,9800.00\n"
    resp = await client.post(
        f"/api/v1/investments/{investment_id}/upo-import",
        files={"file": ("upo.csv", csv_data.encode(), "text/csv")},
    )
    assert resp.status_code == 201
    listed = (await client.get("/api/v1/investments")).json()
    holding = next(row for row in listed if row["id"] == investment_id)
    assert holding["current_value"] == pytest.approx(9800.0)


@pytest.mark.asyncio
async def test_a_backdated_valuation_does_not_replace_a_figure_stated_today(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#1341. A value set at creation or by a PATCH has no snapshot row, so the first valuation
    typed in afterwards was "the newest on record" whatever its date — a figure from last year
    replaced today's, and net worth moved on history. The holding's own figure carries a date too:
    `last_valued`."""
    from datetime import timedelta

    from app.core.timezone import now_local

    stated = now_local().replace(tzinfo=None)
    inv = Investment(id="inv_1341", name="Fund", kind="etf", current_value=1000.0, currency="EUR",
                     is_active=True, last_valued=stated)
    db_session.add(inv)
    await db_session.flush()

    last_year = (stated.date() - timedelta(days=365)).isoformat()
    resp = await client.post("/api/v1/investments/inv_1341/snapshots", json={"snapshot_date": last_year, "value_eur": 800.0})
    assert resp.status_code == 201, resp.text

    holding = next(row for row in (await client.get("/api/v1/investments")).json() if row["id"] == "inv_1341")
    assert holding["current_value"] == pytest.approx(1000.0)
    assert holding["last_valued"].startswith(stated.date().isoformat())

    today = stated.date().isoformat()
    await client.post("/api/v1/investments/inv_1341/snapshots", json={"snapshot_date": today, "value_eur": 1100.0})
    holding = next(row for row in (await client.get("/api/v1/investments")).json() if row["id"] == "inv_1341")
    assert holding["current_value"] == pytest.approx(1100.0)


@pytest.mark.asyncio
async def test_a_promoted_valuation_is_stamped_with_its_own_date(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """`last_valued` says the day the figure is true for — the valuation's date, not the day it was typed."""
    investment_id = await _holding(db_session)
    await client.post(
        f"/api/v1/investments/{investment_id}/snapshots",
        json={"snapshot_date": "2026-06-19", "value_eur": 12500.0},
    )
    holding = next(row for row in (await client.get("/api/v1/investments")).json() if row["id"] == investment_id)
    assert holding["last_valued"].startswith("2026-06-19")
