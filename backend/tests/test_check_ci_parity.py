"""CI runs every step the preflight runs, or the script is local-only with a reason (#1367, #1592)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import check_ci_parity as gate  # noqa: E402 — the scripts directory is put on the path first


def _tree(tmp_path: Path, preflight: str, workflow: str) -> None:
    """A preflight and one workflow; a workflow that names no events runs on a pull request."""
    (tmp_path / "wf").mkdir()
    (tmp_path / "preflight.sh").write_text(preflight, encoding="utf-8")
    events = "" if workflow.startswith("on:") else "on: [push, pull_request]\n"
    (tmp_path / "wf" / "ci.yml").write_text(events + workflow, encoding="utf-8")


@pytest.fixture
def aimed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(gate, "REPO", tmp_path)
    monkeypatch.setattr(gate, "PREFLIGHT", tmp_path / "preflight.sh")
    monkeypatch.setattr(gate, "WORKFLOWS", tmp_path / "wf")
    monkeypatch.setattr(gate, "LOCAL_ONLY", {"scripts/local.py": "reads this machine"})
    monkeypatch.setattr(gate, "SCHEDULED", {}, raising=False)
    monkeypatch.setattr(gate, "LOCAL_ONLY_FORMS", {})
    return tmp_path


PREFLIGHT = """
run_stage "a" python3 scripts/check_a.py
run_stage_unqueued "b" bash -c 'cd frontend && node scripts/check-b.mjs'
slow_stage "c" bash -c 'cd backend && uv run python -m scripts.check_c'
run_stage "local" python3 scripts/local.py
"""

# Each of the three runs in the directory the preflight runs it in: a step's own working
# directory, and a `cd` inside a block.
COVERED = """
jobs:
  checks:
    steps:
      - run: python3 scripts/check_a.py
      - name: b
        working-directory: frontend
        run: node scripts/check-b.mjs
      - name: c
        run: |
          cd backend
          uv run python -m scripts.check_c
"""


def _uncovered(capsys: pytest.CaptureFixture[str], what: str) -> bool:
    return f"{what}: the preflight runs it and no workflow does" in capsys.readouterr().out


def test_all_covered_passes(aimed: Path) -> None:
    _tree(aimed, PREFLIGHT, COVERED)
    assert gate.main() == 0


def test_a_stage_no_workflow_runs_fails(aimed: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _tree(aimed, PREFLIGHT, COVERED.replace("node scripts/check-b.mjs", "true"))
    assert gate.main() == 1
    assert _uncovered(capsys, "frontend/scripts/check-b.mjs")


def test_a_name_inside_a_longer_name_is_not_coverage(aimed: Path) -> None:
    _tree(aimed, PREFLIGHT, "run: test_check_a.py check-b.mjs check_c.py\n")
    assert gate.main() == 1


def test_a_comment_or_a_mention_is_not_a_step(aimed: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # #1592: two comments stood in for two scripts no job ran. A comment line, a trailing comment
    # and a script that is only another command's argument all leave it unrun.
    workflow = COVERED.replace(
        "      - run: python3 scripts/check_a.py\n",
        "      # python3 scripts/check_a.py runs in the other job\n"
        "      - run: true  # python3 scripts/check_a.py\n"
        "      - run: grep -q main scripts/check_a.py\n",
    )
    _tree(aimed, PREFLIGHT, workflow)
    assert gate.main() == 1
    assert _uncovered(capsys, "scripts/check_a.py")


def test_an_npm_target_no_workflow_runs_fails(aimed: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # The issue's own acceptance: `design:check` ran in the preflight and in no job, unseen.
    stage = "run_stage \"d\" bash -c 'cd frontend && npm run --silent design:check'\n"
    _tree(aimed, PREFLIGHT + stage, COVERED)
    assert gate.main() == 1
    assert _uncovered(capsys, "npm run design:check (in frontend)")


def test_an_npm_target_a_workflow_runs_passes(aimed: Path) -> None:
    stage = "run_stage \"d\" bash -c 'cd frontend && npm run --silent design:check'\n"
    step = "      - run: |\n          cd frontend\n          npm run --silent design:check\n"
    _tree(aimed, PREFLIGHT + stage, COVERED + step)
    assert gate.main() == 0


def test_a_stage_on_its_continuation_lines_is_read(aimed: Path, capsys: pytest.CaptureFixture[str]) -> None:
    stage = (
        "run_stage \"e\" bash -c '\n"
        "    cd backend &&\n"
        "    ENVIRONMENT=development \\\n"
        "    uv run --no-sync python ../scripts/check_e.py'\n"
    )
    _tree(aimed, PREFLIGHT + stage, COVERED)
    assert gate.main() == 1
    assert _uncovered(capsys, "scripts/check_e.py")


def test_the_arguments_are_part_of_the_step(aimed: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # `--source app` does not run `--source ../frontend/src`: the frontend's English-only rule ran
    # in no job while the file name matched.
    stage = "run_stage \"f\" bash -c 'cd backend && python3 scripts/check_f.py --source ../frontend/src'\n"
    step = "      - run: cd backend && python3 scripts/check_f.py --source app\n"
    _tree(aimed, PREFLIGHT + stage, COVERED + step)
    assert gate.main() == 1
    assert _uncovered(capsys, "backend/scripts/check_f.py --source ../frontend/src")


def test_a_heavy_stage_is_read_past_the_binary_it_needs(aimed: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _tree(aimed, PREFLIGHT + 'heavy_stage "i" sqlite3 bash scripts/check_i.sh --drill\n', COVERED)
    assert gate.main() == 1
    assert _uncovered(capsys, "scripts/check_i.sh --drill")


def test_a_matrix_entry_runs_in_the_directory_of_its_step(aimed: Path) -> None:
    stage = "run_stage \"g\" bash -c 'cd frontend && npm run lint'\n"
    job = (
        "  matrixed:\n"
        "    strategy:\n"
        "      matrix:\n"
        "        check:\n"
        '          - { name: lint, run: "npm run lint" }\n'
        "    steps:\n"
        "      - run: |\n"
        "          cd frontend\n"
        "          ${{ matrix.check.run }}\n"
    )
    _tree(aimed, PREFLIGHT + stage, COVERED + job)
    assert gate.main() == 0


def test_a_target_run_through_its_own_command_counts(aimed: Path) -> None:
    # CI runs the suite as `npx vitest run --coverage --shard=…`: that is `test:coverage`, sharded.
    (aimed / "frontend").mkdir()
    manifest = {"scripts": {"test:coverage": "vitest run --coverage"}}
    (aimed / "frontend" / "package.json").write_text(json.dumps(manifest), encoding="utf-8")
    stage = "run_stage \"h\" bash -c 'cd frontend && npm run test:coverage -- --maxWorkers=4'\n"
    step = "      - run: cd frontend && npx vitest run --coverage --shard=1/4\n"
    _tree(aimed, PREFLIGHT + stage, COVERED + step)
    assert gate.main() == 0


def test_a_stage_that_runs_a_tool_is_named_as_not_counted(aimed: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _tree(aimed, PREFLIGHT + 'run_stage "repo: ruff" backend/.venv/bin/ruff check scripts\n', COVERED)
    assert gate.main() == 0
    out = capsys.readouterr().out
    assert "not counted — 1 stage(s)" in out
    assert "repo: ruff" in out


def test_a_stale_local_only_entry_fails(aimed: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _tree(aimed, PREFLIGHT, COVERED + "      - run: python3 scripts/local.py\n")
    assert gate.main() == 1
    assert "scripts/local.py: on LOCAL_ONLY" in capsys.readouterr().out


def test_a_local_only_form_covers_that_form_alone(
    aimed: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """#2661: the gate's own form of a script CI runs whole; the other forms stay held to CI."""
    _tree(aimed, PREFLIGHT + 'run_stage "a, narrow" python3 scripts/check_a.py --narrow\n', COVERED)
    assert gate.main() == 1
    assert _uncovered(capsys, "scripts/check_a.py --narrow")
    monkeypatch.setattr(gate, "LOCAL_ONLY_FORMS", {"scripts/check_a.py --narrow": "the gate's form"})
    assert gate.main() == 0
    other = PREFLIGHT + 'run_stage "a, other" python3 scripts/check_a.py --other\n'
    (aimed / "preflight.sh").write_text(other, encoding="utf-8")
    assert gate.main() == 1  # the form on the list is no longer run (stale), and --other is uncovered
    out = capsys.readouterr().out
    assert "scripts/check_a.py --narrow: on LOCAL_ONLY" in out
    assert "scripts/check_a.py --other: the preflight runs it and no workflow does" in out


def test_a_local_only_form_ci_runs_is_stale(
    aimed: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _tree(aimed, PREFLIGHT + 'run_stage "a, narrow" python3 scripts/check_a.py --narrow\n',
          COVERED + "      - run: python3 scripts/check_a.py --narrow\n")
    monkeypatch.setattr(gate, "LOCAL_ONLY_FORMS", {"scripts/check_a.py --narrow": "the gate's form"})
    assert gate.main() == 1
    assert "scripts/check_a.py --narrow: on LOCAL_ONLY" in capsys.readouterr().out


def test_the_tree_is_level() -> None:
    assert gate.main() == 0


# ── #1995: a step that cannot fail is no gate ────────────────────────────────────────────────────


@pytest.mark.parametrize("swallow", ["|| true", "|| :", "|| exit 0"])
def test_a_check_whose_failure_is_swallowed_is_not_run_by_ci(
    aimed: Path, capsys: pytest.CaptureFixture[str], swallow: str
) -> None:
    _tree(aimed, PREFLIGHT, COVERED.replace("run: python3 scripts/check_a.py", f"run: python3 scripts/check_a.py {swallow}"))
    assert gate.main() == 1
    assert _uncovered(capsys, "scripts/check_a.py")


def test_a_check_that_fails_its_step_still_counts(aimed: Path) -> None:
    _tree(aimed, PREFLIGHT, COVERED.replace("run: python3 scripts/check_a.py", "run: python3 scripts/check_a.py || exit 1"))
    assert gate.main() == 0


def test_a_step_that_may_fail_is_not_run_by_ci(aimed: Path, capsys: pytest.CaptureFixture[str]) -> None:
    may_fail = COVERED.replace(
        "      - name: b\n        working-directory: frontend\n",
        "      - name: b\n        continue-on-error: true\n        working-directory: frontend\n",
    )
    assert may_fail != COVERED
    _tree(aimed, PREFLIGHT, may_fail)
    assert gate.main() == 1
    assert _uncovered(capsys, "frontend/scripts/check-b.mjs")


def test_a_workflow_that_runs_only_on_a_schedule_gates_nothing(
    aimed: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # The weekly full runs count by name (FULL_RUNS); this fixture's one workflow is named ci.yml.
    monkeypatch.setattr(gate, "FULL_RUNS", frozenset())
    _tree(aimed, PREFLIGHT, "on:\n  schedule:\n    - cron: '0 6 * * *'\n  workflow_dispatch:\n" + COVERED)
    assert gate.main() == 1
    assert _uncovered(capsys, "scripts/check_a.py")


def test_a_scheduled_check_passes_when_listed_and_a_schedule_runs_it(
    aimed: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _tree(aimed, PREFLIGHT + 'run_stage "health" python3 scripts/health.py\n', COVERED)
    (aimed / "wf" / "nightly.yml").write_text(
        "on:\n  schedule:\n    - cron: '0 6 * * *'\njobs:\n  h:\n    steps:\n      - run: python3 scripts/health.py\n",
        encoding="utf-8",
    )
    assert gate.main() == 1
    monkeypatch.setattr(gate, "SCHEDULED", {"scripts/health.py": "reads the past"})
    assert gate.main() == 0
    (aimed / "wf" / "nightly.yml").unlink()
    assert gate.main() == 1
    assert "scripts/health.py: on LOCAL_ONLY or SCHEDULED" in capsys.readouterr().out


# ── #2111: a swallow reaches back over the whole list, and a pipe hides the left side ────────────


def _scripts(script: str) -> list[str]:
    return [found[1] for found in gate.units(script)]


def test_a_swallow_after_an_and_list_covers_every_command_in_it() -> None:
    assert _scripts("python3 scripts/a.py && python3 scripts/b.py || true") == []
    assert _scripts("python3 scripts/a.py || python3 scripts/b.py || :") == []
    # The list ends at `;` or a new line: a command before it still fails the step.
    assert _scripts("python3 scripts/a.py; python3 scripts/b.py || true") == ["scripts/a.py"]
    assert _scripts("python3 scripts/a.py\npython3 scripts/b.py || true") == ["scripts/a.py"]


def test_a_command_piped_into_a_filter_is_swallowed_without_pipefail() -> None:
    assert _scripts("python3 scripts/a.py | tee log") == []
    assert _scripts("python3 scripts/a.py 2>&1 | tail -5") == []
    assert _scripts("set -o pipefail\npython3 scripts/a.py | tee log") == ["scripts/a.py"]
    assert _scripts("set -euo pipefail\npython3 scripts/a.py | tee log") == ["scripts/a.py"]
    assert _scripts("set -e -o pipefail\npython3 scripts/a.py | tee log") == ["scripts/a.py"]
    # The last command of a pipeline sets its status, so it still counts.
    assert _scripts("echo go | python3 scripts/a.py") == ["scripts/a.py"]


def test_a_piped_check_in_a_workflow_is_not_run_by_ci(aimed: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _tree(aimed, PREFLIGHT, COVERED.replace("run: python3 scripts/check_a.py", "run: python3 scripts/check_a.py | tee a.log"))
    assert gate.main() == 1
    assert _uncovered(capsys, "scripts/check_a.py")


# ── #2157: a condition picks a branch; under `bash -e` its failure fails nothing ─────────────────


def test_a_check_in_a_condition_is_swallowed() -> None:
    assert [words for _, words in gate.commands("if python3 scripts/a.py; then echo; fi")] == [["echo"], ["fi"]]
    assert _scripts("if ! python3 scripts/a.py; then exit 1; fi") == []
    assert _scripts("if python3 scripts/a.py && python3 scripts/b.py; then :; fi") == []
    assert _scripts("if true; then :; elif python3 scripts/a.py; then :; fi") == []
    assert _scripts("while python3 scripts/a.py; do :; done") == []
    assert _scripts("until python3 scripts/a.py\ndo\n  sleep 1\ndone") == []
    # What the branch runs, and what follows the block, fails the step as before.
    assert _scripts("if true; then python3 scripts/a.py; else python3 scripts/b.py; fi") == ["scripts/a.py", "scripts/b.py"]
    assert _scripts("while true; do python3 scripts/a.py; done") == ["scripts/a.py"]
    assert _scripts("if python3 scripts/a.py; then :; fi\npython3 scripts/b.py") == ["scripts/b.py"]
    assert _scripts("if true; then if python3 scripts/a.py; then python3 scripts/b.py; fi; fi") == ["scripts/b.py"]


def test_a_check_ci_runs_only_as_a_condition_is_not_run_by_ci(aimed: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _tree(aimed, PREFLIGHT, COVERED.replace(
        "run: python3 scripts/check_a.py", "run: if python3 scripts/check_a.py; then echo refused; fi"
    ))
    assert gate.main() == 1
    assert _uncovered(capsys, "scripts/check_a.py")
