#!/usr/bin/env python3
"""Ratchet the coverage floors so they can only **rise** (ADR-0008, #173).

The floors — backend ``fail_under`` in ``backend/pyproject.toml [tool.coverage.report]`` and the
four vitest ``thresholds`` in ``frontend/vitest.config.mts`` — are the coverage ratchet, but until
now nothing stopped a PR from silently lowering the numbers themselves: such a change passed CI
cleanly. This mirrors ``check_mypy_overrides.py``: an exact-match pin that fails in BOTH
directions, so every floor change is a deliberate, reviewed edit here too.

* parsed **<** pinned → FAIL: a floor was lowered (the thing ADR-0008 forbids).
* parsed **>** pinned → FAIL: coverage climbed and the floor was raised — lock it in by raising
  the pin in the SAME change (the ratchet only moves up).
* parsed **==** pinned → pass.

AND A FLOOR SITS NEAR THE METER (#1368). An exact pin cannot tell a floor that sits just under the
measurement from one forty points below it — the frontend floors were 25/20/19/25 against a
measured 64/59/55/65, and the backend 71 against 76, so the ratchet held numbers that no
regression would ever reach. A floor more than ``MAX_GAP`` points under the measurement fails.

AND WHAT IS MEASURED IS PINNED TOO (#1995). A floor holds a percentage of something, and the
something was free: an ``omit`` of the services in ``[tool.coverage.run]``, or ``src/components/**``
added to vitest's ``coverage.exclude``, moved the denominator while every pin stayed green. Which
files and lines count — the backend's ``source``, ``include`` and ``omit`` (run and report) and its
excluded lines, the frontend's ``coverage.include`` and ``coverage.exclude`` — is held exactly, in
both directions, as the floors are: a change is a deliberate edit of the pin here, in the same change.
The command lines that run the meters count too (#2111): every ``--cov`` in ``ci.yml`` and the
preflight must name the pinned source, and a ``--cov-config`` or a vitest ``--coverage.include`` or
``--coverage.exclude`` there is refused.

THE MEASUREMENT IS THE CI RUN'S OWN (#1593). It used to be a number written into this script, and
within a day the check was green while CI measured 6 to 9 points over every floor: a figure copied
in by hand goes stale with the next merge. The two CI jobs that hold a floor now hand this check
the figure they just produced — ``backend`` its combined total (``--backend-measured``, from
``coverage report --format=total``), ``frontend`` its merged ``json-summary`` report
(``--vitest-summary``) — and upload it first, so the change that raises a floor reads the number
from the run. Without either argument (the preflight, the repo-checks job) only the pins are held,
and the run says what it did not measure.

Stdlib only (``tomllib``, Python 3.11+) so it runs in the release preflight and in CI next to the
other repo-hygiene checks.

Usage:
  python3 scripts/check_coverage_floor.py                            # the pins only
  python3 scripts/check_coverage_floor.py --backend-measured 80.43   # + backend near that total
  python3 scripts/check_coverage_floor.py --vitest-summary frontend/coverage/coverage-summary.json
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PYPROJECT = REPO_ROOT / "backend" / "pyproject.toml"
VITEST_CONFIG = REPO_ROOT / "frontend" / "vitest.config.mts"
# The command lines that run the meters: their flags set the scope as much as the config does (#2111).
CI_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"
PREFLIGHT = REPO_ROOT / "scripts" / "release_preflight.sh"
FRONTEND_PACKAGE = REPO_ROOT / "frontend" / "package.json"

# Pinned floors. Edit ONLY upward, in lockstep with the matching floor in the config it mirrors.
# Raised 66 → 69 on 2026-08-17: measured 69.80% / 70.03% across two full runs (1639 tests), so the
# old floor sat nearly four points below actual and had stopped catching anything — which is how
# push_notifications.py reached zero coverage without a gate objecting (#294).
# Raised 69 → 70 on 2026-08-18: measured 70.13% (1685 tests) once #410's card blocks landed.
# Raised 70 → 71 on 2026-09-06: measured 71.95% (2242 tests). The floor sits just under the
# measured actual, as every rung before it did — a floor four points below the real number
# stops catching the regression it exists for, which is how the push service reached zero
# coverage without any gate objecting.
# Raised 71 → 74 on 2026-09-24 (#1368): measured 76.00% (3,266 tests); five points under had
# stopped catching anything, the same drift the rungs above describe.
# Raised 74 → 85 on 2026-09-26 (#1593): greenlet traced, CI measures 85.99% (local 86.11%).
# Raised 88 → 90 on 2026-10-02 (#1392): CI measured 90.35% after scenario planning was taken out.
# Raised 90 → 91 on 2026-10-06 (stop 16, #2180): CI measured 92.08% with the stop's tests.
# Raised 91 → 92 on 2026-11-23: the nightly CI run measured 93.11%.
EXPECTED_BACKEND_FAIL_UNDER = 92
# branches/functions re-baselined 2026-07-24 (owner-approved) for Vitest 4's AST-aware
# v8 remapping — a meter change, not a coverage drop; see the vitest.config.mts rationale.
# Raised 2026-09-24 (#1368) to just under that day's merged measurement, 64.64 / 59.78 / 55.73 /
# 65.90; see vitest.config.mts. Raised 2026-09-26 (#1593) to the whole number under CI's merged
# measurement, 70.15 / 66.09 / 62.21 / 71.46. Branches raised 68 → 69 on 2026-09-30 (#1814): CI
# measured 73.45 / 70.04 / 65.35 / 74.84, and 68 sat 2.04 under its figure. Statements, branches and
# functions raised 2026-10-02 (#1392): CI measured 75.27 / 72.09 / 67.47 / 76.71 after scenario
# planning, code few tests reached, was taken out. Lines raised 75 → 77 on 2026-10-03 (#1850): CI
# measured 77.15 once the screens' own sums moved to minor units and to the server. Statements,
# branches and functions raised 2026-10-05 (stop 12): CI measured 77.47 / 74.80 / 69.42.
# Lines raised 77 → 79 on 2026-10-06 (stop 13): CI measured 79.16. Statements, functions and lines
# raised 2026-11-22: the weekly full run measured 79.99 / 72.11 / 81.52.
EXPECTED_VITEST_THRESHOLDS = {"statements": 79, "branches": 76, "functions": 72, "lines": 81}

# WHAT EACH METER COUNTS (#1995), pinned exactly; a key the config does not set is None.
EXPECTED_BACKEND_MEASURED: dict[str, object] = {
    "run.source": ["app"],
    "run.include": None,
    "run.omit": None,
    "report.include": None,
    "report.omit": None,
    "report.exclude_lines": None,
    "report.exclude_also": None,
}
EXPECTED_VITEST_MEASURED: dict[str, list[str]] = {
    "include": ["src/**/*.{ts,tsx}"],
    "exclude": [
        "...coverageConfigDefaults.exclude",
        "src/**/*.test.{ts,tsx}",
        "src/**/*.spec.{ts,tsx}",
        "src/**/*.d.ts",
        "src/test/**",
    ],
}

# How far under the CI run's own measurement a floor may sit: 2, so a floor three points under is
# red (#1593). The measurement itself is an argument, never a constant here.
MAX_GAP = 2

# `--cov=X` or `--cov X` (a bare `--cov` takes the config's source), never `--cov-report` and kin.
_COV_FLAG = re.compile(r"(?<![\w-])--cov(?:=(?P<eq>[^\s\"']*)|[ \t]+(?P<sp>[^\s\"'-][^\s\"']*)|(?=[\s\"']|$))", re.M)
_SCOPE_OVERRIDE = re.compile(r"(?<![\w-])(?:--cov-config|--coverage\.(?:include|exclude))\b")

_THRESHOLD_RX = re.compile(r"^\s*(statements|branches|functions|lines)\s*:\s*(\d+)\s*,?\s*$")


def _backend_fail_under() -> int:
    data = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    value = data.get("tool", {}).get("coverage", {}).get("report", {}).get("fail_under")
    if not isinstance(value, int):
        raise ValueError(f"no integer fail_under found in {PYPROJECT}")
    return value


def _vitest_thresholds() -> dict[str, int]:
    """Parse the four global thresholds from the vitest config.

    Scans the WHOLE file for the four keys rather than trusting the first ``thresholds: {`` block:
    Vitest also accepts per-glob threshold sub-blocks, so a block placed above the global keys
    would otherwise be read as if it were the floor — the ratchet would then pin numbers nothing
    enforces. Any duplicate key is an error rather than a silent last-wins, because with more than
    one candidate this parser cannot know which one the runner uses.
    """
    found: dict[str, int] = {}
    # ONLY LIVE CONFIG (#1368): a `/* … */` block or a `//` line that still spells a threshold is
    # not what the runner enforces, and it was read as if it were.
    source = re.sub(r"/\*.*?\*/", "", VITEST_CONFIG.read_text(encoding="utf-8"), flags=re.S)
    for line in source.splitlines():
        m = _THRESHOLD_RX.match(line.split("//", 1)[0])
        if not m:
            continue
        key, value = m.group(1), int(m.group(2))
        # ANY duplicate, equal or not (#1368): two equal keys still mean two candidates, and the
        # next edit to one of them makes this parser guess.
        if key in found:
            raise ValueError(
                f"{VITEST_CONFIG} declares '{key}' more than once ({found[key]} and {value}) — "
                f"this ratchet cannot tell which is the enforced global floor. Keep one."
            )
        found[key] = value
    if set(found) != set(EXPECTED_VITEST_THRESHOLDS):
        raise ValueError(
            f"could not parse all four vitest thresholds from {VITEST_CONFIG} (got {sorted(found)})"
        )
    return found


def _backend_measured_set() -> dict[str, object]:
    """The keys of ``[tool.coverage]`` that decide which files and lines the backend meter counts."""
    coverage = tomllib.loads(PYPROJECT.read_text(encoding="utf-8")).get("tool", {}).get("coverage", {})
    found: dict[str, object] = {}
    for key in EXPECTED_BACKEND_MEASURED:
        section, name = key.split(".", 1)
        found[key] = coverage.get(section, {}).get(name)
    return found


def _command_line_scope() -> list[str]:
    """What the command lines that run the meters do to their scope: every `--cov` value other than
    the pinned source, a file that sets no `--cov` at all, and any `--cov-config` or vitest
    `--coverage.include`/`--coverage.exclude` override."""
    source = EXPECTED_BACKEND_MEASURED["run.source"]
    problems: list[str] = []
    for path in (CI_WORKFLOW, PREFLIGHT, FRONTEND_PACKAGE):
        code = "\n".join(line for line in path.read_text(encoding="utf-8").splitlines() if not line.lstrip().startswith("#"))
        name = path.name
        flags = list(_COV_FLAG.finditer(code))
        if path is not FRONTEND_PACKAGE and not flags:
            problems.append(f"{name} runs the backend meter with no --cov: this check no longer reads its scope")
        for m in flags:
            value = m.group("eq") if m.group("eq") is not None else m.group("sp")
            if value is not None and [value] != source:
                problems.append(f"{name} measures --cov={value}, not the pinned source {source}")
        problems += [f"{name} overrides the meter's scope with {m.group(0)}" for m in _SCOPE_OVERRIDE.finditer(code)]
    return problems


def _code(source: str) -> str:
    """TypeScript without its comments, strings kept whole: a glob such as ``src/**/*.ts`` holds
    what a comment-stripping regex reads as the start and end of a block comment."""
    out: list[str] = []
    i, quote = 0, ""
    while i < len(source):
        ch = source[i]
        if quote:
            out.append(source[i : i + 2] if ch == "\\" else ch)
            i += 2 if ch == "\\" else 1
            quote = "" if ch == quote else quote
            continue
        if source.startswith("//", i):
            i = source.find("\n", i) if "\n" in source[i:] else len(source)
            continue
        if source.startswith("/*", i):
            i = source.find("*/", i + 2) + 2 if "*/" in source[i + 2 :] else len(source)
            continue
        quote = ch if ch in "\"'`" else ""
        out.append(ch)
        i += 1
    return "".join(out)


def _vitest_measured_set() -> dict[str, list[str]]:
    """``coverage.include`` and ``coverage.exclude`` of the vitest config, each entry a string or a
    spread (``...coverageConfigDefaults.exclude``), read from live config only."""
    source = _code(VITEST_CONFIG.read_text(encoding="utf-8"))
    start = re.search(r"\bcoverage\s*:\s*\{", source)
    if not start:
        raise ValueError(f"no coverage block in {VITEST_CONFIG}")
    depth, end = 0, start.end() - 1
    for end in range(start.end() - 1, len(source)):
        depth += {"{": 1, "}": -1}.get(source[end], 0)
        if depth == 0:
            break
    found: dict[str, list[str]] = {}
    for m in re.finditer(r"^\s*(include|exclude)\s*:\s*\[(.*?)\]", source[start.end() : end], re.S | re.M):
        if m.group(1) in found:
            raise ValueError(f"{VITEST_CONFIG} declares coverage.{m.group(1)} more than once")
        entries = re.findall(r"\"([^\"]*)\"|'([^']*)'|(\.\.\.[\w.]+)", m.group(2))
        found[m.group(1)] = [a or b or c for a, b, c in entries]
    return {key: found.get(key, []) for key in EXPECTED_VITEST_MEASURED}


def _percent(value: str | float) -> float:
    """A measured coverage figure: a finite number from 0 to 100, or refused."""
    number = float(value)
    if not math.isfinite(number) or not 0 <= number <= 100:
        raise ValueError(f"{value!r} is not a coverage percentage")
    return number


def _vitest_measured(path: Path) -> dict[str, float]:
    """The four totals of vitest's ``json-summary`` report, from its ``total`` entry."""
    data = json.loads(path.read_text(encoding="utf-8"))
    total = data.get("total") if isinstance(data, dict) else None
    measured: dict[str, float] = {}
    for key in EXPECTED_VITEST_THRESHOLDS:
        entry = total.get(key) if isinstance(total, dict) else None
        pct = entry.get("pct") if isinstance(entry, dict) else None
        # istanbul writes "Unknown" for a total it counted nothing in; a bool is an int to Python.
        if isinstance(pct, bool) or not isinstance(pct, int | float):
            raise ValueError(f"{path} holds no measured total for '{key}' (got {pct!r})")
        measured[key] = _percent(pct)
    return measured


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Coverage floors only rise, and sit near the measurement CI hands in."
    )
    parser.add_argument(
        "--backend-measured", type=_percent, metavar="PERCENT",
        help="this CI run's combined backend total (coverage report --format=total)",
    )
    parser.add_argument(
        "--vitest-summary", type=Path, metavar="FILE",
        help="this CI run's merged vitest json-summary report (coverage-summary.json)",
    )
    args = parser.parse_args(argv)

    errors: list[str] = []
    try:
        backend = _backend_fail_under()
        vitest = _vitest_thresholds()
        vitest_measured = _vitest_measured(args.vitest_summary) if args.vitest_summary else None
        counted = [
            *((f"backend [tool.coverage.{k}]", now, EXPECTED_BACKEND_MEASURED[k]) for k, now in _backend_measured_set().items()),
            *((f"vitest coverage.{k}", now, EXPECTED_VITEST_MEASURED[k]) for k, now in _vitest_measured_set().items()),
        ]
        command_lines = _command_line_scope()
    except (OSError, ValueError) as exc:
        print(f"coverage-floor ratchet FAILED — {exc}")
        return 1

    def compare(label: str, actual: int, pinned: int) -> None:
        if actual < pinned:
            errors.append(
                f"{label} was LOWERED to {actual} (pinned {pinned}). Floors only rise (ADR-0008) — "
                f"restore the floor; never lower one to make a run pass."
            )
        elif actual > pinned:
            errors.append(
                f"{label} rose to {actual} (pinned {pinned}). Nice — lock it in by raising the pin "
                f"in scripts/check_coverage_floor.py in the same change."
            )

    def near(label: str, floor: int, measured: float) -> None:
        if measured - floor > MAX_GAP:
            errors.append(
                f"{label} {floor} sits {measured - floor:.2f} points under this run's measurement "
                f"({measured}) — more than {MAX_GAP}. Raise the floor to just under the meter, and "
                f"its pin with it (ADR-0008); a floor far below the meter catches no regression."
            )

    compare("backend fail_under", backend, EXPECTED_BACKEND_FAIL_UNDER)
    if args.backend_measured is not None:
        near("backend fail_under", backend, args.backend_measured)
    for key in sorted(EXPECTED_VITEST_THRESHOLDS):
        compare(f"vitest thresholds.{key}", vitest[key], EXPECTED_VITEST_THRESHOLDS[key])
        if vitest_measured is not None:
            near(f"vitest thresholds.{key}", vitest[key], vitest_measured[key])

    for label, now, pinned in counted:
        if now != pinned:
            errors.append(
                f"{label} is {now!r}, pinned {pinned!r}: what the meter counts changed, and a floor "
                f"over another set of files is another floor. If it must change, pin it in "
                f"scripts/check_coverage_floor.py in the same change and say why."
            )

    errors += [
        f"{problem}: a floor over another set of files is another floor (#2111). The scope lives in "
        f"backend/pyproject.toml and frontend/vitest.config.mts, pinned here."
        for problem in command_lines
    ]

    if errors:
        print("coverage-floor ratchet FAILED:")
        for err in errors:
            print(f"  - {err}")
        return 1

    print(
        f"coverage-floor ratchet passed (backend fail_under {backend}; vitest "
        + ", ".join(f"{k} {v}" for k, v in sorted(vitest.items()))
        + ")."
    )
    unmeasured = [
        name
        for name, figure in (("backend", args.backend_measured), ("vitest", vitest_measured))
        if figure is None
    ]
    if unmeasured:
        print(
            f"NOT MEASURED here: how far the {' and '.join(unmeasured)} floors sit under the "
            "meter. CI's `backend` and `frontend-tests` jobs hold that against their own run's figure."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
