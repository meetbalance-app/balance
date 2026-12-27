"""The legacy budgets on subcategories under a budgeted parent leave, and no total moves (#2187, point 6).

Before one budget per branch was enforced, a subcategory could carry a budget under a parent that
carried one too. The board drops such a child (`_without_budgeted_descendants`: the parent wins), the
dashboard gives it no ceiling, the alerts follow the board, and the close takes its rows in place
carrying nothing, so its budget counts nowhere; the category screen still showed it. The owner's
ruling A of 12 October 2026: a one-time data migration clears them, the update's database copy
taken first, no screen line.

Two halves. The first runs the migration's own function on the suite's database under a ledger
that holds every neighbouring shape, and holds the board of three months, the close preview and
the dashboard's breakdown to what they were, figure for figure; only the category screen changes.
The second runs the real chain on a file database: the rows cleared, the minor-unit twin with them,
a second run clearing nothing, and the downgrade leaving the data as the upgrade left it.
"""

from __future__ import annotations

import importlib.util
import os
import pathlib
import shutil
import sqlite3
import subprocess
import sys
from datetime import date
from types import ModuleType

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction
from tests.alembic_template import database_at

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
MIGRATION = BACKEND_DIR / "alembic/versions/20261109_21d88ae1872a_clear_shadowed_child_budgets.py"
BEFORE = "3d29d02c7a03"
THIS = "21d88ae1872a"

_TODAY = "2026-09-15 12:00:00"

# A budgeted parent and the legacy budgets under it: cleared.
_SHOPPING = "cat_2187_6_shopping"
_SHOES = "cat_2187_6_shoes"
_BOOTS = "cat_2187_6_old_boots"  # archived child
_WRAP = "cat_2187_6_gift_wrap"  # child put aside
_SOCKS = "cat_2187_6_socks"  # a target, no budget: not a budget, left alone
# Budgets the board counts, which stay.
_FOOD = "cat_2187_6_food"
_HOME = "cat_2187_6_home"  # a group carrying no money
_GARDEN = "cat_2187_6_garden"  # its budgeted child, a board row
_WEDDING = "cat_2187_6_wedding"  # budgeted and put aside
_RINGS = "cat_2187_6_rings"  # its budgeted child, a board row
_HOBBY = "cat_2187_6_hobby"  # budgeted and archived
_PAINT = "cat_2187_6_paint"  # its budgeted child, a board row
# Older data's depth, a budgeted child holding a budgeted grandchild under a budgeted root, stays
# whole: the grandchild cleared would become a row of its own (its parent is not on the board, so
# nothing leaves it out as a holder), and the child cleared would lift the grandchild onto it.
_TRAVEL = "cat_2187_6_travel"
_FLIGHTS = "cat_2187_6_flights"
_UPGRADES = "cat_2187_6_upgrades"
# A legacy child under each board row that sits under a parent the board does not count (a group,
# one put aside, one archived): the board row is its parent, so the child goes.
_SEEDS = "cat_2187_6_seeds"
_ENGRAVING = "cat_2187_6_engraving"
_BRUSHES = "cat_2187_6_brushes"

CLEARED = {_SHOES, _BOOTS, _WRAP, _SEEDS, _ENGRAVING, _BRUSHES}


def _load() -> ModuleType:
    """The migration by path; `alembic.op` is touched only inside upgrade() and downgrade()."""
    spec = importlib.util.spec_from_file_location("mig_21d88ae1872a", MIGRATION)
    assert spec and spec.loader, f"cannot load {MIGRATION}"
    module = importlib.util.module_from_spec(spec)
    sys.modules["mig_21d88ae1872a"] = module
    spec.loader.exec_module(module)
    return module


def _row(month: str, category_id: str, budgeted: float, status: str) -> BudgetEnvelope:
    return BudgetEnvelope(
        id=f"env_2187_6_{category_id}_{month}",
        month_key=month,
        category_id=category_id,
        opening_balance=0.0,
        budgeted_amount=budgeted,
        spent_amount=0.0,
        rollover_in=0.0,
        rollover_out=0.0,
        closing_balance=budgeted,
        status=status,
    )


def _spend(txn_id: str, category_id: str, amount: float, day: int) -> Transaction:
    return Transaction(
        id=txn_id,
        account_id="acc_2187_6",
        booking_date=date(2026, 9, day),
        value_date=date(2026, 9, day),
        amount=amount,
        currency="EUR",
        category_id=category_id,
        counterparty_name="Shop",
        is_internal_transfer=False,
    )


async def _ledger(db: AsyncSession) -> None:
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db.add(
        Account(
            id="acc_2187_6",
            iban="NL91SPN2187000006",
            name="Payment account",
            balance=2500.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
            is_own_account=True,
        )
    )
    db.add_all(
        [
            Category(id=_SHOPPING, name="Shopping", monthly_budget=200.0, sort_order=1),
            Category(id=_SHOES, name="Shoes", monthly_budget=50.0, parent_id=_SHOPPING),
            Category(
                id=_BOOTS,
                name="Old boots",
                monthly_budget=20.0,
                parent_id=_SHOPPING,
                is_archived=True,
            ),
            Category(
                id=_WRAP,
                name="Gift wrap",
                monthly_budget=25.0,
                parent_id=_SHOPPING,
                is_hidden_from_budgets=True,
            ),
            Category(
                id=_SOCKS,
                name="Socks",
                monthly_budget=0.0,
                parent_id=_SHOPPING,
                target_amount=10.0,
                target_type="monthly",
            ),
            Category(id=_FOOD, name="Food", monthly_budget=300.0, sort_order=2),
            Category(id=_HOME, name="Home", monthly_budget=0.0, sort_order=3),
            Category(id=_GARDEN, name="Garden", monthly_budget=80.0, parent_id=_HOME),
            Category(
                id=_WEDDING, name="Wedding", monthly_budget=100.0, is_hidden_from_budgets=True
            ),
            Category(id=_RINGS, name="Rings", monthly_budget=30.0, parent_id=_WEDDING),
            Category(id=_HOBBY, name="Hobby", monthly_budget=100.0, is_archived=True),
            Category(id=_PAINT, name="Paint", monthly_budget=40.0, parent_id=_HOBBY),
            Category(id=_TRAVEL, name="Travel", monthly_budget=150.0, sort_order=4),
            Category(id=_FLIGHTS, name="Flights", monthly_budget=60.0, parent_id=_TRAVEL),
        ]
    )
    await db.flush()
    db.add_all(
        [
            Category(id=_UPGRADES, name="Upgrades", monthly_budget=15.0, parent_id=_FLIGHTS),
            Category(id=_SEEDS, name="Seeds", monthly_budget=10.0, parent_id=_GARDEN),
            Category(id=_ENGRAVING, name="Engraving", monthly_budget=5.0, parent_id=_RINGS),
            Category(id=_BRUSHES, name="Brushes", monthly_budget=4.0, parent_id=_PAINT),
        ]
    )
    await db.flush()
    # August closed, the legacy child's row with it (written before the rule); September holds an
    # open row for each legacy child the board drops, the shape the pool once counted (#1255).
    for category_id, budgeted in (
        (_SHOPPING, 200.0),
        (_FOOD, 300.0),
        (_SHOES, 50.0),
        (_GARDEN, 80.0),
    ):
        db.add(_row("2026-08", category_id, budgeted, "closed"))
    for category_id, budgeted in (
        (_SHOES, 50.0),
        (_FLIGHTS, 60.0),
        (_UPGRADES, 15.0),
        (_WRAP, 25.0),
        (_SEEDS, 10.0),
    ):
        db.add(_row("2026-09", category_id, budgeted, "open"))
    db.add_all(
        [
            _spend("txn_2187_6_shoes", _SHOES, -30.0, 3),
            _spend("txn_2187_6_shopping", _SHOPPING, -20.0, 4),
            _spend("txn_2187_6_food", _FOOD, -40.0, 5),
            _spend("txn_2187_6_garden", _GARDEN, -10.0, 6),
            _spend("txn_2187_6_rings", _RINGS, -5.0, 7),
            _spend("txn_2187_6_upgrades", _UPGRADES, -12.0, 8),
            _spend("txn_2187_6_seeds", _SEEDS, -7.0, 9),
            _spend("txn_2187_6_brushes", _BRUSHES, -3.0, 10),
        ]
    )
    await db.commit()


async def _what_counts(client: AsyncClient) -> dict[str, object]:
    """Every figure a budget reaches: three months of the board, the close preview, the dashboard."""
    seen: dict[str, object] = {}
    with time_machine.travel(_TODAY, tick=False):
        for month in ("2026-08", "2026-09", "2026-10"):
            response = await client.get("/api/v1/budgets/envelopes", params={"month_key": month})
            assert response.status_code == 200, response.text
            seen[f"board {month}"] = response.json()
        response = await client.get(
            "/api/v1/budgets/envelopes/close-preview", params={"month_key": "2026-09"}
        )
        assert response.status_code == 200, response.text
        seen["close preview 2026-09"] = response.json()
        response = await client.get(
            "/api/v1/dashboard/categories",
            params={"from_date": "2026-09-01", "to_date": "2026-09-30"},
        )
        assert response.status_code == 200, response.text
        seen["dashboard 2026-09"] = response.json()
    return seen


async def _category_screen(client: AsyncClient) -> dict[str, float]:
    response = await client.get("/api/v1/categories", params={"include_archived": "true"})
    assert response.status_code == 200, response.text
    return {
        c["id"]: float(c["monthly_budget"])
        for c in response.json()
        if c["id"].startswith("cat_2187_6_")
    }


@pytest.mark.asyncio
async def test_the_board_counts_none_of_them_today_and_after_the_migration_nothing_moves(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session)
    before = await _what_counts(client)
    screen = await _category_screen(client)

    # The shape on the code before the migration: the screen shows the legacy budgets, and the
    # board has no row for them while it does for the budgets beside them that count.
    assert {cid: screen[cid] for cid in sorted(CLEARED)} == {
        _BOOTS: 20.0,
        _BRUSHES: 4.0,
        _ENGRAVING: 5.0,
        _SEEDS: 10.0,
        _SHOES: 50.0,
        _WRAP: 25.0,
    }
    rows = {item["category_id"] for item in before["board 2026-09"]["items"]}
    assert not rows & (CLEARED | {_FLIGHTS, _UPGRADES})
    assert {_SHOPPING, _FOOD, _GARDEN, _PAINT, _TRAVEL} <= rows
    assert _RINGS in rows  # the child of a parent put aside counts, so it keeps its budget

    cleared = await db_session.run_sync(
        lambda s: _load().clear_shadowed_child_budgets(s.connection())
    )
    await db_session.commit()
    db_session.expire_all()

    assert cleared == sorted(CLEARED)
    assert await _what_counts(client) == before
    after = await _category_screen(client)
    assert {cid for cid, amount in after.items() if amount != screen[cid]} == CLEARED
    assert all(after[cid] == 0 for cid in CLEARED)
    socks = await db_session.get(Category, _SOCKS)
    assert socks is not None and socks.target_amount == 10.0  # a target is not a budget

    # Once is all it does: the second run finds nothing.
    again = await db_session.run_sync(
        lambda s: _load().clear_shadowed_child_budgets(s.connection())
    )
    assert again == []


def _alembic(db: pathlib.Path, *args: str) -> str:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=str(BACKEND_DIR),
        env={**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db}"},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, (
        f"alembic {' '.join(args)} failed:\n{result.stderr or result.stdout}"
    )
    return result.stdout + result.stderr


_COLUMNS = (
    "id, name, color, monthly_budget, icon, is_system, is_excluded_from_cashflow, is_archived, "
    "rollover_enabled, parent_id, created_at, updated_at, is_hidden_from_budgets"
)


def _insert(
    conn: sqlite3.Connection,
    cid: str,
    budget: float,
    parent: str | None,
    *,
    hidden: int = 0,
    archived: int = 0,
) -> None:
    conn.execute(
        f"INSERT INTO categories ({_COLUMNS}) VALUES (?, ?, '#6b7280', ?, 'tag', 0, 0, ?, 0, ?, "  # noqa: S608 — the column list is a module constant; every value is bound
        "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, ?)",
        (cid, cid, budget, archived, parent, hidden),
    )


@pytest.fixture(scope="module")
def before_db(tmp_path_factory: pytest.TempPathFactory) -> pathlib.Path:
    db = tmp_path_factory.mktemp("shadowed-child-budgets") / "before.db"
    database_at(db, BEFORE)
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE categories SET monthly_budget = 0")
        _insert(conn, _SHOPPING, 200.0, None)
        _insert(conn, _SHOES, 50.25, _SHOPPING)
        _insert(conn, _WRAP, 25.0, _SHOPPING, hidden=1)
        _insert(conn, _HOME, 0.0, None)
        _insert(conn, _GARDEN, 80.0, _HOME)
        _insert(conn, _WEDDING, 100.0, None, hidden=1)
        _insert(conn, _RINGS, 30.0, _WEDDING)
        _insert(conn, _TRAVEL, 150.0, None)
        _insert(conn, _FLIGHTS, 60.0, _TRAVEL)
        _insert(conn, _UPGRADES, 15.0, _FLIGHTS)
        _insert(conn, _SEEDS, 10.0, _GARDEN)
        _insert(conn, _ENGRAVING, 5.0, _RINGS)
    return db


@pytest.fixture
def db(before_db: pathlib.Path, tmp_path: pathlib.Path) -> pathlib.Path:
    copy = tmp_path / "copy.db"
    shutil.copy(before_db, copy)
    return copy


def _budgets(db: pathlib.Path) -> dict[str, tuple[float, int | None]]:
    with sqlite3.connect(db) as conn:
        return {
            cid: (budget, minor)
            for cid, budget, minor in conn.execute(
                "SELECT id, monthly_budget, monthly_budget_minor FROM categories WHERE id LIKE 'cat_2187_6_%'"
            )
        }


def test_the_chain_clears_them_with_their_twin_and_nothing_else(db: pathlib.Path) -> None:
    assert _budgets(db)[_SHOES] == (50.25, 5025)
    output = _alembic(db, "upgrade", THIS)
    assert "cleared 4 subcategory budget(s)" in output
    assert _budgets(db) == {
        _SHOPPING: (200.0, 20000),
        _SHOES: (0.0, 0),
        _WRAP: (0.0, 0),
        _HOME: (0.0, 0),
        _GARDEN: (80.0, 8000),
        _WEDDING: (100.0, 10000),
        _RINGS: (30.0, 3000),
        _TRAVEL: (150.0, 15000),
        _FLIGHTS: (60.0, 6000),
        _UPGRADES: (15.0, 1500),
        _SEEDS: (0.0, 0),
        _ENGRAVING: (0.0, 0),
    }


def test_the_downgrade_leaves_the_data_and_a_second_upgrade_clears_nothing(
    db: pathlib.Path,
) -> None:
    _alembic(db, "upgrade", THIS)
    after = _budgets(db)
    _alembic(db, "downgrade", BEFORE)
    assert _budgets(db) == after
    output = _alembic(db, "upgrade", THIS)
    assert "cleared 0 subcategory budget(s)" in output
    assert _budgets(db) == after
