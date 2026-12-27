#!/usr/bin/env python3
"""A script that reports a gate by POSITION is caught; one that reports it by CONTENT is not.

The case that produced this is the first FLAG below, copied from the hand-over script that shipped
on 30 August 2026. It handled the exit code correctly — the gate's output went to a file, the
status came from the command — and then summarised with `tail -40`, which on a preflight log
returns the per-stage TIMING TABLE: forty stages that passed, and never the one that failed. The
owner ran it, got a wall of green stage names, and had to ask which one broke.

The PASS list is the longer half, and deliberately so: a hook that flagged every `tail` in every
script would be turned off within a day, and the thing it was protecting would go with it.

    python3 .claude/hooks/test_gate_log_summary.py
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

HOOK = Path(__file__).resolve().parent / "gate_log_summary.py"

FLAG = {
    "the hand-over script that shipped": """#!/usr/bin/env bash
bash scripts/release_preflight.sh > /tmp/preflight-voorkeuren.log 2>&1 || {
  echo "POORT ROOD"; tail -40 /tmp/preflight-voorkeuren.log; exit 1;
}
""",
    "head instead of tail, same defect": """#!/usr/bin/env bash
npm run type-check > /tmp/tc.log 2>&1 || { head -n 20 /tmp/tc.log; exit 1; }
""",
    "the gate two lines up, the read further down": """#!/usr/bin/env bash
set -e
bash scripts/e2e_local.sh > /tmp/e2e.log 2>&1
echo "done"
tail -25 /tmp/e2e.log
""",
    # The shape #819 had to KEEP catching while the head-as-a-revision noise was removed. Both
    # lines are in one fixture on purpose: the noise used to hide beside the real thing.
    "a real positional read, beside the noise it was buried in": """#!/usr/bin/env bash
uv run --no-sync alembic upgrade head >/dev/null
bash scripts/release_preflight.sh > run.log 2>&1 || tail -40 run.log
""",
    # The gate behind `make` and `sh`, as `no_piped_gate.py` reads it since #1943.
    "the preflight behind make": """#!/usr/bin/env bash
make preflight > /tmp/p.log 2>&1 || tail -40 /tmp/p.log
""",
    "the preflight behind sh": """#!/usr/bin/env bash
sh scripts/release_preflight.sh > /tmp/p.log 2>&1 || tail -40 /tmp/p.log
""",
    # A log named by a variable (#2176): only a target with a `/` or a `.log` counted, so `$LOG` was
    # never a log at all.
    "the log named by a variable": """LOG=/tmp/x.log
bash scripts/release_preflight.sh > $LOG 2>&1
tail -5 $LOG
""",
    "the variable quoted, read back in braces": """#!/usr/bin/env bash
LOG="$(mktemp)"
npm run type-check > "$LOG" 2>&1 || tail -20 "${LOG}"
""",
    "the variable's value read back": """#!/usr/bin/env bash
export LOG=/tmp/x.log
bash scripts/release_preflight.sh > "$LOG" 2>&1
tail -5 /tmp/x.log
""",
}

PASS = {
    "the helper, which is the fix the message names": """#!/usr/bin/env bash
source scripts/lib/gate_summary.sh
bash scripts/release_preflight.sh > /tmp/run.log 2>&1 || { gate_report /tmp/run.log; exit 1; }
""",
    "grepping the log for what failed": """#!/usr/bin/env bash
npm run lint > /tmp/lint.log 2>&1 || { grep -E 'error|✗' /tmp/lint.log; exit 1; }
""",
    "a tail on a log no gate wrote": """#!/usr/bin/env bash
curl -s https://example.com > /tmp/page.log
tail -5 /tmp/page.log
""",
    # THE FALSE POSITIVE THAT FIRED ON EVERY EDIT OF THE PREFLIGHT (#819). `head` here is an
    # Alembic REVISION, not a command, and `/dev/null` is where output goes to be discarded — never
    # a log anybody reads back. Six lines of this shape sit in the committed preflight, so the hook
    # reported a finding on a file identical to HEAD. A hook that always cries wolf gets clicked
    # away, and then it is not there on the day a real positional read slips in.
    "an alembic revision named head, discarded to /dev/null": """#!/usr/bin/env bash
uv run --no-sync alembic upgrade head >/dev/null
""",
    "the committed preflight's own alembic line": """#!/usr/bin/env bash
cd backend && uv run --no-sync alembic current 2>/dev/null | head -1
""",
    "following a log that is not a gate's": """#!/usr/bin/env bash
tail -f /var/log/app.log | grep ERROR
""",
    "reading a file for its own sake": """#!/usr/bin/env bash
head -20 README.md
tail -3 CHANGELOG.md
""",
    "a gate with no redirect at all": """#!/usr/bin/env bash
bash scripts/release_preflight.sh
""",
    "a tail on a variable whose name only begins the same": """#!/usr/bin/env bash
bash scripts/release_preflight.sh > "$LOG" 2>&1 || gate_report "$LOG"
tail -5 "$LOG_OLD"
""",
    "a tail on a variable no gate wrote": """#!/usr/bin/env bash
OUT=/tmp/page.txt
curl -s https://example.com > "$OUT"
tail -5 "$OUT"
""",
}


# A SCRIPT WRITTEN WITH A HEREDOC (#1943). The hook read only a file the Edit and Write tools wrote,
# so the same script written by `cat > x.sh <<'EOF'` in a shell command was never read. Each FLAG
# shape below writes the hand-over script's defect into a shell script; the PASS shapes write the
# same text where no script goes, or a script that reports by content.
HEREDOC_FLAG = [
    "cat > /tmp/handover.sh <<'EOF'\n" + FLAG["the hand-over script that shipped"] + "EOF",
    "cat <<EOF > run.sh\n" + FLAG["head instead of tail, same defect"] + "EOF\nchmod +x run.sh",
    "tee -a run.bash >/dev/null <<-'EOF'\n" + FLAG["the gate two lines up, the read further down"] + "EOF",
    "mkdir -p /tmp/h && cat >> /tmp/h/go.sh << \"END\"\n"
    + FLAG["a real positional read, beside the noise it was buried in"] + "END",
]
HEREDOC_PASS = [
    "cat > /tmp/notes.md <<'EOF'\n" + FLAG["the hand-over script that shipped"] + "EOF",
    "cat > /tmp/handover.sh <<'EOF'\n" + PASS["the helper, which is the fix the message names"] + "EOF",
    "python3 - <<'EOF'\nprint('bash scripts/release_preflight.sh > /tmp/p.log; tail -40 /tmp/p.log')\nEOF",
    "bash scripts/release_preflight.sh > /tmp/p.log 2>&1; tail -40 /tmp/p.log",
]


def flagged_command(command: str) -> bool:
    proc = subprocess.run(
        [sys.executable, str(HOOK)],
        input=json.dumps({"tool_name": "Bash", "tool_input": {"command": command}}),
        capture_output=True,
        text=True,
        timeout=20,
    )
    if proc.returncode not in (0, 2):
        raise AssertionError(f"hook exited {proc.returncode}: {proc.stderr[:200]}")
    return proc.returncode == 2


def flagged(source: str, suffix: str = ".sh") -> bool:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / f"script{suffix}"
        path.write_text(source, encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, str(HOOK)],
            input=json.dumps({"tool_input": {"file_path": str(path)}}),
            capture_output=True,
            text=True,
            timeout=20,
        )
        if proc.returncode not in (0, 2):
            raise AssertionError(f"hook exited {proc.returncode}: {proc.stderr[:200]}")
        return proc.returncode == 2


def main() -> int:
    failures: list[str] = []

    for name, src in FLAG.items():
        if not flagged(src):
            failures.append(f"let a positional gate report through: {name}")
    for name, src in PASS.items():
        if flagged(src):
            failures.append(f"flagged ordinary work: {name}")
    for command in HEREDOC_FLAG:
        if not flagged_command(command):
            failures.append(f"let a positional gate report written with a heredoc through: {command[:60]!r}")
    for command in HEREDOC_PASS:
        if flagged_command(command):
            failures.append(f"flagged a command that writes no such script: {command[:60]!r}")

    # Only shell files. A Python script that tails a log is a different question and this hook has
    # measured nothing about it.
    if flagged(FLAG["the hand-over script that shipped"], suffix=".py"):
        failures.append("looked at a file that is not a shell script")

    # Fails OPEN: it guards a reporting habit, not an irreversible action.
    proc = subprocess.run(
        [sys.executable, str(HOOK)], input="not json", capture_output=True, text=True
    )
    if proc.returncode != 0:
        failures.append("did not fail open on unreadable input")

    for f in failures:
        print(f"FAIL — {f}", file=sys.stderr)
    if failures:
        return 1
    print(
        f"OK — {len(FLAG)} positional gate reports flagged, {len(PASS)} ordinary scripts untouched, "
        f"{len(HEREDOC_FLAG)} written with a heredoc flagged and {len(HEREDOC_PASS)} commands untouched, "
        "non-shell ignored, unreadable input fails open."
    )
    return 0


def test_gate_log_summary() -> None:
    """pytest entry point."""
    assert main() == 0


if __name__ == "__main__":
    raise SystemExit(main())
