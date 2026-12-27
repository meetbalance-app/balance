#!/usr/bin/env python3
"""The hook that runs is the hook that is in the repository.

`make hooks` installs `scripts/hooks/pre-push` into `.git/hooks/`, and from that moment there are
two copies of one authority. Nothing compared them, and on 2026-08-22 they disagreed for a day: the
preflight split edited the INSTALLED copy to run `--quick` while the versioned one — the one every
other machine gets — still ran `--full`. Both files looked correct to whoever was reading one of
them, and the box that had already run `make hooks` was the only place the drift did not show.

That is the shape of it: a divergence here is never a defect for the developer who caused it. It is
a defect for everybody else, which is the kind nobody notices.

The installed copy is where git looks for it, asked of git (`git rev-parse --git-path hooks/<name>`,
#2610): in a `git worktree` `.git` is a file, and the hooks live in the clone's common directory.

It stays quiet when the installed hook is absent. A fresh clone has not run `make hooks` yet, and
demanding that it must have is a different rule than the one this checks.

Run: python3 scripts/check_installed_hooks_match.py   (wired as a preflight stage)
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAIRS = [
    ("scripts/hooks/pre-push", "hooks/pre-push"),
    ("scripts/hooks/post-commit", "hooks/post-commit"),
]


def _installed(git_path: str) -> Path:
    """Where git runs the hook from. A git that cannot answer falls back to `.git/<path>`."""
    try:
        out = subprocess.run(["git", "rev-parse", "--git-path", git_path], cwd=ROOT,
                             capture_output=True, text=True, timeout=30, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        out = ""
    return ROOT / (out or f".git/{git_path}")


def main() -> int:
    problems: list[str] = []
    checked = 0

    for versioned, installed in PAIRS:
        source = ROOT / versioned
        target = _installed(installed)
        installed = str(target.relative_to(ROOT)) if target.is_relative_to(ROOT) else str(target)
        if not source.exists():
            problems.append(f"{versioned} is missing — the Makefile installs a file that is not there")
            continue
        if not target.exists():
            print(f"[hooks] {installed} is not installed on this box — `make hooks` has not run here.")
            continue
        checked += 1
        if source.read_text() != target.read_text():
            problems.append(
                f"{installed} differs from {versioned}. The installed copy is what runs HERE; the "
                f"versioned one is what runs EVERYWHERE ELSE. Edit the versioned file, then `make hooks`."
            )

    if problems:
        print(f"[hooks] {len(problems)} problem(s):")
        for problem in problems:
            print(f"  - {problem}")
        return 1

    print(f"[hooks] OK — {checked} installed hook(s) match their versioned source.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
