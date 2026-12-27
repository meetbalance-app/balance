"""Her sparkline (designer's `BOUWERSCHERM.md` section 30, 12 September 2026) — the backend half.

Four rulings of hers become four measurable claims here:

- ONE SERIES, on a month or a week, never on a category — held by the validator, because a config
  that says otherwise is another block wearing the name.
- THE LOOKBACK IS NOT THE REPORT PERIOD: "de periode geeft het eindpunt, de terugblik de lengte".
  A one-month report with a twelve-month trend reads twelve whole months ending on the report's end.
- A WEEK IS AN ISO WEEK, keyed on its Monday, and a booking on a Sunday belongs to the Monday six
  days before it.
- ONE CATEGORY counts every part of a split transaction that was filed under it — a where-clause on
  the parent row would count the whole run under the first category and none under the second.

EVERY ROW IS FABRICATED, with the arithmetic at the top. The review ledger has no split whose parts
are known to the euro.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.report_planner import _lookback_window
from app.services.report_templates import (
    ReportTemplateValidationError,
    validate_template_config,
)

REPORT_FROM = date(2026, 9, 1)
REPORT_TO = date(2026, 9, 12)

GROCERIES_AUGUST = 300.00
GROCERIES_SEPTEMBER = 120.00
# One run, split: the parent row is filed under groceries, the second part under fuel.
SPLIT_GROCERIES_PART = 45.00
SPLIT_FUEL_PART = 55.00
SPLIT_TOTAL = SPLIT_GROCERIES_PART + SPLIT_FUEL_PART


async def _seed(db: AsyncSession) -> None:
    account = Account(
        id="acc_spark",
        iban="NL90ABNA0123456750",
        name="Main",
        balance=1_000.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
        is_own_account=True,
    )
    groceries = Category(id="cat_spark_groceries", name="Groceries", is_excluded_from_cashflow=False)
    fuel = Category(id="cat_spark_fuel", name="Fuel", is_excluded_from_cashflow=False)
    db.add_all([account, groceries, fuel])
    await db.flush()

    def _txn(txn_id: str, amount: float, category_id: str | None, day: date, **extra: Any) -> Transaction:
        return Transaction(
            id=txn_id,
            account_id=account.id,
            booking_date=day,
            value_date=day,
            amount=amount,
            currency="EUR",
            counterparty_name="Counterparty",
            counterparty_iban=None,
            description="Row",
            category_id=category_id,
            is_internal_transfer=False,
            is_manual_override=False,
            **extra,
        )

    db.add_all(
        [
            _txn("txn_spark_aug", -GROCERIES_AUGUST, groceries.id, date(2026, 8, 10)),
            _txn("txn_spark_sep", -GROCERIES_SEPTEMBER, groceries.id, date(2026, 9, 3)),
            _txn(
                "txn_spark_split",
                -SPLIT_TOTAL,
                groceries.id,
                date(2026, 9, 6),  # a Sunday
                splits=[
                    {"category_id": groceries.id, "amount": -SPLIT_GROCERIES_PART},
                    {"category_id": fuel.id, "amount": -SPLIT_FUEL_PART},
                ],
            ),
        ]
    )
    await db.commit()


async def _no_setup(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)


def _config(
    *,
    key: str = "income_vs_expense_trend",
    dimensions: list[str] | None = None,
    metrics: list[str] | None = None,
    filters: dict[str, Any] | None = None,
    widget_type: str = "sparkline",
) -> dict[str, Any]:
    return {
        "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 3, "h": 2}],
        "widgets": [
            {
                "id": "w1",
                "type": widget_type,
                "datasource": {
                    "key": key,
                    "dimensions": ["month"] if dimensions is None else dimensions,
                    "metrics": ["expense"] if metrics is None else metrics,
                    "filters": {"exclude_internal": True, **(filters or {})},
                },
            }
        ],
    }


def _preview_body(config: dict[str, Any]) -> dict[str, Any]:
    return {
        "from_date": REPORT_FROM.isoformat(),
        "to_date": REPORT_TO.isoformat(),
        "locale": "en",
        "runtime_filters": {},
        "config_json": config,
    }


# ── the shape ─────────────────────────────────────────────────────────────────────────────────


def test_a_sparkline_is_one_series_on_a_time_grain() -> None:
    validate_template_config(_config())
    validate_template_config(_config(dimensions=["week"], filters={"lookback": 24}))

    with pytest.raises(ReportTemplateValidationError, match="exactly one metric"):
        validate_template_config(_config(metrics=["income", "expense"]))
    with pytest.raises(ReportTemplateValidationError, match="grouped by one of"):
        validate_template_config(_config(dimensions=["category"]))
    with pytest.raises(ReportTemplateValidationError, match="grouped by one of"):
        validate_template_config(_config(dimensions=["month", "category"]))
    with pytest.raises(ReportTemplateValidationError, match="lookback"):
        validate_template_config(_config(filters={"lookback": 9}))
    with pytest.raises(ReportTemplateValidationError, match="lookback"):
        validate_template_config(_config(filters={"lookback": "12"}))
    with pytest.raises(ReportTemplateValidationError, match="category_id"):
        validate_template_config(_config(filters={"category_id": ""}))


def test_the_same_shape_is_not_held_against_a_line() -> None:
    """The rulings are the sparkline's, not the datasource's: a line may still draw two series."""
    validate_template_config(_config(widget_type="line", metrics=["income", "expense"]))


# ── the window ────────────────────────────────────────────────────────────────────────────────


def test_the_lookback_opens_on_the_first_day_of_the_earliest_period() -> None:
    assert _lookback_window(lookback=12, dimensions=["month"], to_date=date(2026, 9, 12)) == (
        date(2025, 10, 1),
        date(2026, 9, 12),
    )
    assert _lookback_window(lookback=6, dimensions=["month"], to_date=date(2026, 2, 28)) == (
        date(2025, 9, 1),
        date(2026, 2, 28),
    )
    # Saturday 12 September 2026 sits in the week of Monday 7 September; six weeks back.
    assert _lookback_window(lookback=6, dimensions=["week"], to_date=date(2026, 9, 12)) == (
        date(2026, 8, 3),
        date(2026, 9, 12),
    )
    assert _lookback_window(lookback=None, dimensions=["month"], to_date=date(2026, 9, 12)) is None
    assert _lookback_window(lookback=True, dimensions=["month"], to_date=date(2026, 9, 12)) is None


@pytest.mark.asyncio
async def test_a_one_month_report_reads_twelve_months_and_says_so(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The report is 1–12 September; the block reads October through September and stamps it."""
    await _no_setup(monkeypatch)
    await _seed(db_session)

    response = await client.post(
        "/api/v1/reports/preview", json=_preview_body(_config(filters={"lookback": 12}))
    )
    assert response.status_code == 200, response.text
    resolved = response.json()["resolved_widgets"][0]
    question = resolved["question"]
    assert question["from_date"] == REPORT_FROM.isoformat(), "the question stays the report's"
    assert question["read_from_date"] == "2025-10-01"
    assert question["read_to_date"] == REPORT_TO.isoformat()

    by_month = {row["month"]: float(row["expense"]) for row in resolved["dataset"]}
    assert "2026-08" in by_month, "August lies outside the report and inside the lookback"
    assert abs(by_month["2026-08"] - GROCERIES_AUGUST) < MONEY_EPSILON
    assert abs(by_month["2026-09"] - (GROCERIES_SEPTEMBER + SPLIT_TOTAL)) < MONEY_EPSILON


# ── the week ──────────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_week_is_keyed_on_its_monday(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The split run is booked on Sunday 6 September; its week is the one of Monday 31 August."""
    await _no_setup(monkeypatch)
    await _seed(db_session)

    response = await client.post(
        "/api/v1/reports/preview",
        json=_preview_body(_config(dimensions=["week"], filters={"lookback": 6})),
    )
    assert response.status_code == 200, response.text
    rows = response.json()["resolved_widgets"][0]["dataset"]
    by_week = {row["week"]: float(row["expense"]) for row in rows}
    assert "2026-08-31" in by_week, sorted(by_week)
    assert "2026-09-06" not in by_week, "a Sunday is the end of a week, not the start of one"
    assert abs(by_week["2026-08-31"] - (GROCERIES_SEPTEMBER + SPLIT_TOTAL)) < MONEY_EPSILON
    assert all(date.fromisoformat(key).weekday() == 0 for key in by_week)


# ── one category ──────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_one_category_counts_the_part_of_a_split_that_was_filed_under_it(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The fifth series. A where-clause on the parent row would put the whole run under groceries
    and nothing under fuel; the answer has to be the parts."""
    await _no_setup(monkeypatch)
    await _seed(db_session)

    async def september_expense(category_id: str) -> float:
        response = await client.post(
            "/api/v1/reports/preview",
            json=_preview_body(_config(filters={"lookback": 12, "category_id": category_id})),
        )
        assert response.status_code == 200, response.text
        rows = response.json()["resolved_widgets"][0]["dataset"]
        assert all("category_id" not in row for row in rows), "the grouping column is taken off"
        return next(float(row["expense"]) for row in rows if row["month"] == "2026-09")

    groceries = await september_expense("cat_spark_groceries")
    fuel = await september_expense("cat_spark_fuel")
    assert abs(groceries - (GROCERIES_SEPTEMBER + SPLIT_GROCERIES_PART)) < MONEY_EPSILON
    assert abs(fuel - SPLIT_FUEL_PART) < MONEY_EPSILON, (
        f"fuel counts {fuel:.2f}; the split's second part is {SPLIT_FUEL_PART:.2f}"
    )


@pytest.mark.asyncio
async def test_an_unknown_category_is_an_empty_series_not_a_full_one(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _no_setup(monkeypatch)
    await _seed(db_session)
    response = await client.post(
        "/api/v1/reports/preview",
        json=_preview_body(_config(filters={"lookback": 12, "category_id": "cat_nobody"})),
    )
    assert response.status_code == 200, response.text
    assert response.json()["resolved_widgets"][0]["dataset"] == []


def test_the_report_window_never_widens_the_lookback() -> None:
    """A report that starts before the lookback does not pull the sparkline back with it."""
    window = _lookback_window(lookback=6, dimensions=["month"], to_date=REPORT_TO)
    assert window is not None
    assert window[0] == date(2026, 4, 1)
    assert window[0] > REPORT_TO - timedelta(days=365)
