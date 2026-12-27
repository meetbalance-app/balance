"""The writers write every `*_minor` twin themselves (#1852, ADR-0045's contract step, PR2).

Every ORM write computes the twins in Python by #1847's triggers' own rule, so the twin is right on
the object before the INSERT or UPDATE and stays right once PR5 drops the triggers. The triggers
stay for now: they compute the same integer, so a write they also see changes nothing.

* An insert writes the twin of every money column; an update the twin of every money column whose
  figure, currency or owner changed. A twin the code sets itself is left as it is; one this module
  wrote is its own, so an insert retried after a rollback is written again from its figure.
* The currency is the trigger's: the row's own (ROW), its owner's as stored (REF), or the base
  (BASE), each falling back to the base and then to EUR, upper-cased the ASCII way SQLite does.
* A `Decimal` figure gets the twin of its float, which is what the Float column binds. A figure that
  is no number (an SQL expression, text) gets no twin here: the trigger fills it, as before.
* An owner that changes its currency, and a new base, rebase the stored twins of the rows that follow
  them with one UPDATE each, by the triggers' SQL rule: those rows need not be in the session.

Core `insert()`/`update()` statements pass no mapper event: such a writer sets the twin itself.

On a database that is not SQLite the writer does nothing, as the triggers do: their SQL rule is
SQLite's, and there no twin was derived before either.
"""

from __future__ import annotations

import math
import string
from decimal import Decimal
from typing import Any

import sqlalchemy as sa
from sqlalchemy import event
from sqlalchemy.orm import InstanceState, Mapper
from sqlalchemy.orm.attributes import instance_state

from app.core.config import get_settings
from app.core.money import _MINOR_EXPONENTS
from app.models.app_setting import AppSetting
from app.models.base import Base
from app.models.money_minor_triggers import (
    ABSENT_BASE,
    BASE,
    BASE_CURRENCY_KEY,
    BASE_SQL,
    MAX_EXACT_MINOR,
    MONEY_COLUMNS,
    OWNER_TABLES,
    REF,
    ROW,
    MoneyColumn,
    currency_sql,
    minor_sql,
)

#: Past 2**52 a double holds no fraction, and SQLite's ROUND gives the double back as it is.
_NO_FRACTION = float(2**52)
_ASCII_UPPER = str.maketrans(string.ascii_lowercase, string.ascii_uppercase)
#: What a row will hold that this module cannot know (a callable or server default): no twin here.
_UNKNOWN = object()
#: `InstanceState.info` key: the twins this module wrote on the object, and the value it wrote.
_WRITTEN = "money_minor_written"
_COLUMNS_OF: dict[str, tuple[MoneyColumn, ...]] = {
    table: tuple(col for col in MONEY_COLUMNS if col.table == table)
    for table in dict.fromkeys(col.table for col in MONEY_COLUMNS)
}
_FOLLOWERS: dict[str, tuple[MoneyColumn, ...]] = {
    owner: tuple(col for col in MONEY_COLUMNS if col.parent == owner) for owner in OWNER_TABLES
}
_BASED: tuple[MoneyColumn, ...] = tuple(col for col in MONEY_COLUMNS if col.source == BASE)
# The statements below are built once, here, from the names in MONEY_COLUMNS: a value only ever
# travels as a bound parameter.
#: The stored currency of an owner's row `:id`, by owner table.
OWNER_CURRENCY_SQL: dict[str, str] = {
    owner: f"SELECT currency FROM {owner} WHERE id = :id"  # noqa: S608 — names from MONEY_COLUMNS
    for owner in dict.fromkeys(str(col.parent) for col in MONEY_COLUMNS if col.source == REF)
}
_OWNER_NEW_CURRENCY = f"UPPER(COALESCE(:currency, {BASE_SQL}, '{ABSENT_BASE}'))"
#: An owner `:id` with the new currency `:currency`: rebase the twins of its followers, by owner table.
FOLLOWERS_REBASE_SQL: dict[str, tuple[str, ...]] = {
    owner: tuple(
        f"UPDATE {col.table} SET {col.minor} = {minor_sql(col.column, _OWNER_NEW_CURRENCY)} WHERE {col.fk} = :id"  # noqa: S608 — names from MONEY_COLUMNS
        for col in followers
    )
    for owner, followers in _FOLLOWERS.items()
}
_NEW_BASE = f"UPPER(COALESCE(:base, '{ABSENT_BASE}'))"
#: A new base `:base`: rebase the twin of every column the base prices.
BASED_REBASE_SQL: tuple[str, ...] = tuple(
    f"UPDATE {col.table} SET {col.minor} = {minor_sql(col.column, _NEW_BASE)}"  # noqa: S608 — names from MONEY_COLUMNS
    for col in _BASED
)


def minor_of(value: float, currency: str) -> int | None:
    """`CAST(ROUND(ROUND(value * 10^e, 6)) AS INTEGER)`, the triggers' rule, bit for bit.

    None where the trigger gives NULL: NaN (SQLite stores it as NULL) and a magnitude past
    `MAX_EXACT_MINOR`. SQLite's ROUND rounds a half away from zero on the double it is handed, and
    past 2**52 hands the double back unchanged.
    """
    scaled = float(value) * 10 ** _MINOR_EXPONENTS.get(currency, 2)
    if math.isnan(scaled) or abs(scaled) > MAX_EXACT_MINOR:
        return None
    if abs(scaled) > _NO_FRACTION:
        return int(scaled)
    six = round(scaled, 6)
    if abs(six) > _NO_FRACTION:
        return int(six)
    return int(six + math.copysign(0.5, six))


def sqlite_upper(code: str) -> str:
    """SQLite's UPPER: ASCII letters only."""
    return code.translate(_ASCII_UPPER)


def _table_of(mapper: Mapper[Any]) -> str:
    table = mapper.local_table
    return table.name if isinstance(table, sa.Table) else ""


def _attr(mapper: Mapper[Any], column: str) -> str:
    return mapper.get_property_by_column(mapper.local_table.c[column]).key


def _held(connection: sa.Connection, mapper: Mapper[Any], state: InstanceState[Any], column: str, *, insert: bool) -> Any:
    """What the row will hold in `column`: the object's value, a plain INSERT default, or the stored value.

    An INSERT leaves out a column the object holds None in, so the column's default fills it."""
    key = _attr(mapper, column)
    if key in state.dict and not (insert and state.dict[key] is None):
        return state.dict[key]
    table_column = mapper.local_table.c[column]
    if insert:
        default = table_column.default
        if default is None:
            return None if table_column.server_default is None else _UNKNOWN
        return getattr(default, "arg", None) if getattr(default, "is_scalar", False) else _UNKNOWN
    key_column = mapper.primary_key[0]
    row_key = _row_key(mapper, state)
    if row_key is None:
        return _UNKNOWN
    return connection.execute(sa.select(table_column).where(key_column == row_key)).scalar()


def _row_key(mapper: Mapper[Any], state: InstanceState[Any]) -> Any:
    """The row's key: from the dict, or, once the session expired the whole object (a commit, a
    rollback, `expire()`), from the identity the session still holds."""
    held = state.dict.get(mapper.get_property_by_column(mapper.primary_key[0]).key)
    if held is None and state.identity is not None:
        held = state.identity[0]
    return held


def _base(connection: sa.Connection) -> Any:
    return connection.execute(
        sa.text("SELECT value FROM app_settings WHERE key = :key"), {"key": BASE_CURRENCY_KEY}
    ).scalar()


def _changed(state: InstanceState[Any], *keys: str) -> bool:
    return any(state.attrs[key].history.has_changes() for key in keys)


def _write_twins(connection: sa.Connection, mapper: Mapper[Any], state: InstanceState[Any], *, insert: bool) -> None:
    if connection.dialect.name != "sqlite":
        return
    obj = state.obj()
    written: dict[str, int | None] = state.info.setdefault(_WRITTEN, {})
    base: Any = _UNKNOWN
    for col in _COLUMNS_OF.get(_table_of(mapper), ()):
        twin = _attr(mapper, col.minor)
        held = state.dict.get(twin)
        if insert and held is not None and (twin not in written or written[twin] != held):
            continue  # the writer set it
        if not insert:
            if _changed(state, twin):
                continue  # the writer set it
            inputs = [_attr(mapper, col.column)]
            if col.source == ROW:
                inputs.append(_attr(mapper, "currency"))
            elif col.source == REF:
                inputs.append(_attr(mapper, str(col.fk)))
            if not _changed(state, *inputs):
                continue
        figure = _held(connection, mapper, state, col.column, insert=insert)
        if isinstance(figure, Decimal):
            if figure.is_snan():
                continue  # no float binds it either: the flush refuses the row
            figure = float(figure)
        if figure is not None and not isinstance(figure, (bool, int, float)):
            continue  # an SQL expression, text, or unknown: the trigger fills it
        if col.source == ROW:
            own = _held(connection, mapper, state, "currency", insert=insert)
        elif col.source == REF:
            fk = _held(connection, mapper, state, str(col.fk), insert=insert)
            own = (
                _UNKNOWN
                if fk is _UNKNOWN
                else connection.execute(sa.text(OWNER_CURRENCY_SQL[str(col.parent)]), {"id": fk}).scalar()
            )
        else:
            own = None
        if own is None:
            if base is _UNKNOWN:
                base = _base(connection)
            own = ABSENT_BASE if base is None else base
        if not isinstance(own, str):
            continue
        written[twin] = None if figure is None else minor_of(float(figure), sqlite_upper(own))
        setattr(obj, twin, written[twin])


def _before_insert(mapper: Mapper[Any], connection: sa.Connection, target: Any) -> None:
    _write_twins(connection, mapper, instance_state(target), insert=True)


def _before_update(mapper: Mapper[Any], connection: sa.Connection, target: Any) -> None:
    _write_twins(connection, mapper, instance_state(target), insert=False)


def _after_owner_update(mapper: Mapper[Any], connection: sa.Connection, target: Any) -> None:
    """An owner with a new currency: rebase the stored twins of the rows that follow it."""
    table = _table_of(mapper)
    if table not in OWNER_TABLES or connection.dialect.name != "sqlite":
        return
    state = instance_state(target)
    currency_key = _attr(mapper, "currency")
    if not _changed(state, currency_key):
        return
    params = {
        "currency": state.dict.get(currency_key),
        "id": _row_key(mapper, state),
    }
    for statement in FOLLOWERS_REBASE_SQL[table]:
        connection.execute(sa.text(statement), params)


def _rebase(connection: sa.Connection, value: Any) -> None:
    """A new base: rebase the stored twins of every column the base prices."""
    if connection.dialect.name != "sqlite":
        return
    for statement in BASED_REBASE_SQL:
        connection.execute(sa.text(statement), {"base": value})


def restamp_sql(table: str, *, followers: bool) -> list[str]:
    """SQL that rewrites the stored twins of the row `:id` of `table` by the triggers' rule.

    For a Core or raw UPDATE, which passes no mapper event. With `followers`, also the twins of the
    rows that follow an owner's currency (an UPDATE that may change `currency`). `[]` on a database
    that is not SQLite. A table with no twin and no followers refuses: a typo restamps nothing.
    """
    if table not in _COLUMNS_OF and table not in _FOLLOWERS:
        raise ValueError(f"{table} holds no money twin and no rows follow its currency")
    if not get_settings().DATABASE_URL.startswith("sqlite"):
        return []
    own = _COLUMNS_OF.get(table, ())
    statements = []
    if own:
        twins = ", ".join(f"{col.minor} = {minor_sql(col.column, currency_sql(col, table))}" for col in own)
        statements.append(f"UPDATE {table} SET {twins} WHERE id = :id")  # noqa: S608 — names from MONEY_COLUMNS
    for col in _FOLLOWERS.get(table, ()) if followers else ():
        statements.append(
            f"UPDATE {col.table} SET {col.minor} = {minor_sql(col.column, currency_sql(col, col.table))} "  # noqa: S608 — names from MONEY_COLUMNS
            f"WHERE {col.fk} = :id"
        )
    return statements


def _after_setting_insert(_mapper: Mapper[Any], connection: sa.Connection, target: AppSetting) -> None:
    if target.key == BASE_CURRENCY_KEY:
        _rebase(connection, target.value)


def _after_setting_update(_mapper: Mapper[Any], connection: sa.Connection, target: AppSetting) -> None:
    if target.key == BASE_CURRENCY_KEY and _changed(instance_state(target), "value"):
        _rebase(connection, target.value)


event.listen(Base, "before_insert", _before_insert, propagate=True)
event.listen(Base, "before_update", _before_update, propagate=True)
event.listen(Base, "after_update", _after_owner_update, propagate=True)
event.listen(AppSetting, "after_insert", _after_setting_insert)
event.listen(AppSetting, "after_update", _after_setting_update)
