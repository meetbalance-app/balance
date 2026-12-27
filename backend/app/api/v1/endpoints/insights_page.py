"""The Insights page (the designer's brief of 25 September 2026): one calendar month with every
figure worked out on the server — see `services/insights_page.py`."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db
from app.schemas.insights_page import InsightsMonth
from app.schemas.insights_years import InsightsYears, InsightsYearsLens, InsightsYearsSlope
from app.services import insights_page, insights_years

router = APIRouter()


@router.get(
    "/month",
    response_model=InsightsMonth,
    summary="One month of the Insights page",
    description=(
        "The shown month's spending, income and what was left, against the month before, the same "
        "month a year earlier and the reader's normal; every expense category's monthly series "
        "with its normal and band; up to three findings; a trip abroad; the shares of spending "
        "against the year before; twelve months of income and spending; and net worth per month. "
        "Scope: the dashboard's cashflow. A month outside the ledger is clamped to it."
    ),
)
async def read_month(
    m: str | None = Query(
        default=None,
        pattern=r"^\d{4}-(0[1-9]|1[0-2])$",
        description="The calendar month to show, YYYY-MM. Omitted: the running month.",
    ),
    db: AsyncSession = Depends(get_db),
) -> InsightsMonth:
    return InsightsMonth.model_validate(await insights_page.build_month(db, m))


@router.get(
    "/years",
    response_model=InsightsYears,
    summary="Where the money goes, over the years",
    description=(
        "One view of the table 'Where your money goes' (#1663): every expense category's spending "
        "per year (or per month of one year, or as a share of income), each cell with its figure "
        "in prices of now and its colour against its own row. Scope: the dashboard's cashflow."
    ),
)
async def read_years(
    lens: InsightsYearsLens = Query(default="year", description="year, month or income."),
    end: int | None = Query(
        default=None,
        ge=1900,
        le=2200,
        description="The window's last year, or the year shown in the month lens. Omitted: the latest.",
    ),
    db: AsyncSession = Depends(get_db),
) -> InsightsYears:
    return InsightsYears.model_validate(await insights_years.build_years(db, lens, end))


@router.get(
    "/slope",
    response_model=InsightsYearsSlope | None,
    summary="How it shifts: shares of spending in two years",
    description=(
        "Each expense category's share of everything spent in two years (#1664): the two asked, or "
        "by default the first full year in the latest window of the table and the last full year. "
        "The running year counts to today. Null without two years to compare. Scope: the "
        "dashboard's cashflow."
    ),
)
async def read_slope(
    from_year: int | None = Query(default=None, ge=1900, le=2200, description="One year."),
    to_year: int | None = Query(default=None, ge=1900, le=2200, description="The other year."),
    db: AsyncSession = Depends(get_db),
) -> InsightsYearsSlope | None:
    slope = await insights_years.build_slope(db, from_year, to_year)
    return None if slope is None else InsightsYearsSlope.model_validate(slope)
