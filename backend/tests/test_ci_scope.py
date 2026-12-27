"""What an event runs in CI (#1854): the rules of `scripts/ci_scope.py`, and the workflows' side.

September 2026 billed 73,273 Actions minutes against 50,000 included; a third were pushes to main
that re-ran a tree the pull request had just passed, and a Markdown-only pull request ran the E2E
suite, the install test and the build ceiling like any other. The scope job now skips those. Two
ways it could go wrong are held here: a rule that skips what it must not (a code change read as
Markdown, a rename to `.md` included, a lookup that fails read as "tested", a run that did not
conclude `success` counted, a tree a run passed without R2's wordlist skipped on main), and a
workflow whose skip is fail-open, read as its whole condition (#1996).
"""
from __future__ import annotations

import ast
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))

import backend_test_select  # noqa: E402 — the scripts directory is put on the path first
import ci_scope as scope  # noqa: E402 — the scripts directory is put on the path first

WORKFLOWS = REPO / ".github" / "workflows"
SCOPED = ("ci.yml",)


def _never() -> bool:
    # `pytest.fail` raises past the script's `except Exception`, which runs everything on an error.
    pytest.fail("a lookup ran where it must not")


# -- the rules -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("paths", "expected"),
    [
        (["docs/rules/frontend.md"], True),
        (["README.md", "docs/self-hosting/expose.md", ".github/PULL_REQUEST_TEMPLATE.md"], True),
        (["docs/help/getting-started.md"], False),  # the app's help source
        (["docs/rules/frontend.md", "frontend/src/app/page.tsx"], False),
        (["docs/figures/flow.svg"], False),
        ([], False),  # nothing known is not "Markdown only"
        ([""], False),
    ],
)
def test_markdown_only(paths: list[str], expected: bool) -> None:
    assert scope.markdown_only(paths) is expected


def test_a_push_to_main_of_a_tested_tree_runs_nothing() -> None:
    got = scope.decide(event="push", ref="refs/heads/main", changed=["backend/app/main.py"],
                       single_commit=True, tree_tested=lambda: True, r2_checked=lambda: True)
    assert (got.light, got.tests, got.heavy, got.r2) == (False, False, False, False)


def test_a_push_to_main_of_a_tree_tested_without_the_wordlist_runs_r2_only() -> None:
    # A Dependabot or fork run gets no secret: it passed the tree with R2 unchecked (#1996).
    got = scope.decide(event="push", ref="refs/heads/main", changed=["backend/uv.lock"],
                       single_commit=True, tree_tested=lambda: True, r2_checked=lambda: False)
    assert (got.light, got.tests, got.heavy, got.r2) == (False, False, False, True)


def test_a_failed_r2_lookup_runs_everything() -> None:
    def broken() -> bool:
        raise OSError("api down")

    got = scope.decide(event="push", ref="refs/heads/main", changed=["backend/app/main.py"],
                       single_commit=True, tree_tested=lambda: True, r2_checked=broken)
    # Everything runs, R2 in the repo checks among it: a job of its own would run it twice.
    assert (got.light, got.tests, got.heavy, got.r2) == (True, True, True, False)


def test_a_push_to_main_of_an_untested_tree_runs_everything() -> None:
    got = scope.decide(event="push", ref="refs/heads/main", changed=["backend/app/main.py"],
                       single_commit=True, tree_tested=lambda: False, r2_checked=_never)
    assert (got.light, got.tests, got.heavy, got.r2) == (True, True, True, False)
    assert got.cover


def test_a_failed_lookup_runs_everything() -> None:
    def broken() -> bool:
        raise OSError("api down")

    got = scope.decide(event="push", ref="refs/heads/main", changed=["backend/app/main.py"],
                       single_commit=True, tree_tested=broken, r2_checked=_never)
    assert (got.light, got.tests, got.heavy) == (True, True, True)
    assert got.cover


def test_a_markdown_pull_request_runs_the_suites_and_no_heavy_job() -> None:
    got = scope.decide(event="pull_request", ref="refs/pull/7/merge",
                       changed=["docs/rules/frontend.md"], single_commit=True, tree_tested=_never,
                       r2_checked=_never)
    assert (got.light, got.tests, got.heavy) == (True, True, False)


def test_a_markdown_push_of_more_than_one_commit_runs_everything() -> None:
    # The diff is read against the first parent: the commits before it are not seen.
    got = scope.decide(event="push", ref="refs/heads/main", changed=["docs/rules/frontend.md"],
                       single_commit=False, tree_tested=lambda: False, r2_checked=_never)
    assert (got.light, got.tests, got.heavy) == (True, True, True)


@pytest.mark.parametrize("event", ["workflow_dispatch", ""])
def test_any_other_event_runs_everything(event: str) -> None:
    got = scope.decide(event=event, ref="refs/heads/main", changed=["README.md"],
                       single_commit=True, tree_tested=_never, r2_checked=_never)
    assert (got.light, got.tests, got.heavy) == (True, True, True)
    assert got.cover and not got.pick  # the whole backend suite under coverage (#2305)


# -- the backend suite (#2305) -------------------------------------------------------------------


def test_a_push_to_main_of_a_tested_tree_runs_no_backend_coverage() -> None:
    # The pull request ran a selection without coverage; the nightly run holds the floor, not a
    # push per merged pull request (about 66 job-minutes each).
    got = scope.decide(event="push", ref="refs/heads/main", changed=["backend/app/main.py"],
                       single_commit=True, tree_tested=lambda: True, r2_checked=lambda: True)
    assert (got.light, got.tests, got.heavy, got.r2, got.pick) == (False,) * 5
    assert not (got.cover or got.backend)


def test_a_push_to_main_of_a_tree_tested_without_the_wordlist_runs_r2_without_coverage() -> None:
    got = scope.decide(event="push", ref="refs/heads/main", changed=["backend/app/main.py"],
                       single_commit=True, tree_tested=lambda: True, r2_checked=lambda: False)
    assert got.r2
    assert not (got.light or got.tests or got.heavy or got.pick or got.cover or got.backend)


def test_a_push_to_main_of_an_untested_tree_still_runs_the_backend_coverage() -> None:
    got = scope.decide(event="push", ref="refs/heads/main", changed=["backend/app/main.py"],
                       single_commit=True, tree_tested=lambda: False, r2_checked=_never)
    assert got.cover and got.backend and not got.pick


@pytest.mark.parametrize("changed", [["backend/app/main.py"], ["README.md"], None])
def test_a_pull_request_picks_without_coverage(changed: list[str] | None) -> None:
    got = scope.decide(event="pull_request", ref="refs/pull/7/merge", changed=changed,
                       single_commit=True, tree_tested=_never, r2_checked=_never)
    assert got.pick and got.select and not got.cover
    assert got.tests and got.backend


@pytest.mark.parametrize("changed", [["backend/app/main.py"], ["README.md"], None])
def test_a_push_that_is_not_a_tested_tree_runs_the_coverage(changed: list[str] | None) -> None:
    got = scope.decide(event="push", ref="refs/heads/main", changed=changed, single_commit=True,
                       tree_tested=lambda: False, r2_checked=lambda: False)
    assert got.cover and not got.pick


def test_a_draft_runs_light_only() -> None:
    got = scope.decide(event="pull_request", ref="refs/pull/7/merge",
                       changed=["backend/app/main.py"], single_commit=True,
                       tree_tested=_never, r2_checked=_never, draft=True)
    assert (got.light, got.tests, got.heavy, got.r2) == (True, False, False, False)
    assert not (got.cover or got.pick or got.backend)


def test_draft_is_read_on_a_pull_request_only() -> None:
    got = scope.decide(event="push", ref="refs/heads/main", changed=["backend/app/main.py"],
                       single_commit=True, tree_tested=lambda: False,
                       r2_checked=lambda: False, draft=True)
    assert (got.light, got.tests, got.heavy) == (True, True, True)


def test_a_merge_group_runs_everything_and_the_backend_selection_without_coverage() -> None:
    for changed in (["backend/app/main.py"], None):
        got = scope.decide(event="merge_group", ref="refs/heads/gh-readonly-queue/main/pr-7-abc",
                           changed=changed, single_commit=True, tree_tested=_never,
                           r2_checked=_never)
        assert (got.light, got.tests, got.heavy) == (True, True, True)
    # The selection reads the group's combined diff; backend_pick runs it whole on any doubt.
    assert got.pick and got.select and got.group and not got.cover


def test_a_merge_group_of_markdown_only_runs_no_heavy_job_and_the_backend_selection() -> None:
    got = scope.decide(event="merge_group", ref="refs/heads/gh-readonly-queue/main/pr-7-abc",
                       changed=["docs/rules/frontend.md"], single_commit=True,
                       tree_tested=_never, r2_checked=_never)
    assert (got.light, got.tests, got.heavy) == (True, True, False)
    assert got.pick and got.select and got.group and not got.cover


def test_a_merge_group_reads_the_install_list_like_a_pull_request() -> None:
    assert scope.install_scope(event="merge_group", changed=["docs/rules/frontend.md"])[0] is False
    assert scope.install_scope(event="merge_group", changed=["install.sh"])[0] is True
    assert scope.install_scope(event="merge_group", changed=None)[0] is True


def test_the_night_runs_everything_and_the_backend_coverage() -> None:
    # The backstop of every selective answer: each job whole, the backend suite under coverage.
    got = scope.decide(event="schedule", ref="refs/heads/main", changed=["README.md"],
                       single_commit=True, tree_tested=_never, r2_checked=_never)
    assert (got.light, got.tests, got.heavy) == (True, True, True)
    assert (got.r2, got.pick) == (False, False)
    assert got.cover and got.backend
    for area in scope.AREAS:
        assert scope.area_scope(area, event="schedule", changed=["README.md"])[0] is True


def _stub_select(monkeypatch: pytest.MonkeyPatch, answer: backend_test_select.Answer) -> list:
    seen: list = []

    def select(changed: list[str] | None, tracked: list[str] | None = None, base_text=None):
        seen.append(changed if base_text is None else (changed, base_text))
        return answer

    monkeypatch.setattr(scope.backend_test_select, "select", select)
    return seen


PR = scope.Scope(True, True, True, "x", pick=True, select=True)


def test_backend_pick_sends_a_full_selection_to_every_shard(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_select(monkeypatch, backend_test_select.Answer(True, "core changed", ("tests/test_a.py",)))
    pick, matrix, files, skip, said = scope.backend_pick(PR, ["backend/app/core/config.py"])
    assert (pick, matrix, files) == (True, scope.FULL_MATRIX, "")
    assert json.loads(skip) == list(TOOLING)  # no CI tooling changed
    assert "core changed" in said


def test_backend_pick_sends_a_selection_in_as_many_shards_as_it_needs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    chosen = tuple(f"tests/test_{i}.py" for i in range(400))
    seen = _stub_select(monkeypatch, backend_test_select.Answer(False, "400 files", chosen))
    pick, matrix, files, _, _ = scope.backend_pick(PR, ["backend/app/services/x.py"])
    assert seen == [["backend/app/services/x.py"]]
    assert (pick, matrix) == (True, "[1, 2]")
    assert json.loads(files) == list(chosen)


def test_backend_pick_runs_no_job_for_an_empty_selection(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_select(monkeypatch, backend_test_select.Answer(False, "none", ()))
    assert scope.backend_pick(PR, ["frontend/x.ts"])[0] is False


GROUP = scope.Scope(True, True, True, "x", pick=True, select=True, group=True)


def test_backend_pick_takes_the_whole_suite_without_a_selection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen = _stub_select(monkeypatch, backend_test_select.Answer(False, "none", ()))
    merge = scope.Scope(True, True, True, "x", pick=True)
    assert scope.backend_pick(merge, ["frontend/x.ts"])[:3] == (True, scope.FULL_MATRIX, "")
    assert seen == []  # no selection is computed
    assert scope.backend_pick(scope.Scope(True, True, True, "x"), None)[0] is False


def test_backend_pick_selects_a_group_on_its_combined_diff(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _stub_select(monkeypatch, backend_test_select.Answer(False, "one", ("tests/test_a.py",)))
    pick, matrix, files, _, _ = scope.backend_pick(GROUP, ["backend/app/services/x.py"], "abc123")
    assert (pick, matrix, json.loads(files)) == (True, "[1]", ["tests/test_a.py"])
    (changed, base_text), = seen
    assert changed == ["backend/app/services/x.py"]
    # Rules 2b and 4b compare with where HEAD leaves main, not with the entry before it.
    calls: list = []
    monkeypatch.setattr(scope.backend_test_select, "_base_text",
                        lambda path, base="HEAD^1": calls.append((path, base)))
    base_text("backend/pyproject.toml")
    assert calls == [("backend/pyproject.toml", "abc123")]


@pytest.mark.parametrize(
    ("changed", "base"),
    [
        (["backend/app/services/x.py"], None),  # the group's base is unknown
        (None, "abc123"),  # the diff is unknown
        ([], "abc123"),
        (["backend/app/services/x.py", "backend/alembic/versions/0002_x.py"], "abc123"),
        (["backend/app/services/x.py", ".github/workflows/ci.yml"], "abc123"),
        (["backend/app/services/x.py", "frontend/package-lock.json"], "abc123"),
        (["backend/app/services/x.py", "scripts/backend_test_select.py"], "abc123"),
    ],
)
def test_backend_pick_takes_the_whole_suite_for_a_group_in_doubt_or_protected(
    monkeypatch: pytest.MonkeyPatch, changed: list[str] | None, base: str | None,
) -> None:
    seen = _stub_select(monkeypatch, backend_test_select.Answer(False, "none", ()))
    assert scope.backend_pick(GROUP, changed, base)[:3] == (True, scope.FULL_MATRIX, "")
    assert seen == []


# -- the CI-tooling tests leave a run that changes no CI tooling ----------------------------------

TOOLING = backend_test_select.ci_tooling_tests()
APP_ONLY = ["backend/app/services/x_service.py", "frontend/src/x_view.tsx", "docs/x_guide.md"]


def test_every_ci_tooling_test_is_in_the_suite() -> None:
    # A renamed or deleted file left on the list would quietly run nowhere but the full run.
    assert set(TOOLING) <= set(backend_test_select.suite_files())
    assert len(set(TOOLING)) == len(TOOLING)


# What may be left out is CI tooling and nothing else: a test of money, auth, tenant isolation, a
# migration or the data's integrity always runs where its change runs. A name must be one of the
# CI-tooling forms below and name none of those areas, and the file imports no app code and asks
# for none of the conftest fixtures that open the app or its database.
_TOOLING_NAME = re.compile(
    r"^tests/test_(?:ci_|check_|mutation_|mutmut_|shard_|scheduled_runs_"
    r"|self_hosted_jobs_|workflow_|zap_|preflight_|pr_touched_|required_checks_)[a-z0-9_]*\.py$")
_APP_AREA = re.compile(
    r"money|financ|transaction|budget|account|auth|passkey|webauthn|totp|2fa|password"
    r"|login|tenant|isolation|cloud|migrat|alembic|integrity|backup|restore|crypto|encrypt"
    r"|vault|install|update|import|export")
_APP_FIXTURES = {"setup_database", "db_session", "fresh_installation", "base_currency",
                 "own_session", "client", "backup_folders_in_tmp"}


def _app_reach(source: str) -> list[str]:
    """What in a test file's source opens the app: an import of `app` or an app fixture."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found += [a.name for a in node.names if a.name.split(".")[0] == "app"]
        elif isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "app":
            found.append(node.module or "")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = node.args.posonlyargs + node.args.args + node.args.kwonlyargs
            found += [a.arg for a in args if a.arg in _APP_FIXTURES]
    return found


def test_the_ci_tooling_list_holds_no_app_test() -> None:
    backend = Path(backend_test_select.ROOT) / "backend"
    for name in TOOLING:
        assert _TOOLING_NAME.match(name), f"{name}: not a CI-tooling test"
        assert not _APP_AREA.search(name), f"{name}: names an app area"
        assert not _app_reach((backend / name).read_text(encoding="utf-8")), name


@pytest.mark.parametrize("name", [
    "tests/test_money_rounding.py", "tests/test_auth_session.py", "tests/test_x_view.py",
    "tests/test_ci_tenant_isolation.py", "tests/test_check_migration_heads.py",
    "tests/test_ci_backup_integrity.py",
])
def test_a_name_outside_ci_tooling_is_refused(name: str) -> None:
    assert not _TOOLING_NAME.match(name) or _APP_AREA.search(name)


@pytest.mark.parametrize("source", [
    "import app.services.x_service\n",
    "from app.core import x\n",
    "from app import models\n",
    "def test_x(db_session):\n    pass\n",
    "async def test_x(client):\n    pass\n",
])
def test_a_test_that_opens_the_app_is_refused(source: str) -> None:
    assert _app_reach(source)


def test_a_ci_tooling_test_reaches_no_app() -> None:
    assert _app_reach("import json\nfrom pathlib import Path\ndef test_x(tmp_path):\n    pass\n") == []


@pytest.mark.parametrize("answer", [
    backend_test_select.Answer(True, "core changed", ()),  # the whole suite
    backend_test_select.Answer(False, "some", ("tests/test_a.py", *TOOLING)),  # a selection
])
def test_a_pull_request_that_changes_no_ci_tooling_leaves_the_ci_tooling_tests_out(
    monkeypatch: pytest.MonkeyPatch, answer: backend_test_select.Answer,
) -> None:
    _stub_select(monkeypatch, answer)
    pick, matrix, files, skip, said = scope.backend_pick(PR, APP_ONLY)
    assert pick and json.loads(skip) == list(TOOLING)
    assert "CI-tooling" in said
    if answer.full:
        assert (matrix, files) == (scope.FULL_MATRIX, "")  # the whole suite, less `skip` in the split
    else:
        assert (matrix, json.loads(files)) == ("[1]", ["tests/test_a.py"])


def test_a_selection_of_ci_tooling_tests_alone_runs_no_job_without_a_ci_tooling_change(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_select(monkeypatch, backend_test_select.Answer(False, "scanners", TOOLING[:3]))
    assert scope.backend_pick(PR, APP_ONLY)[0] is False


# A path under each trigger directory, each trigger file, and a CI-tooling test itself. The names
# are made up or built here, so that this file names no tooling file and reaches no more of the tree.
TOOLING_CHANGES = (
    ".github/workflows/x.yml", ".github/x.yml", ".claude/hooks/x_hook.py", "scripts/x_check.py",
    "scripts/x_data.json", "backend/scripts/x_tool.py",
    *(t for t in backend_test_select.CI_TOOLING_TRIGGERS if not t.endswith("/")),
    *(f"backend/{t}" for t in TOOLING),
)


@pytest.mark.parametrize("full", [True, False])
def test_a_change_to_ci_tooling_runs_the_ci_tooling_tests(
    monkeypatch: pytest.MonkeyPatch, full: bool,
) -> None:
    chosen = ("tests/test_a.py", *TOOLING)
    _stub_select(monkeypatch, backend_test_select.Answer(full, "x", chosen))
    for tooling in TOOLING_CHANGES:
        pick, _, files, skip, said = scope.backend_pick(PR, [*APP_ONLY, tooling])
        assert (pick, skip) == (True, ""), tooling
        assert "CI-tooling" not in said, tooling
        assert files == ("" if full else json.dumps(list(chosen))), tooling


@pytest.mark.parametrize("changed", [None, []])
def test_an_unknown_or_empty_diff_runs_the_ci_tooling_tests(
    monkeypatch: pytest.MonkeyPatch, changed: list[str] | None,
) -> None:
    _stub_select(monkeypatch, backend_test_select.Answer(True, "the diff could not be read", ()))
    assert scope.backend_pick(PR, changed)[3] == ""
    assert scope.backend_pick(GROUP, changed, "abc123")[3] == ""
    assert backend_test_select.ci_tooling_skip(changed) == ()


def test_a_failed_selection_runs_the_ci_tooling_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    # Rule 5: the selection itself failed, so nothing it might say about the diff is trusted.
    _stub_select(monkeypatch, backend_test_select.Answer(True, "the selection failed (X)", (),
                                                         failed=True))
    assert scope.backend_pick(PR, APP_ONLY)[:4] == (True, scope.FULL_MATRIX, "", "")
    # The real selection marks it: a tree it cannot read raises inside, and the answer says failed.
    monkeypatch.setattr(backend_test_select, "_select",
                        lambda *a: (_ for _ in ()).throw(OSError("unreadable")))
    answer = backend_test_select.select(APP_ONLY)
    assert answer.full and answer.failed
    assert backend_test_select.ci_tooling_skip(APP_ONLY, answer) == ()


@pytest.mark.parametrize("text", [None, "not json", '{"tests": "tests/test_a.py"}', '{"other": []}'])
def test_a_list_that_does_not_load_leaves_nothing_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str | None,
) -> None:
    listing = tmp_path / "ci_tooling_tests.json"
    if text is not None:
        listing.write_text(text, encoding="utf-8")
    monkeypatch.setattr(backend_test_select, "CI_TOOLING", listing)
    assert backend_test_select.ci_tooling_tests() == ()
    assert backend_test_select.ci_tooling_skip(APP_ONLY) == ()


def test_a_group_leaves_the_ci_tooling_tests_out_only_when_it_changes_no_ci_tooling(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen = _stub_select(monkeypatch, backend_test_select.Answer(False, "none", ()))
    # A protected app path: the whole suite, the CI-tooling tests left out.
    got = scope.backend_pick(GROUP, [*APP_ONLY, "backend/alembic/versions/0002_x.py"], "abc123")
    assert got[:3] == (True, scope.FULL_MATRIX, "") and json.loads(got[3]) == list(TOOLING)
    # The group's combined diff touches a workflow: the whole suite, the CI-tooling tests in it.
    got = scope.backend_pick(GROUP, [*APP_ONLY, "backend/alembic/versions/0002_x.py",
                                     ".github/workflows/ci.yml"], "abc123")
    assert got[:4] == (True, scope.FULL_MATRIX, "", "")
    # A selected group whose diff touches a CI script keeps the tooling tests the selection named.
    _stub_select(monkeypatch, backend_test_select.Answer(False, "x", ("tests/test_ci_scope.py",)))
    got = scope.backend_pick(GROUP, [*APP_ONLY, "scripts/x_check.py"], "abc123")
    assert (got[0], json.loads(got[2]), got[3]) == (True, ["tests/test_ci_scope.py"], "")
    assert seen == []  # the protected group computed no selection


def test_the_runs_without_a_selection_leave_nothing_out(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_select(monkeypatch, backend_test_select.Answer(False, "none", ()))
    merge = scope.Scope(True, True, True, "x", pick=True)
    assert scope.backend_pick(merge, APP_ONLY)[3] == ""
    assert scope.backend_pick(scope.Scope(True, True, True, "x", cover=True), APP_ONLY)[3] == ""


def test_the_full_run_under_coverage_knows_no_skip() -> None:
    # The nightly and main's untested push split with shard_tests.py, which never reads `skip`.
    jobs = _jobs((WORKFLOWS / "ci.yml").read_text(encoding="utf-8"))
    assert "outputs.skip" not in jobs["backend-test"] and "BACKEND_SKIP" not in jobs["backend-test"]
    assert "shard_tests.py" in jobs["backend-test"]
    assert "      skip: ${{ steps.scope.outputs.skip }}" in jobs["scope"]


def test_an_unreadable_diff_runs_everything() -> None:
    got = scope.decide(event="pull_request", ref="refs/pull/7/merge", changed=None,
                       single_commit=True, tree_tested=_never, r2_checked=_never)
    assert (got.light, got.tests, got.heavy) == (True, True, True)


# -- the lookup ----------------------------------------------------------------------------------


def test_a_pull_request_runs_no_install_test_draft_or_not() -> None:
    # The merge queue runs it (the owner, 15 October 2026).
    assert scope.install_scope(event="pull_request", changed=["install.sh"], draft=True)[0] is False
    assert scope.install_scope(event="pull_request", changed=["install.sh"])[0] is False


def _lookup(monkeypatch: pytest.MonkeyPatch, artefacts: list[dict], runs: dict[int, dict],
            prefix: str = "tested-tree") -> bool:
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")

    def api(path: str) -> dict:
        if "/artifacts?" in path:
            assert f"name={prefix}-ci-abc123&" in path
            return {"artifacts": artefacts}
        return runs[int(path.rsplit("/", 1)[1])]

    monkeypatch.setattr(scope, "_api", api)
    return scope.tree_tested_on_github("ci", "abc123", ".github/workflows/ci.yml", prefix)


GOOD_RUN = {"event": "pull_request", "conclusion": "success", "path": ".github/workflows/ci.yml",
            "head_repository": {"full_name": "o/r"}}


@pytest.mark.parametrize("event", ["pull_request", "merge_group"])
@pytest.mark.parametrize("prefix", ["tested-tree", "r2-checked"])
def test_the_lookup_counts_a_successful_pull_request_or_merge_group_run(
    monkeypatch: pytest.MonkeyPatch, prefix: str, event: str
) -> None:
    assert _lookup(monkeypatch, [{"expired": False, "workflow_run": {"id": 1}}],
                   {1: {**GOOD_RUN, "event": event}}, prefix)


@pytest.mark.parametrize(
    ("artefact", "run"),
    [
        ({"expired": True, "workflow_run": {"id": 1}}, GOOD_RUN),
        ({"expired": False, "workflow_run": {"id": 1}}, {**GOOD_RUN, "event": "push"}),
        ({"expired": False, "workflow_run": {"id": 1}}, {**GOOD_RUN, "event": "schedule"}),
        ({"expired": False, "workflow_run": {"id": 1}}, {**GOOD_RUN, "conclusion": "failure"}),
        ({"expired": False, "workflow_run": {"id": 1}}, {**GOOD_RUN, "conclusion": None}),
        ({"expired": False, "workflow_run": {"id": 1}},
         {**GOOD_RUN, "path": ".github/workflows/install-test.yml"}),
        ({"expired": False, "workflow_run": {}}, GOOD_RUN),
        # A fork's run runs its own head's workflow file, which can upload any marker it likes.
        ({"expired": False, "workflow_run": {"id": 1}}, {**GOOD_RUN, "head_repository": {"full_name": "f/r"}}),
        ({"expired": False, "workflow_run": {"id": 1}}, {**GOOD_RUN, "head_repository": None}),
    ],
)
def test_the_lookup_refuses_anything_else(
    monkeypatch: pytest.MonkeyPatch, artefact: dict, run: dict
) -> None:
    assert not _lookup(monkeypatch, [artefact], {1: run})


# -- the script end to end, on a real git history ------------------------------------------------


def _repo(tmp_path: Path, second: dict[str, str], rename: tuple[str, str] | None = None) -> Path:
    def git(*args: str) -> None:
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True)

    git("init", "-q")
    # Git's default since 2.9, set here so that no runner's own config can hide a rename.
    git("config", "diff.renames", "true")
    (tmp_path / "README.md").write_text("one\n")
    (tmp_path / "app.py").write_text("x = 1\n")
    git("add", ".")
    git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "one")
    if rename:
        git("mv", *rename)
    for name, text in second.items():
        (tmp_path / name).write_text(text)
    git("add", ".")
    git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "two")
    return tmp_path


def _run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, event: str,
         ref: str = "refs/pull/7/merge",
         answer: backend_test_select.Answer | None = None) -> dict[str, str]:
    out = tmp_path / "out.txt"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GITHUB_EVENT_NAME", event)
    monkeypatch.setenv("GITHUB_REF", ref)
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    # The backend selection reads the real tree; these cases are about the other answers.
    _stub_select(monkeypatch, answer or backend_test_select.Answer(True, "stub", ()))
    assert scope.main(["ci_scope.py", "ci"]) == 0
    return dict(line.split("=", 1) for line in out.read_text().splitlines())


def test_the_script_skips_heavy_for_a_markdown_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    got = _run(_repo(tmp_path, {"README.md": "two\n"}), monkeypatch, "pull_request")
    assert (got["light"], got["tests"], got["heavy"]) == ("true", "true", "false")
    assert got["r2"] == "false"
    assert re.fullmatch(r"[0-9a-f]{40}", got["tree"])


def test_the_script_runs_everything_for_a_code_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    got = _run(_repo(tmp_path, {"README.md": "two\n", "app.py": "x = 2\n"}), monkeypatch,
               "pull_request")
    assert (got["light"], got["tests"], got["heavy"]) == ("true", "true", "true")


def test_the_script_runs_everything_for_code_renamed_to_markdown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # With rename detection the diff names `app.md` alone, and a source file reads as Markdown.
    got = _run(_repo(tmp_path, {}, rename=("app.py", "app.md")), monkeypatch, "pull_request")
    assert (got["light"], got["tests"], got["heavy"]) == ("true", "true", "true")


def test_the_script_still_skips_heavy_for_markdown_renamed_to_markdown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    got = _run(_repo(tmp_path, {}, rename=("README.md", "NOTES.md")), monkeypatch, "pull_request")
    assert (got["light"], got["tests"], got["heavy"]) == ("true", "true", "false")


@pytest.mark.parametrize(("r2_marker", "r2"), [(False, "true"), (True, "false")])
def test_the_script_runs_r2_on_main_only_for_a_tree_passed_without_the_wordlist(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, r2_marker: bool, r2: str
) -> None:
    # The pull request's run left its tree and concluded `success`; a run without the secret left
    # no `r2-checked` marker beside it.
    repo = _repo(tmp_path, {"app.py": "x = 2\n"})
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("GITHUB_WORKFLOW_REF", "o/r/.github/workflows/ci.yml@refs/heads/main")
    monkeypatch.setenv("PUSH_BEFORE", subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD^1"], check=True, capture_output=True, text=True,
    ).stdout.strip())
    asked: list[str] = []

    def api(path: str) -> dict:
        if "/artifacts?" in path:
            name = path.split("name=", 1)[1].split("&", 1)[0]
            asked.append(name)
            found = name.startswith("tested-tree-") or r2_marker
            return {"artifacts": [{"expired": False, "workflow_run": {"id": 1}}] if found else []}
        return GOOD_RUN

    monkeypatch.setattr(scope, "_api", api)
    got = _run(repo, monkeypatch, "push", "refs/heads/main")
    assert (got["light"], got["tests"], got["heavy"]) == ("false", "false", "false")
    assert got.get("r2") == r2
    # The nightly run holds the coverage floor: a tested tree runs no backend job on main.
    assert (got["cover"], got["backend"], got["pick"]) == ("false", "false", "false")
    assert asked == [f"tested-tree-ci-{got['tree']}", f"r2-checked-ci-{got['tree']}"]


# -- the workflows -------------------------------------------------------------------------------


def _jobs(text: str) -> dict[str, str]:
    body = text.split("\njobs:\n", 1)[1]
    parts = re.split(r"^  ([a-z0-9-]+):\n", body, flags=re.M)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


def _needs(job_text: str) -> set[str]:
    m = re.search(r"^    needs: \[([^\]]*)\]", job_text, re.M)
    return {n.strip() for n in m.group(1).split(",")} if m else set()


@pytest.mark.parametrize("workflow", SCOPED)
def test_the_scope_job_leaves_the_tree_on_a_pull_request_only(workflow: str) -> None:
    scope_job = _jobs((WORKFLOWS / workflow).read_text(encoding="utf-8"))["scope"]
    key = re.search(r"python3 -I scripts/ci_scope\.py ([a-z0-9-]+)", scope_job).group(1)
    upload = scope_job[scope_job.index("- name: Upload the tree"):]
    assert f"name: tested-tree-{key}-${{{{ steps.scope.outputs.tree }}}}" in upload
    # A pull request's run and a merge group's leave it; a draft's tested nothing (#2305).
    when = ("if: (github.event_name == 'pull_request' && !github.event.pull_request.draft) "
            "|| github.event_name == 'merge_group'")
    assert upload.count(when) == 1
    assert scope_job[scope_job.index("- name: Leave the tree"):].count(when) == 2
    # A marker that fails to upload must cost main a full run, never this run its green.
    assert "continue-on-error: true" in upload
    assert "overwrite: true" in upload  # a re-run of the job uploads the same name again


# The two shapes a scoped job's condition may have, read whole (#1996). Without a status function
# GitHub adds `success()`, which skips the job when `scope` failed: a skip that fails open.
# A job that holds more than the read-only token leads with the draft guard (#2383): it never runs
# a draft's code, not even when `scope` failed, and a draft cannot merge.
_DRAFT_GUARD = "github.event.pull_request.draft != true"
_CONDITION = re.compile(
    r"\$\{\{ (?:github\.event\.pull_request\.draft != true && )?"
    r"(?:github\.event_name != 'pull_request' && )?"
    r"(?P<status>!cancelled\(\)|always\(\)) && \(needs\.scope\.result != 'success' "
    r"\|\| needs\.scope\.outputs\.(?P<answer>light|tests|heavy|r2|install|backend|cover|pick"
    r"|frontend|landing|app|migrations|drill|postgres) == 'true'\) \}\}"
)
_TREE_CHECK = re.compile(r"^        run: python3 scripts/check_public_tree\.py$", re.M)
_WORDLIST_STEP = "R2 wordlist from the repository secret"


def _if(job_text: str) -> str:
    m = re.search(r"^    if: (.+)$", job_text, re.M)
    return m.group(1).strip() if m else ""


def _answer(job_text: str) -> str | None:
    m = _CONDITION.fullmatch(_if(job_text))
    return m["answer"] if m else None


def _condition_problem(name: str, job_text: str) -> str | None:
    needs = _needs(job_text)
    if "scope" not in needs:
        return f"job `{name}` does not wait for `scope`"
    m = _CONDITION.fullmatch(_if(job_text))
    if not m:
        return f"job `{name}` must run when `scope` failed and stop with a cancelled run"
    # Every job stops with a cancelled run, a job that gathers others' results too: `!cancelled()`
    # still runs it after a needed job failed, was skipped or hit its own timeout, so it reports
    # that itself, and in a cancelled run it concludes `cancelled`, a failing check. `always()`
    # kept it waiting for a runner on a dead commit (run 39407721608, 20 October 2026).
    want = "!cancelled()"
    return None if m["status"] == want else f"job `{name}` runs on `{m['status']}`, not `{want}`"


def _step(job_text: str, name: str) -> str:
    start = job_text.index(f"      - name: {name}")
    end = job_text.find("\n      - ", start)
    return job_text[start:] if end == -1 else job_text[start:end]


@pytest.mark.parametrize("workflow", SCOPED)
def test_every_scoped_job_skips_only_on_a_successful_scope(workflow: str) -> None:
    jobs = _jobs((WORKFLOWS / workflow).read_text(encoding="utf-8"))
    problems = [p for name, text in jobs.items() if name != "scope"
                and (p := _condition_problem(name, text))]
    assert not problems, f"{workflow}: {problems}"


_JOB = "    needs: [{needs}]\n    if: {cond}\n    runs-on: ubuntu-latest\n"
_LIGHT = "(needs.scope.result != 'success' || needs.scope.outputs.light == 'true')"


def _expr(inner: str) -> str:
    return "${{ " + inner + " }}"


@pytest.mark.parametrize(
    "cond",
    [
        pytest.param(_expr(_LIGHT[1:-1]), id="no-cancelled"),
        pytest.param(_expr(f"success() && {_LIGHT}"), id="success"),
        pytest.param(_expr(f"always() && {_LIGHT}"), id="always-on-a-plain-job"),
        pytest.param(_expr(f"!cancelled() && {_LIGHT[1:-1]}"), id="no-brackets"),
        pytest.param(_expr(f"!cancelled() && {_LIGHT.replace('!=', '==')}"), id="on-success"),
        pytest.param(_expr(f"!cancelled() && {_LIGHT.replace('light', 'lit')}"), id="no-answer"),
        pytest.param("", id="no-condition"),
        pytest.param(_expr(f"{_DRAFT_GUARD} || !cancelled() && {_LIGHT}"), id="draft-guard-or"),
        pytest.param(_expr(f"!cancelled() && {_DRAFT_GUARD} && {_LIGHT}"), id="draft-guard-inside"),
    ],
)
def test_a_condition_that_is_not_the_whole_shape_is_refused(cond: str) -> None:
    assert _condition_problem("job", _JOB.format(needs="scope", cond=cond))


def test_the_one_shape_passes_on_a_plain_and_a_gathering_job() -> None:
    shape, always = _expr(f"!cancelled() && {_LIGHT}"), _expr(f"always() && {_LIGHT}")
    for needs in ("scope", "scope, job"):
        assert _condition_problem("job", _JOB.format(needs=needs, cond=shape)) is None
        guarded = shape.replace("${{ ", "${{ " + _DRAFT_GUARD + " && ", 1)
        assert _condition_problem("job", _JOB.format(needs=needs, cond=guarded)) is None
        # `always()` runs on in a cancelled run: a gathering job waited for a runner on a dead commit.
        assert _condition_problem("job", _JOB.format(needs=needs, cond=always))


@pytest.mark.parametrize("workflow", SCOPED)
def test_the_scope_job_declares_every_answer_a_job_reads(workflow: str) -> None:
    # An answer the job does not declare reads as empty: the R2 job would never run on main.
    text = (WORKFLOWS / workflow).read_text(encoding="utf-8")
    read = set(re.findall(r"needs\.scope\.outputs\.([a-z0-9]+)", text))
    declared = set(re.findall(r"^      ([a-z0-9]+): \$\{\{ steps\.(?:scope|postgres)\.outputs\.\1 \}\}$",
                              _jobs(text)["scope"], re.M))
    assert "r2" in read
    assert read <= declared


@pytest.mark.parametrize("workflow", SCOPED)
def test_a_push_to_main_runs_r2_when_the_pull_request_could_not(workflow: str) -> None:
    jobs = _jobs((WORKFLOWS / workflow).read_text(encoding="utf-8"))
    r2_jobs = [n for n, t in jobs.items() if _answer(t) == "r2"]
    assert r2_jobs, f"{workflow}: no job runs R2 on the push to main"
    for name in r2_jobs:
        text = jobs[name]
        check = _TREE_CHECK.search(text)
        assert check, f"{workflow}: job `{name}` does not check the tree"
        assert text.index(f"      - name: {_WORDLIST_STEP}") < check.start()


@pytest.mark.parametrize("workflow", SCOPED)
def test_only_a_run_that_had_the_wordlist_leaves_the_r2_marker(workflow: str) -> None:
    jobs = _jobs((WORKFLOWS / workflow).read_text(encoding="utf-8"))
    key = re.search(r"python3 -I scripts/ci_scope\.py ([a-z0-9-]+)", jobs["scope"]).group(1)
    checked = [n for n, t in jobs.items() if _answer(t) == "light" and _TREE_CHECK.search(t)]
    assert checked, f"{workflow}: no job checks R2 on a pull request"
    for name in checked:
        text = jobs[name]
        assert "        id: r2\n" in _step(text, _WORDLIST_STEP)
        upload = _step(text, "Upload the R2 marker")
        # Left once the tree passed R2; a run that then fails anywhere is not counted on main.
        assert text.index(upload) > _TREE_CHECK.search(text).start()
        assert text.index('> "$RUNNER_TEMP/r2-checked.txt"') < text.index(upload)
        assert "path: ${{ runner.temp }}/r2-checked.txt" in upload
        assert f"name: r2-checked-{key}-${{{{ needs.scope.outputs.tree }}}}" in upload
        when = ("if: (github.event_name == 'pull_request' || github.event_name == 'merge_group') "
                "&& steps.r2.outputs.checked == 'true'")
        assert when in upload
        assert "continue-on-error: true" in upload
        assert "overwrite: true" in upload


@pytest.mark.parametrize(("secret", "checked"), [("", False), ("example-name", True)])
def test_the_wordlist_step_says_checked_only_with_the_secret(
    tmp_path: Path, secret: str, checked: bool
) -> None:
    jobs = {n: t for n, t in _jobs((WORKFLOWS / "ci.yml").read_text(encoding="utf-8")).items()
            if f"      - name: {_WORDLIST_STEP}" in t}
    assert jobs
    for name, job in jobs.items():
        body = _step(job, _WORDLIST_STEP).split("        run: |\n", 1)[1].splitlines()
        script = "\n".join(line[10:] for line in itertools.takewhile(
            lambda line: not line.strip() or line.startswith(" " * 10), body))
        out = tmp_path / f"{name}.out"
        env = {**os.environ, "WORDLIST_TEXT": secret, "RUNNER_TEMP": str(tmp_path),
               "GITHUB_ENV": str(tmp_path / f"{name}.env"), "GITHUB_OUTPUT": str(out)}
        subprocess.run(["bash", "-e", "-c", script], env=env, check=True, capture_output=True)
        said = out.read_text().splitlines() if out.exists() else []
        assert ("checked=true" in said) is checked, f"job `{name}`"


# -- the install test (#2297) --------------------------------------------------------------------

INSTALL = "install-test.yml"


@pytest.mark.parametrize(
    ("path", "reaches"),
    [
        ("backend/tests/test_engine.py", False),
        ("README.md", False),
        ("CONTRIBUTING.md", False),
        ("docs/rules/frontend.md", False),
        ("docs/figures/flow.svg", False),
        (".claude/hooks/guard_protected_paths.py", False),
        (".github/workflows/ci.yml", False),
        (".github/requirements/uv.txt", False),
        ("frontend/src/lib/money.test.ts", False),
        ("frontend/src/components/a/b.test.tsx", False),
        ("frontend/e2e/budgets.spec.ts", False),
        # What the job reads, or what reaches what it runs.
        (".github/workflows/install-test.yml", True),
        ("docs/releases/v0.4.0.md", True),
        ("docs/releases/README.md", True),
        ("docs/help/getting-started.md", True),
        ("frontend/e2e/helpers/session.ts", True),
        ("frontend/e2e-tls/local-ca.spec.ts", True),
        ("frontend/playwright.tls.config.ts", True),
        ("install.sh", True),
        ("scripts/apply_update.sh", True),
        ("scripts/ci_scope.py", True),
        ("deploy/systemd/balance.service", True),
        ("backend/app/core/config.py", True),  # #1154: on no list of installer files
        ("backend/.env.example", True),
        ("backend/uv.lock", True),
        ("backend/alembic/versions/0001_initial.py", True),
        ("backend/app/data/NOTICE-common-passwords.md", True),  # Markdown inside the package
        ("frontend/src/app/page.tsx", True),
        ("frontend/package-lock.json", True),
        ("landing/src/main.ts", True),
        ("Makefile", True),
        ("backend/README.md", True),  # the package's readme, read by `uv sync`
        ("frontend/README.md", True),
        ("a-new-top-level-dir/anything", True),  # a path nobody listed runs the test
    ],
)
def test_reaches_installer(path: str, reaches: bool) -> None:
    assert scope.reaches_installer(path) is reaches


@pytest.mark.parametrize(
    ("event", "changed", "runs"),
    [
        # A pull request never runs it: the merge queue does (the owner, 15 October 2026).
        ("pull_request", ["README.md", "backend/app/main.py"], False),
        ("pull_request", None, False),
        ("merge_group", ["README.md", "backend/tests/test_x.py"], False),
        ("merge_group", ["README.md", "backend/app/main.py"], True),
        ("merge_group", [], True),  # nothing known is not "nothing reaches"
        ("merge_group", [""], True),
        ("merge_group", None, True),  # an unreadable diff
        ("schedule", ["README.md"], True),  # main's nightly run
        ("workflow_dispatch", ["README.md"], True),
        ("push", ["README.md"], True),
        ("", ["README.md"], True),
    ],
)
def test_install_scope(event: str, changed: list[str] | None, runs: bool) -> None:
    assert scope.install_scope(event=event, changed=changed)[0] is runs


QUEUE_REF = "refs/heads/gh-readonly-queue/main/pr-7-abc"


def test_the_script_skips_the_install_test_for_a_markdown_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    work = _queue(tmp_path, (("docs/rules/x.md", "one\n"), ("README.md", "three\n")))
    monkeypatch.setenv("MERGE_GROUP_BASE_REF", "refs/heads/main")
    got = _run(work, monkeypatch, "merge_group", QUEUE_REF)
    assert got["install"] == "false"


def test_the_script_skips_the_install_test_on_a_pull_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    got = _run(_repo(tmp_path, {"app.py": "x = 2\n"}), monkeypatch, "pull_request")
    assert got["install"] == "false"


@pytest.mark.parametrize(("event", "ref"), [("merge_group", QUEUE_REF),
                                            ("schedule", "refs/heads/main")])
def test_the_script_runs_the_install_test_for_a_code_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, event: str, ref: str
) -> None:
    got = _run(_repo(tmp_path, {"app.py": "x = 2\n"}), monkeypatch, event, ref)
    assert got["install"] == "true"


def _queue(tmp_path: Path,
           entries: tuple[tuple[str, str], ...] = (("app.py", "x = 2\n"), ("README.md", "two\n")),
           base: tuple[tuple[str, str], ...] = ()) -> Path:
    """A merge queue of two entries: main is one commit (with `base`'s files too); entry 1 changes
    the code and is built on main; entry 2 changes a README only and is built on entry 1's queue
    commit, so its group's `base_sha` is entry 1's commit. Returns the checkout of entry 2, with
    main as `origin`."""
    def git(cwd: Path, *args: str) -> None:
        subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True)

    origin = tmp_path / "origin"
    origin.mkdir()
    git(origin, "init", "-q", "-b", "main")
    (origin / "README.md").write_text("one\n")
    (origin / "app.py").write_text("x = 1\n")
    for name, text in base:
        (origin / name).parent.mkdir(parents=True, exist_ok=True)
        (origin / name).write_text(text)
    git(origin, "add", ".")
    git(origin, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "main")
    git(origin, "config", "receive.denyCurrentBranch", "ignore")  # a test moves main by a push
    work = tmp_path / "work"
    git(tmp_path, "clone", "-q", str(origin), str(work))
    for name, text in entries:
        (work / name).parent.mkdir(parents=True, exist_ok=True)
        (work / name).write_text(text)
        git(work, "add", ".")
        git(work, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", f"entry {name}")
    return work


def test_the_install_test_runs_for_an_entry_built_on_one_that_reaches_the_installer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Entry 2 changes a README only and sits on entry 1, which changed the code: HEADGREEN merges
    # both on entry 2's run, so its answer covers everything not yet on main.
    work = _queue(tmp_path)
    monkeypatch.setenv("MERGE_GROUP_BASE_REF", "refs/heads/main")
    assert _run(work, monkeypatch, "merge_group", QUEUE_REF)["install"] == "true"
    # Without the ref the group's diff is unknown (entry 2's own change would miss entry 1): the
    # install test runs.
    monkeypatch.delenv("MERGE_GROUP_BASE_REF")
    assert _run(work, monkeypatch, "merge_group", QUEUE_REF)["install"] == "true"


def test_an_entry_on_main_itself_reads_its_own_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    work = _queue(tmp_path)
    subprocess.run(["git", "-C", str(work), "push", "-q", "origin", "HEAD~1:refs/heads/main"],
                   check=True, capture_output=True)
    # Entry 1 is on main now: the group is entry 2 alone, a README.
    monkeypatch.setenv("MERGE_GROUP_BASE_REF", "refs/heads/main")
    assert _run(work, monkeypatch, "merge_group", QUEUE_REF)["install"] == "false"


@pytest.mark.parametrize("ref", ["refs/heads/gone", "main", "refs/heads/../x", "--upload-pack=x"])
def test_a_base_branch_the_script_cannot_fetch_runs_the_install_test(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ref: str
) -> None:
    work = _queue(tmp_path)
    subprocess.run(["git", "-C", str(work), "push", "-q", "origin", "HEAD~1:refs/heads/main"],
                   check=True, capture_output=True)
    monkeypatch.setenv("MERGE_GROUP_BASE_REF", ref)
    assert _run(work, monkeypatch, "merge_group", QUEUE_REF)["install"] == "true"


def test_the_base_branch_is_read_in_a_merge_group_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(_repo(tmp_path, {"README.md": "two\n"}))
    monkeypatch.setenv("MERGE_GROUP_BASE_REF", "refs/heads/main")
    assert scope.changed_paths("schedule") == ["README.md"]
    assert scope.changed_paths("merge_group") is None  # no origin to fetch it from


def test_the_install_test_keeps_its_trigger_and_its_required_name() -> None:
    text = (WORKFLOWS / INSTALL).read_text(encoding="utf-8")
    trigger = text.split("\non:\n", 1)[1].split("\npermissions:", 1)[0]
    # Weekly and by hand since 6 November 2026 (the owner): `fast check` alone gates a change, so no
    # pull request wakes it; its job keeps its name for the weekly run.
    assert not re.search(r"^  (pull_request|merge_group):", trigger, re.M)
    assert re.search(r'^    - cron: "\d+ \d+ \* \* \d"', trigger, re.M)
    assert re.search(r"^  workflow_dispatch:", trigger, re.M)
    assert "paths" not in trigger
    assert "    name: Fresh install.sh in a systemd container\n" in _jobs(text)["fresh-install"]


def test_every_install_job_skips_only_on_a_successful_scope_that_said_so() -> None:
    jobs = _jobs((WORKFLOWS / INSTALL).read_text(encoding="utf-8"))
    others = {name: text for name, text in jobs.items() if name != "scope"}
    assert {"fresh-install", "proxy-and-passkeys"} <= set(others)
    problems = [p for name, text in others.items() if (p := _condition_problem(name, text))]
    assert not problems, problems
    assert {name: _answer(text) for name, text in others.items()} == dict.fromkeys(
        others, "install"
    )


def test_a_pull_request_skips_every_install_job_without_asking_the_scope() -> None:
    # The script answers install=false for every pull request; a scope job there only cost a
    # billed runner job per push.
    jobs = _jobs((WORKFLOWS / INSTALL).read_text(encoding="utf-8"))
    assert _if(jobs["scope"]) == ("${{ github.event.pull_request.draft != true && "
                                "github.event_name != 'pull_request' }}")
    for name in ("fresh-install", "proxy-and-passkeys"):
        assert _if(jobs[name]).startswith("${{ github.event.pull_request.draft != true && "
                                          "github.event_name != 'pull_request' && "), name


def test_the_install_scope_job_asks_the_script_and_declares_its_answer() -> None:
    scope_job = _jobs((WORKFLOWS / INSTALL).read_text(encoding="utf-8"))["scope"]
    assert "run: python3 -I scripts/ci_scope.py install-test" in scope_job
    assert "      install: ${{ steps.scope.outputs.install }}\n" in scope_job
    # In the queue the diff starts where HEAD leaves main (HEADGREEN merges a group on its head
    # entry's run, and the group's base_sha can be the entry before it), and the checkout reaches it.
    assert "MERGE_GROUP_BASE_REF: ${{ github.event.merge_group.base_ref }}" in scope_job
    assert "fetch-depth: 10" in scope_job


# -- the areas -----------------------------------------------------------------------------------

AREA_JOBS = {  # ci.yml's job -> the answer it reads
    "frontend-static": "frontend", "frontend-tests": "frontend", "frontend": "frontend", "landing": "landing",
    "alembic-roundtrip": "migrations", "restore-drill": "drill", "e2e-shard": "app", "e2e": "app",
}


@pytest.mark.parametrize(
    "path",
    [
        "backend/app/services/fx.py",  # the hook's money rule
        "backend/app/core/security.py",  # the hook's auth rule
        "backend/alembic/versions/0002_x.py",
        "backend/alembic/env.py",
        "install.sh",
        "scripts/apply_update.sh",
        ".github/workflows/docs.yml",
        ".claude/hooks/guard_protected_paths.py",
        "scripts/ci_scope.py",
        "scripts/backend_test_select.py",
        "scripts/ci_tooling_tests.json",  # the tests the selection may leave out
        "frontend/package.json",
        "frontend/package-lock.json",
        "landing/package-lock.json",
        "backend/pyproject.toml",
        "backend/uv.lock",
        "deploy/Caddyfile",
        "backend/app/api/v1/endpoints/cloud.py",
        "backend/app/services/tenant_limits.py",
        "frontend/src/components/settings/passkeys-panel.tsx",
        "frontend/src/lib/money.ts",
    ],
)
def test_protected(path: str) -> None:
    assert scope.protected(path) is True


@pytest.mark.parametrize(
    "path",
    ["README.md", "docs/rules/frontend.md", "frontend/src/components/ui/button.tsx",
     "landing/src/main.ts", "backend/tests/test_x.py", ".claude/agents/x.md"],
)
def test_not_protected(path: str) -> None:
    assert scope.protected(path) is False


def test_a_hook_that_cannot_be_read_protects_every_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scope, "_HOOK", "/nonexistent/guard_protected_paths.py")
    monkeypatch.setattr(scope, "_RULES_READ", [])
    assert scope.protected("README.md") is True
    assert scope.area_scope("app", event="pull_request", changed=["README.md"])[0] is True


@pytest.mark.parametrize(
    ("area", "changed", "runs"),
    [
        # A pull request of the backend's tests reaches no area but the backend.
        *[(a, ["backend/tests/test_x.py"], False) for a in
          ("frontend", "landing", "app", "migrations", "drill", "ceiling")],
        ("frontend", ["backend/tests/fixtures/x.json"], True),  # the frontend's tests read them
        ("frontend", ["docs/rules/frontend.md"], True),  # `help:check` resolves links into docs/
        ("frontend", ["landing/src/copy.ts"], True),  # check_i18n_terms reads the landing's copy
        ("landing", ["landing/src/main.ts"], True),
        ("landing", ["frontend/src/lib/i18n/messages/en.json"], True),
        ("landing", ["backend/app/services/bank_importers.py"], True),
        ("landing", ["SECURITY.md"], True),
        ("landing", ["README.md", "docs/rules/x.md", "frontend/e2e/x.spec.ts"], False),
        ("app", ["landing/src/main.ts", "docs/rules/x.md", "README.md"], False),
        ("app", ["docs/help/getting-started.md"], True),
        ("app", ["frontend/src/components/ui/button.tsx"], True),
        ("app", ["backend/app/main.py"], True),
        ("migrations", ["frontend/src/components/ui/button.tsx", "landing/src/main.ts"], False),
        ("migrations", ["backend/app/models/account.py"], True),
        ("drill", ["frontend/src/components/ui/button.tsx", "docs/rules/x.md"], False),
        ("drill", ["scripts/check_x.py"], True),  # a path no list names
        ("ceiling", ["landing/src/main.ts", "frontend/e2e/x.spec.ts"], False),
        ("ceiling", ["frontend/src/components/ui/button.tsx"], True),
        ("codeql", ["README.md", "docs/rules/x.md", "landing/public/hero.png"], False),
        ("codeql", ["docs/rules/x.md", "landing/public/hero.svg"], True),
        ("codeql", ["README.md", "LICENSE"], True),
        # Every doubt runs the area.
        *[(a, None, True) for a in scope.AREAS],
        *[(a, [], True) for a in scope.AREAS],
        *[(a, [""], True) for a in scope.AREAS],
        *[(a, ["a-new-top-level-dir/anything"], True) for a in scope.AREAS],
        # A protected path runs every area, even one whose list names its directory.
        *[(a, ["README.md", "backend/alembic/versions/0002_x.py"], True) for a in scope.AREAS],
        *[(a, [".claude/hooks/guard_protected_paths.py"], True) for a in scope.AREAS],
    ],
)
def test_area_scope_on_a_pull_request(area: str, changed: list[str] | None, runs: bool) -> None:
    assert scope.area_scope(area, event="pull_request", changed=changed)[0] is runs


@pytest.mark.parametrize("event", ["push", "schedule", "workflow_dispatch", ""])
def test_every_other_event_runs_every_area(event: str) -> None:
    for area in scope.AREAS:
        assert scope.area_scope(area, event=event, changed=["backend/tests/test_x.py"])[0] is True


def test_a_group_whose_diff_against_main_is_unknown_runs_every_area() -> None:
    for area in scope.AREAS:
        assert scope.area_scope(area, event="merge_group", changed=["README.md"],
                                group_known=False)[0] is True
        assert scope.area_scope(area, event="merge_group", changed=["README.md"])[0] is (
            area in ("frontend",))


def test_the_script_answers_every_area_on_a_pull_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    got = _run(_repo(tmp_path, {"README.md": "two\n"}), monkeypatch, "pull_request")
    # Markdown only: no heavy job, so no heavy area; the frontend runs (help:check).
    assert {a: got[a] for a in ("frontend", "landing", "app", "migrations", "drill")} == {
        "frontend": "true", "landing": "false", "app": "false", "migrations": "false",
        "drill": "false"}
    assert got["codeql"] == "false"


def test_a_draft_runs_no_area(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PR_DRAFT", "true")
    got = _run(_repo(tmp_path, {"app.py": "x = 2\n"}), monkeypatch, "pull_request")
    assert {got[a] for a in ("frontend", "landing", "app", "migrations", "drill")} == {"false"}


# -- the merge queue on the group's combined diff ------------------------------------------------


def test_a_two_entry_group_that_touches_a_protected_path_runs_all_but_the_nightly_pair(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Entry 1 changes a migration, entry 2 a README only: HEADGREEN lands both on entry 2's run.
    work = _queue(tmp_path, (("backend/alembic/versions/0002_x.py", "x = 2\n"),
                             ("README.md", "two\n")))
    monkeypatch.setenv("MERGE_GROUP_BASE_REF", "refs/heads/main")
    got = _run(work, monkeypatch, "merge_group", QUEUE_REF,
               backend_test_select.Answer(False, "one", ("tests/test_a.py",)))
    assert got["heavy"] == "true"
    for area in set(scope.AREAS) - {"ceiling", "zap"}:  # a migration: see test_ci_scope_queue.py
        assert got[area] == "true", area
    assert got["install"] == "true"
    assert (got["pick"], got["matrix"], got["files"]) == ("true", scope.FULL_MATRIX, "")
    assert json.loads(got["skip"]) == list(TOOLING)


def test_a_group_whose_combined_diff_touches_ci_tooling_runs_the_ci_tooling_tests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Entry 1 changes a migration, entry 2 a workflow: the group's diff holds both.
    work = _queue(tmp_path, (("backend/alembic/versions/0002_x.py", "x = 2\n"),
                             (".github/workflows/x.yml", "on: push\n")))
    monkeypatch.setenv("MERGE_GROUP_BASE_REF", "refs/heads/main")
    got = _run(work, monkeypatch, "merge_group", QUEUE_REF)
    assert (got["pick"], got["matrix"], got["files"], got["skip"]) == (
        "true", scope.FULL_MATRIX, "", "")


def test_a_docs_only_group_runs_light(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    work = _queue(tmp_path, (("docs/rules/x.md", "one\n"), ("README.md", "two\n")))
    monkeypatch.setenv("MERGE_GROUP_BASE_REF", "refs/heads/main")
    got = _run(work, monkeypatch, "merge_group", QUEUE_REF,
               backend_test_select.Answer(False, "docs", ("tests/test_docs.py",)))
    assert (got["light"], got["heavy"], got["install"]) == ("true", "false", "false")
    for area in ("landing", "app", "migrations", "drill", "ceiling", "codeql"):
        assert got[area] == "false", area
    # The backend runs the tests that read the documents, not the whole suite.
    assert (got["pick"], got["matrix"]) == ("true", "[1]")
    assert json.loads(got["files"]) == ["tests/test_docs.py"]


def test_a_group_without_its_base_ref_runs_every_area_and_the_whole_suite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    work = _queue(tmp_path, (("docs/rules/x.md", "one\n"), ("README.md", "two\n")))
    monkeypatch.delenv("MERGE_GROUP_BASE_REF", raising=False)
    got = _run(work, monkeypatch, "merge_group", QUEUE_REF,
               backend_test_select.Answer(False, "docs", ("tests/test_docs.py",)))
    assert (got["light"], got["heavy"], got["install"]) == ("true", "true", "true")
    for area in scope.AREAS:
        assert got[area] == "true", area
    assert (got["matrix"], got["files"], got["skip"]) == (scope.FULL_MATRIX, "", "")


# -- the workflows read the areas ------------------------------------------------------------------


def test_each_area_job_reads_its_answer() -> None:
    jobs = _jobs((WORKFLOWS / "ci.yml").read_text(encoding="utf-8"))
    assert {name: _answer(jobs[name]) for name in AREA_JOBS} == AREA_JOBS


def test_the_ci_scope_job_reads_the_group_against_main() -> None:
    scope_job = _jobs((WORKFLOWS / "ci.yml").read_text(encoding="utf-8"))["scope"]
    assert "MERGE_GROUP_BASE_REF: ${{ github.event.merge_group.base_ref }}" in scope_job
    assert "fetch-depth: 10" in scope_job


_FAIL_CLOSED = "(needs.scope.result != 'success' || needs.scope.outputs.{} == 'true')"


@pytest.mark.parametrize(
    ("workflow", "job", "key", "answer", "when"),
    [
        ("build-ceiling.yml", "cold-build-ceiling", "build-ceiling", "ceiling", "merge_group"),
        ("zap-baseline.yml", "scan", "zap", "zap", "merge_group"),
        ("codeql.yml", "scan", "codeql", "codeql", "pull_request"),
    ],
)
def test_a_queue_or_pull_request_scope_skips_its_job_fail_closed(
    workflow: str, job: str, key: str, answer: str, when: str
) -> None:
    jobs = _jobs((WORKFLOWS / workflow).read_text(encoding="utf-8"))
    scope_job = jobs["scope"]
    assert f"run: python3 -I scripts/ci_scope.py {key}\n" in scope_job
    assert f"      {answer}: ${{{{ steps.scope.outputs.{answer} }}}}\n" in scope_job
    assert f"github.event_name == '{when}'" in _if(scope_job)
    # The scope job holds no secret and no write: it runs on our own runner.
    steps = scope_job[scope_job.index("    steps:"):]
    assert "secrets." not in steps and "permissions" not in scope_job
    if when == "merge_group":
        assert "MERGE_GROUP_BASE_REF: ${{ github.event.merge_group.base_ref }}" in scope_job
    gated = jobs[job]
    assert "scope" in _needs(gated)
    cond = _if(gated)
    assert "!cancelled()" in cond and _FAIL_CLOSED.format(answer) in cond
    # Every name stays a plain name or the matrix's, never one the scope could leave unexpanded.
    assert "needs.scope" not in re.search(r"^    name: (.+)$", gated, re.M).group(1)


def test_codeql_analyze_reports_both_names_when_the_scan_is_skipped() -> None:
    jobs = _jobs((WORKFLOWS / "codeql.yml").read_text(encoding="utf-8"))
    analyze = jobs["analyze"]
    assert _needs(analyze) == {"scope", "scan"}
    # The job itself never skips on the answer (a skipped matrix job reports its name unexpanded):
    # its steps do, each fail-closed.
    assert "needs.scope" not in _if(analyze)
    steps = re.findall(r"^      - name: ", analyze, re.M)
    gated = re.findall(r"^        if: " + re.escape(_FAIL_CLOSED.format("codeql")) + "$", analyze, re.M)
    assert len(gated) == len(steps)


def test_the_build_ceiling_still_skips_every_pull_request() -> None:
    jobs = _jobs((WORKFLOWS / "build-ceiling.yml").read_text(encoding="utf-8"))
    cond = _if(jobs["cold-build-ceiling"])
    assert cond.startswith("${{ github.event.pull_request.draft != true && "
                           "github.event_name != 'pull_request' && ")


# -- rule 4a: the proven head ----------------------------------------------------------------------

PROVEN_BRANCH = "feature/x-7"
PROVEN_PULL = {"number": 7, "head": {"ref": PROVEN_BRANCH, "repo": {"full_name": "o/r"}}}
PROVEN_HELD = "/repos/o/r/pulls?head=o%3Afeature%2Fx-7&state=all&per_page=100"
PROVEN_RUNS = "/repos/o/r/actions/workflows/ci.yml/runs?head_sha="
PROVEN_RUN = {"id": 5, "event": "pull_request", "conclusion": "success",
              "head_branch": PROVEN_BRANCH,
              "path": ".github/workflows/ci.yml", "head_repository": {"full_name": "o/r"},
              "pull_requests": [{"number": 7, "base": {
                  "ref": "main", "repo": {"url": "https://api.github.com/repos/o/r"}}}]}


def _git_out(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), "-c", "user.email=t@t", "-c", "user.name=t",
                           *args], check=True, capture_output=True, text=True).stdout.strip()


def _proven_queue(tmp_path: Path, main_moves: dict[str, str] | None = None,
                  pr_head: dict[str, str] | None = None,
                  pr_adds: dict[str, str] | None = None) -> tuple[Path, str, str, str]:
    """A pull request P that changes the frontend, tested on main M0 (its run's tree T, the
    merge of M0 and P); then main moves by `main_moves` (or not), and the queue squashes P onto
    main. `refs/pull/7/head` on origin names P, or a commit changing `pr_head` instead. Returns
    (the queue's checkout, its GITHUB_REF, P, T)."""
    origin = tmp_path / "origin"
    origin.mkdir()
    _git_out(origin, "init", "-q", "-b", "main")
    for name, text in (("README.md", "one\n"), ("app.py", "x = 1\n"),
                       ("frontend/src/x_view.tsx", "export const x = 1;\n")):
        (origin / name).parent.mkdir(parents=True, exist_ok=True)
        (origin / name).write_text(text)
    _git_out(origin, "add", ".")
    _git_out(origin, "commit", "-qm", "main")
    _git_out(origin, "config", "receive.denyCurrentBranch", "ignore")
    work = tmp_path / "work"
    _git_out(tmp_path, "clone", "-q", str(origin), str(work))
    m0 = _git_out(work, "rev-parse", "HEAD")
    _git_out(work, "checkout", "-q", "-b", "pr")
    (work / "frontend/src/x_view.tsx").write_text("export const x = 2;\n")
    for name, text in (pr_adds or {}).items():
        (work / name).parent.mkdir(parents=True, exist_ok=True)
        (work / name).write_text(text)
    _git_out(work, "add", ".")
    _git_out(work, "commit", "-qm", "the pull request")
    pr = _git_out(work, "rev-parse", "HEAD")
    tested = _git_out(work, "merge-tree", "--write-tree", m0, pr)
    published = pr
    if pr_head:
        _git_out(work, "checkout", "-q", "-b", "other", m0)
        for name, text in pr_head.items():
            (work / name).write_text(text)
        _git_out(work, "commit", "-qam", "another head")
        published = _git_out(work, "rev-parse", "HEAD")
    _git_out(work, "push", "-q", "origin", f"{published}:refs/pull/7/head")
    _git_out(work, "checkout", "-q", "main")
    if main_moves:
        for name, text in main_moves.items():
            (work / name).parent.mkdir(parents=True, exist_ok=True)
            (work / name).write_text(text)
        _git_out(work, "add", ".")
        _git_out(work, "commit", "-qm", "main moved")
        _git_out(work, "push", "-q", "origin", "main:main")
    tip = _git_out(work, "rev-parse", "HEAD")
    _git_out(work, "checkout", "-q", "--detach", tip)
    _git_out(work, "merge", "--squash", "-q", pr)
    _git_out(work, "commit", "-qm", "the queue's commit")
    return work, f"refs/heads/gh-readonly-queue/main/pr-7-{tip}", pr, tested


def _proven_api(monkeypatch: pytest.MonkeyPatch, head: str, tree: str, run: dict | None = None,
                checked: dict | None = None, error: Exception | None = None,
                events: object = None, pulls: object = None,
                proof: str | None = None, pull: object = None,
                held: object = None) -> list[str]:
    """GitHub as the proven head reads it: the runs of head `head`, `run` among them, whose
    artefacts name `tree`; `checked` is that run as rule 1's lookup reads it again; `pull` is the
    pull request and `held` the pull requests, open or closed, whose head is its branch."""
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("GITHUB_WORKFLOW_REF", "o/r/.github/workflows/ci.yml@refs/heads/x")
    run = {**PROVEN_RUN, "head_sha": head, **(run or {})}
    asked: list[str] = []

    def api(path: str) -> dict:
        asked.append(path)
        if error:
            raise error
        if path == "/repos/o/r/issues/7/events?per_page=100":
            return [{"event": "labeled"}] if events is None else events
        if path == f"/repos/o/r/commits/{head}/pulls?per_page=100":
            return [{"number": 7}] if pulls is None else pulls
        if path == "/repos/o/r/pulls/7":
            return PROVEN_PULL if pull is None else pull
        if path == PROVEN_HELD:
            return [{"number": 7}] if held is None else held
        if path.startswith(PROVEN_RUNS):
            assert path == f"{PROVEN_RUNS}{head}&event=pull_request&status=success&per_page=100"
            return {"workflow_runs": [run]}
        if path == "/repos/o/r/actions/runs/5/artifacts?per_page=100":
            # The run merged P onto main's first commit, the root of the queue's checkout.
            root = subprocess.run(["git", "rev-list", "--max-parents=0", "HEAD"], check=True,
                                  capture_output=True, text=True).stdout.split()[0]
            return {"artifacts": [{"name": "tested-tree-install-test-" + tree, "expired": False},
                                  {"name": f"tested-tree-ci-{tree}", "expired": False},
                                  {"name": proof or f"proven-pull-ci-7-{root}-{tree}",
                                   "expired": False}]}
        if path.startswith("/repos/o/r/actions/artifacts?name="):
            assert f"name=tested-tree-ci-{tree}&" in path
            return {"artifacts": [{"expired": False, "workflow_run": {"id": 5}}]}
        if path == "/repos/o/r/actions/runs/5":
            return {**run, **(checked or {})}
        raise AssertionError(path)

    monkeypatch.setattr(scope, "_api", api)
    return asked


def _run_group(work: Path, monkeypatch: pytest.MonkeyPatch, ref: str,
               capsys: pytest.CaptureFixture[str]) -> tuple[dict[str, str], list, str]:
    out = work / ".." / "out.txt"
    out.unlink(missing_ok=True)
    monkeypatch.chdir(work)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "merge_group")
    monkeypatch.setenv("GITHUB_REF", ref)
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setenv("MERGE_GROUP_BASE_REF", "refs/heads/main")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    seen = _stub_select(monkeypatch, backend_test_select.Answer(False, "one", ("tests/test_a.py",)))
    capsys.readouterr()
    assert scope.main(["ci_scope.py", "ci"]) == 0
    printed = capsys.readouterr().out
    return dict(line.split("=", 1) for line in out.read_text().splitlines()), seen, printed


def _today(work: Path, monkeypatch: pytest.MonkeyPatch, ref: str,
           capsys: pytest.CaptureFixture[str]) -> dict[str, str]:
    """What the group answers without rule 4a: the proven head's lookup fails."""
    _proven_api(monkeypatch, "0" * 40, "0" * 40, error=urllib.error.URLError("down"))
    return _run_group(work, monkeypatch, ref, capsys)[0]


def test_the_proven_head_reads_the_group_from_the_tree_its_pull_request_passed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Main moved by a README since the pull request's run: the frontend change was proven there.
    work, ref, pr, tested = _proven_queue(tmp_path, main_moves={"README.md": "two\n"})
    today = _today(work, monkeypatch, ref, capsys)
    assert today["app"] == "true"  # against main, the frontend change reaches the E2E suite
    _proven_api(monkeypatch, pr, tested)
    got, seen, printed = _run_group(work, monkeypatch, ref, capsys)
    assert f"::notice::the proven head: run 5 of pull request 7 passed tree {tested}" in printed
    (changed, base_text), = seen
    assert changed == ["README.md"]
    # The selection reads a path's base from the tree T (`git show <tree>:<path>`).
    monkeypatch.setattr(backend_test_select, "ROOT", work)
    assert base_text("README.md") == "one\n"
    for area in ("app", "migrations", "drill", "ceiling", "codeql"):
        assert got[area] == "false", area
    assert got["frontend"] == "true"  # the frontend's checks read the README
    assert (got["pick"], got["matrix"], json.loads(got["files"])) == ("true", "[1]",
                                                                     ["tests/test_a.py"])
    # What reads main still does: the suites, the heavy (security) jobs, the install answer.
    assert (got["light"], got["tests"], got["heavy"], got["install"]) == (
        today["light"], today["tests"], today["heavy"], today["install"])
    assert got["install"] == "true"
    assert got["tree"] == today["tree"]


def test_an_empty_diff_from_the_proven_tree_runs_no_backend_test_and_no_area(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    work, ref, pr, tested = _proven_queue(tmp_path)
    assert _git_out(work, "rev-parse", "HEAD^{tree}") == tested
    _proven_api(monkeypatch, pr, tested)
    got, seen, printed = _run_group(work, monkeypatch, ref, capsys)
    assert "0 path(s) differ from it" in printed
    assert seen == []
    for area in scope.AREAS:
        assert got[area] == "false", area
    assert (got["pick"], got["files"], got["skip"]) == ("false", "", "")
    assert (got["light"], got["tests"], got["heavy"], got["install"]) == (
        "true", "true", "true", "true")


def test_a_protected_path_from_the_proven_tree_runs_everything(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    work, ref, pr, tested = _proven_queue(tmp_path, main_moves={".github/workflows/x.yml": "on:\n"})
    _proven_api(monkeypatch, pr, tested)
    got, _, printed = _run_group(work, monkeypatch, ref, capsys)
    assert "1 path(s) differ from it" in printed
    for area in scope.AREAS:
        assert got[area] == "true", area
    assert (got["pick"], got["matrix"], got["files"]) == ("true", scope.FULL_MATRIX, "")


@pytest.mark.parametrize(
    ("run", "checked"),
    [
        ({"conclusion": "failure"}, None),
        ({"conclusion": None}, None),
        ({"event": "push"}, None),
        ({"event": "merge_group"}, None),
        ({"path": ".github/workflows/install-test.yml"}, None),
        ({"head_sha": "1" * 40}, None),
        ({"id": "5"}, None),
        # A fork's run runs its own head's workflow file, which can upload any marker it likes.
        ({"head_repository": {"full_name": "f/r"}}, None),
        ({"head_repository": None}, None),
        # The runs list says success; rule 1's own lookup of the marker does not.
        (None, {"conclusion": "failure"}),
        (None, {"head_repository": {"full_name": "f/r"}}),
    ],
)
def test_a_marker_of_a_run_that_proves_nothing_falls_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    run: dict | None, checked: dict | None,
) -> None:
    work, ref, pr, tested = _proven_queue(tmp_path)
    today = _today(work, monkeypatch, ref, capsys)
    _proven_api(monkeypatch, pr, tested, run, checked)
    got, _, printed = _run_group(work, monkeypatch, ref, capsys)
    assert got == today
    assert "::notice::the proven head: no tree a run of pull request 7 passed" in printed


def test_a_pull_request_head_that_is_not_this_entry_falls_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # refs/pull/7/head moved on to a commit the queue did not squash.
    work, ref, _, _ = _proven_queue(tmp_path, pr_head={"app.py": "x = 3\n"})
    today = _today(work, monkeypatch, ref, capsys)
    published = _git_out(tmp_path / "origin", "rev-parse", "refs/pull/7/head")
    asked = _proven_api(monkeypatch, published, _git_out(work, "rev-parse", "HEAD^{tree}"))
    got, _, printed = _run_group(work, monkeypatch, ref, capsys)
    assert got == today
    assert "the head of pull request 7 is not this entry" in printed
    assert asked == []


@pytest.mark.parametrize(("pr_adds", "every_area"),
                         [({".github/workflows/y.yml": "on:\n"}, False),
                          ({"scripts/backend_test_select.py": "x = 1\n"}, True)])
def test_a_pull_request_that_changes_a_protected_path_skips_the_proven_head(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    pr_adds: dict[str, str], every_area: bool,
) -> None:
    # Its own run selected without the whole-suite rule: the queue keeps that rule, and reads the
    # group against main exactly as without rule 4a. There the queue's finer reach (#2443) lets a
    # workflow file reach only its own jobs; a decider still runs every area.
    work, ref, pr, tested = _proven_queue(tmp_path, pr_adds=pr_adds)
    today = _today(work, monkeypatch, ref, capsys)
    asked = _proven_api(monkeypatch, pr, tested)
    got, _, printed = _run_group(work, monkeypatch, ref, capsys)
    assert asked == []
    assert f"::notice::the proven head: {next(iter(pr_adds))} is protected" in printed
    assert got == today
    if every_area:
        for area in scope.AREAS:
            assert got[area] == "true", area
    assert (got["pick"], got["matrix"], got["files"]) == ("true", scope.FULL_MATRIX, "")


@pytest.mark.parametrize(("events", "why"), [
    ([{"event": "labeled"}, {"event": "base_ref_changed"}], "the base of pull request 7 changed"),
    ([{"event": "automatic_base_change_succeeded"}], "the base of pull request 7 changed"),
    ([{"event": "labeled"}] * 100, "the events of pull request 7 cannot be read whole"),
    ({"message": "no"}, "the events of pull request 7 cannot be read whole"),
])
def test_a_pull_request_whose_base_may_have_changed_falls_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    events: object, why: str,
) -> None:
    # A run against another base selected from another diff: it proves nothing about main.
    work, ref, pr, tested = _proven_queue(tmp_path, main_moves={"README.md": "two\n"})
    today = _today(work, monkeypatch, ref, capsys)
    asked = _proven_api(monkeypatch, pr, tested, events=events)
    got, _, printed = _run_group(work, monkeypatch, ref, capsys)
    assert got == today
    assert f"::notice::the proven head: {why}" in printed
    assert asked == ["/repos/o/r/issues/7/events?per_page=100"]


@pytest.mark.parametrize("pulls", [[{"number": 7}, {"number": 9}], [{"number": 9}], [], {"x": 1}])
def test_a_head_another_pull_request_also_holds_falls_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    pulls: object,
) -> None:
    # A stack onto another branch on the same head ran another diff: its run proves nothing.
    work, ref, pr, tested = _proven_queue(tmp_path, main_moves={"README.md": "two\n"})
    today = _today(work, monkeypatch, ref, capsys)
    asked = _proven_api(monkeypatch, pr, tested, pulls=pulls)
    got, _, printed = _run_group(work, monkeypatch, ref, capsys)
    assert got == today
    assert f"::notice::the proven head: head {pr[:12]} is not pull request 7's alone" in printed
    assert asked == ["/repos/o/r/issues/7/events?per_page=100",
                     f"/repos/o/r/commits/{pr}/pulls?per_page=100"]


def test_the_proven_head_reads_the_branch_and_this_workflows_own_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    work, ref, pr, tested = _proven_queue(tmp_path, main_moves={"README.md": "two\n"})
    asked = _proven_api(monkeypatch, pr, tested)
    _, _, printed = _run_group(work, monkeypatch, ref, capsys)
    assert f"::notice::the proven head: run 5 of pull request 7 passed tree {tested}" in printed
    assert asked[:5] == ["/repos/o/r/issues/7/events?per_page=100",
                         f"/repos/o/r/commits/{pr}/pulls?per_page=100", "/repos/o/r/pulls/7",
                         PROVEN_HELD,
                         f"{PROVEN_RUNS}{pr}&event=pull_request&status=success&per_page=100"]


@pytest.mark.parametrize("branch", ["main", "feature/x-8", None, ""])
def test_a_run_on_another_branch_proves_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    branch: str | None,
) -> None:
    # A closed pull request onto a branch whose ci.yml forges the proof ran on the same head.
    work, ref, pr, tested = _proven_queue(tmp_path, main_moves={"README.md": "two\n"})
    today = _today(work, monkeypatch, ref, capsys)
    _proven_api(monkeypatch, pr, tested, run={"head_branch": branch})
    got, _, printed = _run_group(work, monkeypatch, ref, capsys)
    assert got == today
    assert "::notice::the proven head: no tree a run of pull request 7 passed" in printed


@pytest.mark.parametrize("held", [
    [{"number": 7}, {"number": 12}], [{"number": 12}, {"number": 7}], [{"number": 12}], [],
    {"x": 1}, ["7"],
])
def test_a_branch_another_pull_request_ever_held_falls_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    held: object,
) -> None:
    # `/commits/<head>/pulls` lists no closed pull request; the branch's list, state=all, does.
    work, ref, pr, tested = _proven_queue(tmp_path, main_moves={"README.md": "two\n"})
    today = _today(work, monkeypatch, ref, capsys)
    asked = _proven_api(monkeypatch, pr, tested, held=held)
    got, _, printed = _run_group(work, monkeypatch, ref, capsys)
    assert got == today
    assert f"::notice::the proven head: branch {PROVEN_BRANCH} is not pull request 7's alone" \
        in printed
    assert asked[-1] == PROVEN_HELD
    assert not any(path.startswith(PROVEN_RUNS) for path in asked)


@pytest.mark.parametrize("pull", [
    {"number": 8, "head": PROVEN_PULL["head"]},
    {"number": 7, "head": {"ref": "", "repo": {"full_name": "o/r"}}},
    {"number": 7, "head": {"ref": PROVEN_BRANCH, "repo": {"full_name": "f/r"}}},
    {"number": 7, "head": {"ref": PROVEN_BRANCH, "repo": None}},
    {"number": 7}, {"message": "Not Found"}, [PROVEN_PULL],
])
def test_a_pull_request_whose_branch_cannot_be_read_falls_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    pull: object,
) -> None:
    work, ref, pr, tested = _proven_queue(tmp_path, main_moves={"README.md": "two\n"})
    today = _today(work, monkeypatch, ref, capsys)
    asked = _proven_api(monkeypatch, pr, tested, pull=pull)
    got, _, printed = _run_group(work, monkeypatch, ref, capsys)
    assert got == today
    assert "::notice::the proven head: the branch of pull request 7 cannot be read" in printed
    assert asked[-1] == "/repos/o/r/pulls/7"


@pytest.mark.parametrize("failing", ["/repos/o/r/pulls/7", PROVEN_HELD, PROVEN_RUNS])
def test_a_failed_lookup_of_the_branch_or_its_runs_falls_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    failing: str,
) -> None:
    work, ref, pr, tested = _proven_queue(tmp_path, main_moves={"README.md": "two\n"})
    today = _today(work, monkeypatch, ref, capsys)
    _proven_api(monkeypatch, pr, tested)
    answer = scope._api

    def api(path: str) -> object:
        if path.startswith(failing):
            raise urllib.error.HTTPError(path, 403, "Forbidden", None, None)
        return answer(path)

    monkeypatch.setattr(scope, "_api", api)
    got, _, printed = _run_group(work, monkeypatch, ref, capsys)
    assert got == today
    assert "the lookup of pull request 7's run failed (HTTPError)" in printed


@pytest.mark.parametrize("workflow_ref", ["", "o/r/ci.yml@refs/heads/x",
                                          "o/r/.github/workflows/a/ci.yml@refs/heads/x"])
def test_an_unknown_workflow_file_falls_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    workflow_ref: str,
) -> None:
    work, ref, pr, tested = _proven_queue(tmp_path, main_moves={"README.md": "two\n"})
    asked = _proven_api(monkeypatch, pr, tested)
    monkeypatch.setenv("GITHUB_WORKFLOW_REF", workflow_ref)
    _, _, printed = _run_group(work, monkeypatch, ref, capsys)
    assert "::notice::the proven head: the workflow file is unknown" in printed
    assert asked == []


def test_the_proof_ci_yml_leaves_is_the_name_rule_4a_reads() -> None:
    # If the name ci.yml emits and the one ci_scope.py reads drift apart, rule 4a stops firing.
    text = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
    assert "run: python3 -I scripts/ci_scope.py ci\n" in text
    emitted = re.findall(r'echo "proof=([^"]+)" >> "\$GITHUB_OUTPUT"', text)
    assert emitted == ["proven-pull-ci-$NUMBER-$(git rev-parse --verify 'HEAD^1')-$TREE"]
    base, tree = "b" * 40, "c" * 40
    name = (emitted[0].replace("$NUMBER", "7")
            .replace("$(git rev-parse --verify 'HEAD^1')", base).replace("$TREE", tree))
    assert name.startswith(f"{scope.PROOF_PREFIX}-ci-")
    found = scope.proof_pattern("ci", "7").fullmatch(name)
    assert found and found.groups() == (base, tree)
    assert not scope.proof_pattern("ci", "70").fullmatch(name)
    assert "name: ${{ steps.leave.outputs.proof }}" in text


def _pull(number: int = 7, ref: str = "main", url: str = "https://api.github.com/repos/o/r") -> dict:
    return {"number": number, "base": {"ref": ref, "repo": {"url": url}}}


@pytest.mark.parametrize("pulls", [
    [], None, [_pull(9)], [_pull(ref="release")], [_pull(url="https://api.github.com/repos/o/x")],
    [_pull(), _pull(9)], ["7"],
])
def test_a_run_of_another_pull_request_or_base_proves_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    pulls: object,
) -> None:
    work, ref, pr, tested = _proven_queue(tmp_path, main_moves={"README.md": "two\n"})
    today = _today(work, monkeypatch, ref, capsys)
    _proven_api(monkeypatch, pr, tested, run={"pull_requests": pulls})
    got, _, printed = _run_group(work, monkeypatch, ref, capsys)
    assert got == today
    assert "::notice::the proven head: no tree a run of pull request 7 passed" in printed


@pytest.mark.parametrize("proof", [
    "proven-pull-ci-9-{root}-{tree}", "proven-pull-ci-7-{other}-{tree}",
    "proven-pull-install-test-7-{root}-{tree}", "tested-tree-ci-{tree}",
])
def test_a_run_that_named_another_pull_request_or_base_proves_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    proof: str,
) -> None:
    # Only what the run wrote while it ran ties it to N and main: its `pull_requests` follows
    # the pull request as it is now (a closed stack onto another branch, reopened against main).
    work, ref, pr, tested = _proven_queue(tmp_path, main_moves={"README.md": "two\n"})
    root = _git_out(work, "rev-list", "--max-parents=0", "HEAD")
    today = _today(work, monkeypatch, ref, capsys)
    _proven_api(monkeypatch, pr, tested,
                proof=proof.format(root=root, other=pr, tree=tested))
    got, _, printed = _run_group(work, monkeypatch, ref, capsys)
    assert got == today
    assert "::notice::the proven head: no tree a run of pull request 7 passed" in printed


def test_a_proven_tree_main_cannot_rebuild_falls_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # The marker names a tree that no commit of main merged with the head gives.
    work, ref, pr, _ = _proven_queue(tmp_path, main_moves={"README.md": "two\n"})
    today = _today(work, monkeypatch, ref, capsys)
    _proven_api(monkeypatch, pr, _git_out(work, "rev-parse", "HEAD~1^{tree}"))
    got, _, printed = _run_group(work, monkeypatch, ref, capsys)
    assert got == today
    assert "no tree a run of pull request 7 passed is rebuilt from main" in printed


@pytest.mark.parametrize("error", [urllib.error.URLError("down"), KeyError("GITHUB_TOKEN"),
                                   ValueError("not JSON")])
def test_a_failed_lookup_of_the_proven_tree_falls_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    error: Exception,
) -> None:
    work, ref, pr, tested = _proven_queue(tmp_path, main_moves={"README.md": "two\n"})
    _proven_api(monkeypatch, pr, tested, error=error)
    got, _, printed = _run_group(work, monkeypatch, ref, capsys)
    assert got["app"] == "true" and got["pick"] == "true"
    assert f"the lookup of pull request 7's run failed ({type(error).__name__})" in printed


@pytest.mark.parametrize("ref", [
    QUEUE_REF,  # no full commit
    "refs/heads/gh-readonly-queue/release/pr-7-" + "a" * 40,  # not main's queue
    "refs/heads/gh-readonly-queue/main/pr-07-" + "a" * 40,
    "refs/heads/gh-readonly-queue/main/pr-7-" + "a" * 40 + "/x",
    "refs/heads/main",
])
def test_a_ref_that_names_no_queue_entry_falls_back_without_a_lookup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], ref: str,
) -> None:
    work, _, pr, tested = _proven_queue(tmp_path)
    asked = _proven_api(monkeypatch, pr, tested)
    got, _, printed = _run_group(work, monkeypatch, ref, capsys)
    assert asked == []
    assert "::notice::the proven head: the ref names no queue entry of main" in printed
    assert got["app"] == "true" and got["pick"] == "true"


def test_a_missing_pull_request_ref_falls_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    work, ref, pr, tested = _proven_queue(tmp_path)
    asked = _proven_api(monkeypatch, pr, tested)
    got, _, printed = _run_group(work, monkeypatch, ref.replace("pr-7-", "pr-8-"), capsys)
    assert asked == []
    assert "git could not read pull request 8 (CalledProcessError)" in printed
    assert got["app"] == "true"


def test_the_proven_head_is_read_by_ci_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # The other scoped workflows (the install test, the ceiling, ZAP, CodeQL) keep reading main.
    work, ref, pr, tested = _proven_queue(tmp_path)
    asked = _proven_api(monkeypatch, pr, tested)
    _run_group(work, monkeypatch, ref, capsys)
    assert asked
    asked.clear()
    out = tmp_path / "out.txt"
    out.unlink()
    monkeypatch.setenv("GITHUB_WORKFLOW_REF", "o/r/.github/workflows/build-ceiling.yml@x")
    assert scope.main(["ci_scope.py", "build-ceiling"]) == 0
    got = dict(line.split("=", 1) for line in out.read_text().splitlines())
    assert asked == []
    # Against main the pull request's frontend change reaches the frontend; from the proven
    # tree (an empty diff) nothing would. The ceiling reads only the build's configuration in
    # the queue (#2443), so it cannot tell the two apart.
    assert got["frontend"] == "true" and got["install"] == "true"


def test_the_proven_answers_only_narrow_a_merge_group() -> None:
    for area in scope.AREAS:
        assert scope.area_scope(area, event="merge_group", changed=[], proven=True)[0] is False
        assert scope.area_scope(area, event="merge_group", changed=[])[0] is True
        assert scope.area_scope(area, event="merge_group", changed=None, proven=True)[0] is True
        # A protected path in the diff from the proven tree runs every area, the queue's finer
        # reach included; read against main a workflow file reaches only its own jobs (#2443).
        assert scope.area_scope(area, event="merge_group", changed=[".github/workflows/x.yml"],
                                proven=True)[0] is True
        assert scope.area_scope(area, event="pull_request", changed=[], proven=True)[0] is True
    assert scope.backend_pick(GROUP, [], "abc123", proven=True)[0] is False
    assert scope.backend_pick(GROUP, [], "abc123")[:3] == (True, scope.FULL_MATRIX, "")
    assert scope.backend_pick(GROUP, [], None, proven=True)[:3] == (True, scope.FULL_MATRIX, "")
    assert scope.backend_pick(GROUP, None, "abc123", proven=True)[:3] == (
        True, scope.FULL_MATRIX, "")


# -- the script runs isolated (#2503) ---------------------------------------------------------------
# `python3 scripts/ci_scope.py` puts scripts/ first on sys.path, so a change that adds
# `scripts/json.py` would run its own code inside the decision of which checks run on it.

_STDLIB_NAMES = ("json", "re", "ast", "subprocess", "dataclasses", "fnmatch", "statistics",
                 "itertools", "urllib")


def _scope_tree(tmp_path: Path) -> Path:
    """A repository holding the script and what it loads, as the checkout does."""
    tree = tmp_path / "tree"
    for name in ("scripts/ci_scope.py", "scripts/backend_test_select.py",
                 "backend/scripts/shard_tests.py"):
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / name, tree / name)
    (tree / "README.md").write_text("one\n")
    for args in (("init", "-q", "-b", "main"), ("add", "."),
                 ("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "main")):
        subprocess.run(["git", "-C", str(tree), *args], check=True, capture_output=True)
    return tree


def _scope_answer(tree: Path, *flags: str) -> tuple[int, str, str]:
    out = tree.parent / "out.txt"
    out.unlink(missing_ok=True)
    env = {"PATH": os.environ["PATH"], "HOME": str(tree.parent), "GITHUB_EVENT_NAME": "schedule",
           "GITHUB_REF": "refs/heads/main", "GITHUB_OUTPUT": str(out)}
    run = subprocess.run([sys.executable, *flags, "scripts/ci_scope.py", "ci"], cwd=tree, env=env,
                         capture_output=True, text=True, check=False)
    return run.returncode, run.stdout, out.read_text() if out.exists() else ""


def test_a_stdlib_named_module_under_scripts_does_not_change_the_scope(tmp_path: Path) -> None:
    tree = _scope_tree(tmp_path)
    before = _scope_answer(tree, "-I")
    assert before[0] == 0 and "install=true" in before[2]
    for name in _STDLIB_NAMES:
        (tree / "scripts" / f"{name}.py").write_text(f"raise SystemExit('planted {name} ran')\n")
    assert _scope_answer(tree, "-I") == before
    # The plant bites without -I: the script's own directory comes first on sys.path there.
    code, _, written = _scope_answer(tree)
    assert code != 0 and written == ""
