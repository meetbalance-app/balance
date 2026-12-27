"""The Insights page's month, measured through its endpoint on a seeded ledger (the designer's brief
of 25 September 2026).

The clock stands at noon on 15 September 2026, so September is the running month and counts to that
day; the tests of the same days (#1568) stand it on the 10th, with rows before and after that day.
Every figure the page shows is asserted as the server works it out: the page only formats and
positions.
"""
from __future__ import annotations

import itertools
from datetime import date, datetime
from typing import Any

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.manual_asset import ManualAsset, ManualAssetValuation
from app.models.net_worth_snapshot import NetWorthSnapshot
from app.models.transaction import Transaction
from app.services.insights import month_shift
from tests.conftest import BaseCurrency

pytestmark = pytest.mark.asyncio

NOW = "2026-09-15 12:00:00"
URL = "/api/v1/insights/month"
_ids = itertools.count()


@pytest.fixture(autouse=True)
def _on_both_bases(base_currency: BaseCurrency) -> None:
    """Every test here runs with EUR and with USD as the base, its rows in that base (#1849)."""
    global _BASE
    _BASE = base_currency.code


_BASE = "EUR"


async def _ledger(db: AsyncSession, *rows: Transaction) -> None:
    db.add(Account(id="acc_ins", iban="NL00INSI0000000001", name="Current", balance=1500.0,
                   currency=_BASE, is_active=True, is_manual=False))
    await db.flush()
    db.add_all(rows)
    await db.commit()


def _row(month: str, amount: float, category_id: str | None, *, day: int = 10,
         account_id: str = "acc_ins", **extra: Any) -> Transaction:
    """One booking on ``day`` of ``month``; ``extra`` sets any other column."""
    return Transaction(
        id=f"txn_ins_{next(_ids)}", account_id=account_id,
        booking_date=date(int(month[:4]), int(month[5:7]), day), amount=amount, currency=_BASE,
        category_id=category_id, **extra,
    )


def _spend(category_id: str, last: str, values: list[float]) -> list[Transaction]:
    """One payment a month of each value, the months running up to ``last``; 0 is no payment. On
    the 1st, so the ledger reaches its first month from the start: a month begun later is observed
    by no comparison (#1568)."""
    first = month_shift(last, 1 - len(values))
    return [_row(month_shift(first, k), -value, category_id, day=1) for k, value in enumerate(values) if value]


async def _month(client: AsyncClient, m: str | None = None) -> dict[str, Any]:
    resp = await client.get(URL, params={"m": m} if m else {})
    assert resp.status_code == 200, resp.text
    return resp.json()


@time_machine.travel(NOW, tick=False)
async def test_twelve_months_give_the_normal_the_band_and_three_findings(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """01 is the largest euro difference above normal, 02 below, 03 a streak of another category."""
    await _ledger(
        db_session,
        # The thirteenth month back (999) is outside the normal; the twelve before September run
        # 100, 110 … 210, so the normal is 155 and the band (4th to 9th sorted) 130 to 180.
        *_spend("cat_groceries", "2026-09", [999.0, *(100.0 + 10 * i for i in range(12)), 400.0]),
        *_spend("cat_dining", "2026-09", [0.0, *[200.0] * 12, 50.0]),
        # Above 106 % of each month's own normal from June: a streak of four.
        *_spend("cat_transport", "2026-09", [*[100.0] * 10, *[150.0] * 4]),
    )
    data = await _month(client)
    assert (data["month"], data["months"][0], len(data["months"])) == ("2026-09", "2025-08", 14)
    assert data["history"] == "full"
    groceries = next(c for c in data["categories"] if c["id"] == "cat_groceries")
    assert groceries["value"] == pytest.approx(400.0)
    assert groceries["normal"] == pytest.approx(155.0)
    assert groceries["band"] == pytest.approx([130.0, 180.0])
    assert len(groceries["values"]) == len(data["months"])
    first, second, third = data["findings"]
    assert (first["number"], first["kind"], first["category_id"]) == (1, "category_above_normal", "cat_groceries")
    assert first["difference"] == pytest.approx(245.0)
    assert first["pct"] == pytest.approx(245.0 / 155.0 * 100)
    assert len(first["spark"]) == 12 and first["spark"][-1] == pytest.approx(400.0)
    assert (second["number"], second["kind"], second["category_id"]) == (2, "category_below_normal", "cat_dining")
    assert second["difference"] == pytest.approx(-150.0)
    assert (third["number"], third["kind"], third["category_id"]) == (3, "category_streak", "cat_transport")
    assert (third["months"], third["mean"], third["normal_before"]) == (4, pytest.approx(150.0), pytest.approx(100.0))
    assert data["default_row"][0] == "cat_groceries"


@time_machine.travel(NOW, tick=False)
async def test_five_months_give_a_normal_over_what_is_there(client: AsyncClient, db_session: AsyncSession) -> None:
    """Fewer than twelve months: the normal and the band are taken over the five there are."""
    await _ledger(db_session, *_spend("cat_groceries", "2026-09", [100.0, 200.0, 300.0, 400.0, 500.0, 50.0]))
    data = await _month(client)
    assert data["history"] == "short"
    (groceries,) = data["categories"]
    assert groceries["normal"] == pytest.approx(300.0)
    assert groceries["band"] == pytest.approx([200.0, 400.0])
    # Nothing above normal and no income: only slot 2 speaks, and it keeps its number.
    assert [(f["number"], f["kind"]) for f in data["findings"]] == [(2, "category_below_normal")]


@time_machine.travel(NOW, tick=False)
async def test_a_streak_on_the_category_of_01_falls_back_to_the_share_kept(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The brief keeps 01's category out of 03; with no other streak, 03 is the share of income kept."""
    await _ledger(
        db_session,
        *_spend("cat_groceries", "2026-09", [*[100.0] * 9, *[300.0] * 4]),
        *_spend("cat_dining", "2026-09", [200.0] * 13),
        *(_row(month_shift("2026-09", -k), 3000.0, "cat_salary", day=1) for k in range(13)),
    )
    data = await _month(client)
    assert [(f["number"], f["kind"]) for f in data["findings"]] == [(1, "category_above_normal"), (3, "savings_rate")]
    kept = data["findings"][1]
    assert kept["category_id"] is None
    assert kept["pct"] == pytest.approx((3000.0 - 500.0) / 3000.0 * 100)
    assert kept["normal_pct"] == pytest.approx((3000.0 - 350.0) / 3000.0 * 100)
    assert kept["spark"][-1] == pytest.approx(2500.0)


@time_machine.travel(NOW, tick=False)
async def test_a_ledger_begun_mid_month_steps_from_its_third_whole_month_on(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """January from the 15th is not observed (#1568), so February to April are the three months
    before the floor, and May is the first month the stepper shows."""
    await _ledger(
        db_session,
        _row("2026-01", -50.0, "cat_groceries", day=15),
        *_spend("cat_groceries", "2026-09", [100.0] * 8),
    )
    early = await _month(client, "2026-01")
    assert (early["first_steppable"], early["month"], early["history"]) == ("2026-05", "2026-05", "short")


@pytest.mark.parametrize(("payments", "found"), [(8, True), (7, False)])
@time_machine.travel(NOW, tick=False)
async def test_eight_payments_abroad_within_21_days_are_a_trip(
    client: AsyncClient, db_session: AsyncSession, payments: int, found: bool
) -> None:
    await _ledger(
        db_session,
        *_spend("cat_groceries", "2026-09", [300.0] * 4),
        *(
            _row("2026-09", -40.0, "cat_travel", day=1 + 2 * k, counterparty_name="TRATTORIA | ROMA, Land: ITA")
            for k in range(payments)
        ),
    )
    data = await _month(client)
    first = data["findings"][0]
    assert first["category_id"] == "cat_travel"
    if not found:
        assert data["trip"] is None and first["trip"] is None
        return
    assert data["trip"] == {
        "country3": "ITA", "country2": "IT", "start": "2026-09-01", "end": "2026-09-15",
        "days": 15, "payments": 8, "category_ids": ["cat_travel"],
    }
    assert first["trip"] == data["trip"]


@time_machine.travel(NOW, tick=False)
async def test_the_chart_names_a_trip_in_any_marked_year_at_its_own_month(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Her §3.3 (#1662 v2): Italy in July 2025 is named while September 2026 is shown, because 2025
    is one of the three marked years; a trip in 2023 is not, because 2023 is not marked."""
    await _ledger(
        db_session,
        *_spend("cat_groceries", "2026-09", [300.0] * 40),
        *(
            _row(month, -40.0, "cat_travel", day=1 + 2 * k, counterparty_name="TRATTORIA | ROMA, Land: ITA")
            for month in ("2025-07", "2023-07") for k in range(8)
        ),
    )
    data = await _month(client)
    assert data["trip"] is None
    assert [(t["country3"], t["start"]) for t in data["chart_trips"]] == [("ITA", "2025-07-01")]


@time_machine.travel(NOW, tick=False)
async def test_the_grid_ranks_by_last_year_and_starts_a_row_at_its_first_spending(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Her drawing (#1662 v2 §3.5): the grid's rows largest-of-last-year first, and a category's
    months before its first spending left empty rather than read as nothing spent."""
    await _ledger(
        db_session,
        *_spend("cat_groceries", "2026-09", [100.0] * 24),
        *_spend("cat_dining", "2026-09", [500.0] * 12),  # 2025: 1500 against groceries' 1200
    )
    data = await _month(client)
    assert data["grid_order"][:2] == ["cat_dining", "cat_groceries"]
    since = {c["id"]: c["since"] for c in data["categories"]}
    assert since == {"cat_groceries": "2024-10", "cat_dining": "2025-10"}


@time_machine.travel(NOW, tick=False)
async def test_holiday_pay_is_named_by_the_words_on_the_payment(client: AsyncClient, db_session: AsyncSession) -> None:
    await _ledger(
        db_session,
        *(_row(month_shift("2026-09", -k), 3000.0, "cat_salary", day=1, description="Salaris") for k in range(12)),
        _row("2026-05", 2400.0, "cat_salary", day=22, description="Vakantiegeld 2026"),
        # An extra payment in December without the words is not guessed to be a year-end bonus.
        _row("2025-12", 1500.0, "cat_salary", day=20, description="Bonus"),
    )
    cashflow = {point["month"]: point for point in (await _month(client))["cashflow"]}
    assert list(cashflow) == [month_shift("2026-09", k) for k in range(-11, 1)]
    assert cashflow["2026-05"]["income"] == pytest.approx(5400.0)
    assert [m for m, point in cashflow.items() if point["income_extra"]] == ["2026-05"]
    assert cashflow["2026-05"]["income_extra"] == "holiday_pay"


@pytest.mark.parametrize(
    ("september", "tone"),
    [(1100.0, "expensive"), (1050.0, "ordinary"), (950.0, "frugal"), (5200.0, "shortfall")],
)
@time_machine.travel(NOW, tick=False)
async def test_the_first_sentence_follows_the_comparison(
    client: AsyncClient, db_session: AsyncSession, september: float, tone: str
) -> None:
    """More than 8 % over the base is expensive, more than 4 % under it frugal; a shortfall wins."""
    await _ledger(
        db_session,
        _row("2026-08", -1000.0, "cat_groceries"),
        _row("2026-09", -september, "cat_groceries"),
        _row("2026-08", 5000.0, "cat_salary", day=1),
        _row("2026-09", 5000.0, "cat_salary", day=1),
    )
    data = await _month(client)
    prev = data["compare"]["prev"]
    assert (prev["base_month"], prev["tone"]) == ("2026-08", tone)
    assert prev["d_spent"] == pytest.approx(september - 1000.0)
    # No September 2025 and no three months before: those bases do not exist, nor do the findings.
    assert data["compare"]["yoy"] is None and data["compare"]["norm"] is None
    assert (data["history"], data["findings"], data["slope"], data["has_previous_year"]) == ("none", [], None, False)


@pytest.mark.parametrize(("september", "same"), [(1010.0, True), (1020.0, False)])
@time_machine.travel(NOW, tick=False)
async def test_under_fifteen_euros_reads_as_the_same(
    client: AsyncClient, db_session: AsyncSession, september: float, same: bool
) -> None:
    await _ledger(
        db_session,
        _row("2026-08", -1000.0, "cat_groceries"),
        _row("2026-09", -september, "cat_groceries"),
        _row("2026-08", 5000.0, "cat_salary", day=1),
        _row("2026-09", 5000.0, "cat_salary", day=1),
    )
    prev = (await _month(client))["compare"]["prev"]
    assert (prev["same_spent"], prev["same_over"], prev["same_income"]) == (same, same, True)


@time_machine.travel(NOW, tick=False)
async def test_a_month_outside_the_ledger_is_clamped_to_it(client: AsyncClient, db_session: AsyncSession) -> None:
    """From the ledger's fourth month (the stepper's floor: three months before it) to the running
    one — her answer of 28 September 2026, §14."""
    await _ledger(db_session, *_spend("cat_groceries", "2026-09", [100.0] * 9))
    assert (await _month(client))["month"] == "2026-09"
    early = await _month(client, "2025-06")
    assert (early["month"], early["first_steppable"], early["months"][0]) == ("2026-04", "2026-04", "2026-01")
    assert early["history"] != "none"
    assert (await _month(client, "2027-01"))["month"] == "2026-09"
    assert (await client.get(URL, params={"m": "2026-13"})).status_code == 422


@pytest.mark.parametrize(
    ("first", "history"), [("2026-07", "none"), ("2026-04", "short"), ("2025-09", "full")]
)
@time_machine.travel(NOW, tick=False)
async def test_history_counts_the_months_before_the_shown_one(
    client: AsyncClient, db_session: AsyncSession, first: str, history: str
) -> None:
    """Under three months before the shown one there is nothing to compare with, so no findings —
    not even the share of income kept, which needs no normal."""
    months = [month_shift(first, k) for k in range(14) if month_shift(first, k) <= "2026-09"]
    await _ledger(
        db_session,
        *_spend("cat_groceries", "2026-09", [*[100.0] * (len(months) - 1), 200.0]),
        *(_row(m, 3000.0, "cat_salary", day=1) for m in months),
    )
    data = await _month(client)
    assert data["history"] == history
    assert bool(data["findings"]) is (history != "none")


@time_machine.travel(NOW, tick=False)
async def test_spent_is_what_the_expenses_kpi_counts(client: AsyncClient, db_session: AsyncSession) -> None:
    """The dashboard's cashflow scope: no hand-kept account, no transfer to an own account, no
    internal transfer, nothing left out of the totals; a refund is money in."""
    db_session.add_all([
        Account(id="acc_ins_cash", iban="MANUAL-INS-CASH", name="Cash", balance=0.0, currency=_BASE,
                is_active=True, is_manual=True),
        Account(id="acc_ins_save", iban="NL00INSI0000000002", name="Savings", balance=0.0, currency=_BASE,
                is_active=True, is_manual=False),
    ])
    await _ledger(
        db_session,
        _row("2026-09", -100.0, "cat_groceries"),
        _row("2026-09", 20.0, "cat_groceries", day=11),
        _row("2026-09", -30.0, "cat_groceries", day=12, excluded_from_reports=True),
        _row("2026-09", -40.0, "cat_groceries", day=12, account_id="acc_ins_cash"),
        _row("2026-09", -500.0, None, day=13, counterparty_iban="NL00INSI0000000002"),
        _row("2026-09", -70.0, None, day=13, is_internal_transfer=True),
        _row("2026-09", 3000.0, "cat_salary", day=1),
    )
    figures = (await _month(client))["figures"]
    summary = (await client.get("/api/v1/dashboard/summary")).json()
    assert figures["spent"] == pytest.approx(summary["total_expenses_month"])
    assert (figures["spent"], figures["income"], figures["over"]) == (
        pytest.approx(100.0), pytest.approx(3020.0), pytest.approx(2920.0),
    )


@time_machine.travel(NOW, tick=False)
async def test_where_the_money_goes_compares_the_same_months_a_year_apart(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(
        db_session,
        *_spend("cat_groceries", "2026-09", [100.0] * 21),
        *_spend("cat_dining", "2026-09", [*[100.0] * 12, *[300.0] * 9]),
    )
    data = await _month(client)
    slope = data["slope"]
    assert data["has_previous_year"] is True
    assert (slope["year"], slope["previous_year"], slope["through_month"]) == (2026, 2025, 9)
    shares = {share["category_id"]: (share["previous"], share["current"]) for share in slope["shares"]}
    assert shares == {
        "cat_dining": (pytest.approx(50.0), pytest.approx(75.0)),
        "cat_groceries": (pytest.approx(50.0), pytest.approx(25.0)),
    }


@time_machine.travel(NOW, tick=False)
async def test_net_worth_is_each_months_last_snapshot_and_live_now(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The history chart's rule, so the page and the chart end on the same figure."""
    db_session.add_all([
        NetWorthSnapshot(snapshot_date=date(2026, 7, 10), total_balance=1000.0),
        NetWorthSnapshot(snapshot_date=date(2026, 7, 31), total_balance=1200.0),
        NetWorthSnapshot(snapshot_date=date(2026, 8, 15), total_balance=900.0),
    ])
    await _ledger(db_session, _row("2026-09", -10.0, "cat_groceries"))
    data = await _month(client)
    chart = (await client.get("/api/v1/dashboard/net-worth-history")).json()
    points = {point["month"]: point["value"] for point in data["net_worth"]}
    assert list(points) == ["2026-07", "2026-08", "2026-09"]
    assert (points["2026-07"], points["2026-08"]) == (pytest.approx(1200.0), pytest.approx(900.0))
    assert points["2026-09"] == pytest.approx(chart[-1]["balance"])
    assert data["net_worth_high"]["value"] == pytest.approx(max(points.values()))
    # Younger than twelve months: the change runs from the first point, and says so.
    change = data["net_worth_change"]
    assert (change["since"], change["full"]) == ("2026-07", False)
    assert change["value"] == pytest.approx(points["2026-09"] - 1200.0)


@time_machine.travel(NOW, tick=False)
async def test_the_note_under_a_finding_says_a_whole_month(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#1568: in the running month a figure is weighed against the same days of earlier months,
    and the note under it says "usually X a month": X is the whole-month normal, not the part."""
    rows = []
    for month in ("2026-06", "2026-07", "2026-08"):
        rows += [_row(month, -10.0, "cat_groceries", day=1), _row(month, -100.0, "cat_groceries", day=20)]
    rows.append(_row("2026-09", -200.0, "cat_groceries", day=5))
    await _ledger(db_session, *rows)
    data = await _month(client)
    (first,) = [f for f in data["findings"] if f["number"] == 1]
    assert first["category_id"] == "cat_groceries"
    assert first["normal"] == pytest.approx(10.0), "the difference is taken to the 15th"
    assert first["normal_month"] == pytest.approx(110.0), "the note says a month"


@time_machine.travel(NOW, tick=False)
async def test_a_part_that_entered_between_the_two_points_is_not_a_change(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#1559: a house valued from August on is in September's figure and not in July's. The
    difference is its arrival, not a year of saving, so the page states no change."""
    db_session.add_all([
        NetWorthSnapshot(snapshot_date=date(2026, 7, 10), total_balance=1000.0),
        NetWorthSnapshot(snapshot_date=date(2026, 7, 31), total_balance=1200.0),
        NetWorthSnapshot(snapshot_date=date(2026, 8, 15), total_balance=900.0),
        ManualAsset(id="house", name="House", kind="property", current_value=200_000.0,
                    currency=_BASE, is_active=True, created_at=datetime(2026, 9, 1, 12)),
    ])
    await db_session.flush()
    db_session.add(ManualAssetValuation(id="house_v1", asset_id="house", as_of=date(2026, 8, 5),
                                        value=200_000.0, source="manual",
                                        created_at=datetime(2026, 9, 1, 12)))
    await _ledger(db_session, _row("2026-09", -10.0, "cat_groceries"))
    data = await _month(client)
    assert data["net_worth_change"] is None
    assert data["net_worth"], "the series itself is still drawn"


@time_machine.travel(NOW, tick=False)
async def test_the_page_gets_each_months_normal_what_it_kept_and_the_widest(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The figures the page used to add up itself come from here (money is summed server-side)."""
    await _ledger(
        db_session,
        *_spend("cat_groceries", "2026-09", [100.0, 200.0, 300.0, 400.0, 500.0]),
        # Income in three of the five months: May keeps the most, July and August keep nothing.
        _row("2026-05", 900.0, "cat_salary"), _row("2026-06", 1000.0, "cat_salary"),
        _row("2026-09", 400.0, "cat_salary"),
    )
    data = await _month(client)
    (groceries,) = data["categories"]
    # A cell's own normal needs three months before it: none for the first three, then the mean.
    assert groceries["normals"][:3] == [None, None, None]
    assert groceries["normals"][3:] == [pytest.approx(200.0), pytest.approx(250.0)]
    kept = {point["month"]: point["over"] for point in data["cashflow"]}
    assert kept == {"2026-05": pytest.approx(800.0), "2026-06": pytest.approx(800.0),
                    "2026-07": pytest.approx(-300.0), "2026-08": pytest.approx(-400.0),
                    "2026-09": pytest.approx(-100.0)}
    # A tie goes to the earlier month.
    # July, August and September fell short, and none was withheld (#1581).
    assert data["cashflow_summary"] == {
        "kept_months": 2, "short_months": 3, "withheld_months": 0, "widest_month": "2026-05",
    }
    # The ledger carries net worth back to its first month itself now (#1559): the change runs
    # from May, and this ledger's bookings after May add up to nothing.
    assert data["net_worth_change"] == {"value": pytest.approx(0.0), "since": "2026-05", "full": False}


@time_machine.travel(NOW, tick=False)
async def test_an_empty_ledger_still_answers(client: AsyncClient) -> None:
    """Without a ledger there is no month to list and no figure to give (#1538): three zeros were a
    sum over nothing, and the masthead judged them. Through the endpoint, so the read model has to
    carry the null."""
    data = await _month(client)
    assert (data["month"], data["months"], data["history"]) == ("2026-09", [], "none")
    assert data["figures"] is None
    assert data["compare"] == {"prev": None, "yoy": None, "norm": None}
    assert (data["categories"], data["findings"], data["net_worth"], data["trip"]) == ([], [], [], None)


@time_machine.travel(NOW, tick=False)
async def test_nightly_zero_snapshots_without_an_account_are_no_net_worth(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The scheduled job stores a 0.00 snapshot every night whether or not an account exists; on
    an instance with nothing connected that is a series nobody measured (#1538, the floor the report
    builder shares). A snapshot that is not zero stands, account or not: hand-kept assets are real."""
    db_session.add_all([
        NetWorthSnapshot(snapshot_date=date(2026, 8, 31), total_balance=0.0),
        NetWorthSnapshot(snapshot_date=date(2026, 9, 1), total_balance=0.0),
    ])
    await db_session.commit()
    data = await _month(client)
    assert (data["net_worth"], data["net_worth_high"], data["net_worth_change"]) == ([], None, None)

    db_session.add(NetWorthSnapshot(snapshot_date=date(2026, 7, 31), total_balance=250_000.0))
    await db_session.commit()
    assert [point["month"] for point in (await _month(client))["net_worth"]][0] == "2026-07"


async def test_the_row_of_six_is_a_reader_preference(client: AsyncClient) -> None:
    """The page remembers the reader's row on the server, so it travels between devices."""
    value = '["cat_groceries","cat_dining"]'
    resp = await client.put("/api/v1/preferences/insights.row", json={"value": value})
    assert resp.status_code == 200
    assert resp.json()["items"]["insights.row"] == value


TENTH = "2026-09-10 12:00:00"


@pytest.mark.parametrize("from_july", [True, False])
@time_machine.travel(TENTH, tick=False)
async def test_the_running_month_is_set_against_the_same_days(
    client: AsyncClient, db_session: AsyncSession, from_july: bool
) -> None:
    """On the 10th, September's 900 against August's 1st to 10th, 1,000 and not the whole 2,000:
    the KPI band's −100, and −10 % on the category (#1568). The band has a base only when the
    ledger reached 1 August, and so does this: begun on 5 August, August is no month the ledger
    saw, and there is nothing to set September against."""
    await _ledger(
        db_session,
        *([_row("2026-07", -50.0, "cat_groceries", day=20)] if from_july else []),
        _row("2026-08", -1000.0, "cat_groceries", day=5),
        _row("2026-08", -400.0, "cat_groceries", day=15),
        _row("2026-08", -600.0, "cat_groceries", day=25),
        _row("2026-09", -900.0, "cat_groceries", day=5),
    )
    data = await _month(client)
    prev = data["compare"]["prev"]
    if not from_july:
        assert prev is None
        return
    band = (await client.get("/api/v1/dashboard/summary",
                             params={"from_date": "2026-08-01", "to_date": "2026-08-10"})).json()
    assert prev["spent"] == pytest.approx(band["total_expenses_month"])
    assert (prev["spent"], prev["d_spent"]) == (pytest.approx(1000.0), pytest.approx(-100.0))
    (groceries,) = data["categories"]
    assert groceries["delta_pct"]["prev"] == pytest.approx(-10.0)


@time_machine.travel(TENTH, tick=False)
async def test_early_in_the_month_a_payment_not_yet_due_is_no_finding(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Dining is paid on the 20th. On the 10th September holds none of it, and neither did the
    months before by that day: no finding says less went to it, and the share of income kept is
    set against the same days too (#1568)."""
    months = [month_shift("2026-09", -k) for k in range(5, -1, -1)]
    await _ledger(
        db_session,
        *(_row(m, 3000.0, "cat_salary", day=1) for m in months),
        *(_row(m, -200.0, "cat_dining", day=20) for m in months[:-1]),
    )
    data = await _month(client)
    assert [(f["number"], f["kind"]) for f in data["findings"]] == [(3, "savings_rate")]
    kept = data["findings"][0]
    assert (kept["pct"], kept["normal_pct"]) == (pytest.approx(100.0), pytest.approx(100.0))
    # The grid: September's cell against the same days, August's against whole months.
    (dining,) = data["categories"]
    assert (dining["normal"], dining["normals"][-2:]) == (
        pytest.approx(0.0), [pytest.approx(200.0), pytest.approx(0.0)]
    )
    # Shown, a past month is whole, and so is what it is set against.
    (august,) = (await _month(client, "2026-08"))["categories"]
    assert august["normal"] == pytest.approx(200.0)


@time_machine.travel(NOW, tick=False)
async def test_a_first_month_begun_mid_month_is_shown_but_not_normal(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Begun on 20 May: May's days stay on the page, and the normal is June to August (#1568)."""
    await _ledger(
        db_session,
        _row("2026-05", -50.0, "cat_groceries", day=20),
        *_spend("cat_groceries", "2026-08", [300.0] * 3),
    )
    data = await _month(client)
    (groceries,) = data["categories"]
    assert (data["months"][0], groceries["values"][0]) == ("2026-05", pytest.approx(50.0))
    assert groceries["normal"] == pytest.approx(300.0)
    assert data["compare"]["norm"]["spent"] == pytest.approx(300.0)


@time_machine.travel(NOW, tick=False)
async def test_a_first_month_begun_mid_month_is_not_one_of_the_three(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Begun on 20 June, September has July and August before it: nothing to compare with yet."""
    await _ledger(
        db_session,
        _row("2026-06", -50.0, "cat_groceries", day=20),
        *_spend("cat_groceries", "2026-09", [300.0, 300.0, 100.0]),
        *(_row(m, 3000.0, "cat_salary", day=1) for m in ("2026-07", "2026-08", "2026-09")),
    )
    data = await _month(client)
    assert (data["history"], data["findings"], data["compare"]["norm"]) == ("none", [], None)


@time_machine.travel(TENTH, tick=False)
async def test_the_running_month_names_its_day_and_a_year_earlier_counts_to_it(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Her answer of 26 September 2026 (#1568). On the 10th the page is told the day, and the line
    over the years chart counts September 2025 to it, 300 of its 1,000, as the value and the normal
    beside it do; the row's percentage has the same base, and the chart's line stays whole. Shown,
    a past month names no day and its year earlier is whole."""
    await _ledger(
        db_session,
        _row("2025-08", -100.0, "cat_groceries", day=1),
        _row("2025-08", -400.0, "cat_groceries", day=25),
        _row("2025-09", -300.0, "cat_groceries", day=5),
        _row("2025-09", -700.0, "cat_groceries", day=25),
        _row("2026-08", -50.0, "cat_groceries", day=1),
        _row("2026-09", -250.0, "cat_groceries", day=5),
    )
    data = await _month(client)
    assert data["through_day"] == 10
    (groceries,) = data["categories"]
    assert groceries["year_earlier"] == pytest.approx(300.0)
    assert groceries["delta_pct"]["yoy"] == pytest.approx((250.0 - 300.0) / 300.0 * 100)
    assert groceries["values"][data["months"].index("2025-09")] == pytest.approx(1000.0)

    past = await _month(client, "2026-08")
    assert past["through_day"] is None
    (august,) = past["categories"]
    assert august["year_earlier"] == pytest.approx(500.0), "all of August 2025, the 25th included"


@time_machine.travel(TENTH, tick=False)
async def test_a_year_earlier_the_ledger_did_not_see_from_its_1st_has_no_figure_to_the_day(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Begun on 20 September 2025, the ledger saw none of that month's 1st to 10th. On the 10th the
    line over the years chart has no figure for those days, as the row's percentage has no base,
    rather than a zero nobody measured (#1568). The chart's line keeps what the month holds."""
    await _ledger(
        db_session,
        _row("2025-09", -700.0, "cat_groceries", day=20),
        *_spend("cat_groceries", "2026-09", [100.0] * 12),
    )
    data = await _month(client)
    (groceries,) = data["categories"]
    assert (groceries["year_earlier"], groceries["delta_pct"]["yoy"]) == (None, None)
    assert groceries["values"][data["months"].index("2025-09")] == pytest.approx(700.0)


@time_machine.travel(NOW, tick=False)
async def test_each_month_carries_its_distance_from_its_own_normal(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#1667: the grid's tooltip says each month against its own normal; the server works it out."""
    await _ledger(
        db_session,
        *_spend("cat_groceries", "2026-09", [999.0, *(100.0 + 10 * i for i in range(12)), 400.0]),
    )
    data = await _month(client)
    groceries = next(c for c in data["categories"] if c["id"] == "cat_groceries")
    assert len(groceries["normal_pcts"]) == len(data["months"])
    # The first months have no normal yet (fewer than three before them).
    assert groceries["normal_pcts"][0] is None
    # September against the twelve months before it: 400 against 155.
    assert groceries["normal_pcts"][-1] == pytest.approx((400.0 - 155.0) / 155.0 * 100)
