"""The cached schema the tests replay is the schema `create_all` makes (#2309, `schema_template.py`)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import StaticPool

from app.models.account import Account
from app.models.base import Base
from app.models.transaction import Transaction
from tests.schema_template import create_schema, schema_statements

_EVERYTHING = "SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY rowid"


def _made_by(build: Callable[[sa.Connection], None]) -> list[tuple[object, ...]]:
    engine = sa.create_engine("sqlite://")
    try:
        with engine.begin() as conn:
            build(conn)
            rows = [tuple(row) for row in conn.exec_driver_sql(_EVERYTHING)]
            rows_in_tables = {
                name: conn.exec_driver_sql(f'SELECT COUNT(*) FROM "{name}"').scalar_one()  # noqa: S608 — a table name sqlite_master just gave
                for kind, name, _t, _s in rows
                if kind == "table"
            }
            return [*rows, ("rows", sum(rows_in_tables.values()))]
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    "tables",
    [None, [Account.__table__, Transaction.__table__]],
    ids=["every-table", "two-tables-and-what-their-triggers-bring"],
)
def test_the_replay_makes_what_create_all_makes(tables: list[sa.Table] | None) -> None:
    """Every table, index and trigger, the same text in the same order, and not one row."""
    made = _made_by(lambda conn: Base.metadata.create_all(conn, tables=tables))
    replayed = _made_by(lambda conn: create_schema(conn, tables))

    assert replayed == made
    assert made[-1] == ("rows", 0)
    assert any(kind == "trigger" for kind, *_ in made), "the money twins' triggers are part of it"


def test_the_replay_runs_on_an_async_engine_and_the_triggers_fire() -> None:
    """The way the tests use it: `run_sync` on an aiosqlite connection, then a row the triggers fill."""

    async def main() -> object:
        engine = create_async_engine(
            "sqlite+aiosqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
        )
        try:
            async with engine.begin() as conn:
                await conn.run_sync(create_schema)
            async with AsyncSession(engine) as session:
                session.add(
                    Account(id="a", iban="NL00TEST0000000001", name="A", balance=12.34,
                            currency="EUR", is_active=True)
                )
                await session.commit()
                return (
                    await session.execute(sa.text("SELECT balance_minor FROM accounts"))
                ).scalar_one()
        finally:
            await engine.dispose()

    assert asyncio.run(main()) == 1234


def test_a_set_of_tables_is_cached_by_its_names_not_its_order() -> None:
    a = schema_statements([Account.__table__, Transaction.__table__])
    assert schema_statements([Transaction.__table__, Account.__table__]) is a
