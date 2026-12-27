"""Where the planner made a zero, or an empty period, out of a figure nobody measured (#744,
block 2, and #1538).

  * `_money_cell` wrote `float(None or 0.0)` — and None does arrive: a bucket that
    `_add_to_bucket` poisoned because one of its charges had no rate is None by design. The cell
    then printed 0.00 for a subset under the whole's label. It stays None now, which is what
    `_metric_totals` reads as a hole.
  * `_orderable` sorted a None as a zero, in the middle of the list, while its docstring promised
    an unmeasurable figure last.
  * On an instance with no account at all (#1538) the net-worth series added its live point, a
    EUR 0.00 nobody measured, and every block that drew nothing said the period held no payments
    when there was nothing connected to ask.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money, Unrounded
from app.core.timezone import today_local
from app.models.account import Account
from app.services.report_planner import (
    _UNROUNDED,
    _dataset_net_worth_history,
    _metric_totals,
    _money_cell,
    _orderable,
    build_report_render_payload,
)
from app.services.report_templates import validate_template_config


def test_a_figure_the_caller_could_not_measure_stays_absent_in_the_cell() -> None:
    row: dict[str, object] = {"category": "Groceries"}
    _money_cell(row, "expense", None)
    assert row["expense"] is None
    assert _UNROUNDED not in row, "no shadow for a figure that was never measured"


def test_a_measured_figure_is_rounded_and_shadowed() -> None:
    row: dict[str, object] = {"category": "Groceries"}
    _money_cell(row, "expense", Unrounded(Decimal("12.345"), "EUR"))
    assert row["expense"] == 12.35
    assert row[_UNROUNDED] == {"expense": Unrounded(Decimal("12.345"), "EUR")}


def test_the_totals_read_the_absent_cell_as_a_hole() -> None:
    """The premise of keeping None: a population with a hole has no total (the rule
    `_metric_totals` already held for a non-number), so the page prints no remainder."""
    whole: dict[str, object] = {"category": "Rent"}
    _money_cell(whole, "expense", Money(Decimal("900.00"), "EUR"))
    hole: dict[str, object] = {"category": "Travel"}
    _money_cell(hole, "expense", None)
    assert _metric_totals([whole], ["expense"]) == {"expense": Money(Decimal("900.00"), "EUR")}
    assert _metric_totals([whole, hole], ["expense"]) == {}


def test_an_unmeasurable_figure_sorts_last_whether_it_is_none_or_nan() -> None:
    rows = [{"v": 5.0}, {"v": None}, {"v": float("nan")}, {"v": 12.0}, {"v": 0.0}]
    ordered = sorted(rows, key=lambda r: _orderable(r["v"]), reverse=True)
    assert [r["v"] for r in ordered[:3]] == [12.0, 5.0, 0.0]
    assert ordered[3]["v"] is None or ordered[3]["v"] != ordered[3]["v"]
    assert ordered[4]["v"] is None or ordered[4]["v"] != ordered[4]["v"]


def _linked_account() -> Account:
    return Account(
        id="acc_absent_linked", iban="NL00ABSE0000000001", name="Main", balance=0.0,
        currency="EUR", is_active=True, is_manual=False,
    )


def _table(widget_id: str, key: str, dimension: str, metric: str) -> dict[str, Any]:
    return {
        "id": widget_id,
        "type": "table",
        "style": {"title": widget_id},
        "datasource": {"key": key, "dimensions": [dimension], "metrics": [metric]},
    }


async def test_no_account_is_no_net_worth_series_even_with_a_nightly_snapshot(db_session: AsyncSession) -> None:
    """The live point printed a EUR 0.00 of net worth nobody measured (#1538), and a snapshot is no
    better: the nightly job stores one whether or not an account exists. With no account there is
    no series; one account, and the point is back."""
    from app.models.net_worth_snapshot import NetWorthSnapshot

    today = today_local()
    db_session.add(NetWorthSnapshot(snapshot_date=today.replace(day=1), total_balance=0.0))
    await db_session.commit()

    async def months() -> list[str]:
        rows = await _dataset_net_worth_history(
            db=db_session, from_date=today.replace(day=1), to_date=today,
            dimensions=["month"], metrics=["net_worth"],
        )
        return [row["month"] for row in rows]

    assert await months() == []
    db_session.add(_linked_account())
    await db_session.commit()
    assert await months() == [today.strftime("%Y-%m")]


async def test_without_an_account_every_empty_block_says_none_is_linked(
    db_session: AsyncSession,
) -> None:
    """The spend scope restricts no account and the net-worth series reads none, so on an instance
    with nothing connected their empty blocks said the period held no payments (#1538), and sent
    the reader to change a window that could not hold any. With an account, an empty period is an
    answer again."""
    today = today_local()
    config = validate_template_config({
        "layout": [
            {"widgetId": "merchants", "x": 0, "y": 0, "w": 6, "h": 4},
            {"widgetId": "worth", "x": 6, "y": 0, "w": 6, "h": 4},
        ],
        "widgets": [
            _table("merchants", "top_merchants", "merchant", "amount"),
            _table("worth", "net_worth_history", "month", "net_worth"),
        ],
    })

    async def reasons() -> dict[str, str | None]:
        output = await build_report_render_payload(
            db=db_session, config_json=config, from_date=today.replace(day=1), to_date=today,
            runtime_filters={},
        )
        return {w["widget_id"]: w["empty_reason"] for w in output["resolved_widgets"]}

    assert await reasons() == {"merchants": "source_unavailable", "worth": "source_unavailable"}
    db_session.add(_linked_account())
    await db_session.commit()
    assert (await reasons())["merchants"] == "no_rows"
