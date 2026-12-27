#!/usr/bin/env python3
"""The Stop hook must stand down while the full gate is running — and only then.

`fast_test_gate.py` runs vitest at the end of every turn and allows it 120 s. Measured 8 September
2026: that suite takes 99 s on a quiet box and 205 s beside the preflight's own vitest. So a turn
that ended while a full gate was running reported `frontend vitest timed out (120s)` with nothing
broken at all — and made it worse in the same breath, because the second suite is also what slowed
the first one down.

The hook now reads the lock `scripts/release_preflight.sh` holds while it runs. That introduces the
opposite risk, which is why this file exists: a gate that switches ITSELF off on a leftover file
would be silent for good after the first preflight someone killed with ^C. So the lock is read in
two steps — the pid in the file, then the script that pid holds open in `/proc/<pid>/fd` — and all
four cases are asserted here:

  · no lock                            → the tests run
  · lock held by a live preflight      → they do not
  · lock naming a live OTHER process   → they run (pids are handed out again)
  · lock naming a pid that is gone     → they run (a killed gate must not disable this one)

THE HARNESS IS ITS OWN CONTROL. "The tests did not run" is the easiest assertion in the world to
pass by accident — a broken PATH, a missing repo, a hook that exited early for some unrelated
reason all produce it. So `uv` is a shim that records that it was called, three of the four cases
REQUIRE that recording, and the last phase re-runs the second case against a hook whose lock reader
is stubbed out and requires the assertion to fail there. Without that, this file would pass just as
happily on a hook that never ran anything.

Run: python3 .claude/hooks/test_fast_test_gate.py   (wired as a preflight stage)
"""

from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

# Run as a preflight stage from a worktree's pre-push this file could inherit git's repository variables,
# and every `git init`/`commit` below would then act on the repository being pushed (#2603, review).
for _var in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_PREFIX"):
    os.environ.pop(_var, None)

HOOK = Path(__file__).resolve().parent / "fast_test_gate.py"
SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
# What the hook runs since the fast test mode: the runner and the selector it imports, copied into
# each test repository so the hook meets them where it would in this one; and the suite's list the
# selector loads (backend/scripts/shard_tests.py, #2414).
RUNNER_FILES = ("run_changed_tests.py", "backend_test_select.py")
SHARD_TESTS = SCRIPTS.parent / "backend" / "scripts" / "shard_tests.py"


def _copy_runner(root: Path) -> None:
    (root / "scripts").mkdir(exist_ok=True)
    for name in RUNNER_FILES:
        (root / "scripts" / name).write_text((SCRIPTS / name).read_text())
    (root / "backend" / "scripts").mkdir(parents=True, exist_ok=True)
    (root / "backend" / "scripts" / "shard_tests.py").write_text(SHARD_TESTS.read_text())


def _build_repo(root: Path, hook_source: str, init: bool = True) -> None:
    """A git repo shaped exactly like this one as far as the hook can tell, with a backend change.
    `init=False`: `root` is already a work tree (a `git worktree`, #2603)."""
    (root / ".claude" / "hooks").mkdir(parents=True)
    (root / ".claude" / "hooks" / "fast_test_gate.py").write_text(hook_source)
    _copy_runner(root)
    (root / "backend").mkdir(exist_ok=True)
    (root / "backend" / "touched.py").write_text("# the change that makes the hook want to run\n")
    if init:
        subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    # STAGED, not merely present: `git status --porcelain` collapses a wholly untracked directory
    # to `?? backend/`, which does not end in `.py` and which the hook is right to ignore. Staging
    # the one file is what makes it list the path itself, and a path is what the hook reads.
    subprocess.run(["git", "add", "backend/touched.py"], cwd=root, check=True)

    # The shim. `uv run pytest …` must leave a trace and succeed; anything else the hook reaches for
    # is not on this PATH and would fail loudly rather than quietly look like a skip.
    shim = root / "bin"
    shim.mkdir()
    ran = root / "ran"
    (shim / "uv").write_text(f'#!/bin/sh\necho "$@" >> "{ran}"\nexit 0\n')
    (shim / "uv").chmod(0o755)


def _run_hook(root: Path, lock: str | bytes | None, path: str = "/usr/bin:/bin:/usr/local/bin",
              stdin: str = json.dumps({"stop_hook_active": False}),
              git_dir: Path | None = None) -> tuple[int, str, bool]:
    """Run the hook in `root` with (or without) a lock file in `git_dir` (default `root/.git`);
    return exit, stdout, did-it-test."""
    git_dir = git_dir or root / ".git"
    lock_path = git_dir / "preflight.lock"
    if lock is None:
        lock_path.unlink(missing_ok=True)
    elif isinstance(lock, bytes):
        lock_path.write_bytes(lock)
    else:
        lock_path.write_text(lock)
    ran = root / "ran"
    ran.unlink(missing_ok=True)

    env = dict(os.environ)
    env["PATH"] = f"{root / 'bin'}:{path}"
    proc = subprocess.run(
        [sys.executable, str(root / ".claude" / "hooks" / "fast_test_gate.py")],
        input=stdin, capture_output=True, text=True, timeout=60, env=env, cwd=str(root),
    )
    return proc.returncode, proc.stdout + proc.stderr, ran.exists()


def _lock(pid: int | str) -> str:
    return f"pid={pid}\nmode=full\nstarted=2026-09-12T03:00:00+02:00\n"


def _alive(pid: int) -> bool:
    """Running, and not a zombie waiting to be reaped."""
    try:
        stat = Path("/proc", str(pid), "stat").read_text()
    except OSError:
        return False
    return stat.rsplit(")", 1)[1].split()[0] not in ("Z", "X")


def _new_directory_failures(hook_source: str) -> list[str]:
    """A new directory that holds only tests starts the gate (#1943). `git status --porcelain` names a
    wholly untracked directory once, as `?? backend/tests/new_suite/`, which ends in no `.py`, so the
    hook read nothing testable and let the turn end unmeasured. The twin: a new directory of docs
    starts nothing."""
    failures: list[str] = []
    for new, suite in (("backend/tests/new_suite/test_a.py", "uv"), ("frontend/src/new_area/a.test.ts", "vitest"),
                       ("docs/new_area/notes.md", None)):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".claude" / "hooks").mkdir(parents=True)
            (root / ".claude" / "hooks" / "fast_test_gate.py").write_text(hook_source)
            _copy_runner(root)
            for tracked in ("backend/app.py", "frontend/src/index.ts", "docs/index.md"):
                (root / tracked).parent.mkdir(parents=True, exist_ok=True)
                (root / tracked).write_text("x\n")
            (root / "frontend" / "node_modules" / ".bin").mkdir(parents=True)
            vitest = root / "frontend" / "node_modules" / ".bin" / "vitest"
            vitest.write_text(f'#!/bin/sh\necho vitest >> "{root / "ran"}"\nexit 0\n')
            vitest.chmod(0o755)
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            subprocess.run(["git", "add", "-A"], cwd=root, check=True)
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base"],
                           cwd=root, check=True)
            (root / new).parent.mkdir(parents=True)
            (root / new).write_text("x\n")
            shim = root / "bin"
            shim.mkdir()
            for name in ("uv",):
                (shim / name).write_text(f'#!/bin/sh\necho {name} >> "{root / "ran"}"\nexit 0\n')
                (shim / name).chmod(0o755)
            env = {**os.environ, "PATH": f"{shim}:/usr/bin:/bin:/usr/local/bin"}
            subprocess.run([sys.executable, str(root / ".claude" / "hooks" / "fast_test_gate.py")],
                           input=json.dumps({"stop_hook_active": False}), capture_output=True, text=True,
                           timeout=60, env=env, cwd=str(root))
            ran = (root / "ran").read_text().split() if (root / "ran").exists() else []
            if suite and suite not in ran:
                failures.append(f"a new directory holding only {new.rsplit('/', 1)[-1]} started no {suite} run")
            if not suite and ran:
                failures.append(f"a new directory of docs started a test run: {ran}")
    return failures


def _runner_failures(hook_source: str) -> list[str]:
    """The fast test mode, through the hook. A red run blocks the Stop and the reason carries the
    runner's own line of what it selected and why (FULL here: the test repository has no HEAD, so
    git cannot diff, and doubt runs the whole suite); a runner that cannot start its tool (no
    `uv`) is the fail-open case it always was, and says so; a test run that itself exits 99 is a
    failure, not a missing tool; the two halves agree on what that exit code is."""
    failures: list[str] = []
    sys.path.insert(0, str(SCRIPTS))
    import run_changed_tests  # noqa: PLC0415 — the scripts directory is put on the path first

    spec = importlib.util.spec_from_file_location("fast_test_gate", HOOK)
    assert spec is not None and spec.loader is not None
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    if hook.TOOLING_EXIT != run_changed_tests.TOOLING:
        failures.append("the hook and the runner disagree on the exit code for 'could not start'")
    for uv_exit, path_has_uv in ((1, True), (99, True), (0, False)):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _build_repo(root, hook_source)
            # One byte that is no UTF-8 in the run's output: it must not turn a red run green.
            (root / "bin" / "uv").write_text(f"#!/bin/sh\nprintf '\\377\\n'\necho 'tests/test_x.py F' \nexit {uv_exit}\n")
            path = "/usr/bin:/bin:/usr/local/bin"
            if not path_has_uv:
                (root / "bin" / "uv").unlink()
                # Only git beside the shim directory: wherever this box keeps a real uv is not here.
                (root / "bin" / "git").symlink_to(shutil.which("git") or "/usr/bin/git")
                path = ""
            code, out, _ = _run_hook(root, None, path)
            blocked = '"decision": "block"' in out
            if path_has_uv and not (blocked and "backend: FULL: the diff could not be read" in out):
                failures.append(f"a red run (exit {uv_exit}) did not block with the runner's "
                                f"selection line: {out[:300]!r}")
            if not path_has_uv and blocked:
                failures.append(f"a runner without uv blocked the Stop instead of failing open: {out[:300]!r}")
            if not path_has_uv and not ('"systemMessage"' in out and "could not start" in out):
                failures.append(f"a runner without uv passed the Stop in silence: {out[:300]!r}")
            if code != 0:
                failures.append(f"the hook exited {code}, not 0")
    return failures


def _broken_selector_failures(hook_source: str) -> list[str]:
    """A selector that does not load (a syntax error mid-edit) is a selection that could not be
    made: the whole backend suite runs, and a green run passes the Stop. Not a traceback that runs
    nothing and blocks as if a test had failed; nor a stray `sys.exit` that runs nothing and passes
    as green, at its top level or inside the selection."""
    failures: list[str] = []
    real = (SCRIPTS / "backend_test_select.py").read_text()
    exits_inside = real.replace("def worktree_base() -> str:\n",
                                "def worktree_base() -> str:\n    raise SystemExit(0)\n", 1)
    if exits_inside == real:
        failures.append("worktree_base() was not found to plant a SystemExit in")
    for selector, why in (("def broken(:\n", "the selector did not load (SyntaxError"),
                          ("import sys\nraise SystemExit(0)\n", "the selector did not load (SystemExit: 0)"),
                          (exits_inside, "the selection failed (SystemExit: 0)")):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _build_repo(root, hook_source)
            (root / "scripts" / "backend_test_select.py").write_text(selector)
            code, out, tested = _run_hook(root, None)
            ran = (root / "ran").read_text().split() if tested else []
            if ran[:3] != ["run", "pytest", "-q"] or len(ran) != 3:
                failures.append(f"a selector that does not load ({selector[:40]!r}) did not run the whole "
                                f"suite: ran {ran}, {out[:300]!r}")
            elif '"decision": "block"' in out or code != 0:
                failures.append(f"a selector that does not load blocked a green full run: {out[:300]!r}")
            # The same run red: the block names WHY the whole suite ran, so a full run for another
            # reason (this repository has no HEAD, so its diff cannot be read) cannot pass for this one.
            (root / "bin" / "uv").write_text(f'#!/bin/sh\necho "$@" >> "{root / "ran"}"\nexit 1\n')
            code, out, _ = _run_hook(root, None)
            if '"decision": "block"' not in out or why not in out:
                failures.append(f"a red full run after {why!r} did not block naming it: {out[:300]!r}")
    return failures


def _silent_runner_failures(hook_source: str) -> list[str]:
    """The runner prints what it selected before any test. Without that line, a green exit ran
    nothing anyone can name and says so; a red one is the runner failing to load, still blocking
    but labelled for what it is, not as a failing test."""
    failures: list[str] = []
    for runner, want in (("raise SystemExit(0)\n", '"systemMessage"'),
                         ("def broken(:\n", '"decision": "block"')):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _build_repo(root, hook_source)
            (root / "scripts" / "run_changed_tests.py").write_text(runner)
            code, out, _ = _run_hook(root, None)
            label = "selected" if want == '"systemMessage"' else "the fast test runner did not run"
            if want not in out or label not in out or code != 0:
                failures.append(f"a runner {runner.strip()!r} that printed no selection was not "
                                f"reported as such: {out[:300]!r}")
    return failures


def _non_utf8_name_failures(hook_source: str) -> list[str]:
    """A change whose only name is not UTF-8 starts the backend suite (#2415). Under
    `core.quotePath=false` git prints such a name as its raw bytes; the strict decode of `git status`
    raised, and the hook ran nothing and said nothing. The control: the hook without
    `errors="replace"` must run no suite (since #2502 it refuses the Stop instead of passing it), or
    this case never reached the decode."""
    failures: list[str] = []
    strict = hook_source.replace('text=True, errors="replace",\n            timeout=STATUS_TIMEOUT_S',
                                 "text=True,\n            timeout=STATUS_TIMEOUT_S", 1)
    if strict == hook_source:
        return ["could not build the strict-decoding hook: the line this test mutates has moved"]
    for source, want in ((hook_source, True), (strict, False)):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _build_repo(root, source)
            subprocess.run(["git", "rm", "-q", "--cached", "backend/touched.py"], cwd=root, check=True)
            (root / "backend" / "touched.py").unlink()
            name = b"backend/caf\xe9.py"  # Latin-1, not UTF-8
            with open(os.path.join(os.fsencode(root), name), "wb") as handle:
                handle.write(b"# a change under a name that is not UTF-8\n")
            subprocess.run(["git", "config", "core.quotePath", "false"], cwd=root, check=True)
            subprocess.run([b"git", b"add", b"--", name], cwd=root, check=True)
            status = subprocess.run(["git", "status", "--porcelain"], cwd=root, capture_output=True,
                                    check=True).stdout
            if b"caf\xe9.py" not in status:
                failures.append(f"git did not print the raw name, so the case is not set up: {status!r}")
                continue
            code, out, tested = _run_hook(root, None)
            if want and (not tested or code != 0):
                failures.append(f"a change named in bytes that are not UTF-8 started no suite: {out[:300]!r}")
            if not want and tested:
                failures.append("the hook without errors=\"replace\" also ran the suite, so this case "
                                "never reached the decode it is here for")
    return failures


def _cannot_run_failures(hook_source: str) -> list[str]:
    """A gate that cannot run says so and refuses the Stop (#2502); before, each of these three let
    the turn end with no test run and no word. One case per path, each failing on the old hook:

      · `git status` exits non-zero  → block, naming the exit code and git's own message — but
                                        not while a release_preflight runs: it stands down, says so
      · `git status` times out       → block, naming the limit
      · `git` cannot start           → block, naming the error (#2530)
      · a suite's run raises         → block, per part, naming the error

    The git cases put a `git` on PATH that records its call, so a pass cannot come from a hook that
    never reached `git status`; the timeout case shortens the hook's limit to 1 s in its copy."""
    failures: list[str] = []
    quick = hook_source.replace("STATUS_TIMEOUT_S = 15\n", "STATUS_TIMEOUT_S = 1\n", 1)
    if quick == hook_source:
        failures.append("could not shorten STATUS_TIMEOUT_S: the line this test mutates has moved")
    for name, source, shim, want in (
        ("exits non-zero", hook_source, "echo 'fatal: planted failure' >&2\nexit 128\n",
         ("`git status` exited 128", "fatal: planted failure")),
        ("times out", quick, "exec sleep 30\n", ("`git status` timed out (1s)",)),
    ):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _build_repo(root, source)
            called = root / "git-called"
            (root / "bin" / "git").write_text(f'#!/bin/sh\necho "$@" >> "{called}"\n{shim}')
            (root / "bin" / "git").chmod(0o755)
            started = time.monotonic()
            code, out, tested = _run_hook(root, None)
            took = time.monotonic() - started
            if not called.exists() or "status" not in called.read_text():
                failures.append(f"`git status` {name}: the hook never called the planted git, so this "
                                f"case measured nothing: {out[:300]!r}")
                continue
            if '"decision": "block"' not in out or "Fast test gate could not run" not in out:
                failures.append(f"`git status` {name} and the hook did not refuse the Stop: {out[:300]!r}")
            for part in want:
                if part not in out:
                    failures.append(f"`git status` {name}: the reason does not say {part!r}: {out[:300]!r}")
            if tested or code != 0:
                failures.append(f"`git status` {name}: ran a suite or exited {code}: {out[:300]!r}")
            if took > 20:
                failures.append(f"`git status` {name}: the hook took {took:.0f}s, its limit did not hold")
            if source is not hook_source:
                continue
            # THE STAND-DOWN STILL WINS: blocking here would send the session to run the tests by
            # hand beside the preflight's own suite. A live process running this repository's
            # release_preflight.sh, by its absolute path as the pre-push hook starts it.
            fake_gate = root / "scripts" / "release_preflight.sh"
            fake_gate.write_text("#!/bin/sh\nsleep 30\n")
            gate = subprocess.Popen(["/bin/sh", str(fake_gate)])
            try:
                time.sleep(0.3)
                code, out, tested = _run_hook(root, _lock(gate.pid))
            finally:
                gate.kill()
                gate.wait()
            if '"decision"' in out or "skipped" not in out or "release_preflight.sh is running" not in out:
                failures.append(f"`git status` {name} during a running preflight did not stand down "
                                f"with a message: {out[:300]!r}")
            if tested or code != 0:
                failures.append(f"`git status` {name} during a preflight ran a suite or exited {code}")

    # `git` THAT CANNOT START: a file by that name with no execute bit, and no other `git` on PATH —
    # with one further on, the exec moves on to that one and this case is never reached.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _build_repo(root, hook_source)
        (root / "bin" / "git").write_text("#!/bin/sh\nexit 0\n")
        (root / "bin" / "git").chmod(0o644)
        code, out, tested = _run_hook(root, None, path="")
        if '"decision": "block"' not in out or "`git status` could not start (PermissionError" not in out:
            failures.append(f"a `git` that cannot start did not refuse the Stop naming why: {out[-300:]!r}")
        if tested or code != 0:
            failures.append(f"a `git` that cannot start: ran a suite or exited {code}: {out[-300:]!r}")

    marker = "    proc = subprocess.Popen("
    raising = hook_source.replace(marker, '    raise OSError("planted: the run could not start")\n' + marker, 1)
    if raising == hook_source:
        failures.append("could not plant a raise in _run_bounded: the line this test mutates has moved")
        return failures
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _build_repo(root, raising)
        (root / "frontend" / "src").mkdir(parents=True)
        (root / "frontend" / "src" / "touched.ts").write_text("export const x = 1;\n")
        subprocess.run(["git", "add", "frontend/src/touched.ts"], cwd=root, check=True)
        code, out, _ = _run_hook(root, None)
        if '"decision": "block"' not in out or code != 0:
            failures.append(f"a suite run that raised did not refuse the Stop: {out[:300]!r}")
        for part, suite in (("backend", "pytest"), ("frontend", "vitest")):
            want = f"{part}: the fast test gate could not run {suite} (OSError: planted"
            if want not in out:
                failures.append(f"a {suite} run that raised was not named: want {want!r} in {out[:400]!r}")
    return failures


def _crash_failures(hook_source: str) -> list[str]:
    """A hook that raises exits 1, and a Stop hook that exits 1 lets the turn end (#2530): the very
    silence #2502 closed. A lock that is not UTF-8 names no running gate, read like a lock with no
    usable pid — the tests run, and when `git status` failed the Stop is refused; any other
    exception refuses the Stop and names it. `[]` on stdin parses as JSON but is not the object
    the hook reads."""
    failures: list[str] = []
    not_utf8 = b"pid=\xff\xfe\nmode=full\n"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _build_repo(root, hook_source)
        code, out, tested = _run_hook(root, not_utf8)
        if not tested or code != 0:
            failures.append(f"a lock that is not UTF-8 ran no suite (exit {code}): {out[-300:]!r}")
        (root / "bin" / "git").write_text("#!/bin/sh\necho 'fatal: planted failure' >&2\nexit 128\n")
        (root / "bin" / "git").chmod(0o755)
        code, out, _ = _run_hook(root, not_utf8)
        if '"decision": "block"' not in out or "Fast test gate could not run" not in out or code != 0:
            failures.append(f"a lock that is not UTF-8 after a failed `git status` did not refuse the "
                            f"Stop (exit {code}): {out[-300:]!r}")
        (root / "bin" / "git").unlink()
        code, out, tested = _run_hook(root, None, stdin="[]")
        if '"decision": "block"' not in out or "AttributeError" not in out or tested or code != 0:
            failures.append(f"stdin `[]` did not refuse the Stop naming the error (exit {code}): {out[-300:]!r}")
    return failures


def _orphaned_group_failures(hook_source: str) -> list[str]:
    """A suite's run that raises anything but its timeout still kills the suite's process group
    (#2530). Only `TimeoutExpired` did, so a run that raised otherwise left the runner and all it
    started running on, read by nobody. The runner here starts a child and says so; the hook's copy
    reads that line, then raises where `communicate()` stood."""
    marker = "        out, err = proc.communicate(timeout=timeout)\n"
    raising = hook_source.replace(
        marker, '        proc.stdout.readline()\n        raise RuntimeError("planted: communicate broke")\n', 1)
    if raising == hook_source:
        return ["could not plant a raise at communicate(): the line this test mutates has moved"]
    failures: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _build_repo(root, raising)
        pids = root / "pids"
        (root / "scripts" / "run_changed_tests.py").write_text(
            "import os, subprocess\n"
            'child = subprocess.Popen(["sleep", "30"])\n'
            f'open({str(pids)!r}, "w").write(f"{{os.getpid()}} {{child.pid}}")\n'
            'print("backend: planted", flush=True)\n'
            "child.wait()\n"
        )
        code, out, _ = _run_hook(root, None)
        left = [int(p) for p in pids.read_text().split()] if pids.exists() else []
        deadline = time.monotonic() + 5
        while any(_alive(p) for p in left) and time.monotonic() < deadline:
            time.sleep(0.1)
        alive = [p for p in left if _alive(p)]
        for p in alive:
            # Only what this case started: a pid that died meanwhile may already be someone else's.
            with contextlib.suppress(OSError):
                argv0 = Path("/proc", str(p), "cmdline").read_bytes().split(b"\0")[0]
                if argv0 in (b"sleep", os.fsencode(sys.executable)):
                    os.kill(p, 9)
        if len(left) != 2:
            failures.append(f"the planted runner never started its child, so this measured nothing: {out[-300:]!r}")
        if alive:
            failures.append(f"a run that raised left its process group running (pids {alive})")
        if "backend: the fast test gate could not run pytest (RuntimeError: planted" not in out or code != 0:
            failures.append(f"a run that raised did not refuse the Stop naming it (exit {code}): {out[-300:]!r}")
    return failures


def _worktree_failures(hook_source: str) -> list[str]:
    """In a `git worktree` `.git` is a file, and the gate writes its lock in the directory git names
    for the worktree (#2603). A live gate's lock there makes the hook stand down; the hook as it
    stood, reading `<root>/.git/preflight.lock`, did not see it (the control)."""
    failures: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        main_tree, wt = Path(tmp, "main"), Path(tmp, "wt")
        main_tree.mkdir()
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run(["git", "init", "-q"], cwd=main_tree, check=True)
        subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "base"], cwd=main_tree, check=True)
        subprocess.run(["git", "worktree", "add", "-q", str(wt)], cwd=main_tree, check=True,
                       capture_output=True)
        _build_repo(wt, hook_source, init=False)
        if not (wt / ".git").is_file():
            return ["the worktree's .git is not a file, so this case measured a full clone"]
        # The lock lives in the clone's COMMON directory since #2610, one gate per clone.
        git_dir = Path(subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
                                      cwd=wt, check=True, capture_output=True, text=True).stdout.strip())
        (wt / "scripts" / "release_preflight.sh").write_text('#!/bin/sh\ncd "$(dirname "$0")/.."\nsleep 30\n')
        gate = subprocess.Popen(["/bin/sh", "scripts/release_preflight.sh"], cwd=wt)
        time.sleep(0.3)
        try:
            _, _, tested = _run_hook(wt, None, git_dir=git_dir)
            if not tested:
                failures.append("in a worktree with no lock the hook did not run the tests")
            _, out, tested = _run_hook(wt, _lock(gate.pid), git_dir=git_dir)
            if tested or "skipped" not in out:
                failures.append("in a worktree a live preflight held the lock in the clone's common "
                                f"directory and the hook did not stand down: {out.strip()[:200]!r}")
            lock_line = '_common_dir(_git_dir(REPO_ROOT)) / "preflight.lock"'
            # The controls: the hook before #2603 (`<root>/.git`) and before #2610 (the worktree's own
            # git directory) do not see that lock, so the case above measures where the hook reads.
            for before, blind_line in (("#2603", 'REPO_ROOT / ".git" / "preflight.lock"'),
                                       ("#2610", '_git_dir(REPO_ROOT) / "preflight.lock"')):
                blind = hook_source.replace(lock_line, blind_line)
                if blind == hook_source:
                    failures.append(f"could not build the pre-{before} hook — the worktree control proved nothing")
                    continue
                (wt / ".claude" / "hooks" / "fast_test_gate.py").write_text(blind)
                _, _, tested = _run_hook(wt, _lock(gate.pid), git_dir=git_dir)
                if not tested:
                    failures.append(f"the hook as it stood before {before} ALSO stood down in a "
                                    "worktree, so the case above was not measuring the common directory")
        finally:
            gate.kill()
            gate.wait()
    return failures


def _symlink_loop_failures(hook_source: str) -> list[str]:
    """Before Python 3.13 `Path.resolve()` raises RuntimeError on a symlink loop, and a `.git` file
    naming one ended the hook with exit 1, which lets the Stop pass (#2610). The Python running this
    may not raise, so `resolve()` is made to raise as the old one does for the path the `.git` file
    names; the hook then runs its tests. Control: the hook without RuntimeError in its except."""
    failures: list[str] = []
    prelude = (
        "import pathlib, runpy, sys\n"
        "_resolve = pathlib.Path.resolve\n"
        "def resolve(self, strict=False):\n"
        "    if self.name == 'loop':\n"
        "        raise RuntimeError('Symlink loop from ' + str(self))\n"
        "    return _resolve(self, strict)\n"
        "pathlib.Path.resolve = resolve\n"
        "sys.argv = sys.argv[1:]\n"
        "runpy.run_path(sys.argv[0], run_name='__main__')\n"
    )
    planted = hook_source.replace("except (OSError, ValueError, IndexError, RuntimeError):\n        pass\n    return dot_git",
                                  "except (OSError, ValueError, IndexError):\n        pass\n    return dot_git", 1)
    if planted == hook_source:
        return ["could not build the hook without RuntimeError in its except — the control proved nothing"]
    for source, fixed in ((hook_source, True), (planted, False)):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _build_repo(root, source)
            # The work tree stays a repository (git status still reads it through GIT_DIR); only the
            # `.git` the hook reads by hand is a file naming a loop.
            shutil.move(str(root / ".git"), str(root / "repo.git"))
            (root / "loop").symlink_to("loop")
            (root / ".git").write_text("gitdir: loop\n")
            env = dict(os.environ, GIT_DIR=str(root / "repo.git"), GIT_WORK_TREE=str(root),
                       PATH=f"{root / 'bin'}:/usr/bin:/bin:/usr/local/bin")
            proc = subprocess.run(
                [sys.executable, "-c", prelude, str(root / ".claude" / "hooks" / "fast_test_gate.py")],
                input=json.dumps({"stop_hook_active": False}), capture_output=True, text=True,
                timeout=60, env=env, cwd=str(root),
            )
            out = proc.stdout + proc.stderr
            if fixed and ("Traceback" in out or not (root / "ran").exists()):
                failures.append(f"a .git naming a symlink loop broke the hook (exit {proc.returncode}): {out[-300:]!r}")
            if not fixed and "RuntimeError" not in out:
                failures.append("CONTROL: without RuntimeError in its except the hook did not raise, so "
                                "the case above cannot tell the fix from the bug")
    return failures


def main() -> int:
    failures: list[str] = _new_directory_failures(HOOK.read_text())
    failures += _worktree_failures(HOOK.read_text())
    failures += _symlink_loop_failures(HOOK.read_text())
    failures += _non_utf8_name_failures(HOOK.read_text())
    failures += _runner_failures(HOOK.read_text())
    failures += _broken_selector_failures(HOOK.read_text())
    failures += _silent_runner_failures(HOOK.read_text())
    failures += _cannot_run_failures(HOOK.read_text())
    failures += _crash_failures(HOOK.read_text())
    failures += _orphaned_group_failures(HOOK.read_text())
    hook_source = HOOK.read_text()

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _build_repo(root, hook_source)

        # A LIVE GATE. This repository's own release_preflight.sh, started by the relative path
        # `bash scripts/release_preflight.sh` uses, so that the reader's own question — is that pid
        # still this gate — is answered by the same bytes it would be answered by in the repo. It
        # moves to the repository root first, as the real one does; so the one started from
        # backend/ by `../scripts/release_preflight.sh` stands where that path no longer leads.
        fake_gate = root / "scripts" / "release_preflight.sh"
        fake_gate.write_text('#!/bin/sh\ncd "$(dirname "$0")/.."\nsleep 30\n')
        gate = subprocess.Popen(["/bin/sh", "scripts/release_preflight.sh"], cwd=root)
        subgate = subprocess.Popen(["/bin/sh", "../scripts/release_preflight.sh"], cwd=root / "backend")
        # And a live process that is NOT the gate, for the recycled-pid case.
        other = subprocess.Popen(["/bin/sh", "-c", "sleep 30"])
        # And one that only bears its name (#2530): a script of that name somewhere else.
        namesake = root / "elsewhere" / "release_preflight.sh"
        namesake.parent.mkdir()
        namesake.write_text("#!/bin/sh\nsleep 30\n")
        lookalike = subprocess.Popen(["/bin/sh", str(namesake)])
        # And a pid that is gone: one we started, waited for, and never replaced.
        finished = subprocess.Popen(["/bin/sh", "-c", "true"])
        finished.wait()
        time.sleep(0.3)  # let /proc catch up with all three

        try:
            code, out, tested = _run_hook(root, None)
            if not tested:
                failures.append(
                    "with no lock at all the hook did not run the tests — every 'it skipped' "
                    "assertion below would then be measuring a broken harness"
                )
            if code != 0:
                failures.append(f"with no lock the hook exited {code}, not 0: {out.strip()[:200]}")

            code, out, tested = _run_hook(root, _lock(gate.pid))
            if tested:
                failures.append("a live preflight held the lock and the hook ran vitest anyway")
            if "skipped" not in out:
                failures.append(f"the skip was silent — nothing said why: {out.strip()[:200]!r}")
            if '"decision"' in out:
                failures.append("skipping must not block the Stop — it decided something instead")

            _, _, tested = _run_hook(root, _lock(other.pid))
            if not tested:
                failures.append(
                    "a live process that is NOT a preflight held the lock and the hook stood "
                    "down — pids are recycled, and this is the half that makes reading /proc worth "
                    "the trouble"
                )

            code, out, tested = _run_hook(root, _lock(subgate.pid))
            if tested or "skipped" not in out:
                failures.append("a live preflight started from backend/ held the lock and the hook "
                                f"did not stand down: {out.strip()[:200]!r}")

            _, _, tested = _run_hook(root, _lock(lookalike.pid))
            if not tested:
                failures.append(
                    "a live process whose command line only names release_preflight held the lock "
                    "and the hook stood down — it is not this repository's gate"
                )

            _, _, tested = _run_hook(root, _lock(finished.pid))
            if not tested:
                failures.append(
                    "a lock naming a pid that is gone switched the hook off — one killed gate "
                    "would then silence this one for good"
                )

            _, _, tested = _run_hook(root, "pid=not-a-number\n")
            if not tested:
                failures.append("a lock file with no usable pid switched the hook off")

            # THE ASSERTION MUST BE ABLE TO FAIL. The same live gate, against a hook whose lock
            # reader always says "nobody" — which is exactly the hook as it stood before this.
            blind = hook_source.replace(
                'if os.readlink(f"/proc/{pid}/fd/{fd}") == script:',
                "if False:",
            )
            if blind == hook_source:
                failures.append(
                    "could not build the pre-fix hook — the line this test mutates has moved, so "
                    "the control below proved nothing"
                )
            else:
                (root / ".claude" / "hooks" / "fast_test_gate.py").write_text(blind)
                _, _, tested = _run_hook(root, _lock(gate.pid))
                if not tested:
                    failures.append(
                        "a hook that cannot see the lock ALSO skipped the tests, so the second "
                        "case above was not measuring the lock at all"
                    )
        finally:
            for proc in (gate, subgate, other, lookalike):
                proc.kill()
                proc.wait()

    if failures:
        print("[fast-test-gate] FAILED:")
        for f in failures:
            print(f"  · {f}")
        return 1

    print(
        "[fast-test-gate] OK — the hook runs the tests with no lock, with a stale lock, with a\n"
        "                 lock naming someone else's pid, and with an unreadable one; it stands\n"
        "                 down only for this repository's preflight really running, and says so\n"
        "                 without blocking the Stop; when git status fails, hangs or cannot start,\n"
        "                 a run or the hook itself raises, it refuses the Stop and says the gate\n"
        "                 could not run (#2502, #2530)."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
