"""A job on the organisation's self-hosted runner holds no secret and no write token, and takes the
runner through one `runs-on` expression only.

THE RUNNER. The organisation's self-hosted runner shares one machine between its jobs, so a job that
receives a secret or a write token stays on GitHub's runner, and the self-hosted jobs carry nothing
worth reading.

THE EXPRESSION. Every self-hosted job names the runner with RUNS_ON, verbatim: the opt-in first
(only the repo variable CI_SELF_HOSTED set to `on` (any case) lets a job reach the runner; unset,
`off` or any other value sends every job to `ubuntu-24.04`, so a runner that is down or off never
holds a job), then the kit's own fallback for Dependabot and forks. A merge group runs on GitHub's
runner (13 November 2026, as in the organisation's other repositories): every expression says so
itself, `github.event_name != 'merge_group'` beside its opt-in, CodeQL's scan (RUNS_ON_CODEQL_SCAN)
included. The expression is evaluated here, case by case, because `&&` binds tighter than `||` and
one missing parenthesis sends everything to the runner.

THE EVENTS. A push to main or a tag, the schedule and a run by hand start a workflow from this
repository's own branches (a called workflow, `workflow_call`, runs under its caller's event and is
held to it there); any other trigger (a pull request, the merge queue and the push of its
`gh-readonly-queue/` branch, a comment) can carry a change nobody here pushed. Under such an event a
job reaches the runner only from a pull request of this repository's own branches: from a fork's pull
request and under every other such event, each job's `runs-on` is a GitHub label or one of the
expressions below and names GitHub's runner whatever the opt-ins say
(test_only_own_branches_reach_the_runner).

THE DOCKER LABS. The install test, the build ceiling and the ZAP scan start containers or cgroups
and change the machine they run on, and ci.yml's `backend-postgres` runs a PostgreSQL service
container (a `balance` slot has no Docker), so they take a runner of their own through a second expression,
RUNS_ON_DOCKER: the same trusted-code fallback behind its own opt-in, CI_DOCKER_LOCAL, and the
label `balance-docker` in place of `balance`. Unset (as it is until such a runner exists) they stay
on `ubuntu-24.04`. They hold no secret and no write token either.

THE FAST POOL. The short jobs (a minute or two at most, FAST_JOBS) take RUNS_ON_FAST: the one
expression, but behind a second opt-in, CI_FAST_POOL, they ask for the label `balance-fast`, which
runners of their own carry beside the shared slots, so a short check no longer waits behind a long
suite. Off or unset they ask for `balance` as before; CI_SELF_HOSTED and the kit's fallback decide
first, as for every other job.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
WORKFLOWS = sorted((REPO / ".github" / "workflows").glob("*.yml"))

# The balance-devtools kit's condition: Dependabot's runs and a fork's pull request stay hosted.
UNTRUSTED = (
    "(github.actor == 'dependabot[bot]' || startsWith(github.head_ref, 'dependabot/') "
    "|| startsWith(github.ref_name, 'dependabot/') || (github.event_name == 'pull_request' "
    "&& github.event.pull_request.head.repo.full_name != github.repository))"
)
KIT = UNTRUSTED + " && 'ubuntu-24.04' || fromJSON('[\"self-hosted\",\"linux\",\"x64\",\"balance\"]')"
RUNS_ON = "${{ vars.CI_SELF_HOSTED == 'on' && github.event_name != 'merge_group' && (" + KIT + ") || 'ubuntu-24.04' }}"
# CodeQL's scan: the one expression, but a merge group stays on GitHub's runner (the analysis of
# what lands on main comes from no shared slot, and a merge group cannot tell a fork's entry), and a
# pull request's scan reaches the runner only behind its own opt-in, CI_CODEQL_LOCAL (owner, 21 Oct).
RUNS_ON_CODEQL_SCAN = "${{ github.event_name != 'merge_group' && vars.CI_SELF_HOSTED == 'on' && vars.CI_CODEQL_LOCAL == 'on' && (" + KIT + ") || 'ubuntu-24.04' }}"
DOCKER_KIT = UNTRUSTED + " && 'ubuntu-24.04' || fromJSON('[\"self-hosted\",\"linux\",\"x64\",\"balance-docker\"]')"
RUNS_ON_DOCKER = "${{ vars.CI_DOCKER_LOCAL == 'on' && github.event_name != 'merge_group' && (" + DOCKER_KIT + ") || 'ubuntu-24.04' }}"
FAST_KIT = (
    UNTRUSTED + " && 'ubuntu-24.04' || (vars.CI_FAST_POOL == 'on' && "
    "fromJSON('[\"self-hosted\",\"linux\",\"x64\",\"balance-fast\"]') || "
    "fromJSON('[\"self-hosted\",\"linux\",\"x64\",\"balance\"]'))"
)
RUNS_ON_FAST = "${{ vars.CI_SELF_HOSTED == 'on' && github.event_name != 'merge_group' && (" + FAST_KIT + ") || 'ubuntu-24.04' }}"
# The jobs that take RUNS_ON_FAST, and only these: each finished in under three minutes at its
# slowest over 27-29 October 2026, so a timeout of six holds it.
FAST_JOBS = {
    "ci.yml": {"alembic-roundtrip", "restore-drill", "dependency-licences", "backend"},
    "codeql.yml": {"scope"},
    "dependency-audit.yml": {"scope"},
    "docs.yml": {"markdownlint", "link-check"},
    "help-wiki.yml": {"generate", "remember"},
}
# The jobs that take RUNS_ON_DOCKER, and only these.
DOCKER_JOBS = {
    "install-test.yml": {"fresh-install", "proxy-and-passkeys"},
    "build-ceiling.yml": {"cold-build-ceiling"},
    "zap-baseline.yml": {"scan"},
    "ci.yml": {"backend-postgres"},
}
# backend-pick's matrix: the scope's shards on every runner. A self-hosted slot caps `-n auto` at
# two workers, so one shard would hold the whole selection on two cores.
PICK_MATRIX = "${{ fromJSON(needs.scope.outputs.matrix || '[1, 2, 3, 4]') }}"

_SECRETS = re.compile(r"\bsecrets\b", re.I)
_WRITE = re.compile(r"^\s*write(-all)?\s*$", re.I)


def _load(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _on(workflow: dict) -> dict:
    on = workflow.get("on", workflow.get(True))
    if isinstance(on, str):
        return {on: None}
    if isinstance(on, list):
        return dict.fromkeys(on)
    return on or {}


def _self_hosted() -> list[tuple[str, str, dict, dict]]:
    found = []
    for path in WORKFLOWS:
        workflow = _load(path)
        for name, job in (workflow.get("jobs") or {}).items():
            if "self-hosted" in json.dumps(job.get("runs-on", "")):
                found.append((path.name, name, job, workflow))
    return found


def _writes(perms: object) -> bool:
    if isinstance(perms, dict):
        return any(_WRITE.match(str(v)) for v in perms.values())
    return perms is not None and _WRITE.match(str(perms)) is not None


SELF_HOSTED = _self_hosted()


def _every_job(check: Callable[[str, str, dict, dict], None]) -> None:
    # One test per check over every self-hosted job (one item per job was 160 items):
    # every job is checked and every failing one named, so one failure hides no other.
    failures = []
    for wf, name, job, workflow in SELF_HOSTED:
        try:
            check(wf, name, job, workflow)
        except AssertionError as exc:
            failures.append(f"{wf}:{name}: {exc}")
    assert not failures, "\n".join(failures)


def test_the_runner_carries_jobs_at_all() -> None:
    # Without this every test below would pass over an empty list: ci.yml's thirteen, docs, the
    # API fuzz and the pull request body.
    assert len(SELF_HOSTED) >= 18, [f"{wf}:{name}" for wf, name, _, _ in SELF_HOSTED]


# The required security checks stay on GitHub's runner (the owner and the security review, 14 October
# 2026): the slots run as one user and keep their home and tools between jobs, so a job in another
# slot could change what such a check runs and turn its verdict green. CodeQL's scan left this
# list on 15 October 2026 (the owner): it runs on the runner, and only the required `analyze`, which
# uploads with `security-events: write`, stays on GitHub's (test_codeql_uploads_from_github_s_runner_only).
SECURITY_CHECKS = {
    "ci.yml": {"secret-pattern-scan", "gitleaks", "semgrep"},
    "dependency-audit.yml": {"pip-npm-audit", "osv-scanner"},
}


def test_ci_keeps_on_github_s_runner_only_the_jobs_that_must_stay() -> None:
    # `scope` runs on a draft, which no job on the runner may (#2383); the preflight repo checks and
    # R2 on main read the wordlist secret; the rest are required security checks. The others run on
    # the runner, the small jobs too: what they cost hosted was mostly the minute GitHub rounds each
    # job up to. The suite of `frontend-tests` joined them on 15 October 2026, in sixteen shards (ci.yml, above the job); the `e2e` and `frontend` joins are pure result compares and stay hosted.
    jobs = _load(REPO / ".github" / "workflows" / "ci.yml")["jobs"]
    hosted = {name for name, job in jobs.items() if "self-hosted" not in json.dumps(job.get("runs-on", ""))}
    assert hosted == {"scope", "preflight-repo-checks", "r2-on-main", "e2e", "frontend"} | SECURITY_CHECKS["ci.yml"]


# The queue-only workflows' scope jobs run on GitHub's runner whatever the variables say (30 October
# 2026): a few seconds of the scope script with the read-only token, which on a shared slot waited minutes
# for one before the install test, the build ceiling or the ZAP baseline could start. The draft guard
# stays where the workflow runs on a pull request at all.
@pytest.mark.parametrize("wf", ["install-test.yml", "build-ceiling.yml", "zap-baseline.yml"])
def test_the_queue_only_scope_jobs_run_on_github_s_runner(wf: str) -> None:
    workflow = _load(REPO / ".github" / "workflows" / wf)
    job = workflow["jobs"]["scope"]
    assert job["runs-on"] == "ubuntu-24.04", wf
    if "pull_request" in _on(workflow):
        assert "github.event.pull_request.draft != true" in str(job["if"]), wf


@pytest.mark.parametrize("wf", sorted(SECURITY_CHECKS))
def test_the_required_security_checks_stay_on_github_s_runner(wf: str) -> None:
    jobs = _load(REPO / ".github" / "workflows" / wf)["jobs"]
    for name in SECURITY_CHECKS[wf]:
        assert jobs[name]["runs-on"] == "ubuntu-latest", f"{wf}:{name}"


def _a_self_hosted_job_installs_nothing_into_a_path_the_slots_share(
    wf: str, name: str, job: dict, workflow: dict
) -> None:
    # gitleaks goes to /usr/local/bin with sudo, by way of /tmp, on GitHub's runner: on ours the next
    # job in any slot would find it there. A tool goes under $RUNNER_TEMP, and sudo
    # is left to the apt fallbacks for a package the runner's provisioning already installs.
    # The Docker labs change their machine by design (containers, cgroups, /tmp inside them): their
    # runner is not the slots', and must be one a job cannot leave anything on for the next.
    if name in DOCKER_JOBS.get(wf, set()):
        return
    for step in job.get("steps", []):
        run = re.sub(r"(^|\s)#.*", r"\1", str(step.get("run", "")))  # the commands, not their comments
        assert not re.search(r"(?<![\w$}])/(tmp|usr/local)/", run), f"{wf}:{name}: {step.get('name')}"
        assert not re.search(r"\bsudo\s+(?!apt-get\b)", run), f"{wf}:{name}: {step.get('name')}"


def _a_self_hosted_job_takes_the_runner_through_the_one_expression(
    wf: str, name: str, job: dict, workflow: dict
) -> None:
    want = RUNS_ON_DOCKER if name in DOCKER_JOBS.get(wf, set()) else RUNS_ON
    if name in FAST_JOBS.get(wf, set()):
        want = RUNS_ON_FAST
    if (wf, name) == ("codeql.yml", "scan"):
        want = RUNS_ON_CODEQL_SCAN
    assert job["runs-on"] == want, f"{wf}:{name}"


def test_the_docker_labs_take_the_docker_expression() -> None:
    for wf, names in DOCKER_JOBS.items():
        jobs = _load(REPO / ".github" / "workflows" / wf)["jobs"]
        for name in names:
            assert jobs[name]["runs-on"] == RUNS_ON_DOCKER, f"{wf}:{name}"


def test_the_fast_jobs_take_the_fast_expression_and_a_short_timeout() -> None:
    for wf, names in FAST_JOBS.items():
        jobs = _load(REPO / ".github" / "workflows" / wf)["jobs"]
        for name in names:
            assert jobs[name]["runs-on"] == RUNS_ON_FAST, f"{wf}:{name}"
            assert jobs[name]["timeout-minutes"] <= 6, f"{wf}:{name}"


def test_codeql_uploads_from_github_s_runner_only() -> None:
    # The scan runs on the runner with the read-only token and hands its SARIF over as an artifact;
    # the one job that holds `security-events: write`, `analyze` (the required names), is on
    # GitHub's runner, checks out no code it runs, and runs nothing but the download, the upload
    # and one command that reads the scan's result from the environment.
    jobs = _load(REPO / ".github" / "workflows" / "codeql.yml")["jobs"]
    assert jobs["scan"]["runs-on"] == RUNS_ON_CODEQL_SCAN
    assert jobs["scan"]["permissions"] == {"contents": "read", "actions": "read"}
    analyze = jobs["analyze"]
    assert analyze["runs-on"] == "ubuntu-24.04"
    assert analyze["needs"] == ["scope", "scan"]
    assert analyze["permissions"] == {"contents": "read", "actions": "read", "security-events": "write"}
    runs = [step for step in analyze["steps"] if "run" in step]
    assert [(step["run"], step["env"]) for step in runs] == [
        ('test "$SCAN" = success', {"SCAN": "${{ needs.scan.result }}"})]
    used = sorted(str(step["uses"]).split("@")[0] for step in analyze["steps"] if "uses" in step)
    assert used == ["actions/checkout", "actions/download-artifact", "github/codeql-action/upload-sarif",
                    "step-security/harden-runner"]
    checkout = next(step for step in analyze["steps"] if str(step.get("uses", "")).startswith("actions/checkout"))
    assert checkout["with"] == {"persist-credentials": False}
    writers = [name for name, job in jobs.items() if _writes(job.get("permissions"))]
    assert writers == ["analyze"]


def _a_self_hosted_job_holds_no_secret_and_no_write_token(
    wf: str, name: str, job: dict, workflow: dict
) -> None:
    text = yaml.safe_dump(job, width=1 << 30)
    assert not _SECRETS.search(text), f"{wf}:{name} references a secret"
    top = yaml.safe_dump({k: v for k, v in workflow.items() if k != "jobs"}, width=1 << 30)
    assert not _SECRETS.search(top), f"{wf} references a secret outside its jobs"
    # A job's own block replaces the workflow's; without one the workflow's applies.
    perms = job["permissions"] if "permissions" in job else workflow.get("permissions")
    assert perms is not None, f"{wf}:{name} would get the repository's default token"
    assert not _writes(perms), f"{wf}:{name} holds a write permission: {perms}"
    assert "pull_request_target" not in _on(workflow), f"{wf} runs untrusted code with the base's token"
    assert "workflow_run" not in _on(workflow), f"{wf} runs in the base's context"


def _a_draft_marked_ready_runs_the_job_it_skipped(wf: str, name: str, job: dict, workflow: dict) -> None:
    # The draft guard skips the job on a draft, and a skipped required check counts as passed: without
    # `ready_for_review` a draft marked ready would never run it.
    pull_request = _on(workflow).get("pull_request")
    if "pull_request" in _on(workflow):
        assert "ready_for_review" in (pull_request or {}).get("types", []), wf


def _pytest_on_the_runner_keeps_its_temp_dirs_in_the_job_s_own(
    wf: str, name: str, job: dict, workflow: dict
) -> None:
    # The slots share /tmp and one user, and pytest prunes the oldest pytest-of-<user> dirs.
    for step in job.get("steps", []):
        # mutmut runs pytest, and the import readers' fuzz makes a corpus dir per target with mkdtemp.
        if re.search(r"\bpytest\b|\bmutmut run\b|tests/fuzz/", str(step.get("run", ""))):
            assert (step.get("env") or {}).get("TMPDIR") == "${{ runner.temp }}", f"{wf}:{name}: {step['name']}"


def test_help_wiki_publishes_from_github_s_runner_and_refuses_a_hidden_entry() -> None:
    # `generate` runs on a slot; `publish` holds `contents: write` and runs git over its artifact. A
    # `.git/config` in that artifact would run a command on `git add` with the write token, so the
    # publish step refuses any hidden or special entry before it copies the pages.
    jobs = _load(REPO / ".github" / "workflows" / "help-wiki.yml")["jobs"]
    assert "permissions" not in jobs["generate"]
    publish = jobs["publish"]
    assert publish["runs-on"] == "ubuntu-latest"
    assert publish["needs"] == "generate"
    assert publish["permissions"] == {"contents": "write"}
    used = sorted(str(step["uses"]).split("@")[0] for step in publish["steps"] if "uses" in step)
    assert used == ["actions/checkout", "actions/download-artifact", "step-security/harden-runner"]
    runs = [step["run"] for step in publish["steps"] if "run" in step]
    assert len(runs) == 1
    lines = [line.strip() for line in runs[0].splitlines()]
    guard = [
        """bad=$(find "$RUNNER_TEMP/wiki" -mindepth 1 \\( -name '.*' -o ! -type f ! -type d \\) -print -quit)""",
        'if [ -n "$bad" ]; then',
        'echo "[help-wiki] the artifact holds a hidden or special entry; refusing to publish" >&2',
        "exit 1",
        "fi",
    ]
    start = lines.index(guard[0])
    assert lines[start:start + len(guard)] == guard  # the exit sits inside the guard's own branch
    assert lines[0] == "set -euo pipefail"
    assert start < lines.index('cp -R "$RUNNER_TEMP/wiki/." wiki/') < lines.index("git add -A")
    writers = [name for name, job in jobs.items() if _writes(job.get("permissions"))]
    assert writers == ["publish"]

def test_a_self_hosted_job_installs_nothing_into_a_path_the_slots_share() -> None:
    _every_job(_a_self_hosted_job_installs_nothing_into_a_path_the_slots_share)


def test_a_self_hosted_job_takes_the_runner_through_the_one_expression() -> None:
    _every_job(_a_self_hosted_job_takes_the_runner_through_the_one_expression)


def test_a_self_hosted_job_holds_no_secret_and_no_write_token() -> None:
    _every_job(_a_self_hosted_job_holds_no_secret_and_no_write_token)


def test_a_draft_marked_ready_runs_the_job_it_skipped() -> None:
    _every_job(_a_draft_marked_ready_runs_the_job_it_skipped)


def test_pytest_on_the_runner_keeps_its_temp_dirs_in_the_job_s_own() -> None:
    _every_job(_pytest_on_the_runner_keeps_its_temp_dirs_in_the_job_s_own)


def _mutmut_on_the_runner_takes_the_slot_s_worker_cap(wf: str, name: str, job: dict, workflow: dict) -> None:
    # On a slot nproc is the whole VM, shared by the other slots: one mutmut child per core there
    # would take the cores of five other jobs. The slot's own cap, nproc on GitHub's runner.
    for step in job.get("steps", []):
        run = str(step.get("run", ""))
        if re.search(r"\bmutmut run\b", run):
            assert '--max-children "${PYTEST_XDIST_AUTO_NUM_WORKERS:-$(nproc)}"' in run, f"{wf}:{name}: {step['name']}"


def test_mutmut_on_the_runner_takes_the_slot_s_worker_cap() -> None:
    _every_job(_mutmut_on_the_runner_takes_the_slot_s_worker_cap)


# Every mutation job runs on the runner, the money run too (#2377, the owner, 13 October 2026):
# there its minutes cost nothing, and with CI_SELF_HOSTED unset or off the one expression sends it
# to GitHub's runner, the fallback.
MUTATION_WORKFLOWS = ("mutmut.yml", "mutmut-envelopes.yml", "mutmut-history-rollover.yml")


@pytest.mark.parametrize("wf", MUTATION_WORKFLOWS)
def test_every_mutation_job_takes_the_runner_through_the_one_expression(wf: str) -> None:
    jobs = _load(REPO / ".github" / "workflows" / wf)["jobs"]
    hosted = sorted(name for name, job in jobs.items() if job.get("runs-on") != RUNS_ON)
    assert jobs, wf
    assert not hosted, f"{wf}: {hosted}"


def test_backend_pick_runs_the_scope_s_shards_on_every_runner() -> None:
    job = _load(REPO / ".github" / "workflows" / "ci.yml")["jobs"]["backend-pick"]
    assert job["strategy"]["matrix"]["shard"] == PICK_MATRIX


# -- the expression, evaluated ------------------------------------------------------------------


class _Ctx(dict):
    def __getattr__(self, key: str) -> object:
        value = self.get(key, "")
        return _Ctx(value) if isinstance(value, dict) else value


# `&&` and `||` as Python's `and` and `or`: the same here, since every operand is a string or a
# non-empty array. Unlike Actions, `==` is case-sensitive here, so `ON` would reach the runner on
# GitHub but not here; the cases below use only lower case.
def _evaluate(expression: str, *, var: str = "", event: str = "pull_request", actor: str = "owner",
              head_ref: str = "feature", ref_name: str = "1/merge", fork: bool = False,
              codeql_var: str | None = None, fast_var: str = "") -> object:
    inner = expression.removeprefix("${{ ").removesuffix(" }}")
    py = inner.replace("&&", " and ").replace("||", " or ")
    repo = "meetbalance-app/balance"
    github = _Ctx(event_name=event, actor=actor, head_ref=head_ref, ref_name=ref_name, repository=repo,
                  event={"pull_request": {"head": {"repo": {"full_name": "someone/balance" if fork else repo}}}})
    scope = _Ctx(outputs={"matrix": "[1, 2]"})
    names = {"github": github, "vars": _Ctx(CI_SELF_HOSTED=var, CI_DOCKER_LOCAL=var, CI_FAST_POOL=fast_var,
                                                 CI_CODEQL_LOCAL=var if codeql_var is None else codeql_var), "needs": _Ctx(scope=scope),
             "startsWith": lambda s, p: str(s).startswith(p), "fromJSON": json.loads}
    return eval(py, {"__builtins__": {}}, names)  # noqa: S307 - the workflow's own expression, no input


RUNNER = ["self-hosted", "linux", "x64", "balance"]
CASES = [
    ("own pull request", {"var": "on"}, RUNNER),
    ("push to main", {"var": "on", "event": "push", "head_ref": "", "ref_name": "main"}, RUNNER),
    ("the night", {"var": "on", "event": "schedule", "head_ref": "", "ref_name": "main"}, RUNNER),
    ("variable unset", {}, "ubuntu-24.04"),
    ("variable unset on a push", {"event": "push", "head_ref": "", "ref_name": "main"}, "ubuntu-24.04"),
    ("variable off", {"var": "off"}, "ubuntu-24.04"),
    ("variable off on a push", {"var": "off", "event": "push", "head_ref": "", "ref_name": "main"}, "ubuntu-24.04"),
    ("variable misspelt", {"var": "onn"}, "ubuntu-24.04"),
    ("variable set to anything else", {"var": "true"}, "ubuntu-24.04"),
    ("merge queue", {"var": "on", "event": "merge_group", "head_ref": "",
                     "ref_name": "gh-readonly-queue/main/pr-1-abc"}, "ubuntu-24.04"),
    ("merge queue, variable unset", {"event": "merge_group", "head_ref": "",
                                     "ref_name": "gh-readonly-queue/main/pr-1-abc"}, "ubuntu-24.04"),
    ("dependabot's pull request", {"var": "on", "actor": "dependabot[bot]", "head_ref": "dependabot/npm/x"},
     "ubuntu-24.04"),
    ("a person re-running dependabot's", {"var": "on", "head_ref": "dependabot/npm/x"}, "ubuntu-24.04"),
    ("a push to a dependabot branch", {"var": "on", "event": "push", "head_ref": "",
                                       "ref_name": "dependabot/npm/x"}, "ubuntu-24.04"),
    ("a fork's pull request", {"var": "on", "fork": True}, "ubuntu-24.04"),
]


@pytest.mark.parametrize(("case", "context", "expected"), CASES, ids=[c[0] for c in CASES])
def test_the_expression_sends_each_event_where_it_should(case: str, context: dict, expected: object) -> None:
    assert _evaluate(RUNS_ON, **context) == expected, case
    # The Docker labs' expression answers the same, with its own label for the runner.
    docker = ["self-hosted", "linux", "x64", "balance-docker"] if expected == RUNNER else expected
    assert _evaluate(RUNS_ON_DOCKER, **context) == docker, case
    # backend-pick's matrix is the scope's shards, whichever runner the job lands on.
    assert _evaluate(PICK_MATRIX, **context) == [1, 2], case
    # CodeQL's scan answers the same, but in the merge queue it is always on GitHub's runner.
    in_queue = context.get("event") == "merge_group"
    assert _evaluate(RUNS_ON_CODEQL_SCAN, **context) == ("ubuntu-24.04" if in_queue else expected), case
    # Without its own opt-in the scan stays on GitHub's runner, whatever CI_SELF_HOSTED says.
    assert _evaluate(RUNS_ON_CODEQL_SCAN, codeql_var="", **context) == "ubuntu-24.04", case
    # The fast jobs answer the same with the pool off, and ask for the pool's label with it on.
    assert _evaluate(RUNS_ON_FAST, **context) == expected, case
    assert _evaluate(RUNS_ON_FAST, fast_var="off", **context) == expected, case
    fast = ["self-hosted", "linux", "x64", "balance-fast"] if expected == RUNNER else expected
    assert _evaluate(RUNS_ON_FAST, fast_var="on", **context) == fast, case


# THE EVENTS (the module's docstring): the triggers that start a workflow from this repository's own
# branches alone, and the labels of GitHub's own runners. Anything else counts as the runner.
OWN_EVENTS = frozenset({"schedule", "workflow_dispatch", "workflow_call"})
HOSTED = frozenset({"ubuntu-24.04", "ubuntu-latest", "ubuntu-22.04", "ubuntu-24.04-arm", "ubuntu-22.04-arm"})
PINNED = frozenset({RUNS_ON, RUNS_ON_FAST, RUNS_ON_DOCKER, RUNS_ON_CODEQL_SCAN})
GUARDED = sorted(p for p in (REPO / ".github" / "workflows").iterdir() if p.suffix in (".yml", ".yaml"))


def _own_push(on: dict) -> bool:
    """A push trigger only main or a tag can fire, never the merge queue's `gh-readonly-queue/` branches."""
    push = on.get("push")
    if not isinstance(push, dict) or "branches-ignore" in push:
        return False
    if "branches" in push:
        return isinstance(push["branches"], list) and set(push["branches"]) <= {"main"}
    return "tags" in push  # a tag filter alone: no branch's push fires it


def _lands(runs_on: object, event: str, fork: bool) -> object:
    """Where a job lands under `event` with every opt-in on: its label, or why it cannot be read."""
    if not (isinstance(runs_on, str) and runs_on.strip().startswith("${{")):
        return runs_on
    if runs_on.strip() not in PINNED:
        return "an expression this test does not know (take RUNS_ON, RUNS_ON_FAST or RUNS_ON_DOCKER)"
    queue = event in ("merge_group", "push")
    try:
        return _evaluate(runs_on.strip(), var="on", fast_var="on", event=event, actor="someone", fork=fork,
                         head_ref="" if queue else "patch-1",
                         ref_name="gh-readonly-queue/main/pr-1-abc" if queue else "1/merge")
    except Exception as exc:  # noqa: BLE001 - an expression this cannot evaluate counts as the runner
        return f"an expression this test cannot evaluate ({type(exc).__name__})"


def _reaches_the_runner(name: str, workflow: dict) -> list[str]:
    """Each job of `workflow` that an event outside OWN_EVENTS can send to anything but GitHub's runner."""
    on = _on(workflow)
    events = sorted(set(on) - OWN_EVENTS - ({"push"} if _own_push(on) else set()))
    found: list[str] = []
    for job_name, job in (workflow.get("jobs") or {}).items() if events else ():
        if "uses" in job:
            found.append(f"{name}:{job_name}: a called workflow runs its jobs under {', '.join(events)}; "
                         "hold its jobs to this test before calling it here")
            continue
        for event in events:
            # A pull request of this repository's own branches may use the runner; a fork's may not, and
            # no other such event may, from whichever repository its change came.
            for fork in (True,) if event == "pull_request" else (True, False):
                lands = _lands(job.get("runs-on"), event, fork)
                if not (isinstance(lands, str) and lands in HOSTED):
                    who = "a fork's pull request" if event == "pull_request" else f"{event} (fork={fork})"
                    found.append(f"{name}:{job_name}: {who} lands on {lands!r}")
    return found


def test_only_own_branches_reach_the_runner() -> None:
    found = [f for path in GUARDED for f in _reaches_the_runner(path.name, _load(path))]
    assert not found, "\n".join(found)


_BEFORE = RUNS_ON.replace("github.event_name != 'merge_group' && ", "")  # the expression before 13 Nov 2026


GUARD_CASES = [
    ("the merge queue without the exclusion", {"merge_group": None}, _BEFORE, True),
    ("the merge queue with it", {"merge_group": None}, RUNS_ON, False),
    ("the docker expression in the queue", {"merge_group": None}, RUNS_ON_DOCKER, False),
    ("the fast expression in the queue", {"merge_group": None}, RUNS_ON_FAST, False),
    ("an expression of its own", {"pull_request": None}, "${{ vars.X == 'on' && 'balance' || 'ubuntu-24.04' }}", True),
    ("a push of any branch", {"push": None}, RUNS_ON, True),
    ("a push of the queue's branches", {"push": {"branches": ["main", "gh-readonly-queue/**"]}}, RUNS_ON, True),
    ("a push of the branches it does not ignore", {"push": {"branches-ignore": ["x"]}}, RUNS_ON, True),
    ("a push of a path on any branch", {"push": {"paths": ["x/**"]}}, RUNS_ON, True),
    ("a push of a tag", {"push": {"tags": ["v*"]}}, _BEFORE, False),
    ("a fork's pull request", {"pull_request": None}, RUNS_ON_FAST, False),
    ("pull_request_target", {"pull_request_target": None}, RUNS_ON, True),
    ("a comment", {"issue_comment": None}, RUNS_ON, True),
    ("a literal runner on a pull request", {"pull_request": None}, ["self-hosted", "balance"], True),
    ("a bare runner label", {"merge_group": None}, "balance", True),
    ("a runner group", {"pull_request": None}, {"group": "balance-ci"}, True),
    ("a matrix of runners", {"pull_request": None}, "${{ matrix.runner }}", True),
    ("a push to main and the night may use the runner", {"push": {"branches": ["main"]}, "schedule": None},
     _BEFORE, False),
    ("GitHub's runner on a pull request", {"pull_request": None, "merge_group": None}, "ubuntu-24.04", False),
]


@pytest.mark.parametrize(("case", "on", "runs_on", "caught"), GUARD_CASES, ids=[c[0] for c in GUARD_CASES])
def test_the_event_guard_catches_what_it_should(case: str, on: dict, runs_on: object, caught: bool) -> None:
    workflow = {"on": on, "jobs": {"j": {"runs-on": runs_on}}}
    assert bool(_reaches_the_runner("x.yml", workflow)) is caught, case


def test_the_event_guard_evaluates_an_expression_it_knows(monkeypatch: pytest.MonkeyPatch) -> None:
    # Known is not enough: a known expression that sends the queue to the runner is caught by its value.
    monkeypatch.setitem(globals(), "PINNED", PINNED | {_BEFORE})
    found = _reaches_the_runner("x.yml", {"on": {"merge_group": None}, "jobs": {"j": {"runs-on": _BEFORE}}})
    assert found == [f"x.yml:j: merge_group (fork={fork}) lands on {RUNNER!r}" for fork in (True, False)]


def test_the_event_guard_refuses_a_called_workflow_on_a_pull_request() -> None:
    workflow = {"on": {"pull_request": None}, "jobs": {"j": {"uses": "./.github/workflows/x.yml"}}}
    assert _reaches_the_runner("x.yml", workflow) == [
        "x.yml:j: a called workflow runs its jobs under pull_request; hold its jobs to this test before calling it here"]
