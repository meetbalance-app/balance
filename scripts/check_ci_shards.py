#!/usr/bin/env python3
"""Every shard ci.yml defines is a shard its merge counts — one number, held in three places.

WHAT WAS UNMEASURED (14 September 2026). The frontend suite, the backend suite and the E2E run
each execute as a matrix of shards, and a required aggregating job merges what they produced.
The matrix (`shard: [1, 2, 3, 4]`), the denominator in the shard command (`--shard=N/4`,
`shard_tests.py 4 N`) and the merge step were five unbound literals, and the merge counted
nothing: `ls -la` printed the files and `coverage combine` / `vitest --merge-reports` took what
was there. Prune the matrix to three and shard 4's tests never run, every aggregator is green,
and the coverage floor is held over three quarters of the suite. The floor would PROBABLY drop
below the ratchet, and "probably" is not a gate. Within a run a shard cannot vanish — the
aggregators fail on `failure`, `cancelled` and `skipped`, and a shard that never reports keeps
the required check pending — so the hole is in the DEFINITION, which is a file edit, which is
what a push carries.

The frontend left the matrices on 12 October 2026 (#2297) and came back on 2 November on GitHub's
runner: four jobs, one quarter each (`frontend-test-shard`), and `frontend-tests` counts the blobs by
name before it merges them. On a self-hosted slot the four do nothing and `frontend-tests` runs
sixteen shards itself, because a blob's coverage names the slot's own workspace path.
`frontend-tests` is not the required name: `frontend` joins it and reads its result, so that is the
required check that waits on the count.

Two halves, one number. The runtime half is in ci.yml: each aggregator's counting step names
the shards it expects (`SHARDS: N` in its `env:`) and refuses to merge when one is missing BY
NAME — the frontend blob even carries its own denominator (`blob-2-4.json`), so a shard run as
2/3 is refused too. This script is the definition half: it reads ci.yml — never a run — and
holds the matrix length, every denominator in the shard job and the aggregator's `SHARDS` to one
number, so the edit is refused before it is pushed rather than inferred from a coverage figure
that moved. It also asks that the aggregator holding the count is a required check, because a
count nothing waits on gates nothing.

Fail-closed on its own anchors: a shard job the parser cannot pair with a denominator or with an
aggregator is a finding, and finding NO shard matrix at all is a finding, so a layout change
cannot turn this into a green that measured nothing.

`--self-test` proves both halves red before green. The definition half: a copy of the workflow
text, pruned in every way the check should refuse, each one red, and the tree as it stands
green. The runtime half: each aggregator's real counting step — its `run:` text, out of ci.yml,
not a paraphrase — executed in a scratch tree with one shard's artefact missing (must fail),
with the last one empty (must fail), and with all of them (must pass; `uv` and `npx` are shims
that only echo, because the merge itself is not what is under test here).

Runs standalone (stdlib only): python3 scripts/check_ci_shards.py [--self-test]
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CI = ROOT / ".github" / "workflows" / "ci.yml"

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_ci_health import EXPECTED_REQUIRED_CHECKS

# A job is a key at indent 2 under `jobs:`; a job-level `name:` (indent 4) overrides the key as the
# check name the ruleset sees. Same anchors as check_artefact_gate_wired.py.
JOB_KEY = re.compile(r"^  ([A-Za-z0-9_-]+):[ \t]*$", re.M)
JOB_NAME = re.compile(r"^    name:[ \t]*(.+?)[ \t]*$", re.M)
NEEDS = re.compile(r"^    needs:[ \t]*\[([^\]]*)\]", re.M)
# `shard: [1, 2, 3, 4]` under `strategy: matrix:` — indent 8, the only list at that depth.
MATRIX_SHARD = re.compile(r"^        shard:[ \t]*\[([^\]]*)\][ \t]*$", re.M)
# The denominator wherever a shard job states it: vitest and playwright take `--shard=N/D`, the
# backend split takes `shard_tests.py D N`.
DENOMINATOR = re.compile(
    r"--shard=\$\{\{ matrix\.shard \}\}/(\d+)\b|shard_tests\.py (\d+) \$\{\{ matrix\.shard \}\}"
)
# `SHARDS: D` in a step's `env:` (indent 10) — the number the aggregator's counting step reads.
SHARDS_ENV = re.compile(r"^          SHARDS:[ \t]*(\d+)[ \t]*$", re.M)
STEP_START = re.compile(r"^(?=      - name:)", re.M)
RUN_BLOCK = re.compile(r"^        run: \|[ \t]*\n((?:          .*\n|[ \t]*\n)+)", re.M)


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


def needs_of(text: str) -> list[str]:
    m = NEEDS.search(text)
    return [p.strip().strip("'\"") for p in m.group(1).split(",") if p.strip()] if m else []


def counting_steps(atext: str) -> list[tuple[int, str]]:
    """(SHARDS, the dedented `run:` text) for every step of an aggregator that declares SHARDS."""
    out: list[tuple[int, str]] = []
    for step in STEP_START.split(atext):
        m = SHARDS_ENV.search(step)
        if not m:
            continue
        run = RUN_BLOCK.search(step)
        if not run:
            continue
        lines = [ln[10:] if ln.startswith("          ") else ln for ln in run.group(1).splitlines()]
        out.append((int(m.group(1)), "\n".join(lines) + "\n"))
    return out


def waited_on_as(akey: str, all_jobs: dict[str, str]) -> set[str]:
    """The check names that hold `akey`: its own, and that of a job that needs it and reads its result."""
    joins = {check_name(k, t) for k, t in all_jobs.items()
             if akey in needs_of(t) and f"needs.{akey}.result" in t}
    return {check_name(akey, all_jobs[akey])} | joins


def gates_a_change(ci: str) -> bool:
    """Whether ci.yml runs on a pull request or in the merge queue. Since 6 November 2026 (the owner)
    it runs weekly and by hand only, and `fast check` gates a change: then the weekly run's own
    conclusion, which ci-health reads, is what waits on an aggregator's count, not the ruleset."""
    on = re.search(r"^on:\n((?:[ \t]+.*\n|[ \t]*\n)*)", ci, re.M)
    return bool(on and re.search(r"^  (pull_request|merge_group):", on.group(1), re.M))


def findings(ci: str, required: frozenset[str]) -> list[str]:
    all_jobs = jobs(ci)
    out: list[str] = []
    shard_jobs = {k: t for k, t in all_jobs.items() if MATRIX_SHARD.search(t)}
    if not shard_jobs:
        return ["ci.yml: no job carries a `shard:` matrix — the parser lost its anchor, or the shards are gone"]
    for key, text in shard_jobs.items():
        m = MATRIX_SHARD.search(text)
        assert m is not None
        entries = [e.strip() for e in m.group(1).split(",") if e.strip()]
        n = len(entries)
        if entries != [str(i) for i in range(1, n + 1)]:
            out.append(f"ci.yml job `{key}`: the shard matrix is [{', '.join(entries)}], not 1..{n} — the shard commands index from 1")
        denominators = [int(a or b) for a, b in DENOMINATOR.findall(text)]
        if not denominators:
            out.append(f"ci.yml job `{key}`: {n} shards in the matrix and no `--shard=N/D` or `shard_tests.py D N` that splits by it")
        for d in denominators:
            if d != n:
                out.append(f"ci.yml job `{key}`: the matrix has {n} shards and the shard command says /{d}")
        aggregators = [(k, t) for k, t in all_jobs.items() if key in needs_of(t)]
        if not aggregators:
            out.append(f"ci.yml job `{key}`: no job `needs:` it — nothing merges or counts its shards")
        for akey, atext in aggregators:
            if f"needs.{key}.result" not in atext:
                out.append(f"ci.yml job `{akey}` needs `{key}` and never reads its result — a shard that failed outside its tests still leaves an artefact")
            counts = [int(c) for c in SHARDS_ENV.findall(atext)]
            if not counts:
                out.append(f"ci.yml job `{akey}` needs `{key}` and asserts no `SHARDS:` count — the merge takes what is there")
            for c in counts:
                if c != n:
                    out.append(f"ci.yml job `{akey}`: `SHARDS: {c}` against {n} shards in `{key}`")
            if counts and len(counting_steps(atext)) != len(counts):
                out.append(f"ci.yml job `{akey}`: a `SHARDS:` env without a `run: |` step under it — the count is declared and read by nothing")
            if gates_a_change(ci) and not waited_on_as(akey, all_jobs) & required:
                out.append(
                    f"ci.yml job `{akey}` (check name `{check_name(akey, atext)}`) counts the shards of "
                    f"`{key}` but is not a required check — nothing waits on the count"
                )
    return out


# ── the runtime half, for --self-test ─────────────────────────────────────────────────────────
# How each aggregator's shards leave their artefact — the layout its counting step reads, keyed by
# the aggregator's job key. The self-test lays out N-1 of them (red) and N (green). The names are
# the ones the upload steps in ci.yml produce; an aggregator that declares SHARDS and is not in
# this table is a red self-test, never a quiet one.
def _artefact(akey: str, n: int, total: int) -> tuple[str, str]:
    if akey == "backend":
        return f"backend/.coverage.shard-{n}", "coverage data\n"
    if akey == "e2e":
        return f"e2e-results/e2e-result-{n}/.last-run.json", '{\n  "status": "passed",\n  "failedTests": []\n}\n'
    if akey == "frontend-tests":
        return f"frontend/.vitest/blob/blob-{n}-{total}.json", "blob\n"
    raise KeyError(akey)


def _run_step(run_text: str, akey: str, total: int, present: int, *, empty_last: bool = False) -> int:
    """Execute one counting step's real `run:` text in a scratch tree; the exit code is the verdict."""
    with tempfile.TemporaryDirectory(prefix="ci-shards-") as tmp:
        root = Path(tmp)
        for n in range(1, present + 1):
            rel, body = _artefact(akey, n, total)
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("" if (empty_last and n == present) else body)
        # The merge commands are not under test: `uv` and `npx` only echo. Everything the counting
        # lines call (`ls`, `seq`, `grep`, `cat`) is real.
        shims = root / "shims"
        shims.mkdir()
        for name in ("uv", "npx"):
            shim = shims / name
            shim.write_text('#!/bin/sh\necho "[shim] $0 $*"\n')
            shim.chmod(0o755)
        env = {**os.environ, "PATH": f"{shims}{os.pathsep}{os.environ.get('PATH', '')}", "SHARDS": str(total)}
        # GitHub's default shell for a `run:` step on ubuntu: bash --noprofile --norc -eo pipefail.
        proc = subprocess.run(
            ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", run_text],
            cwd=root, env=env, capture_output=True, text=True, check=False,
        )
        return proc.returncode


def _self_test() -> int:
    """Both halves red before green: the definition on a pruned copy, the runtime on a scratch tree."""
    ci = CI.read_text()
    req = EXPECTED_REQUIRED_CHECKS
    all_jobs = jobs(ci)
    shard_jobs = {k: t for k, t in all_jobs.items() if MATRIX_SHARD.search(t)}
    failed: list[str] = []
    ran = 0

    def case(name: str, text: str, required: frozenset[str], expect_red: bool) -> None:
        nonlocal ran
        ran += 1
        # A mutation that finds no anchor leaves the text as it stands, and "as it stands" is
        # green: that is a self-test passing by measuring nothing, so it is its own failure.
        if expect_red and text == ci and required == req:
            failed.append(f"{name}: the mutation changed nothing — its anchor has moved")
            print(f"  FAIL  {name}")
            return
        found = findings(text, required)
        if bool(found) != expect_red:
            failed.append(f"{name}: expected {'red' if expect_red else 'green'}, got {found}")
            print(f"  FAIL  {name}")
        else:
            print(f"  ok    {name}")

    case("the tree as it stands", ci, req, False)
    case("no shard matrix anywhere", MATRIX_SHARD.sub("        shard_: []", ci), req, True)
    for key, text in shard_jobs.items():
        m = MATRIX_SHARD.search(text)
        assert m is not None
        entries = [e.strip() for e in m.group(1).split(",") if e.strip()]
        n = len(entries)
        pruned = m.group(0).replace(f", {entries[-1]}]", "]")
        case(f"`{key}`: the matrix pruned to {n - 1}", ci.replace(m.group(0), pruned), req, True)
        dm = DENOMINATOR.search(text)
        assert dm is not None
        whole = dm.group(0)
        case(f"`{key}`: the shard command's /{n} made /{n - 1}", ci.replace(whole, whole.replace(str(n), str(n - 1))), req, True)
        case(f"`{key}`: the shard command deleted", ci.replace(whole, ""), req, True)
        for akey, atext in ((k, t) for k, t in all_jobs.items() if key in needs_of(t)):
            case(f"`{akey}`: never reads the result of `{key}`",
                 ci.replace(f"needs.{key}.result", "needs.scope.result"), req, True)
            sm = SHARDS_ENV.search(atext)
            assert sm is not None
            case(f"`{akey}`: SHARDS {n} made {n - 1}", ci.replace(sm.group(0), sm.group(0).replace(str(n), str(n - 1))), req, True)
            case(f"`{akey}`: the SHARDS line deleted", ci.replace(sm.group(0) + "\n", ""), req, True)
            if gates_a_change(ci):
                case(f"`{akey}`: no longer a required check", ci, req - waited_on_as(akey, all_jobs), True)
            if gates_a_change(ci) and (join := next((k for k, t in all_jobs.items() if f"needs.{akey}.result" in t), None)):
                case(f"`{join}`: joins `{akey}` without reading its result",
                     ci.replace(f"needs.{akey}.result", "needs.scope.result"), req, True)
            # The runtime half: the step's own text, against a scratch tree.
            steps = counting_steps(atext)
            if not steps:
                failed.append(f"`{akey}`: SHARDS declared and no counting step found under it")
                print(f"  FAIL  `{akey}`: counting step")
                continue
            for total, run_text in steps:
                try:
                    _artefact(akey, 1, total)
                except KeyError:
                    failed.append(f"`{akey}`: declares SHARDS and the self-test does not know its artefact layout — teach _artefact()")
                    print(f"  FAIL  `{akey}`: unknown artefact layout")
                    continue
                for label, present, empty_last, expect_red in (
                    (f"one of {total} artefacts missing", total - 1, False, True),
                    (f"the last of {total} artefacts empty", total, True, True),
                    (f"all {total} artefacts present", total, False, False),
                ):
                    ran += 1
                    code = _run_step(run_text, akey, total, present, empty_last=empty_last)
                    if (code != 0) != expect_red:
                        failed.append(f"`{akey}` counting step, {label}: expected {'red' if expect_red else 'green'}, exit {code}")
                        print(f"  FAIL  `{akey}` counting step: {label}")
                    else:
                        print(f"  ok    `{akey}` counting step: {label} → exit {code}")
    if failed:
        print(f"\n[ci-shards] self-test FAILED — {len(failed)} case(s):")
        for item in failed:
            print(f"  {item}")
        return 1
    print(f"\n[ci-shards] self-test OK — {ran - 1} ways refused, the tree accepted")
    return 0


def main() -> int:
    if "--self-test" in sys.argv[1:]:
        return _self_test()
    bad = findings(CI.read_text(), EXPECTED_REQUIRED_CHECKS)
    print(
        "[ci-shards] NOT COVERED: this reads the workflow TEXT, not a run — whether a shard's job "
        "ran is the aggregator's own `result` check and its by-name count in CI; whether the "
        "ruleset still requires the aggregator is check_ci_health's ruleset check at push time."
    )
    if bad:
        print("[ci-shards] FAIL — a shard the workflow defines is not one its merge counts:")
        for item in bad:
            print(f"  - {item}")
        return 1
    n = sum(1 for t in jobs(CI.read_text()).values() if MATRIX_SHARD.search(t))
    print(f"[ci-shards] OK — {n} shard matrices, each held to its shard command and its aggregator's SHARDS count")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
