"""The dashboard's answers over time: savings goals, income sources, net worth history, category
trends, the insight strip, currency exposure and the annual report.

Split out of `schemas/dashboard.py` so that each file has one owner during the exact-money build
(#1850); `schemas.dashboard` re-exports every name, so an import from there keeps working.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated

from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from app.schemas.base_currency import BASE_CURRENCY_DESCRIPTION, EurNamesKept
from app.schemas.money import Mixed, MoneyNumber, RateNumber, Ratio


class CurrencyExposure(EurNamesKept):
    """Holdings per currency, converted to the base currency (F7)."""

    _eur_names = {"balance_eur": "balance_base"}

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    currency: str = Field(..., description="ISO 4217 currency code of the holding.")
    balance: MoneyNumber | None = Field(
        ...,
        description=(
            "Balance in the native currency; null where an account in it holds a balance that is "
            "no figure or a code that is no ISO 4217 code: the row stays, both figures withheld."
        ),
    )
    balance_base: MoneyNumber | None = Field(
        ...,
        validation_alias=AliasChoices("balance_base", "balance_eur"),
        description="Balance converted to the base currency (`base_currency`); `balance_eur` until #1850.",
    )
    rate: RateNumber = Field(
        ...,
        description=(
            "Euros per one unit of this currency, the rate the conversion starts from: the inverse "
            "of the ECB's quote for a currency, CoinGecko's price for a coin (1.0 for the euro, and a "
            "1.0 placeholder when this currency's own rate is not loaded). On a base "
            "other than the euro the conversion also divides by the base's own rate, so this is then "
            "not the factor that turned `balance` into `balance_base`."
        ),
    )
    rate_is_fallback: bool = Field(
        default=False,
        description=(
            "True when a rate the conversion into the base needs is not loaded: this currency's "
            "own, or the base's own when the base is not the euro (a holding in the base needs "
            "none). `balance_base` is then withheld (null), never estimated."
        ),
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "base_currency": "USD",
                "currency": "USD",
                "balance": 1000.00,
                "balance_base": 1000.00,
                "rate": 0.92,
                "rate_is_fallback": False,
            }
        }
    )


class AnnualMonth(BaseModel):
    """One month in the annual report (F9)."""

    month: int = Field(..., description="Month number, 1 to 12.")
    income: MoneyNumber | None = Field(..., description="Total income for the month, in the base currency. Null when a currency in it has no rate.")
    expenses: MoneyNumber | None = Field(..., description="Total expenses for the month, in the base currency. Null when a currency in it has no rate.")
    net: MoneyNumber | None = Field(..., description="Net result for the month, in the base currency. Null when either side is.")

    model_config = ConfigDict(
        json_schema_extra={"example": {"month": 6, "income": 3200.00, "expenses": 2100.00, "net": 1100.00}}
    )


class AnnualCategory(BaseModel):
    """One category total in the annual report (F9)."""

    category_id: str | None = Field(default=None, description="Identifier of the category, or None for uncategorised.")
    name: str = Field(..., description="Display name of the category.")
    total: MoneyNumber | None = Field(..., description=(
        "Total amount for the category over the year, in the base currency. Null when a currency "
        "in it has no rate."
    ))

    model_config = ConfigDict(
        json_schema_extra={"example": {"category_id": "cat_groceries", "name": "Groceries", "total": 5120.00}}
    )


class AnnualReport(BaseModel):
    """Annual report with month and category breakdown (F9)."""

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    year: int = Field(..., description="Calendar year of the report.")
    total_income: MoneyNumber | None = Field(..., description="Total income for the year, in the base currency. Null when a currency in it has no rate.")
    total_expenses: MoneyNumber | None = Field(..., description="Total expenses for the year, in the base currency. Null when a currency in it has no rate.")
    total_net: MoneyNumber | None = Field(..., description="Net result for the year, in the base currency. Null when either side is.")
    months: list[AnnualMonth] = Field(..., description="Per-month income, expenses and net totals.")
    categories: list[AnnualCategory] = Field(..., description="Per-category totals for the year.")
    # Comparison with the previous year (None when no data is available)
    prev_year_income: MoneyNumber | None = Field(default=None, description="Total income for the previous year, in the base currency; while the year asked is still running, over the same span of the year before.")
    prev_year_expenses: MoneyNumber | None = Field(default=None, description="Total expenses for the previous year, in the base currency; while the year asked is still running, over the same span of the year before.")
    prev_year_net: MoneyNumber | None = Field(default=None, description="Net result for the previous year, in the base currency; while the year asked is still running, over the same span of the year before.")
    # THREE STATES FOR LAST YEAR (#734): absent (no rows at all), measured, or held rows a sum could
    # not be made of. A figure alone cannot tell the first from the last, and a document read a
    # year later cannot ask — so the state travels beside the figures.
    prev_year_has_data: bool = Field(
        default=False,
        description="Whether the previous year holds any transaction in scope. False: the three previous-year figures are absent, not unmeasured.",
    )
    measured_from: int | None = Field(
        default=None, description="First month (1–12) of the report year that holds a transaction; the window the totals were measured over."
    )
    measured_to: int | None = Field(
        default=None, description="Last month (1–12) of the report year that holds a transaction; None with measured_from when the year holds none."
    )
    unconvertible_currencies: list[str] = Field(
        default_factory=list,
        description=(
            "Currencies in this year with no loaded exchange rate. Non-empty exactly when a total "
            "above is null. It replaces a `fx_fallback_used` flag that announced a 1:1 estimate — "
            "wording that ended up printed beside a figure which is null precisely because nothing "
            "was estimated."
        ),
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "base_currency": "USD",
                "year": 2026,
                "total_income": 38400.00,
                "total_expenses": 25200.00,
                "total_net": 13200.00,
                "months": [{"month": 6, "income": 3200.00, "expenses": 2100.00, "net": 1100.00}],
                "categories": [{"category_id": "cat_groceries", "name": "Groceries", "total": 5120.00}],
                "prev_year_income": 36000.00,
                "prev_year_expenses": 24800.00,
                "prev_year_net": 11200.00,
                "flags": [],
            }
        }
    )


class NetWorthHistoryPoint(BaseModel):
    """Data point for the net worth history chart (Sprint W)."""

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    date: Annotated[date, Field(description="Date of the net worth measurement.")]
    balance: MoneyNumber | None = Field(
        ...,
        description=(
            "Net worth on this date, in the base currency. Null when it could not be measured — a held "
            "currency has no exchange rate, or a card's sign was never established. "
            "A null point breaks the line rather than dropping it to zero."
        ),
    )
    computed: bool = Field(
        default=False,
        description=(
            "True for a point before the first stored snapshot, calculated from bookings and "
            "dated valuations (#1559); false for a stored snapshot and for the live figure."
        ),
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "base_currency": "USD",
                "date": "2026-06-01",
                "balance": 51100.00,
            }
        }
    )


class NetWorthEntry(BaseModel):
    """A day on which net worth gained a leg it did not have before.

    Not a movement. The value of an account, holding or asset arriving in the total is
    bookkeeping, and over a window that contains one, a change in net worth is partly a change in
    what is being counted. Surfaces that state growth read this to know when to stop stating it.
    """

    date: Annotated[
        date,
        Field(
            description=(
                "Local calendar day the leg joined the series: its first known day when that "
                "precedes the first stored snapshot, otherwise the first snapshot that holds it."
            )
        ),
    ]
    leg: str = Field(
        ...,
        description=(
            "Which leg gained members: 'account', 'investment', 'crypto', 'asset' or "
            "'liability'. Names the sentence a reader is shown, not the table it came from."
        ),
    )
    count: int = Field(..., description="How many members that leg gained on this day.")

    model_config = ConfigDict(
        json_schema_extra={"example": {"date": "2026-03-12", "leg": "account", "count": 1}}
    )


class CategoryTrendMonth(BaseModel):
    """One month in the category trend (Sprint W)."""

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    month: int = Field(..., description="Month number, 1 to 12.")
    total: MoneyNumber | None = Field(..., description=(
        "Total amount for the category in this month, in the base currency. Null when a currency "
        "in it has no rate."
    ))

    model_config = ConfigDict(
        json_schema_extra={"example": {"base_currency": "USD", "month": 6, "total": 412.30}}
    )


class IncomeSource(BaseModel):
    """One aggregated income source (counterparty) for a given period."""

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    name: str = Field(..., description="Name of the income source or counterparty.")
    total: MoneyNumber | None = Field(..., description=(
        "Total income received from this source, in the base currency. Null when a currency it paid in has no "
        "exchange rate; the row keeps its name and its count, and sorts last."
    ))
    count: int = Field(..., description="Number of transactions from this source.")
    unconvertible_currencies: list[str] = Field(default_factory=list, description=(
        "The currencies behind a null `total` — the reason to print in place of the amount."
    ))

    model_config = ConfigDict(
        json_schema_extra={
            "example": {"base_currency": "USD", "name": "Employer BV", "total": 3200.00, "count": 1}
        }
    )


class SavingsGoal(BaseModel):
    """Progress towards a savings goal with pace advice (gap 14)."""

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    account_id: str = Field(..., description="Identifier of the savings account.")
    name: str = Field(..., description="Display name of the savings goal.")
    current_balance: MoneyNumber | None = Field(..., description=(
        "Current balance of the savings account, in the base currency. Null when the account's "
        "currency has no exchange rate — withheld rather than shown at par."
    ))
    goal: MoneyNumber = Field(..., description="Target amount for the savings goal, in the base currency.")
    progress: Ratio | None = Field(..., description=(
        "Progress towards the goal, as a fraction. Null whenever `current_balance` is: a ring "
        "drawn from an unconvertible balance would read full, which is the one wrong answer "
        "nobody would question."
    ))
    target_date: date | None = Field(default=None, description="Target date to reach the savings goal, if set.")
    months_remaining: int | None = Field(default=None, description="Number of months remaining until the target date.")
    required_monthly: MoneyNumber | None = Field(default=None, description="Monthly amount required to reach the goal on time, in the base currency.")
    recent_monthly_rate: MoneyNumber | None = Field(default=None, description="Recent observed monthly savings rate, in the base currency.")
    projected_completion: date | None = Field(default=None, description=(
        "Projected date the goal will be reached at the current pace. Null below one whole "
        "observed month: a month counts once it has ended and the account was already seen on "
        "its 1st (#1537)."
    ))
    on_track: bool | None = Field(default=None, description="True when the goal is on track to be reached on time.")
    unconvertible_currency: str | None = Field(default=None, description=(
        "The account's currency when it has no exchange rate — the reason to print beside the "
        "withheld balance. Null on every row that could be converted."
    ))

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "base_currency": "USD",
                "account_id": "acc_savings",
                "name": "Emergency Fund",
                "current_balance": 8000.00,
                "goal": 12000.00,
                "progress": 0.667,
                "target_date": "2026-12-31",
                "months_remaining": 6,
                "required_monthly": 666.67,
                "recent_monthly_rate": 500.00,
                "projected_completion": "2027-02-01",
                "on_track": False,
            }
        }
    )


class CategoryTrendMultiItem(BaseModel):
    """One category's 12-month trend (Sprint AA F1)."""

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    category_id: str = Field(..., description="Identifier of the category.")
    category_name: str = Field(..., description="Display name of the category.")
    color: str | None = Field(..., description="Hex colour used to render the category, if set.")
    months: list[MoneyNumber | None] = Field(..., description=(
        "Monthly totals for the year in the base currency; index 0 is January, length always 12. "
        "Null for a month a currency without a rate withholds."
    ))
    observed_from_month: int | None = Field(
        default=None,
        description=(
            "The first month of this year the LEDGER covers, 1-12, or null when it covers the "
            "whole year. It separates two zeros that look alike: a month in which nothing was "
            "spent, which is a fact about the reader, and a month before any transaction existed, "
            "which is a fact about the installation. A ribbon that draws them the same way tells "
            "somebody three days in that they spent nothing for eleven months. Read once for the "
            "whole answer and repeated on every row, because it is a property of the ledger and "
            "two rows may not disagree about when the history began."
        ),
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "base_currency": "USD",
                "category_id": "cat_groceries",
                "category_name": "Groceries",
                "color": "#22c55e",
                "months": [430.0, 410.0, 445.0, 420.0, 460.0, 412.3, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
                "observed_from_month": None,
            }
        }
    )


class DashboardInsight(BaseModel):
    """A natural-language insight derived from transaction data (Sprint AA F2)."""

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    id: str = Field(..., description="Stable identifier of the insight.")
    type: str = Field(..., description="Insight type: avg_deviation, salary_delay, large_debit, positive_month or merchant_spike.")
    text: str = Field(..., description="Natural-language insight text.")
    severity: str = Field(..., description="Severity of the insight: info, warning or positive.")
    value: Mixed | None = Field(default=None, description=(
        "Numeric value associated with the insight, if any: an amount in the base currency, a "
        "ratio or a count, by type."
    ))
    params: dict[str, str | Mixed | int] | None = Field(default=None, description=(
        "Structured parameters backing the insight text; an amount among them is in the base "
        "currency."
    ))

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "base_currency": "USD",
                "id": "insight_large_debit",
                "type": "large_debit",
                "text": "A large debit of 1,200.00 was booked this month.",
                "severity": "warning",
                "value": -1200.00,
                "params": {"amount": -1200.00, "merchant": "Landlord"},
            }
        }
    )
