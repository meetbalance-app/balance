#!/usr/bin/env python3
"""A verdict about its own verdict is not news (#681).

`check_ci_health.py` reads every workflow's latest run and fails when one is red. For every
workflow but one, that reading is independent evidence. For ITSELF it is not: its own conclusion
is what this script produced yesterday, so a red reproduces itself forever. It did — 15 consecutive
red days from a single Link-check hiccup on 2026-08-12, every run naming nothing but the run before
it, with a push alert on each.

The exemption has to be exactly the restatement and nothing wider, or the sweep stops reporting the
days it genuinely breaks. A report naming a sibling as well is a restatement too: the sweep reads
every subject of it again, and counting it kept the sweep red a day past the last red it named
(7 November 2026). That is what these assertions pin: a run that failed on its report alone is
exempt; a crash, an empty log, and a run where a step beside the report failed are not.

Runs standalone (stdlib only): python3 scripts/test_ci_health_self_reference.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from check_ci_health import POLICY, report_subjects, restates_itself

SELF = "ci-health.yml"

# What `gh run view --log-failed` actually returns: every line carries a job/step/timestamp prefix.
PREFIX = "CI health sweep\tUNKNOWN STEP\t2026-08-27T16:33:36.3824681Z "

THE_LOOP = PREFIX + """  ✗ CI health check FAILED — a CI gate on the default branch is red/absent:
""" + PREFIX + """      • ci-health.yml: latest run on main = failure — https://github.com/x/y/actions/runs/1
""" + PREFIX + """      • ci-health.yml: latest run on main = failure — https://github.com/x/y/actions/runs/1
"""

A_REAL_RED = THE_LOOP + PREFIX + """      • docs.yml: latest run on main = failure — https://github.com/x/y/actions/runs/2
"""

NOT_A_WORKFLOW = PREFIX + """  ✗ CI health check FAILED:
""" + PREFIX + """      • branch ruleset: no required-status-checks rule enforced on main
"""

A_CRASH = PREFIX + "##[error]The operation was canceled.\n"

# A step that died without a report, as the merged-unclosed sweep did on 25 September 2026.
DIED = (
    PREFIX + "RuntimeError: gh pr diff 1522 failed\n"
    + PREFIX + "##[error]Process completed with exit code 1.\n"
)

# The loop as a real run leaves it: the step that printed the report ends red too.
THE_LOOP_RED = THE_LOOP + PREFIX + "##[error]Process completed with exit code 1.\n"

# The report red, and a step beside it red as well: the merged-unclosed sweep crashing after it.
REPORT_AND_A_STEP_DIED = THE_LOOP_RED + DIED

CASES: list[tuple[str, str, bool]] = [
    ("the loop: every finding is about this workflow", THE_LOOP, True),
    ("a real red beside the loop, judged again by this run", A_REAL_RED, True),
    ("a finding that is not a workflow at all, judged again by this run", NOT_A_WORKFLOW, True),
    ("the report and a step beside it that died", REPORT_AND_A_STEP_DIED, False),
    ("a crash with no report", A_CRASH, False),
    ("an empty log", "", False),
    ("the loop as a real run leaves it, its step red", THE_LOOP_RED, True),
    ("a step that died without a report", DIED, False),
]


def main() -> int:
    bad: list[str] = []

    for label, log, expected in CASES:
        exempt = restates_itself(log, SELF)
        if exempt != expected:
            bad.append(f"{label}: exempted={exempt}, expected {expected} (subjects={report_subjects(log)!r})")

    # The flag exists on exactly one policy entry. A second one would mean another workflow had
    # been granted the right to ignore its own redness, which is not what this is for.
    flagged = sorted(wf for wf, pol in POLICY.items() if pol.get("self_report"))
    if flagged != [SELF]:
        bad.append(f"self_report is set on {flagged}, expected only [{SELF!r}]")

    # And the exemption must not reach the things that measure whether it still RUNS.
    pol = POLICY[SELF]
    if not pol.get("stale_days"):
        bad.append("ci-health.yml lost its stale_days — a sweep that stopped running must still fail")

    if bad:
        print("[ci-health-self] FAIL:")
        for line in bad:
            print(f"  · {line}")
        return 1

    print(f"[ci-health-self] OK — {len(CASES)} case(s): a run of {SELF} red on its report alone is")
    print("                 exempt; a crash, an empty log and a step beside the report that died")
    print("                 are not. The flag sits on one workflow and staleness still bites.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
