from __future__ import annotations

import asyncio
import atexit
import functools
import ipaddress
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time as _clock
import uuid
from collections.abc import AsyncGenerator, Iterator
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
import pytest_asyncio
import time_machine
from argon2 import PasswordHasher
from httpx import ASGITransport, AsyncClient
from hypothesis import Phase
from hypothesis import settings as hypothesis_settings
from sqlalchemy import event, insert, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

if TYPE_CHECKING:
    from app.services.exact_figures import Conversion

TEST_DATABASE_URL = "sqlite+aiosqlite:///:memory:"

# Under pytest-xdist each worker process imports this conftest concurrently, so anything
# written here must be per-worker or atomically created.
_XDIST_WORKER = os.environ.get("PYTEST_XDIST_WORKER", "")


def _stop_the_stray_worker_coverage() -> None:
    """Stop the coverage pytest-cov starts in an xdist worker by mistake (#2259).

    pytest-cov builds its plugin while the worker still reads the controller's `-n`, so it starts
    a controller-style `Coverage` in the worker before xdist resets the option. At session start
    the worker's real coverage starts on top of it. The first one is never saved, but it traces
    this conftest's app import, and it takes over again whenever `no_cover` pauses the real one,
    so the static tooling tests ran fully traced: `test_mutmut_shard.py` took 348 s in a coverage
    shard against 76 s in a pick shard (CI, run 39847453452). Here, in a worker, before the app
    import, it is the only `Coverage` running."""
    if not _XDIST_WORKER or "coverage" not in sys.modules:
        return
    import coverage

    stray = coverage.Coverage.current()
    if stray is not None:
        stray.stop()


_stop_the_stray_worker_coverage()

_TEST_CERT_PATH = Path(__file__).parent / "fixtures" / "test_cert.pem"
if not _TEST_CERT_PATH.exists():
    # Atomic create: write a per-process temp file (already 0600) and rename it into place,
    # so concurrent xdist workers can never observe a half-written or wrong-mode cert.
    _tmp_cert = _TEST_CERT_PATH.with_suffix(f".pem.tmp{os.getpid()}")
    _tmp_cert.write_text("dummy-test-cert")
    _tmp_cert.chmod(0o600)
    os.replace(_tmp_cert, _TEST_CERT_PATH)
# The config validator enforces 0600 on ENABLE_BANKING_CERT_PATH. Make sure the
# fixture is always usable in CI and local test runs.
_TEST_CERT_PATH.chmod(0o600)

# ── EVERY TEST SESSION WRITES OUTSIDE THE INSTALL ─────────────────────────────────────────────
#
# Measured 14 September 2026 on the development box: a root-owned 54-byte file in the real
# `backend/data/env-backups/` holding this suite's own fixture (`SECRET_KEY=existing`), and twenty
# root-owned PDFs in the real `data/report_archives/`. `test_system_endpoints.py` moved `ENV_FILE`
# to tmp and not the ring; nothing moved `REPORT_ARCHIVE_DIR` at all; and the Stop hook runs this
# suite as the session's user. A fixture that isolates one path and forgets its sibling is the
# shape of every one of those, so the isolation no longer lives in fixtures: the four paths the
# app resolves from settings are pointed at ONE per-worker sandbox here, before `app` is imported,
# and `env_file_path()` carries the ring with the file. What this cannot reach is a module-level
# constant (`ATTACHMENTS_DIR`, `CERTS_DIR`, the backup job's `data/backups`) or a test that sets a
# real path on purpose — `_no_test_writes_the_install` at the bottom is the net under that.
_SANDBOX = Path(tempfile.mkdtemp(prefix=f"balance-pytest-{_XDIST_WORKER or 'main'}-"))
# Removed when THIS process exits — every xdist worker and the controller import this file and
# each gets its own; /tmp is memory on the development box, and a run left thirteen behind.
atexit.register(shutil.rmtree, _SANDBOX, ignore_errors=True)
(_SANDBOX / ".env").touch(mode=0o600)
os.environ["BALANCE_ENV_FILE"] = str(_SANDBOX / ".env")
# The session file lived in `tests/fixtures/` as a per-worker, gitignored `.json` until #1098:
# `bootstrap_sessions_from_file` now renames what it imports, and the renamed file matched neither
# the ignore pattern nor the two paths `_no_test_writes_the_install` watches — one untracked
# `test_eb_session_runtime.json.imported-<stamp>` per run, in the tree. Same sandbox as the rest.
_TEST_SESSION_FILE = _SANDBOX / "eb_session.json"
_TEST_SESSION_FILE.write_text("[]")
os.environ["REPORT_ARCHIVE_DIR"] = str(_SANDBOX / "report_archives")
os.environ["REPORT_SHARE_MOCK_DIR"] = str(_SANDBOX / "report_share_mock")
_SESSION_STARTED = _clock.time()
_REPO_ROOT = Path(__file__).resolve().parents[2]


def _tree_as_git_sees_it() -> set[str] | None:
    """Rule A's snapshot (see THE NET UNDER THE SANDBOX): every line git status prints for the
    whole worktree, untracked files included. None where there is no git to ask — a packaged tree —
    and the rule then says nothing rather than guessing."""
    try:
        proc = subprocess.run(
            ["git", "-C", str(_REPO_ROOT), "status", "--porcelain", "--untracked-files=all", "--no-renames"],
            capture_output=True, text=True, timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return set(proc.stdout.splitlines()) if proc.returncode == 0 else None


_TREE_BEFORE = _tree_as_git_sees_it()


# ── No process started by this session may act on the host ──────────────────────────────────
# MEASURED, 14 September 2026, on the development box: a route test with the default settings
# called the real handlers, `sudo systemctl restart balance.service` restarted the live backend
# and `systemd-run` launched `apply_update.sh` as root; it stopped at `git pull` only because the
# repository was private. The stubs in `_no_test_reaches_the_host` (below) are the loud layer, per
# handler; THIS is the layer that does not depend on a test author knowing which handler to stub.
# Every process Python starts goes through `subprocess.Popen` — `subprocess.run`, asyncio's
# `create_subprocess_exec`, the lot — so the command line is judged there, in the controller and
# in every xdist worker, at app start-up and inside a direct function call alike. `os.system` and
# the `os.spawn*`/`os.exec*`/`posix_spawn` family go through the same judge. What is refused is a
# command that changes the machine: `sudo`/`doas`, `systemd-run`, `systemctl` with any verb but a
# reader's, `kill`/`pkill`/`killall`, `shutdown`/`reboot`, and running one of the deploy scripts;
# a `bash -c` script is read command by command for the same names (shlex, comments and quoted
# strings left alone). Refusal is a BaseException, so an `except Exception:` in a handler that
# means to swallow a failed restart does not swallow this. The full suite starts 311 processes
# (measured with a recording plugin the day the net was written): git, uv, python, journalctl,
# `systemctl show`, tesseract/pdftotext, and the installer blocks `test_install_remote_url.py`
# runs in a tmp checkout — none refused. `tests/test_no_test_reaches_the_host.py` proves the
# refusals and the pass-throughs.
_HOST_READ_ONLY_SYSTEMCTL = {
    "show", "status", "is-active", "is-enabled", "is-failed", "is-system-running", "list-units",
    "list-unit-files", "list-timers", "cat", "show-environment", "--version", "-h", "--help",
}
_HOST_DENY_COMMANDS = {"sudo", "doas", "systemd-run", "kill", "pkill", "killall", "shutdown", "reboot", "halt", "poweroff"}
_HOST_DEPLOY_SCRIPTS = {"apply_update.sh", "install.sh", "migrate_to_hardened_service.sh"}


class HostReachRefused(BaseException):
    """A test session tried to start a process that would act on the host."""


def _host_command_refused(argv: list[str]) -> str | None:
    """The reason a command line is refused, or None. Judges argv, and a `-c` script's commands."""
    import shlex

    words = [str(a) for a in argv]
    if not words:
        return None
    head = os.path.basename(words[0])
    if head in _HOST_DENY_COMMANDS:
        return f"`{head}` acts on the host"
    if head == "systemctl":
        verb = next((w for w in words[1:] if not w.startswith("-")), None) or (words[1] if len(words) > 1 else "")
        if verb not in _HOST_READ_ONLY_SYSTEMCTL:
            return f"`systemctl {verb}` acts on the host"
    for w in words:
        if os.path.basename(w) in _HOST_DEPLOY_SCRIPTS:
            return f"`{os.path.basename(w)}` deploys onto the host"
    if head in {"bash", "sh", "zsh", "dash"} and "-c" in words[1:]:
        script = words[words.index("-c") + 1] if words.index("-c") + 1 < len(words) else ""
        lexer = shlex.shlex(script, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        try:
            tokens = list(lexer)
        except ValueError:
            return "an unreadable `-c` script"
        segment: list[str] = []
        for tok in [*tokens, ";"]:
            if tok in {";", "&&", "||", "|", "&", "(", ")", ";;"} or tok.startswith(";"):
                cmd = [t for t in segment if "=" not in t.split("$", 1)[0] and t not in {"$SUDO", "${SUDO}"}]
                if cmd and (why := _host_command_refused(cmd)):
                    return why
                segment = []
            else:
                segment.append(tok)
    return None


def _install_host_net() -> None:
    import subprocess

    original_init = subprocess.Popen.__init__

    def guarded_init(self, args, *a, **kw):
        argv = list(args) if isinstance(args, (list, tuple)) else shlex_split_or_keep(args, bool(kw.get("shell")))
        if (why := _host_command_refused(argv)) is not None:
            raise HostReachRefused(f"a test session tried to run {argv[:4]}: {why}")
        return original_init(self, args, *a, **kw)

    def shlex_split_or_keep(command, shell: bool) -> list[str]:
        text = command if isinstance(command, str) else str(command)
        return ["bash", "-c", text] if shell else [text]

    subprocess.Popen.__init__ = guarded_init

    def refuse_os(name: str):
        def refused(*a, **k):
            argv = ["bash", "-c", str(a[0])] if name == "system" else [str(x) for x in (a[1] if len(a) > 1 and isinstance(a[1], (list, tuple)) else a[:1])]
            if (why := _host_command_refused(argv)) is not None:
                raise HostReachRefused(f"a test session tried os.{name}({argv[:4]}): {why}")
            return originals[name](*a, **k)
        return refused

    originals = {
        n: getattr(os, n)
        for n in ("system", "posix_spawn", "posix_spawnp", "spawnv", "spawnve", "spawnvp", "spawnvpe", "execv", "execve", "execvp", "execvpe")
        if hasattr(os, n)
    }
    for n in originals:
        setattr(os, n, refuse_os(n))


_install_host_net()

# Force test runs onto isolated values, even if shell/.env points to production.
# A varied (not repetitive) value so it clears the SECRET_KEY entropy floor.
os.environ["SECRET_KEY"] = "0123456789abcdef" * 3
os.environ["ENABLE_BANKING_APP_ID"] = "test-app-id"
os.environ["ENABLE_BANKING_CERT_PATH"] = str(_TEST_CERT_PATH)
os.environ["ENABLE_BANKING_SESSION_FILE"] = str(_TEST_SESSION_FILE)
os.environ["ENVIRONMENT"] = "development"
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ["SALARY_CYCLE_ENABLED"] = "false"
os.environ["DEMO_MODE"] = "false"
os.environ["DEMO_INSTANCE"] = "false"
os.environ["API_TOKEN"] = ""
# Every child inherits it: an alembic run that dies at exit under xdist prints its stack (#2175).
os.environ["PYTHONFAULTHANDLER"] = "1"


# ── THE APP IS IMPORTED BY THE PROCESS THAT RUNS THE TESTS (#2259) ────────────────────────────
# An xdist worker imports it here, with this file, as before. A run without xdist imports it at
# session start, before it collects. The xdist CONTROLLER runs no test, so it imports the app only
# under coverage and only once its workers are started (`pytest_runtestloop` below): a worker's
# coverage starts at its session start, after this file imported the app there, so the app's
# module-level lines (its imports, definitions and class bodies) are counted by the controller's
# coverage alone. Imported here, before the workers, that traced import was the gap between a
# coverage shard's controller and one without coverage: 61-74 s against 20-33 s before the workers
# started on CI. Now the workers start first and it runs beside them; without coverage it is gone.
def _import_the_app() -> None:
    global app, demo_data, get_db, get_overlay_db, get_settings, settings
    global register_unicode_lower, Base, Category
    import app.models  # noqa: F401 — register all models
    from app.api.deps import get_db, get_overlay_db
    from app.core.config import get_settings
    from app.core.sql_functions import register_unicode_lower
    from app.models.base import Base
    from app.models.category import Category

    get_settings.cache_clear()
    settings = get_settings()
    if settings.DATABASE_URL != TEST_DATABASE_URL:
        raise RuntimeError(
            "Unsafe test database configuration detected. "
            f"Expected {TEST_DATABASE_URL!r}, got {settings.DATABASE_URL!r}."
        )
    if settings.ENVIRONMENT != "development":
        raise RuntimeError(
            "Unsafe test environment detected. "
            f"Expected ENVIRONMENT='development', got {settings.ENVIRONMENT!r}."
        )
    if settings.ENABLE_BANKING_SESSION_FILE.resolve() != _TEST_SESSION_FILE.resolve():
        raise RuntimeError(
            "Unsafe Enable Banking session file for tests detected. "
            f"Expected {str(_TEST_SESSION_FILE)!r}, got {str(settings.ENABLE_BANKING_SESSION_FILE)!r}."
        )

    from app.main import app
    from app.services import demo_data

    # By name, at fork time: the worker runs this before the function below is defined.
    os.register_at_fork(after_in_child=lambda: _forget_the_demo_databases())


if _XDIST_WORKER:
    _import_the_app()


@pytest.hookimpl(tryfirst=True)
def pytest_sessionstart(session: pytest.Session) -> None:
    if not _XDIST_WORKER and not session.config.pluginmanager.has_plugin("dsession"):
        _import_the_app()


@pytest.hookimpl(tryfirst=True)
def pytest_runtestloop(session: pytest.Session) -> None:
    coverage = sys.modules.get("coverage")
    traced = coverage is not None and coverage.Coverage.current() is not None
    if traced and session.config.pluginmanager.has_plugin("dsession"):
        _import_the_app()


@pytest.hookimpl(optionalhook=True)
def pytest_configure_node(node) -> None:
    """Whether the controller had imported the app when it started this worker (the controller's
    side of `test_the_controller_starts_its_workers_without_the_app.py`)."""
    node.workerinput["controller_had_the_app"] = "app.main" in sys.modules


# ── Clock travel: `--travel-to YYYY-MM-DD`, off by default, never a gate ──────
# Runs the WHOLE session with the clock moved to noon, Europe/Amsterdam, on that day, ticking from
# there. A fixture that names a calendar day is only ever measured on the day the suite happens to
# run: six tests were green for months and red on 1 January and 1 March, one of them for a
# summer-time offset it had hard-coded (#770). Noon, so `today_local()` and the UTC day agree — a
# session that lands on a midnight boundary would be measuring the instrument. What the move does
# NOT reach: SQLite's own clock, so a `server_default=func.now()` stamp stays real; a stamp a test
# depends on is set explicitly. And a test that measures elapsed time, or orders rows by a stamp
# taken twice in one tick, is not what this is for — such a failure is a finding about the
# instrument, not the app.
# A TEST WHOSE SUBJECT IS SUCH A CLOCK — the stamp SQLite writes, a file's mtime, a child process,
# a date kept on the real calendar — is marked `wall_clock("<which clock>")` and skipped under the
# move with that reason (#1929): eight of them, and seven that left a stamp to SQLite, kept the
# year-ahead night red, so it could report nothing. docs/rules/config-and-conventions.md, §9.
_TRAVELLER_KEY: pytest.StashKey[time_machine.travel] = pytest.StashKey()


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--travel-to",
        default=None,
        metavar="YYYY-MM-DD",
        help=(
            "Run the whole session with the clock moved to noon Europe/Amsterdam on this day "
            "(ticking). Off by default and part of no gate; docs/rules/config-and-conventions.md."
        ),
    )
    parser.addoption(
        "--files-from",
        default=None,
        metavar="PATH",
        help=(
            "Collect only the test files this list names, one per line, relative to backend/, while "
            "walking the directories given as arguments (CI's shards; see _FILES_FROM_KEY below)."
        ),
    )


# A shard names its files in a list, not on the command line: `--files-from PATH tests`.
# pytest 9 collects a file argument's directory again for EVERY file argument (it keeps duplicates
# when more than one argument is given, so it caches nothing at that level): shard 1/4 as 321 file
# arguments took 98 to 171 s to collect in process and 7 to 8 s from the list; the WHOLE suite as
# `tests` 43 s (development box, 17 October 2026). Under xdist each worker collects its shard, so
# every worker of every shard paid it; on the CI runner, where the slots share the cores, it was the
# 2.5 to 7.5 minutes before each backend shard's first test (under `-q` xdist ends its `bringing up
# nodes...` line then). The list is held exactly: a name that is no file, that `python_files` would
# not collect, or that the walk never reaches stops the session.
_FILES_FROM_KEY: pytest.StashKey[frozenset[Path]] = pytest.StashKey()
_FILES_SEEN_KEY: pytest.StashKey[set[Path]] = pytest.StashKey()


def _listed_names(config: pytest.Config) -> list[str] | None:
    listing = config.getoption("--files-from")
    if not listing:
        return None
    text = Path(listing).read_text(encoding="utf-8")
    names = [line.strip() for line in text.splitlines() if line.strip()]
    if not names:
        raise pytest.UsageError(f"--files-from {listing}: the list names no file; an empty shard runs nothing")
    return names


def _is_test_file(path: Path, config: pytest.Config) -> bool:
    import fnmatch

    return any(fnmatch.fnmatch(path.name, pattern) for pattern in config.getini("python_files"))


def _load_files_from(config: pytest.Config) -> None:
    names = _listed_names(config)
    if names is None:
        return
    here = config.invocation_params.dir
    roots = [Path(os.path.abspath(here / arg)) for arg in config.args]
    if not roots or any("::" in arg or not root.is_dir() for arg, root in zip(config.args, roots, strict=True)):
        raise pytest.UsageError("--files-from takes the directories to walk as its arguments, not files or node ids")
    wanted: set[Path] = set()
    for name in names:
        path = Path(os.path.abspath(config.rootpath / name))
        if not path.is_file():
            raise pytest.UsageError(f"--files-from: {name} is no file under {config.rootpath}")
        if not _is_test_file(path, config):
            raise pytest.UsageError(f"--files-from: {name} does not match python_files; a walk would skip it")
        if not any(path.is_relative_to(root) for root in roots):
            raise pytest.UsageError(f"--files-from: {name} lies under none of the directories {config.args}")
        wanted.add(path)
    config.stash[_FILES_FROM_KEY] = frozenset(wanted)
    config.stash[_FILES_SEEN_KEY] = set()


def pytest_ignore_collect(collection_path: Path, config: pytest.Config) -> bool | None:
    wanted = config.stash.get(_FILES_FROM_KEY, None)
    if wanted is None or collection_path.suffix != ".py":
        return None
    if collection_path in wanted:
        return None
    # Only a test file is judged; a conftest, an __init__ or a helper module keeps pytest's answer.
    return True if _is_test_file(collection_path, config) and collection_path.is_file() else None


def pytest_collectstart(collector: pytest.Collector) -> None:
    """A listed file counts as reached once pytest collects it as a module, not when it is passed by."""
    seen = collector.config.stash.get(_FILES_SEEN_KEY, None)
    if seen is not None and isinstance(collector, pytest.Module):
        seen.add(Path(os.path.abspath(collector.path)))


def pytest_collection_finish(session: pytest.Session) -> None:
    wanted = session.config.stash.get(_FILES_FROM_KEY, None)
    if wanted is None:
        return
    seen = session.config.stash[_FILES_SEEN_KEY]
    missing = sorted(str(path) for path in wanted if path not in seen)
    if missing:
        raise pytest.UsageError(f"--files-from: the walk never reached {len(missing)} listed file(s): {missing[:5]}")


def pytest_configure(config: pytest.Config) -> None:
    asyncio.set_event_loop_policy(_ServiceLoopPolicy())
    _load_files_from(config)
    _name_the_alembic_template_run(config)
    _guard_the_postgres_run(config)
    destination = config.getoption("--travel-to")
    if not destination:
        return
    from app.core.timezone import local_tz

    day = date.fromisoformat(destination)
    traveller = time_machine.travel(datetime.combine(day, time(12, 0), tzinfo=local_tz()), tick=True)
    traveller.start()
    config.stash[_TRAVELLER_KEY] = traveller


def _name_the_alembic_template_run(config: pytest.Config) -> None:
    """The run `tests/alembic_template.py` keeps its templates under (#2309). A worker takes the
    xdist run's id; the controller, or a run without xdist, makes one and hands it to its workers. A
    pytest a test starts in a child is a run of its own, with a directory of its own."""
    from tests import alembic_template

    workerinput = getattr(config, "workerinput", None)
    if workerinput is not None:
        run = str(workerinput["testrunuid"])
    else:
        run = getattr(config.option, "testrunuid", None) or uuid.uuid4().hex
        if hasattr(config.option, "testrunuid"):
            config.option.testrunuid = run
    alembic_template.configure(run, _SANDBOX)


def _refuse_hidden_postgres_tests(items: list[pytest.Item]) -> None:
    """A `postgres` test whose file names neither the marker nor its helper (a fixture brings the
    mark) stops the collection in every run (#2625): scripts/ci_postgres_scope.py finds those tests
    by those names, so a change to that file would never run the PostgreSQL job. The helper loads
    only where a test carries the mark."""
    if not any(item.get_closest_marker("postgres") is not None for item in items):
        return
    from tests import postgres_database

    postgres_database.refuse_hidden_tests(items)


def _guard_the_postgres_run(config: pytest.Config) -> None:
    """Where `BALANCE_TEST_POSTGRES_REQUIRED=1` (the CI job `backend-postgres`), a `postgres` test
    that skips, an expected failure that is not strict, a skipped module of them or a run in which
    none passed FAILS (#2625): any of those would leave the job green on nothing. The helper, and the
    app it imports, load only there."""
    if os.environ.get("BALANCE_TEST_POSTGRES_REQUIRED") != "1":
        return
    from tests import postgres_database

    postgres_database.register(config)


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """The controller removes the run's Alembic templates; a worker leaves them to it."""
    if getattr(session.config, "workerinput", None) is not None:
        return
    from tests import alembic_template

    alembic_template.remove_run_directory()


def pytest_unconfigure(config: pytest.Config) -> None:
    traveller = config.stash.get(_TRAVELLER_KEY, None)
    if traveller is not None:
        traveller.stop()


def pytest_report_header(config: pytest.Config) -> str | None:
    destination = config.getoption("--travel-to")
    return f"clock travelled to {destination} 12:00 Europe/Amsterdam (ticking)" if destination else None


def wall_clock_reason(mark: pytest.Mark, nodeid: str) -> str:
    """The clock a `wall_clock` mark names; a mark that names none stops the session."""
    reason = mark.args[0] if mark.args else mark.kwargs.get("reason")
    if not reason:
        raise pytest.UsageError(f"{nodeid}: @pytest.mark.wall_clock needs a reason: the clock the test reads")
    return str(reason)


@pytest.hookimpl(tryfirst=True)  # before `-m` deselects: every collected test is judged
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    _refuse_hidden_postgres_tests(items)
    travelling = bool(config.getoption("--travel-to"))
    for item in items:
        mark = item.get_closest_marker("wall_clock")
        if mark is None:
            continue
        reason = wall_clock_reason(mark, item.nodeid)
        if travelling:
            item.add_marker(pytest.mark.skip(reason=f"reads a clock --travel-to does not move: {reason}"))


class _ServiceLoopPolicy(asyncio.DefaultEventLoopPolicy):
    """Every loop the session makes is the one `balance.service` runs the app on (#2266).

    The unit starts uvicorn without `--loop`, so uvicorn picks its own ("auto"): uvloop, which
    `uvicorn[standard]` installs. pytest-asyncio's own default is the stdlib loop, so the suite
    tested a loop production never runs. A policy, not pytest-asyncio's `loop_factories` hook: the
    hook parametrizes the session runner at each test's loop scope, so every async test rebuilt it
    and the session fixtures (`setup_database`) with it. No test id changes;
    `tests/test_the_suite_runs_on_the_services_loop.py` fails when this and the unit disagree.
    """

    def new_event_loop(self) -> asyncio.AbstractEventLoop:
        return _service_loop_class()()


@functools.cache
def _service_loop_class() -> type[asyncio.AbstractEventLoop]:
    """The service's loop, with the suite's two nets on what it does without Python's (#2266).

    uvloop starts a process and connects a socket in libuv: `subprocess.Popen` and
    `socket.socket.connect` never run, so the host net (`_install_host_net`) and the network brake
    (`network_brake`) saw nothing, and it resolves a name past a test's patched `socket.getaddrinfo`.
    This subclass judges the same command line and the same address before uvloop acts, and its
    `getaddrinfo` asks `socket.getaddrinfo` (`create_connection` by name still resolves in libuv).
    `sock_connect` needs no net of its own: uvloop calls the socket's `connect`.
    """
    from uvicorn.loops.auto import auto_loop_factory

    probe = auto_loop_factory()()
    base = type(probe)
    probe.close()

    class GuardedServiceLoop(base):  # type: ignore[valid-type,misc]  # the class auto picks, known at run time
        async def subprocess_exec(self, protocol_factory, program, *args, **kwargs):
            argv = [os.fsdecode(program), *(os.fsdecode(a) for a in args)]  # `b"bash"` is bash too
            if (why := _host_command_refused(argv)) is not None:
                raise HostReachRefused(f"a test session tried to run {argv[:4]}: {why}")
            return await super().subprocess_exec(protocol_factory, program, *args, **kwargs)

        async def subprocess_shell(self, protocol_factory, cmd, **kwargs):
            if (why := _host_command_refused(["bash", "-c", os.fsdecode(cmd)])) is not None:
                raise HostReachRefused(f"a test session tried to run {os.fsdecode(cmd)[:80]!r}: {why}")
            return await super().subprocess_shell(protocol_factory, cmd, **kwargs)

        async def create_connection(self, protocol_factory, host=None, port=None, *args, **kwargs):
            if host is not None and kwargs.get("sock") is None:
                _brake_judge(_BRAKE_REFUSED[-1] if _BRAKE_REFUSED else [], str(host), port)
            return await super().create_connection(protocol_factory, host, port, *args, **kwargs)

        # uvloop resolves a name in libuv, past a test's patched `socket.getaddrinfo`; the stdlib
        # loop asks `socket.getaddrinfo` in its executor, and so does this one.
        async def getaddrinfo(self, host, port, *, family=0, type=0, proto=0, flags=0):
            return await self.run_in_executor(
                None, functools.partial(socket.getaddrinfo, host, port, family, type, proto, flags))

        async def getnameinfo(self, sockaddr, flags=0):
            return await self.run_in_executor(None, socket.getnameinfo, sockaddr, flags)

    return GuardedServiceLoop


def pytest_xdist_auto_num_workers(config: pytest.Config) -> int | None:
    """What `-n auto` (pyproject `addopts`) means: no workers for a run that names one or two files.

    Twenty worker starts cost more than such a run: `tests/test_fx.py` took 11.8 s under `-n auto`
    and 3.1 s in-process (28 September 2026). A directory, the whole suite, or three files and up
    keep xdist's own answer, one worker per core. A `--files-from` list counts as the files it names.
    """
    listed = _listed_names(config)
    if listed is not None:
        return 0 if len(listed) <= 2 else None
    named = [arg.split("::", 1)[0] for arg in config.args]
    here = config.invocation_params.dir
    if named and len(named) <= 2 and all((here / name).is_file() for name in named):
        return 0
    return None


# `--hypothesis-profile=nightly` (the nightly workflow): ten times the default number of examples,
# drawn afresh on every run, so the night tries what the gate's draw has not. The gate keeps the
# default profile and the mutation run keeps `ci`'s draw, which does not move (#1645).
hypothesis_settings.register_profile(
    "nightly", max_examples=1000, deadline=None, database=None, print_blob=True
)

# `--hypothesis-profile=mutmut` (mutmut's own pytest arguments, backend/pyproject.toml
# [tool.mutmut]): the `ci` draw without the shrink phase (#1789). Under a mutant, the first failing
# example has already killed it; shrinking that example on the database-backed properties took 90
# to 300 s, past mutmut's timeout, and mutmut counted the killed mutant as a timeout.
hypothesis_settings.register_profile(
    "mutmut",
    parent=hypothesis_settings.get_profile("ci"),
    phases=[phase for phase in Phase if phase is not Phase.shrink],
)


# ── In-memory test database ───────────────────────────────────────────────────

test_engine = create_async_engine(
    TEST_DATABASE_URL,
    connect_args={"check_same_thread": False},
)


@event.listens_for(test_engine.sync_engine, "connect")
def _configure_test_sqlite(dbapi_conn, _connection_record):
    cursor = dbapi_conn.cursor()
    cursor.execute("PRAGMA foreign_keys = ON")
    cursor.close()
    register_unicode_lower(dbapi_conn)


TestAsyncSessionLocal = async_sessionmaker(
    bind=test_engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
    autocommit=False,
)


# ── The demo's databases in a forked child (#2475) ────────────────────────────
# demo_data keeps each demo household's in-memory database for the life of the process: an aiosqlite
# engine on a StaticPool, one connection served by one worker thread. mutmut runs this suite once for
# its stats (which builds them) and forks one child per mutant; a thread does not survive fork, so the
# child's first demo query never returned, and every mutant whose run reached a demo test was
# reported "timeout" whatever it did: a full timeout each, and a survivor counted as caught. The child
# forgets them and builds its own on first use. The inherited ones are kept, never closed: closing
# one waits on the parent's thread. `test_the_demo_answers_in_a_forked_child.py` forks to prove it.
_INHERITED_DEMO_ENGINES: list[object] = []


def _forget_the_demo_databases() -> None:
    _INHERITED_DEMO_ENGINES.append((demo_data._demo_sessionmaker, dict(demo_data._other_sessionmakers)))
    demo_data._demo_sessionmaker = None
    demo_data._other_sessionmakers.clear()


_DEFAULT_CATEGORIES: list[dict[str, object]] = [
    {
        # THE INCOME ROOT, and the parenting below it. The shipped tree is two levels — migration
        # 021 and the slim-taxonomy migration hang cat_salary / cat_income_other / cat_buitengewoon
        # under cat_income — and this seed was FLAT, because tests build the schema with
        # `create_all` and never run a migration. Anything reasoning about the hierarchy was
        # therefore reasoning about a tree the product does not ship. Only the income subtree is
        # parented here, which is the part this round reads; the rest of the tree is still flat and
        # that gap is reported rather than quietly widened.
        "id": "cat_income",
        "name": "Inkomsten",
        "color": "#22c55e",
        "monthly_budget": 0.0,
        "icon": "trending-up",
        "is_system": True,
    },
    {
        "id": "cat_uncategorized",
        "name": "Ongecategoriseerd",
        "color": "#71717a",
        "monthly_budget": 0.0,
        "icon": "help-circle",
        "is_system": True,
    },
    {
        "id": "cat_internal",
        "name": "Interne Overboeking",
        "color": "#71717a",
        "monthly_budget": 0.0,
        "icon": "arrow-left-right",
        "is_system": True,
    },
    {
        "id": "cat_salary",
        "name": "Salaris",
        "color": "#10b981",
        "monthly_budget": 0.0,
        "icon": "briefcase",
        "is_system": False,
        "parent_id": "cat_income",
    },
    {
        "id": "cat_groceries",
        "name": "Boodschappen",
        "color": "#f59e0b",
        "monthly_budget": 400.0,
        "icon": "shopping-cart",
        "is_system": False,
    },
    {
        "id": "cat_fixed_costs",
        "name": "Vaste Lasten",
        "color": "#3b82f6",
        "monthly_budget": 1500.0,
        "icon": "home",
        "is_system": False,
    },
    {
        "id": "cat_transport",
        "name": "Auto & Transport",
        "color": "#8b5cf6",
        "monthly_budget": 200.0,
        "icon": "car",
        "is_system": False,
    },
    {
        "id": "cat_dining",
        "name": "Eten & Drinken",
        "color": "#f97316",
        "monthly_budget": 150.0,
        "icon": "utensils",
        "is_system": False,
    },
    {
        "id": "cat_health",
        "name": "Zorg & Gezondheid",
        "color": "#14b8a6",
        "monthly_budget": 100.0,
        "icon": "heart-pulse",
        "is_system": False,
    },
    {
        "id": "cat_entertainment",
        "name": "Ontspanning",
        "color": "#ec4899",
        "monthly_budget": 100.0,
        "icon": "tv",
        "is_system": False,
    },
    {
        "id": "cat_savings",
        "name": "Sparen",
        "color": "#10b981",
        "monthly_budget": 0.0,
        "icon": "piggy-bank",
        "is_system": False,
    },
    {
        "id": "cat_income_other",
        "name": "Overige Inkomsten",
        "color": "#22c55e",
        "monthly_budget": 0.0,
        "icon": "trending-up",
        "is_system": True,
        "parent_id": "cat_income",
    },
    {
        "id": "cat_shopping",
        "name": "Online Shoppen",
        "color": "#a855f7",
        "monthly_budget": 100.0,
        "icon": "shopping-bag",
        "is_system": False,
    },
    {
        "id": "cat_home",
        "name": "Huis & Tuin",
        "color": "#0ea5e9",
        "monthly_budget": 100.0,
        "icon": "hammer",
        "is_system": False,
    },
    {
        "id": "cat_personal_care",
        "name": "Persoonlijke Verzorging",
        "color": "#f43f5e",
        "monthly_budget": 50.0,
        "icon": "scissors",
        "is_system": False,
    },
    {
        "id": "cat_cash",
        "name": "Geldopname",
        "color": "#a3a3a3",
        "monthly_budget": 0.0,
        "icon": "banknote",
        "is_system": False,
    },
    {
        "id": "cat_housing",
        "name": "Huur & Hypotheek",
        "color": "#0369a1",
        "monthly_budget": 0.0,
        "icon": "building",
        "is_system": False,
    },
    {
        "id": "cat_education",
        "name": "Onderwijs",
        "color": "#7c3aed",
        "monthly_budget": 0.0,
        "icon": "graduation-cap",
        "is_system": False,
    },
    {
        "id": "cat_travel",
        "name": "Reizen & Vakantie",
        "color": "#0891b2",
        "monthly_budget": 0.0,
        "icon": "plane",
        "is_system": False,
    },
    {
        "id": "cat_sport",
        "name": "Sport & Fitness",
        "color": "#16a34a",
        "monthly_budget": 0.0,
        "icon": "dumbbell",
        "is_system": False,
    },
]


# The tables a test's reset empties, children before parents (foreign keys are on). `categories`
# comes last and is always emptied and refilled with the defaults below.
_RESET_TABLES = (
    "budget_envelope_postings",
    "budget_envelopes",
    "transaction_attachments",
    "subscription_profiles",
    "recurring_tab_overrides",
    "transactions",
    "import_runs",
    "rules",
    "activity_events",
    "net_worth_snapshots",
    "net_worth_milestones",
    "founding_surveys",
    "exchange_rates",
    "exchange_rate_history",
    "city_coordinates",
    "investments",
    "investment_snapshots",
    "manual_asset_valuations",
    "manual_assets",
    "assistant_messages",
    "assistant_conversations",
    "assistant_memory",
    "crypto_wallets",
    "push_subscriptions",
    "notification_channels",
    "dashboard_alert_acknowledgements",
    "enable_banking_session_accounts",
    "enable_banking_sessions",
    "report_subscription_dispatches",
    "report_subscription_recipients",
    "report_subscriptions",
    "report_archives",
    "report_runs",
    "report_template_versions",
    "report_templates",
    "categorization_feedback",
    "categorization_decisions",
    "model_training_runs",
    "categorization_policy_versions",
    "account_balance_adjustments",
    "account_balance_snapshots",
    "account_hide_periods",
    "accounts",
    "category_memory",
    "merchant_aliases",
    "merchants",
    "auth_password_reset_tokens",
    "auth_webauthn_challenges",
    "auth_webauthn_credentials",
    "auth_recovery_codes",
    "auth_sessions",
    "login_audit",
    "auth_users",
    "api_keys",
    "app_settings",
    # The question round and what was closed live here (#1310): a test that closes a question must
    # not leave it closed for the next one.
    "reader_preferences",
    "waitlist_signups",
    "waitlist_unsubscribes",
)

# One statement names the tables that hold a row. Each DELETE is a round trip through aiosqlite's
# worker thread, and most tests leave all but a few of these tables empty, so asking first and
# emptying only those turns ~57 round trips per test into a handful. Emptying a table that is
# already empty changes nothing, and nothing a DELETE fires can fill one: cascades only remove rows
# and set keys to NULL, and the schema's triggers (app/models/money_minor_triggers.py) only UPDATE.
_NON_EMPTY_TABLES_SQL = " UNION ALL ".join(
    f"SELECT '{table}' WHERE EXISTS (SELECT 1 FROM {table})"  # noqa: S608 — names from _RESET_TABLES
    for table in _RESET_TABLES
)


async def _reset_database(session: AsyncSession) -> None:
    # Hard reset between tests because many routes call commit().
    non_empty = set((await session.execute(text(_NON_EMPTY_TABLES_SQL))).scalars())
    for table in _RESET_TABLES:
        if table in non_empty:
            await session.execute(text(f"DELETE FROM {table}"))  # noqa: S608 — names from _RESET_TABLES
    await session.execute(text("DELETE FROM categories"))
    # A Core insert passes no ORM listener, so `kind` (#1042) is set here the way the listener
    # would: income for `cat_income` and what hangs under it.
    await session.execute(
        insert(Category),
        [
            {**row, "kind": "income" if "cat_income" in (row["id"], row.get("parent_id")) else "expense"}
            for row in _DEFAULT_CATEGORIES
        ],
    )
    await session.commit()
    _TEST_SESSION_FILE.write_text("[]")
    # Clear process-level caches that could bleed between tests.
    from app.services.recurring_expenses import invalidate_recurring_cache
    invalidate_recurring_cache()
    # Assistant guardrails keep module-level rate/daily counters; reset them so
    # accumulated calls across tests can't trip the per-minute or per-day limits.
    from app.api.v1.endpoints import assistant as assistant_endpoints
    assistant_endpoints._chat_rate_history.clear()
    assistant_endpoints._daily_date = None
    assistant_endpoints._daily_count = 0
    # The copilot digest keeps its own separate daily budget (and a prose cache).
    from app.services import copilot_digest as _copilot_digest
    _copilot_digest._daily_date = None
    _copilot_digest._daily_count = 0
    _copilot_digest._PROSE_CACHE.clear()
    # The Insights explanation spends the digest's budget and keeps a cache of its own.
    from app.services import insight_why as _insight_why
    _insight_why._CACHE.clear()
    # Headless report-render sessions are an in-memory single-use store; clear between tests.
    from app.services.report_render_session import reset_render_sessions
    reset_render_sessions()
    # The DB-backed settings overlay is a module-global; clear it so a setting
    # written in one test cannot bleed into the next.
    from app.core.config import apply_db_overrides
    apply_db_overrides({})


# ── Fixtures ──────────────────────────────────────────────────────────────────


@pytest.fixture(scope="session", autouse=True)
def _ml_model_stays_out_of_the_repo(tmp_path_factory: pytest.TempPathFactory) -> None:
    """A test run may not write a trained model into the working tree.

    ``_ModelCache.model_path`` is derived from ``DATABASE_URL``: the model is stored beside
    the database. Under tests the URL is ``:memory:``, so ``Path(":memory:").parent`` is ``.`` and
    the model lands in whatever directory pytest was started from — ``backend/``.

    Measured on 14 August: a full run left a 10 MB ``backend/categorization_model.pkl`` there, and
    the NEXT run loaded it and answered differently. Two categorisation tests failed on their own
    assertions while the code under test had not changed by a line — the suite had trained itself
    an opinion and then graded itself against it. The file was also untracked and unignored, one
    ``git add -A`` from a 10 MB binary in a repository that is going public — the same shape as the
    42 MB database of 13 August, one directory up from where that inversion was applied.

    So the path moves to a temporary directory for the session. The ignore rule in ``.gitignore``
    is the backstop; this is the fix, because an artefact that is never written cannot be
    committed, cannot leak into the next run, and cannot be forgotten about.
    """
    from app.services import categorization_ml

    target = tmp_path_factory.mktemp("ml-model") / "categorization_model.pkl"
    categorization_ml._ModelCache.model_path = lambda _self: target


@pytest.fixture(autouse=True)
def _no_frontend_for_the_period_label(monkeypatch: pytest.MonkeyPatch) -> None:
    """The suite reaches no frontend for a window's label.

    A scheduled send asks the frontend to write its window (`fetch_period_label`) — over
    loopback, to whatever holds :3000, which on a developer's box is the LIVE app. A dispatcher
    test that stubs the render and the mail would still make that one request. Stubbed to the
    "cannot answer" branch here; a test about the label itself patches its own answer over this.
    A scheduled workbook asks for its words the same way (`fetch_workbook_words`, #1790), and is
    stubbed the same way. So is `fetch_period_words`, the one under the label that the dispatcher
    also calls itself: three report tests reached it unstubbed (#1793). A test of a fetch itself
    imports the function by name, so it keeps the real one.
    """
    from app.services import report_pdf_renderer

    async def _cannot_answer(**_kwargs: object) -> None:
        return None

    monkeypatch.setattr(report_pdf_renderer, "fetch_period_label", _cannot_answer)
    monkeypatch.setattr(report_pdf_renderer, "fetch_period_words", _cannot_answer)
    monkeypatch.setattr(report_pdf_renderer, "fetch_workbook_words", _cannot_answer)


@pytest.fixture(autouse=True)
def _no_recurring_answer_from_another_test() -> None:
    """Every test starts without the recurring detector's answers of the tests before it.

    `recurring_expenses._recurring_cache` is a module-level memo; it was keyed on the day, the
    window and the scope alone, and a test with a database of its own read what an earlier test in
    the same worker had left for its day (`_reset_database` empties it only for a test that takes
    `db_session`). It is keyed on the engine, its address and the base as well since #1849, and
    this still empties it, as the same engine can be handed another ledger between two tests. The American demo's walk (`test_the_american_demo_shows_no_euro.py`, its
    clock at noon of 1 October 2026) went red on the day itself, once in three full runs: its Safe
    to spend was withheld for another ledger's bill that had no rate ("No EUR rate for USD" in that
    run; run after `test_recurring_expenses_parity.py` in one process it is "No EUR rate for GBP"
    every time, the same leak with another ledger's bill). Which earlier test left the dollar bill
    was not found. `test_a_test_starts_without_the_recurring_answers_of_another.py` holds it.
    """
    from app.services.recurring_expenses import invalidate_recurring_cache

    invalidate_recurring_cache()


#: The ports the running app listens on, on this box and on a developer's: the live frontend and
#: backend, the demo, and the design scratch pair. A test reaches none of them, loopback or not.
LIVE_APP_PORTS = frozenset({3000, 3001, 3010, 8000, 8010})


class NetworkBrakeError(ConnectionRefusedError):
    """A test tried to reach a host beyond this box, or one of the running app's ports."""


#: The running test's list of refused connects, for a connect the brake's socket patch cannot see.
_BRAKE_REFUSED: list[list[str]] = []


def _brake_judge(refused: list[str], host: str, port: object) -> None:
    """Refuse and record a connect beyond this box or to an app port; a port that is no number too."""
    try:
        local = ipaddress.ip_address(host.split("%", 1)[0]).is_loopback
    except ValueError:
        local = host == "localhost"
    try:
        number = int(port)  # type: ignore[call-overload]  # whatever the caller passed as the port
    except (TypeError, ValueError):
        number = None
    if local and number is not None and number not in LIVE_APP_PORTS:
        return
    refused.append(f"{host}:{port}")
    raise NetworkBrakeError(f"the test suite reaches no host but this one, and no app port: {host}:{port}")


@pytest.fixture(autouse=True)
def network_brake(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """The suite reaches no host but this one, and none of the running app's ports (#1793).

    A test on old code once sent a real request to a bank's API: nothing in the suite stopped a
    socket from leaving the box. Every IPv4/IPv6 TCP connect goes through this: loopback on any
    other port passes (a test's own server), anything else is refused on the spot AND recorded, and
    the test fails at teardown when something was recorded, because the code under test often
    catches a refused connection and carries on as "could not reach it". A test about the brake
    takes the list and empties it. Not covered: a subprocess, which has its own sockets, and UDP,
    whose connect sends nothing (`_own_lan_address` learns the box's address that way). The
    service's loop connects in libuv, past this patch; `_service_loop_class` judges those here too.
    """
    refused: list[str] = []
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex

    def _check(sock: socket.socket, address: object) -> None:
        if (
            sock.family not in (socket.AF_INET, socket.AF_INET6)
            or sock.type != socket.SOCK_STREAM
            or not isinstance(address, tuple)
        ):
            return
        _brake_judge(refused, str(address[0]), int(address[1]))

    def connect(self: socket.socket, address: object) -> None:
        _check(self, address)
        real_connect(self, address)  # type: ignore[arg-type]  # the address as the caller gave it

    def connect_ex(self: socket.socket, address: object) -> int:
        _check(self, address)
        return real_connect_ex(self, address)  # type: ignore[arg-type]  # the address as the caller gave it

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    _BRAKE_REFUSED.append(refused)
    try:
        yield refused
    finally:
        _BRAKE_REFUSED.pop()
    assert not refused, f"a test reached beyond this box or an app port: {refused}"


@pytest_asyncio.fixture(scope="session")
async def setup_database() -> AsyncGenerator[None, None]:
    """Create all tables once per test session."""
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await test_engine.dispose()


@pytest_asyncio.fixture
async def db_session(setup_database: None) -> AsyncGenerator[AsyncSession, None]:
    """Yield a test session that is rolled back after each test."""
    async with TestAsyncSessionLocal() as session:
        await _reset_database(session)
        yield session
        await session.rollback()


@pytest_asyncio.fixture
async def fresh_installation(db_session: AsyncSession) -> AsyncSession:
    """The default categories as a new installation holds them, without the budgets migration
    b3f6d21c8a47 clears: a budget fixes the base (#1999), so a test of the first start needs none."""
    await db_session.execute(text("UPDATE categories SET monthly_budget = 0"))
    await db_session.commit()
    return db_session


#: The dollar's quote in the tests that run on both bases: 1.25 dollars to the euro, so one dollar
#: is exactly 0.8 euro and a figure converted either way lands on the cent (plan #1811, point 5).
USD_QUOTE = Decimal("1.25")
#: The same quote as the float rate the unconverted code holds (`fx.load_rates`: euros per dollar).
USD_RATE = 1.0 / float(USD_QUOTE)


class BaseCurrency(str):
    """The installation's base currency in a test that runs twice, once with EUR as the base and
    once with USD (#1849, plan #1811, point 5). It IS the code (a `str`), so a test can pass it where
    a currency goes, and it carries what a test needs to compare the two bases."""

    @property
    def code(self) -> str:
        return str(self)

    @property
    def rates(self) -> dict[str, float]:
        """The rates an unconverted caller holds (`fx.load_rates`): euros per unit."""
        return {"EUR": 1.0, "USD": USD_RATE}

    @property
    def quotes(self) -> dict[str, Decimal]:
        """The quotes the exact code converts with (`fx.load_quotes`): units per euro, the euro's 1."""
        return {"EUR": Decimal(1), "USD": USD_QUOTE}

    @property
    def conversion(self) -> Conversion:
        """What `exact_figures.conversion` reads from a test database that holds the dollar's quote
        (`USD_QUOTE`) and no coin: this base, `quotes` and no prices. A test on both bases passes it
        where the exact functions take a conversion: `fx.to_base(amount, *base_currency.conversion)`."""
        from app.services.exact_figures import Conversion

        return Conversion(self.code, self.quotes, {})

    def of(self, eur: float) -> float:
        """`eur`, the figure the euro base gives, converted once into this base."""
        from app.core.money import from_float
        from app.services import fx

        converted = fx.to_base(from_float(eur, "EUR"), self.code, {"USD": USD_QUOTE})
        assert converted is not None
        return float(converted.amount)


@pytest_asyncio.fixture(params=["EUR", "USD"])
async def base_currency(request: pytest.FixtureRequest, db_session: AsyncSession) -> BaseCurrency:
    """Runs a test with EUR as the base and again with USD: the `BASE_CURRENCY` row #1847 made and
    `fx.get_base_currency` reads, committed so every session of the test sees it. The test seeds the
    quotes its figures convert at, the base's own included (`USD_RATE` where it needs it);
    `BaseCurrency.of` says what a euro figure is in the base, and `.quotes` and `.conversion` are
    what the exact functions take."""
    from app.models.app_setting import AppSetting

    db_session.add(AppSetting(key="BASE_CURRENCY", value=request.param))
    await db_session.commit()
    return BaseCurrency(request.param)


@pytest.fixture
def own_session(setup_database: None, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Make the code that opens its OWN session read the test database.

    WHY ANY OF THIS IS NEEDED. The suite binds the app to its test database through
    `app.dependency_overrides[get_db]`, so an endpoint is covered. Thirty-odd places do not go
    through that door: every scheduled job in `main.py`, the background rematch in `accounts`, the
    sync runner, the retrain after a bulk edit and both receipt-OCR entry points call
    `AsyncSessionLocal()` themselves. `TEST_DATABASE_URL` is `:memory:`, and a second factory on a
    memory URL is a second, EMPTY database — so a test that calls one of those got `no such table`
    rather than an answer, and most of them catch broadly enough to turn that into a pass.

    WHY IT LIVES HERE. Two files worked this out independently — `test_the_close_nobody_presses.py`
    (the month close) and `test_job_arming_reads_the_database.py` (after the arming check shipped
    reading a column that does not exist, with no test able to say so). A technique rediscovered
    twice is one that will be rediscovered a third time or not at all; nineteen scheduled jobs
    currently have no test that runs them, and this is what stood between them and a normal one.

    Both import shapes are covered: modules that did `from app.core.database import
    AsyncSessionLocal` at import time hold their own reference, and the ones that import it inside
    a function read it from `app.core.database` when they run.
    """
    import app.core.database as database_module

    real = database_module.AsyncSessionLocal
    patched = 0
    for module in list(sys.modules.values()):
        if module is None:
            continue
        if getattr(module, "AsyncSessionLocal", None) is real:
            monkeypatch.setattr(module, "AsyncSessionLocal", TestAsyncSessionLocal)
            patched += 1
    # A fixture that quietly patches nothing is the defect this exists because of: it would leave
    # every test that requests it measuring an empty database and passing.
    assert patched, "own_session patched nothing — has AsyncSessionLocal moved or been renamed?"
    yield
    # A module first imported DURING the test (a router the app loads at its first request) took the
    # test's factory at its import: monkeypatch never set it there and does not put it back, and every
    # later test in this process that swaps the real one passes that module by.
    for module in list(sys.modules.values()):
        if module is not None and getattr(module, "AsyncSessionLocal", None) is TestAsyncSessionLocal:
            module.AsyncSessionLocal = real


@pytest_asyncio.fixture
async def client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    """Async HTTP client with the test database injected via dependency override."""
    from app.api.v1.endpoints import auth as auth_endpoints
    from app.api.v1.endpoints.transactions import _invalidate_duplicate_cache
    _invalidate_duplicate_cache()
    # The login brake is module-level and every test client is the same address. Since #1614
    # `/setup/confirm` spends from it (and `/setup` once an account exists), so a test that
    # filled it must not answer the next one's setup with a 429.
    auth_endpoints._login_history.clear()

    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_overlay_db] = override_get_db

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as ac:
        yield ac

    app.dependency_overrides.clear()

# The chaos fixture is inert unless BALANCE_CHAOS_SKIP_COMMITS=1 — see skip_commit_chaos.
from tests.skip_commit_chaos import _force_every_best_effort_commit_to_skip  # noqa: E402,F401

# ── THE NET UNDER THE SANDBOX ─────────────────────────────────────────────────────────────────
# The sandbox above covers the paths settings resolve. This covers what it cannot: a fixture that
# forgets, a constant nobody moved, a test that sets a real path on purpose — named at the end of
# every worker's session rather than found weeks later by whoever the service could not prune it
# for. It watched two named paths, `backend/data/` and `backend/.env`, until 15 September 2026,
# when #1098's applyscript left `tests/fixtures/test_eb_session_runtime.json.imported-<stamp>`
# in the tree and nothing said so: a list of paths is not a rule. Two rules now, one net:
#
#   A  THE TREE AS GIT SEES IT is the same after the session as before. `git status --porcelain
#      --untracked-files=all` is taken at import and again at the end; every line that appears or
#      vanishes is a write. Ignored paths (the build outputs, the caches) are invisible to it by
#      construction, which is the point — and its blind spot: an ignored path is where the
#      per-worker session file used to hide. Whole worktree, no list.
#   B  UNDER `backend/`, every FILE this user created or modified since the session began — the
#      shape that finds a write in an ignored place. Files, not directories, outside `data/`: a
#      fresh clone creates `__pycache__` under every package at collection, which bumps the
#      parent's mtime and would name `backend/tests/` on every CI run. Under `data/` directories
#      count too, as before: a root-owned directory is exactly what the service cannot prune.
#      Left out, each measured or the interpreter's own: the tool caches (`__pycache__`,
#      `.pytest_cache`, `.hypothesis`, `.mypy_cache`, `.ruff_cache`, `.coverage*` — the whole
#      suite under `-n 8 --cov` touched the first four and nothing else, measured 15 September),
#      `.venv`, `data/logs/` and the database's own files (the service's).
#
# Owned-by-me and modified-since-start, on purpose: on the development box the live service
# writes under data/ as `balance` all day and must not be counted. What this newly asks of the
# developer: do not edit backend/ while a suite runs — an edit in that window is named as a
# write, which is true, and the message says whose.
_BACKEND_DIR = Path(__file__).resolve().parents[1]
_SERVICE_OWN = ("logs",)
_TOOL_CACHES = frozenset({"__pycache__", ".pytest_cache", ".hypothesis", ".mypy_cache", ".ruff_cache", ".venv"})
# A TOOL'S OWN FILE, not a test's leftover (#1369). mutmut runs this suite inside its copy of the
# backend (`mutants/`, gitignored) and its pytest plugin writes the stats there; this net named that
# file, failed mutmut's clean run, and so no mutation run could start at all.
# The same net then killed every mutant. mutmut forks each mutant's run from one pytest it warmed
# up once, so `_SESSION_STARTED` predates everything it writes afterwards, and after every mutant
# it rewrites its verdicts in `<module>.py.meta` beside the mutated module (and its debug log, when
# `debug` is on). This net named those files at teardown, pytest exited 1, and mutmut counts exit 1
# as "killed". Read back from the verdict files of the run of 24 September 2026: 903 of 903
# killed, every exit code 1, and 901 of the 903 runs at least as long as the settle in
# `_written_by_this_session`, which only a run that found a file pays.
_TOOL_FILES = frozenset({"mutmut-stats.json", "mutmut-debug.log"})
_TOOL_SUFFIXES = (".py.meta",)
_DB_SUFFIXES = frozenset({".db", ".db-wal", ".db-shm"})


def written_under(root: Path, *, since: float, uid: int) -> list[str]:
    """Rule B, pure so `test_no_test_writes_the_tree.py` can aim it at a tree of its own."""
    out: list[str] = []
    data = root / "data"
    for dirpath, dirnames, filenames in os.walk(root):
        here = Path(dirpath)
        dirnames[:] = [
            d for d in dirnames
            if d not in _TOOL_CACHES and not (here == data and d in _SERVICE_OWN)
        ]
        in_data = here == data or data in here.parents
        for name in [*filenames, *(dirnames if in_data else [])]:
            path = here / name
            if (
                path.suffix in _DB_SUFFIXES
                or name.startswith(".coverage")
                or name in _TOOL_FILES
                or name.endswith(_TOOL_SUFFIXES)
            ):
                continue
            try:
                st = path.lstat()
            except OSError:
                continue
            if st.st_uid == uid and st.st_mtime >= since:
                out.append(str(path))
    return sorted(out)


def tree_changes(before: set[str], after: set[str]) -> list[str]:
    """Rule A: the git-status lines that appeared or vanished between the two snapshots."""
    return sorted(before ^ after)


def _written_by_this_session(settle: float = 1.5) -> list[str]:
    """Files under backend/ this session wrote — and, of those, the ones still there a moment later.

    SAME SECOND LOOK AS RULE A, and it turned out to need it more. `test_no_test_writes_the_tree.py`
    writes a real path under `tests/fixtures/` on purpose, to prove this scan names it, and deletes
    it two lines on. Every other xdist worker's teardown scans the same directory during those two
    lines — and so does the CHILD pytest run that `test_travel_to_option.py` spawns, which starts,
    collects, runs and tears down inside a second. Measured 18 September 2026: that child failed on
    `test_eb_session_runtime.json.imported-20260915T112610Z`, a file already gone by the time the
    message was printed, and took the whole gate red with it.

    A file a test forgot to clean up is still on disk; a file a test is holding for two lines is
    not. So the answer is filtered by existence after a settle, which suppresses nothing by name and
    keeps every real leftover. The settle is a parameter for the same reason it is one on
    `_still_there`: making the case for this must not itself hold a path in the shared tree.
    """
    written = written_under(_BACKEND_DIR, since=_SESSION_STARTED, uid=os.getuid())
    if not written:
        return []
    _clock.sleep(settle)
    return [path for path in written if Path(path).exists()]


@pytest.fixture(autouse=True)
def _constants_in_the_sandbox(monkeypatch: pytest.MonkeyPatch) -> None:
    """The two directory CONSTANTS, per test — the part of the sandbox settings cannot carry.

    `ATTACHMENTS_DIR` and `CERTS_DIR` are module-level in `core/config.py` and imported by name, so
    an environment variable reaches neither; the attachment upload wrote into the real
    `data/attachments/` and CI's net caught the directory being created (PR #1152, shard 3/4).
    Every module that imported either name gets the sandbox copy; a test that sets its own path
    afterwards wins, because its `monkeypatch` call runs after this fixture.
    """
    import app.api.v1.endpoints.attachments as attachments_endpoint
    import app.api.v1.endpoints.system as system_endpoint
    import app.models.transaction_attachment as attachment_model
    import app.services.local_files as local_files

    # The attachment code stores paths RELATIVE to BASE_DIR, so the sandbox has to be a BASE_DIR
    # of its own for those three modules, with the two attachment roots under it as in the install.
    for module in (attachments_endpoint, attachment_model, local_files):
        monkeypatch.setattr(module, "BASE_DIR", _SANDBOX, raising=False)
        monkeypatch.setattr(module, "ATTACHMENTS_DIR", _SANDBOX / "data" / "attachments", raising=False)
        monkeypatch.setattr(module, "LEGACY_ATTACHMENTS_DIR", _SANDBOX / "storage" / "attachments", raising=False)
    for module in (system_endpoint, local_files):
        monkeypatch.setattr(module, "CERTS_DIR", _SANDBOX / "data" / "certs", raising=False)
        monkeypatch.setattr(module, "LEGACY_CERTS_DIR", _SANDBOX / "certs", raising=False)
    # Where an import's files wait for its task (#1541), resolved from `data_dir()` at import time.
    import app.services.import_task as import_task

    monkeypatch.setattr(import_task, "UPLOAD_ROOT", _SANDBOX / "data" / "import-uploads")


@pytest.fixture(autouse=True)
def _no_sync_note_outlives_its_test() -> Iterator[None]:
    """A sync's per-account notes are process memory (`sync_service._account_errors`, #1399), kept
    until the next sync reserves the slot. A test that ended with one left it for the next test on
    the same worker, and an alerts test there counted a sync alert it never caused — whether that
    happened depended on how xdist spread the files over its workers."""
    yield
    from app.services import sync_service

    sync_service._account_errors.clear()


@pytest.fixture(autouse=True)
def _no_wrong_password_count_outlives_its_test() -> None:
    """Every test client is one address, so wrong passwords a test left counted against it (#2124)
    would answer a later test's sign-in with a 429."""
    from app.api.v1.endpoints import auth as auth_endpoints

    auth_endpoints._failed_passwords.clear()
    auth_endpoints._start_the_installation_count_again()
    auth_endpoints._sign_ins_in_flight.clear()
    auth_endpoints._device_attempts.clear()


# Argon2id at the library's defaults (t=3, 64 MiB, p=4) is ~75 ms a hash or verification on the dev
# box, and the suite made 3,304 hashes and 796 verifications: 358 s of its ~2,900 s of test time
# (#2309), a recovery-code set alone being ten hashes. Argon2's work is set by its parameters and
# nothing else, so the same Argon2id at the smallest parameters runs the very same code paths —
# hash, verify, mismatch, a malformed hash, a stale hash's rehash — in a tenth of a millisecond.
# A test that measures Argon2 itself, its parameters or its cost, carries `real_argon2` and gets the
# app's own hasher.
_CHEAP_ARGON2 = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)


@pytest.fixture(autouse=True)
def _argon2_at_its_cheapest(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    if request.node.get_closest_marker("real_argon2") is not None:
        return
    from app.core import security

    monkeypatch.setattr(security, "_password_hasher", _CHEAP_ARGON2)
    monkeypatch.setattr(security, "_HASH_OF_NO_PASSWORD", security._hash_of_no_password())


# A batched job (the curated seed, the places, the OSM retirement) commits every quarter second
# and then pauses 0.15 s so a second writer polling SQLite's lock gets in (#2189): 70 s of the
# suite's sleeping, nearly all of it in tests that run no second writer, where nothing can take the
# turn. The commit still happens and the event loop is still given up (`asyncio.sleep(0)`); only
# the wait goes. A test with a second writer that needs the gap carries `real_give_way`.
@pytest.fixture(autouse=True)
def _no_pause_without_a_second_writer(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    if request.node.get_closest_marker("real_give_way") is not None:
        return
    from app.core import write_turn

    monkeypatch.setattr(write_turn, "GIVE_WAY_SECONDS", 0)


@pytest.fixture(autouse=True)
def _the_boxs_disk_is_not_under_test(monkeypatch: pytest.MonkeyPatch) -> None:
    """`detect_alerts` reads the host's disk for `low_disk`, so on 29 September 2026, with the box
    92% full beside a build run's clones, two acknowledgement tests met a real alert they never
    caused. Every test sees a disk with room; a test that measures the disk patches its own."""
    from collections import namedtuple

    from app.services import disk_space

    usage = namedtuple("usage", "total used free")
    roomy = usage(100 * disk_space.GIB, 10 * disk_space.GIB, 90 * disk_space.GIB)
    monkeypatch.setattr(disk_space.shutil, "disk_usage", lambda _path: roomy)


@pytest.fixture(autouse=True)
def _no_background_count_beside_the_test(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test schedules the background double-import count (#1784).

    Every sync, import, merge and repair calls `_invalidate_duplicate_cache`, which schedules
    `duplicate_import.warm_count`: it wakes after two seconds and opens a session of its own. Under
    `own_session` that session sits on the suite's one in-memory connection, inside whatever the
    running test has not committed, and closing it rolls that back — with the wait cut to 0.1 s a
    sync-route test lost the rows its sync had just written. The test that measures the count
    itself awaits `warm_count` directly, which this leaves alone.
    """
    from app.services import duplicate_import

    monkeypatch.setattr(duplicate_import, "schedule_warm_count", lambda: None)


@pytest.fixture(autouse=True)
def _no_test_reaches_the_host(monkeypatch: pytest.MonkeyPatch) -> None:
    """The two handlers that reach the machine cannot, for any test; a test that wants one
    patches over this and says so.

    MEASURED, 14 September 2026, on the development box. A new test called `POST /system/restart`
    and `POST /system/update/apply` with the default settings and no mock — the point of the test
    was the 404 with OPERATOR_ACTIONS off, so the default half was never meant to run the
    handlers. It did: `sudo systemctl restart balance.service` restarted the LIVE backend, and
    `systemd-run` launched `apply_update.sh` as root, which wrote a root-owned pre-update copy of
    the live database, failed at `git pull`, and restarted both services again on its way out.
    The existing restart test mocks `_do_restart` itself, which is a convention a new test has to
    know; this fixture is the mechanism. `_do_restart` is replaced by a function that fails the
    test loudly. `_UPDATE_SCRIPT` moves into the sandbox, where there is no script: the route
    answers 503 and `_run_update` returns at its own "script not found" check — the function
    itself stays real, because `test_update_user_session.py` calls it directly with the
    subprocess launch mocked. `_UPDATE_STATUS_FILE` moves too: the status route read, and the
    launched script overwrote, the real `data/update_status.json`.
    """
    import app.api.v1.endpoints.system as system_endpoint

    def _refused(*_a: object, **_k: object) -> None:
        raise AssertionError("a test reached the host: patch `_do_restart` in the test that means to")

    monkeypatch.setattr(system_endpoint, "_do_restart", _refused)
    monkeypatch.setattr(system_endpoint, "_UPDATE_SCRIPT", _SANDBOX / "scripts" / "apply_update.sh")
    monkeypatch.setattr(system_endpoint, "_UPDATE_STATUS_FILE", _SANDBOX / "data" / "update_status.json")


@pytest.fixture
def backup_folders_in_tmp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The data folder is the test's own (#2081). `backup_cipher.backup_folders` adds
    `data_dir()/backups` to every wipe, seal and re-wrap, and the suite sets no BALANCE_DATA_DIR,
    so the start's wipe and seal under test acted on the checkout's own copies: run as root in the
    live checkout, they encrypted its pre-update copy under the suite's key and deleted a copy in
    flight. Every folder `backup_folders` hands out during the test is held to `tmp_path`."""
    from app.services import backup_cipher

    monkeypatch.setenv("BALANCE_DATA_DIR", str(tmp_path / "data"))
    real = backup_cipher.backup_folders
    reached: list[Path] = []

    def _recorded(database_dir: Path) -> list[Path]:
        folders = real(database_dir)
        reached.extend(folders)
        return folders

    monkeypatch.setattr(backup_cipher, "backup_folders", _recorded)
    yield
    outside = [folder for folder in reached if not folder.resolve().is_relative_to(tmp_path.resolve())]
    assert not outside, f"backup_folders reached past the test's folder: {outside}"


def _still_there(
    moved: list[str], settle: float = 1.5, before: set[str] | None = None
) -> list[str]:
    """Of the lines that moved, the ones a SECOND look still finds.

    A LEFTOVER IS BY DEFINITION STILL THERE, and that is what makes this safe rather than lenient.
    The suite runs on xdist, and `test_no_test_writes_the_tree.py` writes the remnant it is about
    into the real tree on purpose, asserts the net names it, and deletes it again — three lines
    apart. Every other worker's session teardown reads `git status` while that is in flight, so a
    correct suite went red on a file that no longer existed by the time the message was printed.
    `settle` is a parameter so the case for this can be made without holding a file in the shared
    tree for a second and a half — long enough for a CHILD pytest run (`test_travel_to_option`
    spawns one) to see it through the OTHER net, the mtime scan, which has no second look.

    Measured 18 September 2026: five teardowns failed in one run on
    `?? backend/tests/fixtures/test_eb_session_runtime.json.imported-20260915T112610Z`, and the
    same path was gone from the tree before the run finished — the commit of 18 September had
    already recorded it once as "gone by the time the suite ran on its own".

    So the check asks twice. A file a test forgot to clean up is in both answers; a file a test is
    holding for three lines is in one. Nothing is suppressed by name, and a real leftover still
    fails, which is the property that matters.
    """
    if not moved:
        return []
    snapshot = _TREE_BEFORE if before is None else before
    # No git to ask — a packaged tree, or a checkout git refuses to read. Rule A is not armed at
    # all in that case (`_TREE_BEFORE is not None` guards the caller), so this is unreachable from
    # the fixture; it is stated rather than assumed because the CASE below calls in directly, and
    # `_TREE_BEFORE or []` used to make a LIST of it and hand it to a set operator. That went
    # green on every box with a readable git and red in CI's backend shard, which has none.
    if snapshot is None:
        return moved
    _clock.sleep(settle)
    after = _tree_as_git_sees_it()
    if after is None:
        return moved
    return [line for line in moved if line in tree_changes(snapshot, after)]


@pytest.fixture(scope="session", autouse=True)
def _no_test_writes_the_install():
    yield
    problems: list[str] = []
    written = _written_by_this_session()
    if written:
        problems.append(
            "a test wrote into backend/ instead of the sandbox — the service may be unable to "
            "prune or overwrite these (see scripts/check_data_dir_owner.py):\n  " + "\n  ".join(written)
        )
    if _TREE_BEFORE is not None:
        after = _tree_as_git_sees_it()
        moved = _still_there(tree_changes(_TREE_BEFORE, after) if after is not None else [])
        if moved:
            problems.append(
                "a test changed the tree as git sees it (lines of `git status --porcelain` that "
                "appeared or vanished during the session):\n  " + "\n  ".join(moved)
            )
    if problems:
        raise AssertionError("\n".join(problems))
