from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field

# SOME CLASSES MOVED OUT so that each file has one owner during the exact-money build (#1850): the
# alerts to `alert.py`, the copilot's insight feed to `insight_feed.py`, the answers over time to
# `dashboard_trends.py`. The `X as X` imports below re-export them, so every import from this module
# keeps working.
from app.schemas.alert import Alert as Alert
from app.schemas.alert import AlertKind as AlertKind
from app.schemas.alert import AlertSeverity as AlertSeverity
from app.schemas.base_currency import BASE_CURRENCY_DESCRIPTION, EurNamesKept
from app.schemas.dashboard_trends import AnnualCategory as AnnualCategory
from app.schemas.dashboard_trends import AnnualMonth as AnnualMonth
from app.schemas.dashboard_trends import AnnualReport as AnnualReport
from app.schemas.dashboard_trends import CategoryTrendMonth as CategoryTrendMonth
from app.schemas.dashboard_trends import CategoryTrendMultiItem as CategoryTrendMultiItem
from app.schemas.dashboard_trends import CurrencyExposure as CurrencyExposure
from app.schemas.dashboard_trends import DashboardInsight as DashboardInsight
from app.schemas.dashboard_trends import IncomeSource as IncomeSource
from app.schemas.dashboard_trends import NetWorthEntry as NetWorthEntry
from app.schemas.dashboard_trends import NetWorthHistoryPoint as NetWorthHistoryPoint
from app.schemas.dashboard_trends import SavingsGoal as SavingsGoal
from app.schemas.figure_trace import DerivationTrace, FigureTrace
from app.schemas.insight_feed import Insight as Insight
from app.schemas.insight_feed import InsightKind as InsightKind
from app.schemas.insight_feed import InsightSeverity as InsightSeverity
from app.schemas.money import Mixed, MoneyNumber, Ratio, Score

# ── Sync Status ───────────────────────────────────────────────────────────────

TokenStatus = Literal["ok", "warning", "expired"]


class SyncStatus(BaseModel):
    """Current synchronisation state for GET /api/v1/sync/status."""

    status: TokenStatus = Field(..., description="Consent/token health: ok, warning (expiring soon) or expired.")
    days_until_expiry: int | None = Field(default=None, description="Days remaining before the bank consent expires.")
    expiry_date: date | None = Field(default=None, description="Date on which the bank consent expires.")
    reauth_url: str | None = Field(default=None, description="URL to re-authorise the bank consent when expired.")
    last_sync_at: datetime | None = Field(default=None, description="Timestamp of the most recent completed sync.")
    accounts_synced: int = Field(default=0, description="Number of accounts successfully synced in the last run.")
    is_syncing: bool = Field(default=False, description="True while a sync is currently in progress.")
    phase: str | None = Field(default=None, description="Current sync phase identifier (e.g. balances, transactions).")
    progress_message: str | None = Field(default=None, description="Human-readable progress message for the running sync.")
    current_account_id: str | None = Field(default=None, description="Identifier of the account currently being synced.")
    current_account_name: str | None = Field(default=None, description="Display name of the account currently being synced.")
    current_date_from: date | None = Field(default=None, description="Start date of the transaction window being fetched.")
    current_date_to: date | None = Field(default=None, description="End date of the transaction window being fetched.")
    accounts_total: int = Field(default=0, description="Total number of accounts to sync in the current run.")
    current_account_index: int | None = Field(
        default=None,
        description="1-based position of the account being synced while transactions are fetched — the counter the menu row shows and the fraction its groove fills to (#1195); null outside that phase.",
    )
    transactions_synced: int = Field(default=0, description="Number of transactions imported in the current run.")
    marked_duplicate: int = Field(
        default=0,
        description="Rows the current run hid as probably the same booking as an imported or hand-typed row (#1455): marked as its duplicate, reversibly, never dropped.",
    )
    last_error: str | None = Field(default=None, description="Last top-level sync error message, if any.")
    last_success_at: datetime | None = Field(
        default=None,
        description="The newest sync that actually fetched an account, read from the ledger's own record — survives a restart, never advances on a round that failed, and is null on an install no bank has ever synced (#1296).",
    )
    last_attempt_failed_at: datetime | None = Field(
        default=None,
        description="When the most recent attempt ran, if it failed and no success came after it; null otherwise.",
    )
    last_attempt_error: str | None = Field(
        default=None, description="The error that most recent failed attempt left, when there is one."
    )
    # Per-account errors from the last sync attempt (account_id → message).
    # Reset on every new trigger; only populated for accounts that failed
    # during the current/previous cycle.
    account_errors: dict[str, str] = Field(
        default={}, description="Per-account error messages from the last sync attempt (account_id → message)."
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "status": "ok",
                "days_until_expiry": 42,
                "expiry_date": "2026-08-01",
                "reauth_url": None,
                "last_sync_at": "2026-06-19T08:30:00",
                "accounts_synced": 3,
                "is_syncing": False,
                "phase": None,
                "progress_message": None,
                "current_account_id": None,
                "current_account_name": None,
                "current_date_from": None,
                "current_date_to": None,
                "accounts_total": 3,
                "current_account_index": 2,
                "transactions_synced": 128,
                "last_error": None,
                "account_errors": {},
            }
        }
    )


# ── Dashboard KPIs ────────────────────────────────────────────────────────────




class DashboardSummary(BaseModel):
    """Aggregated KPIs for the dashboard hero section."""

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    net_worth: MoneyNumber | None = Field(..., description="Total net worth across all accounts and investments, in the base currency. None when a currency held here has no exchange rate: the figure is withheld, never estimated 1:1.")
    net_worth_delta_month: MoneyNumber | None = Field(..., description="Change in net worth over the current month, in the base currency. None when a currency held here has no exchange rate: the figure is withheld, never estimated 1:1.")
    net_worth_delta_pct: float | None = Field(default=None, description="Net worth change over the current month, as a percentage.")
    entry_in_period: bool = Field(
        default=False,
        description=(
            "A net-worth leg — an account, investment, wallet, asset or liability — was recorded "
            "for the FIRST time inside this period, so the delta above is partly an entry rather "
            "than a movement. Net worth jumping by the value of a house on the day the house was "
            "typed in is arithmetically right and reads as growth that did not happen; the card "
            "drops its percentage when this is true. Named for the fact and not for the table: "
            "it read `manual_asset_valuations` alone, which left the other four legs silent."
        ),
    )
    total_income_month: MoneyNumber | None = Field(..., description="Total income for the current month, in the base currency. None when a currency held here has no exchange rate: the figure is withheld, never estimated 1:1.")
    total_expenses_month: MoneyNumber | None = Field(..., description="Total expenses for the current month, in the base currency. None when a currency held here has no exchange rate: the figure is withheld, never estimated 1:1.")
    cashflow_month: MoneyNumber | None = Field(..., description="Net cashflow (income minus expenses) for the current month, in the base currency. None when a currency held here has no exchange rate: the figure is withheld, never estimated 1:1.")
    investments_total: MoneyNumber | None = Field(..., description="Total current value of active investments, each currency's total converted once into the base currency. None when a currency held here has no exchange rate: the figure is withheld, never estimated 1:1.")
    accounts_balance_savings: MoneyNumber | None = Field(
        default=None,
        description=(
            "Base-currency total of the active accounts typed as savings. The complement of "
            "`accounts_balance_non_savings`; the two add up to `accounts_balance_total` exactly, "
            "because all three come from ONE walk over the same rows (account_balances), the same "
            "walk the net-worth trace's `sum_accounts` step is built from. None when a currency "
            "held here has no exchange rate, or a card's sign was never established."
        ),
    )
    accounts_balance_non_savings: MoneyNumber | None = Field(
        default=None,
        description=(
            "Base-currency total of every other active account -- current accounts, cards, and accounts "
            "with no kind set. UNTYPED ACCOUNTS LAND HERE ON PURPOSE: the two halves are "
            "complements rather than two filters, so an account whose kind is NULL cannot fall "
            "out of both and make them silently fail to add up. None on the same conditions as "
            "its complement."
        ),
    )
    accounts_balance_total: MoneyNumber | None = Field(
        default=None,
        description=(
            "Base-currency total of every active account balance -- what is sitting on the reader's "
            "accounts, without investments or manual assets. Lifted from the net-worth trace's "
            "own `sum_accounts` step, so it is the same figure the headline is built from, not a "
            "second sum of the same rows. None when the trace is unavailable."
        ),
    )
    # When TrueFlow is active, these exclude internal transfers
    exclude_internal: bool = Field(..., description="True when internal transfers are excluded from the figures.")
    left_out_bookings: int = Field(
        default=0,
        description=(
            "Bookings in the period that the reader left out of the totals on their own (#604) and that "
            "would otherwise count here — a booking whose whole category is excluded is not in it, "
            "because the category already says so. The eye on the income figure names it."
        ),
    )
    # Year-over-year deltas (only present when compare=yoy)
    yoy_income: MoneyNumber | None = Field(default=None, description="Year-over-year change in income, in the base currency.")
    yoy_expenses: MoneyNumber | None = Field(default=None, description="Year-over-year change in expenses, in the base currency.")
    yoy_cashflow: MoneyNumber | None = Field(default=None, description="Year-over-year change in net cashflow, in the base currency.")
    yoy_net_worth_delta: MoneyNumber | None = Field(default=None, description="Year-over-year change in net worth delta, in the base currency.")
    net_worth_as_of: date | None = Field(
        default=None,
        description=(
            "The date the net_worth figure actually represents: the period end, today for a "
            "period still running, or, when the period end falls in a gap between stored "
            "snapshots, the day of the last snapshot before it. Clients should label the figure "
            "with this date whenever it differs."
        ),
    )
    net_worth_computed: bool = Field(
        default=False,
        description=(
            "True when net_worth was calculated from bookings and dated valuations, because its "
            "day precedes the first stored snapshot (#1559). Each part counts from the first day "
            "its value is known; net_worth_unknown_legs names the parts not known yet."
        ),
    )
    net_worth_unknown_legs: list[str] = Field(
        default_factory=list,
        description=(
            "On a computed net_worth, the legs with a part whose value was not known yet on that "
            "day, so the figure does not count them: 'account', 'investment', 'crypto', 'asset' "
            "or 'liability'. Empty otherwise."
        ),
    )
    net_worth_late_entry: bool = Field(
        default=False,
        description=(
            "True when net_worth is a stored snapshot plus the late entry: a part created after "
            "that day whose value on it was already known (#1559), or a closed account the snapshot "
            "missed on a day up to its closing day (#2164). Clients say the figure is the one for "
            "that date plus what was entered later. False on a computed or a live figure."
        ),
    )
    net_worth_less_hidden: bool = Field(
        default=False,
        description=(
            "True when net_worth is a stored snapshot less an account the reader has hidden since, "
            "at its value that day (#1743): the snapshot held it, and a hidden account counts "
            "nowhere. Clients then do not call the figure the one recorded on that date. False on "
            "a computed or a live figure."
        ),
    )
    net_worth_delta_since: date | None = Field(
        default=None,
        description=(
            "The date the STARTING stand of net_worth_delta_month is true on — the other end of "
            "the comparison, which net_worth_as_of gives only one side of. Normally the day "
            "before the period start; earlier when no snapshot exists for that day. Clients show "
            "it only when it differs from the period start, because a delta labelled 'this "
            "month' whose baseline is older than the month is a change over an unstated span. "
            "Null when no starting figure exists."
        ),
    )
    net_worth_trace: FigureTrace | None = Field(
        default=None,
        description=(
            "Computation trace for 'net_worth': how the figure was derived (ordered steps that "
            "reconcile to it) and any self-declared degraded conditions. Present for the live "
            "headline; null for historical figures."
        ),
    )
    income_trace: FigureTrace | None = Field(
        default=None,
        description=(
            "Computation trace for 'total_income_month': per-currency steps that reconcile to the "
            "income figure, plus any self-declared degraded conditions."
        ),
    )
    expense_trace: FigureTrace | None = Field(
        default=None,
        description=(
            "Computation trace for 'total_expenses_month': per-currency steps that reconcile to the "
            "expenses figure, plus any self-declared degraded conditions."
        ),
    )
    cashflow_trace: FigureTrace | None = Field(
        default=None,
        description=(
            "Computation trace for 'cashflow_month': two signed steps (income minus expenses) that "
            "reconcile to net cashflow, plus any self-declared degraded conditions."
        ),
    )
    investments_total_trace: FigureTrace | None = Field(
        default=None,
        description=(
            "Computation trace for 'investments_total': per-currency steps that reconcile to the "
            "active-investments total, plus any self-declared degraded conditions."
        ),
    )
    fx_estimate_currencies: list[str] = Field(
        default_factory=list,
        description=(
            "Currencies held in this install that no exact figure converts: no ECB quote and no "
            "coin price (a rate typed in by hand converts none). Every figure that holds one of "
            "them is withheld, never estimated 1:1, and this list names the currency that stopped "
            "it. A GLOBAL statement on purpose, so a surface that withholds a figure need not say "
            "why on its own. Empty when every held currency converts."
        ),
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "base_currency": "USD",
                "net_worth": 52340.18,
                "net_worth_delta_month": 1240.50,
                "net_worth_delta_pct": 2.43,
                "total_income_month": 3200.00,
                "total_expenses_month": 1959.50,
                "cashflow_month": 1240.50,
                "investments_total": 18500.00,
                "exclude_internal": True,
                "yoy_income": 150.00,
                "yoy_expenses": -80.00,
                "yoy_cashflow": 230.00,
                "yoy_net_worth_delta": 410.00,
                "net_worth_trace": {
                    "figure_id": "dashboard.net_worth",
                    "result": 52340.18,
                    "currency": "USD",
                    "computed_at": "2026-07-20T09:30:00",
                    "spec_version": "net_worth.v1",
                    "side": "server",
                    "steps": [
                        {
                            "op": "sum_accounts",
                            "label": "Sum of 3 active account balances",
                            "result": 52340.18,
                            "count": 3,
                            "currency": "USD",
                            "detail": None,
                        }
                    ],
                    "flags": [],
                },
            }
        }
    )


class NetWorthPoint(BaseModel):
    """A single data point for the net worth area chart."""

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    date: Annotated[date, Field(description="Date of the net worth measurement.")]
    balance: MoneyNumber | None = Field(
        ...,
        description=(
            "Net worth on this date, in the base currency. Null when it could not be measured — a held "
            "currency has no exchange rate. A null is an absence and must be drawn as one: "
            "never as 0, which is a real balance."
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
        json_schema_extra={"example": {"base_currency": "USD", "date": "2026-06-01", "balance": 51100.00}}
    )


class CashflowPoint(BaseModel):
    """A single monthly data point for the cashflow bar chart."""

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    month: str = Field(..., description="Month in ISO format YYYY-MM, e.g. 2026-05.")
    income: MoneyNumber | None = Field(
        ...,
        description=(
            "Total income for the month, in the base currency. Null when a currency in that month has no "
            "exchange rate, so the month is unanswerable rather than empty."
        ),
    )
    expenses: MoneyNumber | None = Field(
        ...,
        description=(
            "Total expenses for the month, in the base currency. Null when a currency in that month has no "
            "exchange rate, so the month is unanswerable rather than empty."
        ),
    )
    net: MoneyNumber | None = Field(
        ...,
        description=(
            "Net cashflow (income minus expenses) for the month, in the base currency. Null when either "
            "operand is — a difference is only as answerable as the two figures it subtracts."
        ),
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "base_currency": "USD", "month": "2026-05", "income": 3200.00, "expenses": 2100.00,
                "net": 1100.00,
            }
        }
    )


class DailySpendDay(BaseModel):
    """One day's expense total for the spending-pulse heatmap."""

    day: date = Field(..., description="The booking date, the date the period and the Expenses KPI count on.")
    total: MoneyNumber | None = Field(
        ...,
        description=(
            "Sum of expense amounts (absolute) on this day, in the base currency. None when an amount on this day "
            "is in a currency with no exchange rate: the day is withheld, not zero."
        ),
    )
    count: int = Field(..., description="Number of expense transactions on this day.")

    model_config = ConfigDict(
        json_schema_extra={"example": {"day": "2026-06-12", "total": 84.50, "count": 3}}
    )


class DailySpendResponse(BaseModel):
    """Per-day expense totals for the spending-pulse heatmap (server-aggregated, so the client
    doesn't fetch the full transaction list just to sum it per day)."""

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    days: list[DailySpendDay] = Field(
        ..., description="Days with at least one expense in the period (days with no spend are omitted)."
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {"base_currency": "USD", "days": [{"day": "2026-06-12", "total": 84.50, "count": 3}]}
        }
    )


class CategoryBreakdown(BaseModel):
    """A single slice for the category donut chart."""

    category_id: str = Field(..., description="Identifier of the category.")
    category_name: str = Field(..., description="Display name of the category.")
    color: str | None = Field(..., description="Hex colour used to render the category, if set.")
    icon: str | None = Field(..., description="Icon name used to render the category, if set.")
    total: MoneyNumber | None = Field(..., description="Total amount spent in this category over the period, in the base currency; null when a currency in it has no exchange rate.")
    percentage: float | None = Field(..., description="Share of total spending this category represents, as a percentage; null when a figure is withheld (no exchange rate).")
    budget: MoneyNumber = Field(..., description="Configured budget for this category, in the base currency.")
    budget_used_pct: float | None = Field(..., description="Percentage of the budget used so far (this category's OWN directly-assigned spend ÷ its budget); null when a figure is withheld (no exchange rate).")
    budget_used_pct_rollup: float | None = Field(
        default=0.0,
        description=(
            "Percentage of the budget used across the whole subtree: (own + all child-category spend) "
            "÷ this category's budget. Equals budget_used_pct for a standalone category or a child; "
            "larger for a parent whose children carry spend. The canonical 'over budget' signal — the "
            "per-row budget_used_pct understates a parent whose budget is meant to cover its children. "
            "null when a figure is withheld (no exchange rate)."
        ),
    )
    board_spent: MoneyNumber | None = Field(
        default=None,
        description=(
            "What the envelope board counts as spent in this category over the period (its branch, "
            "refunds netted, splits followed), in the base currency; null for a category without a "
            "budget, and null when a figure is withheld (no exchange rate)."
        ),
    )
    board_budget: MoneyNumber | None = Field(
        default=None,
        description=(
            "What the envelope board lets this category spend over the period: the carry-in of its "
            "first month plus every month's assignment, in the base currency; null for a category "
            "without a budget, and null when a figure is withheld (no exchange rate)."
        ),
    )
    # Pace: share of the budget period elapsed (expected spend at linear rate).
    # Independent of the budget amount; 0 when no budget is set.
    expected_pct: float = Field(default=0.0, description="Share of the budget period elapsed (expected spend at a linear rate); 0 when no budget is set.")
    parent_id: str | None = Field(default=None, description="Identifier of the parent category, if this is a subcategory.")
    # Historical monthly average (expenses only, excluding current period).
    # Projected end-of-period total (spending velocity × remaining days, AB U8).
    # None when pace_pct is 0 or 100 (period is closed or not started).
    projected_total: MoneyNumber | None = Field(default=None, description="Projected end-of-period total based on spending velocity; None when the period is closed or not started.")
    # Effective budget including rollover from previous month (AB F6).
    # Equal to budget when rollover is disabled for this category.
    effective_budget: MoneyNumber | None = Field(default=None, description="Budget including rollover from the previous month; equals budget when rollover is disabled.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "category_id": "cat_groceries",
                "category_name": "Groceries",
                "color": "#22c55e",
                "icon": "shopping-cart",
                "total": 412.30,
                "percentage": 18.5,
                "budget": 500.00,
                "budget_used_pct": 82.46,
                "expected_pct": 63.3,
                "parent_id": None,
                "projected_total": 650.00,
                "effective_budget": 520.00,
            }
        }
    )


class CategoryBreakdownResponse(BaseModel):
    """Category spending breakdown together with its reconciling total.

    ``items`` are the categorized slices (unchanged from the flat list callers used before).
    ``total_spend`` is the period's full expenses — the same figure as
    ``DashboardSummary.total_expenses_month``, except where a split crosses a category left out of
    the totals, which the slices and ``total_spend`` leave out per part and the KPI by the category
    the row is filed under (#1707); ``grand_total`` is the categorized portion and
    ``uncategorized_total`` the remainder, so ``grand_total + uncategorized_total == total_spend``.
    The donut and cashflow waterfall render the categorized slices plus an explicit "Uncategorized"
    slice/bar (from ``uncategorized_total``) so both surfaces reconcile exactly to the KPI Expenses,
    closing the "two expenses numbers on one dashboard" gap (R1).
    """

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    items: list[CategoryBreakdown] = Field(..., description="Categorized spending slices for the period.")
    grand_total: MoneyNumber | None = Field(..., description="Sum of the categorized slices, in the base currency (the canonical categorized total); null when a slice is withheld.")
    uncategorized_total: MoneyNumber | None = Field(..., description="Spend not attributed to any category, in the base currency (total_spend minus grand_total); null when either is withheld.")
    total_spend: MoneyNumber | None = Field(..., description="Full period expenses in the base currency, counted per split part; equals DashboardSummary.total_expenses_month unless a split crosses a category left out of the totals. Null when a currency in it has no exchange rate.")
    total_spend_trace: FigureTrace | None = Field(
        default=None,
        description=(
            "Computation trace for 'total_spend': signed steps (categorized plus uncategorized) that "
            "reconcile to the period's KPI Expenses."
        ),
    )
    # `budget_total`, `budgeted_spent_total` and their traces left this response with #1255: the
    # dashboard's Budgets card reads the envelope board's rows and foot, and nothing else read them.

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "base_currency": "USD",
                "items": [],
                "grand_total": 1959.50,
                "uncategorized_total": 120.00,
                "total_spend": 2079.50,
                "total_spend_trace": None,
            }
        }
    )


class SalaryPeriodPoint(BaseModel):
    """One financial month (salary cycle) for the period selector."""

    key: str = Field(..., description="Anchor month in YYYY-MM format.")
    anchor: date = Field(..., description="Effective salary day marking the start of the period.")
    from_date: date = Field(..., description="Start date of the financial month.")
    to_date: date = Field(..., description="End date of the financial month.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "key": "2026-06",
                "anchor": "2026-06-24",
                "from_date": "2026-06-24",
                "to_date": "2026-07-23",
            }
        }
    )


class SalaryDetection(BaseModel):
    """Auto-detected salary anchor used by the salary-cycle feature."""

    auto: bool = Field(
        ..., description="Whether the salary day is auto-derived (True) or pinned manually (False)."
    )
    detected: bool = Field(
        ..., description="True when a recurring salary pattern was found with enough history."
    )
    detected_day: int | None = Field(
        None, description="Auto-detected day-of-month of the salary, or null when not detected."
    )
    months_observed: int = Field(
        ..., description="Distinct months with a salary deposit in the lookback window."
    )
    effective_day: int = Field(
        ..., description="Salary day actually in effect (detected when auto, otherwise the manual value)."
    )
    effective_window: int = Field(
        ..., description="Tolerance window (days) actually in effect around the salary day."
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "auto": True,
                "detected": True,
                "detected_day": 24,
                "months_observed": 7,
                "effective_day": 24,
                "effective_window": 7,
            }
        }
    )


RecurringCadence = Literal["weekly", "monthly", "quarterly", "yearly", "unknown"]
# A credit every two weeks (#1829) and one twice a month on fixed days (#1863) are cadences of the
# income side only; the bills never have them.
RecurringIncomeCadence = Literal["weekly", "biweekly", "semimonthly", "fourweekly", "monthly", "quarterly", "yearly"]
SubscriptionStatus = Literal["active", "paused", "pending_cancel", "canceled"]
SubscriptionBillingCycle = Literal["weekly", "monthly", "quarterly", "yearly", "unknown"]
START_DATE_KEPT = "Contract start date, if known. Left out, the stored one is kept (#2167)."
CYCLE_KEPT = "Billing cadence of the subscription. Left out, the stored one is kept (#2167)."
CYCLE_BY_READER = (
    "True when a save of the reader's set or changed the billing cycle, an empty one included: the "
    "sync then leaves the cycle alone (#2151)."
)
CYCLE_BY_READER_GIVEN = (
    "Set as given when sent: the undo of a delete gives the row back the flag it held (#2167). Left "
    "out, a save that sets or changes the billing cycle sets it."
)


class SubscriptionProfileRead(BaseModel):
    """Persisted contract metadata for one recurring counterparty key."""

    key_kind: str = Field(..., description="Kind of recurring key (e.g. counterparty IBAN or name).")
    key_value: str = Field(..., description="Value of the recurring key.")
    start_date: date | None = Field(default=None, description="Contract start date, if known.")
    contract_end_date: date | None = Field(default=None, description="Contract end date, if known.")
    notice_period_days: int | None = Field(default=None, description="Notice period required to cancel, in days.")
    billing_cycle: SubscriptionBillingCycle | None = Field(default=None, description="Billing cadence of the subscription.")
    billing_cycle_by_reader: bool = Field(default=False, description=CYCLE_BY_READER)
    status: SubscriptionStatus = Field(..., description="Current lifecycle status of the subscription.")
    created_at: datetime = Field(..., description="Timestamp when the profile was created.")
    updated_at: datetime = Field(
        ...,
        description=(
            "Timestamp when the profile was last updated. While it is paused or canceled, when that "
            "status was set: an edit that keeps the status keeps the timestamp."
        ),
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "key_kind": "counterparty_iban",
                "key_value": "NL00BANK0123456789",
                "start_date": "2025-01-01",
                "contract_end_date": "2026-12-31",
                "notice_period_days": 30,
                "billing_cycle": "monthly",
                "status": "active",
                "created_at": "2026-01-05T10:00:00",
                "updated_at": "2026-06-01T09:00:00",
            }
        }
    )


class SubscriptionProfileUpsert(BaseModel):
    """Create or update subscription metadata for one recurring key."""

    start_date: date | None = Field(default=None, description=START_DATE_KEPT)
    contract_end_date: date | None = Field(default=None, description="Contract end date, if known.")
    notice_period_days: int | None = Field(default=None, description="Notice period required to cancel, in days.")
    billing_cycle: SubscriptionBillingCycle | None = Field(default=None, description=CYCLE_KEPT)
    billing_cycle_by_reader: bool | None = Field(default=None, description=CYCLE_BY_READER_GIVEN)
    status: SubscriptionStatus = Field(default="active", description="Lifecycle status to assign to the subscription.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "start_date": "2025-01-01",
                "contract_end_date": "2026-12-31",
                "notice_period_days": 30,
                "billing_cycle": "monthly",
                "status": "active",
            }
        }
    )


class RecurringExpense(BaseModel):
    """One recurring expense or subscription in the fixed-costs overview."""

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    key_kind: str = Field(..., description="Kind of recurring key (e.g. counterparty IBAN or name).")
    key_value: str = Field(..., description="Value of the recurring key.")
    label: str = Field(..., description="Display label for the recurring expense.")
    counterparty_iban: str | None = Field(default=None, description="Counterparty IBAN, if available.")
    category_id: str | None = Field(default=None, description="Identifier of the assigned category, if any.")
    category_name: str | None = Field(default=None, description="Name of the assigned category, if any.")
    cadence: RecurringCadence = Field(..., description=(
        "Detected recurrence cadence; 'unknown' when no band fits the interval between its "
        "bookings (monthly_equivalent is then a twelfth of annual_cost) or it has no interval yet "
        "(one payment a month)."
    ))
    average_amount: MoneyNumber | None = Field(..., description="Average amount per occurrence, in the base currency. Null when billed in a currency with no rate.")
    last_amount: MoneyNumber | None = Field(..., description="Amount of the most recent occurrence, in the base currency. Null when billed in a currency with no rate.")
    monthly_equivalent: MoneyNumber | None = Field(..., description="Normalised monthly cost, in the base currency. Null when billed in a currency with no rate.")
    annual_cost: MoneyNumber | None = Field(default=None, description="Estimated annual cost, in the base currency. Null when billed in a currency with no rate.")
    occurrences: int = Field(..., description="Number of observed occurrences.")
    first_date: date = Field(..., description="Date of the first observed occurrence.")
    last_date: date = Field(..., description="Date of the most recent observed occurrence.")
    next_expected_date: date | None = Field(default=None, description="Projected date of the next occurrence.")
    is_active: bool = Field(default=True, description="True when the recurring expense is still active.")
    amount_trend: Ratio | None = Field(default=None, description="Trend in the amount over time, in percent (positive means increasing).")
    monthly_equivalent_year_ago: MoneyNumber | None = Field(default=None, description="What this same item cost per month about a year ago, at the level observed then; None when it has no payment that far back.", examples=[41.99])
    confidence: float = Field(default=1.0, description="Confidence score for the recurrence detection, 0 to 1.")
    website_url: str | None = Field(default=None, description="URL of the merchant website, if available.")
    tab_override: str | None = Field(default=None, description="Manual tab assignment: 'subscriptions', 'fixed' or None.")
    unconvertible_currency: str | None = Field(default=None, description=(
        "The currency this charge is billed in when it has no exchange rate — set exactly when the four "
        "amounts above are null. The cadence, the dates and the count are unaffected: that a charge "
        "repeats is established by booking dates, which no exchange rate has an opinion about."
    ))
    is_subscription: bool = Field(default=False, description="True when classified as a subscription.")
    is_fixed_cost: bool = Field(default=False, description="True when classified as a fixed cost.")
    subscription_start_date: date | None = Field(default=None, description="Subscription contract start date, if known.")
    contract_end_date: date | None = Field(default=None, description="Subscription contract end date, if known.")
    notice_period_days: int | None = Field(default=None, description="Notice period required to cancel, in days.")
    subscription_billing_cycle: SubscriptionBillingCycle | None = Field(default=None, description="Billing cadence of the subscription.")
    subscription_billing_cycle_by_reader: bool = Field(default=False, description=CYCLE_BY_READER)
    subscription_status: SubscriptionStatus | None = Field(default=None, description="Lifecycle status of the subscription.")
    stopped_by_reader: bool = Field(
        default=False,
        description=(
            "The reader paused or canceled it and the bank has booked no charge since: nothing is set "
            "aside or announced for it, so it has no next charge ('next_expected_date' is null) and "
            "is outside the month's total of what is charged and still to come."
        ),
    )
    notice_warning_days: int | None = Field(default=None, description="Days of advance warning before the notice deadline.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "base_currency": "USD",
                "key_kind": "counterparty_iban",
                "key_value": "NL00BANK0123456789",
                "label": "Streaming Service",
                "counterparty_iban": "NL00BANK0123456789",
                "category_id": "cat_subscriptions",
                "category_name": "Subscriptions",
                "cadence": "monthly",
                "average_amount": -12.99,
                "last_amount": -12.99,
                "monthly_equivalent": -12.99,
                "annual_cost": -155.88,
                "occurrences": 12,
                "first_date": "2025-06-15",
                "last_date": "2026-05-15",
                "next_expected_date": "2026-06-15",
                "is_active": True,
                "amount_trend": 0.0,
                "confidence": 0.95,
                "website_url": None,
                "tab_override": None,
                "is_subscription": True,
                "is_fixed_cost": False,
                "subscription_start_date": "2025-06-15",
                "contract_end_date": None,
                "notice_period_days": 30,
                "subscription_billing_cycle": "monthly",
                "subscription_status": "active",
                "notice_warning_days": 7,
            }
        }
    )


class RecurringIncome(BaseModel):
    """One recurring credit — the income-side sibling of RecurringExpense (#405).

    Derived, read-only, no forecast coupling. The four money fields are null together, with
    ``unconvertible_currency`` naming why, when the credit is paid in a currency with no rate.
    """

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    key_kind: str = Field(..., description="Kind of recurring key (counterparty IBAN or name).")
    key_value: str = Field(..., description="Value of the recurring key.")
    label: str = Field(..., description="Display label for the recurring income.")
    counterparty_iban: str | None = Field(default=None, description="Counterparty IBAN, if available.")
    category_id: str | None = Field(default=None, description="Identifier of the assigned category, if any.")
    category_name: str | None = Field(default=None, description="Name of the assigned category, if any.")
    cadence: RecurringIncomeCadence = Field(..., description="Detected recurrence cadence.")
    average_amount: MoneyNumber | None = Field(..., description="Typical amount per occurrence, in the base currency. Null when paid in a currency with no rate.")
    last_amount: MoneyNumber | None = Field(..., description="Amount of the most recent occurrence, in the base currency. Null when paid in a currency with no rate.")
    monthly_equivalent: MoneyNumber | None = Field(..., description="Normalised monthly amount, in the base currency. Null when paid in a currency with no rate.")
    annual_amount: MoneyNumber | None = Field(..., description="Estimated annual amount, in the base currency. Null when paid in a currency with no rate.")
    occurrences: int = Field(..., description="Number of observed occurrences.")
    first_date: date = Field(..., description="Date of the first observed occurrence.")
    last_date: date = Field(..., description="Date of the most recent occurrence.")
    next_expected_date: date | None = Field(default=None, description="Projected date of the next occurrence.")
    is_active: bool = Field(default=True, description="True while the last credit is no more than two cadences ago.")
    confidence: float = Field(default=1.0, description="Confidence score for the recurrence detection, 0 to 1.")
    unconvertible_currency: str | None = Field(default=None, description="The currency this income is paid in when it has no exchange rate; set exactly when the money fields are null.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "base_currency": "USD",
                "key_kind": "iban",
                "key_value": "NL91ABNA0417164300",
                "label": "Acme Payroll",
                "counterparty_iban": "NL91ABNA0417164300",
                "category_id": "cat_salary",
                "category_name": "Salary",
                "cadence": "monthly",
                "average_amount": 2400.0,
                "last_amount": 2400.0,
                "monthly_equivalent": 2400.0,
                "annual_amount": 28800.0,
                "occurrences": 3,
                "first_date": "2026-07-25",
                "last_date": "2026-09-25",
                "next_expected_date": "2026-10-25",
                "is_active": True,
                "confidence": 0.83,
                "unconvertible_currency": None,
            }
        }
    )


# ── Alerts / notifications ────────────────────────────────────────────────────
# `Alert` itself lives in `schemas/alert.py`.


class AlertAcknowledgeRequest(BaseModel):
    """Payload for acknowledging one dashboard alert."""

    fingerprint: str = Field(..., description="Fingerprint of the alert to acknowledge.")

    model_config = ConfigDict(
        json_schema_extra={"example": {"fingerprint": "budget_overrun:cat_groceries:2026-06"}}
    )


# ── Month forecast ────────────────────────────────────────────────────────────


class DailyActual(BaseModel):
    """Daily net result for elapsed days (sparkline, T3)."""

    date: Annotated[date, Field(description="Day of the actual figures.")]
    income: MoneyNumber | None = Field(..., description="Income booked on this day, in the base currency; null when a currency in it has no exchange rate.")
    expenses: MoneyNumber | None = Field(..., description="Expenses booked on this day, in the base currency; null when a currency in it has no exchange rate.")
    net: MoneyNumber | None = Field(..., description="Net result (income minus expenses) for this day, in the base currency; null when either is.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {"date": "2026-06-15", "income": 0.0, "expenses": 42.10, "net": -42.10}
        }
    )


class LoanPaymentInDoubt(BaseModel):
    """A loan payment the data cannot tell from an extra repayment (#2953, #2962): read as an extra, so
    the instalment it may have paid stays set aside until the reader says what it was."""

    transaction_id: str = Field(..., description="Identifier of the payment.")
    booking_date: date = Field(..., description="Date the payment was booked.")
    amount: MoneyNumber | None = Field(..., description="The payment, in the base currency. Null when its currency has no rate.")

    model_config = ConfigDict(
        json_schema_extra={"example": {"transaction_id": "txn_01", "booking_date": "2026-06-21", "amount": 500.00}}
    )


class LoanPaymentMark(BaseModel):
    """What the reader says a loan payment was (#2953, #2962)."""

    mark: Literal["instalment", "extra"] | None = Field(..., description=(
        "'instalment': it paid the loan's next instalment. 'extra': an extra repayment. Null: Balance reads it again."
    ))

    model_config = ConfigDict(json_schema_extra={"example": {"mark": "instalment"}})


class RecurringDuplicate(BaseModel):
    """Bills told apart under one payee that may be one plan read twice (#2991). Until the reader says,
    each is set aside; called one, the one that sets the most aside is."""

    key_kind: str = Field(..., description="Kind of the payee's key: 'iban' or 'name'.")
    key_value: str = Field(..., description="The payee's key.")
    streams: str = Field(..., description=(
        "The bills the question is about, as Balance tells them apart. An answer holds for these bills only; "
        "a bill that comes or goes asks again."
    ))
    state: Literal["suspected", "same", "separate"] = Field(..., description=(
        "'suspected': not answered yet, every bill set aside. 'same': the reader called them one bill. "
        "'separate': the reader kept them apart."
    ))

    model_config = ConfigDict(
        json_schema_extra={
            "example": {"key_kind": "iban", "key_value": "NL00BANK0123456789", "streams": "monthly:5:0,monthly:20:0", "state": "suspected"}
        }
    )


class RecurringDuplicateChoice(BaseModel):
    """The reader's answer about bills told apart under one payee (#2991)."""

    key_kind: str = Field(..., min_length=1, max_length=16, description="Kind of the payee's key, as the question gave it.")
    key_value: str = Field(..., min_length=1, max_length=2048, description="The payee's key, as the question gave it.")
    streams: str = Field(..., min_length=1, max_length=2048, description="The bills the answer is about, as the question gave them.")
    choice: Literal["same", "separate"] | None = Field(..., description=(
        "'same': one bill, set aside once. 'separate': different bills, each set aside. Null: ask again."
    ))

    model_config = ConfigDict(
        json_schema_extra={
            "example": {"key_kind": "iban", "key_value": "NL00BANK0123456789", "streams": "monthly:5:0,monthly:20:0", "choice": "same"}
        }
    )


class UpcomingRecurring(BaseModel):
    """Upcoming fixed cost not yet booked this month (T3)."""

    label: str = Field(..., description="Label of the upcoming fixed cost.")
    amount: MoneyNumber | None = Field(..., description=(
        "Expected amount, in the base currency. Null when the charge is billed in a currency with no exchange "
        "rate — the bill is still due, so the row stays; only the figure is withheld."
    ))
    expected_date: date = Field(..., description="Date on which the cost is expected to be booked.")
    category_id: str | None = Field(default=None, description="Related category identifier, if any.")
    payment_in_doubt: LoanPaymentInDoubt | None = Field(default=None, description=(
        "On a loan's instalment: the payment before it that was read as an extra repayment and may have "
        "been this instalment. The instalment stays set aside until the reader says which it was."
    ))
    duplicate: RecurringDuplicate | None = Field(default=None, description=(
        "On the first bill of a payee whose bills may be one plan read twice: the question, or the answer "
        "the reader gave, which the reader can change."
    ))
    covered_by_card: bool = Field(default=False, description=(
        "True on a payee's row kept only to carry the reader's answer: bills called one that one card's "
        "payment covers, so the card's balance is what is set aside for them. Its amount is zero, it is "
        "shown only where the answer is given, and it counts nowhere as a bill. False on every other row."
    ))

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "label": "Rent",
                "amount": -1200.00,
                "expected_date": "2026-06-28",
                "category_id": "cat_housing",
            }
        }
    )


class FinancialHealthComponent(BaseModel):
    """One 0–25 component of the financial-health score."""

    key: Literal["goals", "budget", "networth", "fixed_costs"] = Field(..., description="Component identifier.")
    score: float = Field(..., description="Component score, 0 to 25.")
    max: Score = Field(default=25.0, description="Maximum component score (always 25).")
    available: bool = Field(..., description="False when there is no data to compute this component.")
    # THE MEASUREMENT THE SCORE CAME FROM. A score says something is wrong; the measurement and
    # its threshold say what would fix it, which is the whole difference between a drawer that
    # reports and a drawer that can be acted on. All four were already computed and kept only in
    # the trace. Optional so an older client, and a component with nothing to measure, both stay
    # valid.
    measured: Mixed | None = Field(
        default=None, description="The quantity this component was scored from — 0.71 for a 71% fixed-cost ratio."
    )
    measured_kind: Literal["ratio", "count", "delta_pct"] | None = Field(
        default=None, description="How to read `measured`: a 0-1 share, a count, or a percentage-point delta."
    )
    full_at: Mixed | None = Field(
        default=None, description="The value of `measured` at which this component scores its full 25."
    )
    better_is: Literal["lower", "higher"] | None = Field(
        default=None, description="Which direction improves this component. Fixed costs are the only 'lower'."
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "key": "fixed_costs",
                "score": 2.0,
                "max": 25.0,
                "available": True,
                "measured": 0.71,
                "measured_kind": "ratio",
                "full_at": 0.3,
                "better_is": "lower",
            }
        }
    )


class FinancialHealthResponse(BaseModel):
    """Financial-health score (0–100) with its component breakdown and a composite derivation trace."""

    # NULLABLE ON BOTH, AND THE READ MODEL HAD TO MOVE FIRST. A response field narrower than what
    # the service can now produce does not degrade one figure, it 500s the whole endpoint — so
    # widening these is part of the same change as the withholding rule, not a follow-up.
    total: int | None = Field(
        default=None,
        description=(
            "Overall financial-health score, 0 to 100 — null when fewer than three of the four "
            "components could be measured, which is an absence and not a score of zero."
        ),
    )
    grade: Literal["A", "B", "C", "D", "F"] | None = Field(
        default=None, description="Letter grade for the score; null when the score is withheld."
    )
    components: list[FinancialHealthComponent] = Field(default_factory=list, description="The four weighted components.")
    financial_health_trace: DerivationTrace | None = Field(
        default=None,
        description=(
            "Composite derivation trace: the four component scores, which are available, and the "
            "net-worth branch taken. Display-only (band lookups are human-reviewed); the total is the "
            "rescaled sum of the available component scores."
        ),
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "total": 73,
                "grade": "B",
                "components": [
                    {"key": "goals", "score": 25.0, "max": 25.0, "available": True},
                    {"key": "budget", "score": 18.0, "max": 25.0, "available": True},
                    {"key": "networth", "score": 20.0, "max": 25.0, "available": True},
                    {"key": "fixed_costs", "score": 14.0, "max": 25.0, "available": True},
                ],
                "financial_health_trace": None,
            }
        }
    )


class FirstWholeMonth(BaseModel):
    """The first month the ledger saw from its 1st, per scope (#1744).

    A month counts only when the ledger reaches its 1st (#1538, #1622), and which bookings the
    ledger holds depends on who counts: the dashboard's figures read the cashflow filter, the
    envelope board its spend filters. The screens beside those figures read this instead of setting
    `/transactions/date-range`, which counts every account, against a month or a day themselves.
    """

    cashflow: date | None = Field(
        ...,
        description=(
            "The 1st of the first whole month on the cashflow filter the dashboard, Insights and the "
            "copilot count; null without a booking there."
        ),
    )
    spend: date | None = Field(
        ...,
        description=(
            "The 1st of the first whole month on the spend filters the envelope board counts; null "
            "without a booking there."
        ),
    )
    cashflow_first_day: date | None = Field(
        ...,
        description=(
            "The first booking day on the cashflow filter, where a per-day figure on it begins; null "
            "without a booking there."
        ),
    )
    cashflow_first_spend_day: date | None = Field(
        default=None,
        description=(
            "The first day with money out on the cashflow filter, where the spending trends have a "
            "month; null without one."
        ),
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "cashflow": "2025-04-01",
                "spend": "2025-02-01",
                "cashflow_first_day": "2025-03-15",
                "cashflow_first_spend_day": "2025-03-18",
            }
        }
    )


class CardBalanceDue(BaseModel):
    """What is open on one credit card, set aside by Safe to spend (#1824)."""

    account_id: str = Field(..., description="The card's account id.")
    name: str = Field(..., description="The card's account name.")
    currency: str = Field(..., description="The card's own currency.")
    native_amount: MoneyNumber | None = Field(..., description=(
        "What is open on the card, in its own currency: the stored balance negated (a card's "
        "balance is negative while something is owed), never below zero. Null when the balance is "
        "not a figure: a sign nobody established, or a balance never measured."
    ))
    amount: MoneyNumber | None = Field(..., description=(
        "The same in the base currency. Null when it is withheld: the balance is not a figure, or the card's "
        "currency has no exchange rate."
    ))

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "account_id": "acc_visa",
                "name": "Visa",
                "currency": "USD",
                "native_amount": 912.40,
                "amount": 912.40,
            }
        }
    )


class SafeToSpend(BaseModel):
    """Safe-to-spend buffer and cashflow runway (F4)."""

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    as_of: date = Field(..., description="Date the figures were computed for.")
    currency: str = Field(..., description="Currency of all amounts: the base currency, as `base_currency`.")
    buffer: MoneyNumber | None = Field(..., description="Current balance of payment accounts (savings, card and broker cash excluded), in the base currency. None when a currency held here has no exchange rate: the figure is withheld, never estimated 1:1.")
    upcoming_bills: MoneyNumber | None = Field(..., description="Sum of known recurring bills still due before month end, in the base currency. None when a currency held here has no exchange rate: the figure is withheld, never estimated 1:1.")
    card_balances_due: MoneyNumber | None = Field(..., description="What is open on the credit cards every total counts, in the base currency (#1824); 0 without a card. None when a card's balance is not a figure or its currency has no exchange rate: withheld, never counted as zero.")
    safe_to_spend: MoneyNumber | None = Field(..., description="buffer minus upcoming_bills minus card_balances_due; may be negative as a warning. None when a currency held here has no exchange rate: the figure is withheld, never estimated 1:1.")
    remaining_days: int = Field(..., description="Days left in the month, including today.")
    per_day: MoneyNumber | None = Field(..., description="Safe-to-spend spread over the remaining days (0 when not positive). None when a currency held here has no exchange rate: the figure is withheld, never estimated 1:1.")
    monthly_burn: MoneyNumber | None = Field(..., description="Robust average monthly expenses used for the runway, in the base currency. None when a currency held here has no exchange rate: the figure is withheld, never estimated 1:1.")
    runway_months: float | None = Field(
        default=None, description="How many months the buffer lasts at the burn rate (null if burn is 0)."
    )
    bills: list[UpcomingRecurring] = Field(
        default_factory=list,
        description=(
            "The upcoming bills backing upcoming_bills. A payment to the settlement IBAN of a card "
            "in `cards` is not among them: it is that card's balance, set aside once (#1824)."
        ),
    )
    cards: list[CardBalanceDue] = Field(
        default_factory=list, description="The credit cards backing card_balances_due, by name."
    )
    buffer_trace: FigureTrace | None = Field(
        default=None,
        description=(
            "Computation trace for 'buffer': per-currency steps (each payment-account currency "
            "folded into the base) that reconcile to the emitted buffer. A currency with no rate is not "
            "folded at all: the buffer is withheld and the step names the currency."
        ),
    )
    safe_to_spend_trace: FigureTrace | None = Field(
        default=None,
        description=(
            "Computation trace for 'safe_to_spend': signed steps (buffer minus upcoming bills, "
            "minus card balances due when there is a card) that reconcile exactly to the headline."
        ),
    )
    runway_trace: DerivationTrace | None = Field(
        default=None,
        description=(
            "Derivation trace for 'runway_months': a ratio (buffer ÷ monthly burn) recorded as "
            "named inputs that recompute to the emitted months; null when burn is 0."
        ),
    )
    per_day_trace: DerivationTrace | None = Field(
        default=None,
        description=(
            "Derivation trace for 'per_day': a ratio (safe-to-spend ÷ remaining days, floored at 0) "
            "recorded as named inputs that recompute to the emitted daily allowance."
        ),
    )
    monthly_burn_trace: DerivationTrace | None = Field(
        default=None,
        description=(
            "Derivation trace for 'monthly_burn': a trimmed mean of the per-month expense totals "
            "(lowest and highest month dropped when 5+ months) that recomputes to the emitted burn."
        ),
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "base_currency": "USD",
                "as_of": "2026-06-19",
                "currency": "USD",
                "buffer": 3200.00,
                "upcoming_bills": 850.00,
                "card_balances_due": 400.00,
                "safe_to_spend": 1950.00,
                "remaining_days": 12,
                "per_day": 162.50,
                "monthly_burn": 2100.00,
                "runway_months": 1.5,
                "bills": [],
                "cards": [
                    {
                        "account_id": "acc_visa",
                        "name": "Visa",
                        "currency": "USD",
                        "native_amount": 400.00,
                        "amount": 400.00,
                    }
                ],
                "buffer_trace": None,
                "safe_to_spend_trace": None,
                "runway_trace": None,
                "per_day_trace": None,
                "monthly_burn_trace": None,
            }
        }
    )


class ForecastConfidenceFactor(BaseModel):
    """One weighted confidence component for forecast quality."""

    key: str = Field(..., description="Identifier of the confidence factor.")
    score: float = Field(..., description="Score of this factor, 0 to 1.")
    weight: float = Field(..., description="Weight of this factor in the overall confidence.")

    model_config = ConfigDict(
        json_schema_extra={"example": {"key": "history_depth", "score": 0.8, "weight": 0.4}}
    )


#: Which transactions a month's forecast counts as income (#1587).
IncomeBasis = Literal["chosen", "detected", "all_inflows"]


class MonthForecast(BaseModel):
    """Forecast for the end of the current month (read-only estimate)."""

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    month: str = Field(..., description="Month being forecast, in YYYY-MM format.")
    days_total: int = Field(..., description="Total number of days in the month.")
    days_elapsed: int = Field(..., description="Number of days elapsed in the month.")
    actual_income: MoneyNumber | None = Field(..., description="Income booked so far this month, in the base currency; null when a currency in it has no exchange rate.")
    actual_expenses: MoneyNumber | None = Field(..., description="Expenses booked so far this month, in the base currency; null when a currency in it has no exchange rate.")
    actual_net: MoneyNumber | None = Field(..., description="Net result booked so far this month, in the base currency; null when a currency in it has no exchange rate.")
    baseline_income: MoneyNumber | None = Field(..., description="Baseline monthly income from recent months, in the base currency; null when a currency in it has no exchange rate.")
    baseline_expenses: MoneyNumber | None = Field(..., description="Baseline monthly expenses from recent months, in the base currency; null when a currency in it has no exchange rate.")
    based_on_months: int = Field(..., description="Number of historical months the baseline is based on.")
    projected_income: MoneyNumber | None = Field(..., description="Projected total income for the month, in the base currency; null when a currency in it has no exchange rate.")
    projected_expenses: MoneyNumber | None = Field(..., description="Projected total expenses for the month, in the base currency; null when a currency in it has no exchange rate.")
    projected_net: MoneyNumber | None = Field(..., description="Projected net result for the month, in the base currency; null when a currency in it has no exchange rate.")
    current_net_worth: MoneyNumber | None = Field(..., description="Current net worth, in the base currency; null when a currency in it has no exchange rate.")
    current_net_worth_as_of: date | None = Field(
        default=None,
        description=(
            "The date the forecast's STARTING stand is true on. Always shown beside the figure, "
            "because a projection whose starting point is unstated cannot be checked. Null when "
            "no snapshot exists at all."
        ),
    )
    projected_net_worth: MoneyNumber | None = Field(..., description="Projected net worth at month end, in the base currency; null when a currency in it has no exchange rate.")
    current_balance: MoneyNumber | None = Field(
        default=None,
        description=(
            "Current balance of the payment accounts, in the base currency -- the same buffer safe-to-spend "
            "is built on. None when it could not be computed."
        ),
    )
    projected_balance: MoneyNumber | None = Field(
        default=None,
        description=(
            "Payment-account balance projected to month end: `current_balance` plus "
            "`expected_net_remaining`, less nothing for a bill still due from savings, a broker "
            "or a loan, which never leaves the payment accounts. THE CARD'S ANSWER since the owner's ruling of "
            "2026-08-04 -- net worth has a card of its own, and a forecast of it would leave "
            "two cards answering the same quantity, one of them the other plus time. This one "
            "answers 'do I make it to the end of the month', which is a question you can act "
            "on today. None when the buffer could not be computed."
        ),
    )
    remaining_days: int = Field(default=0, description="Number of days remaining in the month.")
    remaining_fraction: float = Field(default=0.0, description="Fraction of the month remaining, 0 to 1.")
    expected_income_remaining: MoneyNumber | None = Field(default=None, description="Expected income for the remaining days, in the base currency; null when a currency in it has no exchange rate.")
    expected_expenses_remaining: MoneyNumber | None = Field(default=None, description="Expected expenses for the remaining days, in the base currency; null when a currency in it has no exchange rate.")
    expected_net_remaining: MoneyNumber | None = Field(default=None, description="Expected net result for the remaining days, in the base currency; null when a currency in it has no exchange rate.")
    confidence_score: float | None = Field(
        default=0.0,
        description=(
            "Overall confidence score for the forecast, 0 to 1; null until two months have been "
            "observed, because one month has no spread to judge steadiness by (#763)."
        ),
    )
    confidence_level: Literal["low", "medium", "high", "unmeasured"] = Field(
        default="low",
        description="Qualitative confidence level of the forecast; 'unmeasured' when the score is null.",
    )
    confidence_factors: list[ForecastConfidenceFactor] = Field(default=[], description="Breakdown of weighted confidence factors.")
    confidence_trace: DerivationTrace | None = Field(
        default=None,
        description=(
            "Derivation trace for 'confidence_score': a weighted sum (Σ factor score × weight, "
            "clamped to [0, 1]) recorded as named inputs that recompute to the emitted score."
        ),
    )
    income_basis: IncomeBasis = Field(
        default="all_inflows",
        description=(
            "Which transactions count as income (#1587): 'chosen', the income categories picked in "
            "Settings; 'detected', none picked and the recurring-income categories found instead; "
            "'all_inflows', none picked or found, so every inflow counts. A pick whose every "
            "category has been deleted is no pick."
        ),
    )
    # T3 extensions (nullable for backward compat)
    daily_actuals: list[DailyActual] = Field(default=[], description="Daily net results for elapsed days (sparkline).")
    upcoming_recurring: list[UpcomingRecurring] = Field(default=[], description="Upcoming fixed costs not yet booked this month.")
    salary_expected_date: date | None = Field(default=None, description="Expected date of the next salary deposit, if known.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "base_currency": "USD",
                "month": "2026-06",
                "days_total": 30,
                "days_elapsed": 19,
                "actual_income": 3200.00,
                "actual_expenses": 1400.00,
                "actual_net": 1800.00,
                "baseline_income": 3200.00,
                "baseline_expenses": 2100.00,
                "based_on_months": 6,
                "projected_income": 3200.00,
                "projected_expenses": 2100.00,
                "projected_net": 1100.00,
                "current_net_worth": 52340.18,
                "projected_net_worth": 53440.18,
                "remaining_days": 11,
                "remaining_fraction": 0.367,
                "expected_income_remaining": 0.0,
                "expected_expenses_remaining": 700.00,
                "expected_net_remaining": -700.00,
                "confidence_score": 0.78,
                "confidence_level": "high",
                "confidence_factors": [{"key": "history_depth", "score": 0.8, "weight": 0.4}],
                "daily_actuals": [{"date": "2026-06-15", "income": 0.0, "expenses": 42.10, "net": -42.10}],
                "upcoming_recurring": [
                    {"label": "Rent", "amount": -1200.00, "expected_date": "2026-06-28", "category_id": "cat_housing"}
                ],
                "salary_expected_date": "2026-06-24",
            }
        }
    )


class ReconciliationOrphan(EurNamesKept):
    """A one-sided internal transfer with no reconciling counterpart — a candidate for review (#47)."""

    _eur_names = {"amount_eur": "amount_base"}

    txn_id: str = Field(..., description="Transaction id of the orphan internal leg.")
    account_id: str | None = Field(default=None, description="Account the leg is booked on.")
    amount: MoneyNumber = Field(..., description="Native amount, in `currency` (negative = debit, positive = credit).")
    amount_base: MoneyNumber = Field(
        ...,
        validation_alias=AliasChoices("amount_base", "amount_eur"),
        description="Amount converted to the base currency (per currency); `amount_eur` until #1850.",
    )
    currency: str = Field(..., description="ISO 4217 currency of the leg.")
    method: str = Field(..., description="How the missing counterpart's account was resolved: iban | name | text.")
    resolved_target_id: str | None = Field(default=None, description="Own account the leg was classified as transferring to.")
    age_days: int = Field(..., description="Age of the booking in days.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "txn_id": "txn_9f2c",
                "account_id": "acc_main",
                "amount": -75.0,
                "amount_base": -75.0,
                "currency": "USD",
                "method": "name",
                "resolved_target_id": "acc_savings",
                "age_days": 21,
            }
        }
    )


class ReconciliationBreakdown(BaseModel):
    """One-sided internal legs grouped by how their counterpart account was resolved."""

    iban: int = Field(default=0, description="Resolved via a bank-supplied counterparty IBAN (strong signal).")
    name: int = Field(default=0, description="Resolved via counterparty name only (soft, attacker-influenceable).")
    text: int = Field(default=0, description="Resolved via free-text description only (soft, attacker-influenceable).")
    manual_target: int = Field(default=0, description="Leg to a manual account (legitimate balance-adjust; excluded).")
    unresolved: int = Field(default=0, description="Counterpart account no longer resolves (renamed/removed).")

    model_config = ConfigDict(
        json_schema_extra={"example": {"iban": 12, "name": 2, "text": 1, "manual_target": 3, "unresolved": 0}}
    )


class InternalTransferReconciliation(EurNamesKept):
    """Net-to-zero reconciliation of internal transfers (#47). Healthy state = orphan_count 0."""

    _eur_names = {"residual_eur": "residual_base"}

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    residual_base: MoneyNumber = Field(
        ...,
        validation_alias=AliasChoices("residual_base", "residual_eur"),
        description=(
            "Total size of the orphan legs in the base currency, each counted whatever its "
            "direction — money apparently dropped from cashflow with no counterpart; "
            "`residual_eur` until #1850."
        ),
    )
    orphan_count: int = Field(..., description="One-sided internal legs with no reconciling counterpart, past the grace window.")
    orphans: list[ReconciliationOrphan] = Field(default_factory=list, description="The orphan legs to review.")
    paired_total: int = Field(..., description="Internal legs that are part of a matched pair (reconciled by construction).")
    one_sided_total: int = Field(..., description="Internal legs with no matched_transfer_id.")
    breakdown: ReconciliationBreakdown = Field(default_factory=ReconciliationBreakdown, description="One-sided legs by resolution method.")
    downgrade_candidates: int = Field(..., description="Name/text-only one-sided legs — the count option (a) would downgrade to needs-confirmation.")
    unconvertible_count: int = Field(default=0, description=(
        "Legs that could not be weighed because a currency has no rate. Counted here rather than "
        "among the orphans: an orphan is a claim that money went missing, and this is the absence "
        "of a claim."
    ))
    unconvertible_currencies: list[str] = Field(default_factory=list, description=(
        "The currencies behind `unconvertible_count` — load a rate for these and the legs get checked."
    ))

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "base_currency": "USD",
                "residual_base": 75.0,
                "orphan_count": 1,
                "orphans": [],
                "paired_total": 40,
                "one_sided_total": 18,
                "breakdown": {"iban": 12, "name": 2, "text": 1, "manual_target": 3, "unresolved": 0},
                "downgrade_candidates": 3,
            }
        }
    )
