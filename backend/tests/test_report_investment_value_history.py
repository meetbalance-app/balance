"""The investment value history is a level per holding, never a sum of readings (#1610).

The planner summed every reading dated inside a bucket. On the issue's own case (an ETF at 10,000
that was never re-valued, a fund read at 5,000 and then at 5,200) the allocation by kind was one
wedge, the fund at 10,200, and the ETF was missing although the dashboard counts it. Every test
below fails on that planner.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.exchange_rate import ExchangeRate, ExchangeRateHistory
from app.models.investment import Investment
from app.models.investment_snapshot import InvestmentSnapshot
from app.services.report_planner import _dataset_for_widget, _earliest_datum

pytestmark = pytest.mark.asyncio

_AUGUST = (date(2025, 8, 1), date(2025, 8, 31))
_AUGUST_SEPTEMBER = (date(2025, 8, 1), date(2025, 9, 30))


@pytest.fixture(autouse=True)
def _today(monkeypatch: pytest.MonkeyPatch) -> None:
    """A bucket never ends after today, so the real clock would decide what these tests measure.
    Pinned after every window below, on whatever day the suite runs."""
    monkeypatch.setattr("app.core.timezone.today_local", lambda: date(2025, 10, 15))


def _holding(
    investment_id: str,
    name: str,
    kind: str,
    value: float,
    *,
    currency: str = "EUR",
    is_active: bool = True,
    last_valued: datetime | None = None,
) -> Investment:
    return Investment(
        id=investment_id,
        name=name,
        kind=kind,
        current_value=value,
        currency=currency,
        is_active=is_active,
        last_valued=last_valued,
    )


def _reading(snapshot_id: str, investment_id: str, day: date, value: float) -> InvestmentSnapshot:
    return InvestmentSnapshot(
        id=snapshot_id, investment_id=investment_id, snapshot_date=day, value_eur=value
    )


async def _seed_the_issue(db: AsyncSession) -> None:
    """An ETF at 10,000 with no reading at all; a fund read twice in August."""
    db.add_all(
        [
            _holding("inv_etf", "World ETF", "etf", 10_000.0),
            _holding("inv_fund", "Bond fund", "fund", 5_200.0),
            _reading("snap_aug_1", "inv_fund", date(2025, 8, 1), 5_000.0),
            _reading("snap_aug_20", "inv_fund", date(2025, 8, 20), 5_200.0),
        ]
    )
    await db.commit()


async def _rows(
    db: AsyncSession,
    window: tuple[date, date],
    dimensions: list[str],
    metrics: list[str] | None = None,
    filters: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    return await _dataset_for_widget(
        db=db,
        datasource_key="investment_value_history",
        from_date=window[0],
        to_date=window[1],
        dimensions=dimensions,
        metrics=metrics or ["value_eur"],
        merged_filters=filters or {},
    )


async def test_two_readings_in_one_month_count_once(db_session: AsyncSession) -> None:
    """August holds both of the fund's readings and takes the later one; September has none and
    carries it forward. The ETF counts in both. The sum drew August at 10,200 and no September."""
    await _seed_the_issue(db_session)

    rows = await _rows(db_session, _AUGUST_SEPTEMBER, ["month"], ["value_eur", "position_count"])

    assert [row["month"] for row in rows] == ["2025-08", "2025-09"]
    assert [row["value_eur"] for row in rows] == pytest.approx([15_200.0, 15_200.0])
    assert [row["position_count"] for row in rows] == [2, 2]


async def test_the_allocation_is_each_holding_at_the_window_end(db_session: AsyncSession) -> None:
    """The issue's measurement, by kind: the fund at its last reading, the ETF at its figure."""
    await _seed_the_issue(db_session)

    rows = await _rows(db_session, _AUGUST_SEPTEMBER, ["investment_kind"])

    assert {row["investment_kind"]: row["value_eur"] for row in rows} == pytest.approx(
        {"etf": 10_000.0, "fund": 5_200.0}
    )


async def test_the_date_axis_draws_the_edges_and_every_change(db_session: AsyncSession) -> None:
    """A day on the axis is an edge of the window or a day that carries a value, and on each of
    them every holding stands at its latest value. The sum drew the fund's two readings alone."""
    await _seed_the_issue(db_session)

    rows = await _rows(db_session, _AUGUST, ["date"])

    assert [row["date"] for row in rows] == ["2025-08-01", "2025-08-20", "2025-08-31"]
    assert [row["value_eur"] for row in rows] == pytest.approx([15_000.0, 15_200.0, 15_200.0])


async def test_the_holding_figure_counts_from_the_day_it_is_true_for(
    db_session: AsyncSession,
) -> None:
    """A value typed over the holding after its last reading is the latest word from its own day
    (`last_valued`, #1341): the figure the dashboard shows. A reading from before the window
    carries into it. The sum drew nothing, because nothing was read inside the window."""
    typed_over = datetime(2025, 9, 10, 12, 0)
    db_session.add_all(
        [
            _holding("inv_fund", "Bond fund", "fund", 4_500.0, last_valued=typed_over),
            _reading("snap_jul", "inv_fund", date(2025, 7, 1), 4_000.0),
        ]
    )
    await db_session.commit()

    rows = await _rows(db_session, _AUGUST_SEPTEMBER, ["month"])

    assert [row["month"] for row in rows] == ["2025-08", "2025-09"]
    assert [row["value_eur"] for row in rows] == pytest.approx([4_000.0, 4_500.0])


async def test_each_holding_is_converted_from_its_own_currency(db_session: AsyncSession) -> None:
    """A reading is promoted into `current_value`, which is in the holding's currency, so the
    reading is read in it too (ADR-0038) and converted on its own. A currency without a rate
    withholds its row rather than counting 1:1. The sum printed both as euros."""
    db_session.add_all(
        [
            # An ECB quote (#1849): the exact conversion withholds a rate typed in euros per unit.
            ExchangeRate(currency="USD", rate=0.8, quote="1.25", source="ecb"),  # 1 USD = 0.80 EUR
            _holding("inv_usd", "US fund", "fund", 1_000.0, currency="USD"),
            _holding("inv_gbp", "UK fund", "fund", 800.0, currency="GBP"),
            _reading("snap_usd", "inv_usd", date(2025, 8, 5), 900.0),
            _reading("snap_gbp", "inv_gbp", date(2025, 8, 5), 700.0),
        ]
    )
    await db_session.commit()

    rows = await _rows(db_session, _AUGUST, ["investment"])

    by_name = {row["investment"]: row["value_eur"] for row in rows}
    assert by_name["US fund"] == pytest.approx(720.0)
    assert by_name["UK fund"] is None


async def test_each_period_is_converted_at_the_rate_of_its_own_day(db_session: AsyncSession) -> None:
    """#1979: a period's value stands at the rate of the day it ends on, the last publication on or
    before it, as net worth on that day is (`net_worth_history.quotes_as_of`, #1688). Every month
    was converted at today's rate: 1,000 dollars read 909.09 euros in August and in September."""
    db_session.add_all(
        [
            ExchangeRate(currency="USD", rate=1 / 1.1, quote="1.10", source="ecb"),
            ExchangeRateHistory(currency="USD", day=date(2025, 7, 31), rate=0.8, quote="1.25", source="ecb"),
            ExchangeRateHistory(currency="USD", day=date(2025, 9, 1), rate=1.0, quote="1.00", source="ecb"),
            _holding("inv_usd", "US fund", "fund", 1_000.0, currency="USD"),
            _reading("snap_usd", "inv_usd", date(2025, 7, 1), 1_000.0),
        ]
    )
    await db_session.commit()

    rows = await _rows(db_session, _AUGUST_SEPTEMBER, ["month"])

    assert [row["month"] for row in rows] == ["2025-08", "2025-09"]
    assert [row["value_eur"] for row in rows] == pytest.approx([800.0, 1_000.0])


async def test_no_period_runs_past_today(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A window that reaches past today ends today: October has not begun, and a reading dated
    after today is not September's value yet. The sum drew that reading as September."""
    monkeypatch.setattr("app.core.timezone.today_local", lambda: date(2025, 9, 15))
    await _seed_the_issue(db_session)
    db_session.add(_reading("snap_sep_20", "inv_fund", date(2025, 9, 20), 5_400.0))
    await db_session.commit()

    rows = await _rows(db_session, (date(2025, 8, 1), date(2025, 12, 31)), ["month"])

    assert [row["month"] for row in rows] == ["2025-08", "2025-09"]
    assert [row["value_eur"] for row in rows] == pytest.approx([15_200.0, 15_200.0])


async def test_a_switched_off_holding_counts_only_when_asked(db_session: AsyncSession) -> None:
    """`include_inactive` still decides, now over the holdings rather than over their readings."""
    db_session.add_all(
        [
            _holding("inv_on", "World ETF", "etf", 1_000.0),
            _holding("inv_off", "Old pension", "pension", 3_000.0, is_active=False),
        ]
    )
    await db_session.commit()

    default = await _rows(db_session, _AUGUST, ["investment"])
    asked = await _rows(db_session, _AUGUST, ["investment"], filters={"include_inactive": True})

    assert [row["investment"] for row in default] == ["World ETF"]
    assert [row["investment"] for row in asked] == ["Old pension", "World ETF"]


async def test_the_stamp_names_the_first_dated_value(db_session: AsyncSession) -> None:
    """The block's `data_from` stamp says where the data begins, and a holding's own figure is a
    datum from its `last_valued` day (#1341), as the series counts it. Before that day every
    holding is drawn at its current value. The stamp read the readings alone, so a figure stated
    before the first reading put it later than the data."""
    db_session.add_all(
        [
            _holding(
                "inv_etf", "World ETF", "etf", 10_000.0, last_valued=datetime(2025, 6, 10, 9, 0)
            ),
            _holding("inv_fund", "Bond fund", "fund", 5_200.0),
            _reading("snap_aug_1", "inv_fund", date(2025, 8, 1), 5_000.0),
        ]
    )
    await db_session.commit()

    earliest = await _earliest_datum(
        db=db_session, datasource_key="investment_value_history", scoped=None, cache={}
    )

    assert earliest == date(2025, 6, 10)
