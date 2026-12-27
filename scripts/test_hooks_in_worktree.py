#!/usr/bin/env python3
"""The push gate and the preflight work from a `git worktree` (#2603).

In a worktree `.git` is a FILE that names the worktree's git directory. Both scripts wrote under
`$REPO_ROOT/.git/` all the same: the pre-push hook's `tee` into `.git/pre-push.log` failed, so the
push was refused whatever the gate said, and `release_preflight.sh` stopped at its first `mkdir`.
Both now ask git for the directory (`git rev-parse --absolute-git-dir`).

WHAT IS ASSERTED, in a throwaway repository with a bare origin and one worktree:

  · a real `git push` from the worktree runs the installed pre-push hook; a green gate lets the push
    through, writes the log and the stamp in the worktree's git directory, and a red gate still
    refuses it, naming that log (the gate is a stub here: what is under test is the hook);
  · the real `release_preflight.sh --quick`, run in the worktree up to its stage runner (a stub that
    records what it sees and stops), has made its stamp directory in the worktree's git directory,
    written its lock in the clone's common directory (#2610), and removes the lock when it ends;
  · no repository variable git exports to a worktree's hook (GIT_DIR, GIT_PREFIX, …) reaches the
    gate the hook runs or a stage the preflight runs; with them, every git command of the gate's own
    tests acted on the repository being pushed (a commit on its branch, core.bare in its config).
    Its control: the scripts without their `unset` hand GIT_DIR on;
  · THE CONTROL: the same two scripts with `$GIT_DIR_ABS` put back to `<root>/.git` fail in the same
    worktree, so the green above is measuring the fix and not a harness that cannot fail.

    python3 scripts/test_hooks_in_worktree.py
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRE_PUSH = ROOT / "scripts" / "hooks" / "pre-push"
PREFLIGHT = ROOT / "scripts" / "release_preflight.sh"

# The stage runner `release_preflight.sh` sources once its state is in place: it records the lock
# and the stamp directory as they stand at that moment, then ends the run (its EXIT trap still runs).
STAGE_RUNNER_STUB = """\
[ -f "$LOCK_FILE" ] && cp "$LOCK_FILE" "$ROOT_DIR/seen-lock"
[ -d "$STAMP_DIR" ] && printf '%s' "$STAMP_DIR" > "$ROOT_DIR/seen-stamp-dir"
printf '%s' "$LOCK_FILE" > "$ROOT_DIR/seen-lock-path"
exit 0
"""
# The repository-selecting variables git may export to a hook, from git's own list, as both scripts
# read it (#2610: the tests cleared five while the scripts unset seven). A gate that inherits one
# runs every git command it starts, its tests' throwaway repositories included, against the pushing
# repository; GIT_CONFIG_PARAMETERS carries a `git -c` setting into every stage.
GIT_ENV = tuple(subprocess.run(["git", "rev-parse", "--local-env-vars"], capture_output=True, text=True,
                               check=True, timeout=60).stdout.split())
SEEN_ENV = f"""\
if [ -n "${{SEEN_GIT_ENV:-}}" ]; then
  : >> "$SEEN_GIT_ENV"
  for v in {" ".join(GIT_ENV)}; do
    if [ -n "${{!v+set}}" ]; then printf '%s\\n' "$v" >> "$SEEN_GIT_ENV"; fi
  done
fi
"""
STUB_GATE = SEEN_ENV + 'echo "stub gate ran"\nexit "${STUB_GATE_EXIT:-0}"\n'
UNSET_LINE = 'unset "${GIT_LOCAL_VARS[@]}"'
# Run as a preflight stage this file may itself inherit them: every git call below goes without.
CLEAN_ENV = {k: v for k, v in os.environ.items() if k not in GIT_ENV}


def _pre_fix(text: str, root_var: str) -> str:
    """The script as it stood before #2603: its state under `<root>/.git/`."""
    return text.replace('"$GIT_DIR_ABS/', f'"${root_var}/.git/')


def _git(cwd: Path, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=cwd, capture_output=True, text=True, timeout=120, env=CLEAN_ENV if env is None else env,
    )


def _seed(tmp: Path) -> tuple[Path, Path, Path]:
    """A clone on main with a bare origin, and a worktree beside it on branch `wt`."""
    origin, main_tree, wt = tmp / "origin.git", tmp / "main", tmp / "wt"
    subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True, timeout=60, env=CLEAN_ENV)
    subprocess.run(["git", "init", "-q", "-b", "main", str(main_tree)], check=True, timeout=60, env=CLEAN_ENV)
    _git(main_tree, "remote", "add", "origin", str(origin))
    stub = main_tree / "scripts" / "release_preflight.sh"
    stub.parent.mkdir()
    stub.write_text(STUB_GATE, encoding="utf-8")
    _git(main_tree, "add", "-A")
    _git(main_tree, "commit", "-qm", "base")
    added = _git(main_tree, "worktree", "add", "-q", "-b", "wt", str(wt))
    if added.returncode != 0:
        raise RuntimeError(f"git worktree add failed: {added.stderr}")
    return origin, main_tree, wt


def _git_dir(wt: Path) -> Path:
    return Path(_git(wt, "rev-parse", "--absolute-git-dir").stdout.strip())


def _push_failures(hook_text: str, expect_fixed: bool) -> list[str]:
    failures: list[str] = []
    with tempfile.TemporaryDirectory() as raw:
        origin, main_tree, wt = _seed(Path(raw))
        hook = main_tree / ".git" / "hooks" / "pre-push"  # hooks live in the common directory
        hook.write_text(hook_text, encoding="utf-8")
        hook.chmod(0o755)
        git_dir = _git_dir(wt)
        head = _git(wt, "rev-parse", "HEAD").stdout.strip()
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}

        green = _git(wt, "push", "-q", "origin", "wt:refs/heads/wt", env=env)
        landed = _git(origin, "rev-parse", "--verify", "-q", "refs/heads/wt").stdout.strip()
        if not expect_fixed:
            if green.returncode == 0:
                failures.append("CONTROL: the pre-#2603 hook pushed from a worktree, so this case "
                                "cannot tell the fix from the bug")
            return failures
        if green.returncode != 0 or landed != head:
            failures.append(f"a green gate's push from a worktree was refused: {green.stderr.strip()[-300:]!r}")
        log = git_dir / "pre-push.log"
        if "stub gate ran" not in (log.read_text(encoding="utf-8") if log.exists() else ""):
            failures.append(f"the gate's log is not in the worktree's git directory ({log})")
        if not (git_dir / "preflight-stamps" / f"pre-push-{head}").exists():
            failures.append("the green push left no stamp in the worktree's git directory")

        # A RED GATE STILL REFUSES, from the worktree, and names its log.
        (wt / "red.txt").write_text("red\n", encoding="utf-8")
        _git(wt, "add", "red.txt")
        _git(wt, "commit", "-qm", "red")
        red = _git(wt, "push", "-q", "origin", "wt:refs/heads/wt", env={**env, "STUB_GATE_EXIT": "1"})
        after = _git(origin, "rev-parse", "--verify", "-q", "refs/heads/wt").stdout.strip()
        if red.returncode == 0 or after != head:
            failures.append("a red gate let the push from a worktree through")
        if str(log) not in red.stderr:
            failures.append(f"the red push did not name its log: {red.stderr.strip()[-300:]!r}")
    return failures


def _preflight_failures(script_text: str, expect_fixed: bool) -> list[str]:
    failures: list[str] = []
    with tempfile.TemporaryDirectory() as raw:
        _, _, wt = _seed(Path(raw))
        (wt / "scripts" / "release_preflight.sh").write_text(script_text, encoding="utf-8")
        (wt / "scripts" / "lib").mkdir()
        (wt / "scripts" / "lib" / "stage_runner.sh").write_text(SEEN_ENV + STAGE_RUNNER_STUB, encoding="utf-8")
        git_dir = _git_dir(wt)
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k not in ("CI", "PREFLIGHT_FAST")}
        run = subprocess.run(["bash", "scripts/release_preflight.sh", "--quick"], cwd=wt,
                             capture_output=True, text=True, timeout=120, env=env)
        if not expect_fixed:
            if run.returncode == 0 and (wt / "seen-lock").exists():
                failures.append("CONTROL: the pre-#2603 preflight ran in a worktree, so this case "
                                "cannot tell the fix from the bug")
            return failures
        if run.returncode != 0:
            failures.append(f"the preflight stopped in a worktree (exit {run.returncode}): "
                            f"{(run.stdout + run.stderr).strip()[-300:]!r}")
        seen_dir = (wt / "seen-stamp-dir").read_text() if (wt / "seen-stamp-dir").exists() else ""
        if seen_dir != str(git_dir / "preflight-stamps"):
            failures.append(f"the stamp directory is not the worktree's git directory's: {seen_dir!r}")
        lock = (wt / "seen-lock").read_text() if (wt / "seen-lock").exists() else ""
        if not lock.startswith("pid="):
            failures.append(f"the running preflight held no lock in the clone's common directory: {lock!r}")
        # One gate per clone (#2610): the lock is in the common directory, which all worktrees share.
        common_dir = Path(_git(wt, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip())
        lock_path = (wt / "seen-lock-path").read_text() if (wt / "seen-lock-path").exists() else ""
        if lock_path != str(common_dir / "preflight.lock"):
            failures.append(f"the lock is not in the clone's common directory: {lock_path!r}")
        if (common_dir / "preflight.lock").exists():
            failures.append("the preflight left its lock behind when it ended")
    return failures


def _without_unset(text: str) -> str:
    """The script with its line that drops git's repository variables taken out."""
    return "\n".join(line for line in text.split("\n") if not line.startswith(UNSET_LINE))


def _env_failures(hook_text: str, script_text: str, expect_fixed: bool) -> list[str]:
    """No repository variable of the push reaches the gate, from the hook or from the preflight."""
    failures: list[str] = []
    with tempfile.TemporaryDirectory() as raw:
        _, main_tree, wt = _seed(Path(raw))
        hook = main_tree / ".git" / "hooks" / "pre-push"
        hook.write_text(hook_text, encoding="utf-8")
        hook.chmod(0o755)
        seen = Path(raw) / "seen-git-env"
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env["SEEN_GIT_ENV"] = str(seen)
        _git(wt, "push", "-q", "origin", "wt:refs/heads/wt", env=env)
        if not seen.exists() and expect_fixed:
            failures.append("the stub gate never ran, so what reached it was not seen")
        hook_leak = seen.read_text().split() if seen.exists() else []
        seen.unlink(missing_ok=True)

        (wt / "scripts" / "release_preflight.sh").write_text(script_text, encoding="utf-8")
        (wt / "scripts" / "lib").mkdir()
        (wt / "scripts" / "lib" / "stage_runner.sh").write_text(SEEN_ENV + STAGE_RUNNER_STUB, encoding="utf-8")
        run_env = {k: v for k, v in env.items() if k not in ("CI", "PREFLIGHT_FAST")}
        run_env["GIT_DIR"] = str(_git_dir(wt))  # as a hook started from a worktree hands it on
        run_env["GIT_CONFIG_PARAMETERS"] = "'fixture.canary=1'"  # as `git -c fixture.canary=1 push` would
        subprocess.run(["bash", "scripts/release_preflight.sh", "--quick"], cwd=wt,
                       capture_output=True, text=True, timeout=120, env=run_env)
        script_leak = seen.read_text().split() if seen.exists() else []
        if expect_fixed:
            if hook_leak:
                failures.append(f"the pre-push hook handed {hook_leak} to the gate it runs")
            if script_leak:
                failures.append(f"the preflight handed {script_leak} to its stages")
        else:
            for var in ("GIT_DIR", "GIT_CONFIG_PARAMETERS"):
                if var not in hook_leak:
                    failures.append(f"CONTROL: without its unset the hook passed no {var} on, so the "
                                    "case cannot tell the fix from the bug")
                if var not in script_leak:
                    failures.append(f"CONTROL: without its unset the preflight passed no {var} on")
    return failures


def main() -> int:
    hook_text = PRE_PUSH.read_text(encoding="utf-8")
    script_text = PREFLIGHT.read_text(encoding="utf-8")
    failures = _push_failures(hook_text, expect_fixed=True)
    failures += _preflight_failures(script_text, expect_fixed=True)
    failures += _env_failures(hook_text, script_text, expect_fixed=True)
    bare_hook, bare_script = _without_unset(hook_text), _without_unset(script_text)
    if bare_hook == hook_text or bare_script == script_text:
        failures.append("could not take the unset out of the scripts — the control proved nothing")
    else:
        failures += _env_failures(bare_hook, bare_script, expect_fixed=False)
    old_hook, old_script = _pre_fix(hook_text, "REPO_ROOT"), _pre_fix(script_text, "ROOT_DIR")
    if old_hook == hook_text or old_script == script_text:
        failures.append("could not build the pre-#2603 scripts — the control proved nothing")
    else:
        failures += _push_failures(old_hook, expect_fixed=False)
        failures += _preflight_failures(old_script, expect_fixed=False)
    for failure in failures:
        print(f"FAIL — {failure}", file=sys.stderr)
    if failures:
        return 1
    print("OK — from a git worktree a green gate pushes and a red one refuses, the preflight starts, "
          "the log and stamps live in the worktree's git directory and the lock in the clone's common "
          "directory (#2603, #2610).")
    return 0


def test_hooks_in_worktree() -> None:
    """pytest entry point."""
    assert main() == 0


if __name__ == "__main__":
    raise SystemExit(main())
