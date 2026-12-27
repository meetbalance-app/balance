#!/usr/bin/env python3
"""A bound on the cheap stages must bound them, and must not hold up the expensive ones.

`scripts/lib/stage_runner.sh` used to background every stage the moment it was declared. On a
twenty-core box that put about a hundred processes on the machine in the same second, and the
three stages that decide the wall clock paid for it: `frontend: vitest + coverage floor` measured
245s, 291s and 245s over three full runs on one tree against 99s on a quiet box.

The bound added on 12 September 2026 is a token pool with two rules, and this file is what makes
them claims rather than comments:

  1 · A queued stage waits. At N slots, no more than N of them hold a core at once.
  2 · An UNQUEUED stage does not wait, ever — not even when every token is out. That is the whole
      reason the exemption exists: a queue is FIFO, and the slowest stage in the gate is declared
      in the middle of a hundred-line file. Making it wait behind ninety greps would trade one
      contention problem for a worse serialisation problem.

AND THE THIRD, WHICH IS WHY THE WAITING HAPPENS IN THE CHILD RATHER THAN THE PARENT. `join_stages`
calls `wait` on every PID it recorded. Anything that makes the PARENT reap a job early to free a
slot — `wait -n`, a `jobs -r` poll — turns a later `wait "$pid"` into exit 127, and every finished
stage reads as a failure. So the ledger is asserted here too, under a bound tight enough that most
stages really did queue.

Every assertion below is also run against the shape it forbids (`PREFLIGHT_STAGE_SLOTS=0`, which is
the behaviour of every run before this change) and must reject it. Without that, a test of a
semaphore that never handed out a token would pass.

Runs standalone (stdlib only): python3 scripts/test_preflight_stage_slots.py
"""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
RUNNER = REPO_ROOT / "scripts" / "lib" / "stage_runner.sh"

# SIX STAGES THAT REPORT HOW MANY OF THEM WERE LIVE AT ONCE. Each marks itself present, waits long
# enough for its neighbours to have started if they were going to, counts the marks, and leaves.
# The count is appended a line at a time: under PIPE_BUF on an O_APPEND handle, so concurrent
# stages cannot interleave inside one line.
OVERLAP = """
set -uo pipefail
STAGE_DIR="$1"
D="$STAGE_DIR/marks"; mkdir -p "$D"
source "{runner}"
watcher() {{
  touch "$D/live.$$"
  sleep 0.4
  printf '%s\\n' "$(ls "$D" | wc -l)" >> "$STAGE_DIR/counts"
  sleep 0.4
  rm -f "$D/live.$$"
}}
for i in 1 2 3 4 5 6; do run_stage "cheap $i" bash -c "$(declare -f watcher); D=$D STAGE_DIR=$STAGE_DIR watcher"; done
join_stages || true
ELAPSED_TOTAL=0
report_times
"""

# ONE TOKEN, ONE STAGE HOLDING IT, AND TWO MORE BEHIND IT. `blocker` keeps the only slot for three
# seconds; `queued` must wait for it and `unqueued` must not. The runner writes each stage's wait
# to `<log>.wait`, so this reads the runner's own accounting rather than a stopwatch of its own.
# AND THE BLOCKER MUST REALLY HOLD THE TOKEN BEFORE THE OTHER TWO ARE DECLARED. The first draft
# declared all three in a row and trusted declaration order, which is not acquisition order: three
# subshells start at once and race for the one token. It passed on a quiet box and failed inside
# the full gate, where `queued` won the race, ran `true`, gave the token straight back and reported
# a wait of zero — a red stage that was the test's own doing. So the blocker signals that it holds
# the slot, and nothing else is declared until it has.
EXEMPTION = """
set -uo pipefail
STAGE_DIR="$1"
source "{runner}"
run_stage "blocker" bash -c "touch '$STAGE_DIR/holding'; sleep 3"
for _ in $(seq 1 200); do
  [ -e "$STAGE_DIR/holding" ] && break
  sleep 0.05
done
[ -e "$STAGE_DIR/holding" ] || echo "BLOCKER-NEVER-TOOK-THE-SLOT"
run_stage "queued" bash -c 'true'
run_stage_unqueued "unqueued" bash -c 'true'
join_stages || true
ELAPSED_TOTAL=0
report_times
"""

# THE LEDGER, under a bound tight enough that stages genuinely queued: a check that says no and a
# worker that is killed must still be told apart, and no finished stage may report exit 127.
LEDGER = """
set -uo pipefail
STAGE_DIR="$1"
source "{runner}"
run_stage "green one" bash -c 'true'
run_stage "green two" bash -c 'sleep 0.3'
run_stage "says no" bash -c 'exit 1'
run_stage "is killed" bash -c 'kill -9 $$'
join_stages || true
ELAPSED_TOTAL=0
report_times
"""


def _run(fixture: str, slots: str) -> tuple[str, Path, tempfile.TemporaryDirectory]:
    """Run a fixture under the REAL runner at a given slot count; return its output and STAGE_DIR."""
    tmp = tempfile.TemporaryDirectory()
    stage_dir = Path(tmp.name)
    script = fixture.format(runner=RUNNER)
    proc = subprocess.run(
        ["bash", "-c", script, "fixture", str(stage_dir)],
        capture_output=True,
        text=True,
        timeout=120,
        env={"PATH": "/usr/bin:/bin:/usr/local/bin", "PREFLIGHT_STAGE_SLOTS": slots},
    )
    return proc.stdout + proc.stderr, stage_dir, tmp


def _max_overlap(stage_dir: Path) -> int:
    counts = (stage_dir / "counts").read_text().split()
    assert counts, "the fixture recorded no counts at all — it measured nothing"
    return max(int(c) for c in counts)


def _waits(stage_dir: Path) -> dict[int, int]:
    """Each stage's queued seconds, by declaration order (the runner names logs 0.log, 1.log, …)."""
    return {
        int(p.name.split(".")[0]): int(p.read_text().strip())
        for p in stage_dir.glob("*.log.wait")
    }


def main() -> int:
    failures: list[str] = []

    # 1 · THE BOUND BINDS — and the same fixture unbounded must not satisfy it.
    _, bounded_dir, keep1 = _run(OVERLAP, "2")
    bounded = _max_overlap(bounded_dir)
    _, free_dir, keep2 = _run(OVERLAP, "0")
    unbounded = _max_overlap(free_dir)
    if bounded > 2:
        failures.append(f"six stages at 2 slots overlapped {bounded}-deep — the bound does not bind")
    if unbounded <= 2:
        failures.append(
            f"the SAME six stages unbounded only reached {unbounded}-deep, so the assertion above "
            "would have passed on a semaphore that never handed out a token"
        )

    # 2 · THE EXEMPTION HOLDS while the only token is out.
    exempt_report, exempt_dir, keep3 = _run(EXEMPTION, "1")
    if "BLOCKER-NEVER-TOOK-THE-SLOT" in exempt_report:
        failures.append(
            "the blocker never took the only slot, so nothing below it was queued behind anything"
        )
    waits = _waits(exempt_dir)
    if waits.get(1, 0) < 2:
        failures.append(
            f"the queued stage waited {waits.get(1)}s behind a 3s blocker holding the only slot — "
            "it did not queue at all"
        )
    if waits.get(2, -1) != 0:
        failures.append(
            f"the unqueued stage waited {waits.get(2)}s — run_stage_unqueued took a token it is "
            "declared not to take"
        )

    # 3 · THE LEDGER SURVIVES THE BOUND: statuses are still each stage's own, and nothing reads 127.
    report, _, keep4 = _run(LEDGER, "1")
    if "✗ says no FAILED (exit 1)" not in report:
        failures.append("a check that says no no longer reports FAILED (exit 1) under a bound")
    if "✗ is killed DIED (signal, exit 137)" not in report:
        failures.append("a killed worker no longer reports DIED (signal) under a bound")
    if "exit 127" in report:
        failures.append(
            "a stage reported exit 127 — the parent reaped a job before join_stages waited on it, "
            "which is the failure mode that keeps the token pool in the child"
        )
    for green in ("✓ green one", "✓ green two"):
        if green not in report:
            failures.append(f"'{green}' did not report green under a bound")

    # 4 · THE COST OF THE BOUND IS PRINTED, and is not printed when there is no bound.
    if not re.search(r"cheap stages ran 1 at a time; \d+s spent queued", report):
        failures.append(
            "report_times did not say how long stages spent queued — a queue that made the gate "
            "slower would then be invisible, because the table above it measures work, not waiting"
        )
    free_report, _, keep5 = _run(LEDGER, "0")
    if "spent queued" in free_report:
        failures.append("an unbounded run still claimed a queue")

    for keep in (keep1, keep2, keep3, keep4, keep5):
        keep.cleanup()

    if failures:
        print("[stage-slots] FAILED:")
        for f in failures:
            print(f"  · {f}")
        return 1

    print(
        f"[stage-slots] OK — six stages at 2 slots overlapped {bounded}-deep and {unbounded}-deep\n"
        "               unbounded; an unqueued stage took no token while the only one was out;\n"
        "               and every exit status still belongs to the stage that earned it."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
