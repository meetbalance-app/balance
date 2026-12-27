"""The seeded-budget migration must clear a fresh install and never touch one that budgets.

The rule it encodes is a one-way risk: leaving a ceiling nobody chose costs a reader an empty card
they can fill in; deleting one they DID choose costs them a decision. So the predicate has to be
wrong only in the first direction, and these tests pin both sides of it.

WHY THE PREDICATE IS AT INSTALL LEVEL AND NOT PER ROW. The first version asked, per category, "is
this row untouched" — value still at the seed, `updated_at` not later than `created_at`, no
envelope posting. Measured against three real databases it cleared nothing at all, including a
virgin one:

  * `updated_at` is already later than `created_at` on 29 of 30 categories in a database that was
    created seconds earlier — the later migrations rewrite those rows during the first upgrade;
  * a database with zero transactions carries 16 envelope postings, and on every real database
    inspected every posting is `source_type` `system` or `month_close`, never a person's.

Two signals that fire on everything measure nothing. `test_the_two_signals_that_do_not_work` keeps
that finding executable, so nobody reintroduces either as a "safer" extra condition.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest
import sqlalchemy as sa

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATION = (
    REPO_ROOT / "backend/alembic/versions/b3f6d21c8a47_drop_untouched_seeded_budgets.py"
)


def _load() -> ModuleType:
    """Import the migration by path. `alembic.op` is only touched inside upgrade()/downgrade(),
    so importing the module to reach its predicate is safe outside a migration context."""
    spec = importlib.util.spec_from_file_location("mig_b3f6d21c8a47", MIGRATION)
    assert spec and spec.loader, f"cannot load {MIGRATION}"
    module = importlib.util.module_from_spec(spec)
    sys.modules["mig_b3f6d21c8a47"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def conn():
    """A throwaway SQLite holding just the column the predicate reads."""
    engine = sa.create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(
            sa.text("CREATE TABLE categories (id TEXT PRIMARY KEY, monthly_budget REAL)")
        )
        yield connection


def _seed(connection, rows: dict[str, float]) -> None:
    for cid, amount in rows.items():
        connection.execute(
            sa.text("INSERT INTO categories (id, monthly_budget) VALUES (:id, :amount)"),
            {"id": cid, "amount": amount},
        )


def test_a_fresh_install_has_no_budget_of_its_own(conn) -> None:
    module = _load()
    _seed(conn, dict(module.SEEDED))
    assert module._has_own_budget(conn) is None


def test_one_edited_ceiling_protects_the_whole_set(conn) -> None:
    """Somebody who budgets has adopted the set they budget within — so a single changed amount
    keeps all eight, including the seven still sitting at their default."""
    module = _load()
    rows = dict(module.SEEDED)
    rows["cat_groceries"] = 1000.0  # the amount a real install was measured carrying
    _seed(conn, rows)
    evidence = module._has_own_budget(conn)
    assert evidence is not None
    assert "cat_groceries" in evidence


def test_a_budget_on_a_never_seeded_category_is_also_an_opinion(conn) -> None:
    """The synthetic demo set trips this one: `cat_salary` carries 3850 and was never seeded."""
    module = _load()
    rows = dict(module.SEEDED)
    rows["cat_salary"] = 3850.0
    _seed(conn, rows)
    evidence = module._has_own_budget(conn)
    assert evidence is not None
    assert "cat_salary" in evidence


def test_a_float_round_trip_is_not_an_opinion(conn) -> None:
    """Money is Float (ADR-0003), so the amount is compared with a tolerance and never with `=`.
    A ceiling that comes back a fraction of a cent off is the same ceiling."""
    module = _load()
    rows = dict(module.SEEDED)
    rows["cat_groceries"] = 400.0 + module.TOLERANCE / 2
    _seed(conn, rows)
    assert module._has_own_budget(conn) is None


def test_a_ceiling_a_cent_away_IS_an_opinion(conn) -> None:
    """The other edge of the same tolerance, so it cannot quietly widen into "close enough"."""
    module = _load()
    rows = dict(module.SEEDED)
    rows["cat_groceries"] = 401.0
    _seed(conn, rows)
    assert module._has_own_budget(conn) is not None


def test_zeroed_ceilings_are_not_an_opinion(conn) -> None:
    """After the upgrade has run, the predicate must still say "no opinion" — otherwise a second
    run would report an opinion that is only the first run's own work."""
    module = _load()
    _seed(conn, dict.fromkeys(module.SEEDED, 0.0))
    assert module._has_own_budget(conn) is None


def test_the_two_signals_that_do_not_work_are_not_used() -> None:
    """Executable form of the measurement that killed the first draft.

    `updated_at` and envelope postings both fire on a virgin database, so a predicate consulting
    either would clear nothing, forever, while looking careful. If someone adds one back as an
    extra safety condition, this fails and points at the reason.
    """
    source = MIGRATION.read_text(encoding="utf-8")
    predicate = source.split("def _has_own_budget")[1].split("def upgrade")[0]
    assert "updated_at" not in predicate, (
        "updated_at is later than created_at on 29 of 30 categories in a database created seconds "
        "ago — the later migrations rewrite those rows. It cannot distinguish anything."
    )
    assert "posting" not in predicate.lower(), (
        "every envelope posting on every real database measured carries source_type 'system' or "
        "'month_close'. A posting is not evidence a person adopted a budget."
    )
