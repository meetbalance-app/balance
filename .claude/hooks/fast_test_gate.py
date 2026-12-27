#!/usr/bin/env python3
"""Stop hook — the fast test gate.

When backend Python (`backend/**.py`) or frontend source
(`frontend/src/**.{ts,tsx,js,jsx}`) has changed in the working tree, run the
tests that change can reach — `scripts/run_changed_tests.py`, no build, no
coverage, no lint; the whole suite whenever the selection says FULL or fails —
and block Stop if they fail so a turn never ends red. Skips instantly when nothing testable changed
(cheap on doc/config turns). Honors `stop_hook_active` to avoid a re-run loop.

Fails CLOSED when it cannot run (#2502): `git status` exits non-zero, times out or cannot start, or
a suite's run raises — each blocks the Stop once with a reason that says the gate could not run and
why — unless a release_preflight is running, when it stands down as below and says so. Anything
else the hook raises blocks the Stop the same way (#2530). Two cases stay as they were: a runner
that cannot start its tool (exit 99: no uv, no node_modules) passes with a note saying no test ran,
and hook input that cannot be parsed as JSON passes.

Skips entirely while `scripts/release_preflight.sh` is running, which it knows from the lock file
that gate writes — see `_preflight_pid` below.
"""
import contextlib
import json
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _git_dir(root: Path) -> Path:
    """This checkout's git directory, where the gate writes its lock (#2603). In a `git worktree`
    `.git` is a file, `gitdir: <path>`, and the gate asks git for the directory it names; read here
    without running git, so the Stop pays nothing for it. A `.git` file that names nothing leaves
    `.git`, which then holds no lock: the Stop runs its tests, as it does whenever no gate runs."""
    dot_git = root / ".git"
    try:
        if dot_git.is_file():
            line = dot_git.read_text(encoding="utf-8").splitlines()[0]
            if line.startswith("gitdir: "):
                return (root / line[len("gitdir: "):].strip()).resolve()
    # RuntimeError: before Python 3.13 `resolve()` raises it on a symlink loop, and the hook then
    # ended with exit 1, which lets the Stop pass (#2610).
    except (OSError, ValueError, IndexError, RuntimeError):
        pass
    return dot_git


def _common_dir(git_dir: Path) -> Path:
    """The clone's common directory, where the gate writes its lock since #2610: one gate per clone,
    not per worktree. A worktree's git directory names it in its `commondir` file (relative to
    itself); a full clone's has none and is its own. Read without running git, as above."""
    try:
        line = (git_dir / "commondir").read_text(encoding="utf-8").splitlines()[0].strip()
        if line:
            return (git_dir / line).resolve()
    except (OSError, ValueError, IndexError, RuntimeError):
        pass
    return git_dir


# THE GATE'S OWN LOCK. `scripts/release_preflight.sh` writes three lines here while it runs and
# removes them when it stops; the format, and why the full gate refuses to start beside another
# one, are written out there.
PREFLIGHT_LOCK = _common_dir(_git_dir(REPO_ROOT)) / "preflight.lock"
# THE GATE ITSELF, by path (#2530): `release_preflight` anywhere in a command line also matched a
# `grep release_preflight`, or another checkout's gate, that happened to hold a recycled pid. The
# shell running the gate holds this file open (bash on fd 255, dash on fd 10) by its real path,
# however it was started; the command line holds whatever relative path it was started by.
PREFLIGHT_SCRIPT = REPO_ROOT / "scripts" / "release_preflight.sh"

# NAMED, because both messages used to say "300s" while the code waited 200 and 90. A gate that
# misreports its own limit sends the reader looking for a slow test that is not there. At module
# level so `test_hook_wiring.py` can hold the Stop timeout in `.claude/settings.json` above their
# sum: it was 320 s against a worst case of 435, so the harness killed this hook before it could
# report its own timeout (#1382).
STATUS_TIMEOUT_S = 15
BACKEND_TIMEOUT_S = 300
FRONTEND_TIMEOUT_S = 120
# THE FAST TEST MODE (owner, 14 October 2026). The selection and the run are one command Claude can
# also run by hand; it prints what it selected and why before the first test. Its exit code 99 is
# "the runner could not start" (no uv, no node_modules): the fail-open case this gate always had.
RUN_CHANGED = REPO_ROOT / "scripts" / "run_changed_tests.py"
TOOLING_EXIT = 99


def _preflight_pid():
    """The pid of a release_preflight running right now, or None.

    READ IN TWO STEPS, because one is not enough in either direction. A file on its own would
    switch this gate off for good the first time a gate was killed before it could clean up; a pid
    on its own is a number the kernel hands out again. /proc/<pid>/fd is the only one of the
    three that answers the question actually being asked — is THAT still the gate.
    """
    # ValueError: a lock that is not UTF-8 names no gate either, and raising here ended the hook
    # with exit 1, which lets the Stop pass (#2530).
    try:
        lines = PREFLIGHT_LOCK.read_text().splitlines()
    except (OSError, ValueError):
        return None
    pid = next((ln[4:].strip() for ln in lines if ln.startswith("pid=")), "")
    if not pid.isdigit():
        return None
    try:
        fds = os.listdir(f"/proc/{pid}/fd")
    except (OSError, ValueError):
        return None
    script = os.path.realpath(PREFLIGHT_SCRIPT)
    for fd in fds:
        with contextlib.suppress(OSError):
            if os.readlink(f"/proc/{pid}/fd/{fd}") == script:
                return pid
    return None


class GateCannotRun(Exception):
    """The gate could not find out what changed (#2502). It refuses the Stop and says why: the
    `except Exception: return []` that stood here read a failing or hanging `git status` as
    "nothing changed" and let the turn end with no test run and no word."""


def _changed_paths():
    # EVERY UNTRACKED FILE BY NAME (#1943). Without `-uall`, git names a wholly untracked directory
    # once (`?? backend/tests/new_suite/`), which ends in no `.py`: a new directory holding only
    # tests started nothing, and the turn ended unmeasured.
    # A NAME THAT IS NOT UTF-8 IS STILL A CHANGE (#2415). Under `core.quotePath=false` git prints its
    # bytes as they are, the strict decode raised, and the gate ran nothing and said nothing. With
    # `errors="replace"` the name keeps its directory and suffix, so the change still starts its suite.
    try:
        r = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=all"],
            cwd=str(REPO_ROOT), capture_output=True, text=True, errors="replace",
            timeout=STATUS_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired as exc:
        raise GateCannotRun(f"`git status` timed out ({STATUS_TIMEOUT_S}s)") from exc
    except Exception as exc:
        raise GateCannotRun(f"`git status` could not start ({type(exc).__name__}: {exc})") from exc
    if r.returncode != 0:
        raise GateCannotRun(f"`git status` exited {r.returncode}: "
                            + (_tail(r.stderr, 5) or "(no output on stderr)"))
    out = r.stdout
    paths = []
    for line in out.splitlines():
        if len(line) <= 3:
            continue
        path = line[3:].strip()
        if " -> " in path:  # rename: "old -> new"
            path = path.split(" -> ", 1)[1]
        paths.append(path.strip('"'))
    return paths


def _run_bounded(cmd, *, cwd, timeout, env=None):
    """Run a suite in its OWN process group and, on timeout, kill the GROUP.

    `subprocess.run(timeout=…)` kills the one child it started — `npm` — and nothing under it.
    The `sh -c vitest` and the `node vitest` beneath it survived every timeout as orphans and ran
    the whole suite to the end, twenty workers each, while the next turn's gate started a fresh
    one beside them. Measured 14 September 2026, the day the box thrashed: a vitest at 12.5 GB
    and 245% CPU, twenty-two minutes old, with eslint, tsc and VS Code in D-state around it. A
    timeout that leaves the work running is not a bound on anything.
    """
    proc = subprocess.Popen(  # noqa: S603 — list form, no shell; both callers pass a literal list
        cmd, cwd=cwd, env=env, start_new_session=True,
        # errors="replace": one undecodable byte in a red run's output must not raise and turn
        # a red run into "the gate could not run" (it passed the turn green before #2502).
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace",
    )
    try:
        out, err = proc.communicate(timeout=timeout)
    except BaseException:  # not only the timeout: whatever ends the read leaves the group unread (#2530)
        with contextlib.suppress(OSError):
            os.killpg(proc.pid, 9)
        proc.wait()
        raise
    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)


def _tail(text, n=15):
    return "\n".join((text or "").strip().splitlines()[-n:])


def _said(r, part):
    """The runner's own line saying what it selected and why (`backend: ...`)."""
    return next((ln for ln in (r.stdout or "").splitlines() if ln.startswith(f"{part}: ")), "")


def _report(r, part):
    """That line, then the tail of what the run printed, stderr's too (uv's or vitest's own
    error, a traceback)."""
    said = _said(r, part)
    tail = _tail("\n".join(x for x in (r.stdout, r.stderr) if x))
    return tail if said in tail.splitlines() else f"{said}\n{tail}"


def _failure(r, part, suite):
    """A red part. The runner prints its selection line before any test, so a red exit without
    one is the runner itself failing to load (a syntax error mid-edit): still red, as the whole
    suite would be at collection, but labelled for what it is."""
    if not _said(r, part):
        return (f"{part}: the fast test runner did not run (exit {r.returncode}), no test ran:\n"
                + _tail("\n".join(x for x in (r.stdout, r.stderr) if x)))
    return f"{part} {suite} FAILED:\n" + _report(r, part)


def _could_not_run(part, suite, exc):
    """A part whose run raised (#2502): no test is known to have run, so it blocks, labelled as the
    gate failing, not as a failing test."""
    return f"{part}: the fast test gate could not run {suite} ({type(exc).__name__}: {exc}), no test ran"


def _quiet_note(r, part):
    """A part that ran no test, or could not start, says so: a turn that measured nothing must
    not look like a green one."""
    if r.returncode == TOOLING_EXIT:
        return f"{part}: the runner could not start, no test ran ({_tail(r.stdout or r.stderr, 3)})"
    said = _said(r, part)
    if r.returncode == 0 and not said:
        # A green exit that never said what it selected ran nothing anyone can name.
        return f"{part}: the runner exited without saying what it selected, no test is known to have run"
    return said if r.returncode == 0 and ("no test to run" in said or "none runs" in said) else None


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        sys.exit(0)

    if data.get("stop_hook_active"):
        sys.exit(0)  # already re-entered from a prior block — don't loop

    try:
        paths = _changed_paths()
    except GateCannotRun as exc:
        # A RUNNING FULL GATE STILL WINS (#2502 review). Blocking here would tell the session to run
        # the tests by hand: the second vitest beside the preflight's that the stand-down below
        # exists to prevent — and a loaded box is exactly when `git status` times out.
        holder = _preflight_pid()
        if holder is not None:
            print(json.dumps({"systemMessage": (
                f"Fast test gate skipped — {exc}, and release_preflight.sh is running (pid {holder}) "
                "and covers these same tests. Read its log; do not take this silence for a green run."
            )}))
            sys.exit(0)
        print(json.dumps({"decision": "block", "reason": (
            f"Fast test gate could not run: {exc}\n\nIt cannot tell whether code changed, so no "
            "test ran. Run `git status` yourself and the tests the change reaches "
            "(`python3 scripts/run_changed_tests.py`) before you finish."
        )}))
        sys.exit(0)
    backend_changed = any(
        p.startswith("backend/") and p.endswith(".py") for p in paths
    )
    frontend_changed = any(
        p.startswith("frontend/src/")
        and p.rsplit(".", 1)[-1] in ("ts", "tsx", "js", "jsx")
        for p in paths
    )
    if not backend_changed and not frontend_changed:
        sys.exit(0)  # nothing testable changed

    # A FULL GATE IS ALREADY RUNNING, and it runs these same tests among ninety others. Starting a
    # second vitest beside its first one is the collision measured on 8 September 2026: the suite
    # takes 99s on a quiet box and 205s next to itself, against the 120s allowed below, so the turn
    # ended on `frontend vitest timed out (120s)` with nothing broken — and the second suite is
    # also what made the first one slow. Skipping is not a gap here: the stronger check is in
    # flight, and its result is the one to read.
    holder = _preflight_pid()
    if holder is not None:
        print(json.dumps({"systemMessage": (
            f"Fast test gate skipped — release_preflight.sh is running (pid {holder}) and covers "
            "these same tests. Read its log; do not take this silence for a green run."
        )}))
        sys.exit(0)

    failures = []
    notes = []

    if backend_changed:
        env = dict(os.environ)
        env.setdefault("ENABLE_BANKING_APP_ID", "ci")
        env["SECRET_KEY"] = env.get("SECRET_KEY") or "ci-openapi-secret-key-0123456789abcdef"
        env.setdefault("ENVIRONMENT", "development")
        try:
            # ONLY THE TESTS THE CHANGE CAN REACH, by the rules CI's pull-request pick uses
            # (`scripts/backend_test_select.py --worktree`); FULL — the whole suite, a worker per
            # core, as this gate ran every time before — on any rule that says so or any doubt.
            # Measured 14 October 2026 on this box: the whole suite took the turn's end for minutes
            # for a one-line change (the PR that added the mode has the table).
            r = _run_bounded(
                [sys.executable, str(RUN_CHANGED), "--backend"],
                cwd=str(REPO_ROOT), timeout=BACKEND_TIMEOUT_S, env=env,
            )
            if r.returncode not in (0, TOOLING_EXIT):
                failures.append(_failure(r, "backend", "pytest"))
            notes.append(_quiet_note(r, "backend"))
        except subprocess.TimeoutExpired:
            failures.append(f"backend pytest timed out ({BACKEND_TIMEOUT_S}s)")
        except Exception as exc:  # fail closed (#2502): a gate that could not run did not pass
            failures.append(_could_not_run("backend", "pytest", exc))

    # No `node_modules` is the runner's to say (its exit 99, the note below), not a silent skip.
    if frontend_changed:
        try:
            # ONLY THE TESTS THE CHANGE REACHES: `vitest related` on the changed files by name,
            # plus every test file that reads files (a test that reads `header.tsx` as text is not
            # in its module graph — `--changed` missed exactly that, release_preflight.sh), and the
            # whole suite for a changed config, setup or deleted file. The push gate still runs
            # everything before anything leaves the box.
            r = _run_bounded(
                [sys.executable, str(RUN_CHANGED), "--frontend"],
                cwd=str(REPO_ROOT), timeout=FRONTEND_TIMEOUT_S,
            )
            if r.returncode not in (0, TOOLING_EXIT):
                failures.append(_failure(r, "frontend", "vitest"))
            notes.append(_quiet_note(r, "frontend"))
        except subprocess.TimeoutExpired:
            failures.append(f"frontend vitest timed out ({FRONTEND_TIMEOUT_S}s)")
        except Exception as exc:  # fail closed (#2502): a gate that could not run did not pass
            failures.append(_could_not_run("frontend", "vitest", exc))

    if failures:
        reason = (
            "Fast test gate is RED — do not finish yet. Fix these, then continue:\n\n"
            + "\n\n".join(failures)
        )
        print(json.dumps({"decision": "block", "reason": reason}))
        sys.exit(0)

    notes = [n for n in notes if n]
    if notes:
        print(json.dumps({"systemMessage": "Fast test gate ran no test for part of this change:\n"
                          + "\n".join(notes)}))
    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # A HOOK THAT RAISES EXITS 1, and a Stop hook that exits 1 lets the turn end (#2530): the
        # silence #2502 closed, back through any path nobody planned for (`[]` on stdin is one).
        # `sys.exit` raises SystemExit, which is no Exception, so every planned exit stays as it is.
        print(json.dumps({"decision": "block", "reason": (
            f"Fast test gate could not run: it raised {type(exc).__name__}: {exc}\n\nNo test is known "
            "to have run. Run the tests the change reaches (`python3 scripts/run_changed_tests.py`) "
            "before you finish."
        )}))
        sys.exit(0)
