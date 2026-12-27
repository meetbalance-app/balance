#!/usr/bin/env python3
"""The backend venv's editable install still points at THIS checkout.

WHY THIS EXISTS — a real incident, 2026-08-17. A throwaway `git worktree` was created to verify a
patch without touching the working tree, and `backend/.venv` was symlinked to the main one to avoid
re-installing 110 packages. Running `uv run` inside that worktree REBUILT and REINSTALLED the
editable `balance-backend` package into the shared venv, re-pointing it at the worktree path. The
entire visible output was:

    Uninstalled 1 package in 1ms
    Installed 1 package in 8ms

After that, every `uv run` in `/opt/balance/backend` imported the WORKTREE's `app`. It happened
twice in one session and was caught by accident. Nothing in the repo would have noticed: `pytest`
would have been green, because it was honestly testing a real copy of the app — just not this one.

THAT IS THE FAILURE MODE WORTH GUARDING. Not a crash; a green suite that measured the wrong tree.
A gate answers a question about the code in front of you, and it cannot do that if `import app`
resolves somewhere else. The same trap catches any tool that runs `uv`/`pip install -e` from a
second checkout sharing one virtualenv — a worktree is only the cheapest way to get there.

WHAT IT READS. `direct_url.json` in the installed distribution's `.dist-info`, which records the
editable target verbatim (PEP 610). That beats importing the package: importing `app` pulls in
`app.core.config`, which needs a real SECRET_KEY and would fail for an unrelated reason.

Keyed on "the repo this script lives in", never a hardcoded path, so a checkout anywhere — a
developer's machine, a CI runner, a container — checks itself rather than someone else's box.

Exit 0 pass, 1 fail. A missing venv or a non-editable install is NOT a failure: both are legitimate
states (a fresh clone before `make setup-backend`; a wheel install in a container). It says so
rather than passing silently, because a check that cannot see its subject should not read as proof.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND = REPO_ROOT / "backend"
SITE_PACKAGES_GLOB = "lib/python3.*/site-packages"
DIST_INFO = "balance_backend-*.dist-info/direct_url.json"


def main() -> int:
    venv = BACKEND / ".venv"
    if not venv.exists():
        print(f"[venv-points-here] SKIPPED — no venv at {venv.relative_to(REPO_ROOT)} "
              "(run `make setup-backend`). Nothing to check, and that is not a failure.")
        return 0

    direct_urls = [p for sp in venv.glob(SITE_PACKAGES_GLOB) for p in sp.glob(DIST_INFO)]
    if not direct_urls:
        print("[venv-points-here] SKIPPED — balance-backend is not installed editable in this venv "
              "(no direct_url.json). A wheel install has no path to drift.")
        return 0

    problems: list[str] = []
    for marker in direct_urls:
        try:
            recorded = json.loads(marker.read_text())["url"]
        except Exception as exc:  # a malformed marker is a real finding, not a crash
            problems.append(f"{marker}: unreadable ({exc})")
            continue

        if not recorded.startswith("file://"):
            problems.append(f"{marker}: installed from {recorded}, not from a local path")
            continue

        # Resolve BOTH sides: the venv may be reached through a symlink, and comparing a resolved
        # path against an unresolved one is how this check would cry wolf on a normal setup.
        installed = Path(recorded[len("file://"):]).resolve()
        if installed != BACKEND.resolve():
            problems.append(f"editable install points at {installed}, not {BACKEND.resolve()}")

    if problems:
        print("[venv-points-here] FAILED — `import app` does not resolve to this checkout:")
        for problem in problems:
            print(f"  - {problem}")
        print(
            "\nA test run against this venv would measure a DIFFERENT copy of the app and still go\n"
            "green. This normally means `uv run` was executed from a second checkout (a git\n"
            "worktree, a scratch clone) that shares this virtualenv — it silently re-points the\n"
            "editable install and says only 'Uninstalled 1 package / Installed 1 package'.\n"
            "\nFix:\n"
            "  cd backend && uv sync --extra dev --frozen\n"
            "\nThen confirm:\n"
            '  cd backend && uv run python -c "import app, os; print(os.path.dirname(app.__file__))"\n'
            "\nTo verify a patch in a worktree without this happening, give the worktree its OWN\n"
            "venv rather than symlinking this one."
        )
        return 1

    print(f"[venv-points-here] editable balance-backend resolves to {BACKEND.relative_to(REPO_ROOT)}/ ✓")
    return 0


if __name__ == "__main__":
    sys.exit(main())
