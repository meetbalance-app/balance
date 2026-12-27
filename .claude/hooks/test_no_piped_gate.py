#!/usr/bin/env python3
"""The piped-gate hook denies the shape that hides a verdict, and nothing else.

TWO HALVES, and the second is what makes this a test rather than a demonstration. A hook that
denied everything would pass every "does it deny?" case and be useless within an hour, so the
allow-list below is the longer half — it is made of commands actually run in this repo, including
several that look exactly like the denied ones and are not (`grep … | head`, `git log … | head`,
`git diff --stat | tail`).

The hook is exercised END TO END, through its stdin/stdout contract, not by importing `verdict()`:
the wiring is the part that can rot. `test_hook_wiring.py` checks the settings entry exists; this
checks the decision it produces.

    python3 .claude/hooks/test_no_piped_gate.py
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

HOOK = Path(__file__).resolve().parent / "no_piped_gate.py"

# Every one of these was typed in this repo. The DENY set is the two that actually bit (30 Aug
# 2026) plus the shapes beside them; the ALLOW set is ordinary work that must stay untouched.
DENY = [
    "bash scripts/release_preflight.sh 2>&1 | tail -60",
    "npm run lint 2>&1 | tail -2",
    "npm run type-check 2>&1 | tail -20",
    "npx vitest run --reporter=dot 2>&1 | tail -5",
    "cd backend && uv run pytest -q | tail -3",
    "python3 scripts/check_help_ids.py | head -5",
    "cd frontend && npx prettier --check 'src/**/*.ts' | tail -2",
    "git switch main 2>&1 | tail -3",
    "git pull --ff-only | tail -2",
    "git merge origin/main 2>&1 | head -5",
    # `tee` keeps the log and still replaces the verdict: the status is tee's own 0 (#1382).
    "bash scripts/release_preflight.sh 2>&1 | tee /tmp/gate.log",
    "cd backend && uv run pytest -q | cat",
    # A gate called by its path is still the gate (#1382).
    "./scripts/release_preflight.sh 2>&1 | tail -60",
    "cd backend && .venv/bin/pytest -q | tail -3",
    "./node_modules/.bin/vitest run | head -20",
    "./scripts/check_public_tree.py | tail -2",
    # `|&` pipes stderr too, and it is still a pipe (#1370).
    "cd backend && uv run pytest -q |& tail -3",
    "npm run lint |& tail -2",
    # A pipeline handed to another shell is the same pipeline (#1370): the quotes made it one word.
    "bash -c 'cd backend && uv run pytest -q | tail -3'",
    'bash -lc "npm run lint 2>&1 | tail -2"',
    "sh -c 'bash scripts/release_preflight.sh 2>&1 | tail -60'",
    "timeout 600 bash -c 'npx vitest run | tail -5'",
    "eval 'npm run type-check | tail -5'",
    # The twins of #2111's reads: a bare `git stash` or a `pop` changes the stash, a check script
    # without `--help` still checks, and a `-h` that belongs to the filter's stage is not the gate's.
    "git stash | tail",
    "git stash pop 2>&1 | tail -3",
    "python3 scripts/check_x.py | tail",
    "cd backend && uv run pytest -q | sort -h",
    # A `-h` on an earlier line, or before a lone `&`, belongs to another command: `df -h /tmp`
    # does not turn the preflight behind it into a request for help text (#2111, review).
    "df -h /tmp\nbash scripts/release_preflight.sh 2>&1 | tail -60",
    "python3 scripts/check_x.py --help\npython3 scripts/check_x.py | tail",
    "df -h /tmp & bash scripts/release_preflight.sh 2>&1 | tail -60",
    # The gate behind `make` and behind `sh` is the same gate (#1943), and a `pipefail` that only a
    # comment holds keeps nothing: the shell never reads it.
    "make preflight | tail",
    "make preflight 2>&1 | tail -40",
    "make backend-gate 2>&1 | tail -5",
    "sh scripts/release_preflight.sh | tail",
    "dash scripts/smoke_public.sh 2>&1 | tail -3",
    "bash scripts/release_preflight.sh | tail  # set -o pipefail",
    "# set -o pipefail\nnpm run lint | tail -2",
    "npm run lint | tail -2 # echo ${PIPESTATUS[0]}",
    # A line of its own, or a lone `&`, starts a command of its own: the reader on the line before
    # does not make the gate behind it a read (#2176, item 1).
    "ls\nnpx vitest run 2>&1 | tail -60",
    "git status\nnpx vitest run | tail",
    "cd backend && ls & uv run pytest -q | tail -3",
    "cat <<< 'x'\nnpm run lint | tail",
    "bash <<'EOF'\nnpm run lint | tail\nEOF",
    # A gate in the middle of a pipe loses its status to the stage behind it too (#2176, item 2).
    "cat x.patch | git apply | tail",
    "git diff --name-only | xargs npx eslint | tail -5",
    "cat x.patch | git apply 2>&1 | grep -v warning | head",
    # Make's options, with their values, before the gate's target (#2176, item 3).
    "make -j4 gate | tail",
    "make -C backend gate | tail",
    "make -j 4 preflight 2>&1 | tail -40",
    "make --directory=backend -k test | tail",
    "make -f Makefile V=1 lint | tail -5",
    # A `<<` in arithmetic is a shift, no heredoc: the line after it is a command (#2228, item 17).
    "echo $((1<<2))\nnpx vitest run | tail -5",
    "echo $((1 << 2))\nnpx vitest run | tail -5",
    "(( x = 1 << 2 ))\nnpx vitest run | tail -5",
    "((echo hi); npx vitest run | tail -5)",
    # So is a `<<` in `$[…]` or in a `${…}` subscript (#2235, item 2).
    "echo $[1<<2]\nnpx vitest run | tail -5",
    "echo ${a[1<<2]}\nnpx vitest run | tail -5",
    "echo ${a[b[1]<<2]} ${c:-${d}}\nnpx vitest run | tail -5",
    "echo ${x:-$(true; npx vitest run | tail -5)}",
    "echo $[ $(true; npx vitest run | tail -5) ]",
    "echo ${s//{/}; npx vitest run | tail -5; echo }",
    "echo $${\nnpx vitest run | tail -5\necho }",
    "echo ${x:-{}\nnpx vitest run | tail -5\necho }",
    # A process reader before the gate is another command's (#2229, item 1).
    "pgrep -af vitest; npx vitest run | tail -5",
]

ALLOW = [
    # Reading is not gating: nobody reports grep's exit code as a verdict.
    "grep -rn useDashboardConfig src | head -20",
    "git status --porcelain | wc -l",
    "git log --oneline -20 | head -5",
    "git diff --stat | tail -3",
    "git show HEAD:docs/rules/frontend.md | head -40",
    "git rev-parse HEAD | cut -c1-8",
    "ls -la /opt/balance/frontend | grep node_modules",
    "gh pr checks 753 --json name,bucket --jq '.[] | .name'",
    "cat package.json | python3 -c 'import sys, json; json.load(sys.stdin)'",
    # The gate with its status kept — the redirect form the message recommends.
    "bash scripts/release_preflight.sh > /tmp/gate.log 2>&1; echo EXIT=$?",
    "npm run lint",
    # The two escapes: both keep the gate's own status reachable.
    "set -o pipefail; bash scripts/release_preflight.sh | tail -20",
    "npm run lint | tail -2; echo ${PIPESTATUS[0]}",
    # A literal pipe inside quotes is not a pipeline.
    "echo 'a || b' | tail -1",
    # QUOTED TEXT IS DATA. Each of these NAMES a gate inside a search string; none of them runs
    # one. The first was a real command denied within an hour of the hook going live, and the
    # second is the shape that then blocked the fix itself — the patch quoted the same example.
    "grep -n 'npx playwright test' scripts/e2e_local.sh | head -5",
    'grep -rn "npm run build" scripts/ | head',
    "grep -n 'uv run pytest' Makefile | wc -l",
    "echo 'bash scripts/release_preflight.sh' | tr a-z A-Z",
    # A PIPE BELONGS TO ONE COMMAND, not to the line. In each of these the gate already sends its
    # output to a file — the very thing this hook asks for — and the pipe further along is another
    # command's. Judging the whole line denied exactly this, which is how the second false positive
    # of the hook's first hour was found.
    'npx playwright test > /tmp/pw.log 2>&1; echo "EXIT=$?"; grep -n rate auth.py | head -5',
    "npm run lint > /tmp/l.log 2>&1; tail -3 /tmp/l.log; git status --porcelain | wc -l",
    "cd frontend && npm run build > /tmp/b.log 2>&1 && grep -c error /tmp/b.log | cat",
    # A gate's PATH further along the line is an argument, not a run: reading a gate is not gating.
    "grep -n heavy_stage scripts/release_preflight.sh | head -5",
    "sed -n 1,40p scripts/check_ci_parity.py | tail -5",
    "ls -la backend/.venv/bin/pytest | wc -l",
    # `tee` with the status kept is the shape the message recommends, and `tee` after a reader is
    # ordinary work.
    "set -o pipefail; bash scripts/release_preflight.sh 2>&1 | tee /tmp/gate.log",
    "git log --oneline -5 | tee /tmp/log.txt",
    # A GATE'S NAME AS AN ARGUMENT IS NOT A RUN (#1370): the stage's command reads, lists or
    # searches, and the name is what it reads about. Each of these was refused.
    "cd backend && ls alembic/versions | tail -3",
    "grep -rn eslint frontend/package.json | head -5",
    "find . -maxdepth 3 -name pytest | head",
    "git grep -n alembic -- docs | head -5",
    "git log --oneline -S pytest | head -5",
    # The twins of the new refusals: `|&` after a reader, a shell string with its status kept or
    # its output in a file, and the shapes quoted as text.
    "git status |& head -3",
    "set -o pipefail; npm run lint |& tail -2",
    "bash -o pipefail -c 'npm run lint | tail -2'",
    "bash -c 'npm run lint > /tmp/l.log 2>&1; tail -3 /tmp/l.log'",
    "bash -c 'grep -rn eslint src | head'",
    "echo 'npm run lint |& tail'",
    # READS THAT LOOKED LIKE GATES (#2111): `stash list` and `stash show` read the stash, and a
    # stage that asks for its help text checks nothing. Each of these was refused.
    "git stash list | wc -l",
    "git stash show -p | head -20",
    "python3 scripts/check_no_ai_attribution.py --help | head",
    "cd backend && uv run pytest -h | head -30",
    # The help request is read on the gate's own command line: on the last line, through a
    # backslash continuation, and past a `2>&1`, which redirects and is no lone `&`.
    "cd backend\nuv run pytest -h | head -30",
    "uv run pytest -h \\\n  -p no:randomly | head -30",
    "python3 scripts/check_no_ai_attribution.py --help 2>&1 | head",
    # The twins of #1943: a `make` target that is no gate, a `pipefail` the shell does read beside
    # a comment, and a pipe that only a comment holds.
    "make help | head -20",
    "set -o pipefail  # keep the gate's status\nmake preflight | tail -40",
    "make preflight > /tmp/p.log 2>&1  # not | tail, read the log",
    # A heredoc's body is the text its reader takes, not lines of the command (#2176, item 1), and
    # a gate on a line of its own that keeps its status stays allowed.
    "cat > /tmp/run.sh <<'EOF'\nls\nnpm run lint | tail -2\nEOF",
    "cat > /tmp/run.sh <<-EOF\n\tgit status\n\tnpx vitest run | tail\n\tEOF\nls /tmp | head",
    # A heredoc body holding a `$[...]` or `${...}` is still a body; `$$` is the PID (#2235).
    "cat > /tmp/run.sh <<EOF\necho ${a[1<<2]} $[1<<2]\nnpx vitest run | tail\nEOF",
    "cat $${a[1<<2]}\nnpx vitest run | tail\n2]}",  # bash: `$$`, then a heredoc ending at `2]}`
    "ls\nnpm run lint > /tmp/l.log 2>&1\ntail -3 /tmp/l.log",
    # Readers in the middle of a pipe, and a gate that stands last, keep or report nothing hidden.
    "cat x | grep y | head",
    "git log --oneline | grep -i pytest | head -5",
    "cat x.patch | git apply",
    # A gate's name that a middle stage only reads or writes about: the file `tee` writes, the
    # pattern of the grep `xargs` runs.
    "git log --oneline | tee pytest.log | tail -3",
    "git ls-files | xargs grep -l pytest | head",
    "git ls-files | xargs -n 20 grep -l eslint | wc -l",
    # A target that is no gate stays one with make's options in front of it.
    "make -C backend help | head",
    "make -j4 -C frontend clean-cache | tail -2",
    "make -C gate | tail",
    # A process listing names the gate it looks for; it runs none (#2229, item 1).
    "pgrep -af vitest | head",
    "ps aux | grep pytest | head",
    "pidof node | wc -w",
    "pkill -f vitest | tail",
]


def denied(command: str) -> bool:
    proc = subprocess.run(
        [sys.executable, str(HOOK)],
        input=json.dumps({"tool_input": {"command": command}}),
        capture_output=True,
        text=True,
        timeout=20,
    )
    if proc.returncode != 0:
        raise AssertionError(f"hook exited {proc.returncode} on {command!r}: {proc.stderr[:200]}")
    if not proc.stdout.strip():
        return False
    return (
        json.loads(proc.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"
    )


def main() -> int:
    failures: list[str] = []

    for cmd in DENY:
        if not denied(cmd):
            failures.append(f"let a piped gate through: {cmd}")
    for cmd in ALLOW:
        if denied(cmd):
            failures.append(f"blocked ordinary work: {cmd}")

    # A hook that cannot read its input must not wedge the session — this one guards a reporting
    # mistake, not an irreversible action, so it fails OPEN. (`ask_before_push.py` fails closed,
    # and the difference is deliberate.)
    proc = subprocess.run(
        [sys.executable, str(HOOK)], input="not json at all", capture_output=True, text=True
    )
    if proc.returncode != 0 or proc.stdout.strip():
        failures.append("did not fail open on unreadable input")

    for f in failures:
        print(f"FAIL — {f}", file=sys.stderr)
    if failures:
        return 1
    print(
        f"OK — {len(DENY)} piped gates denied, {len(ALLOW)} ordinary commands untouched, "
        "and unreadable input fails open."
    )
    return 0


def test_no_piped_gate() -> None:
    """pytest entry point."""
    assert main() == 0


if __name__ == "__main__":
    raise SystemExit(main())
