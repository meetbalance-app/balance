#!/usr/bin/env python3
"""PostToolUse — fast lint/type-check of the one file just edited.

Narrow, fast checks only (target < 10s): ruff (+ a time-bounded mypy) for
backend Python under `backend/`, and `eslint <file>` (flat config) for frontend source
under `frontend/src/`. Exactly one branch runs per file, so wall-clock stays
small. On findings it writes them to stderr and exits 2 — PostToolUse feeds that
back to the model so it can fix the file immediately. No-op for every other file.
Full type-check (mypy app / tsc) still runs in the Stop gate, preflight and CI.
"""
import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _run(cmd, cwd, timeout):
    """Run a checker; return the CompletedProcess, or None on timeout/error."""
    try:
        return subprocess.run(
            cmd, cwd=str(cwd), capture_output=True, text=True, timeout=timeout
        )
    except Exception:
        return None


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        sys.exit(0)

    target = (data.get("tool_input") or {}).get("file_path")
    if not target:
        sys.exit(0)

    p = Path(target)
    if not p.is_absolute():
        p = REPO_ROOT / p
    try:
        p = p.resolve()
        rel = p.relative_to(REPO_ROOT).as_posix()
    except Exception:
        sys.exit(0)
    if not p.exists():
        sys.exit(0)

    problems = []

    if rel.startswith("backend/") and rel.endswith(".py"):
        backend = REPO_ROOT / "backend"
        rel_backend = p.relative_to(backend).as_posix()
        # ruff — effectively instant on one file
        r = _run(["uv", "run", "ruff", "check", rel_backend], backend, 4)
        if r is not None and r.returncode != 0:
            problems.append("ruff:\n" + (r.stdout or r.stderr).strip())
        # mypy — only for app/ code, time-bounded so a cold cache never blows the budget
        if rel.startswith("backend/app/"):
            m = _run(["uv", "run", "mypy", rel_backend], backend, 5)
            if m is not None and m.returncode != 0:
                problems.append("mypy:\n" + (m.stdout or m.stderr).strip())
            # m is None -> timed out (cold cache); skip type-check silently

    elif rel.startswith("frontend/src/") and rel.rsplit(".", 1)[-1] in (
        "ts", "tsx", "js", "jsx",
    ):
        frontend = REPO_ROOT / "frontend"
        eslint_bin = frontend / "node_modules" / ".bin" / "eslint"
        if eslint_bin.exists():
            rel_frontend = p.relative_to(frontend).as_posix()
            n = _run(
                ["node_modules/.bin/eslint", rel_frontend],
                frontend, 8,
            )
            if n is not None and n.returncode != 0:
                problems.append("eslint:\n" + (n.stdout or n.stderr).strip())

    if problems:
        sys.stderr.write(
            f"Lint/type-check found issues in {rel} — fix before continuing:\n\n"
            + "\n\n".join(problems)
            + "\n"
        )
        sys.exit(2)

    sys.exit(0)


if __name__ == "__main__":
    main()
