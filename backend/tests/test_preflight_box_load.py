"""A red push gate says how loaded the box was around its vitest stage (#2137).

The push gate went red three times on 6 October 2026 on two vitest files, a 20-second test time-out
each, at a load of 43 on 20 cores with a third of the CPU time waiting on I/O: a starved box that
read as a broken test. The quick tier's vitest stage now runs under `with_box_load`
(`scripts/lib/stage_runner.sh`), which writes the load average and the I/O wait before and after
the suite, and the gate's red path prints them with `report_box_load`.

These run the REAL runner, sourced, and the REAL stage and report lines, cut from
`scripts/release_preflight.sh`, with a stub `npm` that fails the way a time-out does.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
RUNNER = REPO_ROOT / "scripts" / "lib" / "stage_runner.sh"
PREFLIGHT = REPO_ROOT / "scripts" / "release_preflight.sh"
STAGE = 'run_stage_unqueued "frontend: vitest (whole suite)"'
FIGURES = r"load \d+(\.\d+)? on \d+ cores, I/O wait \d+ %"

needs_proc = pytest.mark.skipif(
    not (Path("/proc/loadavg").is_file() and Path("/proc/stat").is_file()), reason="no /proc on this system"
)


def _bash(script: str, stage_dir: Path, cwd: Path | None = None, path: str | None = None) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    if path:
        env["PATH"] = f"{path}:{env['PATH']}"
    return subprocess.run(
        ["bash", "-c", f'set -euo pipefail\nSTAGE_DIR="$1"\nsource "{RUNNER}"\n{script}', "bash", str(stage_dir)],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def _preflight_lines() -> list[str]:
    return PREFLIGHT.read_text(encoding="utf-8").splitlines()


def _quick_vitest_stage() -> str:
    """The quick tier's vitest stage as the preflight declares it, its continuation lines included."""
    lines = _preflight_lines()
    start = next(i for i, line in enumerate(lines) if line.strip().startswith(STAGE))
    end = start
    while lines[end].rstrip().endswith("\\"):
        end += 1
    return "\n".join(line.strip() for line in lines[start : end + 1])


def _red_path() -> list[str]:
    """The lines the preflight runs when a stage is red: from `if ! join_stages` to its exit."""
    lines = [line.strip() for line in _preflight_lines()]
    start = lines.index("if ! join_stages; then")
    end = lines.index("exit 1", start)
    return lines[start + 1 : end]


def test_the_figures_are_the_load_the_cores_and_the_io_wait(tmp_path: Path) -> None:
    # 340 of 1,000 ticks waiting on I/O. The 500 guest ticks are counted in user already: read as
    # time of their own they would make it 23 %.
    before = "cpu  1000 0 500 8000 200 0 0 0 0 0"
    after = "cpu  1300 0 600 8260 540 0 0 0 500 0"
    proc = _bash(f'box_load_line 43.10 20 "{before}" "{after}"', tmp_path)

    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == "load 43.10 on 20 cores, I/O wait 34 %\n"


def test_a_window_without_ticks_is_not_measured_rather_than_zero(tmp_path: Path) -> None:
    same = "cpu  1000 0 500 8000 200 0 0 0 0 0"
    proc = _bash(f'box_load_line 1.00 4 "{same}" "{same}"', tmp_path)

    assert proc.stdout == "load 1.00 on 4 cores, I/O wait not measured\n"


@needs_proc
def test_the_box_is_read_from_proc(tmp_path: Path) -> None:
    proc = _bash("box_load", tmp_path)

    assert proc.returncode == 0, proc.stderr
    assert re.fullmatch(FIGURES + r"\n", proc.stdout), proc.stdout


@needs_proc
def test_the_wrapper_keeps_the_stage_status_and_writes_both_ends(tmp_path: Path) -> None:
    proc = _bash('rc=0; with_box_load "$STAGE_DIR/v" bash -c "exit 3" || rc=$?; echo "rc=$rc"', tmp_path)

    assert proc.stdout.strip() == "rc=3", proc.stdout + proc.stderr
    for end in ("start", "end"):
        assert re.fullmatch(FIGURES + r"\n", (tmp_path / f"v.{end}").read_text(encoding="utf-8"))


@needs_proc
def test_a_red_quick_vitest_stage_prints_the_box_around_it(tmp_path: Path) -> None:
    """The stage and the red path as the preflight holds them, the suite a stub that times out."""
    tree = tmp_path / "tree"
    (tree / "frontend").mkdir(parents=True)
    stage_dir = tmp_path / "stages"
    stage_dir.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    npm = bin_dir / "npm"
    npm.write_text("#!/bin/sh\necho 'Error: Test timed out in 20000ms.'\nexit 1\n", encoding="utf-8")
    npm.chmod(0o755)
    report = [line for line in _red_path() if line.startswith("report_box_load ")]
    assert len(report) == 1, "the red path prints the box's load once"

    proc = _bash(
        f"{_quick_vitest_stage()}\nif join_stages; then echo 'join: green'; else {report[0]}; fi",
        stage_dir,
        cwd=tree,
        path=str(bin_dir),
    )

    assert "join: green" not in proc.stdout, proc.stdout + proc.stderr
    assert "Test timed out in 20000ms." in proc.stdout, "the stage's own output is still printed"
    assert re.search(r"at its start: " + FIGURES, proc.stdout), proc.stdout
    assert re.search(r"at its end: +" + FIGURES, proc.stdout), proc.stdout


def test_a_stage_that_never_ran_prints_nothing(tmp_path: Path) -> None:
    """A fast run that skipped the frontend, or a full run, holds no figures to print."""
    proc = _bash('report_box_load "frontend: vitest (whole suite)" "$STAGE_DIR/vitest-load"', tmp_path)

    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == ""


def test_a_stage_that_did_not_finish_says_its_end_was_not_measured(tmp_path: Path) -> None:
    (tmp_path / "vitest-load.start").write_text("load 43.10 on 20 cores, I/O wait 34 %\n", encoding="utf-8")
    proc = _bash('report_box_load "frontend: vitest (whole suite)" "$STAGE_DIR/vitest-load"', tmp_path)

    assert "at its start: load 43.10 on 20 cores, I/O wait 34 %" in proc.stdout
    assert "at its end:   not measured (the stage did not finish)" in proc.stdout
