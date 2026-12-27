"""CI health judges main by main's runs, never by a pull request's (#2304).

On 12 October 2026 `scripts/check_ci_health.py` reported `pr-body.yml: latest run on main =
failure` for run 38246030198, a `pull_request` run of the feature branch
`ci/mutmut-envelopes-sandbox-files`. pr-body.yml is read without a branch filter, so its newest run
of any trigger was taken as main's, and the pre-push gate refused every push until it was skipped.
pr-body.yml is gone since 8 November 2026 (fast.yml runs its checks); fast.yml has the same shape.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
CHECK_SCRIPT = REPO_ROOT / "scripts" / "check_ci_health.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_ci_health", CHECK_SCRIPT)
    assert spec and spec.loader, f"cannot load {CHECK_SCRIPT}"
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_ci_health"] = module
    spec.loader.exec_module(module)
    return module


def _github(*runs: dict[str, Any]) -> Any:
    """A `gh` that answers `run list` over `runs` as GitHub filters them, newest first."""

    def gh(args: list[str], timeout: int = 0) -> tuple[int, str, str]:
        if args[:2] != ["run", "list"]:
            return 1, "", f"unexpected gh call: {args}"
        opts = dict(zip(args[2::2], args[3::2], strict=True))
        found = [
            run
            for run in runs
            if run["workflow"] == opts["--workflow"]
            and opts.get("--branch", run["headBranch"]) == run["headBranch"]
            and opts.get("--event", run["event"]) == run["event"]
            and opts.get("--status", run["status"]) == run["status"]
        ]
        found.sort(key=lambda run: run["databaseId"], reverse=True)
        return 0, json.dumps(found[: int(opts["--limit"])]), ""

    return gh


def _a_run(workflow: str, run_id: int, event: str, branch: str, conclusion: str) -> dict[str, Any]:
    return {
        "workflow": workflow,
        "databaseId": run_id,
        "event": event,
        "headBranch": branch,
        "status": "completed",
        "conclusion": conclusion,
        "createdAt": "2026-10-12T08:00:00Z",
        "startedAt": "2026-10-12T08:00:00Z",
        "updatedAt": "2026-10-12T08:05:00Z",
        "url": f"https://example/run/{run_id}",
        "headSha": "c" * 40,
    }


def _sweep(monkeypatch: Any, workflow: str, *runs: dict[str, Any]) -> ModuleType:
    module = _load()
    monkeypatch.setattr(module, "_SERVER", True)
    monkeypatch.setattr(module, "_gh", _github(*runs))
    monkeypatch.setattr(module, "_age_days", lambda run: 0.5)
    module.fails.clear()
    module.warns.clear()
    module.notes.clear()
    module._check_workflow(workflow, module.POLICY[workflow])
    return module


def test_a_failing_pull_request_run_of_the_fast_check_is_not_mains(monkeypatch: Any) -> None:
    """The run of 12 October, on fast.yml: it runs only on pull requests and in the merge queue, so
    it has no run of main's to judge, and a red pull request run says nothing about main."""
    module = _sweep(
        monkeypatch,
        "fast.yml",
        _a_run("fast.yml", 38246030197, "merge_group", "gh-readonly-queue/main/pr-1", "success"),
        _a_run(
            "fast.yml",
            38246030198,
            "pull_request",
            "ci/mutmut-envelopes-sandbox-files",
            "failure",
        ),
    )
    assert module.fails == [] and module.warns == [], (module.fails, module.warns)


def test_a_failing_pull_request_run_newer_than_a_green_main_run_stays_green(
    monkeypatch: Any,
) -> None:
    """release.yml is read without a branch filter too (its runs carry tag refs): its green tag push
    is the verdict, not a newer red run of a pull request."""
    module = _sweep(
        monkeypatch,
        "release.yml",
        _a_run("release.yml", 100, "push", "v0.3.0", "success"),
        _a_run("release.yml", 101, "pull_request", "feature/x", "failure"),
    )
    assert module.fails == [] and module.warns == [] and module.notes == [], (
        module.fails,
        module.warns,
        module.notes,
    )


def test_a_failing_fork_pull_request_from_its_main_is_not_mains(monkeypatch: Any) -> None:
    """A fork's pull request from ITS `main` carries headBranch `main`, so the branch filter alone
    lets it through; only the trigger tells it apart from a push to this main."""
    module = _sweep(
        monkeypatch,
        "docs.yml",
        _a_run("docs.yml", 200, "push", "main", "success"),
        _a_run("docs.yml", 201, "pull_request", "main", "failure"),
        _a_run("docs.yml", 199, "schedule", "main", "success"),
    )
    assert module.fails == [] and module.warns == [], (module.fails, module.warns)


def test_a_failing_push_to_main_is_still_red(monkeypatch: Any) -> None:
    module = _sweep(
        monkeypatch,
        "release.yml",
        _a_run("release.yml", 100, "pull_request", "feature/x", "success"),
        _a_run("release.yml", 101, "push", "v0.3.1", "failure"),
    )
    assert any("release.yml" in line and "failure" in line for line in module.fails), module.fails
