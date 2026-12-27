"""Every required check reports on a pull request AND in the merge queue; a draft runs nothing heavy;
the `backend` check gathers what each event needs (#2305).

THE QUEUE. The ruleset's strict up-to-date policy gave way to a merge queue: the queue's run is the
last gate before main, and a required check that never reports there leaves every pull request
waiting in it for ever. So each name in EXPECTED_REQUIRED_CHECKS must come from a job whose
workflow runs on `pull_request` and on `merge_group`, and whose own condition cannot skip it there
by event (it may skip a pull request, by one top-level term, `PR_SKIP`). A skipped MATRIX job is
worse than a missing one: it reports its name unexpanded (`Analyze (${{ matrix.language }})`), so a
required matrix job carries no job-level condition but the draft guard, which is true in the queue
and on every event but a draft's, and `!cancelled()` when it needs another job.

THE DRAFT. A draft cannot merge, so its run measures nothing anyone waits on; the run it gets when it
is marked ready (`ready_for_review`) is the one that tests it. The workflows that cost the minutes
skip their work on a draft and keep their names reporting. A job that holds more than the read-only
token (a secret, a write permission, a self-hosted runner) does not run on a draft at all (#2383): a
draft runs code nobody has reviewed yet. Its `if` is the draft guard, or holds it as its first `&&`
term with no `||` outside parentheses: the exact form the balance-devtools lane reads as guarded.

THE BACKEND GATE. A pull request runs the backend tests its change reaches without coverage, a merge
group the selection of its combined diff without coverage, the night and an untested push to main the
whole suite under coverage. The
required `backend` job judges the three backend jobs against the scope's answer; its step's real
text is run here against every combination that matters.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO / ".github" / "workflows"
sys.path.insert(0, str(REPO / "scripts"))

from check_ci_health import (
    EXPECTED_REQUIRED_CHECKS,  # noqa: E402 — the scripts directory is put on the path first
)

from tests.test_self_hosted_jobs_hold_no_secret import (  # noqa: E402 — after the path
    PICK_MATRIX,
    RUNS_ON,
)

READY = ["opened", "synchronize", "reopened", "ready_for_review"]
DRAFT_GUARD = "github.event.pull_request.draft != true"
# The one event term a required job may hold: it skips a pull request, whose run then reports
# success, and runs in the queue (the build ceiling, 15 October 2026).
PR_SKIP = "github.event_name != 'pull_request'"
# A required job that needs another: the draft guard and `!cancelled()`, so a failed or skipped job
# before it does not skip it (CodeQL's `analyze`, which needs `scan`, 15 October 2026).
NEEDS_GUARD = "${{ " + DRAFT_GUARD + " && !cancelled() }}"


def _load(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def _on(workflow: dict) -> dict:
    # YAML 1.1 reads a bare `on` key as the boolean True.
    on = workflow.get("on", workflow.get(True))
    return on if isinstance(on, dict) else dict.fromkeys([on] if isinstance(on, str) else on)


def _names(key: str, job: dict) -> list[str]:
    """The check names a job reports, its matrix expanded."""
    name = str(job.get("name", key))
    matrix = (job.get("strategy") or {}).get("matrix") or {}
    rows = matrix.get("include") or []
    if "${{ matrix." not in name or not rows:
        return [name]
    return [re.sub(r"\$\{\{ matrix\.(\w+) \}\}", lambda m, r=row: str(r[m.group(1)]), name)
            for row in rows]


def _producers() -> dict[str, list[tuple[str, str, dict]]]:
    out: dict[str, list[tuple[str, str, dict]]] = {}
    for path in sorted(WORKFLOWS.glob("*.yml")):
        workflow = _load(path.name)
        for key, job in (workflow.get("jobs") or {}).items():
            for name in _names(key, job):
                out.setdefault(name, []).append((path.name, key, job))
    return out


PRODUCERS = _producers()


@pytest.mark.parametrize("check", sorted(EXPECTED_REQUIRED_CHECKS))
def test_every_required_check_reports_on_a_pull_request_and_in_the_queue(check: str) -> None:
    producers = PRODUCERS.get(check)
    assert producers, f"no job reports the required check {check!r}"
    for workflow, key, job in producers:
        on = _on(_load(workflow))
        assert "pull_request" in on, f"{workflow}: no pull_request trigger ({check!r})"
        assert "merge_group" in on, f"{workflow}: no merge_group trigger ({check!r})"
        cond = str(job.get("if", ""))
        # A condition may follow the scope's answer or a draft; never the event itself, but for
        # one top-level term that skips a pull request (the job then reports success there) and
        # nothing else: the queue's run is the one that must do the work (the owner,
        # 15 October 2026).
        terms = _if_terms(job) or []
        rest = cond if PR_SKIP not in terms else " && ".join(t for t in terms if t != PR_SKIP)
        assert "merge_group" not in rest and "event_name" not in rest, (
            f"{workflow} job `{key}`: its condition can skip it by event: {cond}")
        if (job.get("strategy") or {}).get("matrix"):
            # `!cancelled()` beside it is false only in a cancelled run, which nobody waits on.
            assert not cond or cond in ("${{ " + DRAFT_GUARD + " }}", NEEDS_GUARD), (
                f"{workflow} job `{key}` is a required matrix job with a condition: "
                "skipped, it would report its name unexpanded")


def test_the_parser_finds_the_matrix_names() -> None:
    assert {"Analyze (python)", "Analyze (javascript-typescript)"} <= set(PRODUCERS)


BODY_STEPS = {
    "The body carries a Closes line": "python3 scripts/check_pr_closes_line.py --pr \"$PR_NUMBER\"",
    "The body credits no tool": "python3 scripts/check_no_ai_attribution.py --pr \"$PR_NUMBER\"",
}
# What each body step reads from its environment, and nothing else: a name more is a text the check
# never asked for, and one less is a check that reads nothing.
BODY_ENV = {
    "The body carries a Closes line": {"PR_BODY", "PR_AUTHOR", "PR_NUMBER", "GH_TOKEN"},
    "The body credits no tool": {"PR_BODY", "PR_TITLE", "PR_NUMBER", "GH_TOKEN"},
}


def test_the_pull_request_body_checks_run_in_the_required_check_and_hear_an_edit() -> None:
    """The body's two checks are steps of `fast check` alone since pr-body.yml, which only repeated
    them, went on 8 November 2026. A corrected body or title must run them again (#544), so the
    workflow hears `edited`; a merge group has no body, so they run on a pull request only, and a red
    step before them does not hide what the body lacks. The body and title reach them through the
    environment, never interpolated into the shell."""
    workflow = _load("fast.yml")
    assert "edited" in _on(workflow)["pull_request"]["types"]
    assert "merge_group" in _on(workflow)
    job = workflow["jobs"]["fast"]
    # The draft guard alone (the job runs on the self-hosted runner): true in the queue.
    assert job["if"] == DRAFT_GUARD
    assert job["name"] == "fast check"
    # A job that may fail and still pass would let a red body step through (#2724).
    assert "continue-on-error" not in job, job.get("continue-on-error")
    steps = {s.get("name"): s for s in job["steps"]}
    for name, run in BODY_STEPS.items():
        step = steps[name]
        # Exactly these keys (#2724): `continue-on-error` would turn a red step green, `timeout-minutes`
        # or `shell` would change how it ends or what runs it, `working-directory` where its script
        # is found and `uses` what it is; any other key is one nobody reviewed for it.
        assert set(step) == {"name", "if", "env", "run"}, (name, sorted(set(step) - {"name", "if", "env", "run"}))
        assert set(step["env"]) == BODY_ENV[name], (name, sorted(step["env"]))
        assert step["if"] == "${{ !cancelled() && github.event_name == 'pull_request' }}", name
        assert step["run"] == run, name
        assert step["env"]["PR_BODY"] == "${{ github.event.pull_request.body }}", name
        assert step["env"]["PR_NUMBER"] == "${{ github.event.pull_request.number }}", name
        assert step["env"]["GH_TOKEN"] == "${{ github.token }}", name
    # Around them (#2724): no step of the job runs on `always()`, which a cancelled run does not stop
    # (the shape the required aggregates below refuse), and a step may fail without failing the job
    # only where it is a cache restore or save, which the install after it checks by sha256.
    for step in job["steps"]:
        assert "always()" not in str(step.get("if", "")), (step.get("name"), step.get("if"))
    tolerated = [s for s in job["steps"] if "continue-on-error" in s]
    assert all(str(s.get("uses", "")).startswith("actions/cache/") for s in tolerated), [
        s.get("name") for s in tolerated]
    assert steps["The body carries a Closes line"]["env"]["PR_AUTHOR"] == (
        "${{ github.event.pull_request.user.login }}")
    assert steps["The body credits no tool"]["env"]["PR_TITLE"] == "${{ github.event.pull_request.title }}"
    # Each runs once in the repository: a second copy is what pr-body.yml was.
    every_run = [str(s.get("run", "")) for path in sorted(WORKFLOWS.glob("*.yml"))
                 for j in _load(path.name)["jobs"].values() for s in j.get("steps", [])]
    for run in BODY_STEPS.values():
        assert sum(r.count(run) for r in every_run) == 1, run
    # The queue's runs share no concurrency group with each other: the number is empty there.
    assert "github.event.pull_request.number || github.ref" in str(workflow["concurrency"])


# Since 6 November 2026 (the owner) the pull request's one required check is fast.yml's; the heavy
# workflows run weekly and on dispatch, so no pull request wakes them.
def test_a_draft_marked_ready_runs_again() -> None:
    assert set(READY) <= set(_on(_load("fast.yml"))["pull_request"]["types"])


@pytest.mark.parametrize(
    "workflow", ["ci.yml", "install-test.yml", "build-ceiling.yml", "codeql.yml", "dependency-audit.yml",
                 "docs.yml", "zap-baseline.yml", "api-fuzz.yml"])
def test_a_heavy_workflow_runs_weekly_and_by_hand_only(workflow: str) -> None:
    assert set(_on(_load(workflow))) == {"schedule", "workflow_dispatch"}


@pytest.mark.parametrize("workflow", ["ci.yml", "install-test.yml", "codeql.yml"])
def test_the_scope_reads_the_draft(workflow: str) -> None:
    steps = _load(workflow)["jobs"]["scope"]["steps"]
    scope = [s for s in steps if "scripts/ci_scope.py" in str(s.get("run", ""))]
    assert len(scope) == 1
    assert scope[0]["env"]["PR_DRAFT"] == "${{ github.event.pull_request.draft }}"


def test_every_workflow_runs_the_scope_script_isolated() -> None:
    # `python3 scripts/ci_scope.py` puts scripts/ first on sys.path: a change that adds
    # `scripts/json.py` would run inside the decision of which checks run on it (#2503).
    runs = {path.name: [str(s["run"]) for job in _load(path.name)["jobs"].values()
                        for s in job.get("steps", []) if "ci_scope.py" in str(s.get("run", ""))]
            for path in sorted(WORKFLOWS.glob("*.yml"))}
    found = {name: lines for name, lines in runs.items() if lines}
    assert set(found) == {"ci.yml", "install-test.yml", "build-ceiling.yml", "codeql.yml",
                          "zap-baseline.yml"}
    plain = [line for lines in found.values() for line in lines
             if not re.fullmatch(r"python3 -I scripts/ci_scope\.py [a-z-]+\n?", line)]
    assert plain == []


CODEQL_SCOPE = "(needs.scope.result != 'success' || needs.scope.outputs.codeql == 'true')"


class _Ctx(dict):
    """An Actions context: a missing property is null, here an empty context, equal to no string."""

    def __getattr__(self, key: str) -> object:
        value = self.get(key, {})
        return _Ctx(value) if isinstance(value, dict) else value


def _runs(cond: str, *, event: str, draft: bool = False, scope: str = "skipped", codeql: str = "") -> bool:
    # The few operators CodeQL's conditions use, as Python's; `!=` and `==` survive the `!` rewrite.
    py = cond.removeprefix("${{ ").removesuffix(" }}").replace("!cancelled()", "(not cancelled())")
    py = py.replace("&&", " and ").replace("||", " or ")
    assert "!" not in py.replace("!=", ""), cond
    pull_request = {"draft": draft} if event == "pull_request" else {}
    names = {"github": _Ctx(event_name=event, event={"pull_request": pull_request} if pull_request else {}),
             "needs": _Ctx(scope={"result": scope, "outputs": {"codeql": codeql} if codeql else {}}),
             "cancelled": lambda: False, "true": True}
    return bool(eval(py, {"__builtins__": {}}, names))  # noqa: S307 - the workflow's own condition


# (event, draft, scope's result, scope's answer) -> whether the analysis runs. THE QUEUE ANALYSES
# (the owner, 16 October 2026): it has no scope job, and a skipped scope runs the analysis.
CODEQL_RUNS = [
    ("merge_group", False, "skipped", "", True),
    ("schedule", False, "skipped", "", True),
    ("workflow_dispatch", False, "skipped", "", True),
    ("pull_request", False, "success", "true", True),
    ("pull_request", False, "success", "false", False),
    ("pull_request", False, "failure", "", True),
]


@pytest.mark.parametrize(("event", "draft", "scope", "codeql", "runs"), CODEQL_RUNS,
                         ids=[f"{c[0]}-{c[2]}-{c[3] or 'none'}" for c in CODEQL_RUNS])
def test_codeql_analyses_in_the_queue_and_where_the_scope_says_yes(
        event: str, draft: bool, scope: str, codeql: str, runs: bool) -> None:
    jobs = _load("codeql.yml")["jobs"]
    # The table's "skipped" scope is the scope's own condition: it reads a pull request only.
    assert _runs(jobs["scope"]["if"], event=event, draft=draft) is (event == "pull_request")
    context = {"event": event, "draft": draft, "scope": scope, "codeql": codeql}
    # The scan runs, and every one of `analyze`'s steps with it: the download, the upload and the
    # check of the scan's result. A queue whose analyze skipped its steps would report green unanalysed.
    assert _runs(jobs["scan"]["if"], **context) is runs
    for step in jobs["analyze"]["steps"]:
        assert _runs(step.get("if", "true"), **context) is runs, step["name"]
    # The required names never skip whole on any of these events.
    assert _runs(jobs["analyze"]["if"], **context)


def test_codeql_reports_in_the_queue_and_never_runs_on_a_draft() -> None:
    jobs = _load("codeql.yml")["jobs"]
    # The required names: the draft guard and `!cancelled()`, so a failed or skipped scan does not
    # skip it (a skipped required job would report success); its steps skip on a pull request whose
    # scope found nothing to analyse (scripts/ci_scope.py, fail-closed), and run everywhere else.
    job = jobs["analyze"]
    assert job["name"] == "Analyze (${{ matrix.language }})"
    assert job["needs"] == ["scope", "scan"] and job["if"] == NEEDS_GUARD
    for step in job["steps"]:
        assert step.get("if") == CODEQL_SCOPE, step["name"]
    # The scan is no required name: it skips whole on a draft and when the scope says no; a scope
    # that failed or was skipped (the queue, the night, a dispatch) runs it.
    scan = jobs["scan"]
    assert scan["if"] == "${{ " + DRAFT_GUARD + " && !cancelled() && " + CODEQL_SCOPE + " }}"
    assert all("if" not in step for step in scan["steps"])
    assert not _runs(scan["if"], event="pull_request", draft=True)
    assert not _runs(job["if"], event="pull_request", draft=True)


# What balance-devtools' lane (box/jules_lane.py, ci_secret_jobs) counts as more than the read-only
# token: a secret anywhere in an expression (GITHUB_TOKEN aside), a write permission of the job or the
# workflow, or a runner that is not GitHub's. A local action or reusable workflow it calls, and the
# privileged triggers (pull_request_target, workflow_run, issue_comment, a push), are read by the lane
# only.
_SECRET = re.compile(r"\$\{\{(?:(?!\}\}).)*?\bsecrets\b(?!\.GITHUB_TOKEN\b)", re.I | re.S)
_HOSTED = re.compile(r"(ubuntu|windows|macos)-[A-Za-z0-9.-]+")
_DEPENDABOT_ONLY = "github.actor == 'dependabot[bot]'"


def _writes(perms: object) -> bool:
    if isinstance(perms, dict):
        return any(str(v).strip().lower() == "write" for v in perms.values())
    return perms is not None and str(perms).strip().lower() == "write-all"


def _own_runner(job: dict) -> bool:
    if "runs-on" not in job:
        return not str(job.get("uses", "")).startswith("./")
    labels = job["runs-on"]
    labels = [labels] if isinstance(labels, str) else labels
    return not (isinstance(labels, list) and labels
                and all(isinstance(x, str) and _HOSTED.fullmatch(x.strip()) for x in labels))


def _holds_more_than_the_read_only_token(workflow: dict, job: dict) -> bool:
    top = yaml.safe_dump({k: v for k, v in workflow.items() if k != "jobs"}, width=1 << 30)
    return (bool(_SECRET.search(top) or _SECRET.search(yaml.safe_dump(job, width=1 << 30)))
            or "secrets" in job or _writes(workflow.get("permissions")) or _writes(job.get("permissions"))
            or _own_runner(job))


def _if_terms(job: dict) -> list[str] | None:
    cond = str(job.get("if", "")).strip()
    m = re.fullmatch(r"\$\{\{(.*)\}\}", cond, re.S)
    terms = _top_level_terms(m.group(1) if m else cond)
    return None if terms is None else [re.sub(r"\s+", " ", t) for t in terms]


def test_the_token_reader_sees_what_the_lane_sees() -> None:
    hosted = {"runs-on": "ubuntu-latest"}
    assert not _holds_more_than_the_read_only_token({}, {**hosted, "env": {"T": "${{ secrets.GITHUB_TOKEN }}"}})
    for workflow, job in (
        ({}, {**hosted, "env": {"T": "${{ secrets['X'] }}"}}),
        ({}, {**hosted, "steps": [{"run": "echo ${{ toJSON(secrets) }}"}]}),
        ({}, {"uses": "org/repo/.github/workflows/x.yml@v1", "secrets": "inherit"}),
        ({"permissions": {"contents": "write"}}, hosted),
        ({"env": {"T": "${{ secrets.X }}"}}, hosted),
        ({}, {**hosted, "permissions": "write-all"}),
        ({}, {"runs-on": ["balance"]}),
        ({}, {"runs-on": {"group": "ours"}}),
        ({}, {"runs-on": "${{ matrix.os }}"}),
    ):
        assert _holds_more_than_the_read_only_token(workflow, job), (workflow, job)


def _top_level_terms(cond: str) -> list[str] | None:
    """The `&&` terms of an expression outside parentheses and quotes; None when it has a top-level
    `||` or is unbalanced."""
    terms, depth, quoted, start, i = [], 0, False, 0, 0
    while i < len(cond):
        c = cond[i]
        if c == "'":
            quoted = not quoted
        elif not quoted and c in "()":
            depth += 1 if c == "(" else -1
            if depth < 0:
                return None
        elif not quoted and depth == 0 and cond.startswith("||", i):
            return None
        elif not quoted and depth == 0 and cond.startswith("&&", i):
            terms.append(cond[start:i].strip())
            start, i = i + 2, i + 1
        i += 1
    return None if quoted or depth else [*terms, cond[start:].strip()]


def test_the_guard_reader_reads_the_lane_s_form() -> None:
    assert _top_level_terms(DRAFT_GUARD + " && !cancelled() && (a || b)") == [
        DRAFT_GUARD, "!cancelled()", "(a || b)"]
    assert _top_level_terms(DRAFT_GUARD + " || a") is None
    assert _top_level_terms("(" + DRAFT_GUARD + " && a") is None


_ON_A_PULL_REQUEST = sorted(p.name for p in WORKFLOWS.glob("*.yml")
                            if {"pull_request", "pull_request_target"} & set(_on(_load(p.name))))


@pytest.mark.parametrize("workflow", _ON_A_PULL_REQUEST)
def test_no_job_with_more_than_the_read_only_token_runs_on_a_draft(workflow: str) -> None:
    doc = _load(workflow)
    guarded = 0
    for key, job in doc["jobs"].items():
        if not _holds_more_than_the_read_only_token(doc, job):
            continue
        terms = _if_terms(job)
        # A job for Dependabot alone never runs a person's branch (the old auto-merge's shape), but
        # only under pull_request: under pull_request_target github.actor can be Dependabot on a stranger's
        # branch.
        bot_only = _DEPENDABOT_ONLY in terms and "pull_request_target" not in _on(doc) if terms else False
        assert terms and (DRAFT_GUARD in terms or bot_only), (
            f"{workflow} job `{key}` holds more than the read-only token and can run on a draft: "
            f"{job.get('if')!r}")
        guarded += DRAFT_GUARD in terms
    if workflow in ("ci.yml", "codeql.yml"):
        assert guarded, f"{workflow}: no job found that holds more than the read-only token"


def test_the_build_ceiling_skips_a_draft_and_a_pull_request() -> None:
    job = _load("build-ceiling.yml")["jobs"]["cold-build-ceiling"]
    # In the queue its scope may skip it too (scripts/ci_scope.py, fail-closed).
    assert _if_terms(job) == [DRAFT_GUARD, PR_SKIP, "!cancelled()",
                              "(needs.scope.result != 'success' || needs.scope.outputs.ceiling == 'true')"]
    assert "matrix" not in job.get("strategy", {}) and "${{" not in job["name"]


def test_the_link_check_runs_on_the_week() -> None:
    """The offline check runs on every event (it is main's check on the Monday run, docs.yml has no
    push trigger) or names the queue and the schedule in its condition; either way it runs on
    Monday (weekly and by hand only since 6 November 2026)."""
    workflow = _load("docs.yml")
    assert "schedule" in set(_on(workflow))
    steps = workflow["jobs"]["link-check"]["steps"]
    # lychee runs from the pinned binary since #2711, no longer through lychee-action's `args`.
    offline = [s for s in steps if re.search(r"\blychee\b.*--offline", str(s.get("run", "")))]
    assert offline, "docs.yml's link-check lost its offline lychee step"
    assert all("if" not in s or all(f"github.event_name == '{event}'" in str(s["if"])
                                    for event in ("merge_group", "schedule")) for s in offline)


# -- the backend gate --------------------------------------------------------------------------


def _gate_step() -> tuple[str, dict]:
    job = _load("ci.yml")["jobs"]["backend"]
    assert set(job["needs"]) == {"scope", "backend-static", "backend-test", "backend-pick",
                                 "backend-postgres"}
    step = next(s for s in job["steps"]
                if s["name"] == "Every backend job this event needs must have passed")
    return step["run"], step["env"]


def _judge(scope: str, tests: str, cover: str, pick: str,
           static: str, covered: str, picked: str,
           postgres: str = "true", on_postgres: str = "success") -> int:
    # The PostgreSQL job passed unless a case says otherwise (its own cases:
    # test_ci_postgres_scope.py).
    run, env = _gate_step()
    assert set(env) == {"SCOPE", "TESTS", "COVER", "PICK", "STATIC", "COVERED", "PICKED",
                        "POSTGRES", "ON_POSTGRES"}
    values = {"SCOPE": scope, "TESTS": tests, "COVER": cover, "PICK": pick,
              "STATIC": static, "COVERED": covered, "PICKED": picked,
              "POSTGRES": postgres, "ON_POSTGRES": on_postgres}
    proc = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", run],
                          env={**os.environ, **values}, capture_output=True, text=True, check=False)
    return proc.returncode


@pytest.mark.parametrize(
    ("case", "args"),
    [
        ("pull request, all ran", ("success", "true", "false", "true", "success", "skipped", "success")),
        ("pull request, nothing selected", ("success", "true", "false", "false", "success", "skipped", "skipped")),
        ("main, tested tree", ("success", "false", "true", "false", "skipped", "success", "skipped")),
        ("main, untested tree", ("success", "true", "true", "false", "success", "success", "skipped")),
        ("merge group", ("success", "true", "false", "true", "success", "skipped", "success")),
    ],
)
def test_the_backend_gate_passes_what_the_event_needs(case: str, args: tuple[str, ...]) -> None:
    assert _judge(*args) == 0, case


@pytest.mark.parametrize(
    ("case", "args"),
    [
        ("a selected shard failed", ("success", "true", "false", "true", "success", "skipped", "failure")),
        ("the selection was skipped though picked", ("success", "true", "false", "true", "success", "skipped", "skipped")),
        ("the coverage was skipped on main", ("success", "false", "true", "false", "skipped", "skipped", "skipped")),
        ("the coverage was cancelled", ("success", "false", "true", "false", "skipped", "cancelled", "skipped")),
        ("the static job skipped while tests run", ("success", "true", "false", "true", "skipped", "skipped", "success")),
        ("a job not needed failed", ("success", "true", "false", "true", "success", "failure", "success")),
        # A scope that did not succeed answers nothing: every job is needed.
        ("failed scope, coverage skipped", ("failure", "", "", "", "success", "skipped", "success")),
        ("failed scope, selection skipped", ("failure", "", "", "", "success", "success", "skipped")),
        ("failed scope, static skipped", ("failure", "", "", "", "skipped", "success", "success")),
    ],
)
def test_the_backend_gate_refuses_what_the_event_needed_and_did_not_get(
    case: str, args: tuple[str, ...]
) -> None:
    assert _judge(*args) != 0, case


def test_the_coverage_steps_wait_for_the_coverage_shards() -> None:
    steps = _load("ci.yml")["jobs"]["backend"]["steps"]
    after = steps[1:]
    assert after
    for step in after:
        assert step.get("if") == "needs.backend-test.result == 'success'", step["name"]


def test_the_selected_shards_split_what_the_scope_chose() -> None:
    job = _load("ci.yml")["jobs"]["backend-pick"]
    # The scope's matrix on every runner, hosted or self-hosted. The expression itself, and each
    # event's answer, in test_self_hosted_jobs_hold_no_secret.py.
    assert job["runs-on"] == RUNS_ON
    assert job["strategy"]["matrix"]["shard"] == PICK_MATRIX
    run = next(s for s in job["steps"] if "backend_test_select.py --split" in str(s.get("run", "")))
    assert run["env"]["BACKEND_FILES"] == "${{ needs.scope.outputs.files }}"
    assert run["env"]["BACKEND_SKIP"] == "${{ needs.scope.outputs.skip }}"
    assert run["env"]["TOTAL"] == "${{ strategy.job-total }}"
    assert "--cov" not in run["run"]
    cover = _load("ci.yml")["jobs"]["backend-test"]
    assert "needs.scope.outputs.cover == 'true'" in cover["if"]


# -- ci-health reads main's verdict from a push, the night's from the cron ---------------------


def test_ci_health_judges_main_by_its_newest_push_not_by_the_week(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Main's verdict is main.yml's newest push run (`fast check` runs on the pull request and in the
    # queue only since 6 November 2026); ci.yml's weekly full run is a cron that must keep firing.
    import check_ci_health as health

    asked: list[str | None] = []

    def latest(wf: str, *, no_branch: bool, event: str | None):
        asked.append(event)
        return None, "stub"

    monkeypatch.setattr(health, "_latest_completed", latest)
    health._check_workflow("main.yml", health.POLICY["main.yml"])
    assert asked == ["push"]
    assert health.POLICY["ci.yml"]["stale_days"]


# -- the queue's finer reach (CI step 1, 16 October 2026) ----------------------------------------


def test_the_zap_scan_follows_its_own_answer_and_is_no_required_check() -> None:
    job = _load("zap-baseline.yml")["jobs"]["scan"]
    assert _if_terms(job) == ["!cancelled()",
                              "(needs.scope.result != 'success' || needs.scope.outputs.zap == 'true')"]
    assert not set(_names("scan", job)) & EXPECTED_REQUIRED_CHECKS


@pytest.mark.parametrize("workflow", ["ci.yml", "install-test.yml", "build-ceiling.yml",
                                      "zap-baseline.yml"])
def test_a_job_the_queue_may_skip_reads_its_answer_fail_closed(workflow: str) -> None:
    # Skipped by its condition, a job reports success under its name; it is skipped only when the
    # scope job succeeded and said so.
    for key, job in _load(workflow)["jobs"].items():
        cond = str(job.get("if", ""))
        for answer in re.findall(r"needs\.scope\.outputs\.(\w+) == 'true'", cond):
            assert f"needs.scope.result != 'success' || needs.scope.outputs.{answer} == 'true'" in (
                cond), f"{workflow} job `{key}`: {cond}"
        # ...and reads it in no other form (`!= 'false'`, `== 'false'`, a bare truthy test).
        rest = re.sub(r"\(needs\.scope\.result != 'success' \|\| needs\.scope\.outputs\.\w+ == 'true'\)",
                      "", cond)
        assert "needs.scope.outputs." not in rest, f"{workflow} job `{key}`: {cond}"


# -- the required aggregates stop with a cancelled run ------------------------------------------
# `backend`, `frontend` and the browser check gather other jobs' results and fail themselves when
# one did not pass: skipped, a required job reports success. They ran `always()`, which a cancelled
# run does not stop: run 39407721608, cancelled by a newer push at 10:30Z on 20 October 2026, still
# started `frontend` at 10:56Z and ran the whole suite for the dead commit, while the new head's run
# sat pending in the same concurrency group. `!cancelled()` is the same on every run that was not
# cancelled: true after a needed job failed, was skipped or hit its own timeout (run 39413840043
# measured the timeout: the job ran and read `cancelled`). In a cancelled run the server cancels a
# job whose condition is false (the workflow cancellation reference); thirty cancelled CodeQL runs,
# whose `analyze` waits on `scan` the same way, concluded `cancelled` every time, never `skipped`.

# job -> (the step that fails it, the needed job it reads, the scope's answer the job follows)
AGGREGATES = {
    "backend": ("Every backend job this event needs must have passed", "backend-test", "backend"),
    "frontend": ("Static job and suite must both have passed", "frontend-static", "frontend"),
    "e2e": ("Both E2E shards must have passed", "e2e-shard", "app"),
}
RESULTS = ("success", "failure", "skipped", "cancelled")


def _holds(cond: str, *, cancelled: bool, needs: dict[str, str], scope: str = "success",
           answers: dict[str, str] | None = None, draft: bool = False) -> bool:
    """A condition of ci.yml, evaluated: the status functions, `needs` and the draft guard."""
    py = cond.strip().removeprefix("${{").removesuffix("}}").strip()
    py = py.replace("!cancelled()", "(not cancelled())").replace("&&", " and ").replace("||", " or ")
    assert "!" not in py.replace("!=", ""), cond
    # A job's name may hold a hyphen, which Python would read as a minus.
    py = re.sub(r"needs\.([a-z0-9-]+)", lambda m: "needs." + m.group(1).replace("-", "_"), py)
    context = {key.replace("-", "_"): {"result": result} for key, result in needs.items()}
    context["scope"] = {"result": scope, "outputs": answers or {}}
    names = {"github": _Ctx(event_name="pull_request", event={"pull_request": {"draft": draft}}),
             "needs": _Ctx(context), "cancelled": lambda: cancelled, "always": lambda: True,
             "true": True, "false": False}
    return bool(eval(py, {"__builtins__": {}}, names))  # noqa: S307 - the workflow's own condition


def _aggregate(key: str) -> dict:
    return _load("ci.yml")["jobs"][key]


@pytest.mark.parametrize("key", sorted(AGGREGATES))
def test_a_required_aggregate_stops_with_a_cancelled_run(key: str) -> None:
    job = _aggregate(key)
    terms = _if_terms(job)
    assert terms is not None and terms[0] == DRAFT_GUARD, job["if"]
    assert "!cancelled()" in terms and "always()" not in str(job["if"]), job["if"]
    _, _, answer = AGGREGATES[key]
    others = [n for n in job["needs"] if n != "scope"]
    for result in RESULTS:
        needs = dict.fromkeys(others, result)
        for scope, answers in (("success", {answer: "true"}), ("failure", {})):
            # A cancelled run: false, so the server cancels the job and none of its steps runs.
            assert not _holds(job["if"], cancelled=True, needs=needs, scope=scope, answers=answers)
            # Any other run: true whatever the needed jobs concluded, so the job judges them.
            assert _holds(job["if"], cancelled=False, needs=needs, scope=scope, answers=answers), (
                key, result, scope)
    # The scope's answer still skips it on a run that need not measure it, and a draft never runs it.
    assert not _holds(job["if"], cancelled=False, needs={}, answers={answer: "false"})
    assert not _holds(job["if"], cancelled=False, needs={}, answers={answer: "true"}, draft=True)


def _fails_itself(key: str, result: str) -> bool:
    step_name, need, _ = AGGREGATES[key]
    if key == "backend":
        # Scope succeeded and needs the coverage shards; the other two passed.
        return _judge("success", "true", "true", "true", "success", result, "success") != 0
    step = next(s for s in _aggregate(key)["steps"] if s["name"] == step_name)
    if "if" in step and not _holds(step["if"], cancelled=False, needs={need: result}):
        return False
    if key == "frontend":
        # The join reads two jobs: each result alone must fail it, the other one passing.
        return all(_runs_red(step, {"frontend-static": a, "frontend-tests": b})
                   for a, b in ((result, "success"), ("success", result))) if result != "success" \
            else _runs_red(step, {"frontend-static": "success", "frontend-tests": "success"})
    return _runs_red(step, {need: result})


def _runs_red(step: dict, results: dict[str, str]) -> bool:
    run, env = step["run"], {}
    for name, value in step.get("env", {}).items():
        for job, result in results.items():
            value = value.replace("${{ needs." + job + ".result }}", result)
        assert "${{" not in value, value
        env[name] = value
    for job, result in results.items():
        run = run.replace("${{ needs." + job + ".result }}", result)
    assert "${{" not in run, run
    proc = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", run],
                          capture_output=True, text=True, check=False, env={**os.environ, **env})
    return proc.returncode != 0


@pytest.mark.parametrize("key", sorted(AGGREGATES))
@pytest.mark.parametrize("result", RESULTS)
def test_a_required_aggregate_still_fails_itself_on_what_did_not_pass(key: str, result: str) -> None:
    assert _fails_itself(key, result) is (result != "success"), (key, result)


def test_the_condition_reader_tells_the_two_status_functions_apart() -> None:
    # `always()` holds in a cancelled run; the shape above refuses it for that reason.
    assert _holds("${{ always() }}", cancelled=True, needs={})
    assert not _holds("${{ !cancelled() }}", cancelled=True, needs={})
    assert _holds("${{ !cancelled() }}", cancelled=False, needs={})


def _fast_tests_step() -> dict:
    steps = _load("fast.yml")["jobs"]["fast"]["steps"]
    [step] = [s for s in steps if str(s.get("name", "")).startswith("Backend: short regression set")]
    return step


def test_the_fast_check_runs_the_cheap_guards_that_reached_main_red() -> None:
    """Two reds reached main on 8 November 2026 that only the weekly run saw (#2716): the
    `.env.example` sync runs in the fixed set, the amount-sign gate's test when frontend/ changed,
    the one case the job sets node up for."""
    step = _fast_tests_step()
    run = str(step["run"])
    fixed = re.search(r"^\s*tests=\(\n(.*?)\n\s*\)$", run, re.M | re.S)
    assert fixed and "tests/test_env_example_sync.py" in fixed.group(1).split()
    assert step["env"]["FRONTEND"] == "${{ steps.what.outputs.frontend }}"
    frontend = re.search(r'if \[ "\$FRONTEND" = true \]; then\n(.*?)\n\s*fi$', run, re.M | re.S)
    assert frontend and "tests+=(tests/test_amount_sign_gate.py)" in frontend.group(1)
    assert run.count("test_amount_sign_gate.py") == 1
    node = [s for s in _load("fast.yml")["jobs"]["fast"]["steps"] if s.get("name") == "Setup Node"]
    assert [s["if"] for s in node] == ["steps.what.outputs.frontend == 'true'"]
    named = set(re.findall(r"tests/test_\w+\.py", run))
    assert named and all((REPO / "backend" / t).is_file() for t in named)
