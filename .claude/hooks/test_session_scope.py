#!/usr/bin/env python3
"""`session_scope.py` says which of the two repositories a new session is about.

The hosting side moved to its own private repository on 10 October 2026, and that same day a session
working on the app put cloud items in its handover. A hook cannot ask a question, so this one states
the two repositories at every new session and tells the assistant to ask before working when the
request does not say. These cases hold it to being there on a fresh session, quiet on a resumed one,
and silent rather than fatal when it cannot read its input. Runs as a script and under pytest.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

HOOK = Path(__file__).resolve().parent / "session_scope.py"


def _run(payload: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(HOOK)],
        input=payload,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def main() -> int:
    failures: list[str] = []

    fresh = _run(json.dumps({"source": "startup", "cwd": "/opt/balance"}))
    if fresh.returncode != 0:
        failures.append("a fresh session made the hook exit non-zero")
    try:
        context = json.loads(fresh.stdout)["hookSpecificOutput"]["additionalContext"]
    except (ValueError, KeyError):
        context = ""
        failures.append("a fresh session got no additional context")
    for expected in ("meetbalance-app/balance", "balance-cloud", "ask", "check_no_cloud_files.py"):
        if expected not in context:
            failures.append(f"the context does not name {expected!r}")
    if "stays private" not in context:
        failures.append("the context does not say the hosting repository stays private")

    for source in ("resume", "compact"):
        quiet = _run(json.dumps({"source": source}))
        if quiet.returncode != 0 or quiet.stdout.strip():
            failures.append(f"a {source}d session was not left alone")

    broken = _run("not json at all")
    if broken.returncode != 0 or broken.stdout.strip():
        failures.append("unreadable input did not fail open")

    for f in failures:
        print(f"FAIL — {f}", file=sys.stderr)
    if failures:
        return 1
    print(
        "OK — a fresh session is told about both repositories and to ask when the request does not "
        "say; a resumed or compacted one is left alone; unreadable input fails open."
    )
    return 0


def test_session_scope() -> None:
    """pytest entry point."""
    assert main() == 0


if __name__ == "__main__":
    raise SystemExit(main())
