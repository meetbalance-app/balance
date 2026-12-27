"""The money twins' triggers on a database built by `create_all`, and the ORM reading back what
they write (#1849, #1847).

Migration `4f7a2c9e1b85` keeps every `<column>_minor` twin equal to its money Float with SQLite
triggers. A database built with `Base.metadata.create_all` (the test suite's, the demo households',
`scripts/seed_demo_db.py`'s) got the columns from the models and no triggers, so its twins stayed
NULL. This module creates the same triggers after every `create_all`.

THE TEXT IS THE MIGRATION'S, COPIED. A migration is frozen and imports no app code, so the
definition exists twice; `tests/test_schema_matches_migrations.py` builds one database by
`alembic upgrade head` and one by `create_all` and holds their trigger text equal. A migration that
changes a trigger changes this copy with it. The exponents are `core.money`'s table, which
`tests/test_money_minor_migration.py` holds equal to the migration's.

WHICH TRIGGERS. After a `create_all`, each trigger that is not there yet and whose tables are all
there: a trigger names its tables in its body, and SQLite checks those only when it fires, so one
created beside a missing table would fail every write to its own. A money table therefore brings the
tables its twins' triggers read: `app_settings` (the base) and, for a twin in its owner's currency,
the owner's table. So a `create_all` of a few tables (the property walks', the demo checks') gets
its twins' triggers; the pair that rebases the base-currency twins names all eight base tables and
is made only where they all are.

THE BASE CURRENCY. `create_all` writes no `BASE_CURRENCY` row. The triggers read an absent row as
the euro, the migration's rule, and a row inserted later rebases the base-currency twins
(`money_minor_base_ins`), so nothing is written here.

THE ORM READS THEM BACK. A trigger writes after the ORM's INSERT or UPDATE, so the object that was
written does not know its twin, and the app's sessions keep an object's values past the commit
(`expire_on_commit=False`): it read None, or the old twin, for the rest of the request. Each twin
is a `minor_twin()`, marked `FetchedValue` on insert and on update (no DDL): SQLAlchemy leaves it
out of an INSERT and unloads it where an UPDATE or an ORM `update()` reaches its row. After every
flush `read_back_money_twins` puts the stored twins on each object the flush wrote, and on the
objects the session holds whose twins a trigger rewrote from another row (an owner's new
currency, a new base): one SELECT per table per 500 rows. Not `eager_defaults`: SQLite's
RETURNING gives a row as it was before its AFTER triggers ran (None after an insert, the old twin
after an update), and without RETURNING it reads each row back with a SELECT of its own.
"""

from __future__ import annotations

from typing import Any, NamedTuple

import sqlalchemy as sa
from sqlalchemy import FetchedValue, Integer, event
from sqlalchemy.orm import InstanceState, MappedColumn, Mapper, Session, mapped_column
from sqlalchemy.orm.attributes import instance_state, set_committed_value

from app.core.money import _MINOR_EXPONENTS
from app.models.base import Base

BASE_CURRENCY_KEY = "BASE_CURRENCY"
#: Where the base read keeps the base for the rest of a session; a flush that writes the base's
#: row drops it (`read_back_money_twins`).
BASE_CURRENCY_CACHE_KEY = "balance.base_currency"
#: The base of a database without the setting, as the migration reads it.
ABSENT_BASE = "EUR"
#: The largest minor amount a double holds exactly; beyond it the trigger writes NULL.
MAX_EXACT_MINOR = 9_000_000_000_000_000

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
    MoneyColumn("investments", "expected_monthly_payout", BASE),
)

RATE_TABLES: tuple[str, ...] = ("exchange_rates", "exchange_rate_history")

BASE_SQL = f"(SELECT value FROM app_settings WHERE key = '{BASE_CURRENCY_KEY}')"  # noqa: S608 — a constant key


class Trigger(NamedTuple):
    sql: str
    #: Every table the trigger names: it is created only where all of them exist.
    tables: frozenset[str]


def currency_sql(col: MoneyColumn, row: str) -> str:
    """The currency of `row` (a table alias or NEW) for `col`, upper-cased, the base as fallback."""
    if col.source == ROW:
        own = f"{row}.currency"
    elif col.source == REF:
        own = f"(SELECT p.currency FROM {col.parent} AS p WHERE p.id = {row}.{col.fk})"  # noqa: S608 — names from MONEY_COLUMNS
    else:
        return f"UPPER(COALESCE({BASE_SQL}, '{ABSENT_BASE}'))"
    return f"UPPER(COALESCE({own}, {BASE_SQL}, '{ABSENT_BASE}'))"


def scale_sql(currency: str) -> str:
    cases = " ".join(
        f"WHEN '{code}' THEN {10 ** places}"
        for places, code in sorted((places, code) for code, places in _MINOR_EXPONENTS.items())
    )
    return f"(CASE {currency} {cases} ELSE 100 END)"


def minor_sql(value: str, currency: str) -> str:
    """The trigger's rule: NULL for what has no exact integer, else ROUND(ROUND(x * 10^e, 6))."""
    scaled = f"({value} * {scale_sql(currency)})"
    return (
        f"(CASE WHEN typeof({value}) NOT IN ('real', 'integer') OR ABS({scaled}) > {MAX_EXACT_MINOR} "
        f"THEN NULL ELSE CAST(ROUND(ROUND({scaled}, 6)) AS INTEGER) END)"
    )


def trigger_name(col: MoneyColumn, kind: str) -> str:
    return f"money_minor_{col.table}_{col.column}_{kind}"


def trigger_ddl() -> dict[str, Trigger]:
    """Every trigger the migration creates, by name, with the tables it names."""
    ddl: dict[str, Trigger] = {}
    for col in MONEY_COLUMNS:
        value = minor_sql(f"NEW.{col.column}", currency_sql(col, "NEW"))
        set_new = f"UPDATE {col.table} SET {col.minor} = {value} WHERE rowid = NEW.rowid;"  # noqa: S608 — names from MONEY_COLUMNS
        watched = [col.column]
        tables = {col.table, "app_settings"}
        if col.source == ROW:
            watched.append("currency")
        elif col.source == REF:
            watched.append(str(col.fk))
            tables.add(str(col.parent))
        ddl[trigger_name(col, "ins")] = Trigger(
            f"CREATE TRIGGER {trigger_name(col, 'ins')} AFTER INSERT ON {col.table} BEGIN {set_new} END",
            frozenset(tables),
        )
        ddl[trigger_name(col, "upd")] = Trigger(
            f"CREATE TRIGGER {trigger_name(col, 'upd')} AFTER UPDATE OF {', '.join(watched)} "
            f"ON {col.table} BEGIN {set_new} END",
            frozenset(tables),
        )
        if col.source == REF:
            parent_currency = f"UPPER(COALESCE(NEW.currency, {BASE_SQL}, '{ABSENT_BASE}'))"
            follow = f"UPDATE {col.table} SET {col.minor} = {minor_sql(col.column, parent_currency)} WHERE {col.fk} = NEW.id;"  # noqa: S608 — names from MONEY_COLUMNS
            ddl[trigger_name(col, "ref")] = Trigger(
                f"CREATE TRIGGER {trigger_name(col, 'ref')} AFTER UPDATE OF currency ON {col.parent} "
                f"BEGIN {follow} END",
                frozenset(tables),
            )
    base_currency = f"UPPER(COALESCE(NEW.value, '{ABSENT_BASE}'))"
    based = [col for col in MONEY_COLUMNS if col.source == BASE]
    rebase = " ".join(
        f"UPDATE {col.table} SET {col.minor} = {minor_sql(col.column, base_currency)};"  # noqa: S608 — names from MONEY_COLUMNS
        for col in based
    )
    rebased = frozenset({"app_settings", *(col.table for col in based)})
    guard = f"WHEN NEW.key = '{BASE_CURRENCY_KEY}'"
    ddl["money_minor_base_ins"] = Trigger(
        f"CREATE TRIGGER money_minor_base_ins AFTER INSERT ON app_settings {guard} BEGIN {rebase} END", rebased
    )
    ddl["money_minor_base_upd"] = Trigger(
        f"CREATE TRIGGER money_minor_base_upd AFTER UPDATE OF value ON app_settings {guard} BEGIN {rebase} END",
        rebased,
    )
    for table in RATE_TABLES:
        name = f"{table}_quote_stale"
        empty = f"UPDATE {table} SET quote = NULL WHERE rowid = NEW.rowid;"  # noqa: S608 — names from RATE_TABLES
        ddl[name] = Trigger(
            f"CREATE TRIGGER {name} AFTER UPDATE OF rate ON {table} "
            f"WHEN NEW.rate IS NOT OLD.rate AND NEW.quote IS OLD.quote BEGIN {empty} END",
            frozenset({table}),
        )
    return ddl


#: Every table's twins; the tables with a twin in the base; each table whose twins follow an owner's
#: currency, with the owner's table and the key that names it.
TWINS: dict[str, tuple[str, ...]] = {
    table: tuple(col.minor for col in MONEY_COLUMNS if col.table == table)
    for table in dict.fromkeys(col.table for col in MONEY_COLUMNS)
}
BASED_TABLES = frozenset(col.table for col in MONEY_COLUMNS if col.source == BASE)
OWNERS: dict[str, tuple[str, str]] = {
    col.table: (str(col.parent), str(col.fk)) for col in MONEY_COLUMNS if col.source == REF
}
OWNER_TABLES = frozenset(owner for owner, _ in OWNERS.values())
#: The rows one SELECT reads back after a flush.
READ_BACK_CHUNK = 500


def minor_twin(doc: str | None = None) -> MappedColumn[Any]:
    """A `<column>_minor` twin: a nullable INTEGER the triggers write, marked so the ORM knows.

    `FetchedValue` is no DDL, so the schema stays the migration's.
    """
    return mapped_column(
        Integer, nullable=True, server_default=FetchedValue(), server_onupdate=FetchedValue(), doc=doc
    )


@event.listens_for(Base.metadata, "after_create")
def create_money_minor_triggers(metadata: sa.MetaData, connection: sa.Connection, **_kw: Any) -> None:
    """After a `create_all`, each trigger that is not there yet and whose tables are all there,
    a money table having brought the tables its twins' triggers read."""
    if connection.dialect.name != "sqlite":
        return
    tables: set[str] = set()
    triggers: set[str] = set()
    for kind, name in connection.execute(
        sa.text("SELECT type, name FROM sqlite_master WHERE type IN ('table', 'trigger')")
    ):
        (tables if kind == "table" else triggers).add(name)
    if tables & TWINS.keys():
        brought = {"app_settings", *(OWNERS[table][0] for table in tables & OWNERS.keys())}
        for name in sorted(brought - tables):
            metadata.tables[name].create(connection)
            tables.add(name)
    for name, trigger in trigger_ddl().items():
        if name not in triggers and trigger.tables <= tables:
            connection.execute(sa.text(trigger.sql))


@event.listens_for(Session, "after_flush")
def read_back_money_twins(session: Session, _flush_context: Any) -> None:
    """Put on the objects the twins the triggers wrote during this flush (#1849).

    Every object the flush inserted or updated; and, where the flush gave an owner a new currency or
    the ledger a new base, every held object whose twins that trigger rewrote.
    """
    wanted: dict[Mapper[Any], dict[Any, object]] = {}
    new_currency: dict[str, set[Any]] = {}
    new_base = False
    dirty = session.dirty
    for obj in (*session.new, *dirty):
        state = instance_state(obj)
        table = _table_name(state.mapper)
        if table in TWINS:
            _want(wanted, state)
        elif table == "app_settings" and state.dict.get("key") == BASE_CURRENCY_KEY:
            new_base = True
    for obj in dirty:
        state = instance_state(obj)
        table = _table_name(state.mapper)
        if table in OWNER_TABLES and state.attrs["currency"].history.has_changes():
            new_currency.setdefault(table, set()).add(_primary_key(state))
    if new_base:
        session.info.pop(BASE_CURRENCY_CACHE_KEY, None)
    if new_base or new_currency:
        for obj in list(session.identity_map.values()):
            state = instance_state(obj)
            table = _table_name(state.mapper)
            owner, fk = OWNERS.get(table, ("", ""))
            if (new_base and table in BASED_TABLES) or state.dict.get(fk) in new_currency.get(owner, ()):
                _want(wanted, state)
    if not wanted:
        return
    connection = session.connection()
    for mapper, by_key in wanted.items():
        key_column = mapper.primary_key[0]
        columns = [mapper.local_table.c[name] for name in TWINS[_table_name(mapper)]]
        attrs = [mapper.get_property_by_column(column).key for column in columns]
        keys = list(by_key)
        # BY THE KEY'S TEXT: an object may hold its key in another type than the column gives back
        # (`Account(id=1)` on a TEXT key reads back as "1"), and SQLite matches the two in the WHERE.
        by_text = {str(key): obj for key, obj in by_key.items()}
        for start in range(0, len(keys), READ_BACK_CHUNK):
            chunk = keys[start : start + READ_BACK_CHUNK]
            for row in connection.execute(sa.select(key_column, *columns).where(key_column.in_(chunk))):
                if (obj := by_text.get(str(row[0]))) is None:
                    continue
                for attr, value in zip(attrs, row[1:], strict=True):
                    set_committed_value(obj, attr, value)


def _table_name(mapper: Mapper[Any]) -> str:
    """The table the mapper writes; empty for one that maps no plain table."""
    table = mapper.local_table
    return table.name if isinstance(table, sa.Table) else ""


def _primary_key(state: InstanceState[Any]) -> Any:
    """The object's primary key as it holds it; every table with a twin or an owner has one column."""
    mapper = state.mapper
    return state.dict.get(mapper.get_property_by_column(mapper.primary_key[0]).key)


def _want(wanted: dict[Mapper[Any], dict[Any, object]], state: InstanceState[Any]) -> None:
    """Mark the object for the read-back, by its primary key."""
    if (key := _primary_key(state)) is not None and (obj := state.obj()) is not None:
        wanted.setdefault(state.mapper, {})[key] = obj
