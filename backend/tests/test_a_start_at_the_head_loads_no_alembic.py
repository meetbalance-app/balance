"""A start on a database already at the head runs no Alembic, and every other start migrates (#2291).

The backend ran `alembic upgrade head` in its own process at every start. Through the unit and the
cloud image `scripts.init_db` has already done so in a process of its own, so the run changed
nothing and left Alembic, its script directory and every migration module loaded, about 10.6 MiB
for the life of the process. The start now reads the head from the migration files' text and the
database's revision and newest contraction, and skips the run only when they all agree:

* a database at the head, holding the newest contraction `alembic/env.py` writes, loads no Alembic;
* a new database, one a revision behind, and one whose contraction record is missing are migrated
  as before (the last because `env.py` writes the record at the end of every run, #1953);
* the head read from the files is Alembic's own, and anything the reading cannot be sure of (two
  heads, a value that is not a literal, a dependency, a parent no file defines, version files
  elsewhere, in subfolders or as bytecode) answers "not at the head", so the start migrates.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory

from app.core.migration_head import script_head
from app.models.app_setting import NEWEST_CONTRACTION_KEY
from tests.alembic_template import database_at

BACKEND = Path(__file__).resolve().parents[1]
VERSIONS = BACKEND / "alembic" / "versions"


def _alembic(db: Path, *args: str) -> None:
    done = subprocess.run(  # noqa: S603 — subprocess: list-form, no shell, this interpreter
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND, env={**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db}"},
        capture_output=True, text=True, check=False,
    )
    assert done.returncode == 0, done.stderr or done.stdout


def _start(db: Path) -> dict[str, object]:
    """The start's migration step in a process of its own: whether it loaded Alembic, and what the
    database holds after it."""
    probe = f"""
import asyncio, json, sqlite3, sys
import app.main
asyncio.run(app.main._migrate_at_start())
with sqlite3.connect({str(db)!r}) as conn:
    stamped = [r[0] for r in conn.execute("SELECT version_num FROM alembic_version")]
    row = conn.execute("SELECT value FROM app_settings WHERE key = ?", ({NEWEST_CONTRACTION_KEY!r},)).fetchone()
print(json.dumps({{"alembic_loaded": "alembic" in sys.modules, "stamped": stamped,
                  "contraction": row[0] if row else None}}))
"""
    done = subprocess.run(  # noqa: S603 — subprocess: list-form, no shell, this interpreter
        [sys.executable, "-c", probe],
        cwd=BACKEND, env={**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db}"},
        capture_output=True, text=True, timeout=300, check=True,
    )
    result: dict[str, object] = json.loads(done.stdout.strip().splitlines()[-1])
    return result


def _alembics_head() -> tuple[str, str | None]:
    """The head and the newest contraction on its chain, as Alembic and `env.py` read them."""
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    head = script.get_current_head()
    assert head is not None
    newest = next(
        (sc.revision for sc in script.iterate_revisions(head, "base")
         if getattr(sc.module, "upgrade_floor", None) is not None),
        None,
    )
    return head, newest


@pytest.fixture(scope="module")
def at_head(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The run's template at the head (`tests/alembic_template.py`), built by `_alembic`'s upgrade."""
    return database_at(tmp_path_factory.mktemp("migrated") / "at-head.db", "head")


@pytest.fixture
def migrated(at_head: Path, tmp_path: Path) -> Path:
    target = tmp_path / "balance.db"
    shutil.copy(at_head, target)
    return target


# ── The start ─────────────────────────────────────────────────────────────────────────────────


def test_a_start_on_a_database_at_the_head_loads_no_alembic(migrated: Path) -> None:
    head, newest = _alembics_head()
    after = _start(migrated)
    assert after == {"alembic_loaded": False, "stamped": [head], "contraction": newest}


def test_a_start_on_a_new_database_migrates_it(tmp_path: Path) -> None:
    head, newest = _alembics_head()
    after = _start(tmp_path / "new.db")
    assert after["stamped"] == [head]
    assert after["contraction"] == newest


def test_a_start_one_revision_behind_migrates_it(migrated: Path) -> None:
    head, _ = _alembics_head()
    _alembic(migrated, "downgrade", "-1")
    with sqlite3.connect(migrated) as conn:
        assert [r[0] for r in conn.execute("SELECT version_num FROM alembic_version")] != [head]
    after = _start(migrated)
    assert after["alembic_loaded"] is True
    assert after["stamped"] == [head]


def test_a_start_at_the_head_without_its_contraction_record_writes_it(migrated: Path) -> None:
    head, newest = _alembics_head()
    assert newest is not None, "this tree has a contraction (0e946cf7605d)"
    with sqlite3.connect(migrated) as conn:
        conn.execute("DELETE FROM app_settings WHERE key = ?", (NEWEST_CONTRACTION_KEY,))
    after = _start(migrated)
    assert after == {"alembic_loaded": True, "stamped": [head], "contraction": newest}


# ── The head read from the files ──────────────────────────────────────────────────────────────


def test_the_head_read_from_the_files_is_alembics() -> None:
    read = script_head(BACKEND)
    assert read is not None
    assert (read.revision, read.newest_contraction) == _alembics_head()


def _tree(tmp_path: Path, files: dict[str, str], ini: str = "[alembic]\nscript_location = alembic\n") -> Path:
    versions = tmp_path / "alembic" / "versions"
    versions.mkdir(parents=True)
    (tmp_path / "alembic.ini").write_text(ini, encoding="utf-8")
    for name, body in files.items():
        (versions / name).write_text(body, encoding="utf-8")
    return tmp_path


def _rev(revision: str, down: str, extra: str = "") -> str:
    return f'revision: str = "{revision}"\ndown_revision: str | None = {down}\n{extra}'


def test_a_chain_reads_its_head_and_newest_contraction(tmp_path: Path) -> None:
    tree = _tree(tmp_path, {
        "a.py": _rev("a", "None"),
        "b.py": _rev("b", '"a"', 'upgrade_floor = "a"\n'),
        "c.py": _rev("c", '"b"', "branch_labels = None\ndepends_on = None\n"),
        "__init__.py": "",
    })
    read = script_head(tree)
    assert read is not None
    assert (read.revision, read.newest_contraction) == ("c", "b")


@pytest.mark.parametrize(
    ("files", "ini"),
    [
        pytest.param({"a.py": _rev("a", "None"), "b.py": _rev("b", '"a"'), "c.py": _rev("c", '"a"')},
                     None, id="two heads"),
        pytest.param({"a.py": _rev("a", "None"), "b.py": 'REV = "b"\nrevision = REV\ndown_revision = "a"\n'},
                     None, id="a revision that is no literal"),
        pytest.param({"a.py": _rev("a", "None"), "b.py": 'down_revision = "a"\n'},
                     None, id="a file without a revision"),
        pytest.param({"a.py": _rev("a", "None"), "b.py": _rev("b", '"a"', 'depends_on = "a"\n')},
                     None, id="a dependency"),
        pytest.param({"a.py": _rev("a", "None"), "b.py": _rev("b", '"x"')},
                     None, id="a parent no file defines"),
        pytest.param({"a.py": _rev("a", "None"), "b.py": "revision = (\n"},
                     None, id="a file that does not parse"),
        pytest.param({"a.py": _rev("a", "None")},
                     "[alembic]\nscript_location = alembic\nversion_locations = elsewhere\n",
                     id="another version location"),
        pytest.param({"a.py": _rev("a", "None")},
                     "[alembic]\nscript_location = alembic\nrecursive_version_locations = true\n",
                     id="version subfolders"),
        pytest.param({"a.py": _rev("a", "None")},
                     "[alembic]\nscript_location = alembic\nsourceless = true\n",
                     id="bytecode-only versions"),
        pytest.param({"a.py": _rev("a", "None"), "b.py": _rev("b", '"a"'), "c.py": _rev("c", '"a"'),
                      "d.py": _rev("d", '("b", "c")')},
                     None, id="a merge before any contraction"),
    ],
)
def test_what_the_reading_cannot_be_sure_of_answers_not_at_the_head(
    tmp_path: Path, files: dict[str, str], ini: str | None
) -> None:
    tree = _tree(tmp_path, files) if ini is None else _tree(tmp_path, files, ini)
    assert script_head(tree) is None
