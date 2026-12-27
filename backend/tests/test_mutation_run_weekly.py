"""The money mutation run is weekly, the suite a year ahead nightly, and the sweep expects both (#1946).

The owner's decision of 4 October 2026: the mutation run on the money modules runs once a week
with 180 minutes, and the backend suite with the clock a year ahead stays nightly. Both are jobs of
`.github/workflows/mutmut.yml`, on two crons, each job gated to its own. `scripts/check_ci_health.py`
judged that workflow on its newest scheduled run, and with two crons that run says nothing about
the job it skipped: a mutation job that stopped, or went red, hid behind the next green night.
So the sweep judges each of the two jobs on the newest scheduled run it ran in, against its own
window: a week and a day for the mutation run, two days for the night.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
CHECK_SCRIPT = REPO_ROOT / "scripts" / "check_ci_health.py"
WORKFLOWS = REPO_ROOT / ".github" / "workflows"
MUTATION = "Mutation run on the money modules"
YEAR_AHEAD = "The backend suite with the clock a year ahead"
PROPERTIES = "Property and fuzz tests with ten times the examples"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_ci_health", CHECK_SCRIPT)
    assert spec and spec.loader, f"cannot load {CHECK_SCRIPT}"
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_ci_health"] = module
    spec.loader.exec_module(module)
    return module


# -- the workflow --------------------------------------------------------------------------------


def _text(name: str) -> str:
    return (WORKFLOWS / name).read_text(encoding="utf-8")


def _jobs(text: str) -> dict[str, str]:
    body = text.split("\njobs:\n", 1)[1]
    parts = re.split(r"^  ([a-z0-9-]+):\n", body, flags=re.M)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


def _crons(text: str) -> list[str]:
    head = text.split("\njobs:\n", 1)[0]
    return re.findall(r'^    - cron: "([^"]+)"$', head, flags=re.M)


def _weekly_and_nightly(text: str) -> tuple[str, str]:
    crons = _crons(text)
    assert len(crons) == 2, crons
    # Both weekly since 6 November 2026 (owner): the money run on Sundays, the "nightly" pair of jobs
    # (the clock a year ahead, the properties) on another day of the week.
    weekly = [c for c in crons if c.split()[4] == "0"]
    nightly = [c for c in crons if c.split()[2:4] == ["*", "*"] and c.split()[4] != "0"]
    assert len(weekly) == 1 and len(nightly) == 1, crons
    return weekly[0], nightly[0]


def _if(job: str) -> str:
    found = re.findall(r"^    if: (.+)$", job, flags=re.M)
    assert len(found) == 1, job[:200]
    return found[0]


def test_the_mutation_job_runs_weekly_and_by_hand_never_on_the_night() -> None:
    text = _text("mutmut.yml")
    weekly, nightly = _weekly_and_nightly(text)
    job = _jobs(text)["mutmut"]
    assert re.search(r"^    timeout-minutes: 180$", job, flags=re.M)
    assert f"name: {MUTATION}" in job
    condition = _if(job)
    assert f"github.event.schedule == '{weekly}'" in condition
    assert "github.event_name == 'workflow_dispatch'" in condition
    assert nightly not in condition


@pytest.mark.parametrize(("job", "name"), [("a-year-ahead", YEAR_AHEAD), ("properties", PROPERTIES)])
def test_the_nightly_jobs_run_nightly_and_by_hand_never_on_the_week(job: str, name: str) -> None:
    text = _text("mutmut.yml")
    weekly, nightly = _weekly_and_nightly(text)
    body = _jobs(text)[job]
    assert f"name: {name}" in body
    condition = _if(body)
    assert f"github.event.schedule == '{nightly}'" in condition
    assert "github.event_name == 'workflow_dispatch'" in condition
    assert weekly not in condition


def test_a_night_and_the_week_never_cancel_each_other() -> None:
    """One concurrency group with `cancel-in-progress` would let a night GitHub delayed by hours
    cancel the week's run, or the week a night: the weekly run's group is its own."""
    text = _text("mutmut.yml")
    weekly, _ = _weekly_and_nightly(text)
    group = re.search(r"^  group: (.+)$", text, flags=re.M)
    assert group, "mutmut.yml has no concurrency group"
    assert f"github.event.schedule == '{weekly}'" in group.group(1)


def _value(expression: str, context: dict[str, str]) -> str | bool:
    """One `${{ }}` expression of the shape `a == 'b' && 'c' || 'd'`, read as GitHub reads it:
    `&&` binds tighter, and each operator yields an operand, not a boolean."""
    result: str | bool = ""
    for alternative in expression.split("||"):
        for term in alternative.split("&&"):
            left, _, right = (part.strip() for part in term.partition("=="))
            atoms = [a.strip("'") if a.startswith("'") else context[a] for a in (left, right) if a]
            result = atoms[0] == atoms[1] if right else atoms[0]
            if not result:
                break
        if result:
            return result
    return result


def test_a_run_by_hand_shares_a_group_with_neither_the_night_nor_the_week() -> None:
    """`github.event.schedule` is empty on a dispatch, and the group read it as a night's: the
    next night cancelled a run started by hand, which `check_ci_health.py` only warns about."""
    text = _text("mutmut.yml")
    weekly, nightly = _weekly_and_nightly(text)
    found = re.search(r"^  group: (.+)$", text, flags=re.M)
    assert found, "mutmut.yml has no concurrency group"

    def group(event: str, schedule: str) -> str:
        context = {"github.ref": "refs/heads/main", "github.event_name": event,
                   "github.event.schedule": schedule}
        return re.sub(r"\$\{\{(.+?)\}\}", lambda m: str(_value(m[1].strip(), context)), found[1])

    by_hand = group("workflow_dispatch", "")
    week = group("schedule", weekly)
    night = group("schedule", nightly)
    assert len({by_hand, week, night}) == 3, (by_hand, week, night)


def test_the_week_starts_after_the_envelopes_run_could_have_ended() -> None:
    """Later in the day than mutmut-envelopes.yml's cron plus its whole time limit, so a first of
    the month that falls on a Sunday cannot overlap the two (the envelopes run is monthly, #2377)."""
    weekly, _ = _weekly_and_nightly(_text("mutmut.yml"))
    envelopes = _text("mutmut-envelopes.yml")
    (env_cron,) = _crons(envelopes)
    # Its jobs run one after the other (the stats run, then the shards): their limits add up.
    limit = sum(int(m) for m in re.findall(r"^    timeout-minutes: (\d+)$", envelopes, flags=re.M))
    w_min, w_hour, _, _, w_day = weekly.split()
    e_min, e_hour, e_dom, _, e_day = env_cron.split()
    assert w_day == "0"
    assert (e_dom, e_day) == ("1", "*"), env_cron
    assert int(w_hour) * 60 + int(w_min) >= int(e_hour) * 60 + int(e_min) + limit


def test_the_sweep_watches_the_two_jobs_by_the_names_the_workflow_gives_them() -> None:
    module = _load()
    windows = module.POLICY["mutmut.yml"]["jobs"]
    assert windows == {MUTATION: 8, YEAR_AHEAD: 8}  # both weekly since 6 November 2026
    jobs = _jobs(_text("mutmut.yml"))
    assert f"name: {MUTATION}" in jobs["mutmut"]
    assert f"name: {YEAR_AHEAD}" in jobs["a-year-ahead"]


# -- the sweep -----------------------------------------------------------------------------------


def _stamp(days_ago: float) -> str:
    return (datetime.now(UTC) - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _run(run_id: int, days_ago: float, event: str = "schedule", hours: float = 1.2,
         **jobs: str) -> dict[str, Any]:
    """A completed run of mutmut.yml on main, `hours` long, and the conclusion of each of its jobs.
    A job not named was skipped by its `if:`."""
    created = _stamp(days_ago)
    ended = _stamp(days_ago - hours / 24)
    names = {"mutmut": MUTATION, "a_year_ahead": YEAR_AHEAD, "properties": PROPERTIES}
    concluded = {names[key]: value for key, value in jobs.items()}
    reds = [c for c in concluded.values() if c != "success"]
    return {
        "workflow": "mutmut.yml", "databaseId": run_id, "event": event, "headBranch": "main",
        "status": "completed", "conclusion": reds[0] if reds else "success",
        "createdAt": created, "startedAt": created, "updatedAt": ended,
        "url": f"https://example/run/{run_id}", "headSha": "c" * 40,
        "jobs": [
            {"name": name, "conclusion": concluded.get(name, "skipped"),
             "url": f"https://example/run/{run_id}/job/{n}"}
            for n, name in enumerate(names.values())
        ],
    }


def _github(*runs: dict[str, Any]) -> Any:
    """A `gh` that answers `run list` as GitHub filters it, newest first, and `run view <id> --json
    jobs`. Any other call fails, so a test sees a question it did not expect."""

    def gh(args: list[str], timeout: int = 0) -> tuple[int, str, str]:
        if args[:2] == ["run", "view"]:
            found = [run for run in runs if str(run["databaseId"]) == args[2]]
            if not found or "jobs" not in args:
                return 1, "", f"unexpected gh call: {args}"
            return 0, json.dumps({"jobs": found[0]["jobs"]}), ""
        if args[:2] != ["run", "list"]:
            return 1, "", f"unexpected gh call: {args}"
        opts = dict(zip(args[2::2], args[3::2], strict=True))
        found = [
            {k: v for k, v in run.items() if k != "jobs"} for run in runs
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


def _sweep(monkeypatch: Any, *runs: dict[str, Any]) -> ModuleType:
    module = _load()
    monkeypatch.setattr(module, "_SERVER", True)
    monkeypatch.setattr(module, "_gh", _github(*runs))
    module.fails.clear()
    module.warns.clear()
    module.notes.clear()
    module._check_workflow("mutmut.yml", module.POLICY["mutmut.yml"])
    return module


def _nights(first_id: int, *days_ago: float) -> list[dict[str, Any]]:
    return [_run(first_id + i, d, a_year_ahead="success", properties="success")
            for i, d in enumerate(sorted(days_ago, reverse=True))]


def _about(module: ModuleType, name: str) -> list[str]:
    return [line for line in module.fails + module.warns if name in line]


def test_a_six_day_old_mutation_run_is_fine(monkeypatch: Any) -> None:
    week = _run(500, 6.0, mutmut="success")
    module = _sweep(monkeypatch, week, *_nights(501, 5.6, 4.6, 3.6, 2.6, 1.6, 0.6))
    assert module.fails == [], module.fails
    assert module.warns == [], module.warns


def test_a_nine_day_old_mutation_run_is_stale(monkeypatch: Any) -> None:
    """Every night since ran green, so the workflow's newest scheduled run is a day old: only the
    job's own window sees the week that did not come."""
    week = _run(500, 9.0, mutmut="success")
    nights = _nights(501, 8.6, 7.6, 6.6, 5.6, 4.6, 3.6, 2.6, 1.6, 0.6)
    module = _sweep(monkeypatch, week, *nights)
    stale = [line for line in module.fails if MUTATION in line]
    assert stale, (module.fails, module.warns, module.notes)
    assert "8d" in stale[0]
    assert _about(module, YEAR_AHEAD) == []


def test_the_year_ahead_job_is_stale_after_eight_days(monkeypatch: Any) -> None:
    """The year-ahead job (weekly since 6 November 2026) stopped eight and a half days ago and the
    money run ran since: the workflow's newest scheduled run is a day old, the year-ahead job's is not."""
    module = _sweep(monkeypatch, *_nights(600, 9.5, 8.5), _run(610, 1.0, mutmut="success"))
    assert [line for line in module.fails if YEAR_AHEAD in line], (module.fails, module.notes)
    assert _about(module, MUTATION) == []


def test_a_night_a_day_and_a_half_old_is_fine(monkeypatch: Any) -> None:
    module = _sweep(monkeypatch, *_nights(600, 2.5, 1.5), _run(610, 1.0, mutmut="success"))
    assert module.fails == [], module.fails


def test_a_red_week_is_not_hidden_by_the_green_nights_after_it(monkeypatch: Any) -> None:
    week = _run(700, 3.0, mutmut="failure")
    module = _sweep(monkeypatch, week, *_nights(701, 2.6, 1.6, 0.6))
    red = [line for line in module.fails if MUTATION in line]
    assert red and "failure" in red[0], (module.fails, module.warns)


def test_a_week_cut_off_at_its_limit_is_red(monkeypatch: Any) -> None:
    week = _run(700, 3.0, mutmut="cancelled")
    module = _sweep(monkeypatch, week, *_nights(701, 2.6, 1.6, 0.6))
    assert [line for line in module.fails if MUTATION in line and "cancelled" in line], module.fails


def test_a_week_cut_off_while_a_delayed_night_ran_beside_it_is_still_red(monkeypatch: Any) -> None:
    """GitHub created the night of 4 October 2026 at 08:29 for its 02:17 cron. On a Sunday such a
    night starts while the week runs, in a group of its own: it replaced nothing, so the week's
    three hours that ended at the limit are not excused as replaced."""
    week = _run(700, 3.0, hours=3.0, mutmut="cancelled")
    module = _sweep(monkeypatch, week, *_nights(701, 2.97, 1.6, 0.6))
    assert [line for line in module.fails if MUTATION in line and "cancelled" in line], (
        module.fails, module.warns)


def test_a_red_week_a_newer_green_dispatch_reran_is_not_red(monkeypatch: Any) -> None:
    week = _run(700, 3.0, mutmut="failure")
    rerun = _run(705, 0.3, event="workflow_dispatch", mutmut="success", a_year_ahead="success",
                 properties="success")
    module = _sweep(monkeypatch, week, rerun, *_nights(701, 2.6, 1.6, 0.6))
    assert module.fails == [], module.fails
