"""money in whole minor units beside every money Float, the base currency, and the ECB quote as text

Revision ID: 4f7a2c9e1b85
Revises: c3a1f7e5b208
Create Date: 2026-09-30

#1847, step 3 of the exact-money plan the owner approved on 30 September 2026 (#1811). The expand
half of an expand/contract pair: every money column gains an INTEGER twin in the smallest unit of
its currency, filled here and kept equal from here on; nothing reads the twins yet. The Float
columns go in the contract step (#1852), a release later.

WHAT IT ADDS.
- `<column>_minor` beside each of the 29 money columns in MONEY_COLUMNS: the value times ten to
  the power of its currency's ISO 4217 exponent. The currency is the one on the row, else the one
  of the row it belongs to (account, asset, investment, transaction), else the base currency. Three
  columns sit beside a `currency` column and are nevertheless kept in the base currency by the code
  that reads them (`savings_goal`, `low_balance_threshold`, `expected_monthly_payout`): they take
  the base, as their readers do.
- The base-currency setting: an `app_settings` row `BASE_CURRENCY` = `EUR`, the currency every
  installation has computed in until now.
- `quote` beside `exchange_rates.rate` and `exchange_rate_history.rate`: the ECB's figure as
  published, units per euro, as exact text. `rate` holds its inverse (`fx.refresh_rates` stores
  `1.0 / per_eur`); the quote is recovered as the shortest decimal text q, at most QUOTE_MAX_DIGITS
  significant digits, for which `1.0 / float(q) == rate` exactly. CoinGecko rows keep NULL: that
  source publishes euros per coin, the other direction, and `rate` already holds its number as sent,
  so a units-per-euro quote would be a computed inverse rather than a published figure.
- `money_migration_checks`, the control table (below), and the triggers (below).

WHAT IT REFUSES, BEFORE IT CHANGES ANYTHING. A value further than TOLERANCE_MINOR of a minor unit
from a whole minor unit, a value that is not a finite number, a value beyond the range a double
holds exactly, and a rate whose quote cannot be recovered. Each stops the migration with the table,
the column and the number of rows, never a value; nothing is rounded silently. Every column is read
first, so one run names every problem.

ROLLED BACK WHOLE, and why the first write is a row. SQLite's DDL is transactional, but the driver
opens a transaction only before its first INSERT/UPDATE/DELETE: measured on 30 September 2026, a
migration that added a column and then raised left the column, a new table and a trigger behind,
with `alembic_version` unmoved, so the next run failed on "duplicate column". The same migration
with one INSERT first rolled back entirely. So `upgrade()` writes the base-currency row before its
first ALTER, and `downgrade()` deletes it before its first DROP.

THE DUAL WRITE IS A TRIGGER, NOT AN ORM EVENT, because a bulk `update()` and a raw `text()` UPDATE
never reach an ORM event. Per money column: `_ins` (AFTER INSERT), `_upd` (AFTER UPDATE OF the
column and whatever decides its currency), and for a borrowed currency `_ref` on the row it borrows
from (AFTER UPDATE OF its currency). `money_minor_base_ins`/`_upd` on `app_settings` follow a change
of the base. Two `_quote_stale` triggers empty a quote whose rate changed without it, so a quote is
either exact or NULL. The rule in SQL is `ROUND(ROUND(x * 10^e, 6))`: SQLite's ROUND is half away
from zero, and the inner ROUND takes off the binary noise first. MEASURED on 30 September 2026 over
the 20,000 half-cent ties between -100 and 100 (1.005, 2.675, ...): a plain `ROUND(x * 100)` differs
from `Decimal(repr(x))` rounded half away from zero on 1,144 of them (1.005 gives 100, not 101);
the two-step form differs on none. A value on a whole minor unit gives the same integer both ways.
A value off one, which only a computed column gets through (#1878), need not: the inner ROUND takes
whatever lies less than half a millionth of a minor unit under a half for the half, so 12.344999996
is 1235 cents to the triggers and 1234 to `Decimal`. A computed column is therefore filled, and its
control figures taken, with this SQL itself (`planned_minor`, `figures`): the fill, every later
firing of a trigger over the same Float, and `verify_money_migration` give a row one integer.

THE CONTROL TABLE. Before the fill (from the Float columns, with float arithmetic, as the app
computes; inside the write transaction since #1997, so no other writer lands between them and the
fill) and after it (from the minor columns, with integer arithmetic), per figure: every money
column per currency (count and sum), every account the totals count (its balance by
`card_balance.measured`'s rule, the term `account_balances` sums), every account's bookings per
currency (count and sum), every envelope's closing identity (opening + budgeted - spent -
rollover_out - closing), and every month's last net-worth snapshot. A float figure is brought to
minor units once, half away from zero; a column the app computes (`DERIVED_COLUMNS`) is summed row
by row as the migration rounds it, so the two sides agree on what was decided. One figure that
differs fails the migration. The rows of a computed column that were off a whole minor unit and
were rounded are counted per column (phase `rounded`, #1878), and the run says the count.
Those figures come from the SQL that filled the column, so they cannot catch a fault in it: every
twin of a computed column is also held to its Float in Python's Decimal, no further from it than
one rounding takes it (`far_from_their_floats`, #1997).
`scripts/verify_money_migration.py` reads the table and re-derives every figure, read-only.

NO `batch_alter_table`. On `transactions` it rebuilds the table and loses the FTS5 triggers
(migration 037, `test_fts5_triggers.py`); `op.add_column` is a plain ALTER TABLE in SQLite and
rebuilds nothing, so it is used everywhere, and `downgrade()` uses SQLite's own DROP COLUMN.

EXPAND-ONLY. New nullable columns, a new table, a settings row and triggers. The previous code
never names any of them; its writes keep the twins equal through the triggers, so a code-only
rollback is safe.

A FROZEN COPY. The exponent table, the account rule and the column list are written into this file
as they stand on 30 September 2026, because a migration must not import app code;
`tests/test_money_minor_migration.py` compares the exponents with `app/core/money.py` once that
module exists.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Iterable
from decimal import ROUND_HALF_UP, Context, Decimal
from typing import Any, NamedTuple

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "4f7a2c9e1b85"
down_revision: str | None = "c3a1f7e5b208"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

BASE_CURRENCY_KEY = "BASE_CURRENCY"
#: The base of every installation that exists today: all of them computed in euros.
EXISTING_BASE = "EUR"

#: ISO 4217 minor-unit exponents. Two for every code not listed, and for a code that is no currency.
ZERO_DECIMALS: frozenset[str] = frozenset(
    {"BIF", "CLP", "DJF", "GNF", "ISK", "JPY", "KMF", "KRW", "PYG", "RWF", "UGX", "UYI", "VND", "VUV",
     "XAF", "XOF", "XPF"}
)
THREE_DECIMALS: frozenset[str] = frozenset({"BHD", "IQD", "JOD", "KWD", "LYD", "OMR", "TND"})

#: How far from a whole minor unit a value may lie and still be that unit: float noise, not money.
TOLERANCE_MINOR = Decimal("0.000001")
#: The largest minor amount a double holds exactly (2**53 is 9.007e15); beyond it there is no exact
#: integer to write, in Python or in the trigger.
MAX_EXACT_MINOR = 9_000_000_000_000_000
#: An ECB quote has at most seven significant digits; ten leaves room without admitting a guess.
QUOTE_MAX_DIGITS = 10
#: The source whose `rate` is its published number as sent (euros per coin), not an inverse.
UNQUOTED_SOURCES = frozenset({"coingecko"})

ROW = "row"
REF = "ref"
BASE = "base"


class MoneyColumn(NamedTuple):
    table: str
    column: str
    #: ROW: the row's own `currency`; REF: the `currency` of `parent` whose `id` is `fk`; BASE.
    source: str
    parent: str | None = None
    fk: str | None = None

    @property
    def name(self) -> str:
        return f"{self.table}.{self.column}"

    @property
    def minor(self) -> str:
        return f"{self.column}_minor"


MONEY_COLUMNS: tuple[MoneyColumn, ...] = (
    MoneyColumn("transactions", "amount", ROW),
    MoneyColumn("accounts", "balance", ROW),
    # Beside `currency`, but in the base by their readers: dashboard_trends compares the goal in
    # euros, alerts compare the threshold in euros (#1709).
    MoneyColumn("accounts", "savings_goal", BASE),
    MoneyColumn("accounts", "low_balance_threshold", BASE),
    MoneyColumn("account_balance_adjustments", "old_balance", REF, "accounts", "account_id"),
    MoneyColumn("account_balance_adjustments", "new_balance", REF, "accounts", "account_id"),
    MoneyColumn("account_balance_adjustments", "delta", REF, "accounts", "account_id"),
    MoneyColumn("account_balance_snapshots", "balance", REF, "accounts", "account_id"),
    MoneyColumn("categories", "monthly_budget", BASE),
    MoneyColumn("categories", "target_amount", BASE),
    MoneyColumn("crypto_wallets", "balance_eur", BASE),
    MoneyColumn("net_worth_snapshots", "total_balance", BASE),
    MoneyColumn("manual_assets", "current_value", ROW),
    MoneyColumn("manual_asset_valuations", "value", REF, "manual_assets", "asset_id"),
    # A receipt's amount is matched against its booking, in the booking's currency.
    MoneyColumn("transaction_attachments", "extracted_amount", REF, "transactions", "transaction_id"),
    MoneyColumn("budget_envelopes", "opening_balance", BASE),
    MoneyColumn("budget_envelopes", "budgeted_amount", BASE),
    MoneyColumn("budget_envelopes", "spent_amount", BASE),
    MoneyColumn("budget_envelopes", "rollover_in", BASE),
    MoneyColumn("budget_envelopes", "rollover_out", BASE),
    MoneyColumn("budget_envelopes", "closing_balance", BASE),
    MoneyColumn("budget_envelope_postings", "amount", BASE),
    MoneyColumn("investment_snapshots", "value_eur", REF, "investments", "investment_id"),
    MoneyColumn("rules", "amount_min", BASE),
    MoneyColumn("rules", "amount_max", BASE),
    MoneyColumn("investments", "current_value", ROW),
    MoneyColumn("investments", "cost_basis", ROW),
    # The UPO's figure, in euros by its doc and its reader, whatever `currency` the holding has.
    MoneyColumn("investments", "expected_monthly_payout", BASE),
    MoneyColumn("scenario_events", "amount", ROW),
)

#: COLUMNS THE APP COMPUTES rather than stores as stated: a converted total, a quantity times a
#: rate, a walk, a difference. On an installation with an account in another currency these can
#: legitimately hold a value that is not a whole cent. The approved plan (#1811, point 3) stopped on
#: every such value, these columns included; the owner's decision of 1 October 2026 (#1878) is the
#: one line below, True: such a value is rounded once, half away from zero, in these columns only,
#: and the control table counts the rows it rounded per column (phase `rounded`). A value off a whole
#: minor unit in any other column still stops the migration. Their writers today: the nightly
#: net-worth snapshot (`sync_service`, converted at the day's rates), `crypto_service`
#: (balance_native x rate), the investment snapshots, the per-account balance walk, and a stated
#: balance's `new - old`.
DERIVED_COLUMNS: frozenset[str] = frozenset(
    {
        "net_worth_snapshots.total_balance",
        "crypto_wallets.balance_eur",
        "investment_snapshots.value_eur",
        "account_balance_snapshots.balance",
        "account_balance_adjustments.delta",
    }
)
ROUND_DERIVED_OFF_CENT = True

RATE_TABLES: tuple[str, ...] = ("exchange_rates", "exchange_rate_history")

#: `card_balance` as of this revision: the balance sources a total may add up, and the rule that
#: withholds a synced card or debt account whose positive balance no sign established.
COUNTABLE_BALANCE_SOURCES = (None, "provider", "transactions", "user", "transfers")
SIGNED_KINDS = ("card", "debt")
#: `core.constants.MONEY_EPSILON` as of this revision.
MONEY_EPSILON = Decimal("0.005")

#: How far a computed column's twin may lie from its Float, in minor units (#1997): half of one, the
#: TOLERANCE_MINOR the triggers' inner ROUND takes for a half, and the noise of a double that large.
HALF_MINOR = Decimal("0.5")
DOUBLE_NOISE = Decimal(2) ** -50

CHECKS_TABLE = "money_migration_checks"
BASE_SQL = f"(SELECT value FROM app_settings WHERE key = '{BASE_CURRENCY_KEY}')"  # noqa: S608 — a constant key

logger = logging.getLogger("alembic.runtime.migration")


class Refused(RuntimeError):
    """The data holds a value this migration will not convert; nothing was changed."""


# ── The rule, in Python and in SQL ───────────────────────────────────────────────────────────────

def exponent(code: str | None) -> int:
    upper = (code or "").upper()
    if upper in ZERO_DECIMALS:
        return 0
    if upper in THREE_DECIMALS:
        return 3
    return 2


def exact(value: Any) -> Decimal | None:
    """The decimal a stored number stands for (`repr`, the shortest text that reads back as it)."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return Decimal(repr(value)) if isinstance(value, float) else Decimal(value)


#: Wide enough to hold any double as an integer (1.8e308), so no quantize below ever overflows.
_WIDE = Context(prec=400)


def half_away(value: Decimal) -> int:
    """Round once, half away from zero (Decimal's ROUND_HALF_UP rounds the magnitude)."""
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP, context=_WIDE))


def minor_of(value: Any, code: str | None, *, round_off_cent: bool = False) -> int | None:
    """`value` in whole minor units of `code`, or None where it is not one (see the docstring)."""
    number = exact(value)
    if number is None:
        return None
    scaled = number.scaleb(exponent(code))
    if abs(scaled) > MAX_EXACT_MINOR:
        return None
    whole = half_away(scaled)
    if abs(scaled - whole) > TOLERANCE_MINOR and not round_off_cent:
        return None
    return whole


def ecb_quote(rate: Any) -> str | None:
    """The shortest decimal text q with `1.0 / float(q) == rate`, or None when there is none."""
    if isinstance(rate, bool) or not isinstance(rate, int | float):
        return None
    rate = float(rate)
    if not math.isfinite(rate) or rate <= 0:
        return None
    inverse = 1.0 / rate
    for digits in range(1, QUOTE_MAX_DIGITS + 1):
        nearest = Decimal(f"{inverse:.{digits - 1}e}")
        step = Decimal(1).scaleb(nearest.adjusted() - (digits - 1))
        for candidate in (nearest, nearest - step, nearest + step):
            if candidate > 0 and 1.0 / float(candidate) == rate:
                return format(candidate.normalize(), "f")
    return None


def currency_sql(col: MoneyColumn, row: str) -> str:
    """The currency of `row` (a table alias or NEW) for `col`, upper-cased, the base as fallback."""
    if col.source == ROW:
        own = f"{row}.currency"
    elif col.source == REF:
        own = f"(SELECT p.currency FROM {col.parent} AS p WHERE p.id = {row}.{col.fk})"  # noqa: S608 — names from MONEY_COLUMNS
    else:
        return f"UPPER(COALESCE({BASE_SQL}, '{EXISTING_BASE}'))"
    return f"UPPER(COALESCE({own}, {BASE_SQL}, '{EXISTING_BASE}'))"


def scale_sql(currency: str) -> str:
    zero = " ".join(f"WHEN '{c}' THEN 1" for c in sorted(ZERO_DECIMALS))
    three = " ".join(f"WHEN '{c}' THEN 1000" for c in sorted(THREE_DECIMALS))
    return f"(CASE {currency} {zero} {three} ELSE 100 END)"


def minor_sql(value: str, currency: str) -> str:
    """The trigger's rule: NULL for what has no exact integer, else ROUND(ROUND(x * 10^e, 6))."""
    scaled = f"({value} * {scale_sql(currency)})"
    return (
        f"(CASE WHEN typeof({value}) NOT IN ('real', 'integer') OR ABS({scaled}) > {MAX_EXACT_MINOR} "
        f"THEN NULL ELSE CAST(ROUND(ROUND({scaled}, 6)) AS INTEGER) END)"
    )


# ── The triggers ─────────────────────────────────────────────────────────────────────────────────

def trigger_name(col: MoneyColumn, kind: str) -> str:
    return f"money_minor_{col.table}_{col.column}_{kind}"


def trigger_ddl() -> dict[str, str]:
    """Every trigger this migration creates, by name."""
    ddl: dict[str, str] = {}
    for col in MONEY_COLUMNS:
        value = minor_sql(f"NEW.{col.column}", currency_sql(col, "NEW"))
        set_new = f"UPDATE {col.table} SET {col.minor} = {value} WHERE rowid = NEW.rowid;"  # noqa: S608 — names from MONEY_COLUMNS
        watched = [col.column]
        if col.source == ROW:
            watched.append("currency")
        elif col.source == REF:
            watched.append(str(col.fk))
        ddl[trigger_name(col, "ins")] = (
            f"CREATE TRIGGER {trigger_name(col, 'ins')} AFTER INSERT ON {col.table} BEGIN {set_new} END"
        )
        ddl[trigger_name(col, "upd")] = (
            f"CREATE TRIGGER {trigger_name(col, 'upd')} AFTER UPDATE OF {', '.join(watched)} "
            f"ON {col.table} BEGIN {set_new} END"
        )
        if col.source == REF:
            parent_currency = f"UPPER(COALESCE(NEW.currency, {BASE_SQL}, '{EXISTING_BASE}'))"
            follow = f"UPDATE {col.table} SET {col.minor} = {minor_sql(col.column, parent_currency)} WHERE {col.fk} = NEW.id;"  # noqa: S608 — names from MONEY_COLUMNS
            ddl[trigger_name(col, "ref")] = (
                f"CREATE TRIGGER {trigger_name(col, 'ref')} AFTER UPDATE OF currency ON {col.parent} "
                f"BEGIN {follow} END"
            )
    base_currency = f"UPPER(COALESCE(NEW.value, '{EXISTING_BASE}'))"
    rebase = " ".join(
        f"UPDATE {col.table} SET {col.minor} = {minor_sql(col.column, base_currency)};"  # noqa: S608 — names from MONEY_COLUMNS
        for col in MONEY_COLUMNS
        if col.source == BASE
    )
    guard = f"WHEN NEW.key = '{BASE_CURRENCY_KEY}'"
    ddl["money_minor_base_ins"] = f"CREATE TRIGGER money_minor_base_ins AFTER INSERT ON app_settings {guard} BEGIN {rebase} END"
    ddl["money_minor_base_upd"] = (
        f"CREATE TRIGGER money_minor_base_upd AFTER UPDATE OF value ON app_settings {guard} BEGIN {rebase} END"
    )
    for table in RATE_TABLES:
        name = f"{table}_quote_stale"
        empty = f"UPDATE {table} SET quote = NULL WHERE rowid = NEW.rowid;"  # noqa: S608 — names from RATE_TABLES
        ddl[name] = (
            f"CREATE TRIGGER {name} AFTER UPDATE OF rate ON {table} "
            f"WHEN NEW.rate IS NOT OLD.rate AND NEW.quote IS OLD.quote BEGIN {empty} END"
        )
    return ddl


# ── Reading, checking and the control figures ────────────────────────────────────────────────────

def _rows(bind: Any, sql: str) -> list[Any]:
    return list(bind.execute(sa.text(sql)).fetchall())


def base_currency(bind: Any) -> str:
    row = bind.execute(
        sa.text("SELECT value FROM app_settings WHERE key = :key"), {"key": BASE_CURRENCY_KEY}
    ).fetchone()
    return (row[0] if row and row[0] else EXISTING_BASE).upper()


def planned_minor(bind: Any, col: MoneyColumn) -> tuple[list[tuple[int, int | None]], dict[str, int]]:
    """([(rowid, minor)], {problem: rows}) for one column, from its Float values. Reads only."""
    round_off_cent = ROUND_DERIVED_OFF_CENT and col.name in DERIVED_COLUMNS
    planned: list[tuple[int, int | None]] = []
    problems: dict[str, int] = {}
    # A computed column takes its integer from the triggers' own SQL (module docstring): off a
    # whole minor unit `minor_of` can differ from it by one, and such a twin fails the verifier
    # and moves on the next firing of its trigger over the same Float. `minor_of` still decides
    # what is refused.
    rule = minor_sql(f"t.{col.column}", currency_sql(col, "t")) if round_off_cent else "NULL"
    rows = _rows(bind, f"SELECT t.rowid, t.{col.column}, {currency_sql(col, 't')}, {rule} FROM {col.table} AS t")  # noqa: S608 — names from MONEY_COLUMNS
    for rowid, value, code, by_rule in rows:
        if value is None:
            planned.append((rowid, None))
            continue
        number = exact(value)
        if number is None:
            problems["not a finite number"] = problems.get("not a finite number", 0) + 1
            continue
        minor = minor_of(value, code, round_off_cent=round_off_cent)
        if minor is None:
            beyond = abs(number.scaleb(exponent(code))) > MAX_EXACT_MINOR
            reason = "beyond the exact range" if beyond else "not on a whole minor unit"
            problems[reason] = problems.get(reason, 0) + 1
            continue
        planned.append((rowid, by_rule if round_off_cent else minor))
    return planned, problems


def planned_quotes(bind: Any, table: str) -> tuple[list[tuple[int, str]], int]:
    """([(rowid, quote)], rows without one) for one rate table. Reads only."""
    quotes: list[tuple[int, str]] = []
    missing = 0
    for rowid, rate, source in _rows(bind, f"SELECT rowid, rate, source FROM {table}"):  # noqa: S608 — names from RATE_TABLES
        if (source or "").lower() in UNQUOTED_SOURCES:
            continue
        quote = ecb_quote(rate)
        if quote is None:
            missing += 1
        else:
            quotes.append((rowid, quote))
    return quotes, missing


def scan(bind: Any) -> list[tuple[str, str, int, bool]]:
    """Every reason to stop, as (table.column, problem, rows, derived). Reads only; no values."""
    found: list[tuple[str, str, int, bool]] = []
    for col in MONEY_COLUMNS:
        _, problems = planned_minor(bind, col)
        found.extend((col.name, reason, n, col.name in DERIVED_COLUMNS) for reason, n in sorted(problems.items()))
    for table in RATE_TABLES:
        _, missing = planned_quotes(bind, table)
        if missing:
            found.append((f"{table}.rate", "no ECB quote reads back as it", missing, False))
    return found


#: (kind, subject, currency) -> (rows, total in minor units); the currency is None only on a
#: `rounded` line, which counts a computed column's rows over every currency.
Figures = dict[tuple[str, str, str | None], tuple[int, int | None]]


def _float_minor(value: Any, code: str) -> int | None:
    """A float figure brought to minor units once, half away from zero; None when not a number."""
    number = exact(value)
    return None if number is None else half_away(number.scaleb(exponent(code)))


def _measured(balance: Decimal | None, kind: Any, is_manual: Any, source: Any) -> Decimal | None:
    """`card_balance.measured` as of this revision: None where the app withholds the balance."""
    if source not in COUNTABLE_BALANCE_SOURCES or balance is None:
        return None
    if kind in SIGNED_KINDS and not is_manual and balance > MONEY_EPSILON:
        return None
    return balance


def figures(bind: Any, *, minor: bool) -> Figures:
    """The control figures, from the Float columns (minor=False) or from the minor columns."""
    out: Figures = {}
    base = base_currency(bind)

    for col in MONEY_COLUMNS:
        if not minor and ROUND_DERIVED_OFF_CENT and col.name in DERIVED_COLUMNS:
            # A computed column, row by row as the fill rounds it (#1878): its float sum, rounded
            # once, would differ by a cent from the sum of the rows the fill rounded one by one.
            # Each row by the triggers' SQL, as `planned_minor` takes it.
            sums: dict[str, tuple[int, int]] = {}
            rule = minor_sql(f"t.{col.column}", currency_sql(col, "t"))
            for code, by_rule in _rows(
                bind, f"SELECT {currency_sql(col, 't')} AS code, {rule} FROM {col.table} AS t "  # noqa: S608 — names from MONEY_COLUMNS
                f"WHERE t.{col.column} IS NOT NULL",
            ):
                count, total = sums.get(code, (0, 0))
                sums[code] = (count + 1, total + (by_rule or 0))
            for code, figure in sums.items():
                out[("column", col.name, code)] = figure
            continue
        value = col.minor if minor else col.column
        for code, count, total in _rows(
            bind,
            f"SELECT {currency_sql(col, 't')} AS code, COUNT(t.{value}), SUM(t.{value}) "  # noqa: S608 — names from MONEY_COLUMNS
            f"FROM {col.table} AS t GROUP BY code",
        ):
            if count:
                out[("column", col.name, code)] = (count, total if minor else _float_minor(total, code))

    stated_minor = "balance_minor" if minor else "NULL"
    for account_id, code, balance, balance_minor, kind, is_manual, source in _rows(
        bind,
        f"SELECT id, UPPER(COALESCE(currency, '{EXISTING_BASE}')), balance, {stated_minor}, "  # noqa: S608 — a column name from this function
        "manual_account_kind, is_manual, balance_source FROM accounts "
        "WHERE is_active = 1 AND COALESCE(hidden_by_user, 0) = 0",
    ):
        scale = exponent(code)
        if minor:
            stated = None if balance_minor is None else Decimal(balance_minor).scaleb(-scale)
        else:
            stated = exact(balance)
        measured = _measured(stated, kind, is_manual, source)
        if measured is None:
            out[("account", str(account_id), code)] = (0, None)
        else:
            out[("account", str(account_id), code)] = (1, half_away(measured.scaleb(scale)))

    value = "amount_minor" if minor else "amount"
    for account_id, code, count, total in _rows(
        bind,
        f"SELECT account_id, UPPER(COALESCE(currency, '{EXISTING_BASE}')) AS code, COUNT({value}), "  # noqa: S608 — a column name from this function
        f"SUM({value}) FROM transactions GROUP BY account_id, code",
    ):
        out[("bookings", str(account_id), code)] = (count, total if minor else _float_minor(total, code))

    suffix = "_minor" if minor else ""
    for envelope_id, opening, budgeted, spent, rolled_out, closing in _rows(
        bind,
        f"SELECT id, opening_balance{suffix}, budgeted_amount{suffix}, spent_amount{suffix}, "  # noqa: S608 — a suffix from this function
        f"rollover_out{suffix}, closing_balance{suffix} FROM budget_envelopes",
    ):
        terms = (opening, budgeted, spent, rolled_out, closing)
        if any(term is None for term in terms):
            residual = None
        elif minor:
            residual = opening + budgeted - spent - rolled_out - closing
        else:
            # Float arithmetic, as `budget_envelopes._compute_closing_balance` does it.
            residual = _float_minor(opening + budgeted - spent - rolled_out - closing, base)
        out[("envelope", str(envelope_id), base)] = (1, residual)

    last: dict[str, tuple[int, int | None]] = {}
    total_sql = f"total_balance{suffix}"
    rounded_in_sql = not minor and ROUND_DERIVED_OFF_CENT
    if rounded_in_sql:
        # A snapshot's total is a computed column (#1878): from the Floats, a month's figure is the
        # integer the fill wrote, by the triggers' SQL, as for the column above.
        snapshots = MoneyColumn("net_worth_snapshots", "total_balance", BASE)
        total_sql = minor_sql(snapshots.column, currency_sql(snapshots, "net_worth_snapshots"))
    for day, total in _rows(
        bind, f"SELECT snapshot_date, {total_sql} FROM net_worth_snapshots ORDER BY snapshot_date, id"  # noqa: S608 — names from this function
    ):
        month = str(day)[:7]
        count = last.get(month, (0, None))[0] + 1
        last[month] = (count, total if minor or rounded_in_sql else _float_minor(total, base))
    for month, figure in last.items():
        out[("net_worth_month", month, base)] = figure
    return out


def rounded_rows(bind: Any) -> Figures:
    """Per computed column, the rows off a whole minor unit the fill rounded once (#1878): (rows, None).

    Every computed column gets its line, a zero included, so the control table says it looked. Reads
    only, from the Float columns, which the fill leaves as they are."""
    out: Figures = {}
    if not ROUND_DERIVED_OFF_CENT:
        return out
    for col in MONEY_COLUMNS:
        if col.name not in DERIVED_COLUMNS:
            continue
        rounded = sum(
            1
            for value, code in _rows(
                bind, f"SELECT t.{col.column}, {currency_sql(col, 't')} FROM {col.table} AS t "  # noqa: S608 — names from MONEY_COLUMNS
                f"WHERE t.{col.column} IS NOT NULL",
            )
            if minor_of(value, code) is None and minor_of(value, code, round_off_cent=True) is not None
        )
        out[("column", col.name, None)] = (rounded, None)
    return out


def far_from_their_floats(bind: Any) -> dict[str, int]:
    """Per computed column, the rows whose twin lies further from its Float than one rounding takes
    it, or has none (#1997). From each Float's decimal text and `exponent`, never `minor_sql`."""
    out: dict[str, int] = {}
    for col in MONEY_COLUMNS:
        if col.name not in DERIVED_COLUMNS:
            continue
        far = 0
        for value, code, twin in _rows(
            bind, f"SELECT t.{col.column}, {currency_sql(col, 't')}, t.{col.minor} FROM {col.table} AS t "  # noqa: S608 — names from MONEY_COLUMNS
            f"WHERE t.{col.column} IS NOT NULL",
        ):
            number = exact(value)
            scaled = None if number is None else number.scaleb(exponent(code))
            if scaled is None or twin is None or abs(scaled - twin) > HALF_MINOR + TOLERANCE_MINOR + abs(scaled) * DOUBLE_NOISE:
                far += 1
        if far:
            out[col.name] = far
    return out


def differences(before: Figures, after: Figures) -> dict[str, list[str]]:
    """{kind: [subject]} of every figure that is not the same on both sides."""
    out: dict[str, list[str]] = {}
    for key in sorted(set(before) | set(after)):
        if before.get(key) != after.get(key):
            out.setdefault(key[0], []).append(key[1])
    return out


def describe_differences(diff: dict[str, list[str]]) -> str:
    """Counts per kind; a column is named, an account, envelope or month only counted."""
    parts = []
    for kind, subjects in sorted(diff.items()):
        named = f" ({', '.join(sorted(set(subjects)))})" if kind == "column" else ""
        parts.append(f"{kind}: {len(subjects)}{named}")
    return "; ".join(parts)


def _record(bind: Any, phase: str, data: Figures) -> None:
    rows = [
        {"phase": phase, "kind": kind, "subject": subject, "currency": code, "row_count": count, "total_minor": total}
        for (kind, subject, code), (count, total) in sorted(data.items())
    ]
    if rows:
        bind.execute(
            sa.text(
                f"INSERT INTO {CHECKS_TABLE} (phase, kind, subject, currency, row_count, total_minor) "  # noqa: S608 — a constant table name
                "VALUES (:phase, :kind, :subject, :currency, :row_count, :total_minor)"
            ),
            rows,
        )


def _update_many(bind: Any, sql: str, rows: Iterable[dict[str, Any]]) -> None:
    batch = list(rows)
    if batch:
        bind.execute(sa.text(sql), batch)


# ── upgrade / downgrade ──────────────────────────────────────────────────────────────────────────

def upgrade() -> None:
    bind = op.get_bind()

    problems = scan(bind)
    if problems:
        lines = [
            f"  {name}: {rows} row(s) {reason}{' (derived)' if derived else ''}"
            for name, reason, rows, derived in problems
        ]
        raise Refused(
            "money migration stopped before changing anything (#1847): the data holds values it "
            "will not convert exactly. Nothing was rounded and nothing was written.\n" + "\n".join(lines)
        )

    # THE FIRST WRITE IS A ROW (module docstring): it opens the transaction the ALTERs then join,
    # and the before-figures are read inside it (#1997).
    bind.execute(
        sa.text("INSERT OR IGNORE INTO app_settings (key, value) VALUES (:key, :value)"),
        {"key": BASE_CURRENCY_KEY, "value": EXISTING_BASE},
    )
    before = figures(bind, minor=False)
    for col in MONEY_COLUMNS:
        op.add_column(col.table, sa.Column(col.minor, sa.Integer(), nullable=True))
    for table in RATE_TABLES:
        op.add_column(table, sa.Column("quote", sa.String(length=32), nullable=True))
    op.create_table(
        CHECKS_TABLE,
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("phase", sa.String(length=8), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("subject", sa.String(), nullable=False),
        sa.Column("currency", sa.String(length=8), nullable=True),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("total_minor", sa.Integer(), nullable=True),
        sa.Column("recorded_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )

    for col in MONEY_COLUMNS:
        planned, _ = planned_minor(bind, col)
        _update_many(
            bind,
            f"UPDATE {col.table} SET {col.minor} = :minor WHERE rowid = :rowid",  # noqa: S608 — names from MONEY_COLUMNS
            ({"minor": minor, "rowid": rowid} for rowid, minor in planned if minor is not None),
        )
    for table in RATE_TABLES:
        quotes, _ = planned_quotes(bind, table)
        _update_many(
            bind,
            f"UPDATE {table} SET quote = :quote WHERE rowid = :rowid",  # noqa: S608 — names from RATE_TABLES
            ({"quote": quote, "rowid": rowid} for rowid, quote in quotes),
        )
    for statement in trigger_ddl().values():
        bind.execute(sa.text(statement))

    after = figures(bind, minor=True)
    rounded = rounded_rows(bind)
    _record(bind, "before", before)
    _record(bind, "after", after)
    _record(bind, "rounded", rounded)
    diff = differences(before, after)
    if diff:
        raise Refused(
            "money migration stopped: a control figure differs between the Float columns and the "
            f"minor columns (#1847), so nothing is kept. {describe_differences(diff)}"
        )
    far = far_from_their_floats(bind)
    if far:
        raise Refused(
            "money migration stopped: a computed column's twin lies further from its Float than one "
            "rounding takes it (#1997), so nothing is kept. "
            + "; ".join(f"{name}: {rows} row(s)" for name, rows in sorted(far.items()))
        )
    counted = {subject: rows for (_kind, subject, _code), (rows, _total) in rounded.items() if rows}
    if counted:
        logger.info(
            "money migration: rounded %d value(s) off a whole minor unit in the computed columns, once, "
            "half away from zero (#1878): %s",
            sum(counted.values()),
            ", ".join(f"{name}: {rows}" for name, rows in sorted(counted.items())),
        )
    else:
        logger.info("money migration: rounded nothing; no value in a computed column lay off a whole minor unit")


def downgrade() -> None:
    bind = op.get_bind()
    # The first write is a row here too, so the DROPs below roll back with it on a failure.
    bind.execute(sa.text("DELETE FROM app_settings WHERE key = :key"), {"key": BASE_CURRENCY_KEY})
    for name in trigger_ddl():
        bind.execute(sa.text(f"DROP TRIGGER IF EXISTS {name}"))
    op.drop_table(CHECKS_TABLE)
    for table in RATE_TABLES:
        op.drop_column(table, "quote")
    for col in reversed(MONEY_COLUMNS):
        op.drop_column(col.table, col.minor)
