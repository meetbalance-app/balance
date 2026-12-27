#!/usr/bin/env python3
"""Run the tests an uncommitted change can reach — the fast test mode (the Stop hook's command).

    python3 scripts/run_changed_tests.py [--backend] [--frontend] [--dry-run] [--no-full]

Neither part named runs both. `--dry-run` prints the selection and runs nothing. `--no-full`
(`make dev-check`, the few-minutes check) prints a FULL part's reason and skips that part instead
of running its whole suite, and says so; the Stop hook does not pass it, so its runs are unchanged.

BACKEND. `scripts/backend_test_select.py --worktree`'s answer, the same rules CI's pull-request
pick uses, over committed, staged, unstaged and untracked paths against where the branch left
origin/main (HEAD when there is none), so a change committed earlier in the turn still counts.
A list runs as that list:
in-process for one or two files (a worker's start costs more than it saves: conftest's
`pytest_xdist_auto_num_workers`), otherwise one worker per four files up to one per core;
`--ff` puts the last run's failures first; no coverage. FULL — any rule on the always-full list, a
git that cannot answer, a file that does not parse, any exception or exit in the selection — runs
the whole suite exactly as the hook did before (`uv run pytest -q`, a worker per core), and says why; so
do a selector that does not load (both parts) and a test file pytest collects that the suite's list
does not name (the list is pytest's own collection since #2414, nested and `*_test.py` files
included; this is the backstop should it drift). A
change no test reaches runs nothing and says so; the full run on main is the net under it, as it
is under CI's pick.

FRONTEND. `vitest related` over the changed files under `frontend/src/`, plus every vitest test
file that reads the filesystem, wherever it lives (`src/`, `scripts/`, `lib/`; not the browser
suites): those read source and messages as text (`readFileSync`), which vitest's module graph does
not see (`release_preflight.sh` measured `--changed` missing such a failure), so they run on every
change, like the backend selector's scanners. Any other changed path under `frontend/` (a config,
the test setup, a manifest, a deleted file, a file vitest cannot relate) runs the whole frontend
suite. Coverage is off.

Prints one line per part saying what it selected and why before anything runs. The exit code is
a failing part's, else TOOLING (99) when a runner could not be started at all (no `uv`, no
`node_modules`), which the Stop hook treats as the fail-open case it always was and says so. A
test run's own 99 is reported as 1, so a failure can never pass for a missing tool.
"""

from __future__ import annotations

import math
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

# THE SELECTOR MAY NOT LOAD — a syntax error mid-edit is the likeliest case, and it is on its own
# always-full list; a stray `sys.exit` at module level the next (SystemExit is no Exception). That is
# a selection that could not be made: both parts run their whole suite, never a traceback that
# runs nothing and reads as a red run, nor an exit that runs nothing and reads as a green one.
SEL_ERROR: str | None = None
try:
    import backend_test_select as sel  # noqa: E402 — the scripts directory is put on the path first
except (Exception, SystemExit) as exc:  # noqa: BLE001 — any doubt runs the whole suite, with the reason
    SEL_ERROR = f"{type(exc).__name__}: {exc}"

TOOLING = 99
NO_FULL = False  # `--no-full`: a FULL part is named and skipped, not run (`make dev-check`)
# A worker imports the whole app and lists the tree before its first test (conftest); one per four
# files keeps that start below the work it shares.
FILES_PER_WORKER = 4
IN_PROCESS_MAX = 2
# Under frontend/src these are modules vitest's graph can relate; src/test/ is the setup every
# test file runs under, so a change there is a change to all of them.
RELATABLE = (".ts", ".tsx", ".js", ".jsx", ".mts", ".mjs", ".cts", ".cjs", ".json", ".css")
# vitest's default include (`**/*.{test,spec}.?(c|m)[jt]s?(x)`), less what vitest.config.mts excludes
# by directory: the browser suites and the build output.
FRONTEND_TEST = re.compile(r"\.(?:test|spec)\.[cm]?[jt]sx?$")
NOT_VITEST = ("e2e/", "e2e-tls/", ".next", "node_modules/")
READS_FILES = re.compile(r"readFileSync|readFile\(|readdirSync|readdir\(|existsSync|\bglob(?:Sync)?\(|"
                         r"import\.meta\.glob|node:fs|[\"']fs[\"']|[\"']fs/promises[\"']")


def backend_env() -> dict[str, str]:
    """What the backend suite needs set to start at all (the hook's defaults, kept for a run by
    hand)."""
    env = dict(os.environ)
    env.setdefault("ENABLE_BANKING_APP_ID", "ci")
    env["SECRET_KEY"] = env.get("SECRET_KEY") or "ci-openapi-secret-key-0123456789abcdef"
    env.setdefault("ENVIRONMENT", "development")
    return env


def workers(n_files: int, cores: int | None = None) -> int:
    if n_files <= IN_PROCESS_MAX:
        return 0
    return max(2, min(cores or os.cpu_count() or 1, math.ceil(n_files / FILES_PER_WORKER)))


def backend_plan(changed: list[str] | None,
                 answer: sel.Answer | None) -> tuple[str, list[str] | None]:
    """(the line to print, the pytest arguments, or None to run nothing)."""
    if changed is not None and not changed:
        return "backend: nothing differs from the branch's base, no test to run", None
    if answer is None or answer.full:
        reason = answer.reason if answer is not None else "the diff could not be read"
        return f"backend: FULL: {reason} — the whole suite runs", ["-q"]
    if not answer.files:
        return (f"backend: {answer.reason}; no test file reaches the change, none runs "
                "(the full run on main is the net, as under CI's pick)"), None
    n = workers(len(answer.files))
    head = ", ".join(answer.files[:8]) + (", ..." if len(answer.files) > 8 else "")
    return (f"backend: {answer.reason}; -n {n}: {head}",
            ["-q", "--ff", "-n", str(n), *answer.files])


def _skipped_full(line: str) -> int:
    part = line.split(":", 1)[0]
    print(f"{part}: NOT RUN (--no-full): the whole {part} suite is `make test`'s, the pre-push "
          "preflight's and CI's", flush=True)
    return 0


def _code(rc: int) -> int:
    """A child's exit code, never TOOLING: 99 from pytest or vitest is a failure, not a runner
    that could not start, and the hook must not mistake one for the other."""
    return 1 if rc == TOOLING else rc


def run_backend(dry_run: bool) -> int:
    line: str
    args: list[str] | None
    if SEL_ERROR is not None:
        line, args = f"backend: FULL: the selector did not load ({SEL_ERROR}) — the whole suite runs", ["-q"]
    else:
        try:
            base = sel.worktree_base()
            changed = sel.worktree_changes(base)
            answer = sel.select_worktree(base, changed) if changed else None
            line, args = backend_plan(changed, answer)
        except (Exception, SystemExit) as exc:  # noqa: BLE001 — any doubt runs the whole suite, with the reason
            line, args = (f"backend: FULL: the selection failed ({type(exc).__name__}: {exc}) — "
                          "the whole suite runs"), ["-q"]
    print(line, flush=True)
    if args is None or dry_run:
        return 0
    if NO_FULL and ": FULL: " in line:
        return _skipped_full(line)
    try:
        # Same process group as this script: the hook kills the group on its timeout.
        return _code(subprocess.run(["uv", "run", "pytest", *args], cwd=ROOT / "backend",
                                    env=backend_env(), check=False).returncode)
    except OSError as exc:
        print(f"backend: could not start pytest ({exc})", flush=True)
        return TOOLING


def frontend_plan(changed: list[str] | None, tests: list[str]) -> tuple[str, list[str] | None]:
    """(the line to print, the vitest arguments, or None to run nothing). `changed` are repo
    paths; `tests` the frontend's test files (relative to frontend/)."""
    if changed is None:
        return "frontend: FULL: the diff could not be read — the whole suite runs", ["run"]
    mine = [p[len("frontend/"):] for p in changed if p.startswith("frontend/")]
    if not mine:
        return "frontend: nothing under frontend/ differs from the branch's base, no test to run", None
    for p in mine:
        if not p.startswith("src/") or p.startswith("src/test/") or not p.endswith(RELATABLE):
            return f"frontend: FULL: {p} is no module vitest can relate — the whole suite runs", ["run"]
        if not (ROOT / "frontend" / p).exists():
            return f"frontend: FULL: {p} was deleted — the whole suite runs", ["run"]
    readers = sorted(t for t in tests if READS_FILES.search(_read(ROOT / "frontend" / t)))
    targets = sorted(set(mine) | set(readers))
    return (f"frontend: vitest related to {len(mine)} changed file(s) "
            f"({', '.join(mine[:6])}{', ...' if len(mine) > 6 else ''}) "
            f"and the {len(readers)} test files that read files",
            ["related", "--run", "--passWithNoTests", *targets])


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "readFileSync"  # a test that cannot be read is taken as one that reads: it runs


def run_frontend(dry_run: bool) -> int:
    frontend = ROOT / "frontend"
    line: str
    args: list[str] | None
    if SEL_ERROR is not None:
        line, args = f"frontend: FULL: the selector did not load ({SEL_ERROR}) — the whole suite runs", ["run"]
    else:
        line, args = _frontend_selection()
    print(line, flush=True)
    if args is None or dry_run:
        return 0
    if NO_FULL and ": FULL: " in line:
        return _skipped_full(line)
    return _run_vitest(frontend, args)


def _frontend_selection() -> tuple[str, list[str] | None]:
    try:
        tests = [p[len("frontend/"):] for p in sel.worktree_files() if p.startswith("frontend/")
                 and FRONTEND_TEST.search(p)]
        tests = [t for t in tests if not t.startswith(NOT_VITEST)]
        return frontend_plan(sel.worktree_changes(sel.worktree_base()), tests)
    except (Exception, SystemExit) as exc:  # noqa: BLE001 — any doubt runs the whole suite, with the reason
        return f"frontend: FULL: the selection failed ({type(exc).__name__}: {exc})", ["run"]


def _run_vitest(frontend: Path, args: list[str]) -> int:
    vitest = frontend / "node_modules" / ".bin" / "vitest"
    if not vitest.exists():
        print("frontend: no node_modules, vitest cannot run", flush=True)
        return TOOLING
    try:
        return _code(subprocess.run([str(vitest), *args, "--coverage.enabled=false"],
                                    cwd=frontend, check=False).returncode)
    except OSError as exc:
        print(f"frontend: could not start vitest ({exc})", flush=True)
        return TOOLING


def main(argv: list[str]) -> int:
    args = set(argv[1:])
    unknown = args - {"--backend", "--frontend", "--dry-run", "--no-full"}
    if unknown:
        print(f"usage: {Path(argv[0]).name} [--backend] [--frontend] [--dry-run] [--no-full]",
              file=sys.stderr)
        return 2
    global NO_FULL
    NO_FULL = "--no-full" in args
    dry = "--dry-run" in args
    both = not args & {"--backend", "--frontend"}
    codes = []
    if both or "--backend" in args:
        codes.append(run_backend(dry))
    if both or "--frontend" in args:
        codes.append(run_frontend(dry))
    # A failure outranks a runner that could not start: both parts' codes, the red one first.
    return next((c for c in codes if c not in (0, TOOLING)), next((c for c in codes if c), 0))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
