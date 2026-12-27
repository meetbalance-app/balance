"""SQL functions every SQLite connection registers, `byte_order` and the JSON readers that run on
SQLite and PostgreSQL alike; no settings, so `demo_data` imports it too."""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from sqlalchemy import Integer, Numeric, String, literal_column
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.compiler import SQLCompiler
from sqlalchemy.sql.elements import ColumnElement
from sqlalchemy.sql.functions import FunctionElement


class byte_order(FunctionElement[str]):  # noqa: N801 — read as a SQL function, like `func.lower`
    """A text column compared by its bytes (#2924), as SQLite, Python's `str` and the browser's
    `byCodePoint` compare it: `COLLATE "C"` on PostgreSQL, whose collation could order ids otherwise."""

    type = String()
    inherit_cache = True
    name = "byte_order"


@compiles(byte_order)
def _byte_order(element: byte_order, compiler: SQLCompiler, **kw: Any) -> str:
    return compiler.process(element.clauses, **kw)


@compiles(byte_order, "postgresql")
def _byte_order_postgresql(element: byte_order, compiler: SQLCompiler, **kw: Any) -> str:
    return f'{compiler.process(element.clauses, **kw)} COLLATE "C"'


# JSON ON BOTH DATABASES (#2966). A text field inside a JSON column is SQLAlchemy's own operator,
# `column["key"].as_string()` (a path: `column[("a", "b")].as_string()`): `json_extract` on SQLite,
# `->>` or `#>>` on PostgreSQL, NULL where the field is missing or JSON null on both. What that
# operator does not cover is below. PostgreSQL's array functions raise on a value that is no array
# (a JSON null, an object), where SQLite's read it as empty, so each guards with `json_typeof`.


class json_array_size(FunctionElement[int]):  # noqa: N801 — read as a SQL function, like `func.lower`
    """The length of the JSON array a column holds: SQLite's `json_array_length`, 0 for any other
    JSON value; on PostgreSQL NULL for a value that is no array. Read it through `coalesce(..., 0)`."""

    type = Integer()
    inherit_cache = True
    name = "json_array_size"


@compiles(json_array_size)
def _json_array_size(element: json_array_size, compiler: SQLCompiler, **kw: Any) -> str:
    return f"json_array_length({compiler.process(element.clauses, **kw)})"


@compiles(json_array_size, "postgresql")
def _json_array_size_postgresql(element: json_array_size, compiler: SQLCompiler, **kw: Any) -> str:
    value = compiler.process(element.clauses, **kw)
    return f"CASE WHEN json_typeof({value}) = 'array' THEN json_array_length({value}) END"


class json_elements(FunctionElement[Any]):  # noqa: N801 — read as a SQL function, like `func.lower`
    """Each element of the JSON array a column holds, as JSON, one row each: read it as
    `json_elements(column).table_valued(column("value", JSON))` and its fields with the JSON
    operator above. SQLite's `json_each`, PostgreSQL's `json_array_elements`; no row on either for
    a value that is no array (SQLite's would walk an object's members)."""

    inherit_cache = True
    name = "json_elements"


@compiles(json_elements)
def _json_elements(element: json_elements, compiler: SQLCompiler, **kw: Any) -> str:
    value = compiler.process(element.clauses, **kw)
    return f"json_each(CASE WHEN json_type({value}) = 'array' THEN {value} END)"


@compiles(json_elements, "postgresql")
def _json_elements_postgresql(element: json_elements, compiler: SQLCompiler, **kw: Any) -> str:
    value = compiler.process(element.clauses, **kw)
    return f"json_array_elements(CASE WHEN json_typeof({value}) = 'array' THEN {value} END)"


class json_text_elements(FunctionElement[str]):  # noqa: N801 — read as a SQL function, like `func.lower`
    """Each element of the JSON array a column holds, as text (a string without its quotes), one
    row each, in a column named `value`: SQLite's `json_each`, PostgreSQL's
    `json_array_elements_text`; no row on either for a value that is no array."""

    type = String()
    inherit_cache = True
    name = "json_text_elements"


@compiles(json_text_elements)
def _json_text_elements(element: json_text_elements, compiler: SQLCompiler, **kw: Any) -> str:
    value = compiler.process(element.clauses, **kw)
    return f"json_each(CASE WHEN json_type({value}) = 'array' THEN {value} END)"


@compiles(json_text_elements, "postgresql")
def _json_text_elements_postgresql(element: json_text_elements, compiler: SQLCompiler, **kw: Any) -> str:
    value = compiler.process(element.clauses, **kw)
    return f"json_array_elements_text(CASE WHEN json_typeof({value}) = 'array' THEN {value} END)"


class _json_integer(FunctionElement[Any]):  # noqa: N801 — read as a SQL function, like `func.lower`
    type = Numeric()
    inherit_cache = True
    name = "json_integer"


def json_integer(column: Any, key: str) -> ColumnElement[Any]:
    """The whole number a JSON object column holds under `key`, else NULL (a string, a fraction,
    `true`, a missing key): what SQLite's `json_type(...) = 'integer'` admits, on both databases."""
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
        raise ValueError(f"json_integer reads a plain key, not {key!r}")
    # SQLite's path is printed as SQL text, which the check above keeps free of quotes.
    return _json_integer(column, literal_column(f"'$.\"{key}\"'"), column[key], column[key].as_string())


@compiles(_json_integer)
def _json_integer_sqlite(element: _json_integer, compiler: SQLCompiler, **kw: Any) -> str:
    # `json_type` with the path: read through `json_extract` first, a `true` would arrive as 1 and
    # count as a whole number. Only the clauses this form prints are compiled: one compiled but not
    # printed would still be counted among the statement's parameters.
    clauses = list(element.clauses)
    column, path = (compiler.process(clause, **kw) for clause in clauses[:2])
    return f"CASE WHEN json_type({column}, {path}) = 'integer' THEN json_extract({column}, {path}) END"


@compiles(_json_integer, "postgresql")
def _json_integer_postgresql(element: _json_integer, compiler: SQLCompiler, **kw: Any) -> str:
    value, text = (compiler.process(clause, **kw) for clause in list(element.clauses)[2:])
    return (f"CASE WHEN json_typeof({value}) = 'number' AND {text} ~ '^-?[0-9]+$' "
            f"THEN CAST({text} AS NUMERIC) END")


def unicode_fold(value: str) -> str:
    """NFC, then `str.casefold`: `str.lower` writes a final sigma apart, and an NFD letter stayed apart (#2173)."""
    return unicodedata.normalize("NFC", value).casefold()


def register_unicode_lower(dbapi_conn: Any, _connection_record: Any = None) -> None:
    """`unicode_lower()` is `unicode_fold`, for both sides alike: SQLite's own `lower()` folds ASCII only (#1969)."""
    dbapi_conn.create_function(
        "unicode_lower", 1, lambda value: unicode_fold(value) if isinstance(value, str) else value,
        deterministic=True,
    )
