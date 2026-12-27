#!/usr/bin/env python3
"""Behaviour lock for the protected-path notice (#432).

The notice is the last line of defence: the Bash guard matches on a NORMALISED form of the command
it is given, and its own docstring says such a guard is blind to every input that does not arrive
in that form. Six write forms were measured reaching a STOP path unseen, and the commit guard's
trigger (`"git commit" not in command`) misses `git -c x=y commit` outright.

So this hook does not enumerate the ways in. It asks git what changed. That property is only worth
anything if the answer reaches the model, which it did not until #432 — a PostToolUse hook that
exits 0 has its stderr dropped. This test locks the reaching, not the phrasing.

Run directly (`python3 .claude/hooks/test_notice_protected_changed.py`) or under pytest.
"""
from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import tempfile

HOOK = pathlib.Path(__file__).with_name("notice_protected_changed.py")
PROTECTED = "backend/app/services/net_worth.py"  # money/FX rule in guard_protected_paths._RULES
# A NEW file at a STOP path — the migration rule in the same list.
NEW_PROTECTED = "backend/alembic/versions/0999_new_revision.py"


def _run_against(repo: pathlib.Path) -> subprocess.CompletedProcess[str]:
    """Invoke the COPY inside `repo`, the way Claude Code does.

    The hook derives its repo root from its own file location (`parents[2]`), not from cwd or an
    environment variable — so running the checked-in hook would measure /opt/balance no matter what
    cwd said. Running the copy is what makes this an isolated test rather than a test of whatever
    the developer happens to have dirty.
    """
    return subprocess.run(  # noqa: S603 — list form, no shell
        [sys.executable, str(repo / ".claude" / "hooks" / "notice_protected_changed.py")],
        input=json.dumps({"tool_name": "Bash", "tool_input": {"command": "true"}}),
        capture_output=True,
        text=True,
        cwd=str(repo),
        env={"PATH": "/usr/bin:/bin", "CLAUDE_PROJECT_DIR": str(repo)},
        timeout=30,
    )


def _git(repo: pathlib.Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)  # noqa: S603


def _throwaway_repo(stack: tempfile.TemporaryDirectory[str]) -> pathlib.Path:
    """A repo holding the hooks and one protected file, committed clean."""
    repo = pathlib.Path(stack.name) / "repo"
    (repo / ".claude" / "hooks").mkdir(parents=True)
    (repo / "backend" / "app" / "services").mkdir(parents=True)
    for name in ("notice_protected_changed.py", "guard_protected_paths.py"):
        (repo / ".claude" / "hooks" / name).write_text(HOOK.with_name(name).read_text())
    (repo / PROTECTED).write_text("ORIGINAL = 1\n")
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@example.invalid")
    _git(repo, "config", "user.name", "t")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "base")
    return repo


def _reaches_model(proc: subprocess.CompletedProcess[str], path: str = PROTECTED) -> bool:
    """True when the run tells the MODEL about the path — the property #432 is about."""
    if proc.returncode == 2 and path in proc.stderr:
        return True
    try:
        payload = json.loads(proc.stdout)
    except Exception:
        return False
    ctx = (payload.get("hookSpecificOutput") or {}).get("additionalContext") or ""
    return path in ctx


def main() -> int:
    failures: list[str] = []
    with tempfile.TemporaryDirectory() as tmp_name:
        stack = tempfile.TemporaryDirectory()
        stack.name = tmp_name
        repo = _throwaway_repo(stack)

        clean = _run_against(repo)
        if _reaches_model(clean):
            failures.append("a clean tree announced a protected change")

        (repo / PROTECTED).write_text("ORIGINAL = 2\n")
        dirty = _run_against(repo)
        if not _reaches_model(dirty):
            failures.append(
                f"a modified {PROTECTED} did not reach the model "
                f"(rc={dirty.returncode}, stdout={dirty.stdout[:200]!r})"
            )

        # A NEW file at a STOP path (#1382). `--untracked-files=no` left it out of git's answer, so
        # a fresh migration — the most guarded kind of file there is — was never reported at all.
        (repo / NEW_PROTECTED).parent.mkdir(parents=True)
        (repo / NEW_PROTECTED).write_text("revision = 'x'\n")
        new = _run_against(repo)
        if not _reaches_model(new, NEW_PROTECTED):
            failures.append(
                f"a new, untracked {NEW_PROTECTED} did not reach the model "
                f"(rc={new.returncode}, stdout={new.stdout[:200]!r})"
            )

    for f in failures:
        print(f"FAIL — {f}", file=sys.stderr)
    if failures:
        return 1
    print(
        "OK — the notice reaches the model on a protected change and on a new protected file, "
        "and stays silent on a clean tree."
    )
    return 0


def test_notice_reaches_the_model() -> None:
    """pytest entry point."""
    assert main() == 0


if __name__ == "__main__":
    raise SystemExit(main())
