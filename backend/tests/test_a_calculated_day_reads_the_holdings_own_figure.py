"""Audit 13 (finance), #2826 APP-5: a calculated day reads an investment's own figure (#1559, #1565).

THE CASE. A holding is created on 1 March with 10,000 (the create route stamps `last_valued` with
that moment and writes no dated row). The reader then types in what it was worth on 1 February,
9,000, for the chart. `add_snapshot` keeps the holding's figure: a valuation older than the day the
figure is true for is history, not today (#1341, `_promote`). So on 10 March the last value Balance
knows is the 10,000 of 1 March: the live figure says so, and nothing changed since.

`net_worth_history` read a holding's own figure only while it had NO dated row (#1559), so once
the February row existed, every calculated day from 1 March on read 9,000. Since #2884 (RPT-6) the
own figure is a dated value on its `last_valued` day whenever no reading stands on that day or
later. These tests pin the row through both readers, the one-day read and the series the chart
draws, and through the routes the reader types with.
"""
from __future__ import annotations

from datetime import date, datetime

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import net_worth, net_worth_history

pytestmark = pytest.mark.asyncio

CREATED = datetime(2026, 3, 1, 9, 0)
TODAY = date(2026, 11, 15)


def _figure(day: net_worth_history.NetWorthDay) -> float | None:
    return None if day.figure is None else float(day.figure.amount)


async def _holding_with_older_history(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setattr("app.api.v1.endpoints.investments.now_local", lambda: CREATED)
    made = await client.post(
        "/api/v1/investments",
        json={"name": "Fund", "kind": "fund", "current_value": 10_000.0, "currency": "EUR"},
    )
    assert made.status_code == 201, made.text
    holding_id = made.json()["id"]
    older = await client.post(
        f"/api/v1/investments/{holding_id}/snapshots",
        json={"snapshot_date": "2026-02-01", "value": 9_000.0},
    )
    assert older.status_code == 201, older.text
    return holding_id


async def test_a_calculated_day_after_the_holdings_own_figure_reads_that_figure(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _holding_with_older_history(client, monkeypatch)

    # The route kept the holding's figure: 10,000, true for 1 March (#1341).
    (listed,) = (await client.get("/api/v1/investments")).json()
    assert listed["current_value"] == 10_000.0
    live, _trace = await net_worth.compute_net_worth_traced(db_session)
    assert live == 10_000.0

    # No stored snapshot: 10 March is calculated. Nothing changed between 1 and 10 March.
    day = await net_worth_history.net_worth_on(db_session, date(2026, 3, 10))
    assert day.computed is True
    assert _figure(day) == 10_000.0, "10 March reads the 1 February row, not 1 March's figure"


async def test_the_series_reads_the_older_row_before_the_figure_and_the_figure_after(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The chart's series, one read of the rows: February is the typed history, March the figure."""
    await _holding_with_older_history(client, monkeypatch)

    series = await net_worth_history.net_worth_series(
        db_session, from_date=date(2026, 2, 1), to_date=date(2026, 3, 31), today=TODAY
    )
    by_day = {day.day: _figure(day) for day in series if day.computed}
    february = [figure for day, figure in by_day.items() if day.month == 2]
    march = [figure for day, figure in by_day.items() if day.month == 3 and day.day >= 1]
    assert february and set(february) == {9_000.0}, by_day
    assert march and set(march) == {10_000.0}, by_day
    # The one-day read and the series answer the same day alike.
    end_of_march = await net_worth_history.net_worth_on(db_session, date(2026, 3, 31))
    assert _figure(end_of_march) == by_day.get(date(2026, 3, 31), 10_000.0)


async def test_a_reading_on_a_later_day_is_newer_than_the_figure(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The control: a reading typed for a day after the figure's is the newer value from that day."""
    holding_id = await _holding_with_older_history(client, monkeypatch)
    newer = await client.post(
        f"/api/v1/investments/{holding_id}/snapshots",
        json={"snapshot_date": "2026-03-20", "value": 11_000.0},
    )
    assert newer.status_code == 201, newer.text

    assert _figure(await net_worth_history.net_worth_on(db_session, date(2026, 3, 10))) == 10_000.0
    assert _figure(await net_worth_history.net_worth_on(db_session, date(2026, 3, 25))) == 11_000.0
    assert _figure(await net_worth_history.net_worth_on(db_session, date(2026, 2, 15))) == 9_000.0
