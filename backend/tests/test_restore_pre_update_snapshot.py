"""`scripts/restore_pre_update_snapshot.sh` copies the live database only once the backend is down (#1380).

THE ORDER IS THE POINT. The database runs in WAL mode: a committed write sits in `balance.db-wal`
until a checkpoint folds it into the main file, and the service checkpoints when its last
connection closes. The helper used to copy the main file first and stop the service after, so its
safety copy, the thing that makes a restore reversible, could miss the newest writes.

These tests run the REAL script in a repo-shaped tree (it finds everything from its own path), with
stubs first on PATH: `id` answers 0, so an ordinary user runs what the operator runs as root, and
`systemctl` records each call and, on `stop`, does what a clean stop does to a WAL database: the log
is folded into the main file and removed. CRASHED=1 is a stop that was not clean, and the log stays.
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from app.services import backup_cipher

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "restore_pre_update_snapshot.sh"
# A run takes seconds alone; under the full gate's load it went past 30 s twice (stops 17 and 19).
RUN_TIMEOUT = 120

# `runuser -u <owner> --` as root: here the test's own user runs what follows.
_RUNUSER = '#!/usr/bin/env bash\n[ "$1" = -u ] && [ "$3" = -- ] || exit 2\nshift 3\nexec "$@"\n'
_SYSTEMCTL = """#!/usr/bin/env bash
echo "$*" >> "$SYSTEMCTL_LOG"
if [ "$1" = stop ] && [ -z "${CRASHED:-}" ] && [ -f "$LIVE_DB-wal" ]; then
  cat "$LIVE_DB-wal" >> "$LIVE_DB"
  rm -f "$LIVE_DB-wal" "$LIVE_DB-shm"
fi
"""


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """The script and a passing smoke check in place, a live database with a write still in its
    log, one pre-update snapshot, and the two stubs."""
    # The stubs answer only a systemctl found through PATH, so the script may name none by path.
    assert not re.search(r"/(?:usr/)?s?bin/systemctl", SCRIPT.read_text(encoding="utf-8"))
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    shutil.copy(SCRIPT, scripts / SCRIPT.name)
    shutil.copy(REPO / "scripts" / "database_path.sh", scripts / "database_path.sh")
    (scripts / "smoke_check.sh").write_text("exit 0\n")
    data = tmp_path / "backend" / "data"
    pre_update = data / "backups" / "pre-update"
    pre_update.mkdir(parents=True)
    _seal(pre_update / "balance_20260901T000000Z.db", b"snapshot\n")
    (data / "balance.db").write_bytes(b"main file\n")
    (data / "balance.db-wal").write_bytes(b"newest write\n")
    (data / "balance.db-shm").write_bytes(b"index\n")
    # The copies are encrypted (#2081): the helper opens them with the backend's own script, run as
    # the owner with an empty environment. The venv's python is a stand-in that records what reached
    # it and reads the key from a file, as the real one reads the tree's backend/.env: here the
    # backend's code is the checkout's, whose .env is not the test's to read.
    (tmp_path / "service.env").write_text(f"SECRET_KEY={os.environ['SECRET_KEY']}\n")
    python = tmp_path / "backend" / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text(
        f'#!{shutil.which("bash")}\nenv >> "{tmp_path / "python.env"}"\n'
        f'export BALANCE_ENV_FILE="{tmp_path / "service.env"}"\n'
        f'exec "{REPO / "backend" / ".venv" / "bin" / "python"}" "$@"\n'
    )
    python.chmod(0o755)
    stubs = tmp_path / "bin"
    stubs.mkdir()
    for name, body in (("systemctl", _SYSTEMCTL), ("id", "#!/usr/bin/env bash\necho 0\n"), ("runuser", _RUNUSER)):
        (stubs / name).write_text(body)
        (stubs / name).chmod(0o755)
    return tmp_path


def _seal(path: Path, body: bytes) -> None:
    """A copy as the updater writes one since #2081: these bytes, encrypted under the server's key."""
    plain = path.with_name(f".{path.name}.plain")
    plain.write_bytes(body)
    backup_cipher.encrypt_file(plain, path, secret_key=os.environ["SECRET_KEY"], recovery_public=None)
    plain.unlink()


def _opened(path: Path) -> bytes:
    with backup_cipher.opened(path, secret_key=os.environ["SECRET_KEY"]) as plain:
        return plain.read_bytes()


def _run(tree: Path, *args: str, **extra: str) -> subprocess.CompletedProcess[str]:
    # The suite's own DATABASE_URL is not the tree's; under sudo the helper reads backend/.env.
    env = {
        **{k: v for k, v in os.environ.items() if k not in ("DATABASE_URL", "BALANCE_DATA_DIR")},
        "PATH": f"{tree / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}",
        "SYSTEMCTL_LOG": str(tree / "systemctl.log"),
        "LIVE_DB": str(tree / "backend" / "data" / "balance.db"),
        **extra,
    }
    return subprocess.run(
        ["bash", str(tree / "scripts" / SCRIPT.name), *args, "--yes"],
        env=env, capture_output=True, text=True, timeout=RUN_TIMEOUT,
    )


def _systemctl_calls(tree: Path) -> list[str]:
    return (tree / "systemctl.log").read_text().splitlines()


def _safety_copies(tree: Path) -> dict[str, bytes]:
    """The pre-restore folder by suffix: `db`, and `db-wal`/`db-shm` when they were copied."""
    folder = tree / "backend" / "data" / "backups" / "pre-restore"
    assert not any(p.read_bytes().startswith((b"main file", b"newest write", b"index")) for p in folder.iterdir())
    return {p.name.split(".", 1)[1]: _opened(p) for p in folder.iterdir()}


def test_the_safety_copy_is_taken_after_the_stop_and_holds_the_newest_write(tree: Path) -> None:
    proc = _run(tree)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _systemctl_calls(tree) == ["stop balance.service", "start balance.service"]
    assert _safety_copies(tree) == {"db": b"main file\nnewest write\n"}
    assert (tree / "backend" / "data" / "balance.db").read_bytes() == b"snapshot\n"


def test_an_ordinary_user_is_refused_before_anything_stops(tree: Path) -> None:
    """The helper's branch for a user that is not root (#2189): it stops before it touches anything.
    A CI runner walks it as itself; a suite run as root walks it as uid 65534, where the box allows
    a user namespace, so the branch CI takes runs here too."""
    (tree / "bin" / "id").unlink()
    command = ["bash", str(tree / "scripts" / SCRIPT.name), "--yes"]
    if os.geteuid() == 0:
        if subprocess.run(["unshare", "--user", "--map-user=65534", "true"], capture_output=True).returncode:
            pytest.skip("the suite runs as root and this box allows no user namespace")
        command = ["unshare", "--user", "--map-user=65534", *command]
    env = {
        **{k: v for k, v in os.environ.items() if k not in ("DATABASE_URL", "BALANCE_DATA_DIR")},
        "PATH": f"{tree / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}",
        "SYSTEMCTL_LOG": str(tree / "systemctl.log"),
        "LIVE_DB": str(tree / "backend" / "data" / "balance.db"),
    }

    proc = subprocess.run(command, env=env, capture_output=True, text=True, timeout=RUN_TIMEOUT)

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "ERROR: run as root" in proc.stderr
    assert not (tree / "systemctl.log").exists(), "the backend was never stopped"
    assert (tree / "backend" / "data" / "balance.db").read_bytes() == b"main file\n"


def test_a_log_a_crash_left_behind_is_copied_beside_the_safety_copy(tree: Path) -> None:
    proc = _run(tree, CRASHED="1")

    assert proc.returncode == 0, proc.stdout + proc.stderr
    copies = _safety_copies(tree)
    # The -shm is SQLite's index of the log, made again whenever the database is opened, as the
    # read of its recovery key does (#2081); the database and the log are copied as they were.
    assert sorted(copies) == ["db", "db-shm", "db-wal"]
    assert (copies["db"], copies["db-wal"]) == (b"main file\n", b"newest write\n")
    live = tree / "backend" / "data"
    assert (live / "balance.db").read_bytes() == b"snapshot\n"
    assert not (live / "balance.db-wal").exists()


def test_a_safety_copy_that_fails_restores_nothing_and_starts_the_backend_again(tree: Path) -> None:
    # A file where the folder goes: `mkdir -p` fails, for root as well.
    (tree / "backend" / "data" / "backups" / "pre-restore").write_bytes(b"")

    proc = _run(tree)

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "nothing was restored" in proc.stderr
    assert _systemctl_calls(tree) == ["stop balance.service", "start balance.service"]
    assert (tree / "backend" / "data" / "balance.db").read_bytes() == b"main file\nnewest write\n"


def test_it_restores_onto_the_database_the_app_reads(tree: Path) -> None:
    # #1930: a DATABASE_URL elsewhere is the database the update copied, so it is the one put back.
    elsewhere = tree / "elsewhere" / "ledger.db"
    elsewhere.parent.mkdir()
    elsewhere.write_bytes(b"the ledger the app reads\n")
    (tree / "backend" / ".env").write_text(f"DATABASE_URL=sqlite+aiosqlite:///{elsewhere}\n", encoding="utf-8")

    proc = _run(tree, str(tree / "backend" / "data" / "backups" / "pre-update" / "balance_20260901T000000Z.db"))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert elsewhere.read_bytes() == b"snapshot\n"
    assert (tree / "backend" / "data" / "balance.db").read_bytes() != b"snapshot\n", "a file the app does not read"


# ── The record it reads without an argument (#1930, the review) ───────────────────────────────
# `last-failed-update` lies in the service user's tree, and the helper runs as root: it copies what
# the record names onto the database and hands the result to that user. So the record is followed
# only to a regular file directly in pre-update/ that is named as the update names its copies.

COPY = "balance_20261001T000000Z_k1f2a3b4c5d6.db"


def _record(tree: Path, line: str) -> None:
    (tree / "backend" / "data" / "backups" / "pre-update" / "last-failed-update").write_text(
        f"{line}\nk1f2a3b4c5d6\n", encoding="utf-8"
    )


def test_the_copy_the_record_names_is_the_one_restored(tree: Path) -> None:
    pre_update = tree / "backend" / "data" / "backups" / "pre-update"
    _seal(pre_update / COPY, b"the copy the failed update named\n")
    _record(tree, str(pre_update / COPY))

    proc = _run(tree)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (tree / "backend" / "data" / "balance.db").read_bytes() == b"the copy the failed update named\n"


@pytest.mark.parametrize("named", ["outside", "link", "name", "nested"])
def test_a_record_that_names_anything_but_a_copy_restores_nothing(tree: Path, named: str) -> None:
    pre_update = tree / "backend" / "data" / "backups" / "pre-update"
    secret = tree / "secret"
    secret.write_bytes(b"a file only root may read\n")
    target = {
        "outside": tree / "elsewhere" / COPY,
        "link": pre_update / COPY,
        "name": pre_update / "notes.db",
        "nested": pre_update / "sub" / COPY,
    }[named]
    target.parent.mkdir(parents=True, exist_ok=True)
    if named == "link":
        target.symlink_to(secret)
    else:
        shutil.copy(secret, target)
    _record(tree, str(target))

    proc = _run(tree)

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert f"last-failed-update names {target}, which is not a copy an update made" in proc.stderr
    assert not (tree / "systemctl.log").exists(), "the backend was never stopped"
    assert (tree / "backend" / "data" / "balance.db").read_bytes() == b"main file\n"


# Without a record the helper took the newest file named balance_*.db, whatever it was: the service
# user, who owns pre-update/ and the record, could remove the record and plant a link there, and root
# copied the link's target onto the database (#1930, the second review). The newest is now chosen
# only among the files the record may name: regular, not links, named as an update names its copies.


@pytest.mark.parametrize("planted", ["link", "name", "only-a-link"])
def test_without_a_record_the_newest_copy_is_never_anything_but_a_copy(tree: Path, planted: str) -> None:
    pre_update = tree / "backend" / "data" / "backups" / "pre-update"
    secret = tree / "secret"
    secret.write_bytes(b"a file only root may read\n")
    if planted == "only-a-link":
        (pre_update / "balance_20260901T000000Z.db").unlink()
    if planted == "name":
        shutil.copy(secret, pre_update / "balance_latest.db")
    else:
        (pre_update / "balance_20991231T000000Z_x.db").symlink_to(secret)

    proc = _run(tree)

    live = (tree / "backend" / "data" / "balance.db").read_bytes()
    assert live != secret.read_bytes(), proc.stdout + proc.stderr
    if planted == "only-a-link":
        assert proc.returncode == 1, proc.stdout + proc.stderr
        assert "no pre-update snapshot found" in proc.stderr
        assert not (tree / "systemctl.log").exists(), "the backend was never stopped"
    else:
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert live == b"snapshot\n", "the newest copy an update made"


# ── The copies are encrypted (#2081, acceptance 3) ────────────────────────────────────────────
# What the updater keeps is an encrypted copy. The helper opens it with the server's key, through the
# backend's own script, into a 0600 file beside the database, before it stops anything: a copy that
# does not open stops nothing. The safety copy it takes is encrypted as well.


def _app_reads(db: Path) -> tuple[str, str]:
    """The integrity check and the ledger, through the app's own engine: it starts on this file."""

    async def _read() -> tuple[str, str]:
        engine = create_async_engine(f"sqlite+aiosqlite:///{db}")
        try:
            async with engine.connect() as conn:
                check = (await conn.exec_driver_sql("PRAGMA integrity_check")).scalar_one()
                state = (await conn.exec_driver_sql("SELECT state FROM ledger")).scalar_one()
                return str(check), str(state)
        finally:
            await engine.dispose()

    return asyncio.run(_read())


def test_an_encrypted_copy_is_restored_and_the_app_starts_on_it(tree: Path) -> None:
    data = tree / "backend" / "data"
    for side in ("balance.db", "balance.db-wal", "balance.db-shm"):
        (data / side).unlink()
    live = sqlite3.connect(data / "balance.db")
    live.execute("CREATE TABLE ledger (state TEXT)")
    live.execute("INSERT INTO ledger VALUES ('before the update')")
    live.commit()
    copy = data / "backups" / "pre-update" / "balance_20261002T000000Z_rev_a.db"
    backup_cipher.snapshot(data / "balance.db", copy, secret_key=os.environ["SECRET_KEY"])
    live.execute("UPDATE ledger SET state = 'migrated badly'")
    live.commit()
    live.close()
    assert not copy.read_bytes().startswith(b"SQLite format 3")

    proc = _run(tree, str(copy))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _app_reads(data / "balance.db") == ("ok", "before the update")
    [safety] = (data / "backups" / "pre-restore").iterdir()
    assert not safety.read_bytes().startswith(b"SQLite format 3")
    assert not [p.name for p in data.rglob("*") if p.name.endswith((".restoring", ".plain", ".part"))]


def test_a_copy_this_server_cannot_open_stops_nothing(tree: Path) -> None:
    other = tree / "backend" / "data" / "backups" / "pre-update" / "balance_20261002T000000Z_rev_a.db"
    plain = tree / "another-server.db"
    plain.write_bytes(b"another server's database\n")
    backup_cipher.encrypt_file(plain, other, secret_key="another server's key " * 3, recovery_public=None)

    proc = _run(tree, str(other))

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "could not be opened with this server's key" in proc.stderr
    assert "Refused: This server's SECRET_KEY does not open this copy." in proc.stderr
    assert not (tree / "systemctl.log").exists(), "the backend was never stopped"
    assert (tree / "backend" / "data" / "balance.db").read_bytes() == b"main file\n"
    assert not (tree / "backend" / "data" / "balance.db.restoring").exists()


def test_a_copy_an_older_updater_left_in_plain_sqlite_is_restored_as_it_is(tree: Path) -> None:
    """The update to this version is made by the updater of before, whose copy is plain SQLite until
    the backend's first start encrypts it; a restore before that start puts it back as it is."""
    data = tree / "backend" / "data"
    copy = data / "backups" / "pre-update" / "balance_20261002T000000Z_rev_a.db"
    with sqlite3.connect(copy) as con:
        con.execute("CREATE TABLE ledger (state TEXT)")
        con.execute("INSERT INTO ledger VALUES ('before the update')")

    proc = _run(tree, str(copy))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _app_reads(data / "balance.db") == ("ok", "before the update")


def test_nothing_of_root_s_environment_reaches_what_runs_as_the_owner(tree: Path) -> None:
    """#2081, the review: root from a shell, not through sudo, keeps its whole environment, and the
    backend's script and its venv are files the service user can rewrite. `stat` names an owner
    that is not root, so every step for the owner goes through `runuser`."""
    (tree / "bin" / "stat").write_text("#!/usr/bin/env bash\necho balance-under-test:balance-under-test\n")
    (tree / "bin" / "stat").chmod(0o755)

    proc = _run(tree, RCLONE_CONFIG_PASS="probe-value")

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (tree / "backend" / "data" / "balance.db").read_bytes() == b"snapshot\n"
    seen = (tree / "python.env").read_text()
    names = {line.split("=", 1)[0] for line in seen.splitlines() if "=" in line}
    assert names <= {"PATH", "LANG", "PWD", "SHLVL", "_"}, sorted(names)
    assert "probe-value" not in seen and os.environ["SECRET_KEY"] not in seen


# ── A backend whose Python does not start (#2163, item 3) ─────────────────────────────────────
# A rollback that names `backend-deps` left the backend's packages broken, and every restore went
# through the backend's Python, a plain SQLite copy from before #2081 too: the helper then refused
# with "could not be opened with this server's key" over what was an import error.


def _python_that_does_not_start(tree: Path) -> None:
    python = tree / "backend" / ".venv" / "bin" / "python"
    python.write_text(f'#!{shutil.which("bash")}\necho "ModuleNotFoundError: No module named app" >&2\nexit 1\n')


def test_a_plain_copy_is_restored_when_the_backend_s_python_does_not_start(tree: Path) -> None:
    data = tree / "backend" / "data"
    copy = data / "backups" / "pre-update" / "balance_20261002T000000Z_rev_a.db"
    with sqlite3.connect(copy) as con:
        con.execute("CREATE TABLE ledger (state TEXT)")
        con.execute("INSERT INTO ledger VALUES ('before the update')")
    _python_that_does_not_start(tree)

    proc = _run(tree, str(copy))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (data / "balance.db").read_bytes() == copy.read_bytes()
    assert (data / "balance.db").stat().st_mode & 0o777 == 0o600
    [safety] = (data / "backups" / "pre-restore").iterdir()
    assert safety.read_bytes() == b"main file\nnewest write\n", "the database it replaced, kept"
    assert safety.stat().st_mode & 0o777 == 0o600
    assert "encrypts it at its next start" in proc.stdout
    assert _systemctl_calls(tree) == ["stop balance.service", "start balance.service"]


def test_an_encrypted_copy_says_the_backend_s_python_did_not_start(tree: Path) -> None:
    _python_that_does_not_start(tree)

    proc = _run(tree)

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "the backend's Python could not start" in proc.stderr
    assert "with this server's key" not in proc.stderr
    assert not (tree / "systemctl.log").exists(), "the backend was never stopped"
    assert (tree / "backend" / "data" / "balance.db").read_bytes() == b"main file\n"
