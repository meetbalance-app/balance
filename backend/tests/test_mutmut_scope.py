"""budget_envelopes has a mutation run of its own, monthly, on the money run's harness (#1789).

The module is too big for the money run: 3,371 mutants and about 52,500 s of child time, against
a job of 180 minutes. `.github/workflows/mutmut-envelopes.yml` runs it on its own, and
`scripts/mutmut_scope.py` points that run's `[tool.mutmut]` at the one module and at every test
file that imports it. These tests pin that the rewrite changes those two lists and nothing else,
that it refuses a module no test imports, and that the workflow is wired to it and to a ceiling of
its own.
"""

from __future__ import annotations

import importlib.util
import tomllib
from pathlib import Path
from types import ModuleType

import pytest

# Static reading of scripts and the tree, no line of `app` runs in a test body: under coverage the
# tracer only slowed it (4 to 5 times its time without; #2259). pytest-cov's marker pauses it there.
pytestmark = pytest.mark.no_cover

BACKEND = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND.parent
ENVELOPES = "app/services/budget_envelopes.py"
# The weekly run of its own on these two (#1989): one scope over both.
HISTORY = "app/services/net_worth_history.py"
ROLLOVER = "app/services/budget_rollover.py"


def _load(name: str) -> ModuleType:
    """Import a script by path; scripts/ is not on the package path."""
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / "scripts" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _checkout(tmp_path: Path) -> Path:
    """A checkout's backend/: this pyproject.toml, and the real tests beside it."""
    backend = tmp_path / "backend"
    backend.mkdir()
    (backend / "pyproject.toml").write_text(
        (BACKEND / "pyproject.toml").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (backend / "tests").symlink_to(BACKEND / "tests")
    return backend / "pyproject.toml"


def test_the_run_mutates_the_one_module_against_every_test_that_imports_it(tmp_path: Path) -> None:
    pyproject = _checkout(tmp_path)
    before = tomllib.loads(pyproject.read_text(encoding="utf-8"))

    assert _load("mutmut_scope").main(["mutmut_scope.py", str(pyproject), ENVELOPES]) == 0

    after = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    table = after["tool"]["mutmut"]
    assert table["only_mutate"] == [ENVELOPES]
    selection = table["pytest_add_cli_args_test_selection"]
    assert "tests/test_budget_envelopes.py" in selection
    assert "tests/test_budget_envelopes_conditions.py" in selection
    # Every file that imports the module, and no other.
    assert selection == _load("mutmut_scope").importers(BACKEND / "tests", "app.services.budget_envelopes")
    assert all((BACKEND / path).is_file() for path in selection)
    # Everything else is the money run's own: the profile, the copied tests, the reasoned skips.
    for key in ("only_mutate", "pytest_add_cli_args_test_selection"):
        del before["tool"]["mutmut"][key], after["tool"]["mutmut"][key]
    assert after == before


def test_a_module_no_test_imports_is_refused_and_the_file_left_alone(tmp_path: Path) -> None:
    pyproject = _checkout(tmp_path)
    text = pyproject.read_text(encoding="utf-8")

    code = _load("mutmut_scope").main(["mutmut_scope.py", str(pyproject), "app/services/no_such_module.py"])

    assert code == 1
    assert pyproject.read_text(encoding="utf-8") == text


def test_two_modules_are_mutated_against_every_test_that_imports_either(tmp_path: Path) -> None:
    """net_worth_history and budget_rollover share a run (#1989): both are mutated, against every
    file that imports one of them, each file once, and nothing else of the table moves."""
    pyproject = _checkout(tmp_path)
    before = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    scope = _load("mutmut_scope")

    assert scope.main(["mutmut_scope.py", str(pyproject), HISTORY, ROLLOVER]) == 0

    after = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    table = after["tool"]["mutmut"]
    assert table["only_mutate"] == [HISTORY, ROLLOVER]
    either = set(scope.importers(BACKEND / "tests", "app.services.net_worth_history"))
    either |= set(scope.importers(BACKEND / "tests", "app.services.budget_rollover"))
    assert table["pytest_add_cli_args_test_selection"] == sorted(either)
    assert "tests/test_net_worth_history.py" in either
    assert "tests/test_budget_rollover_parity.py" in either
    for key in ("only_mutate", "pytest_add_cli_args_test_selection"):
        del before["tool"]["mutmut"][key], after["tool"]["mutmut"][key]
    assert after == before


def test_a_second_module_no_test_imports_is_refused_and_the_file_left_alone(tmp_path: Path) -> None:
    pyproject = _checkout(tmp_path)
    text = pyproject.read_text(encoding="utf-8")

    code = _load("mutmut_scope").main(
        ["mutmut_scope.py", str(pyproject), HISTORY, "app/services/no_such_module.py"]
    )

    assert code == 1
    assert pyproject.read_text(encoding="utf-8") == text


def test_the_money_run_leaves_budget_envelopes_to_its_own_run() -> None:
    with (BACKEND / "pyproject.toml").open("rb") as f:
        only = tomllib.load(f)["tool"]["mutmut"]["only_mutate"]
    assert ENVELOPES not in only
    assert HISTORY not in only and ROLLOVER not in only, "they have a weekly run of their own (#1989)"


def test_the_monthly_workflow_points_the_run_and_reads_it_against_its_own_ceiling() -> None:
    wf = (REPO_ROOT / ".github" / "workflows" / "mutmut-envelopes.yml").read_text(encoding="utf-8")
    lines = [line.strip() for line in wf.splitlines() if not line.strip().startswith("#")]

    point = lines.index(f"run: python3 scripts/mutmut_scope.py backend/pyproject.toml {ENVELOPES}")
    run = next(i for i, line in enumerate(lines) if line.startswith("uv run mutmut run"))
    assert point < run, "the run is pointed at the module before it starts"
    assert "uv run mutmut results --all true > mutmut-results-all.txt" in lines
    assert any(line.startswith("uv run mutmut run") and '"${names[@]}"' in line for line in lines), (
        "each shard runs only its own mutants (#2370)"
    )
    assert "../scripts/mutmut_survivor_ceiling_envelopes.json" in lines

    summary = _load("mutmut_summary")
    ceiling = summary.read_ceiling(REPO_ROOT / "scripts" / "mutmut_survivor_ceiling_envelopes.json")
    assert ceiling is None or ceiling >= 0


def test_the_weekly_workflow_points_the_run_at_both_modules_and_its_own_ceiling() -> None:
    """mutmut-history-rollover.yml (#1989): scoped to the two modules before every `mutmut run`,
    the same two handed to the shard script, and read against a ceiling file of its own."""
    import yaml

    path = REPO_ROOT / ".github" / "workflows" / "mutmut-history-rollover.yml"
    wf = yaml.safe_load(path.read_text(encoding="utf-8"))
    point = f"python3 scripts/mutmut_scope.py backend/pyproject.toml {HISTORY} {ROLLOVER}"
    for job in ("stats", "mutmut"):
        runs = [step.get("run", "") for step in wf["jobs"][job]["steps"]]
        at = runs.index(point)
        assert at < next(i for i, run in enumerate(runs) if "mutmut_shard.py" in run), job
    shard_steps = [
        step for job in wf["jobs"].values() for step in job["steps"] if "mutmut_shard.py" in step.get("run", "")
    ]
    assert shard_steps
    for step in shard_steps:
        if '"$MODULES"' in step["run"]:
            assert step["env"]["MODULES"] == f"{HISTORY},{ROLLOVER}", step["name"]
    summary = " ".join(step.get("run", "") for step in wf["jobs"]["summary"]["steps"])
    assert "../scripts/mutmut_survivor_ceiling_history_rollover.json" in summary

    ceiling = _load("mutmut_summary").read_ceiling(
        REPO_ROOT / "scripts" / "mutmut_survivor_ceiling_history_rollover.json"
    )
    assert ceiling is None or ceiling >= 0


def _minutes(cron: str) -> tuple[str, int]:
    minute, hour, _dom, _month, day = cron.split()
    return day, int(hour) * 60 + int(minute)


def test_the_weekly_run_falls_between_the_other_mutation_runs() -> None:
    """Weekly, on a day the money run's week is not, and late enough that the envelopes' run of a
    first of the month has ended under its own limits (#1989): the runs share the runner slots."""
    import yaml

    workflows = REPO_ROOT / ".github" / "workflows"

    def load(name: str) -> dict:
        return yaml.safe_load((workflows / name).read_text(encoding="utf-8"))

    ours, envelopes, money = (
        load(name) for name in ("mutmut-history-rollover.yml", "mutmut-envelopes.yml", "mutmut.yml")
    )
    [cron] = [entry["cron"] for entry in ours[True]["schedule"]]
    assert "workflow_dispatch" in ours[True]
    day, start = _minutes(cron)
    assert day.isdigit() and cron.split()[2:4] == ["*", "*"], f"{cron} is not weekly"
    weekly = [_minutes(entry["cron"]) for entry in money[True]["schedule"] if entry["cron"].split()[4] != "*"]
    assert weekly and all(day != money_day for money_day, _ in weekly)
    [env_cron] = [entry["cron"] for entry in envelopes[True]["schedule"]]
    env_limit = sum(job["timeout-minutes"] for job in envelopes["jobs"].values())
    assert start >= _minutes(env_cron)[1] + env_limit
    our_limit = sum(job["timeout-minutes"] for job in ours["jobs"].values())
    assert start + our_limit <= 24 * 60, "the run ends on its own day"


def test_a_mutants_time_limit_is_the_one_a_whole_run_was_compared_at() -> None:
    """4 x (est + 10 s) (#2370), the limit whose whole envelopes run is compared mutant by mutant
    against one at mutmut's 15 x (est + 1 s) before it merges. A shorter limit could turn a slow
    kill or a survivor into a timeout, which the survivor ceiling would not see; it needs a
    comparison of its own first."""
    with (BACKEND / "pyproject.toml").open("rb") as f:
        table = tomllib.load(f)["tool"]["mutmut"]
    assert table["timeout_multiplier"] >= 4.0
    assert table["timeout_constant"] >= 10.0
