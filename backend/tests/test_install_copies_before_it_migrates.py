"""#1930 — an installer update copies the database with SQLite itself, or stops before the migration.

`snapshot_db_before_reset` made its copy with the sqlite3 tool, which the installer does not
install; without it the live database was copied with `cp`, its -wal and -shm beside it, while the
service wrote, and a copy that failed was passed over: the run went on to the migration, and the
error box could still say "Safe". It now copies with `VACUUM INTO` through root's own python3 (the
venv's Python only when that cannot run), as the user who owns backend/, and a copy that fails
ends the run in step 3.

The first two run the REAL function, cut out of install.sh by its own fences, with only the tools
it needs on PATH and no sqlite3 among them. The third runs install.sh's real `main` through
installer_screen_harness.py with step 3 calling the real function, and reads the error box.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from app.services import backup_cipher
from tests import installer_screen_harness as h
from tests.test_install_remote_url import _block
from tests.test_installer_error_box_data import _box

BASH = shutil.which("bash") or "/bin/bash"
TOOLS = ("awk", "basename", "cat", "date", "find", "id", "mkdir", "mktemp", "realpath", "rm", "sed", "setsid", "sort", "tail")


def _stub(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!{BASH}\n{body}", encoding="utf-8")
    path.chmod(0o755)


def _run(
    tmp_path: Path,
    install_dir: Path,
    *,
    python: str | None,
    python3_fails: bool = False,
    owner: str = "balance",
    stamp: str | None = None,
) -> subprocess.CompletedProcess[str]:
    """The function over `install_dir`, then the copy the error box would name and a line that says
    the run went on to the migration.

    `python`: the interpreter the venv's python and root's python3 stand for, or None for two that
    fail, as a copy does on a full disk; then `cp` fails as well, so a fallback to it copies nothing.
    `python3_fails`: only root's python3 fails. Each records `<user>:<its name>` in interpreters.log,
    the user being the one `runuser -u` ran it as (root when it ran without). `owner`: who `stat`
    says owns backend/. `stamp`: what `date` prints, when the test must know the copy's name."""
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    for tool in TOOLS:
        found = shutil.which(tool)
        assert found, f"{tool} is not installed"
        if not (tool == "date" and stamp):
            (stubs / tool).symlink_to(found)
    if stamp:
        _stub(stubs / "date", f"echo {stamp}\n")
    _stub(stubs / "stat", f'[ "$1 $2" = "-c %U" ] || exit 2\necho {owner}\n')
    _stub(stubs / "runuser", '[ "$1" = -u ] && [ "$3" = -- ] || exit 2\nexport RUNAS="$2"\nshift 3\nexec "$@"\n')
    for name, interpreter in (("python3", stubs / "python3"), ("venv", install_dir / "backend" / ".venv" / "bin" / "python")):
        record = f'echo "${{RUNAS:-root}}:{name}" >> "{tmp_path / "interpreters.log"}"\n'
        if python is None or (name == "python3" and python3_fails):
            _stub(interpreter, record + "echo 'database or disk is full' >&2\nexit 1\n")
        else:
            _stub(interpreter, record + f'exec "{python}" "$@"\n')
    if python is None:
        _stub(stubs / "cp", "exit 1\n")
    else:
        (stubs / "cp").symlink_to(shutil.which("cp") or "/bin/cp")
    script = (
        'set -euo pipefail\nSUDO=""\n'
        + (_block("env_value() {", "}") if "\nenv_value() {\n" in h.INSTALL_SH.read_text(encoding="utf-8") else "")
        + _block("app_database() {", "}")
        + _block("owner_output_via_root() {", "}")
        + _block('PRE_UPGRADE_KEEP="${PRE_UPGRADE_KEEP:-5}"', "}")
        + f'snapshot_db_before_reset "{install_dir}"\n'
        + 'echo "SNAPSHOT_PATH=${SNAPSHOT_PATH:-}"\necho "REACHED-THE-MIGRATION"\n'
    )
    return subprocess.run([BASH, "-c", script], cwd=tmp_path, env={"PATH": str(stubs), "HOME": str(tmp_path)},
                          capture_output=True, text=True, timeout=60)


def _ledger(path: Path, state: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as con:
        con.execute("CREATE TABLE ledger (state TEXT)")
        con.execute("INSERT INTO ledger VALUES (?)", (state,))


def _state(path: Path) -> str:
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as con:
        return str(con.execute("SELECT state FROM ledger").fetchone()[0])


def _copies(install_dir: Path) -> dict[str, str]:
    """The copies this run made, by the name before their stamp, and what each holds."""
    dest = install_dir / "backend" / "data" / "backups" / "pre-upgrade"
    return {p.name.rsplit("_", 1)[0]: _state(p) for p in dest.glob("*.db")}


def _named(proc: subprocess.CompletedProcess[str]) -> str:
    """The copy the error box would name."""
    return next(line.split("=", 1)[1] for line in proc.stdout.splitlines() if line.startswith("SNAPSHOT_PATH="))


def test_an_update_without_sqlite3_and_with_a_failing_copy_does_not_migrate(tmp_path: Path) -> None:
    install_dir = tmp_path / "opt-balance"
    db = install_dir / "backend" / "data" / "balance.db"
    db.parent.mkdir(parents=True)
    with sqlite3.connect(db) as con:
        con.execute("CREATE TABLE ledger (state TEXT)")

    proc = _run(tmp_path, install_dir, python=None)

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "REACHED-THE-MIGRATION" not in proc.stdout
    assert "failed, so nothing was changed" in proc.stderr
    assert not list((install_dir / "backend" / "data" / "backups" / "pre-upgrade").glob("balance_*"))


def test_the_copy_of_a_live_database_holds_its_newest_write_and_needs_no_sidecars(tmp_path: Path) -> None:
    install_dir = tmp_path / "opt-balance"
    db = install_dir / "backend" / "data" / "balance.db"
    db.parent.mkdir(parents=True)
    # The service's connection stays open, so its last write is still only in the -wal.
    live = sqlite3.connect(db)
    try:
        live.execute("PRAGMA journal_mode=WAL")
        live.execute("PRAGMA wal_autocheckpoint=0")
        live.execute("CREATE TABLE ledger (state TEXT)")
        live.execute("INSERT INTO ledger VALUES ('the newest write')")
        live.commit()
        assert (db.parent / "balance.db-wal").stat().st_size > 0

        proc = _run(tmp_path, install_dir, python=sys.executable)
    finally:
        live.close()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "REACHED-THE-MIGRATION" in proc.stdout
    [copy] = (install_dir / "backend" / "data" / "backups" / "pre-upgrade").glob("balance_*")
    assert copy.suffix == ".db", "one self-contained file, no -wal or -shm beside it"
    with sqlite3.connect(f"file:{copy}?mode=ro", uri=True) as con:
        assert con.execute("SELECT state FROM ledger").fetchall() == [("the newest write",)]


# ── Which copies stop the update, and who makes them (#1930, the review) ──────────────────────
# Every database under backend/data is copied, but only the one the app reads (found as
# scripts/database_path.sh finds it) has to be: a copy of another that fails is a line in the log.
# Two databases of one name in two folders got one name for their copies, and VACUUM INTO writes
# over no file, so the second copy failed on every run. The app's database outside backend/data got
# no copy. The copy ran through the venv's interpreter first, a file the service user can rewrite.


def test_two_databases_of_one_name_in_two_folders_each_get_a_copy_of_their_own(tmp_path: Path) -> None:
    install_dir = tmp_path / "opt-balance"
    data = install_dir / "backend" / "data"
    for rel in ("balance.db", "a/balance.db", "b/balance.db"):
        _ledger(data / rel, rel)

    proc = _run(tmp_path, install_dir, python=sys.executable)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "REACHED-THE-MIGRATION" in proc.stdout
    assert _copies(install_dir) == {"balance": "balance.db", "a_balance": "a/balance.db", "b_balance": "b/balance.db"}
    assert _state(Path(_named(proc))) == "balance.db"


@pytest.mark.parametrize(("broken", "code"), [("old/archive.db", 0), ("ledger.db", 1)], ids=["a-neighbour", "the-app-s"])
def test_only_a_copy_of_the_database_the_app_reads_stops_the_update(tmp_path: Path, broken: str, code: int) -> None:
    install_dir = tmp_path / "opt-balance"
    data = install_dir / "backend" / "data"
    for rel in ("ledger.db", "old/archive.db"):
        if rel == broken:
            (data / rel).parent.mkdir(parents=True, exist_ok=True)
            (data / rel).write_bytes(b"not a database: no copy of it can be made\n")
        else:
            _ledger(data / rel, rel)
    (install_dir / "backend" / ".env").write_text("DATABASE_URL=sqlite+aiosqlite:///./data/ledger.db\n", encoding="utf-8")

    proc = _run(tmp_path, install_dir, python=sys.executable)

    assert proc.returncode == code, proc.stdout + proc.stderr
    assert ("REACHED-THE-MIGRATION" in proc.stdout) is (code == 0)
    if code == 0:
        assert f"no copy of {data / broken}" in proc.stderr, proc.stdout + proc.stderr
        assert _copies(install_dir) == {"ledger": "ledger.db"}
        assert _state(Path(_named(proc))) == "ledger.db"
    else:
        assert f"the copy of {data / broken} from before this update failed, so nothing was changed" in proc.stderr


def test_the_database_the_app_reads_outside_backend_data_gets_its_copy(tmp_path: Path) -> None:
    install_dir = tmp_path / "opt-balance"
    elsewhere = tmp_path / "srv" / "ledger.db"
    _ledger(elsewhere, "the ledger the app reads")
    _ledger(install_dir / "backend" / "data" / "balance.db", "a database left behind")
    (install_dir / "backend" / ".env").write_text(f'DATABASE_URL="sqlite+aiosqlite:///{elsewhere}"  # moved\n', encoding="utf-8")

    proc = _run(tmp_path, install_dir, python=sys.executable)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert sorted(_copies(install_dir).values()) == ["a database left behind", "the ledger the app reads"]
    assert _state(Path(_named(proc))) == "the ledger the app reads"


def _ran(tmp_path: Path) -> list[str]:
    return (tmp_path / "interpreters.log").read_text(encoding="utf-8").split()


@pytest.mark.parametrize(
    ("python3_fails", "ran"),
    [(False, ["balance:python3"]), (True, ["balance:python3", "balance:venv"])],
    ids=["root-s", "fallback"],
)
def test_root_s_own_python3_makes_the_copy_and_the_venv_s_only_when_it_cannot(
    tmp_path: Path, python3_fails: bool, ran: list[str]
) -> None:
    install_dir = tmp_path / "opt-balance"
    _ledger(install_dir / "backend" / "data" / "balance.db", "the ledger")

    proc = _run(tmp_path, install_dir, python=sys.executable, python3_fails=python3_fails)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _ran(tmp_path) == ran
    assert _copies(install_dir) == {"balance": "the ledger"}


# ── Who reads and writes for the copy (#1930, the second review) ────────────────────────────────
# The service user owns backend/: its .env names the database, it can drop a file into data/ or a
# link where a copy goes, and it can rewrite the venv. Root made every copy, so a junk neighbour that
# root's python3 could not copy made root run the venv's interpreter; a link at a copy's name had
# root's VACUUM INTO write through it; and a DATABASE_URL aimed at any file root can read put a copy
# of it in a folder that user is handed. The copies now run as the owner of backend/, the venv's
# interpreter never as root, and a name already taken, a link included, is never written through.


def test_every_copy_runs_as_the_owner_of_backend_and_a_junk_neighbour_only_warns(tmp_path: Path) -> None:
    install_dir = tmp_path / "opt-balance"
    data = install_dir / "backend" / "data"
    elsewhere = tmp_path / "elsewhere" / "ledger.db"
    _ledger(elsewhere, "the ledger the app reads")
    (install_dir / "backend" / ".env").parent.mkdir(parents=True)
    (install_dir / "backend" / ".env").write_text(f"DATABASE_URL=sqlite:///{elsewhere}\n", encoding="utf-8")
    data.mkdir()
    (data / "junk.db").write_bytes(b"anything the service user drops into its own tree\n")

    proc = _run(tmp_path, install_dir, python=sys.executable)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert f"no copy of {data / 'junk.db'}" in proc.stderr
    assert {run.split(":")[0] for run in _ran(tmp_path)} == {"balance"}, _ran(tmp_path)
    assert list(_copies(install_dir).values()) == ["the ledger the app reads"]


def test_root_never_runs_the_venv_s_interpreter(tmp_path: Path) -> None:
    # A tree root owns (an install the hardening step has not handed over yet): root's python3 or
    # no copy, and no copy of the app's database stops the run.
    install_dir = tmp_path / "opt-balance"
    _ledger(install_dir / "backend" / "data" / "balance.db", "the ledger")

    proc = _run(tmp_path, install_dir, python=sys.executable, python3_fails=True, owner="root")

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert _ran(tmp_path) == ["root:python3"]
    assert "REACHED-THE-MIGRATION" not in proc.stdout


@pytest.mark.parametrize("owner", ["root", "balance"])
def test_a_link_at_the_copy_s_name_is_never_written_through(tmp_path: Path, owner: str) -> None:
    install_dir = tmp_path / "opt-balance"
    _ledger(install_dir / "backend" / "data" / "balance.db", "the ledger")
    dest = install_dir / "backend" / "data" / "backups" / "pre-upgrade"
    dest.mkdir(parents=True)
    planted = tmp_path / "outside" / "planted"
    planted.parent.mkdir()
    (dest / "balance_20261004T120000Z.db").symlink_to(planted)

    proc = _run(tmp_path, install_dir, python=sys.executable, owner=owner, stamp="20261004T120000Z")

    assert not planted.exists(), "the copy went through the link"
    assert (dest / "balance_20261004T120000Z.db").is_symlink(), "a name already there is never removed"
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "failed, so nothing was changed" in proc.stderr


@pytest.mark.parametrize(("migration_exit", "record_stays"), [(0, False), (1, True)], ids=["migrated", "migration-failed"])
def test_an_installer_migration_forgets_the_copy_a_failed_in_app_update_named(
    tmp_path: Path, migration_exit: int, record_stays: bool
) -> None:
    # The record apply_update.sh leaves after a failure names the copy its restore command puts back.
    # Once the installer has migrated the database to its own code's head, that copy is no longer the
    # way back, and a later failed update must name its own (#1930, the review). The update card
    # offers the same command while the status says failed, so that failure goes with the record.
    backend = tmp_path / "opt-balance" / "backend"
    record = backend / "data" / "backups" / "pre-update" / "last-failed-update"
    record.parent.mkdir(parents=True)
    record.write_text(f"{record.parent / 'balance_20261001T000000Z_rev_a.db'}\nrev_b\n", encoding="utf-8")
    status = backend / "data" / "update_status.json"
    status.write_text('{"stage":"rolled-back","status":"failed","detail":"… restore_pre_update_snapshot.sh …"}\n', encoding="utf-8")
    stubs = tmp_path / "stubs"
    _stub(stubs / "uv", f'[ "$2" = alembic ] && exit {migration_exit}\nexit 0\n')
    (stubs / "rm").symlink_to(shutil.which("rm") or "/bin/rm")
    script = (
        f'set -euo pipefail\nSUDO=""\nlog_step() {{ :; }}\nBACKEND_DIR="{backend}"\n'
        + _block("backend_run() {", "}")
        + _block("backend_build() {", "}")
        + _block('log_step "Apply backend migrations and initialize database"',
                 "backend_run uv run python -m scripts.init_db")
    )

    proc = subprocess.run([BASH, "-c", script], cwd=tmp_path, env={"PATH": str(stubs), "HOME": str(tmp_path)},
                          capture_output=True, text=True, timeout=60)

    assert proc.returncode == migration_exit, proc.stdout + proc.stderr
    assert record.exists() is record_stays
    assert status.exists() is record_stays, "a missing status reads as idle (test_update_status_endpoint.py)"


@pytest.fixture
def tmp() -> Iterator[Path]:
    """A short directory, so the log's path is as long as the real one (/var/log/balance/…)."""
    with tempfile.TemporaryDirectory(prefix="b", dir="/tmp") as d:
        yield Path(d)


def test_an_update_whose_copy_fails_stops_in_step_3_and_never_calls_the_data_safe(tmp: Path) -> None:
    # A database no copy can be made of stands for any copy that fails.
    db = tmp / h.INSTALL / "backend" / "data" / "balance.db"
    db.parent.mkdir(parents=True)
    db.write_bytes(b"not a database: no copy of it can be made\n")
    steps = h.STEPS_UPDATE + (
        '\nstep_download() { snapshot_db_before_reset "$INSTALL_DIR"; INSTALLED_VERSION=0.3.1; }\n'
        'step_database() { echo "REACHED-THE-MIGRATION"; MIGRATED=1; }\n'
    )

    run = h.run(tmp, steps, tty=True, rows=60, update=True)

    assert run.code == 1, run.out
    assert run.screen is not None
    box = _box(run.screen)
    assert "Step 3 stopped" in box, box
    assert "Your data Untouched." in box, box
    assert "Safe" not in box, box
    [log] = run.logs
    assert "REACHED-THE-MIGRATION" not in log.read_text(encoding="utf-8")


# ── The copy is encrypted once the new code is in place (#2081, acceptance 2) ─────────────────
# Step 3's copy is made by the tree as it was, before the reset, and that tree may predate the
# encrypted copies. The step after the key's heal encrypts it, and every other copy still in plain
# SQLite, under the key the heal settled: the backend's own script, `uv run` as in the steps beside it.

SEAL_FIRST = "# THE DATABASE'S COPIES ARE ENCRYPTED (#2081)."
SEAL_LAST = '  || echo "⚠  Encrypting the plain database copies failed; the backend tries again when it starts." >&2'


def test_the_installer_s_copy_is_encrypted_once_the_new_code_is_in_place(tmp_path: Path) -> None:
    install_dir = tmp_path / "opt-balance"
    db = install_dir / "backend" / "data" / "balance.db"
    _ledger(db, "before the update")
    assert _run(tmp_path, install_dir, python=sys.executable).returncode == 0
    [copy] = (install_dir / "backend" / "data" / "backups" / "pre-upgrade").glob("balance_*")
    seal_bin = tmp_path / "seal-bin"
    _stub(seal_bin / "uv", f'[ "$1 $2" = "run python" ] || exit 2\nshift 2\nexec "{sys.executable}" "$@"\n')
    script = (
        f'set -euo pipefail\nBACKEND_DIR="{install_dir / "backend"}"\n'
        + _block("log_step() {", "}")
        + _block("backend_run() {", "}")
        + _block("backend_build() {", "}")
        + _block(SEAL_FIRST, SEAL_LAST)
    )
    # The installed tree's data folder: the suite's is the checkout's, whose copies the seal would encrypt.
    env = {
        **os.environ,
        "PATH": f"{seal_bin}:{os.environ['PATH']}",
        "DATABASE_URL": f"sqlite:///{db}",
        "BALANCE_DATA_DIR": str(db.parent),
    }
    reach = subprocess.run(
        [sys.executable, "-c", "from app.services.backup_cipher import backup_folders\n"
         "from scripts.backup_copy import installation_database\n"
         "print(*backup_folders(installation_database().parent), sep='\\n')"],
        cwd=install_dir / "backend", env=env, capture_output=True, text=True, timeout=60, check=True,
    )
    assert [Path(line) for line in reach.stdout.splitlines()] == [db.parent / "backups"]

    proc = subprocess.run([BASH, "-c", script], env=env, capture_output=True, text=True, timeout=60)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "Encrypted 1 database copies" in proc.stdout
    assert not copy.read_bytes().startswith(b"SQLite format 3")
    with backup_cipher.opened(copy, secret_key=os.environ["SECRET_KEY"]) as plain:
        with sqlite3.connect(plain) as con:
            assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert _state(plain) == "before the update"
