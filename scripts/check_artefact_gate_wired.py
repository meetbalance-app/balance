#!/usr/bin/env python3
"""The check that opens the PDF bytes is wired after a build, in a job a merge waits on.

`frontend/src/lib/report-pdf-artefact.test.ts` is the one check in this repo that opens the file
the reader receives. It is excluded from `npm run test` on purpose (it needs a browser and a built
stylesheet), so its whole reach is the `Artefact check` step of the `frontend-static` job in ci.yml,
after `Build`. Comment that invocation out, move it above Build, move it into a job no required
check waits on, drop it from the artefact config, or drop the exclude that keeps it out of the
fast loop, and the exported PDF goes unmeasured while every gate stays green. This reads that
wiring; `--self-test` proves it can say no.

A JOB A REQUIRED CHECK WAITS ON COUNTS AS GATING — since 14 September 2026, when the frontend job
was split for speed and the build moved beside the test shards. `frontend` (the required name)
lists `frontend-static` (`frontend-build` until #2297) in `needs:` and fails itself when that job did not succeed, so a red
artefact still blocks a merge; this reads the `needs:` line of every required job to know it.

Runs standalone (stdlib only): python3 scripts/check_artefact_gate_wired.py [--self-test]
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CI = ROOT / ".github" / "workflows" / "ci.yml"
MAIN_CFG = ROOT / "frontend" / "vitest.config.mts"
ARTEFACT_CFG = ROOT / "frontend" / "vitest.artefact.config.mts"
# The one test that opens the bytes. Other tests may share the artefact tier (they need the same
# browser and build); this one must be in it.
ARTEFACT_TEST = "src/lib/report-pdf-artefact.test.ts"

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_ci_health import EXPECTED_REQUIRED_CHECKS
from check_ci_shards import gates_a_change

# Uncommented lines only: a `#` in front of the invocation is the quietest way to switch it off.
BUILD = re.compile(r"^[ \t]*npm run build[ \t]*$", re.M)
ARTEFACT = re.compile(r"^[ \t]*npx vitest run -c vitest\.artefact\.config\.mts[ \t]*$", re.M)
# A job is a key at indent 2 under `jobs:`; a job-level `name:` (indent 4) overrides the key as the
# check name the ruleset sees. Steps sit deeper (`      - name:`), so neither pattern reaches them.
JOB_KEY = re.compile(r"^  ([A-Za-z0-9_-]+):[ \t]*$", re.M)
JOB_NAME = re.compile(r"^    name:[ \t]*(.+?)[ \t]*$", re.M)
# The `include:` / `exclude:` arrays at the `test:` level of a vitest config (indent 4, prettier's).
INCLUDE = re.compile(r"^    include:\s*\[([^\]]*)\]", re.M)
EXCLUDE = re.compile(r"^    exclude:\s*\[([^\]]*)\]", re.M)
QUOTED = re.compile(r'"([^"]+)"')


def jobs(ci: str) -> dict[str, str]:
    """Job key -> that job's text."""
    _, sep, body = ci.partition("\njobs:\n")
    if not sep:
        return {}
    out: dict[str, str] = {}
    for part in re.split(r"^(?=  [A-Za-z0-9_-]+:[ \t]*$)", body, flags=re.M):
        m = JOB_KEY.match(part)
        if m:
            out[m.group(1)] = part
    return out


def check_name(key: str, text: str) -> str:
    m = JOB_NAME.search(text)
    return m.group(1).strip("'\"") if m else key


NEEDS = re.compile(r"^    needs:[ \t]*\[([^\]]*)\]", re.M)


def gating_jobs(all_jobs: dict[str, str], required: frozenset[str]) -> set[str]:
    """Job keys a merge waits on: the required checks, and every job one of them `needs:`."""
    out: set[str] = set()
    for key, text in all_jobs.items():
        if check_name(key, text) in required:
            out.add(key)
            m = NEEDS.search(text)
            if m:
                out.update(part.strip().strip("'\"") for part in m.group(1).split(",") if part.strip())
    return out


def findings(ci: str, main_cfg: str, artefact_cfg: str, required: frozenset[str]) -> list[str]:
    out: list[str] = []
    all_jobs = jobs(ci)
    gating = gating_jobs(all_jobs, required)
    hits = [(key, text) for key, text in all_jobs.items() if ARTEFACT.search(text)]
    if not hits:
        out.append(
            "ci.yml: no job runs `npx vitest run -c vitest.artefact.config.mts` on an uncommented "
            "line — the exported PDF is measured nowhere"
        )
    for key, text in hits:
        first = ARTEFACT.search(text)
        assert first is not None
        builds = [m.start() for m in BUILD.finditer(text)]
        if not builds or min(builds) > first.start():
            out.append(
                f"ci.yml job `{key}`: the artefact step runs before (or without) `npm run build` "
                "— assertBuildPresent() would fail for the wrong reason"
            )
        # Weekly and by hand only since 6 November 2026 (the owner): then the weekly run's own
        # conclusion, which ci-health reads, is what a red artefact turns red, not a merge.
        if gates_a_change(ci) and key not in gating:
            out.append(
                f"ci.yml job `{key}` (check name `{check_name(key, text)}`) is neither in "
                "check_ci_health.EXPECTED_REQUIRED_CHECKS nor in the `needs:` of a job that is "
                "— a red artefact would not block a merge"
            )
    inc = INCLUDE.search(artefact_cfg)
    included = QUOTED.findall(inc.group(1)) if inc else []
    if ARTEFACT_TEST not in included:
        out.append(
            f"vitest.artefact.config.mts includes {included}, not {ARTEFACT_TEST} — the step "
            "runs and opens no PDF"
        )
    exc = EXCLUDE.search(main_cfg)
    excluded = QUOTED.findall(exc.group(1)) if exc else []
    for path in included:
        if not (ROOT / "frontend" / path).is_file():
            out.append(f"{path} is included by the artefact config but is not in the tree")
        if path not in excluded:
            out.append(
                f"{path} is not in the test.exclude of vitest.config.mts — it would run in the "
                "fast loop, without a build, and its verdict there means nothing"
            )
    return out


def _self_test() -> int:
    """The gate can fail: six ways the reach breaks, in memory, each one red; the tree, green."""
    ci, main_cfg, art = CI.read_text(), MAIN_CFG.read_text(), ARTEFACT_CFG.read_text()
    req = EXPECTED_REQUIRED_CHECKS
    line = "          npx vitest run -c vitest.artefact.config.mts\n"
    build = ci[ci.index("      - name: Build\n") : ci.index("      - name: Artefact check")]
    step = ci[ci.index("      - name: Artefact check") : ci.index("\n  frontend:\n")]
    base = (ci, main_cfg, art, req)
    cases: list[tuple[str, tuple[str, str, str, frozenset[str]], bool]] = [
        ("the tree as it stands", base, False),
        ("the invocation line deleted", (ci.replace(line, ""), main_cfg, art, req), True),
        (
            "the invocation commented out",
            (ci.replace(line, "          # " + line.lstrip()), main_cfg, art, req),
            True,
        ),
        (
            "the artefact step above Build",
            (ci.replace(build + step, step + build), main_cfg, art, req),
            True,
        ),
        *([("the job no longer a required check", (ci, main_cfg, art, req - {"frontend"}), True)]
          if gates_a_change(ci) else []),
        (
            "the exclude dropped from vitest.config.mts",
            (ci, main_cfg.replace(f'      "{ARTEFACT_TEST}",\n', ""), art, req),
            True,
        ),
        (
            "the bytes check dropped from the artefact config",
            (ci, main_cfg, re.sub(rf'"{re.escape(ARTEFACT_TEST)}",? ?', "", art), req),
            True,
        ),
    ]
    failed: list[str] = []
    for name, args, expect_red in cases:
        # A mutation that finds no anchor leaves the text as it stands, and "as it stands" is green:
        # that is a self-test passing by measuring nothing, so it is reported as its own failure.
        if expect_red and args == base:
            failed.append(f"{name}: the mutation changed nothing — its anchor has moved")
            print(f"  FAIL  {name}")
            continue
        found = findings(*args)
        if bool(found) != expect_red:
            failed.append(f"{name}: expected {'red' if expect_red else 'green'}, got {found}")
            print(f"  FAIL  {name}")
        else:
            print(f"  ok    {name}")
    if failed:
        print(f"\n[artefact-wired] self-test FAILED — {len(failed)} case(s):")
        for item in failed:
            print(f"  {item}")
        return 1
    print(
        f"\n[artefact-wired] self-test OK — {len(cases) - 1} broken wirings refused, "
        "the tree accepted"
    )
    return 0


def main() -> int:
    if "--self-test" in sys.argv[1:]:
        return _self_test()
    bad = findings(
        CI.read_text(), MAIN_CFG.read_text(), ARTEFACT_CFG.read_text(), EXPECTED_REQUIRED_CHECKS
    )
    print(
        "[artefact-wired] NOT COVERED: this reads the workflow TEXT, not a run — whether the "
        "ruleset is active is check_ci_health's ruleset check at push time; whether the step "
        "measured anything is the artefact test's own assertBuildPresent()."
    )
    if bad:
        print("[artefact-wired] FAIL — the PDF artefact check lost its reach:")
        for item in bad:
            print(f"  · {item}")
        return 1
    print(
        "[artefact-wired] OK — the artefact check runs after Build in a required job, "
        "and only there"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
