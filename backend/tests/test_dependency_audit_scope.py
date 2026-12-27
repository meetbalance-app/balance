"""A ready pull request runs the dependency audits when its change can reach them, and only then.

The two audits are required checks on GitHub's runner and cost about two billed minutes a run. A
pull request that changes no manifest, lockfile, requirement file, audit config or audit file
cannot change what they report, so `dependency-audit.yml`'s `scope` job lets them skip whole there
(a required job skipped whole reports success), and a draft skips them until it is marked ready.
The merge queue, the night and a dispatch still run them (the owner, 15 and 16 October 2026: the
queue's run does the work), and so does every doubt on a ready pull request: a scope job that failed
or was skipped, a diff that cannot be read or is empty, a grep that cannot answer.

The scope step's own text runs here, in a throw-away repository, under the shell GitHub runs a step
in, once for each trigger.
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
WORKFLOW = REPO / ".github" / "workflows" / "dependency-audit.yml"
AUDITS = ("pip-npm-audit", "osv-scanner")
FAIL_CLOSED = ("${{ github.event.pull_request.draft != true && !cancelled() && "
               "(needs.scope.result != 'success' || needs.scope.outputs.audit == 'true') }}")
# The shell GitHub runs a `run:` step in on Linux (`shell: bash`, the default).
STEP_SHELL = ["bash", "--noprofile", "--norc", "-eo", "pipefail"]


def _workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _on() -> dict:
    workflow = _workflow()
    return workflow.get("on", workflow.get(True))


def _scope_step() -> str:
    [step] = [s for s in _workflow()["jobs"]["scope"]["steps"] if s.get("id") == "scope"]
    return str(step["run"])


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
         "-c", "commit.gpgsign=false", *args],
        check=True, capture_output=True)


def _run(tmp_path: Path, changed: list[str], *, parent: bool = True, path_prefix: str = "",
         output: Path | None = None) -> tuple[int, str]:
    """The scope step's exit code and `audit` output for a change that writes `changed`."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    if parent:
        (repo / "base.txt").write_text("base\n", encoding="utf-8")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "base")
    for name in changed:
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("changed\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "change")
    out = output or tmp_path / "output"
    if output is None:
        out.write_text("", encoding="utf-8")
    runner_temp = tmp_path / "temp"
    runner_temp.mkdir()
    script = tmp_path / "step.sh"
    script.write_text(_scope_step(), encoding="utf-8")
    env = {**os.environ, "GITHUB_OUTPUT": str(out), "RUNNER_TEMP": str(runner_temp)}
    if path_prefix:
        env["PATH"] = path_prefix + os.pathsep + env["PATH"]
    done = subprocess.run([*STEP_SHELL, str(script)], cwd=repo, env=env, capture_output=True)
    answers = ([x.removeprefix("audit=") for x in out.read_text(encoding="utf-8").splitlines()
                if x.startswith("audit=")] if out.is_file() else [])
    return done.returncode, ",".join(answers)


def _answer(tmp_path: Path, changed: list[str], **kwargs: object) -> str:
    code, answer = _run(tmp_path, changed, **kwargs)
    assert code == 0, "the scope step failed"
    return answer


# Every path that can change what the audits report runs them.
TRIGGERS = [
    "backend/pyproject.toml",
    "backend/uv.lock",
    "frontend/package.json",
    "frontend/package-lock.json",
    "landing/package.json",
    "landing/package-lock.json",
    "package.json",
    "frontend/npm-shrinkwrap.json",
    "npm-shrinkwrap.json",
    "backend/.python-version",
    ".python-version",
    "backend/uv.toml",
    "uv.toml",
    "frontend/.npmrc",
    "landing/.npmrc",
    "backend/requirements-dev.txt",
    ".github/requirements/uv.txt",
    ".osv-scanner.toml",
    ".github/workflows/dependency-audit.yml",
    "scripts/audit_dependencies.sh",
    "scripts/check_renderer_chromium.py",
    "scripts/check_scalar_advisories.py",
    "backend/scripts/install_scalar_assets.sh",
    "café dir/package-lock.json",
]


@pytest.mark.parametrize("path", TRIGGERS)
def test_a_change_the_audits_can_see_runs_them(tmp_path: Path, path: str) -> None:
    assert _answer(tmp_path, ["docs/notes.md", path]) == "true"


@pytest.mark.parametrize("path", [
    "docs/notes.md",
    "backend/app/main.py",
    "frontend/src/app/page.tsx",
    "frontend/package.json.bak",
    "xpackage.json",
    ".github/workflows/ci.yml",
    "scripts/release_preflight.sh",
])
def test_a_change_the_audits_cannot_see_skips_them(tmp_path: Path, path: str) -> None:
    assert _answer(tmp_path, [path]) == "false"


def test_a_diff_that_cannot_be_read_runs_them(tmp_path: Path) -> None:
    # No first parent: HEAD^1 is unknown.
    assert _answer(tmp_path, ["docs/notes.md"], parent=False) == "true"


def test_an_empty_diff_runs_them(tmp_path: Path) -> None:
    assert _answer(tmp_path, []) == "true"


@pytest.mark.parametrize("code", [2, 127])
def test_a_grep_that_cannot_answer_runs_them(tmp_path: Path, code: int) -> None:
    # Only grep's 1 means "no match": a grep that errs, or a stand-in that a job in another slot put
    # first on the PATH, must not turn the answer into a skip.
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    grep = stubs / "grep"
    grep.write_text(f"#!/bin/sh\nexit {code}\n", encoding="utf-8")
    grep.chmod(0o755)
    assert _answer(tmp_path, ["docs/notes.md"], path_prefix=str(stubs)) == "true"


def test_an_output_that_cannot_be_written_fails_the_step(tmp_path: Path) -> None:
    # A directory where the output file should be: the write fails, and so does the step, which the
    # audits read as a scope that did not succeed (they run).
    output = tmp_path / "not-a-file"
    output.mkdir()
    code, answer = _run(tmp_path, ["backend/uv.lock"], output=output)
    assert code != 0 and answer == ""


def _inputs_of(run: str) -> set[str]:
    """The files a step's text names: the scripts it runs and the files it hands a flag."""
    found = set(re.findall(r"(?<![\w./-])((?:backend/)?scripts/[\w./-]+\.(?:sh|py))\b", run))
    found.update(re.findall(r"--(?:config|lockfile)=([\w./-]+)", run))
    found.update(re.findall(r"(?:^|\s)(?:-r|--requirement)\s+([\w./-]+)", run))
    return found


def _audit_inputs() -> list[str]:
    """The files the audit steps name, so that a step that starts reading one cannot drift."""
    jobs = _workflow()["jobs"]
    return sorted({f for key in AUDITS for step in jobs[key]["steps"]
                   for f in _inputs_of(str(step.get("run", "")))})


def test_the_reading_finds_the_audits_inputs() -> None:
    inputs = _audit_inputs()
    for expected in ("scripts/audit_dependencies.sh", ".osv-scanner.toml", "backend/uv.lock",
                     "frontend/package-lock.json", ".github/requirements/uv.txt"):
        assert expected in inputs, inputs


def test_the_reading_sees_a_new_config_file() -> None:
    # A file a later audit step hands `--config=` is read as an input, and then must be a trigger.
    run = ("osv-scanner scan source --config=.osv-extra.toml --lockfile=backend/uv.lock\n"
           "pip install -r .github/requirements/extra.txt && bash scripts/audit_more.sh")
    assert _inputs_of(run) == {".osv-extra.toml", "backend/uv.lock",
                               ".github/requirements/extra.txt", "scripts/audit_more.sh"}


@pytest.mark.parametrize("path", _audit_inputs())
def test_every_file_the_audits_run_or_read_is_a_trigger(tmp_path: Path, path: str) -> None:
    assert _answer(tmp_path, [path]) == "true"


def test_the_audits_skip_on_a_draft_or_a_successful_scope_and_never_by_event() -> None:
    jobs = _workflow()["jobs"]
    for key in AUDITS:
        assert jobs[key]["needs"] == ["scope"], key
        assert jobs[key]["if"] == FAIL_CLOSED, key
    # The scope job answers a ready pull request only: in the queue, on the night and on a dispatch
    # it is skipped, and the audits run.
    scope = jobs["scope"]
    assert scope["if"] == ("${{ github.event.pull_request.draft != true && "
                           "github.event_name == 'pull_request' }}")
    # The first parent is what the change is read against; without it the step runs the audits on
    # every pull request and the saving disappears unseen.
    [checkout] = [s for s in scope["steps"] if str(s.get("uses", "")).startswith("actions/checkout@")]
    assert checkout["with"]["fetch-depth"] == 2
    # Weekly and by hand since 6 November 2026 (the owner): `fast check` alone gates a change.
    on = _on()
    assert set(on) == {"schedule", "workflow_dispatch"}
