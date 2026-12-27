"""The PostgreSQL job of ci.yml cannot be left out of a change it proves (#2625).

`backend-postgres` runs the tests marked `postgres` on a real PostgreSQL. `scripts/ci_postgres_scope.py`
says which events need it, the required check `backend` fails when a needed run did not pass, and
tests/conftest.py fails a `postgres` test that skips inside the job. These tests hold all three:
the scope's rules, the gate's shell run as it stands in ci.yml for every outcome of the job, and the
wiring between them, so a relevant change cannot reach a green `backend` on SQLite alone.
"""

from __future__ import annotations

import ast
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import cast
from xml.etree import ElementTree

import pytest
import yaml

from tests import conftest, postgres_database

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))

import ci_postgres_scope as pg_scope  # noqa: E402 — the scripts directory is put on the path first

CI = REPO / ".github" / "workflows" / "ci.yml"
JOBS = yaml.safe_load(CI.read_text(encoding="utf-8"))["jobs"]
PG = JOBS["backend-postgres"]
GATE = JOBS["backend"]


def _nowhere(path: str) -> tuple[str | None, str | None]:
    return "", ""


# ── which events need the job ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("event", "changed", "draft", "runs"),
    [
        # a draft runs nothing heavy, `backend` included
        ("pull_request", ["backend/app/services/auth_service.py"], True, False),
        # every event but a pull request and a merge group
        ("schedule", ["README.md"], False, True),
        ("push", ["README.md"], False, True),
        ("workflow_dispatch", None, False, True),
        ("", None, False, True),
        # every doubt
        ("pull_request", None, False, True),
        ("pull_request", [], False, True),
        ("pull_request", [""], False, True),
        ("merge_group", None, False, True),
        # what the tests prove, and the job itself
        ("pull_request", ["backend/app/services/auth_service.py"], False, True),
        ("pull_request", ["backend/app/api/v1/endpoints/auth.py"], False, True),
        ("pull_request", ["backend/app/core/database.py"], False, True),
        ("pull_request", ["backend/app/services/database_backup.py"], False, True),
        ("pull_request", ["backend/alembic/versions/0123_x.py"], False, True),
        ("pull_request", ["backend/tests/postgres_database.py"], False, True),
        ("pull_request", ["backend/tests/conftest.py"], False, True),
        ("pull_request", [".github/workflows/ci.yml"], False, True),
        ("pull_request", [".github/requirements/asyncpg.txt"], False, True),
        ("pull_request", ["scripts/ci_postgres_scope.py"], False, True),
        # on the claim's import path, and whatever is new where the database lives
        ("pull_request", ["backend/app/schemas/auth.py"], False, True),
        ("pull_request", ["backend/app/api/v1/router.py"], False, True),
        ("pull_request", ["backend/app/core/a_new_module.py"], False, True),
        ("pull_request", ["backend/app/models/a_new_model.py"], False, True),
        ("pull_request", ["backend/app/services/__init__.py"], False, True),
        ("pull_request", ["backend/tests/unit/conftest.py"], False, True),
        # what runs in every claim request without the claim importing it
        ("pull_request", ["backend/app/api/body_gate.py"], False, True),
        ("pull_request", ["backend/app/services/questions.py"], False, True),
        ("merge_group", ["frontend/src/app/page.tsx", "backend/uv.lock"], False, True),
        # nothing it proves
        ("pull_request", ["frontend/src/app/page.tsx", "docs/x.md"], False, False),
        ("pull_request", ["backend/app/services/age_of_money.py"], False, False),
        ("merge_group", ["landing/index.html"], False, False),
    ],
)
def test_the_scope_names_the_events_that_need_the_job(
    event: str, changed: list[str] | None, draft: bool, runs: bool
) -> None:
    got, why = pg_scope.decide(event=event, changed=changed, draft=draft, read=_nowhere)
    assert got is runs, why


@pytest.mark.parametrize(("backend", "runs"), [("false", False), ("true", True), ("", True)])
def test_the_job_follows_where_backend_runs_and_reads_no_answer_as_yes(
    backend: str, runs: bool
) -> None:
    # `backend` skips a push to main whose tree a pull request passed: so does this job. An answer
    # that is missing reads as `true`.
    for event in ("push", "pull_request"):
        got, why = pg_scope.decide(event=event, changed=["backend/app/core/database.py"],
                                   draft=False, read=_nowhere, backend=backend)
        assert got is runs, why


@pytest.mark.parametrize(
    ("head", "base", "runs"),
    [
        ("@pytest.mark.postgres\ndef test_x(): ...", None, True),  # a new postgres test
        ("from tests import postgres_database", "", True),  # one that uses the helper
        (None, "pytest.param('postgres', marks=pytest.mark.postgres)", True),  # deleted
        ("def test_x(): ...", "@pytest.mark.postgres", True),  # its mark removed
        ("def test_x(): ...", "def test_x(): ...", False),  # a test of something else
        (None, None, True),  # neither side could be read: fail-closed
    ],
)
def test_a_test_file_counts_by_its_mark_now_or_on_the_base(
    head: str | None, base: str | None, runs: bool
) -> None:
    got, why = pg_scope.decide(
        event="pull_request", changed=["backend/tests/test_something.py"], draft=False,
        read=lambda path: (head, base),
    )
    assert got is runs, why


def test_the_scope_writes_its_answer_for_the_workflow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    assert pg_scope.main(diff=lambda event: (None, None, None)) == 0
    assert out.read_text(encoding="utf-8") == "postgres=true\n"


# ── the gate: `backend` fails unless a needed run passed ──────────────────────────────────────


def _gate(**env: str) -> int:
    step = GATE["steps"][0]
    names = step["env"]
    # every other backend job passed: only the PostgreSQL job decides
    base = {"SCOPE": "success", "TESTS": "true", "COVER": "true", "PICK": "true", "STATIC": "success",
            "COVERED": "success", "PICKED": "success"}
    values = {**base, **env}
    assert set(values) <= set(names), set(values) - set(names)
    return subprocess.run(["bash", "-c", step["run"]], env={"PATH": os.environ["PATH"], **values},
                          capture_output=True, text=True, check=False).returncode


@pytest.mark.parametrize("result", ["failure", "cancelled", "skipped", ""])
def test_a_relevant_change_without_a_passing_postgres_run_is_red(result: str) -> None:
    assert _gate(POSTGRES="true", ON_POSTGRES=result) == 1
    # a scope that did not succeed answers nothing and needs every job, whatever it wrote
    for answer in ("", "false", "true"):
        assert _gate(SCOPE="failure", POSTGRES=answer, ON_POSTGRES=result) == 1


def test_a_relevant_change_with_a_passing_postgres_run_is_green() -> None:
    assert _gate(POSTGRES="true", ON_POSTGRES="success") == 0
    assert _gate(SCOPE="failure", POSTGRES="", ON_POSTGRES="success") == 0


def test_only_the_scope_s_no_lets_the_job_skip() -> None:
    assert _gate(POSTGRES="false", ON_POSTGRES="skipped") == 0
    assert _gate(POSTGRES="false", ON_POSTGRES="success") == 0
    # a job that ran and failed is red whether it was needed or not
    for result in ("failure", "cancelled"):
        assert _gate(POSTGRES="false", ON_POSTGRES=result) == 1


# ── the wiring between the scope, the job and the gate ────────────────────────────────────────


def test_the_scope_job_hands_on_the_postgres_answer() -> None:
    scope = JOBS["scope"]
    ids = [s.get("id") for s in scope["steps"]]
    # after the step that answers `backend`, which it reads
    assert ids.index("postgres") > ids.index("scope")
    step = scope["steps"][ids.index("postgres")]
    assert step["run"] == "python3 -I scripts/ci_postgres_scope.py"
    assert step["env"]["BACKEND"] == "${{ steps.scope.outputs.backend }}"
    assert scope["outputs"]["postgres"] == "${{ steps.postgres.outputs.postgres }}"


def test_the_gate_needs_the_job_and_judges_it_by_the_scope_s_answer() -> None:
    assert "backend-postgres" in GATE["needs"]
    env = GATE["steps"][0]["env"]
    # a missing answer (a scope step that never ran) reads as `true`, as the scope script reads it
    assert env["POSTGRES"] == "${{ needs.scope.outputs.postgres != 'false' }}"
    assert env["ON_POSTGRES"] == "${{ needs.backend-postgres.result }}"
    assert 'judge "$ON_POSTGRES" "$POSTGRES" backend-postgres' in GATE["steps"][0]["run"]


def test_the_job_runs_where_the_gate_needs_it() -> None:
    assert PG["needs"] == ["scope"]
    assert PG["if"] == (
        "${{ github.event.pull_request.draft != true && !cancelled() && (needs.scope.result != 'success'"
        " || needs.scope.outputs.postgres == 'true') }}"
    )


def test_the_job_runs_the_postgres_tests_and_only_those_on_a_pinned_server() -> None:
    image = PG["services"]["postgres"]["image"]
    assert re.fullmatch(r"postgres:[0-9.]+-alpine@sha256:[0-9a-f]{64}", image), image
    (step,) = [s for s in PG["steps"] if "pytest" in str(s.get("run", ""))]
    env = step["env"]
    assert env[postgres_database.REQUIRED_VARIABLE] == "1"
    assert env[postgres_database.URL_VARIABLE].startswith("postgresql+asyncpg://")
    assert "${{ job.services.postgres.ports['5432'] }}" in env[postgres_database.URL_VARIABLE]
    assert re.search(r"\bpytest\b.* -m postgres\b", step["run"]), step["run"]


def test_the_marker_is_registered() -> None:
    text = (REPO / "backend" / "pyproject.toml").read_text(encoding="utf-8")
    assert re.search(r'^\s*"postgres: ', text, re.M)


# ── the list cannot fall behind what the `postgres` tests import ─────────────────────────────

BACKEND = REPO / "backend"
# conftest.py runs under every test, and this file only reads the others: neither is one of them
NOT_ROOTS = {"conftest.py", Path(__file__).name}


def _module_file(name: str) -> Path | None:
    path = BACKEND.joinpath(*name.split("."))
    if (path / "__init__.py").is_file():
        return path / "__init__.py"
    return path.with_suffix(".py") if path.with_suffix(".py").is_file() else None


def _imported(path: Path) -> set[str]:
    """Every module name `path` imports, relative imports resolved, `from x import y` as x and x.y."""
    package = list(path.relative_to(BACKEND).with_suffix("").parts)
    package = package[:-1]
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            parts = package[: len(package) - node.level + 1] if node.level else []
            base = ".".join([*parts, *([node.module] if node.module else [])])
            names.add(base)
            names.update(f"{base}.{alias.name}" for alias in node.names)
    return names


def _reach() -> dict[Path, Path]:
    """Every backend file a `postgres` test imports, directly or through another, each with the root
    test that reaches it. app.main stops the walk: it is listed itself, and it mounts the whole app."""
    roots = [p for p in sorted((BACKEND / "tests").rglob("*.py"))
             if p.name not in NOT_ROOTS and any(m in p.read_text(encoding="utf-8") for m in pg_scope.MARKS)]
    assert roots, "no postgres test found: the walk below would prove nothing"
    seen: dict[Path, Path] = {}
    todo = [(root, root) for root in roots]
    while todo:
        path, root = todo.pop()
        if path in seen:
            continue
        seen[path] = root
        for name in _imported(path):
            parts = name.split(".")
            if parts[0] not in ("app", "tests") or name == "app.main" or name.startswith("app.main."):
                continue
            for end in range(1, len(parts) + 1):
                found = _module_file(".".join(parts[:end]))
                if found is not None and found not in seen:
                    todo.append((found, root))
    return seen


def test_every_file_a_postgres_test_imports_makes_the_job_run() -> None:
    reach = _reach()
    assert BACKEND / "app" / "services" / "auth_service.py" in reach  # the walk follows the claim
    missing = {}
    for path, root in reach.items():
        rel = path.relative_to(REPO).as_posix()
        got, _why = pg_scope.decide(event="pull_request", changed=[rel], draft=False,
                                    read=lambda _p, text=path.read_text(encoding="utf-8"): (text, None))
        if not got:
            missing[rel] = root.name
    assert not missing, f"ci_postgres_scope.py leaves out what a postgres test imports: {missing}"


def _bindings(tree: ast.Module) -> dict[str, str]:
    """What each name a module imports stands for: `import a.b as c` binds c to a.b, `import a.b`
    binds a, `from m import x as y` binds y to m.x."""
    bound: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                bound[alias.asname or alias.name.split(".")[0]] = alias.name if alias.asname else alias.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for alias in node.names:
                bound[alias.asname or alias.name] = f"{node.module}.{alias.name}"
    return bound


def _dotted(node: ast.expr, bound: dict[str, str]) -> str | None:
    """The full name an expression like `ev.listen` or `gate.BodyAuthGate` stands for, None when it
    is not a plain name or attribute of an imported one."""
    if isinstance(node, ast.Name):
        return bound.get(node.id)
    if isinstance(node, ast.Attribute):
        base = _dotted(node.value, bound)
        return f"{base}.{node.attr}" if base else None
    return None


_LISTENERS = ("sqlalchemy.event.listen", "sqlalchemy.event.listens_for")


def _hooks_at_import(tree: ast.Module) -> bool:
    """Whether a module hangs a listener on SQLAlchemy as it is imported: `event.listen(...)` or
    `@event.listens_for(...)` under any import name, in its own body, not inside a function."""
    bound = _bindings(tree)
    for stmt in tree.body:
        nodes = stmt.decorator_list if isinstance(stmt, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) else [stmt]
        for node in nodes:
            for call in ast.walk(node):
                if isinstance(call, ast.Call) and _dotted(call.func, bound) in _LISTENERS:
                    return True
    return False


def _middlewares(tree: ast.Module) -> list[str | None]:
    """The full name of every middleware class a module adds: `app.add_middleware(X)` (or
    `middleware_class=X`) and `Middleware(X)`; None where it cannot be told from the source."""
    bound = _bindings(tree)
    local = {n.name for n in tree.body if isinstance(n, ast.ClassDef)}
    found: list[str | None] = []
    for call in ast.walk(tree):
        if not isinstance(call, ast.Call):
            continue
        adds = isinstance(call.func, ast.Attribute) and call.func.attr == "add_middleware"
        if not adds and not (_dotted(call.func, bound) or "").endswith(".Middleware"):
            continue
        arg = call.args[0] if call.args else next(
            (kw.value for kw in call.keywords if kw.arg in ("middleware_class", "cls")), None)
        if isinstance(arg, ast.Name) and arg.id in local:
            found.append("app.main." + arg.id)  # defined in app.main itself, which is listed
        else:
            found.append(_dotted(arg, bound) if arg is not None else None)
    return found


def _module_of(name: str) -> Path | None:
    """The backend file that defines `name` (a module, or a class in one)."""
    parts = name.split(".")
    for end in range(len(parts), 0, -1):
        if (found := _module_file(".".join(parts[:end]))) is not None:
            return found
    return None


@pytest.mark.parametrize(
    ("source", "hooked"),
    [
        ("from sqlalchemy import event\n@event.listens_for(Session, 'after_flush')\ndef f(): ...", True),
        ("from sqlalchemy import event as ev\nev.listen(Session, 'after_flush', f)", True),
        ("from sqlalchemy.event import listens_for as on\n@on(Session, 'after_flush')\ndef f(): ...", True),
        ("import sqlalchemy as sa\nsa.event.listen(Session, 'after_flush', f)", True),
        ("import sqlalchemy.event\nsqlalchemy.event.listen(Session, 'after_flush', f)", True),
        ("from sqlalchemy import event\ndef build(e):\n    event.listen(e, 'connect', f)", False),
        ("listen(Session, 'after_flush', f)", False),  # not SQLAlchemy's
    ],
)
def test_the_listener_check_reads_every_import_name(source: str, hooked: bool) -> None:
    assert _hooks_at_import(ast.parse(source)) is hooked


@pytest.mark.parametrize(
    ("source", "names"),
    [
        ("from app.api.body_gate import BodyAuthGate as G\napp.add_middleware(G)", ["app.api.body_gate.BodyAuthGate"]),
        ("from app.api import body_gate\napp.add_middleware(body_gate.BodyAuthGate)", ["app.api.body_gate.BodyAuthGate"]),
        ("import app.api.body_gate as g\napp.add_middleware(middleware_class=g.BodyAuthGate)",
         ["app.api.body_gate.BodyAuthGate"]),
        ("from starlette.middleware import Middleware\nfrom app.x import Y\nFastAPI(middleware=[Middleware(Y)])",
         ["app.x.Y"]),
        ("app.add_middleware(make_gate())", [None]),  # cannot be told: the test below refuses it
    ],
)
def test_the_middleware_check_reads_every_import_name(source: str, names: list[str | None]) -> None:
    assert _middlewares(ast.parse(source)) == names


def test_every_module_that_hooks_the_orm_at_import_makes_the_job_run() -> None:
    """A listener on Session or a model runs inside every transaction of the claim, whoever imports
    it: app.main does, and the walk above stops there."""
    hooked = [p.relative_to(REPO).as_posix() for p in sorted((BACKEND / "app").rglob("*.py"))
              if _hooks_at_import(ast.parse(p.read_text(encoding="utf-8")))]
    assert "backend/app/services/questions.py" in hooked, hooked  # the check sees the listeners there
    assert "backend/app/services/demo_data.py" not in hooked  # its listeners hang on an engine it builds
    assert not [p for p in hooked if not pg_scope.relevant(p)], hooked


def test_every_middleware_the_app_adds_makes_the_job_run() -> None:
    """A middleware stands in front of every request of the claim without the claim importing it."""
    added = _middlewares(ast.parse((BACKEND / "app" / "main.py").read_text(encoding="utf-8")))
    assert "app.api.body_gate.BodyAuthGate" in added, added
    assert None not in added, f"app.main adds a middleware this check cannot name: {added}"
    ours = {name: _module_of(name) for name in added if name and name.split(".")[0] == "app"}
    assert all(ours.values()), f"a middleware app.main adds from a module the check cannot find: {ours}"
    assert not [name for name, path in ours.items()
                if path is not None and not pg_scope.relevant(path.relative_to(REPO).as_posix())], ours


def test_the_scope_and_the_helper_read_the_same_marks() -> None:
    assert pg_scope.MARKS == postgres_database.MARKS


# ── inside the job a `postgres` run cannot be green on nothing ────────────────────────────────

_CONFTEST = """
from tests import postgres_database

def pytest_configure(config):
    config.addinivalue_line("markers", "postgres: a test on a real PostgreSQL")
    postgres_database.register(config)

def pytest_collection_modifyitems(items):
    postgres_database.refuse_hidden_tests(items)
"""

_CASES = """
import pytest
from tests.postgres_database import REACHED

class Proved(AssertionError):
    pass

@pytest.fixture(autouse=True)
def _reached(request):
    # what `a_database` records once it has made the test's database; the tests below that do not
    # get it stand for a test whose server was never reached
    if "without_its_database" not in request.node.name:
        request.node.stash[REACHED] = True

@pytest.mark.postgres
def test_passes():
    pass

@pytest.mark.postgres
def test_skips():
    pytest.skip("no server")

@pytest.mark.postgres
@pytest.mark.skipif(True, reason="no server")
def test_skipif():
    pass

@pytest.mark.postgres
def test_imperative_xfail():
    pytest.xfail("not yet")

@pytest.mark.postgres
@pytest.mark.xfail(reason="not yet")
def test_loose_xfail():
    assert False

@pytest.mark.postgres
@pytest.mark.xfail(strict=True, reason="not yet")
def test_strict_without_raises():
    assert False

@pytest.mark.postgres
@pytest.mark.xfail(strict=True, raises=Proved, reason="not yet")
def test_imperative_xfail_under_a_strict_mark():
    pytest.xfail("not yet")

@pytest.mark.xfail(reason="not yet")
class TestUnderALooseClassMark:
    @pytest.mark.postgres
    @pytest.mark.xfail(False, strict=True, raises=Proved, reason="not yet")
    def test_strict_mark_that_does_not_apply(self):
        raise Proved

@pytest.mark.postgres
@pytest.mark.xfail(True, strict=True, raises=Proved, reason="not yet")
def test_conditional_xfail():
    raise Proved

@pytest.mark.postgres
@pytest.mark.xfail(strict=True, raises=Exception, reason="not yet")
def test_raises_anything():
    raise Proved

@pytest.mark.postgres
@pytest.mark.xfail(strict=True, raises=OSError, reason="not yet")
def test_xfail_without_its_database():
    raise ConnectionRefusedError("a dead server, met in the test's own body")

@pytest.mark.postgres
@pytest.mark.xfail(strict=True, raises=Proved, run=False, reason="not yet")
def test_not_run():
    raise Proved

@pytest.mark.postgres
@pytest.mark.xfail(strict=True, raises=Proved, reason="not yet")
def test_strict_with_raises():
    raise Proved

def test_another_test_s_skip():
    pytest.skip("not a postgres test")
"""

_MODULE_SKIP = """
import pytest

pytest.skip("no server", allow_module_level=True)

@pytest.mark.postgres
def test_never():
    pass
"""


def _run(tmp_path: Path, files: dict[str, str], *, required: bool) -> tuple[int, dict[str, str], str]:
    """pytest on `files` with the guard as the job has it: the exit code, each test's outcome, stderr."""
    tmp_path.mkdir(exist_ok=True)
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (tmp_path / "conftest.py").write_text(_CONFTEST, encoding="utf-8")
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("BALANCE_TEST_POSTGRES", "PYTEST_"))}
    env |= {"PYTHONPATH": str(BACKEND), "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}
    if required:
        env[postgres_database.REQUIRED_VARIABLE] = "1"
    report = tmp_path / "report.xml"
    report.unlink(missing_ok=True)
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-c", str(tmp_path / "pytest.ini"), "--rootdir", str(tmp_path),
         "-p", "no:cacheprovider", "-q", f"--junitxml={report}", str(tmp_path)],
        cwd=tmp_path, env=env, capture_output=True, text=True, check=False, timeout=120,
    )
    outcomes: dict[str, str] = {}
    for case in (ElementTree.parse(report).getroot().iter("testcase") if report.exists() else ()):
        kinds = {child.tag: child.get("type", "") for child in case}
        if "skipped" in kinds:
            outcome = "XFAIL" if kinds["skipped"] == "pytest.xfail" else "SKIPPED"
        else:
            outcome = "FAILED" if "failure" in kinds else "ERROR" if "error" in kinds else "PASSED"
        outcomes[case.get("name", "")] = outcome
    return done.returncode, outcomes, done.stderr + done.stdout


def test_in_the_job_a_postgres_test_that_proves_nothing_fails(tmp_path: Path) -> None:
    code, got, out = _run(tmp_path / "cases", {"test_cases.py": _CASES}, required=True)
    assert code == 1, out
    assert got == {
        "test_passes": "PASSED",
        "test_skips": "FAILED",
        "test_skipif": "ERROR",  # a failure in its setup, where the mark skips it
        "test_imperative_xfail": "FAILED",
        "test_loose_xfail": "FAILED",
        "test_strict_without_raises": "FAILED",
        "test_imperative_xfail_under_a_strict_mark": "FAILED",
        "test_strict_mark_that_does_not_apply": "FAILED",  # the loose class mark is the one that applies
        "test_conditional_xfail": "FAILED",
        "test_raises_anything": "FAILED",
        "test_xfail_without_its_database": "FAILED",  # a dead server is no expected failure
        "test_not_run": "ERROR",
        "test_strict_with_raises": "XFAIL",  # the one expected failure that names what it expects
        "test_another_test_s_skip": "SKIPPED",  # not this job's
    }, out
    # a module of them that skips as a whole is a collection error, which stops the run red
    code, got, out = _run(tmp_path / "module", {"test_module_skip.py": _MODULE_SKIP}, required=True)
    assert code == pytest.ExitCode.INTERRUPTED, out
    assert got == {"test_module_skip": "ERROR"}, out
    assert "a module of postgres tests skipped" in out


def test_in_the_job_a_run_without_one_passing_postgres_test_fails(tmp_path: Path) -> None:
    only_expected = _CASES.split("@pytest.mark.postgres\ndef test_passes")[0] + _CASES.split(
        "def test_not_run():\n    raise Proved\n")[1]
    assert "test_passes" not in only_expected and "test_strict_with_raises" in only_expected
    code, got, out = _run(tmp_path, {"test_cases.py": only_expected}, required=True)
    assert got == {"test_strict_with_raises": "XFAIL", "test_another_test_s_skip": "SKIPPED"}, out
    assert code == 1, out
    assert "no postgres test passed" in out


def test_in_the_job_a_pass_that_never_reached_its_database_counts_for_nothing(tmp_path: Path) -> None:
    header = _CASES.split("@pytest.mark.postgres\ndef test_passes")[0]
    only = header + "@pytest.mark.postgres\ndef test_passes_without_its_database():\n    pass\n"
    code, got, out = _run(tmp_path, {"test_cases.py": only}, required=True)
    assert got == {"test_passes_without_its_database": "PASSED"}, out
    assert code == 1, out
    assert "no postgres test passed" in out


_HOLDER = """
import pytest

@pytest.fixture(params=["sqlite", pytest.param("server", marks=pytest.mark.postgres)])
def on_a_server(request):
    return request.param

def test_here(on_a_server):
    pass
"""

_BORROWER = """
from test_holder import on_a_server  # noqa: F401 — the fixture, and with it the mark

def test_borrowed(on_a_server):
    pass
"""


@pytest.mark.parametrize("required", [True, False])
def test_a_postgres_test_whose_file_does_not_name_the_mark_stops_the_run(tmp_path: Path, required: bool) -> None:
    """The scope finds a `postgres` test by the names in its file: a test that only borrows a
    fixture bringing the mark would change without the job. Every run refuses it, the job's too."""
    code, got, out = _run(tmp_path, {"test_holder.py": _HOLDER, "test_borrower.py": _BORROWER},
                          required=required)
    assert code == pytest.ExitCode.USAGE_ERROR, out
    assert "test_borrower.py" in out and "test_holder.py']" not in out, out
    assert got == {}, out
    # the same file naming the helper is a postgres test the scope sees, and runs
    named = "from tests import postgres_database  # noqa: F401 — names the helper\n" + _BORROWER
    code, got, out = _run(tmp_path, {"test_holder.py": _HOLDER, "test_borrower.py": named}, required=False)
    assert code == 0, out
    assert got == {f"{test}[{db}]": "PASSED" for test in ("test_here", "test_borrowed")
                   for db in ("sqlite", "server")}, out
    assert pg_scope._a_postgres_test("backend/tests/test_borrower.py", lambda _p: (named, None))
    assert not pg_scope._a_postgres_test("backend/tests/test_borrower.py", lambda _p: (_BORROWER, None))


def test_the_suite_s_conftest_refuses_a_hidden_postgres_test(tmp_path: Path) -> None:
    source = (BACKEND / "tests" / "conftest.py").read_text(encoding="utf-8")
    hook = next(n for n in ast.walk(ast.parse(source))
                if isinstance(n, ast.FunctionDef) and n.name == "pytest_collection_modifyitems")
    assert "_refuse_hidden_postgres_tests(items)" in ast.unparse(hook)
    assert any("tryfirst=True" in ast.unparse(d) for d in hook.decorator_list)  # before `-m` deselects
    hidden, named = tmp_path / "test_hidden.py", tmp_path / "test_named.py"
    hidden.write_text(_BORROWER, encoding="utf-8")
    named.write_text("import pytest\npytestmark = pytest.mark.postgres\n", encoding="utf-8")

    def item(path: Path, marked: bool) -> pytest.Item:
        stand_in = type("Item", (), {"path": path, "get_closest_marker": lambda self, n: object() if marked else None})
        return cast(pytest.Item, stand_in())

    conftest._refuse_hidden_postgres_tests([item(named, True), item(hidden, False)])  # a stand-in item
    with pytest.raises(pytest.UsageError, match="test_hidden.py"):
        conftest._refuse_hidden_postgres_tests([item(named, True), item(hidden, True)])


def test_elsewhere_a_postgres_test_without_a_server_skips(tmp_path: Path) -> None:
    code, got, out = _run(tmp_path, {"test_cases.py": _CASES, "test_module_skip.py": _MODULE_SKIP},
                          required=False)
    assert code == 0, out
    assert got["test_skips"] == got["test_skipif"] == "SKIPPED", out
    assert got["test_loose_xfail"] == got["test_imperative_xfail"] == "XFAIL", out


def test_the_suite_s_conftest_registers_the_guard_where_the_job_asks(monkeypatch: pytest.MonkeyPatch) -> None:
    source = (BACKEND / "tests" / "conftest.py").read_text(encoding="utf-8")
    assert f'os.environ.get("{postgres_database.REQUIRED_VARIABLE}") != "1"' in source
    configure = next(n for n in ast.walk(ast.parse(source))
                     if isinstance(n, ast.FunctionDef) and n.name == "pytest_configure")
    assert "_guard_the_postgres_run(config)" in ast.unparse(configure)
    registered: list[object] = []
    manager = type("Manager", (), {"has_plugin": lambda self, name: False,
                                   "register": lambda self, plugin, name: registered.append(plugin)})()
    config = type("Config", (), {"pluginmanager": manager})()
    monkeypatch.setenv(postgres_database.REQUIRED_VARIABLE, "1")
    conftest._guard_the_postgres_run(config)  # a stand-in config, as far as the guard reads it
    assert len(registered) == 1 and isinstance(registered[0], postgres_database.RequiredGuard)
    monkeypatch.delenv(postgres_database.REQUIRED_VARIABLE)
    conftest._guard_the_postgres_run(config)
    assert len(registered) == 1
