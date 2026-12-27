"""An empty database upgraded through Alembic to a revision, built once per test run and copied.

Measured on the full suite (#2309): about 500 of its 2,900 seconds of test time were Alembic child
processes, most of them taking an EMPTY database from base to the same revision again and again,
one fresh SQLite file per test. Where that database is only a test's PRECONDITION ("a fresh database
at revision R"), `database_at` gives the test a copy of a template that the very same command built
once in this run. A test whose point is the upgrade itself (its return code, its output, its
timing, what it loads, or what a fresh database gets from it) keeps running that step itself.

The template:
- is built by the command the test would have run, `<command> upgrade <revision>` in `backend/`,
  with the requesting process's environment, the caller's extra variables and `DATABASE_URL`
  pointing at the template's own file. The key names the command, the revision, the URL form and
  the environment, so a test that upgrades with other variables gets a template of its own;
- is shared by the xdist workers of ONE run (`PYTEST_XDIST_TESTRUNUID`; without xdist, the
  process), never reused by another run: migrations import app code, so no content hash of the
  migrations would say the template is still what they build. The directory carries the uid as
  well, since `scripts/unprivileged_restore_update_tests.sh` runs a part of the suite as nobody;
- is built under an fcntl lock, to a temporary name, renamed into place, and made read-only;
- holds no write-ahead log: Alembic leaves its database in rollback-journal mode with no
  connection open, and the build checks that, so a plain file copy is the whole database.

`tests/conftest.py` sets the run id at configure time and removes the directory when the run
ends (the controller only). docs/rules/config-and-conventions.md says which tests still migrate.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]

#: The command most migration tests run: this interpreter's Alembic, in `backend/`.
ALEMBIC: tuple[str, ...] = (sys.executable, "-m", "alembic")
#: The URL most of them hand the child.
AIOSQLITE = "sqlite+aiosqlite:///{}"

# Variables that differ between the workers of one run by design and that no migration reads:
# pytest's own bookkeeping, and the paths conftest points into each worker's sandbox (`sandbox`).
# KMP_*: an OpenMP library sets two of these when it is first imported, mid-run, which would
# otherwise key a second, identical template for the tests that run after it.
_PER_PROCESS_PREFIXES = ("PYTEST_", "KMP_")

_run_id: str | None = None
_sandbox: str | None = None


def configure(run_id: str, sandbox: Path | None = None) -> None:
    """Called by conftest at configure time: the run's id, and the worker's sandbox directory."""
    global _run_id, _sandbox
    _run_id = run_id
    _sandbox = str(sandbox) if sandbox is not None else None


def run_id() -> str:
    """This run's id: conftest's, else the xdist run's, else one for this process."""
    global _run_id
    if _run_id is None:
        _run_id = os.environ.get("PYTEST_XDIST_TESTRUNUID") or f"p{os.getpid()}-{uuid.uuid4().hex[:8]}"
    return _run_id


def run_directory(run: str | None = None) -> Path:
    """Where this run's templates live: in the system's temp directory, never in the tree."""
    return Path(tempfile.gettempdir()) / f"balance-alembic-templates-{os.getuid()}-{run or run_id()}"


def remove_run_directory(run: str | None = None) -> None:
    shutil.rmtree(run_directory(run), ignore_errors=True)


def _environment(extra: Mapping[str, str] | None) -> dict[str, str]:
    return {**os.environ, **(extra or {})}


def _keyed_environment(env: Mapping[str, str]) -> dict[str, str]:
    """The environment the key names: everything but DATABASE_URL and what is per process."""
    keyed = {}
    for name, value in env.items():
        if name == "DATABASE_URL" or name.startswith(_PER_PROCESS_PREFIXES):
            continue
        if _sandbox and value.startswith(_sandbox):
            continue
        keyed[name] = value
    return keyed


def template_key(revision: str, command: Sequence[str], url: str, env: Mapping[str, str]) -> str:
    material = json.dumps(
        {"command": list(command), "revision": revision, "url": url, "env": sorted(_keyed_environment(env).items())},
        sort_keys=True,
    )
    return hashlib.sha256(material.encode()).hexdigest()[:24]


def _check_no_write_ahead_log(db: Path) -> None:
    """A plain copy of the main file is the whole database only without a log beside it."""
    # An upgrade that wrote somewhere else (the settings never reaching env.py, #2135) leaves no
    # file, and connecting would make an empty one that then passes as a template.
    if not db.is_file() or db.stat().st_size == 0:
        raise RuntimeError(f"the upgrade wrote no database at {db}")
    conn = sqlite3.connect(db)
    try:
        mode = str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()
        if mode == "wal":
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            conn.execute("PRAGMA journal_mode = DELETE")
    finally:
        conn.close()
    for suffix in ("-wal", "-journal", "-shm"):
        side = db.with_name(db.name + suffix)
        if side.exists() and side.stat().st_size > 0:
            raise RuntimeError(f"the template {db.name} left a {suffix} file behind")
        side.unlink(missing_ok=True)


def _build(
    template: Path,
    revision: str,
    command: Sequence[str],
    url: str,
    env: Mapping[str, str],
    builder: Callable[[Path], None] | None,
) -> None:
    building = template.with_name(f"{template.stem}.building-{os.getpid()}.db")
    building.unlink(missing_ok=True)
    if builder is not None:
        try:
            builder(building)
        except BaseException:
            building.unlink(missing_ok=True)
            raise
    else:
        done = subprocess.run(  # noqa: S603 — list form, the caller's own command
            [*command, "upgrade", revision],
            cwd=str(BACKEND_DIR),
            env={**env, "DATABASE_URL": url.format(building)},
            capture_output=True,
            text=True,
            check=False,
        )
        if done.returncode != 0:
            building.unlink(missing_ok=True)
            raise RuntimeError(
                f"building the template at {revision} failed ({done.returncode}):\n{done.stderr or done.stdout}"
            )
    _check_no_write_ahead_log(building)
    building.chmod(0o444)
    os.replace(building, template)
    with (template.parent / "builds.log").open("a") as log:
        log.write(f"{template.name} {revision} pid={os.getpid()} at={time.time():.3f}\n")


def template_at(
    revision: str,
    *,
    command: Sequence[str] = ALEMBIC,
    url: str = AIOSQLITE,
    env: Mapping[str, str] | None = None,
    directory: Path | None = None,
    builder: Callable[[Path], None] | None = None,
) -> Path:
    """The run's template at `revision`, built on the first request under a lock. With `builder`,
    the build is that function on the template's own file (an upgrade the test runs in-process)
    instead of `command`; its name is in the key in the command's place."""
    environment = _environment(env)
    where = directory or run_directory()
    where.mkdir(mode=0o700, parents=True, exist_ok=True)
    if builder is not None:
        command = (f"{builder.__module__}.{builder.__qualname__}",)
    key = template_key(revision, command, url, environment)
    template = where / f"{key}.db"
    if template.exists():
        return template
    with (where / f"{key}.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            if not template.exists():
                _build(template, revision, command, url, environment, builder)
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
    return template


def database_at(
    target: Path,
    revision: str = "head",
    *,
    command: Sequence[str] = ALEMBIC,
    url: str = AIOSQLITE,
    env: Mapping[str, str] | None = None,
    directory: Path | None = None,
    builder: Callable[[Path], None] | None = None,
) -> Path:
    """`target`, a new file: what `<command> upgrade <revision>` makes of an empty database there,
    with `DATABASE_URL` set from `url` (a format string for the file's path) and `env` on top of
    this process's environment. Only for a PRECONDITION: the upgrade does not run for this test."""
    if target.exists():
        raise FileExistsError(f"{target} exists: a template is a new database, not an upgrade of one")
    template = template_at(revision, command=command, url=url, env=env, directory=directory, builder=builder)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(template, target)
    return target
