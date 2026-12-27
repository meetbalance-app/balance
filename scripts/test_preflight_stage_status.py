#!/usr/bin/env python3
"""A killed stage and a failing check must not be reported the same way.

Three intermittent reds in this harness (#511 vitest, #500 the OpenAPI snapshot, and the E2E
stage that still is one) were diagnosed by guesswork, because the report said the same thing for
a check that asserted "no" and for a worker the kernel removed: a red cross and the stage's own
output. The one number that separates them — `wait`'s exit status, 1 against 128+signal — was
available the whole time and thrown away.

`scripts/lib/stage_runner.sh` prints it now. This test is what makes that a claim rather than a
comment: it runs the REAL runner (sourced, not copied) over two synthetic stages, one exiting 1
and one killing itself with SIGKILL, and reads the report back.

A test of a report is only worth its assertions, so the last phase feeds those same assertions
the report the harness used to print — a bare cross for both — and requires them to reject it.
Without that, every assertion here would also pass on the defect it exists to forbid.

And a THIRD verdict since #1319: a stage that exits the runner's reserved NOT RUN status had nothing
to compare against. It must land in the NOT RUN ledger with its own reason, leave the join green and
not be counted as run, where the categorisation gate used to exit 0 and read as a passing check. The
instrument is tested the same way: the assertions must reject the report that defect printed.

Runs standalone (stdlib only): python3 scripts/test_preflight_stage_status.py
"""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
RUNNER = REPO_ROOT / "scripts" / "lib" / "stage_runner.sh"

FAILING = "a check that says no"
KILLED = "a worker that is killed"

# The two synthetic stages. `kill -9 $$` removes the stage's own shell, which is exactly what a
# vitest fork or a pytest worker does when it is killed: the runner sees 128+9.
FIXTURE = f"""
set -uo pipefail
STAGE_DIR="$1"
source "{RUNNER}"
run_stage "{FAILING}" bash -c 'echo "the assertion that said no"; exit 1'
run_stage "{KILLED}"  bash -c 'echo "output written before the kill"; kill -9 $$'
join_stages || true
ELAPSED_TOTAL=0
report_times
"""

# What the harness printed BEFORE the status was recorded — the shape this test forbids.
NAIVE_REPORT = f"""
══════ ✗ {FAILING} FAILED — output: ══════
the assertion that said no
══════ end of {FAILING} ══════

══════ ✗ {KILLED} FAILED — output: ══════
output written before the kill
══════ end of {KILLED} ══════
"""

NOT_MEASURED = "a stage with nothing to compare against"

# The third verdict. The stage writes a warning AFTER its reason, the way an interpreter can on its
# way out, so the runner must find the reason by its prefix and not by its being the last line.
NOT_RUN_FIXTURE = f"""
set -uo pipefail
STAGE_DIR="$1"
source "{RUNNER}"
NOT_RUN=()
run_stage "{NOT_MEASURED}" bash -c 'echo "figures of another truth"; echo "NOT RUN — the truth moved"; echo "a warning on the way out" >&2; exit '"$STAGE_NOT_RUN_EXIT"
if join_stages; then echo "join: green"; else echo "join: red"; fi
for item in "${{NOT_RUN[@]}}"; do echo "ledger: $item"; done
echo "counted not run: $STAGES_NOT_RUN"
"""

# A stage that exits 66 WITHOUT its sentence: a wrapped tool can use that status for an error of
# its own, and a green NOT RUN for a real failure would be the fail-open this verdict exists to stop.
BARE_66 = "a stage that exits 66 and says nothing"
BARE_66_FIXTURE = f"""
set -uo pipefail
STAGE_DIR="$1"
source "{RUNNER}"
NOT_RUN=()
run_stage "{BARE_66}" bash -c 'echo "some tool broke"; exit '"$STAGE_NOT_RUN_EXIT"
if join_stages; then echo "join: green"; else echo "join: red"; fi
echo "counted not run: $STAGES_NOT_RUN"
"""

# What the harness printed BEFORE #1319 for that stage: the gate exited 0, and it passed.
NAIVE_NOT_RUN_REPORT = f"""
  ✓ {NOT_MEASURED} (0s)
join: green
counted not run: 0
"""


def _line_for(report: str, stage: str) -> str:
    """The report's verdict line for one stage."""
    for line in report.splitlines():
        if stage in line and "✗" in line:
            return line
    return ""


def check(report: str) -> list[str]:
    """The four assertions of #511, over a report. Returns the failures."""
    bad: list[str] = []
    failing = _line_for(report, FAILING)
    killed = _line_for(report, KILLED)

    if not failing or not killed:
        return [f"no verdict line for {'the failing check' if not failing else 'the killed stage'}"]

    # 1 · the two are reported differently
    if failing.replace(FAILING, "") == killed.replace(KILLED, ""):
        bad.append("a killed stage and a failing check print the same verdict")

    # 2 · only the check that asserted is described as a failing check
    if "FAILED" not in failing:
        bad.append("the check that exited 1 is not described as FAILED")
    if "FAILED" in killed:
        bad.append("the killed stage is described as a failing check")
    if "DIED" not in killed:
        bad.append("the killed stage is not described as having died")
    if "DIED" in failing:
        bad.append("the check that exited 1 is described as having died")

    # 3 · the raw wait status appears for both, and it is the real number
    if not re.search(r"\(exit 1\)", failing):
        bad.append("the failing check's report does not carry `exit 1`")
    if not re.search(r"exit 13[7-9]|exit 1[4-9]\d", killed):
        bad.append("the killed stage's report does not carry a signal status (128+)")

    # 4 · the stage's own output survives on both paths — the reason you read the report at all
    if "the assertion that said no" not in report:
        bad.append("the failing check's output is missing from the report")
    if "output written before the kill" not in report:
        bad.append("the killed stage's output is missing from the report")
    return bad


def check_not_run(report: str) -> list[str]:
    """The assertions of the third verdict (#1319), over a report. Returns the failures."""
    bad: list[str] = []
    if "join: green" not in report:
        bad.append("a stage with nothing to compare against turned the join red")
    if f"ledger: {NOT_MEASURED} — the truth moved" not in report:
        bad.append("the stage is not in the NOT RUN ledger with its own reason")
    if f"✓ {NOT_MEASURED}" in report or f"✗ {NOT_MEASURED}" in report:
        bad.append("the stage is reported as a pass or a fail")
    if "counted not run: 1" not in report:
        bad.append("the tally would count the stage as run")
    return bad


def _report(fixture_text: str) -> str:
    """Run one fixture through the real runner; everything it printed."""
    with tempfile.TemporaryDirectory() as tmp:
        fixture = Path(tmp) / "fixture.sh"
        fixture.write_text(fixture_text)
        stage_dir = Path(tmp) / "stages"
        stage_dir.mkdir()
        run = subprocess.run(
            ["bash", str(fixture), str(stage_dir)],
            check=False,  # the fixture fails on purpose — that IS the measurement
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
            timeout=60,
        )
    return run.stdout + run.stderr


def main() -> int:
    if not RUNNER.is_file():
        print(f"[stage-status] FAIL — {RUNNER.relative_to(REPO_ROOT)} does not exist", file=sys.stderr)
        return 1

    report = _report(FIXTURE)

    failures = check(report)
    if failures:
        print("[stage-status] FAIL — the harness does not separate a death from a refusal:")
        for f in failures:
            print(f"  · {f}")
        print("\n─── the report it produced ───")
        print(report)
        return 1

    # The instrument, tested: the same assertions over the report this replaced.
    not_rejected = not check(NAIVE_REPORT)
    if not_rejected:
        print("[stage-status] FAIL — these assertions also pass on the report they exist to forbid")
        print("  (both stages printed as a bare ✗ FAILED). The test proves nothing as written.")
        return 1

    # The third verdict (#1319), and its instrument tested the same way.
    not_run = _report(NOT_RUN_FIXTURE)
    failures = check_not_run(not_run)
    if failures:
        print("[stage-status] FAIL — a stage with nothing to compare against is not reported NOT RUN:")
        for f in failures:
            print(f"  · {f}")
        print("\n─── the report it produced ───")
        print(not_run)
        return 1
    bare = _report(BARE_66_FIXTURE)
    if "join: red" not in bare or f"✗ {BARE_66} FAILED (exit 66)" not in bare or "counted not run: 0" not in bare:
        print("[stage-status] FAIL — a stage that exits 66 without a NOT RUN line is not a failure:")
        print(bare)
        return 1
    if not check_not_run(NAIVE_NOT_RUN_REPORT):
        print("[stage-status] FAIL — the NOT RUN assertions also pass on the report they exist to forbid")
        print("  (the stage exited 0 and read as a green check). The test proves nothing as written.")
        return 1

    print("[stage-status] OK — a stage that exits 1 reports FAILED (exit 1);")
    print("               a stage that is killed reports DIED (signal, exit 137);")
    print("               both carry their raw wait status and their own output;")
    print("               and these assertions reject the report that could not tell them apart.")
    print("               A stage that exits the reserved status is listed NOT RUN with its own reason,")
    print("               leaves the join green and is not counted as run.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
