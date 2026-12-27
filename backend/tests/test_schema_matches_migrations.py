"""The schema the suite tests on must be the schema a real machine gets.

THE DEFECT THIS EXISTS FOR. `conftest.py` builds the test database with
`Base.metadata.create_all` and never runs a migration — it says so itself. So a column added to a
model with no migration behind it is invisible to all 1900-odd tests: every one of them passes,
against a schema that exists nowhere. It surfaces at deploy, which is the most expensive place to
find it. That happened on 2026-08-27 with `report_archives.title`, and only the E2E stack could
have caught it — incidentally, and only if a Playwright spec happened to touch the broken
endpoint. There is no report-archive spec.

WHAT NONE OF THE NEIGHBOURING CHECKS ASK. `check_migration_expand_only.py` reads migrations that
were WRITTEN, so it cannot see one that never was. The three preflight alembic stages compare
migrations to migrations. Nothing in the suite calls `inspect()`. See #666.

THE HAZARD IN WRITING THIS TEST, measured rather than assumed. `get_settings()` is `lru_cache`d,
and with no `DATABASE_URL` in the environment it resolves to
`sqlite+aiosqlite:////opt/balance/backend/data/balance.db` — the REAL database. Measured on this
box. A first prototype ran alembic in-process and hit exactly that; it was harmless only because
that database happened to be at head, which is the kind of luck a test must not rest on.

Inside the suite the danger is different and quieter. `conftest.py` overrides `DATABASE_URL` to
`:memory:` and asserts it, so a run that read the settings as they are would migrate nothing at
all and leave an EMPTY file. Both comparisons below would then be between two empty schemas and
would pass while measuring nothing. That is why the cached settings' `DATABASE_URL` is pointed at
the temp file for the run and put back after it, why the fixture asserts both files came back
non-empty, and why the first test asserts each side has more than forty tables before comparing
anything. The migrations ran in a child process (`uv run alembic`) until that child died of a
segfault after its last migration, once under four xdist workers at load 20+ (#2135): they now run
in this process, in a thread of their own, as the app's own start runs them.

The real database's mtime is captured either side of the build and compared. A test that runs on
`balance.db` by accident is worse than no test.
"""

from __future__ import annotations

import os
import pathlib
import sqlite3
import subprocess
from concurrent.futures import ThreadPoolExecutor

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory

from alembic import command
from app.core.config import get_settings

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
REAL_DB = BACKEND_DIR / "data" / "balance.db"

# Not part of the model layer, and correctly absent from it.
IGNORED_TABLES = {
    "alembic_version",  # Alembic's own bookkeeping
    "sqlite_stat1",  # written by ANALYZE, not by either side
    # The exact-money migration's control figures (#1847): written once by that migration, read
    # over sqlite3 by scripts/verify_money_migration.py, and by nothing in the app — bookkeeping of a
    # migration, like alembic_version.
    "money_migration_checks",
}

# FTS5 creates a virtual table plus five shadow tables that no model declares.
def _is_fts(table: str) -> bool:
    return "_fts" in table


"""
DIFFERENCES THAT WERE RULED ON AND ARE STILL VISIBLE IN THE SCHEMA.

Ten disagreements were found and each was decided by the maintainer (#666). Nine are gone: three indexes moved into the
transactions model and four into their own, one column type took the migration's length, one took
the migration's type. One survives, and its entry says why it does
rather than what the open question was.

They are COUNTED and the set is asserted exactly: a new difference cannot hide behind an entry
written for an older one, which is the exact hole a tolerance list is easiest to reopen. Repairing
one makes this file FAIL until its entry is removed — proven, twice, when the eight were repaired.
"""
UNRULED_TYPES = {
    "transaction_attachments.ocr_status": "RULED: the model is right, measured — the enum has four "
    "values and the longest, `ocr_failed`, is exactly ten characters, so the migration's 20 is "
    "slack that protects nothing. NOT REPAIRED, deliberately: narrowing a column is a contracting "
    "change the expand-only gate would refuse, and it would alter no behaviour at all on SQLite, "
    "which does not enforce a VARCHAR length. Decided, not closed.",
}

UNRULED_INDEXES: set[str] = set()
# Empty, and that was earned: all seven indexes that existed only in the migrations now sit
# in their model. Should it fill again, each entry ought to carry a reason.


def _schema(db: pathlib.Path) -> tuple[set[str], dict[str, dict[str, tuple[str, int]]], dict[str, set[str]]]:
    """(tables, {table: {column: (type, notnull)}}, {table: {index}})."""
    conn = sqlite3.connect(db)
    try:
        tables = {
            name
            for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
            if name not in IGNORED_TABLES and not _is_fts(name)
        }
        columns: dict[str, dict[str, tuple[str, int]]] = {}
        indexes: dict[str, set[str]] = {}
        for table in tables:
            columns[table] = {
                row[1]: (row[2], row[3]) for row in conn.execute(f'PRAGMA table_info("{table}")')
            }
            indexes[table] = {
                row[1]
                for row in conn.execute(f'PRAGMA index_list("{table}")')
                if not row[1].startswith("sqlite_autoindex")
            }
        return tables, columns, indexes
    finally:
        conn.close()


def _triggers(db: pathlib.Path) -> dict[str, str]:
    """{trigger: its CREATE TRIGGER text, whitespace normalised}, the FTS5 triggers left out."""
    conn = sqlite3.connect(db)
    try:
        return {
            name: " ".join(sql.split())
            for name, sql in conn.execute("SELECT name, sql FROM sqlite_master WHERE type='trigger'")
            if not _is_fts(name)
        }
    finally:
        conn.close()


def _build_from_migrations(target: pathlib.Path) -> None:
    """Run the migrations on the target alone: in this process, in a thread of their own (#2135).

    `env.py` reads the URL from the cached settings, so they name the target until the thread is
    done. A config with no file, so `env.py` never calls `fileConfig` over the worker's logging; a
    thread, so its `asyncio.run` leaves the worker's event loop alone."""
    config = Config()
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    with pytest.MonkeyPatch.context() as patch, ThreadPoolExecutor(max_workers=1) as thread:
        patch.setattr(get_settings(), "DATABASE_URL", f"sqlite+aiosqlite:///{target}")
        thread.submit(command.upgrade, config, "head").result()


def _build_from_models(target: pathlib.Path) -> None:
    """Create the schema from the models, through the import surface the app itself uses.

    A fresh interpreter, as that surface is what it measures; should it die as the migrations'
    child once did (#2135), faulthandler puts every thread's stack in the failure."""
    script = (
        "import asyncio\n"
        "from sqlalchemy.ext.asyncio import create_async_engine\n"
        "import app.models  # the package that claims to register every model\n"
        "from app.models.base import Base\n"
        "async def main():\n"
        f'    engine = create_async_engine("sqlite+aiosqlite:///{target}")\n'
        "    async with engine.begin() as conn:\n"
        "        await conn.run_sync(Base.metadata.create_all)\n"
        "    await engine.dispose()\n"
        "asyncio.run(main())\n"
    )
    result = subprocess.run(
        ["uv", "run", "python", "-c", script],
        cwd=str(BACKEND_DIR),
        env={**os.environ, "PYTHONFAULTHANDLER": "1"},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, f"create_all failed:\n{result.stderr or result.stdout}"


@pytest.fixture(scope="module")
def both_schemas(tmp_path_factory: pytest.TempPathFactory) -> dict[str, object]:
    tmp = tmp_path_factory.mktemp("schema-drift")
    migrated, modelled = tmp / "migrated.db", tmp / "modelled.db"

    # THE GUARD, measured rather than trusted: whatever the two builds do, the real database
    # must be exactly as it was. Outside the suite `get_settings()` names the real DSN.
    before = REAL_DB.stat().st_mtime_ns if REAL_DB.exists() else None

    _build_from_migrations(migrated)
    _build_from_models(modelled)
    # An empty file is the quiet failure: if the explicit DSN ever stops reaching `env.py` or the
    # child, it reads conftest's `:memory:`, writes nothing, and two empty schemas compare equal.
    for label, path in (("migrated", migrated), ("modelled", modelled)):
        assert path.exists() and path.stat().st_size > 0, (
            f"the {label} database is empty or absent — the explicit DATABASE_URL did not reach "
            "the build, so it fell back to conftest's `:memory:` and wrote nothing"
        )

    after = REAL_DB.stat().st_mtime_ns if REAL_DB.exists() else None
    assert before == after, (
        f"{REAL_DB} was modified while building a throwaway schema. Each build must name its own "
        "file: the migrations through the settings' DATABASE_URL for the run, the models through "
        "their own engine's URL."
    )
    assert not migrated.samefile(modelled)

    return {
        "migrated": _schema(migrated),
        "modelled": _schema(modelled),
        "migrated_triggers": _triggers(migrated),
        "modelled_triggers": _triggers(modelled),
    }


def test_a_child_process_cannot_fail_the_migrated_build(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The migrated side is built with no child process to die (#2135).

    On 6 October 2026 `uv run alembic upgrade head` answered 139 under four xdist workers on a box
    at load 20+: `uv` says 139 when its child dies of SIGSEGV, and this one died after its last
    migration had run. Here every child answers that way, and the build still reaches head, on the
    file it was given, with the worker's settings as they were and the real database untouched."""

    def died_of_sigsegv(args: object, *_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args, 139, "", "")

    def no_child(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("the migrated build started a child process")

    monkeypatch.setattr(subprocess, "run", died_of_sigsegv)
    monkeypatch.setattr(subprocess, "Popen", no_child)
    url = get_settings().DATABASE_URL
    before = REAL_DB.stat().st_mtime_ns if REAL_DB.exists() else None
    target = tmp_path / "migrated.db"

    _build_from_migrations(target)

    (tables, _, _) = _schema(target)
    assert len(tables) > 40, f"the migrated schema has only {len(tables)} tables"
    head = ScriptDirectory(str(BACKEND_DIR / "alembic")).get_current_head()
    with sqlite3.connect(target) as db:
        assert db.execute("SELECT version_num FROM alembic_version").fetchall() == [(head,)]
    assert url == get_settings().DATABASE_URL, "the worker's settings still name the target"
    assert (REAL_DB.stat().st_mtime_ns if REAL_DB.exists() else None) == before


def test_every_table_exists_on_both_sides(both_schemas: dict[str, object]) -> None:
    (mig_tables, _, _) = both_schemas["migrated"]
    (mod_tables, _, _) = both_schemas["modelled"]

    # THE INSTRUMENT FIRST. If either side came back empty the sweeps below would compare nothing
    # and pass — the shape of failure this whole file exists to catch.
    assert len(mig_tables) > 40, f"the migrated schema has only {len(mig_tables)} tables"
    assert len(mod_tables) > 40, f"the modelled schema has only {len(mod_tables)} tables"

    assert sorted(mig_tables - mod_tables) == [], (
        "these tables are created by a migration and declared by no model — either the model is "
        "missing, or app/models/__init__.py does not import it"
    )
    assert sorted(mod_tables - mig_tables) == [], (
        "these tables are declared by a model and created by no migration — a fresh install would "
        "not have them"
    )


def test_every_column_exists_on_both_sides(both_schemas: dict[str, object]) -> None:
    (mig_tables, mig_cols, _) = both_schemas["migrated"]
    (mod_tables, mod_cols, _) = both_schemas["modelled"]

    missing_migration: list[str] = []
    missing_model: list[str] = []
    for table in sorted(mig_tables & mod_tables):
        for name in sorted(mod_cols[table].keys() - mig_cols[table].keys()):
            missing_migration.append(f"{table}.{name}: in the model, NOT created by any migration")
        for name in sorted(mig_cols[table].keys() - mod_cols[table].keys()):
            missing_model.append(f"{table}.{name}: created by a migration, in no model")

    assert missing_migration == [], "\n".join(missing_migration)
    assert missing_model == [], "\n".join(missing_model)


def test_nullability_agrees(both_schemas: dict[str, object]) -> None:
    (mig_tables, mig_cols, _) = both_schemas["migrated"]
    (mod_tables, mod_cols, _) = both_schemas["modelled"]

    differences = [
        f"{table}.{name}: migration notnull={mig_cols[table][name][1]} "
        f"model notnull={mod_cols[table][name][1]}"
        for table in sorted(mig_tables & mod_tables)
        for name in sorted(mig_cols[table].keys() & mod_cols[table].keys())
        if mig_cols[table][name][1] != mod_cols[table][name][1]
    ]
    # Nullability is the one of the three that CHANGES BEHAVIOUR on SQLite: a NOT NULL the model
    # believes in and the table does not will accept a row the code says cannot exist.
    assert differences == [], "\n".join(differences)


def test_the_unruled_differences_are_still_exactly_those(both_schemas: dict[str, object]) -> None:
    """The three type disagreements and seven indexes, held for a per-case ruling (#666).

    Not tolerated silently: this fails if one is repaired (remove the entry), if one moves, or if a
    NEW one appears — the last is the case a plain allowlist would have covered by accident.
    """
    (mig_tables, mig_cols, mig_idx) = both_schemas["migrated"]
    (mod_tables, mod_cols, mod_idx) = both_schemas["modelled"]

    types_now = {
        f"{table}.{name}": f"migration={mig_cols[table][name][0]} model={mod_cols[table][name][0]}"
        for table in sorted(mig_tables & mod_tables)
        for name in sorted(mig_cols[table].keys() & mod_cols[table].keys())
        if mig_cols[table][name][0] != mod_cols[table][name][0]
    }
    assert sorted(types_now) == sorted(UNRULED_TYPES), (
        "the set of type disagreements changed. New ones need a ruling in #666; repaired ones "
        f"need their entry removed.\n  now: {sorted(types_now)}\n  held: {sorted(UNRULED_TYPES)}"
    )

    indexes_now = {
        f"{table}.{name}"
        for table in sorted(mig_tables & mod_tables)
        for name in mig_idx[table] - mod_idx[table]
    }
    assert indexes_now == UNRULED_INDEXES, (
        "the set of indexes that exist only in the migrations changed.\n"
        f"  now: {sorted(indexes_now)}\n  held: {sorted(UNRULED_INDEXES)}"
    )

    orphans = {
        f"{table}.{name}"
        for table in sorted(mig_tables & mod_tables)
        for name in mod_idx[table] - mig_idx[table]
    }
    # The other direction has no held cases, so it is a hard failure: an index a model declares
    # and no migration creates is one a real database never gets.
    assert orphans == set(), sorted(orphans)


def test_every_trigger_is_the_same_on_both_sides(both_schemas: dict[str, object]) -> None:
    """A `create_all` database carries the triggers a migrated one does, text for text (#1849).

    The money twins of #1847 are kept equal to their Floats by triggers the migration creates; a
    database built from the models got the columns and no triggers, so its twins stayed NULL, and a
    money path that reads the twins found nothing on the suite's database or a demo household's.
    `app/models/money_minor_triggers.py` holds a copy of the migration's trigger text; the two
    exist twice because a migration imports no app code, and this is what keeps them one.
    The FTS5 triggers are left out on both sides, as their tables are above.
    """
    migrated = both_schemas["migrated_triggers"]
    modelled = both_schemas["modelled_triggers"]
    assert isinstance(migrated, dict) and isinstance(modelled, dict)

    # THE INSTRUMENT FIRST: 28 columns with an insert and an update trigger each (#1847's 29, less
    # the one #1911 dropped), seven that follow an owner's currency, two for the base and two for
    # the rate quotes; and the two that keep `transactions.bank_pending` (#2827, F1). An empty side
    # compares equal to an empty side.
    assert len(migrated) == 69, (
        f"the migrated schema has {len(migrated)} triggers, not the 67 of #1847 and #1911 and the 2 of #2827"
    )

    assert sorted(migrated.keys() - modelled.keys()) == [], (
        "these triggers exist after the migrations and not after create_all: add them to "
        "app/models/money_minor_triggers.py"
    )
    assert sorted(modelled.keys() - migrated.keys()) == [], (
        "these triggers exist after create_all and after no migration: a real database lacks them"
    )
    assert sorted(name for name in migrated if migrated[name] != modelled[name]) == [], (
        "these triggers are defined differently by the migration and by create_all"
    )
