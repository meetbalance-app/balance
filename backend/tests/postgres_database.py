"""A database of its own on a real PostgreSQL, for the tests marked `postgres` (#2625).

The app runs on SQLite, and on PostgreSQL where `DATABASE_URL` names one (a cloud tenant may). What
holds on one need not hold on the other: SQLite serialises writers with one write lock, PostgreSQL
leaves two transactions to their isolation level. A test that proves something about the database
itself (a lock, a key, a race) therefore runs on both, its PostgreSQL case marked `postgres`.

`BALANCE_TEST_POSTGRES_URL` names the server (`postgresql+asyncpg://user@host:port/db`, a role
that may create databases). Without it, or without asyncpg (not an app dependency: CI installs it
by hash in the CI job `backend-postgres`), a `postgres` test SKIPS, so the suite runs anywhere. The
`backend-postgres` CI job sets `BALANCE_TEST_POSTGRES_REQUIRED=1` and runs `-m postgres`: there
tests/conftest.py registers `RequiredGuard`, so the job is red, never green on nothing, when
  - a `postgres` test skips (no URL, no driver, `pytest.skip`), or a module naming the marker or
    this helper skips as a whole (`allow_module_level`, `importorskip`);
  - a `postgres` test is an expected failure that is not the one shape the job accepts: a single,
    unconditional, strict, running `xfail(raises=...)` whose `raises` is narrower than `Exception`,
    and an exception of that kind raised by the test itself (not `pytest.xfail()`, not a fixture);
  - no `postgres` test that reached its database passed at all.
An expected failure is accepted, and a pass counted, only for a test that reached its database
(`a_database` records it): a dead server cannot turn into an xfail or a pass that proves nothing.
An unreachable server fails the test in every mode.

In every run, not only the job's, a test that carries the marker while its file names neither the
marker nor this helper (one that only imports a fixture like `on_a_file`) stops the collection
(`refuse_hidden_tests`, from tests/conftest.py): scripts/ci_postgres_scope.py finds a `postgres`
test by those names, so a change to such a file would not run the job.

`a_database(request, tables)` creates a database named for this test, the given tables in it, and
yields the app's own engine on it (`core/database.build_engine`); the database is dropped after the
test. A test without the `postgres` mark that asks for one fails: it would run nowhere.
"""

from __future__ import annotations

import contextlib
import importlib.util
import os
import sys
import uuid
from collections.abc import AsyncIterator, Generator, Iterable
from pathlib import Path

import pytest
from sqlalchemy import Table
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.core import database
from app.models.base import Base

URL_VARIABLE = "BALANCE_TEST_POSTGRES_URL"
REQUIRED_VARIABLE = "BALANCE_TEST_POSTGRES_REQUIRED"
# A module holding one of these holds `postgres` tests (scripts/ci_postgres_scope.py reads the same).
MARKS = ("mark.postgres", "postgres_database")
# Set on the test's node once `a_database` has created its database on the server.
REACHED = pytest.StashKey[bool]()


def reached(item: pytest.Item) -> bool:
    """Whether `a_database` reached the server for this test (on it, or on its class or module)."""
    return any(node.stash.get(REACHED, False) for node in item.listchain())


def refuse_hidden_tests(items: Iterable[pytest.Item]) -> None:
    """Stop the collection where a `postgres` test's file names neither the marker nor this helper:
    the scope would not see a change to it (the module docstring)."""
    hidden = sorted({str(item.path) for item in items
                     if item.get_closest_marker("postgres") is not None and not _names_a_mark(Path(item.path))})
    if hidden:
        raise pytest.UsageError(
            f"tests marked postgres in files that name neither {' nor '.join(MARKS)} (a fixture brings the "
            f"mark), so the PostgreSQL job's scope cannot see a change to them: {hidden}. Name the helper "
            "or the marker in the file (for example `pytestmark` or an import of tests.postgres_database).")


def required() -> bool:
    """True in the CI job that exists to run the `postgres` tests: there a skip is a failure."""
    return os.environ.get(REQUIRED_VARIABLE) == "1"


def unavailable() -> str | None:
    """Why no PostgreSQL can be reached from here, or None when one is configured."""
    if not os.environ.get(URL_VARIABLE, ""):
        return f"{URL_VARIABLE} is not set"
    if importlib.util.find_spec("asyncpg") is None:
        return "asyncpg is not installed (the CI job backend-postgres installs it, pinned by hash)"
    return None


class RequiredGuard:
    """The rules of the module docstring, as pytest hooks: tests/conftest.py registers one where
    `required()`. A report it overrules becomes a failure that says why."""

    def __init__(self) -> None:
        self.passed = 0

    @pytest.hookimpl(wrapper=True)
    def pytest_make_collect_report(self, collector: pytest.Collector) -> Generator[None, pytest.CollectReport, pytest.CollectReport]:
        report = yield
        if report.skipped and isinstance(collector, pytest.Module) and _names_a_mark(collector.path):
            report.outcome = "failed"
            report.longrepr = f"{REQUIRED_VARIABLE}=1, but a module of postgres tests skipped: {report.longrepr}"
        return report

    @pytest.hookimpl(wrapper=True)
    def pytest_runtest_makereport(
        self, item: pytest.Item, call: pytest.CallInfo[None]
    ) -> Generator[None, pytest.TestReport, pytest.TestReport]:
        report = yield
        if item.get_closest_marker("postgres") is None:
            return report
        if hasattr(report, "wasxfail"):
            problem = _not_an_expected_failure(item, call)
            if problem is None:
                return report
        elif report.skipped:
            problem = "the test skipped"
        else:
            if report.when == "call" and report.passed and reached(item):
                report.user_properties.append((_PASSED, True))  # a worker's report reaches the controller
            return report
        detail = getattr(report, "wasxfail", None) or report.longrepr
        if hasattr(report, "wasxfail"):
            del report.wasxfail  # pytest counts no failure, and reports none, that still carries it
        report.outcome = "failed"
        report.longrepr = f"{REQUIRED_VARIABLE}=1, but {problem}: {detail}"
        return report

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        if (_PASSED, True) in report.user_properties:
            self.passed += 1

    @pytest.hookimpl(trylast=True)
    def pytest_sessionfinish(self, session: pytest.Session) -> None:
        if getattr(session.config, "workerinput", None) is None and self.passed == 0 and session.exitstatus == 0:
            print(f"{REQUIRED_VARIABLE}=1, but no postgres test passed", file=sys.stderr)
            session.exitstatus = pytest.ExitCode.TESTS_FAILED


def register(config: pytest.Config) -> None:
    """tests/conftest.py's `pytest_configure`: the guard, where the run must prove PostgreSQL."""
    if required() and not config.pluginmanager.has_plugin(_GUARD):
        config.pluginmanager.register(RequiredGuard(), _GUARD)


_GUARD = "balance-postgres-required"
_PASSED = "balance-postgres-passed"
_TOO_WIDE = (Exception, BaseException)


def _not_an_expected_failure(item: pytest.Item, call: pytest.CallInfo[None]) -> str | None:
    """Why an xfail report of a `postgres` test is not the one expected failure the job accepts, or
    None when it is: one xfail mark, unconditional, strict, running, naming the exceptions it
    expects (none of them as wide as Exception), and the test raised one of those itself."""
    marks = list(item.iter_markers("xfail"))
    if len(marks) != 1:
        return f"an expected failure under {len(marks)} xfail marks, not one"
    mark = marks[0]
    if mark.args or "condition" in mark.kwargs:
        return "an expected failure with a condition"
    if mark.kwargs.get("strict") is not True or mark.kwargs.get("run", True) is not True:
        return "an expected failure that is not a strict, running xfail(raises=...)"
    raises = mark.kwargs.get("raises")
    expected = raises if isinstance(raises, tuple) else (raises,)
    if raises is None or not all(isinstance(kind, type) and issubclass(kind, BaseException)
                                 and kind not in _TOO_WIDE for kind in expected):
        return "an expected failure whose raises is missing or as wide as Exception"
    if not reached(item):
        return "an expected failure of a test that never reached its database (a_database records it)"
    excinfo = call.excinfo
    if call.when != "call" or excinfo is None or excinfo.errisinstance(pytest.xfail.Exception) \
            or not excinfo.errisinstance(expected):
        return "an expected failure that the test's own exception did not make (pytest.xfail(), a fixture)"
    return None


def _names_a_mark(path: Path) -> bool:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return True
    return any(mark in text for mark in MARKS)


@contextlib.asynccontextmanager
async def a_database(request: pytest.FixtureRequest, tables: Iterable[Table]) -> AsyncIterator[AsyncEngine]:
    """The app's engine on a fresh database holding `tables`, dropped afterwards."""
    if request.node.get_closest_marker("postgres") is None:
        pytest.fail("a_database outside a test marked `postgres`: no run selects it, so it runs nowhere")
    if (reason := unavailable()) is not None:
        pytest.skip(reason)  # RequiredGuard fails this skip where REQUIRED_VARIABLE is 1
    base = make_url(os.environ[URL_VARIABLE])
    name = f"balance_test_{uuid.uuid4().hex[:12]}"
    admin = create_async_engine(base, isolation_level="AUTOCOMMIT")
    try:
        async with admin.connect() as conn:
            await conn.exec_driver_sql(f'CREATE DATABASE "{name}"')
        request.node.stash[REACHED] = True
        engine = database.build_engine(base.set(database=name).render_as_string(hide_password=False))
        try:
            wanted = list(tables)
            async with engine.begin() as conn:
                await conn.run_sync(lambda sync: Base.metadata.create_all(sync, tables=wanted))
            yield engine
        finally:
            await engine.dispose()
            async with admin.connect() as conn:
                await conn.exec_driver_sql(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
    finally:
        await admin.dispose()
