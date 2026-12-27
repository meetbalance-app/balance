"""#1663 — the table "Where your money goes", measured through its endpoint on a seeded ledger, and its
rules as pure functions (the designer's answer to #1662, section 4).

The clock stands on 15 September 2026, so 2026 is the running year and September its running month.
Every figure and every colour step is asserted as the server works it out: the page only formats.
"""
from __future__ import annotations

import itertools
import math
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import price_index
from app.services.insights_years import (
    REST_ID,
    deviation_of,
    share_of,
    slope_years,
    step_of,
    windows_of,
)
from tests.conftest import BaseCurrency

NOW = "2026-09-15 12:00:00"
URL = "/api/v1/insights/years"
_ids = itertools.count()


@pytest.fixture(autouse=True)
def _on_both_bases(base_currency: BaseCurrency) -> None:
    """Every test here runs with EUR and with USD as the base, its rows in that base (#1849)."""
    global _BASE
    _BASE = base_currency.code


_BASE = "EUR"


async def _ledger(db: AsyncSession, rows: list[Transaction]) -> None:
    db.add(Account(id="acc_yrs", iban="NL00YEAR0000000001", name="Current", balance=0.0,
                   currency=_BASE, is_active=True, is_manual=False))
    await db.flush()
    db.add_all(rows)
    await db.commit()


def _row(y: int, m: int, amount: float, category_id: str, *, day: int = 1) -> Transaction:
    return Transaction(
        id=f"txn_yrs_{next(_ids)}", account_id="acc_yrs", booking_date=date(y, m, day),
        amount=amount, currency=_BASE, category_id=category_id,
    )


def _monthly(category_id: str, per_year: dict[int, float], *, until: tuple[int, int] = (2026, 9)) -> list[Transaction]:
    """One payment on the 1st of every month of each year, `per_year[year]` a month."""
    return [
        _row(y, m, -value, category_id)
        for y, value in per_year.items() for m in range(1, 13) if (y, m) <= until
    ]


async def _view(client: AsyncClient, **params: Any) -> dict[str, Any]:
    resp = await client.get(URL, params=params)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _cell(data: dict[str, Any], row_id: str, column: int, rows: str = "rows") -> dict[str, Any]:
    row = next(r for r in data[rows] if r["id"] == row_id)
    return row["cells"][data["columns"].index(column)]


# ── The rules ────────────────────────────────────────────────────────────────────────────────


def test_the_colour_steps_at_three_and_twelve_percent() -> None:
    assert step_of(0.0) == 0
    assert step_of(0.03) == 0
    assert step_of(0.031) == 1
    assert step_of(0.12) == 1
    assert step_of(0.121) == 2
    assert step_of(-0.05) == -1
    assert step_of(-0.5) == -2
    assert step_of(None) is None
    assert step_of(math.nan) is None


def test_a_deviation_needs_a_base_and_a_measured_mean() -> None:
    assert deviation_of(110.0, [100.0, 100.0]) == pytest.approx(0.10)
    assert deviation_of(110.0, []) is None
    assert deviation_of(110.0, [0.0]) is None
    assert deviation_of(math.nan, [100.0]) is None
    assert deviation_of(110.0, [100.0, math.nan]) is None


def test_the_windows_step_by_seven_and_share_a_year() -> None:
    assert windows_of(list(range(2006, 2027))) == [
        list(range(2019, 2027)), list(range(2012, 2020)), list(range(2006, 2013)),
    ]
    assert windows_of([2025, 2026]) == [[2025, 2026]]
    assert windows_of([]) == []


def test_a_share_of_nothing_is_none() -> None:
    def eur(text: str) -> Money:
        return Money(Decimal(text), "EUR")

    assert share_of(eur("25"), eur("100")) == pytest.approx(25.0)
    assert share_of(eur("25"), eur("0")) is None
    assert share_of(None, eur("100")) is None
    assert share_of(eur("25"), None) is None


def test_a_deviation_of_amounts_is_exact() -> None:
    """Amounts (#1849): 110.00 against a mean of exactly 100.00 is 10 %; a base with a withheld
    figure, or a mean of nothing, gives none."""
    def eur(text: str) -> Money:
        return Money(Decimal(text), "EUR")

    assert deviation_of(eur("110"), [eur("100.01"), eur("99.99")]) == pytest.approx(0.10, abs=1e-15)
    assert deviation_of(eur("110"), [eur("0")]) is None
    assert deviation_of(eur("110"), []) is None


# ── The table, through the endpoint ──────────────────────────────────────────────────────────


@time_machine.travel(NOW, tick=False)
async def test_a_cell_is_compared_with_its_own_row_in_prices_of_now(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session, _monthly("cat_groceries", {2023: 100.0, 2024: 110.0, 2025: 160.0, 2026: 150.0}))
    data = await _view(client)

    assert data["years"] == [2023, 2024, 2025, 2026]
    assert data["full_years"] == [2023, 2024, 2025]
    assert data["columns"] == [2023, 2024, 2025, 2026]
    assert data["colour"] is True
    reals = [_cell(data, "cat_groceries", y)["real"] for y in (2023, 2024, 2025)]
    mean = sum(reals) / 3
    for y, real in zip((2023, 2024, 2025), reals, strict=True):
        cell = _cell(data, "cat_groceries", y)
        assert cell["shown"] == pytest.approx({2023: 1200.0, 2024: 1320.0, 2025: 1920.0}[y])
        assert cell["deviation"] == pytest.approx((real - mean) / mean)
        assert cell["step"] == step_of(cell["deviation"])
    # Prices of now: the earlier year is worth more euros today than it cost.
    assert _cell(data, "cat_groceries", 2023)["real"] > 1200.0
    # 2025 is far above the others in any prices: the strong step up.
    assert _cell(data, "cat_groceries", 2025)["step"] == 2


@time_machine.travel(NOW, tick=False)
async def test_the_running_year_is_muted_and_never_coloured(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session, _monthly("cat_groceries", {2023: 100.0, 2024: 100.0, 2025: 100.0, 2026: 400.0}))
    cell = _cell(await _view(client), "cat_groceries", 2026)
    assert cell["running"] is True
    assert cell["shown"] == pytest.approx(9 * 400.0)
    assert (cell["step"], cell["deviation"]) == (None, None)


@time_machine.travel(NOW, tick=False)
async def test_a_year_the_ledger_began_in_the_middle_of_is_no_full_year(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The app's observed-month rule a year at a time: June to December is not a year."""
    rows = [_row(2022, m, -100.0, "cat_groceries") for m in range(6, 13)]
    rows += _monthly("cat_groceries", {2023: 100.0, 2024: 100.0, 2025: 100.0, 2026: 100.0})
    await _ledger(db_session, rows)
    data = await _view(client)
    assert data["full_years"] == [2023, 2024, 2025]
    first = _cell(data, "cat_groceries", 2022)
    assert first["shown"] == pytest.approx(700.0)
    assert first["step"] is None


@time_machine.travel(NOW, tick=False)
async def test_the_half_first_year_is_treated_as_the_running_year(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Her answer of 28 September, §1a: muted in every lens, never coloured, and its head says
    since when; its prices of now average the index over the months it has."""
    rows = [_row(2022, m, -100.0, "cat_groceries", day=12 if m == 6 else 1) for m in range(6, 13)]
    rows += _monthly("cat_groceries", {2023: 100.0, 2024: 100.0, 2025: 100.0, 2026: 100.0})
    await _ledger(db_session, rows)

    data = await _view(client)
    assert (data["partial_year"], data["partial_from"]) == (2022, 6)
    first = _cell(data, "cat_groceries", 2022)
    assert (first["partial"], first["running"], first["step"]) == (True, False, None)
    # In exact money (#1849) the amount times the index ratio is rounded once, to the cent.
    assert first["real"] == pytest.approx(
        700.0 * price_index.month_index(2026, 9) / price_index.year_index(2022, from_month=6),
        abs=0.005,
    )
    assert _cell(data, "cat_groceries", 2023)["partial"] is False
    assert _cell(await _view(client, lens="income"), "cat_groceries", 2022)["partial"] is True

    month = await _view(client, lens="month", end=2022)
    may, june, july = (_cell(month, "cat_groceries", m) for m in (5, 6, 7))
    assert (may["exists"], may["shown"]) == (False, None)  # before the first booking: blank
    assert all(c["partial"] and c["step"] is None for c in (june, july))
    assert _cell(await _view(client, lens="month", end=2025), "cat_groceries", 7)["partial"] is False


@time_machine.travel(NOW, tick=False)
async def test_a_month_the_ledger_did_not_see_from_its_first_is_no_base(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#1622 in the month lens: June 2023 began on the 15th, so June 2026 is set against the whole
    Junes of 2024 and 2025 only, not against half a month that would read it as dearer."""
    rows = [_row(2023, 6, -50.0, "cat_groceries", day=15)]
    rows += [_row(2023, m, -100.0, "cat_groceries") for m in range(7, 13)]
    rows += _monthly("cat_groceries", {2024: 100.0, 2025: 100.0, 2026: 100.0})
    await _ledger(db_session, rows)
    june = _cell(await _view(client, lens="month", end=2026), "cat_groceries", 6)
    assert june["step"] in (-1, 0)  # only the index moves it, and it runs the other way


@time_machine.travel(NOW, tick=False)
async def test_under_two_full_years_nothing_is_coloured(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session, _monthly("cat_groceries", {2025: 100.0, 2026: 300.0}))
    data = await _view(client)
    assert data["colour"] is False
    assert all(c["step"] is None for r in data["rows"] for c in r["cells"])


@time_machine.travel(NOW, tick=False)
async def test_the_seven_largest_then_other_with_the_rest_summed(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    sizes = {
        "cat_groceries": 900.0, "cat_dining": 800.0, "cat_transport": 700.0, "cat_housing": 600.0,
        "cat_shopping": 500.0, "cat_health": 400.0, "cat_sport": 300.0, "cat_travel": 20.0,
        "cat_education": 10.0,
    }
    rows: list[Transaction] = []
    for cid, value in sizes.items():
        rows += _monthly(cid, {2024: value, 2025: value, 2026: value})
    await _ledger(db_session, rows)
    data = await _view(client)
    assert [r["id"] for r in data["rows"]] == [*list(sizes)[:7], REST_ID]
    assert _cell(data, REST_ID, 2025)["shown"] == pytest.approx(12 * 30.0)
    assert [r["id"] for r in data["all_rows"]] == list(sizes)
    assert next(r for r in data["rows"] if r["id"] == REST_ID)["name"] is None


@time_machine.travel(NOW, tick=False)
async def test_the_income_lens_is_a_share_and_its_foot_is_out_and_over(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    rows = _monthly("cat_groceries", {2024: 500.0, 2025: 600.0, 2026: 600.0})
    rows += [_row(y, m, 2000.0, "cat_salary") for y in (2024, 2025, 2026) for m in range(1, 13) if (y, m) <= (2026, 9)]
    await _ledger(db_session, rows)
    data = await _view(client, lens="income")

    cell = _cell(data, "cat_groceries", 2025)
    assert cell["shown"] == pytest.approx(30.0)  # 7200 of 24000
    assert cell["real"] is None
    assert set(data["foot"]) == {"spent", "over"}
    assert data["foot"]["spent"][data["columns"].index(2025)]["shown"] == pytest.approx(30.0)
    assert data["foot"]["over"][data["columns"].index(2025)]["shown"] == pytest.approx(70.0)


@time_machine.travel(NOW, tick=False)
async def test_the_foot_holds_out_in_over_and_the_savings_rate(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    rows = _monthly("cat_groceries", {2025: 500.0, 2026: 500.0})
    rows += [_row(y, m, 2000.0, "cat_salary") for y in (2025, 2026) for m in range(1, 13) if (y, m) <= (2026, 9)]
    await _ledger(db_session, rows)
    data = await _view(client)
    at = data["columns"].index(2025)
    assert data["foot"]["spent"][at]["shown"] == pytest.approx(6000.0)
    assert data["foot"]["income"][at]["shown"] == pytest.approx(24000.0)
    assert data["foot"]["over"][at]["shown"] == pytest.approx(18000.0)
    assert data["foot"]["savings_rate"][at] == {"shown": pytest.approx(75.0), "real": None}


@time_machine.travel(NOW, tick=False)
async def test_a_month_is_set_against_the_same_month_in_the_three_years_before(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    rows = _monthly("cat_groceries", {2022: 100.0, 2023: 100.0, 2024: 100.0, 2025: 100.0, 2026: 100.0})
    rows.append(_row(2025, 7, -200.0, "cat_groceries", day=2))  # July 2025: 300
    await _ledger(db_session, rows)
    data = await _view(client, lens="month")

    assert data["shown_year"] == 2025  # the last full year
    assert data["columns"] == list(range(1, 13))
    july = _cell(data, "cat_groceries", 7)
    assert july["shown"] == pytest.approx(300.0)
    assert july["step"] == 2
    june = _cell(data, "cat_groceries", 6)
    assert june["step"] in (-1, 0, 1)  # only the index moves it
    assert data["nav"] == {"prev": 2024, "next": 2026}


@time_machine.travel(NOW, tick=False)
async def test_the_running_month_is_not_coloured_and_later_months_are_blank(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session, _monthly("cat_groceries", {2023: 100.0, 2024: 100.0, 2025: 100.0, 2026: 900.0}))
    data = await _view(client, lens="month", end=2026)
    september = _cell(data, "cat_groceries", 9)
    assert (september["running"], september["step"]) == (True, None)
    assert _cell(data, "cat_groceries", 8)["step"] == 2
    october = _cell(data, "cat_groceries", 10)
    assert (october["exists"], october["shown"]) == (False, None)


@time_machine.travel(NOW, tick=False)
async def test_a_year_without_spending_is_a_dash_and_no_part_of_the_base(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    rows = _monthly("cat_groceries", {2023: 100.0, 2024: 100.0, 2025: 100.0, 2026: 100.0})
    rows += _monthly("cat_sport", {2024: 50.0, 2025: 50.0, 2026: 50.0})
    await _ledger(db_session, rows)
    data = await _view(client)
    sport_2023 = _cell(data, "cat_sport", 2023)
    assert (sport_2023["empty"], sport_2023["shown"], sport_2023["step"]) == (True, None, None)
    # 2024 and 2025 alike: the empty 2023 does not drag the mean down under them.
    assert _cell(data, "cat_sport", 2024)["step"] in (0, 1)


@time_machine.travel(NOW, tick=False)
async def test_an_empty_ledger_has_no_table(client: AsyncClient) -> None:
    data = await _view(client)
    assert (data["years"], data["rows"], data["colour"]) == ([], [], False)


# ── How it shifts (#1664) ──────────────────────────────────────────────────────────────────────


def test_the_slope_compares_the_first_full_year_in_view_with_the_last() -> None:
    years = list(range(2006, 2027))
    full = years[:-1]
    assert slope_years(years, full, None, None) == (2019, 2025)
    # Asked for, in either order; a year outside the ledger or the same year twice is the default.
    assert slope_years(years, full, 2025, 2010) == (2010, 2025)
    assert slope_years(years, full, 2025, 2025) == (2019, 2025)
    assert slope_years(years, full, 1999, 2025) == (2019, 2025)


def test_the_slope_opens_on_the_first_full_year_not_the_half_one() -> None:
    """Her answer of 28 September, §1b: a half first year is in view but not the default."""
    assert slope_years([2023, 2024, 2025, 2026], [2024, 2025], None, None) == (2024, 2025)


def test_with_one_full_year_the_slope_runs_to_the_running_year() -> None:
    assert slope_years([2025, 2026], [2025], None, None) == (2025, 2026)
    # A ledger that began mid-2024 has one full year, 2025.
    assert slope_years([2024, 2025, 2026], [2025], None, None) == (2025, 2026)
    assert slope_years([2025, 2026], [], None, None) == (2025, 2026)
    assert slope_years([2026], [], None, None) is None


@time_machine.travel(NOW, tick=False)
async def test_a_share_is_of_everything_spent_that_year(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    rows = _monthly("cat_groceries", {2024: 300.0, 2025: 200.0, 2026: 100.0})
    rows += _monthly("cat_dining", {2024: 100.0, 2025: 200.0, 2026: 100.0})
    # Nothing filed yet still counts in the whole, as on the trend card (#1578).
    rows += _monthly("cat_uncategorized", {2024: 100.0, 2025: 100.0, 2026: 100.0})
    await _ledger(db_session, rows)

    resp = await client.get("/api/v1/insights/slope")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert (data["previous_year"], data["year"], data["running"]) == (2024, 2025, False)
    shares = {s["category_id"]: s for s in data["shares"]}
    assert set(shares) == {"cat_groceries", "cat_dining"}
    assert shares["cat_groceries"]["previous"] == pytest.approx(60.0)
    assert shares["cat_groceries"]["current"] == pytest.approx(40.0)
    assert shares["cat_dining"]["current"] == pytest.approx(40.0)

    picked = (await client.get("/api/v1/insights/slope", params={"from_year": 2026, "to_year": 2024})).json()
    assert (picked["previous_year"], picked["year"]) == (2024, 2026)
    assert (picked["running"], picked["through_month"]) == (True, 9)


@time_machine.travel(NOW, tick=False)
async def test_a_row_filed_under_no_category_gives_the_trend_cards_slope(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#1979: the whole a share is taken of is the trend card's year, which leaves a row filed under
    no category out (`/dashboard/multi-category-trend`), as the month page does. The slope counted
    it: 300 a month of groceries beside 100 of dining and 100 under no category read 60 % in 2024,
    where the card says 75 %."""
    rows = _monthly("cat_groceries", {2024: 300.0, 2025: 200.0, 2026: 100.0})
    rows += _monthly("cat_dining", {2024: 100.0, 2025: 200.0, 2026: 100.0})
    rows += [
        Transaction(id=f"txn_yrs_{next(_ids)}", account_id="acc_yrs", booking_date=date(y, m, 2),
                    amount=-100.0, currency=_BASE, category_id=None)
        for y in (2024, 2025) for m in range(1, 13)
    ]
    await _ledger(db_session, rows)

    slope = (await client.get("/api/v1/insights/slope")).json()
    assert (slope["previous_year"], slope["year"]) == (2024, 2025)
    shares = {s["category_id"]: s for s in slope["shares"]}
    for year, side in ((2024, "previous"), (2025, "current")):
        trend = (await client.get("/api/v1/dashboard/multi-category-trend", params={"year": year})).json()
        totals = {row["category_id"]: sum(row["months"]) for row in trend}
        assert set(totals) == set(shares)
        whole = sum(totals.values())
        for cid, total in totals.items():
            assert shares[cid][side] == pytest.approx(total / whole * 100), (cid, year)
    assert shares["cat_groceries"]["previous"] == pytest.approx(75.0)
    assert shares["cat_groceries"]["current"] == pytest.approx(50.0)


@time_machine.travel(NOW, tick=False)
async def test_the_half_first_year_picked_in_the_table_says_since_when(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Her answer of 28 September, §1b: "2023 (vanaf juni)" needs the month of the first booking."""
    rows = [_row(2023, m, -100.0, "cat_groceries") for m in range(6, 13)]
    rows += _monthly("cat_groceries", {2024: 100.0, 2025: 100.0, 2026: 100.0})
    await _ledger(db_session, rows)
    default = (await client.get("/api/v1/insights/slope")).json()
    assert (default["previous_year"], default["year"], default["previous_from"]) == (2024, 2025, None)
    picked = (await client.get("/api/v1/insights/slope", params={"from_year": 2023, "to_year": 2026})).json()
    assert (picked["previous_year"], picked["previous_from"], picked["running"]) == (2023, 6, True)


@time_machine.travel(NOW, tick=False)
async def test_with_no_full_year_the_half_one_meets_the_running_one(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    rows = [_row(2025, m, -100.0, "cat_groceries") for m in range(6, 13)]
    rows += _monthly("cat_groceries", {2026: 100.0})
    await _ledger(db_session, rows)
    data = (await client.get("/api/v1/insights/slope")).json()
    assert (data["previous_year"], data["previous_from"], data["year"]) == (2025, 6, 2026)


@time_machine.travel(NOW, tick=False)
async def test_one_year_has_nothing_to_shift(client: AsyncClient, db_session: AsyncSession) -> None:
    await _ledger(db_session, [_row(2026, 3, -50.0, "cat_groceries")])
    resp = await client.get("/api/v1/insights/slope")
    assert resp.status_code == 200
    assert resp.json() is None


@time_machine.travel(NOW, tick=False)
async def test_the_prices_button_says_the_month_the_index_ends(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#1984: in September the running months count at the index's last month, August, and the
    payload says which month that is, so the page does not let "prices of 2026" pass for more."""
    await _ledger(db_session, _monthly("cat_groceries", {2025: 100.0, 2026: 100.0}))
    last = price_index.last_month()
    assert last is not None and last < (2026, 9), "the shipped index ends before the running month"

    data = await _view(client)

    assert data["prices"]["through"] == f"{last[0]}-{last[1]:02d}"


@time_machine.travel("2026-08-15 12:00:00", tick=False)
async def test_an_index_that_reaches_the_running_month_says_nothing_more(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The control: in August the index holds the running month itself, and nothing lags."""
    await _ledger(db_session, _monthly("cat_groceries", {2025: 100.0, 2026: 100.0}, until=(2026, 8)))

    data = await _view(client)

    assert data["prices"]["through"] is None
