#!/usr/bin/env python3
"""`session_cost.py` says what a session costs, and blocks once at its ceiling.

Measured on 10 October 2026: a session that did four deliverables in one go paid 1.74M tokens at
full rate and 68.6M cache reads on top — four fifths of the bill being the conversation re-reading
itself, which nothing in the harness noticed. These cases hold the hook to what matters: silent and
cheap on a short session, one line past the warning, and at the ceiling exactly one block, so the
handover is written before the session ends. Runs as a script (the preflight stage) and under
pytest.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HOOK = Path(__file__).resolve().parent / "session_cost.py"


def _load():
    spec = importlib.util.spec_from_file_location("session_cost", HOOK)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


COST = _load()


def _transcript(directory: Path, calls: list[tuple[int, int, int, int]]) -> Path:
    """One line per model call: (fresh input, cache write, cache read, output)."""
    path = directory / "transcript.jsonl"
    lines = [
        json.dumps(
            {
                "type": "assistant",
                "message": {
                    "usage": {
                        "input_tokens": fresh,
                        "cache_creation_input_tokens": write,
                        "cache_read_input_tokens": read,
                        "output_tokens": out,
                    }
                },
            }
        )
        for fresh, write, read, out in calls
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _run(transcript: Path | str, *, active: bool = False) -> subprocess.CompletedProcess[str]:
    payload = json.dumps({"transcript_path": str(transcript), "stop_hook_active": active})
    return subprocess.run(
        [sys.executable, str(HOOK)],
        input=payload,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def _mk(tmp: Path, name: str) -> Path:
    directory = tmp / name
    directory.mkdir()
    return directory


def main() -> int:
    failures: list[str] = []
    with tempfile.TemporaryDirectory() as raw:
        tmp = Path(raw)

        # A short session says nothing at all: a hook that chatters on every turn gets ignored.
        short = _run(_transcript(_mk(tmp, "a"), [(100, 2_000, 30_000, 500)]))
        if short.returncode != 0 or short.stdout.strip():
            failures.append("a short session was not silent")

        # Past the warning: the numbers, and no block.
        warned = _run(_transcript(_mk(tmp, "b"), [(100, 5_000, 130_000, 900)]))
        if "[session-cost] context 135k" not in warned.stdout or "decision" in warned.stdout:
            failures.append("past the warning it did not print the numbers without blocking")

        # At the ceiling: one block, naming the handover.
        blocked = _run(_transcript(_mk(tmp, "c"), [(100, 5_000, 210_000, 900)]))
        try:
            decision = json.loads(blocked.stdout)
        except ValueError:
            decision = {}
        if decision.get("decision") != "block" or "handover" not in decision.get("reason", ""):
            failures.append("at the ceiling it did not block and ask for the handover")

        # Never twice: a Stop hook that blocks again on its own block is a loop.
        again = _run(_transcript(_mk(tmp, "d"), [(100, 5_000, 210_000, 900)]), active=True)
        if "block" in again.stdout:
            failures.append("it blocked a second time")

        # Fails open on a transcript it cannot read.
        missing = _run(tmp / "nothing-here.jsonl")
        if missing.returncode != 0 or missing.stdout.strip():
            failures.append("an unreadable transcript did not fail open")

        # A half-written last line is skipped, not fatal: the transcript is being appended to.
        half = _transcript(_mk(tmp, "e"), [(100, 5_000, 130_000, 900)])
        with half.open("a", encoding="utf-8") as handle:
            handle.write('{"message": {"usage": {"input_tokens": 1,\n')
        if "[session-cost] context 135k" not in _run(half).stdout:
            failures.append("a half-written line was not skipped")

    # Cache reads count at a tenth: 1M at full rate beside 10M read is 2M equivalent.
    if "2.00M tokens equivalent" not in COST._line(50_000, 1_000_000, 10_000_000):
        failures.append("cache reads were not counted at a tenth")

    # The context is the last call's, not the sum of every call's.
    rows = [
        {"input_tokens": 10, "cache_creation_input_tokens": 1_000, "cache_read_input_tokens": 50_000},
        {"input_tokens": 10, "cache_creation_input_tokens": 500, "cache_read_input_tokens": 90_000},
    ]
    if COST._totals(rows) != (90_510, 1_520, 140_000):
        failures.append("the context was not read from the last call")

    for f in failures:
        print(f"FAIL — {f}", file=sys.stderr)
    if failures:
        return 1
    print(
        "OK — silent under the warning, the numbers above it, one block at the ceiling and never "
        "twice, fails open on an unreadable transcript, and cache reads count at a tenth."
    )
    return 0


def test_session_cost() -> None:
    """pytest entry point."""
    assert main() == 0


if __name__ == "__main__":
    raise SystemExit(main())
