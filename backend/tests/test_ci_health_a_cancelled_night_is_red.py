"""A scheduled run that was cancelled measured nothing, and the CI-health sweep counts it red (#1929).

GitHub ends a job that passes its `timeout-minutes` as `cancelled`. The nightly money mutation run
did that on 1, 2 and 3 October 2026, at its 90-minute limit, and `scripts/check_ci_health.py` read
a cancelled conclusion as a warning: a night that checked no mutant at all looked like a night
that was merely odd. A cancelled push or pull-request run is still a warning, because there a newer
push cancelling the older one (`cancel-in-progress`) is the workflow working. So is a scheduled run
a newer scheduled run of its workflow replaced: one created while it ran. A run of another trigger
replaces nothing, since every group is keyed by its trigger too (#2157): docs.yml's Monday sweep
shared its group with every push to main, and the envelopes' week with a dispatch, until then.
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


def _run(conclusion: str, event: str, run_id: int = 37108885452) -> dict[str, Any]:
    return {
        "databaseId": run_id,
        "conclusion": conclusion,
        "event": event,
        "url": f"https://example/run/{run_id}",
        "headSha": "a" * 40,
        "startedAt": "2026-10-03T08:11:50Z",
    }


def _verdict(module: ModuleType, run: dict[str, Any], workflow: str = "mutmut.yml") -> str:
    module.fails.clear()
    module.warns.clear()
    module.notes.clear()
    module._classify(workflow, run, module.POLICY[workflow])
    return "fail" if module.fails else "warn" if module.warns else "note" if module.notes else "silent"


def test_a_cancelled_scheduled_run_is_red_on_the_server() -> None:
    module = _load()
    module._SERVER = True
    assert _verdict(module, _run("cancelled", "schedule")) == "fail"
    assert "cancelled" in module.fails[0]


def test_a_cancelled_scheduled_run_is_red_locally_like_a_failed_one() -> None:
    """Locally the same hatch as for a failure: red unless the run's commit is one this push builds on."""
    module = _load()
    module._SERVER = False
    module._is_ancestor = lambda sha: False
    assert _verdict(module, _run("cancelled", "schedule")) == "fail"
    module._is_ancestor = lambda sha: True
    assert _verdict(module, _run("cancelled", "schedule")) == "warn"
    assert _verdict(module, _run("failure", "schedule")) == "warn"


def test_a_cancelled_push_or_pull_request_run_stays_a_warning() -> None:
    module = _load()
    module._SERVER = True
    for event in ("push", "pull_request"):
        assert _verdict(module, _run("cancelled", event), workflow="ci.yml") == "warn", event


def test_the_sweep_reports_a_night_cut_off_at_its_limit(monkeypatch: Any) -> None:
    """Through `_check_workflow`, the way the daily sweep reads mutmut.yml: the newest run and the
    newest scheduled run are both the night the limit cancelled, and no manual run followed."""
    module = _load()
    monkeypatch.setattr(module, "_SERVER", True)
    night = _run("cancelled", "schedule")

    def latest(wf: str, *, no_branch: bool, event: str | None) -> tuple[dict[str, Any] | None, str | None]:
        return (None, None) if event == "workflow_dispatch" else (night, None)

    # The jobs are read per run (#1946), from a `gh` that never leaves the box.
    def gh(args: list[str], timeout: int = 0) -> tuple[int, str, str]:
        if args[:2] == ["run", "list"]:
            return 0, json.dumps([night]), ""
        if args[:3] == ["run", "view", str(night["databaseId"])]:
            jobs = [{"name": "Mutation run on the money modules", "conclusion": "cancelled"},
                    {"name": "The backend suite with the clock a year ahead", "conclusion": "success"}]
            return 0, json.dumps({"jobs": jobs}), ""
        return 1, "", f"unexpected gh call: {args}"

    monkeypatch.setattr(module, "_latest_completed", latest)
    monkeypatch.setattr(module, "_gh", gh)
    monkeypatch.setattr(module, "_age_days", lambda run: 0.5)
    module.fails.clear()
    module.warns.clear()
    module.notes.clear()
    module._check_workflow("mutmut.yml", module.POLICY["mutmut.yml"])
    assert module.fails, (module.warns, module.notes)
    assert all("mutmut.yml" in line and "cancelled" in line for line in module.fails), module.fails


def _github(*runs: dict[str, Any]) -> Any:
    """A `gh` that answers `run list` over `runs` as GitHub filters them, newest first: by workflow,
    branch, event, status and a `--created start..end` window. Any other call fails, so a test sees
    a question it did not expect."""

    def gh(args: list[str], timeout: int = 0) -> tuple[int, str, str]:
        if args[:2] != ["run", "list"]:
            return 1, "", f"unexpected gh call: {args}"
        opts = dict(zip(args[2::2], args[3::2], strict=True))
        found = [
            run for run in runs
            if run["workflow"] == opts["--workflow"]
            and opts.get("--branch", run["headBranch"]) == run["headBranch"]
            and opts.get("--event", run["event"]) == run["event"]
            and opts.get("--status", run["status"]) == run["status"]
        ]
        if "--created" in opts:
            start, end = opts["--created"].split("..")
            found = [run for run in found if start <= run["createdAt"] <= end]
        found.sort(key=lambda run: run["databaseId"], reverse=True)
        return 0, json.dumps(found[: int(opts["--limit"])]), ""

    return gh


def _a_run(workflow: str, run_id: int, event: str, created: str, ended: str | None,
           conclusion: str | None) -> dict[str, Any]:
    return {
        "workflow": workflow, "databaseId": run_id, "event": event, "headBranch": "main",
        "status": "completed" if ended else "in_progress", "conclusion": conclusion,
        "createdAt": created, "startedAt": created, "updatedAt": ended or created,
        "url": f"https://example/run/{run_id}", "headSha": "b" * 40,
    }


def _sweep(monkeypatch: Any, workflow: str, *runs: dict[str, Any]) -> Any:
    module = _load()
    monkeypatch.setattr(module, "_SERVER", True)
    monkeypatch.setattr(module, "_gh", _github(*runs))
    monkeypatch.setattr(module, "_age_days", lambda run: 0.5)
    module.fails.clear()
    module.warns.clear()
    module.notes.clear()
    module._check_workflow(workflow, module.POLICY[workflow])
    return module


def test_a_link_sweep_cancelled_beside_a_push_to_main_is_red(monkeypatch: Any) -> None:
    """docs.yml's group is keyed by its trigger (#2157): a merge to main during the Monday sweep no
    longer cancels it, so a sweep that ended cancelled was cut off, and the push replaced nothing."""
    module = _sweep(
        monkeypatch, "docs.yml",
        _a_run("docs.yml", 101, "schedule", "2026-10-05T06:41:00Z", "2026-10-05T06:43:10Z", "cancelled"),
        _a_run("docs.yml", 102, "push", "2026-10-05T06:43:08Z", "2026-10-05T06:47:30Z", "success"),
    )
    assert any("docs.yml" in line and "cancelled" in line for line in module.fails), module.warns


def test_a_week_cancelled_beside_a_dispatch_is_red(monkeypatch: Any) -> None:
    """mutmut-envelopes.yml dispatched while its week still ran: the dispatch has a group of its own
    since #2111 and is still running when the sweep reads, so the week is the newest completed run of
    either kind, and it was not replaced."""
    wf = "mutmut-envelopes.yml"
    module = _sweep(
        monkeypatch, wf,
        _a_run(wf, 201, "schedule", "2026-10-04T01:40:00Z", "2026-10-04T03:20:05Z", "cancelled"),
        _a_run(wf, 202, "workflow_dispatch", "2026-10-04T03:20:01Z", None, None),
    )
    assert any(wf in line and "cancelled" in line for line in module.fails), module.warns


def test_a_night_a_newer_night_replaced_is_not_red(monkeypatch: Any) -> None:
    """Two nights of one group: GitHub created the next scheduled run while the late one still ran,
    and `cancel-in-progress` cancelled the older. That night was replaced, not cut off."""
    module = _sweep(
        monkeypatch, "docs.yml",
        _a_run("docs.yml", 501, "schedule", "2026-10-05T06:41:00Z", "2026-10-05T06:43:10Z", "cancelled"),
        _a_run("docs.yml", 502, "schedule", "2026-10-05T06:43:08Z", None, None),
    )
    assert module.fails == [], module.fails
    assert any("docs.yml" in line and "cancelled" in line for line in module.warns), module.warns


def test_a_night_cut_off_at_its_limit_stays_red_while_the_next_one_runs(monkeypatch: Any) -> None:
    """A newer run alone is no replacement: the next night, running when the sweep reads, was
    created long after the cut-off one ended."""
    module = _sweep(
        monkeypatch, "mutmut.yml",
        _a_run("mutmut.yml", 301, "schedule", "2026-10-03T08:11:50Z", "2026-10-03T09:42:23Z", "cancelled"),
        _a_run("mutmut.yml", 302, "schedule", "2026-10-04T02:31:00Z", None, None),
    )
    assert module.fails and all("mutmut.yml" in line and "cancelled" in line for line in module.fails)


def test_a_night_whose_neighbours_cannot_be_read_stays_red(monkeypatch: Any) -> None:
    night = _a_run("mutmut.yml", 401, "schedule", "2026-10-03T08:11:50Z", "2026-10-03T09:42:23Z", "cancelled")
    answer = _github(night)

    def gh(args: list[str], timeout: int = 0) -> tuple[int, str, str]:
        return (1, "", "HTTP 502") if "--created" in args else answer(args, timeout)

    module = _load()
    monkeypatch.setattr(module, "_SERVER", True)
    monkeypatch.setattr(module, "_gh", gh)
    assert _verdict(module, night) == "fail"
