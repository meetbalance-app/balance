"""Wire shape of Insights over the years, `GET /api/v1/insights/years` (#1663, the designer's answer
to #1662, section 4).

One view of the table "Where your money goes": a lens and a window. Every figure is worked out on
the server; the page formats and positions. An amount is `Money` in the installation's base
(`base_currency`), sent as a number with the base's decimals (`MoneyNumber`); the income lens and
the savings rate are percentages. A figure a missing exchange rate made unanswerable arrives as null.
A report's block holds the table as JSON and is read back here (`ReportResolvedWidget.years`), so a
figure in prices of now takes that copy's number too (`AmountNumber`).
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.base_currency import BASE_CURRENCY_DESCRIPTION
from app.schemas.money import AmountNumber, MoneyNumber, Ratio

InsightsYearsLens = Literal["year", "income", "month"]
InsightsFootKind = Literal["spent", "income", "over", "savings_rate"]


class InsightsYearsCell(BaseModel):
    """One cell of the table: a category in one year, or in one month of the year shown."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "exists": True, "empty": False, "shown": 6480.0, "real": 7012.3,
                "deviation": 0.08, "step": 1, "running": False, "partial": False,
            }
        }
    )

    exists: bool = Field(
        ..., description="False for a month before the ledger or after today: the cell is blank."
    )
    empty: bool = Field(
        ..., description="Nothing spent in it: the page shows a dash, and no colour."
    )
    shown: MoneyNumber | Ratio | None = Field(
        ...,
        description="The figure as spent — or, in the income lens, the share of the year's income, percent.",
    )
    real: MoneyNumber | AmountNumber | None = Field(
        ...,
        description="The figure in the prices of the latest month; null in the income lens and where no price index reaches.",
    )
    deviation: Ratio | None = Field(
        ...,
        description="How far the cell lies from its base, as a fraction, in prices of now; null when it is not compared.",
    )
    step: int | None = Field(
        ...,
        description="The colour: 0 within 3 %, 1 or -1 up to 12 %, 2 or -2 beyond; null when not coloured.",
    )
    running: bool = Field(
        ..., description="The running year (or month): shown muted, never coloured."
    )
    partial: bool = Field(
        ...,
        description="The ledger's half first year (or a month of it): shown muted, never coloured.",
    )


class InsightsYearsSparkPoint(BaseModel):
    """One full year on a row's sparkline."""

    model_config = ConfigDict(json_schema_extra={"example": {"year": 2023, "value": 7012.3}})

    year: int = Field(..., description="The year.")
    value: MoneyNumber | Ratio = Field(
        ..., description="What the row cost that year in prices of now; a share of income, percent, in the income lens."
    )


class InsightsYearsRow(BaseModel):
    """One row: a category, or Other (the categories past the seventh, summed)."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "cat_groceries", "name": "Groceries", "family_id": "cat_daily",
                "family_name": "Daily", "cells": [], "spark": [],
            }
        }
    )

    id: str = Field(..., description="The category's id, or `rest` for Other.")
    name: str | None = Field(..., description="The category's stored name; null for Other.")
    family_id: str | None = Field(..., description="Its family: the parent, or itself when a root.")
    family_name: str | None = Field(..., description="The family's stored name.")
    cells: list[InsightsYearsCell] = Field(..., description="One per column, in column order.")
    spark: list[InsightsYearsSparkPoint] = Field(..., description="Every full year, oldest first.")


class InsightsYearsFootCell(BaseModel):
    """One cell of a row under the table, never coloured."""

    model_config = ConfigDict(json_schema_extra={"example": {"shown": 41200.0, "real": 44600.0}})

    shown: MoneyNumber | Ratio | None = Field(
        ..., description="The figure; percent for the savings rate and in the income lens."
    )
    real: MoneyNumber | AmountNumber | None = Field(
        ..., description="The figure in prices of now; null for a percentage or where no index reaches."
    )


class InsightsYearsNav(BaseModel):
    """Where the arrows lead."""

    model_config = ConfigDict(json_schema_extra={"example": {"prev": 2019, "next": None}})

    prev: int | None = Field(..., description="The window's last year (or the year) one step back.")
    next: int | None = Field(..., description="The same one step forward; null at the latest.")


class InsightsYearsPrices(BaseModel):
    """The button "In prices of {year}"."""

    model_config = ConfigDict(json_schema_extra={"example": {"year": 2026, "available": True}})

    year: int = Field(..., description="The running year, the prices the button shows.")
    available: bool = Field(
        ..., description="A price index exists for the reader's country; without one the button is off."
    )
    through: str | None = Field(
        default=None,
        description=(
            "The last month the index holds (YYYY-MM) when the running month is past it: the months "
            "after it count at its value (#1984). Null when it reaches the running month, or without one."
        ),
    )


class InsightsYearsSlopeShare(BaseModel):
    """One category's share of a year's spending, in both years."""

    model_config = ConfigDict(
        json_schema_extra={"example": {"category_id": "cat_groceries", "previous": 18.4, "current": 21.0}}
    )

    category_id: str = Field(..., description="The category's id.")
    previous: Ratio = Field(..., description="Its share of the earlier year's spending, percent.")
    current: Ratio = Field(..., description="Its share of the later year's spending, percent.")


class InsightsYearsSlope(BaseModel):
    """"How it shifts" (section 5): each category's share of spending in two years."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "year": 2025, "previous_year": 2019, "previous_from": None, "through_month": 12,
                "running": False, "shares": [],
            }
        }
    )

    year: int = Field(..., description="The later year.")
    previous_year: int = Field(..., description="The earlier year.")
    previous_from: int | None = Field(
        ...,
        description="The earlier year's first month counted (1-12) when it is the ledger's half first year; null for a whole year.",
    )
    through_month: int = Field(
        ..., description="The later year's months counted: 12, or today's month for the running year."
    )
    running: bool = Field(..., description="The later year is the running one, counted to today.")
    shares: list[InsightsYearsSlopeShare] = Field(
        ..., description="Every expense category spent on in either year, largest share now first."
    )


class InsightsYears(BaseModel):
    """One view of the table "Where your money goes"."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "base_currency": "USD",
                "lens": "year", "years": [2019, 2020, 2021, 2022, 2023, 2024, 2025, 2026],
                "full_years": [2019, 2020, 2021, 2022, 2023, 2024, 2025], "running_year": 2026,
                "through_month": 9, "partial_year": None, "partial_from": None,
                "columns": [2019, 2020, 2021, 2022, 2023, 2024, 2025, 2026],
                "window": [2019, 2020, 2021, 2022, 2023, 2024, 2025, 2026], "shown_year": None,
                "nav": {"prev": None, "next": None}, "colour": True,
                "prices": {"year": 2026, "available": True}, "rows": [], "all_rows": [], "foot": {},
            }
        }
    )

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    lens: InsightsYearsLens = Field(..., description="Per year, per month, or as a share of income.")
    years: list[int] = Field(..., description="Every year from the ledger's first to the running one.")
    full_years: list[int] = Field(
        ..., description="The years that have ended and that the ledger reaches from 1 January."
    )
    running_year: int = Field(..., description="The year we are in.")
    through_month: int = Field(..., description="The running year's months so far.")
    partial_year: int | None = Field(
        ..., description="The ledger's first year when it began after 1 January and has ended; null otherwise."
    )
    partial_from: int | None = Field(
        ..., description="That year's first month (1-12), the month of the first booking; null without one."
    )
    columns: list[int] = Field(
        ..., description="The years in view, or the months 1 to 12 in the month lens."
    )
    window: list[int] = Field(..., description="The years in view; empty in the month lens.")
    shown_year: int | None = Field(..., description="The year shown in the month lens; null otherwise.")
    nav: InsightsYearsNav = Field(..., description="The arrows beside the range.")
    colour: bool = Field(
        ..., description="Two full years or more: cells are compared and coloured; otherwise none is."
    )
    prices: InsightsYearsPrices = Field(..., description="The prices button.")
    rows: list[InsightsYearsRow] = Field(
        ..., description="The seven largest of the last full year, then Other when there are more."
    )
    all_rows: list[InsightsYearsRow] = Field(
        ..., description="Every category, largest first: the list behind 'All N categories'."
    )
    foot: dict[InsightsFootKind, list[InsightsYearsFootCell]] = Field(
        ...,
        description="Out, In, Over and the savings rate per column; Out and Over as a share in the income lens.",
    )
