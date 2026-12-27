"""
scripts/money_parity.py — the parity instrument for the money conversion (#1849, plan #1811).

#1849 moves the money paths one module at a time from `float` onto `Money` and the minor-unit
columns, and each move must leave every figure equal to the cent on the data as it stands. This
script measures that. It converts nothing.

    dump --db <file> --out <json> [--today YYYY-MM-DD] [--workdir <dir>]
        Copies the database (SQLite's backup, the source opened read-only, so the file it is given
        is never written) into a temporary directory under <dir> (the system's by default; the
        copy is as large as the database, and removed afterwards), freezes the app's clock at noon
        of one day in the installation's time zone, computes a fixed, named set of figures through
        the code the dashboard, the budgets board, the Insights page and the report builder run,
        and writes them to <json> (mode 0600: it holds amounts). Prints counts and time only.
    compare <a.json> <b.json> [--show-amounts] [--all]
        Equal to the cent per figure. A figure present on one side only is a difference, a figure
        withheld on one side only is a difference, a section that failed is a difference, and two
        dumps of different days are a difference. Prints figure names and PASS/FAIL, never an
        amount unless `--show-amounts` is given, and exits 1 on any difference.
    seed --household nl|us --out <file> [--today YYYY-MM-DD]
        Builds the Dutch or the American demo household (`app.services.demo_data`) into a new
        database file, under the same frozen clock, so a conversion can be measured on rich data.

The measurement of one conversion: dump before, convert, dump after, compare. On your own
database, as the service user, with the same day for both dumps:

    cd backend && setsid -w runuser -u balance -- .venv/bin/python -m scripts.money_parity dump \
        --db data/balance.db --out /var/tmp/parity-before.json --today 2026-10-01

EVERY FIGURE IS WRITTEN TWICE: the value as the code returned it (a float's exact `repr`, or a
`Decimal`'s text once a path is converted) and as whole minor units of its currency, from
`Decimal(repr(x))` rounded half away from zero, labelled with its currency: a `Money`'s own, else
the base the measured database holds (never the pivot: a dollar household's figures are in dollars,
whichever way the code hands them on). `compare` compares the minor units. A figure the
app withholds (None, or a NaN it has not yet turned into None) is recorded as withheld, never as
zero, so a conversion that starts answering a figure the old code withheld is caught.

A FIGURE'S NAME NEVER CARRIES A NAME FROM THE LEDGER. Accounts are named by id, categories and
envelopes by category id, months by YYYY-MM; a recurring payment or a report row keyed by a
counterparty is named by its position, not by what it is called, because the owner pastes the
output of `compare` and the names are all of it that he pastes.

WHAT IS COVERED (the section each figure's name starts with):
  account.<id>.balance            every listed account's balance, hidden ones included
  net_worth.now, summary.*        the dashboard headline: net worth, the month's income, expenses
                                  and cash flow, the account split, investments, the year-earlier
                                  figures
  net_worth.<YYYY-MM>             the net-worth history, the last point of every month it holds: the
                                  stored snapshots, the months computed before them, today live
  cashflow.<YYYY-MM>.*            income, expenses and net for the running month and the 11
                                  before it
  buffer, card_balances_due,      Safe to spend and what it is made of, per card too
  safe_to_spend.*, card.<id>.due
  envelopes.<month>.*,            the budgets board of the running month: its totals and every
  envelope.<month>.<category>.*   envelope's figures
  rollover.<YYYY-MM>.<category>.* the running balance of every envelope over the last 12 months
                                  (`budget_rollover.derived_boards`, what the board reads)
  recurring.expenses.*,           the recurring payments and income: the monthly total of the active
  recurring.income.*              ones (summed here exactly, in Decimal), their count, and every
                                  item's figures by position
  forecast.*                      the month forecast: actuals, baselines, projections, the month-end
  insights.<YYYY-MM>.*            the Insights page of the running month: its three figures, every
                                  category's value, twelve months of cash flow and net worth
  insights_years.<lens>.*         the Insights table "Where your money goes" (`insights_years`): the
                                  year lens over the latest window and the month lens over the last
                                  full year, every row's cell as spent and in prices of now, by
                                  category id (`rest` for Other), and the rows under it
  report.<widget>.*               the report planner, headless, over the last 12 months: one block
                                  for every datasource and dimension the builder's standard
                                  templates read, with the metrics they ask of it
                                  (`frontend/.../template-presets.ts`); its totals over all rows,
                                  and every row it draws, by month, category id or kind where the
                                  row is keyed by one, else by position

WHAT IS NOT, AND WHY:
  * The report templates a reader saved: their blocks read the same datasources as the probe
    above, and a saved template may change between two dumps; the probe does not.
  * The datasources no standard template reads (the cash-flow statement, top merchants by count,
    the age of money, the years table): a conversion of the planner that reaches one adds its
    block to the probe first, as #1849 did for cash flow by category and by account and a formula.
  * The PDF, the workbook and the CSV/accounting exports: they print the planner's and the list's
    figures, and #1850 changes their wire form (text for export) on purpose, which a parity check
    would read as a difference.
  * The assistant and the copilot digest: their figures are the services above, phrased.
  * The financial-health score, the alerts and the insight findings: scores and texts, not
    amounts; the amounts under them are the sections above.
  * The transaction list and an account's running balances: stored amounts, which #1847's own
    check (per column, count and sum in minor units) covers.

THE CLOCK. `app.core.timezone` is the one place the app reads the time from (`now_local`,
`now_utc`, `today_local`); the dump replaces the `datetime` that module reads, so every caller —
also one that imported `today_local` by name — sees noon of the chosen day. Two dumps with the
same `--today` measure the same day whatever day they run. SQLite's own clock is not moved; no
figure reads it. Without `--today` the dump takes today and holds it for the whole run.

THE DATABASE. The copy lives in a temporary directory that is removed afterwards. Before the app
is imported the app's own database setting is pointed at the copy, and during the dump every
module's `AsyncSessionLocal` is bound to it too, so no code path the dump runs can open the
database it was given. The app's log lines are silenced for the run: some carry amounts.

Stdlib and the app's own code only.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import math
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from datetime import date, datetime, tzinfo
from datetime import time as clock_time
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any

# Ensure backend/ is on sys.path when invoked directly or via importlib.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

#: The dump's own format. `compare` refuses two dumps of different formats.
FORMAT = 1

#: The copy's file name inside the dump's temporary directory.
COPY_NAME = "copy.db"

#: How many months back the cash flow, the rollover and the reports reach (the running month
#: included), and how many months the Insights page shows.
MONTHS = 12

#: A report row is named by its keys only where they carry no name from the ledger.
_SAFE_ROW_DIMENSIONS = frozenset({"month", "week", "date", "year", "cadence", "investment_kind"})

_ROWS = "transaction_count"
_BUDGET_METRICS = ("budget", "actual", "variance")
_RECURRING_METRICS = ("monthly_equivalent", "annual_cost", "occurrences")
_HOLDING_METRICS = ("value_eur", "position_count")
_FLOW_METRICS = ("income", "expense", "net", "transaction_count")

#: The report builder's standard templates, as datasources: every (datasource, dimensions,
#: metrics, filters) combination `frontend/src/components/reports/builder/template-presets.ts`
#: uses, one block each. The planner is asked the same questions a standard template asks it.
REPORT_PROBES: tuple[tuple[str, str, tuple[str, ...], tuple[str, ...], dict[str, Any]], ...] = (
    ("income-expense", "income_vs_expense_trend", ("month",), ("income", "expense", "net"), {}),
    ("top-categories", "top_categories_by_spend", ("category",), ("expense", _ROWS), {}),
    ("categories-per-month", "top_categories_by_spend", ("month",), ("expense",), {}),
    ("top-merchants", "top_merchants_by_volume", ("merchant",), ("amount", _ROWS), {}),
    ("net-worth", "net_worth_history", ("month",), ("net_worth",), {}),
    ("money-flow", "money_flow", ("source", "target"), ("amount",), {}),
    (
        "profit-loss",
        "profit_loss",
        ("line",),
        ("amount", "previous", "delta_pct"),
        {"compare_to": "previous_period"},
    ),
    ("balance-statement", "balance_statement", ("line",), ("amount",), {}),
    ("budget-vs-actual", "budget_vs_actual_envelope", ("category",), _BUDGET_METRICS, {}),
    ("fixed-costs-items", "fixed_costs", ("item",), _RECURRING_METRICS, {}),
    ("fixed-costs-categories", "fixed_costs", ("category",), ("monthly_equivalent",), {}),
    ("fixed-costs-months", "fixed_costs", ("month",), ("amount",), {}),
    ("subscriptions-items", "subscriptions", ("item",), _RECURRING_METRICS, {}),
    ("subscriptions-cadence", "subscriptions", ("cadence",), ("annual_cost",), {}),
    ("investments-month", "investment_value_history", ("month",), ("value_eur",), {}),
    ("investments-kind", "investment_value_history", ("investment_kind",), ("value_eur",), {}),
    ("investments-each", "investment_value_history", ("investment",), _HOLDING_METRICS, {}),
    ("volume", "transaction_volume_trend", ("month",), ("transaction_count",), {}),
    # No standard template reads these three; the planner's conversion reaches them (#1849).
    ("cashflow-categories", "cashflow_by_category", ("month", "category"), _FLOW_METRICS, {}),
    ("cashflow-accounts", "cashflow_by_account", ("month", "account"), _FLOW_METRICS, {}),
    ("formula-net", "formula", ("line",), ("value",), {"formula": "net"}),
)

#: Metrics that count rows rather than money: compared as whole numbers, no currency.
_COUNT_METRICS = frozenset({"transaction_count", "occurrences", "position_count"})
#: Metrics that are ratios: not money, not measured.
_RATIO_METRICS = frozenset({"delta_pct", "utilization_pct"})


# ── Figures ─────────────────────────────────────────────────────────────────────────────────────


def _exponent(currency: str) -> int:
    from app.core.money import minor_exponent

    return minor_exponent(currency)


def _as_decimal(value: Any) -> Decimal | None:
    """The exact decimal of a figure, or None where it is withheld (None, NaN, an infinity)."""
    if value is None:
        return None
    amount = getattr(value, "amount", None)
    if isinstance(amount, Decimal):  # a `Money` once a path is converted
        value = amount
    if isinstance(value, bool):
        raise TypeError("a figure is a number, not a bool")
    if isinstance(value, float):
        return Decimal(repr(value)) if math.isfinite(value) else None
    if isinstance(value, int | Decimal):
        number = Decimal(value)
        return number if number.is_finite() else None
    if isinstance(value, str):  # the export's text form (#1850)
        try:
            number = Decimal(value)
        except InvalidOperation:
            raise TypeError(f"a figure's text is a number, not {value!r}") from None
        return number if number.is_finite() else None
    raise TypeError(f"a figure is a number, not {type(value).__name__}")


def _text(value: Any) -> str:
    amount = getattr(value, "amount", None)
    if isinstance(amount, Decimal):
        return str(amount)
    return repr(value) if isinstance(value, float) else str(value)


def minor_units(value: Decimal, currency: str) -> int:
    """Whole minor units of ``currency``, rounded half away from zero (`ROUND_HALF_UP`)."""
    scaled = value.scaleb(_exponent(currency))
    return int(scaled.quantize(Decimal(1), rounding=ROUND_HALF_UP))


class Figures:
    """The named figures of one dump, each written once."""

    def __init__(self) -> None:
        self.entries: dict[str, dict[str, Any]] = {}

    def _put(self, name: str, entry: dict[str, Any]) -> None:
        if name in self.entries:
            raise ValueError(f"figure named twice: {name}")
        self.entries[name] = entry

    def money(self, name: str, value: Any, currency: str) -> None:
        # A converted path's `Money` names its own currency; a float is in the one the caller says.
        currency = str(getattr(value, "currency", None) or currency)
        exact = _as_decimal(value)
        if exact is None:
            # None, NaN or an infinity: `repr` and `str` write the second as "nan"/"NaN".
            withheld = "none" if value is None else "nan" if "nan" in _text(value).lower() else "inf"
            self._put(name, {"kind": "money", "currency": currency, "withheld": withheld})
            return
        self._put(
            name,
            {
                "kind": "money",
                "currency": currency,
                "value": _text(value),
                "minor": minor_units(exact, currency),
            },
        )

    def count(self, name: str, value: int) -> None:
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f"a count is an int, not {type(value).__name__}")
        self._put(name, {"kind": "count", "value": value})

    def failed(self, section: str, exc: BaseException) -> None:
        # The exception's type only: its message may carry an amount.
        self._put(f"section.{section}", {"kind": "error", "error": type(exc).__name__})


def _get(obj: Any, field: str) -> Any:
    return obj[field] if isinstance(obj, dict) else getattr(obj, field)


def _month_key(day: date) -> str:
    return f"{day.year:04d}-{day.month:02d}"


def _months_back(today: date, count: int) -> list[str]:
    """The running month and the ``count - 1`` before it, oldest first."""
    year, month = today.year, today.month
    keys: list[str] = []
    for _ in range(count):
        keys.append(f"{year:04d}-{month:02d}")
        year, month = (year, month - 1) if month > 1 else (year - 1, 12)
    return keys[::-1]


# ── Sections ────────────────────────────────────────────────────────────────────────────────────
#
# Each section reads through the handler the screen calls, as a function: the same composition of
# services the screen gets, offline, without a login. Its figures are what the screen is sent.


async def _accounts(db: Any, figures: Figures, today: date, base: str) -> None:
    from app.api.v1.endpoints.accounts import list_accounts

    for account in sorted(await list_accounts(include_hidden=True, db=db), key=lambda a: a.id):
        figures.money(f"account.{account.id}.balance", account.balance, account.currency or base)


async def _summary(db: Any, figures: Figures, today: date, base: str) -> None:
    from app.api.v1.endpoints.dashboard import get_summary

    summary = await get_summary(
        from_date=None, to_date=None, compare="yoy", db=db
    )
    figures.money("net_worth.now", summary.net_worth, base)
    for field in (
        "net_worth_delta_month",
        "total_income_month",
        "total_expenses_month",
        "cashflow_month",
        "investments_total",
        "accounts_balance_total",
        "accounts_balance_savings",
        "accounts_balance_non_savings",
        "yoy_income",
        "yoy_expenses",
        "yoy_cashflow",
        "yoy_net_worth_delta",
    ):
        figures.money(f"summary.{field}", _get(summary, field), base)


async def _net_worth_history(db: Any, figures: Figures, today: date, base: str) -> None:
    from app.api.v1.endpoints.dashboard_trends import get_net_worth_history

    points = await get_net_worth_history(from_date=None, to_date=None, db=db)
    last_of_month: dict[str, Any] = {}
    for point in sorted(points, key=lambda p: p.date):
        last_of_month[_month_key(point.date)] = point.balance
    for month, balance in last_of_month.items():
        figures.money(f"net_worth.{month}", balance, base)


async def _cashflow(db: Any, figures: Figures, today: date, base: str) -> None:
    from app.api.v1.endpoints.dashboard import get_cashflow

    first = date.fromisoformat(f"{_months_back(today, MONTHS)[0]}-01")
    points = await get_cashflow(from_date=first, to_date=today, db=db)
    # A month with no booking is not in the answer, and not in the dump: a conversion that drops
    # or adds a month shows as a figure missing on one side.
    figures.count("cashflow.months", len(points))
    for point in points:
        for field in ("income", "expenses", "net"):
            figures.money(f"cashflow.{point.month}.{field}", _get(point, field), base)


async def _safe_to_spend(db: Any, figures: Figures, today: date, base: str) -> None:
    from app.api.v1.endpoints.dashboard import get_safe_to_spend

    answer = await get_safe_to_spend(db=db)
    currency = answer.currency or base
    figures.money("buffer", answer.buffer, currency)
    figures.money("card_balances_due", answer.card_balances_due, currency)
    figures.money("safe_to_spend", answer.safe_to_spend, currency)
    figures.money("safe_to_spend.per_day", answer.per_day, currency)
    figures.money("safe_to_spend.upcoming_bills", answer.upcoming_bills, currency)
    figures.money("safe_to_spend.monthly_burn", answer.monthly_burn, currency)
    figures.count("safe_to_spend.bills", len(answer.bills))
    for card in sorted(answer.cards, key=lambda c: c.account_id):
        figures.money(f"card.{card.account_id}.due", card.amount, currency)
        native = card.currency or currency
        figures.money(f"card.{card.account_id}.due_native", card.native_amount, native)


_ENVELOPE_FIELDS = (
    "opening_balance",
    "budgeted_amount",
    "spent_amount",
    "available_amount",
    "refunded_amount",
    "own_spent_gross",
    "target_amount",
    "target_needed",
    "suggested_allocation",
    "planned_amount",
    "expected_end_of_month",
)
_BOARD_FIELDS = (
    "total_budgeted",
    "total_spent",
    "total_available",
    "ready_to_assign",
    "accounts_total",
    "total_to_target",
    "outside_spent",
    "total_overspent",
    "month_cost",
    "expected_income",
)


async def _envelopes(db: Any, figures: Figures, today: date, base: str) -> None:
    from app.api.v1.endpoints.budgets import get_envelopes

    month = _month_key(today)
    board = await get_envelopes(month_key=month, db=db)
    for field in _BOARD_FIELDS:
        figures.money(f"envelopes.{month}.{field}", _get(board, field), base)
    figures.count(f"envelopes.{month}.count", len(board.items))
    for item in sorted(board.items, key=lambda i: i.category_id):
        for field in _ENVELOPE_FIELDS:
            figures.money(f"envelope.{month}.{item.category_id}.{field}", _get(item, field), base)


async def _rollover(db: Any, figures: Figures, today: date, base: str) -> None:
    from app.services.budget_rollover import derived_boards

    boards = await derived_boards(db, month_keys=_months_back(today, MONTHS))
    for month in sorted(boards):
        for category_id in sorted(boards[month]):
            row = boards[month][category_id]
            for field in ("opening_balance", "budgeted_amount", "spent_amount", "available"):
                figures.money(f"rollover.{month}.{category_id}.{field}", _get(row, field), base)


def _recurring_figures(
    figures: Figures, prefix: str, items: list[Any], fields: tuple[str, ...], base: str
) -> None:
    """The monthly total of the active items, summed exactly; their count; each item by position.

    Positions follow the items' own keys (kind, then value), which no conversion changes, and the
    key itself is never written: it is a counterparty.
    """
    ordered = sorted(items, key=lambda i: (i.key_kind, i.key_value))
    active = [i for i in ordered if i.is_active]
    total = Decimal(0)
    withheld = False
    for item in active:
        exact = _as_decimal(item.monthly_equivalent)
        if exact is None:
            withheld = True
        else:
            total += exact
    figures.money(f"{prefix}.monthly_total", None if withheld else total, base)
    figures.count(f"{prefix}.count", len(ordered))
    figures.count(f"{prefix}.active", len(active))
    for position, item in enumerate(ordered, start=1):
        for field in fields:
            figures.money(f"{prefix}.item-{position:03d}.{field}", _get(item, field), base)


async def _recurring(db: Any, figures: Figures, today: date, base: str) -> None:
    from app.api.v1.endpoints.dashboard import get_recurring_expenses, get_recurring_income

    _recurring_figures(
        figures,
        "recurring.expenses",
        list(await get_recurring_expenses(db=db)),
        ("average_amount", "last_amount", "monthly_equivalent", "annual_cost"),
        base,
    )
    _recurring_figures(
        figures,
        "recurring.income",
        list(await get_recurring_income(db=db)),
        ("average_amount", "last_amount", "monthly_equivalent", "annual_amount"),
        base,
    )


_FORECAST_FIELDS = (
    "actual_income",
    "actual_expenses",
    "actual_net",
    "baseline_income",
    "baseline_expenses",
    "projected_income",
    "projected_expenses",
    "projected_net",
    "current_net_worth",
    "projected_net_worth",
    "current_balance",
    "projected_balance",
    "expected_income_remaining",
    "expected_expenses_remaining",
    "expected_net_remaining",
)


async def _forecast(db: Any, figures: Figures, today: date, base: str) -> None:
    from app.api.v1.endpoints.dashboard import get_forecast

    forecast = await get_forecast(db=db)
    for field in _FORECAST_FIELDS:
        figures.money(f"forecast.{field}", _get(forecast, field), base)
    figures.count("forecast.upcoming_recurring", len(forecast.upcoming_recurring))


async def _insights(db: Any, figures: Figures, today: date, base: str) -> None:
    from app.api.v1.endpoints.insights_page import read_month

    page = await read_month(m=_month_key(today), db=db)
    month = page.month
    if page.figures is not None:
        for field in ("spent", "income", "over"):
            figures.money(f"insights.{month}.{field}", _get(page.figures, field), base)
    for category in sorted(page.categories, key=lambda c: c.id):
        figures.money(f"insights.{month}.category.{category.id}.value", category.value, base)
        figures.money(f"insights.{month}.category.{category.id}.normal", category.normal, base)
    for point in page.cashflow:
        for field in ("income", "spent", "over"):
            name = f"insights.{month}.cashflow.{point.month}.{field}"
            figures.money(name, _get(point, field), base)
    for stand in page.net_worth:
        figures.money(f"insights.{month}.net_worth.{stand.month}", stand.value, base)
    if page.net_worth_change is not None:
        figures.money(f"insights.{month}.net_worth_change", page.net_worth_change.value, base)


async def _insights_years(db: Any, figures: Figures, today: date, base: str) -> None:
    from app.services.insights_years import build_years

    # The year lens over the latest window and the month lens over the last full year: every row's
    # cell as spent and in prices of now, and the rows under the table. The income lens and the
    # savings rate are shares, not amounts.
    for lens in ("year", "month"):
        table = await build_years(db, lens, None)
        rows = {row["id"]: row for row in [*table["all_rows"], *table["rows"]]}
        for rid in sorted(rows):
            for column, cell in zip(table["columns"], rows[rid]["cells"], strict=True):
                for field in ("shown", "real"):
                    name = f"insights_years.{lens}.{rid}.{column}.{field}"
                    figures.money(name, cell[field], base)
        for kind in sorted(table["foot"]):
            if kind == "savings_rate":
                continue
            for column, cell in zip(table["columns"], table["foot"][kind], strict=True):
                for field in ("shown", "real"):
                    name = f"insights_years.{lens}.foot.{kind}.{column}.{field}"
                    figures.money(name, cell[field], base)


def _row_key(row: dict[str, Any], dimensions: tuple[str, ...], position: int) -> str:
    """A report row's name: its keys where none is a name from the ledger, else its position.

    A category is named by its id. A merchant, a recurring item, a statement line or a money-flow
    node is a name from the ledger, so such a row is `row-<position>` in the planner's own order,
    which follows the figures: a conversion that moves one of them may reorder the rows, and that
    shows as differences too.
    """
    parts: list[str] = []
    for dimension in dimensions:
        if dimension == "category" and row.get("category_id") is not None:
            parts.append(str(row["category_id"]))
        elif dimension in _SAFE_ROW_DIMENSIONS and row.get(dimension) is not None:
            parts.append(str(row[dimension]))
        else:
            return f"row-{position:03d}"
    return ".".join(parts)


async def _reports(db: Any, figures: Figures, today: date, base: str) -> None:
    from app.services.report_planner import build_report_render_payload
    from app.services.report_templates import validate_template_config

    months = _months_back(today, MONTHS)
    widgets: list[dict[str, Any]] = []
    layout: list[dict[str, Any]] = []
    for index, (widget_id, key, dimensions, metrics, filters) in enumerate(REPORT_PROBES):
        widgets.append(
            {
                "id": widget_id,
                "type": "table",
                "datasource": {
                    "key": key,
                    "dimensions": list(dimensions),
                    "metrics": list(metrics),
                    # What `template-presets.ts` gives every datasource that has the choice.
                    "filters": {"exclude_internal": True, "include_inactive": False, **filters},
                },
            }
        )
        layout.append({"widgetId": widget_id, "x": 0, "y": index, "w": 12, "h": 1})
    payload = await build_report_render_payload(
        db=db,
        config_json=validate_template_config({"layout": layout, "widgets": widgets}),
        from_date=date.fromisoformat(f"{months[0]}-01"),
        to_date=today,
        runtime_filters={},
    )
    probes = {probe[0]: probe for probe in REPORT_PROBES}
    for widget in payload["resolved_widgets"]:
        widget_id = widget["widget_id"]
        _, _, dimensions, metrics, _ = probes[widget_id]
        money_metrics = [m for m in metrics if m not in _COUNT_METRICS and m not in _RATIO_METRICS]
        figures.count(f"report.{widget_id}.rows", int(widget["total_rows"]))
        totals = widget["question"]["totals"] or {}
        for metric in money_metrics:
            if metric in totals:
                figures.money(f"report.{widget_id}.total.{metric}", totals[metric], base)
        for metric in metrics:
            if metric in _COUNT_METRICS and metric in totals:
                figures.count(f"report.{widget_id}.total.{metric}", int(totals[metric]))
        for position, row in enumerate(widget["dataset"], start=1):
            key = _row_key(row, dimensions, position)
            for metric in money_metrics:
                if metric in row:
                    figures.money(f"report.{widget_id}.{key}.{metric}", row[metric], base)


SECTIONS: tuple[tuple[str, Callable[[Any, Figures, date, str], Awaitable[None]]], ...] = (
    ("accounts", _accounts),
    ("summary", _summary),
    ("net_worth_history", _net_worth_history),
    ("cashflow", _cashflow),
    ("safe_to_spend", _safe_to_spend),
    ("envelopes", _envelopes),
    ("rollover", _rollover),
    ("recurring", _recurring),
    ("forecast", _forecast),
    ("insights", _insights),
    ("insights_years", _insights_years),
    ("reports", _reports),
)


# ── The clock, the copy and the sessions ────────────────────────────────────────────────────────


@contextmanager
def frozen_clock(day: date) -> Iterator[None]:
    """Every clock read of the app answers noon of ``day`` in the installation's time zone.

    Noon, so the local day and the UTC day agree (the test suite's `--travel-to` does the same).
    """
    import app.core.timezone as timezone_module

    real = vars(timezone_module)["datetime"]
    instant = datetime.combine(day, clock_time(12, 0), tzinfo=timezone_module.local_tz())
    vars(timezone_module)["datetime"] = _FrozenDatetime(instant)
    try:
        yield
    finally:
        vars(timezone_module)["datetime"] = real


class _FrozenDatetime:
    """What `app.core.timezone` reads as `datetime` during a dump: `now()` answers one instant,
    and every other attribute is the real class's."""

    def __init__(self, instant: datetime) -> None:
        self._instant = instant

    def now(self, tz: tzinfo | None = None) -> datetime:
        # Without a zone `datetime.now()` is the machine's local wall clock, naive.
        if tz is None:
            return self._instant.astimezone().replace(tzinfo=None)
        return self._instant.astimezone(tz)

    def __getattr__(self, name: str) -> Any:
        return getattr(datetime, name)


def copy_database(source: Path, target: Path) -> None:
    """A consistent copy of ``source`` (its write-ahead log included), read-only on the source.

    `immutable` when no `-wal` is beside it: plain `mode=ro` creates a `-wal` and a `-shm` there
    (#1997; `verify_money_migration.read_only_engine` has the measurement).
    """
    real = source.resolve()
    flags = "mode=ro" if Path(f"{real}-wal").exists() else "mode=ro&immutable=1"
    reader = sqlite3.connect(f"{real.as_uri()}?{flags}", uri=True)
    try:
        writer = sqlite3.connect(target)
        try:
            reader.backup(writer)
        finally:
            writer.close()
    finally:
        reader.close()


@contextmanager
def _sessions_on(maker: Any) -> Iterator[None]:
    """Bind every loaded module's `AsyncSessionLocal` to ``maker`` for the duration."""
    import app.core.database as database_module

    real = database_module.AsyncSessionLocal
    patched = [
        module
        for module in list(sys.modules.values())
        if getattr(module, "AsyncSessionLocal", None) is real
    ]
    for module in patched:
        vars(module)["AsyncSessionLocal"] = maker
    try:
        yield
    finally:
        for module in patched:
            vars(module)["AsyncSessionLocal"] = real


def _clear_process_caches() -> None:
    """Forget the in-process memos a figure can come from, so a dump reads its own database."""
    from app.services import fx, recurring_expenses

    fx._invalidate_rates_cache()
    recurring_expenses.invalidate_recurring_cache()


async def dump_figures(database: Path, today: date) -> tuple[Figures, str]:
    """Every section's figures, read from ``database`` (a copy already) under a frozen clock."""
    from sqlalchemy import event
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool

    import app.models  # noqa: F401 — register every table on the metadata
    from app.core.database import _configure_sqlite_pragmas
    from app.services import fx

    engine = create_async_engine(
        f"sqlite+aiosqlite:///{database}",
        connect_args={"check_same_thread": False, "timeout": 30},
        poolclass=NullPool,
    )
    event.listen(engine.sync_engine, "connect", _configure_sqlite_pragmas)
    maker = async_sessionmaker(
        bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )
    figures = Figures()
    try:
        with frozen_clock(today), _sessions_on(maker):
            _clear_process_caches()
            async with maker() as session:
                base = await fx.get_base_currency(session)
            for name, section in SECTIONS:
                async with maker() as session:
                    try:
                        await section(session, figures, today, base)
                    except Exception as exc:  # recorded, and the next section still runs
                        figures.failed(name, exc)
                    finally:
                        await session.rollback()
    finally:
        await engine.dispose()
    return figures, base


def dump(
    source: Path, out: Path, today: date | None = None, *, scratch: Path | None = None
) -> dict[str, Any]:
    """Copy ``source``, measure it, write ``out``; returns the dump. Never writes ``source``.

    ``scratch`` is the empty directory the copy goes into (made here when not given); it is
    removed afterwards either way.
    """
    if not source.is_file():
        raise FileNotFoundError(f"no database at {source}")
    if out.resolve() == source.resolve():
        raise ValueError("--out names the database itself")
    scratch = scratch or Path(tempfile.mkdtemp(prefix="balance-parity-"))
    try:
        copy = scratch / COPY_NAME
        copy_database(source, copy)
        if today is None:
            from app.core.timezone import today_local

            today = today_local()
        figures, base = asyncio.run(dump_figures(copy, today))
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    document = {
        "format": FORMAT,
        "today": today.isoformat(),
        "base_currency": base,
        "figures": dict(sorted(figures.entries.items())),
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(document, handle, indent=1, sort_keys=False)
        handle.write("\n")
    os.chmod(out, 0o600)
    return document


# ── Compare ─────────────────────────────────────────────────────────────────────────────────────


def _load(path: Path) -> dict[str, Any]:
    document = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict) or document.get("format") != FORMAT:
        raise ValueError(f"{path} is not a money_parity dump of format {FORMAT}")
    return document


def _difference(left: dict[str, Any] | None, right: dict[str, Any] | None) -> str | None:
    """Why two entries of one name differ, or None when they are equal to the cent."""
    if left is None or right is None:
        return "missing in the first dump" if left is None else "missing in the second dump"
    if left["kind"] == "error" or right["kind"] == "error":
        return "a section failed, nothing measured"
    if left["kind"] != right["kind"]:
        return "a money figure on one side, a count on the other"
    if left["kind"] == "count":
        return None if left["value"] == right["value"] else "differs"
    if left["currency"] != right["currency"]:
        return "in another currency"
    if "withheld" in left or "withheld" in right:
        if "withheld" in left and "withheld" in right:
            return None
        return f"withheld in the {'first' if 'withheld' in left else 'second'} dump only"
    return None if left["minor"] == right["minor"] else "differs"


def _shown(entry: dict[str, Any] | None) -> str:
    if entry is None:
        return "-"
    if entry["kind"] == "error":
        return f"error {entry['error']}"
    if entry["kind"] == "count":
        return str(entry["value"])
    if "withheld" in entry:
        return f"withheld ({entry['withheld']})"
    return f"{entry['value']} {entry['currency']}"


def compare(
    first: dict[str, Any],
    second: dict[str, Any],
    *,
    show_amounts: bool = False,
    every_line: bool = False,
) -> tuple[int, list[str]]:
    """Compare two dumps. Returns the number of differences and the lines to print."""
    lines: list[str] = []
    differences = 0
    if first["today"] != second["today"]:
        differences += 1
        lines.append("FAIL meta.today — the dumps measure different days")
    if first.get("base_currency") != second.get("base_currency"):
        differences += 1
        lines.append("FAIL meta.base_currency — the dumps are in different base currencies")
    a, b = first["figures"], second["figures"]
    for name in sorted(a.keys() | b.keys()):
        why = _difference(a.get(name), b.get(name))
        if why is None:
            if every_line:
                lines.append(f"PASS {name}" + (f"  {_shown(a[name])}" if show_amounts else ""))
            continue
        differences += 1
        line = f"FAIL {name} — {why}"
        if show_amounts:
            line += f"  {_shown(a.get(name))} -> {_shown(b.get(name))}"
        lines.append(line)
    total = len(a.keys() | b.keys())
    lines.append(
        f"compare: {total} figures, "
        + ("all equal to the cent" if differences == 0 else f"{differences} difference(s)")
    )
    return differences, lines


# ── Seed ────────────────────────────────────────────────────────────────────────────────────────


async def _seed(out: Path, household: str) -> None:
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

    import app.models  # noqa: F401 — register every table on the metadata
    from app.models.base import Base
    from app.services.demo_data import build_household

    engine = create_async_engine(
        f"sqlite+aiosqlite:///{out}", connect_args={"check_same_thread": False}
    )
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(
            bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
        )
        async with maker() as session:
            await session.run_sync(build_household, household)
            await session.commit()
    finally:
        await engine.dispose()


def seed(household: str, out: Path, today: date | None = None) -> date:
    """Build ``household``'s demo database into the new file ``out``; returns its day."""
    if out.exists():
        raise FileExistsError(f"{out} exists; the seed writes a new file only")
    out.parent.mkdir(parents=True, exist_ok=True)
    if today is None:
        from app.core.timezone import today_local

        today = today_local()
    with frozen_clock(today):
        asyncio.run(_seed(out, household))
    return today


# ── Command line ────────────────────────────────────────────────────────────────────────────────


def _day(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError("a day is YYYY-MM-DD") from None


@contextmanager
def _app_pointed_at(database: Path) -> Iterator[None]:
    """The app's database setting names ``database`` and its log lines are off, for the run.

    Set before the app is imported, the setting is the one the app's own engine is built from, so
    a code path that opens a session of its own reaches ``database`` and never the install's.
    The log lines stay out because some carry amounts, and this output is pasted.
    """
    before = os.environ.get("DATABASE_URL")
    silenced = logging.root.manager.disable
    os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{database}"
    logging.disable(logging.CRITICAL)
    try:
        yield
    finally:
        logging.disable(silenced)
        if before is None:
            del os.environ["DATABASE_URL"]
        else:
            os.environ["DATABASE_URL"] = before


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The money conversion's parity instrument.")
    commands = parser.add_subparsers(dest="command", required=True)
    dump_parser = commands.add_parser("dump", help="measure a copy of a database")
    dump_parser.add_argument("--db", type=Path, required=True, help="the database (never written)")
    dump_parser.add_argument("--out", type=Path, required=True, help="the dump to write (0600)")
    dump_parser.add_argument("--today", type=_day, default=None, help="the day, YYYY-MM-DD")
    dump_parser.add_argument("--workdir", type=Path, default=None, help="where the copy goes")
    compare_parser = commands.add_parser("compare", help="compare two dumps to the cent")
    compare_parser.add_argument("first", type=Path)
    compare_parser.add_argument("second", type=Path)
    compare_parser.add_argument("--show-amounts", action="store_true", help="print the values too")
    compare_parser.add_argument("--all", action="store_true", help="print the equal figures too")
    seed_parser = commands.add_parser("seed", help="build a demo household into a new database")
    seed_parser.add_argument("--household", choices=("nl", "us"), required=True)
    seed_parser.add_argument("--out", type=Path, required=True, help="the new database file")
    seed_parser.add_argument("--today", type=_day, default=None, help="the day to build it for")
    args = parser.parse_args(argv)

    if args.command == "compare":
        try:
            first, second = _load(args.first), _load(args.second)
            differences, lines = compare(
                first, second, show_amounts=args.show_amounts, every_line=args.all
            )
        except (OSError, ValueError) as exc:
            print(f"compare: {exc}", file=sys.stderr)
            return 2
        print("\n".join(lines))
        return 1 if differences else 0

    started = time.monotonic()
    if args.command == "seed":
        with _app_pointed_at(args.out):
            day = seed(args.household, args.out, args.today)
        seconds = time.monotonic() - started
        print(f"seed: {args.household} household for {day.isoformat()} in {seconds:.1f} s")
        return 0

    scratch = Path(tempfile.mkdtemp(prefix="balance-parity-", dir=args.workdir))
    with _app_pointed_at(scratch / COPY_NAME):
        document = dump(args.db, args.out, args.today, scratch=scratch)
    figures = document["figures"]
    failed = sorted(name for name, entry in figures.items() if entry["kind"] == "error")
    withheld = sum(1 for entry in figures.values() if "withheld" in entry)
    print(
        f"dump: {len(figures)} figures ({withheld} withheld) for {document['today']} "
        f"in {time.monotonic() - started:.1f} s"
    )
    for name in failed:
        print(f"dump: {name} failed ({figures[name]['error']}); its figures are missing")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
