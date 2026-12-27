"""The merge queue's finer reach (`QUEUE_REACH` and the install narrowing in scripts/ci_scope.py;
CI step 1, the owner's decisions of 16 October 2026).

Per answer a combined diff that must run it and one that must skip it; the paths that decide the
skips reaching every answer; every doubt still running; a pull request answering as before; and a
money, auth, tenant or migration path still running the whole backend suite, the migration round
trip and the restore drill in the queue."""

from __future__ import annotations

import ast
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))

import backend_test_select  # noqa: E402 — the scripts directory is put on the path first
import ci_scope as scope  # noqa: E402 — the scripts directory is put on the path first

from tests.test_ci_scope import QUEUE_REF, _queue, _run  # noqa: E402 — after the path

WORKFLOWS = REPO / ".github" / "workflows"
QUEUE_ANSWERS = (*scope.QUEUE_REACH, "install")


def _answer(area: str, changed: list[str] | None, event: str = "merge_group",
            group_known: bool = True) -> bool:
    if area == "install":  # the lines it adds import nothing (the cases below test that part)
        return scope.install_scope(event=event, changed=changed, added=lambda paths: [])[0]
    return scope.area_scope(area, event=event, changed=changed, group_known=group_known)[0]


def _before(area: str, paths: list[str]) -> bool:
    """An area's answer through the protected list and its list alone: a pull request's answer,
    and the queue's before 16 October 2026."""
    return any(scope.protected(p) or not scope.UNREACHED[area](p) for p in paths)


# -- per answer: a group that must run it, one that must skip it -----------------------------------

RUNS = [
    ("frontend", ["frontend/src/app/budget/page.tsx"]),
    ("frontend", [".github/workflows/ci.yml"]),
    ("frontend", [".github/requirements/ci.txt"]),
    ("frontend", ["newdir/x.py"]),
    ("landing", ["landing/src/pages/index.astro"]),
    ("landing", ["SECURITY.md"]),
    ("landing", [".github/workflows/ci.yml"]),
    ("app", ["backend/app/services/budget_rollover.py"]),
    ("app", ["docs/help/budgets.md"]),
    ("app", [".github/workflows/ci.yml"]),
    ("install", ["backend/app/api/v1/endpoints/auth.py"]),
    ("install", ["backend/app/api/v1/__init__.py"]),
    ("install", ["backend/app/services/tenant_limits.py"]),
    ("install", ["backend/app/services/session_store.py"]),
    ("install", ["backend/app/main.py"]),
    ("install", ["backend/app/core/config.py"]),
    ("install", ["install.sh"]),
    ("install", [".github/workflows/install-test.yml"]),
    ("install", [".github/requirements/ci.txt"]),
    # `.github/` stays one protected block for the install test: the owner narrowed it on the
    # backend's services, routes and schemas alone.
    ("install", [".github/workflows/ci.yml"]),
    ("install", [".github/dependabot.yml"]),
    # Protected by a hook rule that is not a money rule, and named by no install word.
    ("install", ["backend/app/services/simplefin.py"]),
    ("install", ["backend/app/services/same_booking.py"]),
    # What smoke_check.sh probes through the landing proxy (see the probe test below).
    ("install", ["backend/app/api/v1/endpoints/founding.py"]),
    ("install", ["backend/app/api/v1/endpoints/waitlist.py"]),
    # What install.sh, apply_update.sh and the service run (scripts.init_db and its imports).
    ("install", ["backend/app/services/merchant_fixture.py"]),
    ("install", ["backend/app/services/fx.py"]),
    ("install", ["backend/app/schemas/money.py"]),
    ("ceiling", ["frontend/package.json"]),
    ("ceiling", ["frontend/next.config.js"]),
    ("ceiling", ["frontend/scripts/pack-standalone.mjs"]),
    ("ceiling", ["frontend/lib/x.js"]),
    ("ceiling", ["deploy/docker-compose.yml"]),
    ("ceiling", ["newdir/x.py"]),
    ("ceiling", [".github/workflows/build-ceiling.yml"]),
    ("zap", [".zap/rules.tsv"]),
    ("zap", ["backend/app/main.py"]),
    ("zap", ["backend/app/api/v1/endpoints/auth.py"]),
    ("zap", ["frontend/next.config.js"]),
    ("zap", ["frontend/src/lib/security-headers.ts"]),
    ("zap", ["frontend/src/app/layout.tsx"]),
    ("zap", ["backend/uv.lock"]),
    ("zap", ["deploy/Caddyfile"]),
    ("zap", ["install.sh"]),
    ("zap", ["newdir/x.py"]),
    ("zap", [".github/workflows/zap-baseline.yml"]),
    ("zap", ["backend/app/api/deps.py"]),            # the session cookie's flags
    ("zap", ["backend/app/core/client_ip.py"]),      # the trusted proxy, X-Forwarded-For
    ("zap", ["backend/app/api/v1/endpoints/waitlist.py"]),  # its own Content-Security-Policy
    ("zap", ["backend/app/landing_static.py"]),      # the landing page's CSP and HSTS
    ("zap", ["backend/app/api/v1/endpoints/reports.py"]),       # Cache-Control
    ("zap", ["frontend/src/app/render/report-pdf/route.ts"]),   # its own response headers
    # A name that only starts like an inert file is no inert file.
    ("frontend", [".github/dependabot.yml.sh"]),
    ("zap", [".github/allowed_signers2"]),
    ("zap", [".github/ISSUE_TEMPLATE_x.md"]),
]

SKIPS = [
    ("frontend", ["backend/tests/test_x.py", ".claude/settings.json"]),
    ("frontend", [".github/workflows/zap-baseline.yml", ".github/workflows/install-test.yml"]),
    ("frontend", [".github/ISSUE_TEMPLATE/bug_report.yml", ".github/dependabot.yml"]),
    ("landing", ["docs/rules/x.md", "frontend/e2e/x.spec.ts", "README.md"]),
    ("landing", [".github/workflows/build-ceiling.yml"]),
    ("app", ["landing/src/pages/index.astro", "docs/rules/x.md", "README.md"]),
    ("app", [".github/workflows/install-test.yml"]),
    # A money service, route and schema: the backend's selection tests them, the night installs.
    ("install", ["backend/app/services/budget_rollover.py", "backend/app/schemas/category.py",
                 "backend/app/api/v1/endpoints/transactions.py"]),
    ("install", ["backend/app/api/v1/endpoints/categories.py"]),
    ("ceiling", ["frontend/src/app/budget/page.tsx", "backend/app/main.py"]),
    ("ceiling", ["backend/alembic/versions/0002_x.py", "README.md"]),
    ("ceiling", [".github/workflows/ci.yml"]),
    ("zap", ["frontend/src/app/budget/page.tsx", "backend/app/services/rules.py"]),
    ("zap", ["backend/alembic/versions/0002_x.py", "docs/help/budgets.md", "README.md"]),
    ("zap", [".github/workflows/ci.yml", ".github/PULL_REQUEST_TEMPLATE.md"]),
]


@pytest.mark.parametrize(("area", "paths"), RUNS)
def test_a_group_that_can_reach_an_answer_runs_it(area: str, paths: list[str]) -> None:
    assert _answer(area, paths) is True


@pytest.mark.parametrize(("area", "paths"), SKIPS)
def test_a_group_that_cannot_reach_an_answer_skips_it(area: str, paths: list[str]) -> None:
    assert _answer(area, paths) is False


@pytest.mark.parametrize(("area", "paths"), SKIPS)
def test_one_reaching_path_beside_them_runs_it(area: str, paths: list[str]) -> None:
    reaching = next(p for a, ps in RUNS if a == area for p in ps)
    assert _answer(area, [*paths, reaching]) is True


def test_every_queue_answer_has_cases_both_ways() -> None:
    assert {a for a, _ in RUNS} == {a for a, _ in SKIPS} == set(QUEUE_ANSWERS)


# -- the deciders, the workflows ---------------------------------------------------------------------


def test_the_deciders_are_the_three_that_decide() -> None:
    expected = {"scripts/ci_scope.py", "scripts/backend_test_select.py",
                ".claude/hooks/guard_protected_paths.py"}
    assert expected == scope.DECIDERS


@pytest.mark.parametrize("decider", sorted(scope.DECIDERS))
@pytest.mark.parametrize("area", QUEUE_ANSWERS)
def test_what_decides_the_skips_reaches_every_answer(area: str, decider: str) -> None:
    assert (REPO / decider).is_file()
    assert _answer(area, ["README.md", decider]) is True


@pytest.mark.parametrize("area", scope.AREAS)
def test_every_area_s_workflow_reaches_it_and_none_other_s(area: str) -> None:
    own = scope.AREA_WORKFLOWS.get(area)
    if own is None:  # migrations, drill, codeql: `.github/` is protected for them as before
        assert _answer(area, [".github/workflows/zap-baseline.yml"]) is True
        return
    for path in sorted({p for ps in scope.AREA_WORKFLOWS.values() for p in ps}):
        assert _answer(area, [path]) is (path in own), path


def test_the_area_workflows_exist_and_hold_their_answers() -> None:
    assert set(scope.AREA_WORKFLOWS) == set(scope.QUEUE_REACH)
    for area, files in scope.AREA_WORKFLOWS.items():
        for name in files:
            text = (REPO / name).read_text(encoding="utf-8")
            assert f"needs.scope.outputs.{area} == 'true'" in text, (name, area)


@pytest.mark.parametrize("name", sorted({Path(p).name for ps in scope.AREA_WORKFLOWS.values()
                                          for p in ps}))
def test_no_area_workflow_reads_another_workflow_s_file(name: str) -> None:
    # The rule "a workflow file reaches only its own jobs" holds while none calls a local workflow
    # or action and none is called.
    text = (WORKFLOWS / name).read_text(encoding="utf-8")
    assert not re.search(r"^\s*(?:-\s*)?uses:\s*['\"]?\./", text, re.M), name
    assert "workflow_call" not in text, name


@pytest.mark.parametrize("inert", [*sorted(scope._GITHUB_INERT), *scope._GITHUB_INERT_DIRS])
def test_no_workflow_reads_what_the_queue_calls_inert(inert: str) -> None:
    assert (REPO / inert).exists(), inert
    for path in WORKFLOWS.glob("*.yml"):
        assert inert not in path.read_text(encoding="utf-8"), (path.name, inert)


@pytest.mark.parametrize("name", ["build-ceiling.yml", "zap-baseline.yml", "install-test.yml"])
def test_what_the_queue_leaves_runs_whole_every_week(name: str) -> None:
    # Weekly since 6 November 2026 (the owner): no pull request or queue runs it any more.
    text = (WORKFLOWS / name).read_text(encoding="utf-8")
    assert re.search(r'^\s*- cron: "\d+ \d+ \* \* \d"', text, re.M), name


# -- what the install test probes is install-relevant -------------------------------------------
# The install test's requests to the API (its smoke check, its own steps, the TLS run) and the
# routers that answer them, with every service, route and schema those import: the install test
# is the one check of these against a fresh install, so the queue never narrows them away.
_PROBE_SOURCES = (REPO / "scripts" / "smoke_check.sh", WORKFLOWS / "install-test.yml",
                  *sorted((REPO / "frontend" / "e2e-tls").glob("*.ts")))
_BACKEND = REPO / "backend"


def _routers_by_prefix() -> list[tuple[str, str]]:
    """(prefix, module) for every `include(api_router, "<module>", prefix=...)` in router.py
    (`later_routers.include`, which includes the module's router), the prefix of the module's own
    `APIRouter(prefix=...)` after it; a router with no prefix at all answers under every path ("")."""
    source = (_BACKEND / "app/api/v1/router.py").read_text(encoding="utf-8")
    assert "include_router(" not in source, "router.py includes through `include` alone"
    tree = ast.parse(source)
    found = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and getattr(node.func, "id", "") == "include"):
            continue
        target = node.args[1]
        assert isinstance(target, ast.Constant) and isinstance(target.value, str)
        prefix = next((k.value.value for k in node.keywords if k.arg == "prefix"), "")
        module = target.value
        own = re.search(r'^router = APIRouter\([^)]*prefix="([^"]*)"',
                        _module_file(module).read_text(encoding="utf-8"), re.M)
        found.append((prefix + (own[1] if own else ""), module))
    return found


def _module_file(module: str) -> Path | None:
    base = _BACKEND / module.replace(".", "/")
    for path in (base.with_suffix(".py"), base / "__init__.py"):
        if path.is_file():
            return path
    return None


def _app_imports(path: Path) -> set[str]:
    names = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("app."):
            names.add(node.module)
            names.update(f"{node.module}.{alias.name}" for alias in node.names)
        elif isinstance(node, ast.Import):
            names.update(a.name for a in node.names if a.name.startswith("app."))
    return {n for n in names if _module_file(n)}


def _probed_files() -> list[str]:
    probes = {m for src in _PROBE_SOURCES
              for m in re.findall(r"/api/v1(/[\w-]+(?:/[\w-]+)*)", src.read_text(encoding="utf-8"))}
    routers = _routers_by_prefix()
    todo = []
    for probe in probes:
        owners = [mod for prefix, mod in routers
                  if probe == prefix or probe.startswith(prefix + "/") or not prefix]
        assert any(prefix and (probe == prefix or probe.startswith(prefix + "/"))
                   for prefix, _ in routers), probe
        todo += owners
    seen: set[str] = set()
    files = set()
    while todo:
        module = todo.pop()
        if module in seen:
            continue
        seen.add(module)
        path = _module_file(module)
        assert path is not None, module
        rel = path.relative_to(REPO).as_posix()
        if rel.startswith(scope._INSTALL_NARROWED):
            files.add(rel)
            todo += _app_imports(path)
    return sorted(files)


def test_the_install_test_probes_what_these_tests_read() -> None:
    files = _probed_files()
    for name in ("endpoints/auth.py", "endpoints/founding.py", "endpoints/waitlist.py",
                 "services/waitlist.py"):
        assert any(f.endswith(name) for f in files), name


def test_every_service_route_and_schema_the_install_test_probes_runs_it() -> None:
    missed = [f for f in _probed_files() if not scope._install_queue_reach(f)]
    assert missed == [], "add these to _INSTALL_WORDS in scripts/ci_scope.py"


# -- what the install runs is install-relevant ---------------------------------------------------
def test_what_the_install_runs_is_the_scripts_it_names_and_their_imports() -> None:
    run = scope._install_run_files()
    assert run is not None
    for path in ("backend/scripts/init_db.py", "backend/scripts/rotate_secret.py",
                 "backend/app/services/merchant_fixture.py", "backend/app/services/fx.py"):
        assert path in run, path
    missed = [f for f in run if f.startswith(scope._INSTALL_NARROWED)
              and not scope._install_queue_reach(f)]
    assert missed == []


def test_the_walk_follows_a_relative_import_and_stops_at_what_nothing_imports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name, text in (("install.sh", "uv run python -m scripts.init_db\n"),
                       ("scripts/apply_update.sh", ""), ("backend/balance.service", ""),
                       ("backend/scripts/init_db.py", "from app.services import a\n"),
                       ("backend/app/services/__init__.py", ""),
                       ("backend/app/services/a.py", "from . import b\nfrom .c import f\n"),
                       ("backend/app/services/b.py", "import os\n"),
                       ("backend/app/services/c.py", ""),
                       ("backend/app/services/d.py", "")):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    monkeypatch.setattr(scope, "_REPO", str(tmp_path))
    monkeypatch.setattr(scope, "_INSTALL_RUN", [])
    assert scope._install_run_files() == {
        "backend/scripts/init_db.py", "backend/app/services/__init__.py",
        "backend/app/services/a.py", "backend/app/services/b.py", "backend/app/services/c.py"}


@pytest.mark.parametrize("case", ["a runner gone", "init_db unnamed", "a script gone"])
def test_an_install_whose_scripts_cannot_be_read_runs_the_install_test_on_a_money_service(
    case: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = "backend/app/services/budget_rollover.py"
    assert _answer("install", [path]) is False
    names = {"a runner gone": "", "init_db unnamed": "python -m scripts.seed\n",
             "a script gone": "python -m scripts.init_db\npython -m scripts.gone\n"}[case]
    for name, text in (("install.sh", names), ("scripts/apply_update.sh", ""),
                       ("backend/balance.service", ""), ("backend/scripts/init_db.py", ""),
                       ("backend/scripts/seed.py", "")):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    if case == "a runner gone":
        (tmp_path / "backend/balance.service").unlink()
    monkeypatch.setattr(scope, "_REPO", str(tmp_path))
    monkeypatch.setattr(scope, "_INSTALL_RUN", [])
    assert scope._install_run_files() is None
    assert _answer("install", [path]) is True


# -- an import a fresh install may lack runs it -----------------------------------------------------
@pytest.mark.parametrize("line", [
    "import rich", "    from rich.console import Console", "import os, rich as r",
    "from markdown_it import MarkdownIt", "x = 1; import yaml", "mod = importlib.import_module(n)",
    "__import__('pygments')", "import sqlalchemy  # already a runtime package: in doubt it runs",
    "# import requests",
])
def test_an_added_import_from_outside_the_app_and_the_standard_library_counts(line: str) -> None:
    assert scope._new_outside_import(["x = 2", line]) == line


@pytest.mark.parametrize("line", [
    "from app.services import fx", "import app.core.config", "from . import b",
    "from .c import f", "import json", "import os.path, re as regex",
    "from collections.abc import Callable", "from __future__ import annotations",
    "from typing import (", "    Any,", "x = important(1)", "",
])
def test_an_added_line_that_imports_nothing_new_does_not(line: str) -> None:
    assert scope._new_outside_import([line]) is None


def test_an_import_continued_over_a_backslash_counts() -> None:
    assert scope._new_outside_import(["import \\", "    requests"]) is not None
    assert scope._new_outside_import(["import os, \\", "    json"]) is None


MONEY = ["backend/app/services/budget_rollover.py", "README.md"]


@pytest.mark.parametrize(("added", "runs"), [
    (None, True),                                     # no reader: fail closed
    (lambda paths: None, True),                        # the diff unread: fail closed
    (lambda paths: ["from rich import print"], True),  # a dev-only package
    (lambda paths: ["total = 2", "from app.services import fx"], False),
    (lambda paths: [], False),
])
def test_the_install_test_reads_what_a_skipped_service_adds(added, runs: bool) -> None:  # noqa: ANN001 — a stand-in reader per case, typed in ci_scope.install_scope
    assert scope.install_scope(event="merge_group", changed=MONEY, added=added)[0] is runs


def test_the_reader_is_asked_for_the_narrowed_paths_alone() -> None:
    asked = []
    scope.install_scope(event="merge_group", changed=MONEY,
                        added=lambda paths: asked.append(paths) or [])
    assert asked == [["backend/app/services/budget_rollover.py"]]


@pytest.mark.parametrize(("text", "runs"), [
    ("from rich.console import Console\nx = 2\n", "true"),
    ("import json\nfrom app.services import fx\nx = 2\n", "false"),
])
def test_a_group_that_imports_a_package_into_a_money_service_installs_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str, runs: str,
) -> None:
    work = _queue(tmp_path, (("backend/app/services/budget_rollover.py", text),
                             ("README.md", "two\n")))
    monkeypatch.setenv("MERGE_GROUP_BASE_REF", "refs/heads/main")
    got = _run(work, monkeypatch, "merge_group", QUEUE_REF,
               backend_test_select.Answer(False, "one", ("tests/test_a.py",)))
    assert got["install"] == runs


def test_the_added_lines_are_unread_without_a_base_or_with_a_base_git_cannot_find(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    work = _queue(tmp_path)
    monkeypatch.chdir(work)
    assert scope._added_lines(None, ["app.py"]) is None
    assert scope._added_lines("0" * 40, ["app.py"]) is None
    assert scope._added_lines("origin/main", ["app.py"]) == ["x = 2"]


_SERVICE = "backend/app/services/budget_rollover.py"
_NOTHING_NEW = "import json\nfrom app.services import fx\nx = 2\n"


@pytest.mark.parametrize(("base", "path", "text", "runs"), [
    ((), _SERVICE, _NOTHING_NEW, "false"),  # read: it imports nothing new, so no install test
    (((".gitattributes", "*.py -diff\n"),), _SERVICE, _NOTHING_NEW, "true"),
    (((".gitattributes", "backend/app/services/*.py -diff\n"),), _SERVICE, _NOTHING_NEW, "true"),
    ((), _SERVICE, "import json\x00\nx = 2\n", "true"),
    ((), "backend/scripts/fix_pending_pot_moves.py", "import json\x00\nx = 2\n", "true"),
])
def test_a_python_file_git_reads_as_binary_runs_the_install_test(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    base: tuple[tuple[str, str], ...], path: str, text: str, runs: str,
) -> None:
    # A binary diff has no added lines: the import it may add is unread, so it fails closed (#2444).
    work = _queue(tmp_path, ((path, text), ("README.md", "two\n")), base=base)
    monkeypatch.setenv("MERGE_GROUP_BASE_REF", "refs/heads/main")
    got = _run(work, monkeypatch, "merge_group", QUEUE_REF,
               backend_test_select.Answer(False, "one", ("tests/test_a.py",)))
    assert got["install"] == runs
    assert (scope._added_lines("origin/main", [path]) is None) == (runs == "true")


def test_a_diff_that_is_not_utf8_is_unread(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    work = _queue(tmp_path, ((_SERVICE, _NOTHING_NEW), ("README.md", "two\n")))
    monkeypatch.chdir(work)
    assert scope._added_lines("origin/main", [_SERVICE]) is not None
    (work / _SERVICE).write_bytes(b"import json  # caf\xe9\n")  # Latin-1: text to Git, not UTF-8
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qam", "latin"],
                   cwd=work, check=True, capture_output=True)
    assert scope._added_lines("origin/main", [_SERVICE]) is None


# -- every doubt still runs ----------------------------------------------------------------------


@pytest.mark.parametrize("changed", [None, [], [""]])
@pytest.mark.parametrize("area", QUEUE_ANSWERS)
def test_an_unknown_or_empty_group_runs_every_answer(area: str, changed: list[str] | None) -> None:
    assert _answer(area, changed) is True


@pytest.mark.parametrize("area", scope.AREAS)
def test_a_group_whose_base_is_unknown_runs_every_area(area: str) -> None:
    assert _answer(area, ["README.md"], group_known=False) is True


@pytest.mark.parametrize("area", ["frontend", "landing", "app", "install", "ceiling", "zap"])
def test_a_path_nobody_placed_runs_it(area: str) -> None:
    assert _answer(area, ["README.md", "newtree/thing.bin"]) is True


def test_an_unreadable_hook_runs_the_install_test_on_a_money_service(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = "backend/app/services/budget_rollover.py"
    assert _answer("install", [path]) is False
    monkeypatch.setattr(scope, "_HOOK", str(REPO / "no-such-hook.py"))
    monkeypatch.setattr(scope, "_LABELLED", [])
    monkeypatch.setattr(scope, "_RULES_READ", [])
    assert _answer("install", [path]) is True
    for area in ("migrations", "drill"):  # everything is protected
        assert _answer(area, ["frontend/src/app/page.tsx"]) is True


# -- a pull request answers as before ------------------------------------------------------------


@pytest.mark.parametrize(("area", "paths"), [c for c in SKIPS + RUNS if c[0] != "install"])
def test_a_pull_request_answers_as_before(area: str, paths: list[str]) -> None:
    assert _answer(area, paths, event="pull_request") is _before(area, paths)


@pytest.mark.parametrize(("area", "paths"), [c for c in SKIPS if c[0] in ("frontend", "landing",
                                                                            "app")])
def test_what_the_queue_skips_of_a_listed_area_its_list_skips_too(
    area: str, paths: list[str],
) -> None:
    # The queue never runs less than the list itself allows: what it skips, the list skips too
    # on every path that is not under `.github/` and not protected.
    for p in paths:
        if not p.startswith(".github/") and not scope.protected(p):
            assert scope.UNREACHED[area](p), p


@pytest.mark.parametrize("paths", [["backend/app/services/budget_rollover.py"],
                                   [".github/workflows/ci.yml"]])
def test_a_pull_request_still_runs_no_install_test(paths: list[str]) -> None:
    assert _answer("install", paths, event="pull_request") is False


# -- protected paths still run the backend, the migrations and the drill -------------------------

PROTECTED = [
    "backend/app/services/budget_rollover.py",   # money
    "backend/app/schemas/money.py",              # money
    "backend/app/api/v1/endpoints/auth.py",      # auth
    "backend/app/services/tenant_limits.py",     # tenant
    "backend/app/core/session.py",               # session
    "backend/alembic/versions/0002_x.py",        # a migration
    "install.sh",                                # the installer
]


@pytest.mark.parametrize("path", PROTECTED)
def test_a_protected_path_runs_the_whole_backend_the_migrations_and_the_drill(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: str,
) -> None:
    assert scope.protected(path)
    # Entry 1 changes the protected path, entry 2 a README only: the group's diff holds both.
    work = _queue(tmp_path, ((path, "x = 2\n"), ("README.md", "two\n")))
    monkeypatch.setenv("MERGE_GROUP_BASE_REF", "refs/heads/main")
    got = _run(work, monkeypatch, "merge_group", QUEUE_REF,
               backend_test_select.Answer(False, "one", ("tests/test_a.py",)))
    assert (got["heavy"], got["migrations"], got["drill"], got["codeql"]) == ("true",) * 4
    assert (got["pick"], got["matrix"], got["files"]) == ("true", scope.FULL_MATRIX, "")


def test_a_migration_and_a_readme_leave_the_cold_build_and_the_headers_to_the_night(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    work = _queue(tmp_path, (("backend/alembic/versions/0002_x.py", "x = 2\n"),
                             ("README.md", "two\n")))
    monkeypatch.setenv("MERGE_GROUP_BASE_REF", "refs/heads/main")
    got = _run(work, monkeypatch, "merge_group", QUEUE_REF,
               backend_test_select.Answer(False, "one", ("tests/test_a.py",)))
    assert (got["ceiling"], got["zap"]) == ("false", "false")
    assert {got[a] for a in set(scope.AREAS) - {"ceiling", "zap"}} == {"true"}
    assert got["install"] == "true"


def test_a_workflow_only_group_runs_its_own_jobs_and_the_backend_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    work = _queue(tmp_path, ((".github/workflows/zap-baseline.yml", "on: push\n"),
                             ("README.md", "two\n")))
    monkeypatch.setenv("MERGE_GROUP_BASE_REF", "refs/heads/main")
    got = _run(work, monkeypatch, "merge_group", QUEUE_REF,
               backend_test_select.Answer(False, "one", ("tests/test_a.py",)))
    assert got["zap"] == "true"
    assert {got[a] for a in ("landing", "app", "ceiling")} == {"false"}
    # `frontend` runs on the README (help:check); `.github/` stays protected for the rest.
    assert (got["frontend"], got["migrations"], got["drill"], got["codeql"]) == ("true",) * 4
    assert got["install"] == "true"
    assert (got["pick"], got["matrix"], got["files"]) == ("true", scope.FULL_MATRIX, "")
