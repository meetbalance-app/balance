"""`gate_report` reads a green preflight log as green, and never ends the script that calls it (#1880).

`scripts/lib/gate_summary.sh` looked for "All checks passed", which the preflight stopped writing when
it began printing its own tally ("Passed everything it ran … N of M stage(s)"), so every green log
was reported as "Failed stage(s): (no ✗ line …)". And under `set -euo pipefail` its grep that found
nothing failed the assignment: the deur of stop 2 of 30 September ended silently after a green gate,
before the push. The logs here are written in the preflight's own words.
"""
from __future__ import annotations

import pathlib
import subprocess

import pytest

LIB = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "lib" / "gate_summary.sh"

GREEN_FULL = """  ✓ backend: ruff (1s)
  ✓ frontend: lint (all policies) (60s)

[preflight] NOT RUN — 1 check(s) this run did not measure:
  · categorisation: the engine against the reader's truth — no truth directory on this box

[preflight] Passed everything it ran (mode: full) — 143 of 144 stage(s); 1 NOT measured, listed above.
"""
GREEN_QUICK = """  ✓ backend: ruff (1s)
[preflight] Passed everything it ran (mode: quick) — 134 of 146 stage(s); 12 NOT measured, listed above.
"""
RED = """  ✓ backend: ruff (1s)
══════ ✗ frontend: vitest + coverage floor FAILED (exit 1) — output: ══════
[preflight] FAILED — fix the stages above. (No stamps written.)
"""


def _report(tmp_path: pathlib.Path, text: str) -> subprocess.CompletedProcess[str]:
    log = tmp_path / "gate.log"
    log.write_text(text, encoding="utf-8")
    script = f'set -euo pipefail; source "{LIB}"; gate_report "{log}"; echo AFTER'
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=False)


@pytest.mark.parametrize(("text", "mode"), [(GREEN_FULL, "full"), (GREEN_QUICK, "quick")], ids=["full", "quick"])
def test_a_green_log_is_reported_green_with_the_gates_own_line(tmp_path: pathlib.Path, text: str, mode: str) -> None:
    run = _report(tmp_path, text)
    assert run.returncode == 0, run.stderr
    assert f"[preflight] Passed everything it ran (mode: {mode})" in run.stdout
    assert "Failed stage(s)" not in run.stdout
    assert run.stdout.rstrip().endswith("AFTER"), "the script after the call ran"


def test_a_red_log_names_its_failed_stages(tmp_path: pathlib.Path) -> None:
    run = _report(tmp_path, RED)
    assert run.returncode == 0, run.stderr
    assert "Failed stage(s):" in run.stdout and "frontend: vitest + coverage floor FAILED" in run.stdout
    assert run.stdout.rstrip().endswith("AFTER")


def test_a_log_without_a_verdict_still_returns(tmp_path: pathlib.Path) -> None:
    run = _report(tmp_path, "  ✓ backend: ruff (1s)\n")
    assert run.returncode == 0, run.stderr
    assert run.stdout.rstrip().endswith("AFTER")
