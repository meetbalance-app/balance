"""#1930 — the copy apply_update.sh takes before an update is the one its failure message names.

A failed update rolls the code back and leaves the database where the migration put it. Its message
named the restore helper without an argument, and that restored the NEWEST copy: after a second
failed update, a copy of the database the first one had already migrated. Five were kept, so after
five retries the copy from before the migration was gone. The copy was also only ever taken of
backend/data/balance.db, so a database elsewhere was migrated with no copy at all.

These tests run the REAL blocks of apply_update.sh — the snapshot block, `recover_to_previous`,
`write_status`, the healthy end of the smoke check — cut out by their own fences, in a sandbox tree
with stubs for `uv`, `git`, `id`, `systemctl` and `runuser`, the steps that rebuild or restart replaced
by no-ops, and the real `restore_pre_update_snapshot.sh` and `database_path.sh` copied in. The
migration is a few lines of SQL that move the revision and the ledger.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from app.api.v1.endpoints import system as system_endpoint
from app.services import backup_cipher

REPO_ROOT = Path(__file__).resolve().parents[2]
APPLY_UPDATE = REPO_ROOT / "scripts" / "apply_update.sh"
RESTORE_SCRIPT = REPO_ROOT / "scripts" / "restore_pre_update_snapshot.sh"
HELPER = REPO_ROOT / "scripts" / "database_path.sh"

# Every stub answers through PATH; systemctl and the restarts never reach the host's own.
_STUBS = {
    "uv": f'if [ "$1" = run ] && [ "$2" = python ]; then shift 2; exec "{sys.executable}" "$@"; fi\nexit 0\n',
    "git": 'if [ "$1" = rev-parse ]; then echo moved-on; fi\nexit 0\n',
    "id": "echo 0\n",
    "systemctl": 'echo "$*" >> "$(dirname "$0")/systemctl.log"\n',
    # The restore's `as_owner` (#2081): the call is written down, and the command after `-u <user> --`
    # runs as the restore wrote it, `env -i` and all, as the user this suite runs as.
    "runuser": 'echo "$*" >> "$(dirname "$0")/runuser.log"\n[ "$1" = -u ] && [ "$3" = -- ] || exit 64\nshift 3\nexec "$@"\n',
}
_MIGRATE = (
    "import sqlite3, sys\n"
    "con = sqlite3.connect(sys.argv[1])\n"
    "con.execute('UPDATE alembic_version SET version_num = ?', (sys.argv[2],))\n"
    "con.execute('UPDATE ledger SET state = ?', (sys.argv[3],))\n"
    "if len(sys.argv) > 4:\n"
    "    con.execute(sys.argv[4])\n"
    "con.commit()\n"
)


def _block(start_marker: str, end_line: str) -> str:
    """The lines of apply_update.sh from the line holding `start_marker` to the next line equal to `end_line`."""
    lines = APPLY_UPDATE.read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if start_marker in line)
    end = next(i for i in range(start + 1, len(lines)) if lines[i] == end_line)
    return "\n".join(lines[start : end + 1]) + "\n"


def _ledger(path: Path, revision: str, state: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as con:
        con.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        con.execute("INSERT INTO alembic_version VALUES (?)", (revision,))
        con.execute("CREATE TABLE ledger (state TEXT)")
        con.execute("INSERT INTO ledger VALUES (?)", (state,))


def _read(path: Path) -> tuple[str, str]:
    """The revision and the ledger's state; a copy (encrypted since #2081) opened with the suite's key."""
    with backup_cipher.opened(path, secret_key=os.environ["SECRET_KEY"]) as plain, sqlite3.connect(plain) as con:
        return (
            con.execute("SELECT version_num FROM alembic_version").fetchone()[0],
            con.execute("SELECT state FROM ledger").fetchone()[0],
        )


def _tree(tmp_path: Path) -> Path:
    tree = tmp_path / "install"
    (tree / "backend" / "data").mkdir(parents=True)
    # The restore runs the backend's script as the owner of the data unless that is root (#2081), as
    # it does on a box, where the service user owns it. The data has an owner of its own (nobody)
    # where the suite runs as root, so that branch is the one tested here, as it is on a CI runner.
    if os.geteuid() == 0:
        os.chown(tree / "backend" / "data", 65534, 65534)
    scripts = tree / "scripts"
    scripts.mkdir()
    shutil.copy(HELPER, scripts / "database_path.sh")
    shutil.copy(RESTORE_SCRIPT, scripts / "restore_pre_update_snapshot.sh")
    (scripts / "smoke_check.sh").write_text("exit 0\n", encoding="utf-8")
    # The restore opens the copy with the backend's own script, through the venv (#2081), with an
    # empty environment: the script reads SECRET_KEY from the `.env` beside the app it imports
    # (`BASE_DIR`, where `config.py` lies). So the tree has an app of its own, its files linked and
    # `config.py` copied, and the suite's key in its `backend/.env`, as a box has.
    (tree / "backend" / ".venv").symlink_to(REPO_ROOT / "backend" / ".venv")
    app = tree / "backend" / "app"
    shutil.copytree(
        REPO_ROOT / "backend" / "app", app, ignore=shutil.ignore_patterns("__pycache__"), copy_function=os.symlink
    )
    (app / "core" / "config.py").unlink()
    shutil.copy(REPO_ROOT / "backend" / "app" / "core" / "config.py", app / "core" / "config.py")
    (tree / "backend" / ".env").write_text(f"SECRET_KEY={os.environ['SECRET_KEY']}\n", encoding="utf-8")
    stubs = tmp_path / "bin"
    stubs.mkdir()
    for name, body in _STUBS.items():
        (stubs / name).write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8")
        (stubs / name).chmod(0o755)
    return tree


def _env(tree: Path) -> dict[str, str]:
    # The suite's own DATABASE_URL is not the tree's: the update reads backend/.env, as it does on a box.
    env = {k: v for k, v in os.environ.items() if k not in ("DATABASE_URL", "BALANCE_DATA_DIR")}
    return {**env, "PATH": f"{tree.parent / 'bin'}{os.pathsep}{os.environ['PATH']}"}


def _prelude(tree: Path, stamp: str) -> str:
    return (
        "set -Eeuo pipefail\n"
        f'REPO_ROOT="{tree}"\n'
        'cd "$REPO_ROOT"\n'
        'PREV_COMMIT="before"\n'
        f'STAMP="{stamp}"\n'
        'UPDATE_STATUS_FILE="$REPO_ROOT/backend/data/update_status.json"\n'
        'CURRENT_STAGE="starting"\n'
        "FRONTEND_BUILT_FORWARD=0\n"
        'PREBUILT_FRONTEND=""\n'
        'PREBUILT_ROLLBACK_DIR="$REPO_ROOT/frontend/.next/standalone.before-update"\n'
        'LANDING_ROLLBACK_DIR="$REPO_ROOT/landing/dist.before-update"\n'
        + _block("json_escape() {", "}")
        + _block("write_status() {", "}")
        + _block("step_done() {", "}")
        + _block("update_step() {", "}")
    )


def _snapshot(tree: Path, stamp: str) -> subprocess.CompletedProcess[str]:
    """The snapshot block alone, and a line that says the run went on to the pull."""
    script = _prelude(tree, stamp) + _block("# Consistent pre-update database snapshot", "fi") + 'echo "REACHED-THE-PULL"\n'
    return subprocess.run(["bash", "-c", script], cwd=tree, env=_env(tree), capture_output=True, text=True, timeout=60)


def _failed_update(
    tree: Path, stamp: str, db: Path, revision: str, state: str, ddl: str = ""
) -> subprocess.CompletedProcess[str]:
    """The snapshot, a migration that moves the database (`ddl`: a schema change it makes as well),
    then a failure the rollback answers."""
    script = (
        _prelude(tree, stamp)
        + "restore_units() { :; }\nrestart_services() { :; }\nensure_playwright_browser() { :; }\n"
        + _block("recover_to_previous() {", "}")
        + _block("# Consistent pre-update database snapshot", "fi")
        + f"\"{sys.executable}\" -c \"$MIGRATE\" \"{db}\" \"{revision}\" \"{state}\""
        + (f' "{ddl}"' if ddl else "")
        + '\nCURRENT_STAGE="migrate"\nrecover_to_previous "failed during migrate (line 1, exit 1)"\n'
    )
    env = {**_env(tree), "MIGRATE": _MIGRATE}
    return subprocess.run(["bash", "-c", script], cwd=tree, env=env, capture_output=True, text=True, timeout=60)


def _restore(tree: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(tree / "scripts" / "restore_pre_update_snapshot.sh"), *args, "--yes"],
        env=_env(tree), capture_output=True, text=True, timeout=60,
    )


def _named_command(out: str) -> list[str]:
    """What the failure message tells the operator to run, as arguments to the restore helper."""
    found = re.search(r"^\[update\]\s+sudo bash \S+/scripts/restore_pre_update_snapshot\.sh( \S+)?$", out, re.M)
    assert found, out
    return [found.group(1).strip()] if found.group(1) else []


def _copies(tree: Path) -> list[str]:
    return sorted(p.name for p in (tree / "backend" / "data" / "backups" / "pre-update").glob("balance_*.db"))


def _use(db: Path, state: str) -> None:
    """Days or weeks of use under the code the rollback left: the ledger moves, the schema does not."""
    with sqlite3.connect(db) as con:
        con.execute("UPDATE ledger SET state = ?", (state,))


def _record(tree: Path) -> Path:
    return tree / "backend" / "data" / "backups" / "pre-update" / "last-failed-update"


def test_after_two_failed_updates_the_named_command_restores_the_database_from_before_the_first(tmp_path: Path) -> None:
    tree = _tree(tmp_path)
    db = tree / "backend" / "data" / "balance.db"
    _ledger(db, "rev_a", "before the first update")

    first = _failed_update(tree, "20261001T000000Z", db, "rev_b", "migrated by the first")
    assert first.returncode == 0, first.stdout + first.stderr
    second = _failed_update(tree, "20261002T000000Z", db, "rev_b", "written between the two")
    assert second.returncode == 0, second.stdout + second.stderr

    restored = _restore(tree, *_named_command(second.stdout))

    assert restored.returncode == 0, restored.stdout + restored.stderr
    assert _read(db) == ("rev_a", "before the first update")


def test_without_an_argument_the_helper_restores_the_copy_the_failed_updates_named(tmp_path: Path) -> None:
    tree = _tree(tmp_path)
    db = tree / "backend" / "data" / "balance.db"
    _ledger(db, "rev_a", "before the first update")
    for stamp, state in (("20261001T000000Z", "migrated by the first"), ("20261002T000000Z", "written between")):
        assert _failed_update(tree, stamp, db, "rev_b", state).returncode == 0

    restored = _restore(tree)

    assert restored.returncode == 0, restored.stdout + restored.stderr
    assert _read(db) == ("rev_a", "before the first update")


def test_the_restore_opens_the_copy_as_the_owner_of_the_data_with_an_empty_environment(tmp_path: Path) -> None:
    # #2081: root never runs a file the service user can rewrite, and hands it nothing of its own
    # environment; the backend's script finds the key in backend/.env, as on a box.
    tree = _tree(tmp_path)
    db = tree / "backend" / "data" / "balance.db"
    _ledger(db, "rev_a", "before")
    assert _failed_update(tree, "20261001T000000Z", db, "rev_b", "after").returncode == 0

    restored = _restore(tree)

    assert restored.returncode == 0, restored.stdout + restored.stderr
    assert _read(db) == ("rev_a", "before")
    owner = subprocess.run(
        ["stat", "-c", "%U", str(tree / "backend" / "data")], capture_output=True, text=True, check=True
    ).stdout.strip()
    assert owner not in ("", "root")
    calls = (tmp_path / "bin" / "runuser.log").read_text(encoding="utf-8").splitlines()
    as_owner = f"-u {owner} -- env -i PATH=/usr/bin:/bin LANG=C.UTF-8 "
    assert calls and all(call.startswith(as_owner) for call in calls), calls
    for command in ("decrypt", "encrypt"):
        assert any(call.startswith(f"{as_owner}.venv/bin/python -m scripts.backup_copy {command} ") for call in calls), calls


# THE RECORD NEVER OUTLIVES THE STATE IT DESCRIBES (#1930, the review). It named the copy from before
# the first failed update until an update succeeded, whatever happened to the database in between,
# so a later failure named a copy weeks old and the command it printed dropped those weeks.


def test_after_a_restore_and_weeks_of_use_a_failed_update_names_its_own_copy(tmp_path: Path) -> None:
    tree = _tree(tmp_path)
    db = tree / "backend" / "data" / "balance.db"
    _ledger(db, "rev_a", "day 1")
    first = _failed_update(tree, "20261001T000000Z", db, "rev_b", "migrated by the first")
    assert _restore(tree, *_named_command(first.stdout)).returncode == 0
    assert _read(db) == ("rev_a", "day 1")
    assert not _record(tree).exists(), "the restore put the copy back; nothing is left to name"
    _use(db, "three weeks of new data")

    second = _failed_update(tree, "20261022T000000Z", db, "rev_b", "migrated by the second")

    assert second.returncode == 0, second.stdout + second.stderr
    assert _restore(tree, *_named_command(second.stdout)).returncode == 0
    assert _read(db) == ("rev_a", "three weeks of new data")


def test_a_failure_that_left_the_database_alone_is_not_named_by_the_next_one(tmp_path: Path) -> None:
    tree = _tree(tmp_path)
    db = tree / "backend" / "data" / "balance.db"
    _ledger(db, "rev_a", "day 1")
    assert _failed_update(tree, "20261001T000000Z", db, "rev_a", "day 1").returncode == 0
    _use(db, "day 8")

    second = _failed_update(tree, "20261008T000000Z", db, "rev_b", "migrated by the second")

    assert second.returncode == 0, second.stdout + second.stderr
    assert _named_command(second.stdout) == [str(tree / "backend/data/backups/pre-update/balance_20261008T000000Z_rev_a.db")]
    assert _restore(tree).returncode == 0
    assert _read(db) == ("rev_a", "day 8")


def test_a_database_moved_since_the_failure_gets_this_run_s_copy(tmp_path: Path) -> None:
    tree = _tree(tmp_path)
    db = tree / "backend" / "data" / "balance.db"
    _ledger(db, "rev_a", "day 1")
    assert _failed_update(tree, "20261001T000000Z", db, "rev_b", "migrated by the first").returncode == 0
    # Moved on by a hand that did not clear the record, as an installer from before #1930 would.
    with sqlite3.connect(db) as con:
        con.execute("UPDATE alembic_version SET version_num = 'rev_c'")
        con.execute("UPDATE ledger SET state = 'a week on rev_c'")

    second = _failed_update(tree, "20261008T000000Z", db, "rev_d", "migrated by the second")

    assert second.returncode == 0, second.stdout + second.stderr
    assert _restore(tree, *_named_command(second.stdout)).returncode == 0
    assert _read(db) == ("rev_c", "a week on rev_c")


def test_a_migration_that_failed_halfway_keeps_the_copy_from_before_it(tmp_path: Path) -> None:
    # SQLite's DDL is not transactional to Alembic: a migration that fails halfway can leave a table
    # behind and the revision where it was. The copy from before it is still the way back.
    tree = _tree(tmp_path)
    db = tree / "backend" / "data" / "balance.db"
    _ledger(db, "rev_a", "before the first update")
    first = _failed_update(tree, "20261001T000000Z", db, "rev_a", "half migrated", "CREATE TABLE half (x)")
    assert first.returncode == 0, first.stdout + first.stderr

    second = _failed_update(tree, "20261002T000000Z", db, "rev_a", "half migrated, twice")

    assert second.returncode == 0, second.stdout + second.stderr
    assert _restore(tree, *_named_command(second.stdout)).returncode == 0
    assert _read(db) == ("rev_a", "before the first update")


def test_the_status_the_app_reports_names_the_copy(tmp_path: Path) -> None:
    tree = _tree(tmp_path)
    db = tree / "backend" / "data" / "balance.db"
    _ledger(db, "rev_a", "before")

    proc = _failed_update(tree, "20261001T000000Z", db, "rev_b", "after")

    status = json.loads((tree / "backend" / "data" / "update_status.json").read_text(encoding="utf-8"))
    [copy] = _copies(tree)
    assert status["status"] == "failed", proc.stdout + proc.stderr
    assert f"restore_pre_update_snapshot.sh {tree}/backend/data/backups/pre-update/{copy}" in status["detail"]


def test_after_a_restore_the_update_card_no_longer_offers_the_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The card says "The last update failed." with the command for as long as the status the app
    # reports says failed. Once the copy is back, running that command again drops the use since,
    # so the restore takes the failure out of that status (#1930, the review).
    tree = _tree(tmp_path)
    db = tree / "backend" / "data" / "balance.db"
    _ledger(db, "rev_a", "before")
    assert _failed_update(tree, "20261001T000000Z", db, "rev_b", "after").returncode == 0
    monkeypatch.setattr(system_endpoint, "_UPDATE_STATUS_FILE", tree / "backend" / "data" / "update_status.json")
    assert asyncio.run(system_endpoint.get_update_status()).status == "failed"

    restored = _restore(tree)

    assert restored.returncode == 0, restored.stdout + restored.stderr
    assert asyncio.run(system_endpoint.get_update_status()).status == "idle"


def test_the_copy_carries_the_database_revision(tmp_path: Path) -> None:
    tree = _tree(tmp_path)
    _ledger(tree / "backend" / "data" / "balance.db", "k1f2a3b4c5d6", "before")

    proc = _snapshot(tree, "20261001T000000Z")

    assert proc.returncode == 0, proc.stderr
    assert _copies(tree) == ["balance_20261001T000000Z_k1f2a3b4c5d6.db"]


def test_the_copy_before_an_update_is_encrypted_and_opens_whole_under_the_server_key(tmp_path: Path) -> None:
    """#2081, acceptance 2: the copy is no SQLite file, the server's key gives back one that passes the
    integrity check, and the plaintext step `VACUUM INTO` writes is gone once the copy is there."""
    tree = _tree(tmp_path)
    _ledger(tree / "backend" / "data" / "balance.db", "rev_a", "before")

    proc = _snapshot(tree, "20261001T000000Z")

    assert proc.returncode == 0, proc.stderr
    folder = tree / "backend" / "data" / "backups" / "pre-update"
    [copy] = folder.iterdir()
    assert not copy.read_bytes().startswith(b"SQLite format 3")
    assert copy.stat().st_mode & 0o777 == 0o600
    with backup_cipher.opened(copy, secret_key=os.environ["SECRET_KEY"]) as plain, sqlite3.connect(plain) as con:
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert _read(copy) == ("rev_a", "before")


def test_a_database_elsewhere_gets_its_copy_before_the_migration(tmp_path: Path) -> None:
    tree = _tree(tmp_path)
    elsewhere = tmp_path / "elsewhere" / "ledger.db"
    _ledger(elsewhere, "rev_a", "the ledger the app reads")
    (tree / "backend" / ".env").write_text(f'DATABASE_URL="sqlite+aiosqlite:///{elsewhere}"  # moved\n', encoding="utf-8")

    proc = _snapshot(tree, "20261001T000000Z")

    assert proc.returncode == 0, proc.stderr
    assert "REACHED-THE-PULL" in proc.stdout
    [copy] = _copies(tree)
    assert _read(tree / "backend" / "data" / "backups" / "pre-update" / copy) == ("rev_a", "the ledger the app reads")


def test_a_database_that_is_not_sqlite_stops_the_update_before_the_pull(tmp_path: Path) -> None:
    tree = _tree(tmp_path)
    (tree / "backend" / ".env").write_text("DATABASE_URL=postgresql+asyncpg://balance@db/balance\n", encoding="utf-8")

    proc = _snapshot(tree, "20261001T000000Z")

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "REACHED-THE-PULL" not in proc.stdout
    status = json.loads((tree / "backend" / "data" / "update_status.json").read_text(encoding="utf-8"))
    assert (status["status"], status["stage"]) == ("failed", "backup")


def _plant(tree: Path, names: list[str]) -> None:
    folder = tree / "backend" / "data" / "backups" / "pre-update"
    folder.mkdir(parents=True, exist_ok=True)
    for i, name in enumerate(names):
        (folder / name).write_bytes(b"an earlier copy")
        os.utime(folder / name, (1_700_000_000 + i, 1_700_000_000 + i))


def test_retries_never_prune_the_copy_a_failed_update_named(tmp_path: Path) -> None:
    tree = _tree(tmp_path)
    _ledger(tree / "backend" / "data" / "balance.db", "rev_b", "migrated")
    # Older than another copy at its revision, so only being named keeps it.
    named = "balance_20260830T000000Z_rev_a.db"
    retries = [f"balance_202609{day:02d}T000000Z_rev_b.db" for day in range(2, 9)]
    _plant(tree, ["balance_20260901T000000Z_rev_a.db", *retries])
    marker = _record(tree)
    _ledger(marker.parent / named, "rev_a", "before the first update")
    marker.write_text(f"{marker.parent / named}\nrev_b\n", encoding="utf-8")

    proc = _snapshot(tree, "20261001T000000Z")

    assert proc.returncode == 0, proc.stderr
    assert named in _copies(tree)
    assert len(_copies(tree)) == 7, "the five newest, the newest at another revision and the named one"


def test_the_newest_copy_at_an_earlier_revision_outlives_the_rotation(tmp_path: Path) -> None:
    tree = _tree(tmp_path)
    _ledger(tree / "backend" / "data" / "balance.db", "rev_b", "migrated")
    older = ["balance_20260801T000000Z_rev_a.db", "balance_20260802T000000Z_rev_a.db"]
    _plant(tree, [*older, *[f"balance_202609{day:02d}T000000Z_rev_b.db" for day in range(1, 8)]])

    proc = _snapshot(tree, "20261001T000000Z")

    assert proc.returncode == 0, proc.stderr
    assert "balance_20260802T000000Z_rev_a.db" in _copies(tree)
    assert "balance_20260801T000000Z_rev_a.db" not in _copies(tree)
    assert len(_copies(tree)) == 6


def test_an_update_that_succeeds_forgets_the_copy_a_failed_one_named(tmp_path: Path) -> None:
    tree = _tree(tmp_path)
    folder = tree / "backend" / "data" / "backups" / "pre-update"
    _plant(tree, ["balance_20260901T000000Z_rev_a.db"])
    (folder / "last-failed-update").write_text(f"{folder / 'balance_20260901T000000Z_rev_a.db'}\n", encoding="utf-8")
    script = (
        _prelude(tree, "20261001T000000Z")
        + _block('bash "$REPO_ROOT/scripts/smoke_check.sh"; then', "fi")
    )

    proc = subprocess.run(["bash", "-c", script], cwd=tree, env=_env(tree), capture_output=True, text=True, timeout=60)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "Done — healthy." in proc.stdout
    assert not (folder / "last-failed-update").exists(), "the schema matches the code again"
