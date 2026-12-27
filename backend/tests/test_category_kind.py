"""A category says whether it is income, and every writer keeps it true (#1042).

"Income" was derived in five places; now it is a column, `Category.kind`. A column is only ONE
definition if every writer keeps it, so each writer is measured here by laying the column against
the tree it wrote: `income` exactly for `cat_income` and what hangs under it.

The writers: the migrations (the shipped tree, and the backfill of a database that already has
rows), the API (create, and a move to another parent), the demo seeder, and the erasure script,
which rewrites the tree with plain SQL and so has to set the column itself.
"""
from __future__ import annotations

import os
import pathlib
import sqlite3
import subprocess

import pytest
from httpx import AsyncClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.data.shipped_categories import SHIPPED_CATEGORIES
from app.models.category import INCOME_ROOT_ID, KIND_EXPENSE, KIND_INCOME, Category
from app.services import business_lexicon, demo_data
from app.services.categorization import load_income_category_ids
from scripts import erase_instance
from tests.alembic_template import database_at
from tests.schema_template import create_schema
from tests.test_schema_matches_migrations import BACKEND_DIR, _build_from_migrations


def _misfiled(rows: list[tuple[str, str | None, str]]) -> list[str]:
    """Every (id, parent_id, kind) whose kind is not what the tree says, as readable lines."""
    by_id = {cid: parent for cid, parent, _kind in rows}

    def income(cid: str) -> bool:
        seen: set[str] = set()
        while cid is not None and cid not in seen:
            if cid == INCOME_ROOT_ID:
                return True
            seen.add(cid)
            cid = by_id.get(cid)
        return False

    return [
        f"{cid} (under {parent}) is {kind}"
        for cid, parent, kind in rows
        if kind != (KIND_INCOME if income(cid) else KIND_EXPENSE)
    ]


def _rows(database: pathlib.Path) -> list[tuple[str, str | None, str]]:
    with sqlite3.connect(database) as db:
        return db.execute("SELECT id, parent_id, kind FROM categories").fetchall()


def test_the_migrations_ship_a_tree_whose_kind_matches_it(tmp_path: pathlib.Path) -> None:
    database = tmp_path / "fresh.db"
    _build_from_migrations(database)
    rows = _rows(database)
    assert {cid for cid, _p, kind in rows if kind == KIND_INCOME} >= {INCOME_ROOT_ID, "cat_salary"}
    assert _misfiled(rows) == []


def test_the_backfill_follows_the_tree_a_database_already_has(tmp_path: pathlib.Path) -> None:
    """An install upgrading with its own categories: one under income, one on its own, one nested
    a level deeper than the API allows today (older databases may hold that)."""
    database = tmp_path / "upgrading.db"
    env = {**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{database}"}

    def alembic(target: str) -> None:
        result = subprocess.run(
            ["uv", "run", "alembic", "upgrade", target], cwd=str(BACKEND_DIR), env=env, capture_output=True, text=True
        )
        assert result.returncode == 0, result.stderr or result.stdout

    # The empty database at 3e8b5c1a9d42 is the run's template, built by this same command once.
    database_at(database, "3e8b5c1a9d42", command=("uv", "run", "alembic"))
    with sqlite3.connect(database) as db:
        db.executemany(
            "INSERT INTO categories (id, name, parent_id, monthly_budget, is_system, is_excluded_from_cashflow, "
            "is_archived, rollover_enabled, created_at, updated_at) "
            "VALUES (?, ?, ?, 0, 0, 0, 0, 0, '2026-09-01', '2026-09-01')",
            [
                ("cat_rent_in", "Huur ontvangen", INCOME_ROOT_ID),
                ("cat_rent_in_garage", "Garage verhuurd", "cat_rent_in"),
                ("cat_hobby", "Hobby", None),
            ],
        )
    # Through v0.3.0's head and v0.4.0's, as such an install must go: from before each, a run to
    # head is refused (#1320, #1911, test_migration_drop_*.py).
    alembic("c3a1f7e5b208")
    alembic("5a3c9e7b1d24")
    alembic("head")
    kinds = {cid: kind for cid, _p, kind in _rows(database)}
    assert kinds["cat_rent_in"] == KIND_INCOME
    assert kinds["cat_rent_in_garage"] == KIND_INCOME
    assert kinds["cat_hobby"] == KIND_EXPENSE
    assert _misfiled(_rows(database)) == []


@pytest.mark.asyncio
async def test_the_api_sets_it_on_create_and_on_a_move(client: AsyncClient, db_session: AsyncSession) -> None:
    # The fixture seeds the tree (`tests/conftest.py`): `cat_income`, its children and `cat_groceries`.
    made = await client.post("/api/v1/categories", json={"id": "cat_rent_in", "name": "Huur ontvangen", "parent_id": INCOME_ROOT_ID})
    assert made.status_code == 201, made.text
    assert made.json()["kind"] == KIND_INCOME
    loose = await client.post("/api/v1/categories", json={"id": "cat_hobby", "name": "Hobby"})
    assert loose.json()["kind"] == KIND_EXPENSE

    moved_out = await client.patch("/api/v1/categories/cat_rent_in", json={"parent_id": "cat_groceries"})
    assert moved_out.status_code == 200, moved_out.text
    assert moved_out.json()["kind"] == KIND_EXPENSE
    moved_in = await client.patch("/api/v1/categories/cat_hobby", json={"parent_id": INCOME_ROOT_ID})
    assert moved_in.json()["kind"] == KIND_INCOME

    # The one definition the sign guard reads is the column.
    income = await load_income_category_ids(db_session)
    assert "cat_hobby" in income and INCOME_ROOT_ID in income and "cat_rent_in" not in income



@pytest.mark.asyncio
async def test_a_move_carries_the_kind_down_the_whole_branch(db_session: AsyncSession) -> None:
    """#1347: the listener re-derived the kind of the category that moved and nothing under it. The
    API keeps the tree one level deep, but an older install can hold a deeper row, and the API lets a
    parent with children move to the top: its child then stayed `income` after leaving income."""
    db_session.add(Category(id="cat_rent_1347", name="Rent in", parent_id=INCOME_ROOT_ID))
    await db_session.commit()
    db_session.add(Category(id="cat_garage_1347", name="Garage", parent_id="cat_rent_1347"))
    await db_session.commit()
    rent = await db_session.get(Category, "cat_rent_1347")
    assert rent is not None
    rent.parent_id = None
    await db_session.commit()
    kinds = {
        c.id: c.kind
        for c in (await db_session.execute(select(Category).where(Category.id.like("cat_%_1347")))).scalars().all()
    }
    assert kinds == {"cat_rent_1347": KIND_EXPENSE, "cat_garage_1347": KIND_EXPENSE}
    assert "cat_garage_1347" not in await load_income_category_ids(db_session)


@pytest.mark.asyncio
async def test_a_value_written_by_hand_does_not_survive_the_flush(db_session: AsyncSession) -> None:
    db_session.add(Category(id="cat_rent_in", name="Huur ontvangen", parent_id=INCOME_ROOT_ID, kind=KIND_EXPENSE))
    await db_session.commit()
    rent = (await db_session.execute(select(Category).where(Category.id == "cat_rent_in"))).scalar_one()
    assert rent.kind == KIND_INCOME
    rent.kind = KIND_EXPENSE
    await db_session.commit()
    await db_session.refresh(rent)
    assert rent.kind == KIND_INCOME


def test_the_demo_seeder_writes_a_tree_whose_kind_matches_it(tmp_path: pathlib.Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'demo.db'}")
    create_schema(engine)
    with Session(engine) as session:
        demo_data._seed_categories(session)
        session.commit()
        rows = [(c.id, c.parent_id, c.kind) for c in session.scalars(select(Category))]
    assert any(kind == KIND_INCOME for _c, _p, kind in rows)
    assert _misfiled(rows) == []


def test_the_erasure_puts_the_kind_back_with_the_tree(tmp_path: pathlib.Path) -> None:
    """The reader moved Salaris out of income; erasure returns the shipped tree, kind included."""
    database = tmp_path / "balance.db"
    database_at(database, "head", builder=_build_from_migrations)  # the run's template of that build
    with sqlite3.connect(database) as db:
        db.execute("UPDATE categories SET parent_id = NULL, kind = 'expense' WHERE id = 'cat_salary'")
    erase_instance.erase(database, {}, apply=True)
    assert _misfiled(_rows(database)) == []
    assert {cid: kind for cid, _p, kind in _rows(database)}["cat_salary"] == KIND_INCOME


def test_the_lexicons_own_income_targets_are_income_in_the_shipped_tree() -> None:
    """The lexicon keeps two target ids as income without a database to ask; they must be income
    categories in the tree every install ships, or its direction check disagrees with the column."""
    shipped_parent = {cid: parent for cid, _name, parent, _icon, _system in SHIPPED_CATEGORIES}
    for cid in business_lexicon._INCOME_CATEGORIES:
        assert shipped_parent.get(cid) == INCOME_ROOT_ID or cid == INCOME_ROOT_ID, cid


@pytest.mark.asyncio
async def test_a_kind_older_code_left_behind_follows_the_tree_again_at_start(
    db_session: AsyncSession, own_session: None
) -> None:
    """#1380: an update migrates and restarts minutes later, and a rollback puts older code back on
    the migrated column. That code writes past the listener: a category it moved out of income keeps
    `income`, one it made under income has the server default `expense`. The start walks the tree
    again, both ways."""
    from app.main import _category_kinds_follow_the_tree

    async def rows() -> list[tuple[str, str | None, str]]:
        result = await db_session.execute(select(Category.id, Category.parent_id, Category.kind))
        return [(cid, parent, kind) for cid, parent, kind in result.all()]

    # Plain SQL, which is what older code's writes are to this column: no listener runs.
    await db_session.execute(text("UPDATE categories SET parent_id = NULL WHERE id = 'cat_salary'"))
    await db_session.execute(text("UPDATE categories SET kind = 'expense' WHERE id = 'cat_income_other'"))
    await db_session.commit()
    assert sorted(_misfiled(await rows())) == [
        "cat_income_other (under cat_income) is expense",
        "cat_salary (under None) is income",
    ]

    await _category_kinds_follow_the_tree()

    db_session.expire_all()
    assert _misfiled(await rows()) == []
    income = await load_income_category_ids(db_session)
    assert "cat_income_other" in income and "cat_salary" not in income


def test_the_start_walks_the_tree_before_the_month_close_reads_it() -> None:
    """The envelope board's income average reads the column, and the month close is its first
    reader in the lifespan, which no test runs, so the order is read from the source."""
    import inspect

    import app.main as main

    source = inspect.getsource(main)
    lifespan = source[source.index("async def lifespan(") :]
    assert lifespan.index("await _category_kinds_follow_the_tree()") < lifespan.index(
        "await _scheduled_envelope_close()"
    )
