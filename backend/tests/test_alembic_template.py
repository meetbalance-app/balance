"""`tests/alembic_template.py` (#2309): a copied template is what the upgrade itself makes, it is
built once per run however often it is asked for, and two workers asking at once build it once."""

from __future__ import annotations

import os
import re
import sqlite3
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from tests import alembic_template
from tests.alembic_template import AIOSQLITE, ALEMBIC, BACKEND_DIR, database_at, template_at


def _alembic_upgrade(db: Path, revision: str) -> None:
    done = subprocess.run(  # noqa: S603 — list form, this interpreter's alembic
        [*ALEMBIC, "upgrade", revision],
        cwd=str(BACKEND_DIR),
        env={**os.environ, "DATABASE_URL": AIOSQLITE.format(db)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr or done.stdout


def _clauses(sql: str | None) -> list[str]:
    """A CREATE statement's clauses, sorted: Alembic's batch mode writes a rebuilt table's
    constraints in set order, so two fresh upgrades of the same tree differ in that order only."""
    return sorted(part.strip() for part in re.split(r",\s*\n|\n", sql or "")) if sql else []


def _schema(db: Path) -> list[tuple[str, str, str, list[str]]]:
    with sqlite3.connect(db) as conn:
        rows = conn.execute("SELECT type, name, tbl_name, sql FROM sqlite_master").fetchall()
    return sorted((kind, name, table, _clauses(sql)) for kind, name, table, sql in rows)


def _version(db: Path) -> list[tuple[str]]:
    with sqlite3.connect(db) as conn:
        return conn.execute("SELECT version_num FROM alembic_version").fetchall()


_STAMP = re.compile(r"'\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}(\.\d+)?'")


def _rows(db: Path) -> list[str]:
    """Every row of every table, as the dump writes it (its CREATE lines are `_schema`'s), with the
    moment a `CURRENT_TIMESTAMP` default wrote left out: the template was built earlier."""
    conn = sqlite3.connect(db)
    try:
        return [_STAMP.sub("'<now>'", line) for line in conn.iterdump() if line.startswith("INSERT INTO")]
    finally:
        conn.close()


def _builds(directory: Path) -> list[str]:
    log = directory / "builds.log"
    return log.read_text().splitlines() if log.exists() else []


@pytest.mark.parametrize("revision", ["head", "c3a1f7e5b208"])
def test_a_copy_is_what_the_upgrade_itself_makes(tmp_path: Path, revision: str) -> None:
    """The run's own template, as the converted tests get it, against an upgrade run here."""
    fresh = tmp_path / "fresh.db"
    _alembic_upgrade(fresh, revision)
    copy = database_at(tmp_path / "copy.db", revision)

    assert _schema(copy) == _schema(fresh)
    assert _version(copy) == _version(fresh) != []
    assert _rows(copy) == _rows(fresh) != []
    with sqlite3.connect(copy) as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "delete"
    template = template_at(revision)
    assert template.parent == alembic_template.run_directory()
    assert not any(template.with_name(template.name + side).exists() for side in ("-wal", "-journal", "-shm"))


# A stand-in for Alembic: counts its runs, waits `SLEEP` seconds so two callers overlap, and writes
# the revision it was asked for; "broken" fails as a failed migration would.
_BUILDER = textwrap.dedent("""
    import os, sqlite3, sys, time
    with open(os.environ["BUILDS"], "a") as counter:
        counter.write(f"{os.getpid()}\\n")
    if sys.argv[2] == "broken":
        sys.exit(3)
    time.sleep(float(os.environ.get("SLEEP", "0")))
    conn = sqlite3.connect(os.environ["DATABASE_URL"].split("///", 1)[1])
    conn.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
    conn.execute("INSERT INTO alembic_version VALUES (?)", (sys.argv[2],))
    conn.commit()
    conn.close()
""")


@pytest.fixture
def builder(tmp_path: Path) -> list[str]:
    script = tmp_path / "builder.py"
    script.write_text(_BUILDER)
    return [sys.executable, str(script)]


def _counted(tmp_path: Path) -> int:
    builds = tmp_path / "builds.txt"
    return len(builds.read_text().splitlines()) if builds.exists() else 0


def test_a_second_request_reuses_the_template(tmp_path: Path, builder: list[str]) -> None:
    run = tmp_path / "run"
    env = {"BUILDS": str(tmp_path / "builds.txt")}
    first = database_at(tmp_path / "one.db", "rev1", command=builder, env=env, directory=run)
    template = template_at("rev1", command=builder, env=env, directory=run)
    stamp = template.stat().st_mtime_ns
    second = database_at(tmp_path / "two.db", "rev1", command=builder, env=env, directory=run)

    assert _counted(tmp_path) == 1
    assert len(_builds(run)) == 1
    assert template.stat().st_mtime_ns == stamp
    assert first.read_bytes() == second.read_bytes() == template.read_bytes()
    assert _version(second) == [("rev1",)]
    assert template.stat().st_mode & 0o222 == 0, "the template is read-only"
    second.write_bytes(b"changed")  # a copy is the test's own; the template stays as built
    assert template.read_bytes() == first.read_bytes()


def test_other_variables_or_another_revision_get_a_template_of_their_own(tmp_path: Path, builder: list[str]) -> None:
    run = tmp_path / "run"
    env = {"BUILDS": str(tmp_path / "builds.txt")}
    plain = template_at("rev1", command=builder, env=env, directory=run)
    other = template_at("rev1", command=builder, env={**env, "ENABLE_BANKING_APP_ID": "another-app"}, directory=run)
    later = template_at("rev2", command=builder, env=env, directory=run)
    assert len({plain, other, later}) == 3
    assert _counted(tmp_path) == 3


def test_an_existing_target_is_refused(tmp_path: Path, builder: list[str]) -> None:
    target = tmp_path / "there.db"
    target.write_bytes(b"")
    with pytest.raises(FileExistsError):
        database_at(target, "rev1", command=builder, env={"BUILDS": str(tmp_path / "b")}, directory=tmp_path / "run")
    assert target.read_bytes() == b""


def test_a_failed_build_leaves_no_template_and_the_next_request_tries_again(tmp_path: Path, builder: list[str]) -> None:
    run = tmp_path / "run"
    env = {"BUILDS": str(tmp_path / "builds.txt")}
    for _ in range(2):
        with pytest.raises(RuntimeError, match="building the template at broken failed"):
            template_at("broken", command=builder, env=env, directory=run)
    assert not list(run.glob("*.db"))
    assert _counted(tmp_path) == 2


_CALLER = textwrap.dedent("""
    import sys
    from pathlib import Path
    sys.path.insert(0, sys.argv[1])
    from tests.alembic_template import database_at
    database_at(Path(sys.argv[3]), "rev1", command=[sys.executable, sys.argv[2]], directory=Path(sys.argv[4]))
""")


def test_two_workers_asking_at_once_build_it_once(tmp_path: Path, builder: list[str]) -> None:
    run = tmp_path / "run"
    env = {**os.environ, "BUILDS": str(tmp_path / "builds.txt"), "SLEEP": "1.5"}
    callers = [
        subprocess.Popen(  # noqa: S603 — list form, this interpreter
            [sys.executable, "-c", _CALLER, str(BACKEND_DIR), builder[1], str(tmp_path / f"w{n}.db"), str(run)],
            env=env,
        )
        for n in range(2)
    ]
    assert [c.wait(timeout=60) for c in callers] == [0, 0]

    assert _counted(tmp_path) == 1, "the second caller waited for the first one's template"
    assert len(_builds(run)) == 1
    assert (tmp_path / "w0.db").read_bytes() == (tmp_path / "w1.db").read_bytes()
    assert _version(tmp_path / "w1.db") == [("rev1",)]


def test_the_run_directory_names_the_user_and_the_run_and_lies_outside_the_tree(tmp_path: Path) -> None:
    directory = alembic_template.run_directory("some-run")
    assert directory.name == f"balance-alembic-templates-{os.getuid()}-some-run"
    assert not directory.resolve().is_relative_to(BACKEND_DIR.parent.resolve())
    assert alembic_template.run_directory() == alembic_template.run_directory(alembic_template.run_id())
