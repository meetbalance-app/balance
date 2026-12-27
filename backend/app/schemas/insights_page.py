"""Wire shape of the Insights page's month, `GET /api/v1/insights/month` (the designer's brief of
25 September 2026).

Every amount is `Money` in the installation's base (`base_currency`), worked out on the server and
sent as a number with the base's decimals (`MoneyNumber`); the page formats and positions it. A
figure a missing exchange rate made unanswerable arrives as null.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.base_currency import BASE_CURRENCY_DESCRIPTION
from app.schemas.money import MoneyNumber, Ratio

InsightsCompareMode = Literal["prev", "yoy", "norm"]


class InsightsFigures(BaseModel):
    """The shown month's three figures under the masthead sentence."""

    model_config = ConfigDict(
        json_schema_extra={"example": {"spent": 3835.4, "income": 4745.0, "over": 909.6}}
    )

    spent: MoneyNumber | None = Field(
        ..., description="Money out in the month, in the Expenses KPI's scope; null when a rate is missing."
    )
    income: MoneyNumber | None = Field(..., description="Money received in the month, in the same scope.")
    over: MoneyNumber | None = Field(..., description="Income minus spent; negative is a shortfall.")


class InsightsCompare(BaseModel):
    """The shown month against one base: the month before, the same month a year earlier, or the
    reader's normal."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "base_month": "2026-08",
                "spent": 3459.0,
                "income": 4729.0,
                "over": 1270.0,
                "d_spent": 376.4,
                "d_income": 16.0,
                "d_over": -360.4,
                "same_spent": False,
                "same_income": False,
                "same_over": False,
                "tone": "expensive",
            }
        }
    )

    base_month: str | None = Field(
        ..., description="The base month, YYYY-MM; null for the normal, which is no single month."
    )
    spent: MoneyNumber = Field(..., description="The base's money out; for the normal, its mean.")
    income: MoneyNumber = Field(..., description="The base's money received.")
    over: MoneyNumber = Field(..., description="The base's income minus spent.")
    d_spent: MoneyNumber = Field(..., description="The shown month's spent minus the base's.")
    d_income: MoneyNumber = Field(..., description="The shown month's income minus the base's.")
    d_over: MoneyNumber = Field(..., description="The shown month's over minus the base's.")
    same_spent: bool = Field(..., description="The spent difference is under 15 euro-sized units of the base currency (a hundred times that on a yen base), which reads as equal.")
    same_income: bool = Field(..., description="The income difference is under the threshold of same_spent.")
    same_over: bool = Field(..., description="The over difference is under the threshold of same_spent.")
    tone: Literal["frugal", "expensive", "ordinary", "shortfall"] = Field(
        ...,
        description=(
            "The masthead's first sentence: spent more than 4 % under the base is frugal, more "
            "than 8 % over it expensive, otherwise ordinary; a shortfall in the shown month wins."
        ),
    )


class InsightsEarlierYear(BaseModel):
    """One thin line of Over the years: a year before the three the chart marks."""

    model_config = ConfigDict(
        json_schema_extra={"example": {"year": 2019, "values": [412.0, 398.5, None]}}
    )

    year: int = Field(..., description="The year.")
    values: list[MoneyNumber | None] = Field(
        ...,
        description=(
            "January to December, in the prices of the shown year; null for a month outside "
            "the ledger or one a missing exchange rate made unanswerable."
        ),
    )


class InsightsEarlierPrices(BaseModel):
    """The prices the thin lines are drawn in."""

    model_config = ConfigDict(json_schema_extra={"example": {"year": 2026, "available": True}})

    year: int = Field(..., description="The shown year.")
    available: bool = Field(
        ...,
        description="The price index reaches every year the thin lines draw; otherwise they are as spent.",
    )


class InsightsCategory(BaseModel):
    """One expense category with spending in some month of the ledger, with its own totals."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "cat_groceries",
                "name": "Groceries",
                "family_id": "cat_daily",
                "family_name": "Daily",
                "values": [480.0, 512.3, 498.1],
                "normals": [None, None, None],
                "value": 498.1,
                "normal": 505.0,
                "band": [470.0, 530.0],
                "delta_pct": {"prev": -2.8, "yoy": 4.1, "norm": -1.4},
            }
        }
    )

    id: str = Field(..., description="The category's id.")
    name: str = Field(..., description="The category's stored name.")
    family_id: str = Field(
        ..., description="Its family: the parent's id, or its own id when it is a root."
    )
    family_name: str = Field(..., description="The family's stored name.")
    values: list[MoneyNumber | None] = Field(
        ...,
        description="The category's own spending per month, aligned with `months`; null where a rate is missing.",
    )
    normals: list[MoneyNumber | None] = Field(
        ...,
        description="Each month's own normal, aligned with `months`; null before three months of history.",
    )
    normal_pcts: list[Ratio | None] = Field(
        default_factory=list,
        description=(
            "Each month against its own normal, (value − normal) / normal × 100, aligned with "
            "`months` (#1667); null where the month has no normal."
        ),
    )
    value: MoneyNumber | None = Field(..., description="Its spending in the shown month.")
    normal: MoneyNumber | None = Field(
        ...,
        description=(
            "The mean of the up-to-twelve months before the shown one that the ledger covers; "
            "null below three."
        ),
    )
    band: tuple[MoneyNumber, MoneyNumber] | None = Field(
        ...,
        description=(
            "The middle half of those months, [low, high]: sorted, the 4th to the 9th of twelve. "
            "Null without a normal."
        ),
    )
    delta_pct: dict[InsightsCompareMode, float | None] = Field(
        ...,
        description="(value − base) / base × 100 per comparison; null when the base is absent or zero.",
    )
    year_earlier: MoneyNumber | None = Field(
        default=None,
        description=(
            "Its spending in the same month a year earlier: to `through_day` while the running "
            "month is shown, whole otherwise (#1568). Null when that month is before the ledger, "
            "or, in the running month, when the ledger did not see it from its 1st."
        ),
    )
    earlier: list[InsightsEarlierYear] = Field(
        default_factory=list,
        description=(
            "The thin lines (#1666): every year before the three the chart marks in which it spent "
            "something, oldest first, in the prices of the shown year (`earlier_prices`)."
        ),
    )
    since: str | None = Field(
        default=None,
        description="The first month with spending in it (YYYY-MM): the grid leaves the months before it empty.",
    )
    unmeasured: bool = Field(
        default=False,
        description=(
            "True when a month of `values` holds an amount with no exchange rate (#1581): that month is "
            "null, and so is every normal, band, delta and share it is part of. The category stays "
            "listed; its other months are judged as ever."
        ),
    )


class InsightsTrip(BaseModel):
    """A trip abroad: eight or more card payments in one other country within 21 days."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "country3": "ITA",
                "country2": "IT",
                "start": "2026-06-03",
                "end": "2026-06-14",
                "days": 12,
                "payments": 31,
                "category_ids": ["cat_dining", "cat_travel"],
            }
        }
    )

    country3: str = Field(..., description="The country as the bank writes it, normally ISO alpha-3.")
    country2: str | None = Field(
        ..., description="The ISO alpha-2 of that country where it is known, for the country's name."
    )
    start: str = Field(..., description="Day of the first payment, ISO.")
    end: str = Field(..., description="Day of the last payment, ISO.")
    days: int = Field(..., description="Days from the first payment through the last.")
    payments: int = Field(..., description="How many card payments the trip holds.")
    category_ids: list[str] = Field(..., description="The categories of those payments.")


class InsightsFinding(BaseModel):
    """One finding, in its slot: 1 the category furthest above its normal, 2 the one furthest
    below, 3 a streak above normal or else the share of income kept. A slot with nothing to say is
    absent."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "number": 1,
                "kind": "category_above_normal",
                "category_id": "cat_education",
                "value": 212.0,
                "normal": 47.0,
                "difference": 165.0,
                "pct": 351.1,
                "months": None,
                "mean": None,
                "normal_before": None,
                "normal_pct": None,
                "spark": [40.0, 52.0, 47.0, 212.0],
                "trip": None,
            }
        }
    )

    number: Literal[1, 2, 3] = Field(..., description="The slot: 1, 2 or 3.")
    kind: Literal["category_above_normal", "category_below_normal", "category_streak", "savings_rate"] = Field(
        ..., description="What was found."
    )
    category_id: str | None = Field(..., description="The category; null for the share of income kept.")
    value: MoneyNumber | None = Field(default=None, description="Slots 1 and 2: the category's spending in the month.")
    normal: MoneyNumber | None = Field(default=None, description="Slots 1 and 2: its normal.")
    normal_month: MoneyNumber | None = Field(
        default=None,
        description=(
            "Slots 1 and 2: its normal for a whole month. In the running month `normal` is counted "
            "to the same day of earlier months; this is what the note under the finding says."
        ),
    )
    difference: MoneyNumber | None = Field(default=None, description="Slots 1 and 2: value minus normal.")
    pct: float | None = Field(
        default=None,
        description=(
            "Slots 1 and 2: the difference as a percentage of the normal, null against a normal of "
            "zero. The share of income kept: that share, as a percentage."
        ),
    )
    months: int | None = Field(default=None, description="A streak: how many months in a row.")
    mean: MoneyNumber | None = Field(default=None, description="A streak: the mean of its months.")
    normal_before: MoneyNumber | None = Field(default=None, description="A streak: the normal at its first month.")
    normal_pct: float | None = Field(
        default=None,
        description="The share of income kept: the same share of the normals; null without a normal income.",
    )
    spark: list[MoneyNumber | None] = Field(
        ...,
        description=(
            "The up-to-twelve months ending at the shown one that the ledger covers: the category's "
            "spending, or income minus spent for the share of income kept; null where a rate is missing."
        ),
    )
    trip: InsightsTrip | None = Field(
        default=None, description="A trip in the shown month with payments in this category."
    )


class InsightsSlopeShare(BaseModel):
    """One category's share of everything spent, January through the shown month."""

    model_config = ConfigDict(
        json_schema_extra={"example": {"category_id": "cat_groceries", "previous": 18.2, "current": 17.1}}
    )

    category_id: str = Field(..., description="The category.")
    previous: Ratio = Field(..., description="Its share of the previous year's same months, in percent.")
    current: Ratio = Field(..., description="Its share of this year's, in percent.")


class InsightsSlope(BaseModel):
    """Where the money goes: every category's share this year against the same months a year
    earlier."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "year": 2026,
                "previous_year": 2025,
                "through_month": 9,
                "shares": [{"category_id": "cat_groceries", "previous": 18.2, "current": 17.1}],
            }
        }
    )

    year: int = Field(..., description="The shown month's year.")
    previous_year: int = Field(..., description="The year before it.")
    through_month: int = Field(..., description="The last month counted in both years, 1-12.")
    shares: list[InsightsSlopeShare] = Field(..., description="Every category, largest this year first.")


class InsightsCashflowPoint(BaseModel):
    """One month of income against spending."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "month": "2026-05",
                "income": 7120.0,
                "spent": 3950.2,
                "over": 3169.8,
                "income_extra": "holiday_pay",
            }
        }
    )

    month: str = Field(..., description="The month, YYYY-MM.")
    income: MoneyNumber | None = Field(
        ..., description="Money received; null when a currency in the month has no rate (#1581)."
    )
    spent: MoneyNumber | None = Field(
        ..., description="Money out; null when a currency in the month has no rate (#1581)."
    )
    over: MoneyNumber | None = Field(
        ...,
        description="Income minus spent; negative is a shortfall. Null when either side is withheld.",
    )
    income_extra: Literal["holiday_pay", "year_end"] | None = Field(
        ..., description="An extra an incoming payment names in its own words; null when none does."
    )


class InsightsNetWorthPoint(BaseModel):
    """Net worth in one month: the month's last snapshot, or the live figure for the running month."""

    model_config = ConfigDict(json_schema_extra={"example": {"month": "2026-09", "value": 119788.0}})

    month: str = Field(..., description="The month, YYYY-MM.")
    value: MoneyNumber = Field(..., description="Net worth.")
    computed: bool = Field(
        default=False,
        description=(
            "True when the month's point precedes the first stored snapshot and was calculated "
            "from bookings and dated valuations (#1559)."
        ),
    )


class InsightsCashflowSummary(BaseModel):
    """The note under the twelve months of income and spending (brief §8)."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {"kept_months": 9, "widest_month": "2026-05", "short_months": 3, "withheld_months": 0}
        }
    )

    kept_months: int = Field(
        ...,
        description=(
            "How many of the months kept something: income at least spent. A month without a "
            "single row kept nothing (#1581)."
        ),
    )
    widest_month: str | None = Field(
        ..., description="The month that kept the most, YYYY-MM; null when none kept anything."
    )
    short_months: int = Field(
        ..., description="How many fell short: spent more than income, beyond half a cent (#1581)."
    )
    withheld_months: int = Field(
        ...,
        description=(
            "How many hold an amount with no exchange rate, so that their over is null: neither kept "
            "nor short (#1581)."
        ),
    )


class InsightsNetWorthChange(BaseModel):
    """Net worth's change over the twelve months up to the shown month (brief §9)."""

    model_config = ConfigDict(
        json_schema_extra={"example": {"value": 14718.0, "since": "2025-09", "full": True}}
    )

    value: MoneyNumber = Field(..., description="The value at the shown month minus the value at `since`.")
    since: str = Field(..., description="The month compared with, YYYY-MM.")
    full: bool = Field(
        ..., description="True when `since` is twelve months back; false when the series is younger."
    )


class InsightsMonth(BaseModel):
    """Everything the Insights page shows for one calendar month."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "base_currency": "USD",
                "month": "2026-09",
                "months": ["2026-06", "2026-07", "2026-08", "2026-09"],
                "first_steppable": "2026-08",
                "history": "short",
                "has_previous_year": False,
                "figures": {"spent": 3835.4, "income": 4745.0, "over": 909.6},
                "compare": {"prev": None, "yoy": None, "norm": None},
                "categories": [],
                "default_row": ["cat_housing", "cat_groceries"],
                "grid_order": ["cat_housing", "cat_groceries"],
                "findings": [],
                "trip": None,
                "chart_trips": [],
                "slope": None,
                "cashflow": [
                    {"month": "2026-09", "income": 4745.0, "spent": 3835.4, "over": 909.6, "income_extra": None}
                ],
                "cashflow_summary": {"kept_months": 1, "widest_month": "2026-09", "short_months": 0, "withheld_months": 0},
                "net_worth": [{"month": "2026-09", "value": 119788.0}],
                "net_worth_high": {"month": "2026-09", "value": 119788.0},
                "net_worth_change": None,
            }
        }
    )

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    month: str = Field(..., description="The month shown, YYYY-MM, after clamping to the ledger.")
    months: list[str] = Field(
        ...,
        description=(
            "Every calendar month from the ledger's first to the running one; empty without a "
            "ledger."
        ),
    )
    first_steppable: str = Field(
        ...,
        description="The earliest month the stepper reaches: the first with three observed months before it.",
    )
    history: Literal["none", "short", "full"] = Field(
        ..., description="Months before the shown one: fewer than 3, 3 to 11, or 12 and more."
    )
    through_day: int | None = Field(
        default=None,
        description=(
            "While the running month is shown, today's day of the month: the month so far and "
            "every base it is set against count from the 1st to this day, all of a shorter month "
            "(#1568). Null for a past month, which is whole."
        ),
    )
    has_previous_year: bool = Field(
        ..., description="The year before holds spending in the same months."
    )
    figures: InsightsFigures | None = Field(
        ..., description="The shown month's figures; null without a ledger, which has none to give."
    )
    compare: dict[InsightsCompareMode, InsightsCompare | None] = Field(
        ..., description="The month against each base; null where that base does not exist."
    )
    categories: list[InsightsCategory] = Field(
        ..., description="Every expense category with spending in some month, grouped by family."
    )
    earlier_prices: InsightsEarlierPrices | None = Field(
        default=None, description="The prices the thin lines of Over the years are in (#1666)."
    )
    default_row: list[str] = Field(
        ..., description="Up to six category ids: the largest of the running month."
    )
    grid_order: list[str] = Field(
        ...,
        description="Every category id, largest spending of the last calendar year first: the rows of the grid of every month.",
    )
    findings: list[InsightsFinding] = Field(..., description="Up to three findings, in slot order.")
    trip: InsightsTrip | None = Field(..., description="A trip abroad overlapping the shown month.")
    chart_trips: list[InsightsTrip] = Field(
        ...,
        description="Every trip that began in one of the three years the chart marks: named at the month it began.",
    )
    slope: InsightsSlope | None = Field(
        ...,
        description=(
            "Shares against the year before; null without spending in both, or while either "
            "holds an amount with no exchange rate (#1581)."
        ),
    )
    cashflow: list[InsightsCashflowPoint] = Field(
        ..., description="The up-to-twelve months ending at the shown one that the ledger covers."
    )
    net_worth: list[InsightsNetWorthPoint] = Field(
        ..., description="Every month with a snapshot; the running month live."
    )
    cashflow_summary: InsightsCashflowSummary = Field(
        ..., description="How many of the months kept something, and which kept the most."
    )
    net_worth_change: InsightsNetWorthChange | None = Field(
        ..., description="Net worth's change over the twelve months up to the shown month; null without two points."
    )
    net_worth_high: InsightsNetWorthPoint | None = Field(
        ..., description="The highest point of that series."
    )
