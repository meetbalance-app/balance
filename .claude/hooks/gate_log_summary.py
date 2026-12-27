#!/usr/bin/env python3
"""PostToolUse — a script that summarises a gate's log by POSITION gets told to summarise by content.

WHY THIS IS A SECOND HOOK AND NOT A CLAUSE IN `no_piped_gate.py`. That one guards a COMMAND: a gate
piped into a filter, where the pipe replaces the exit code. This guards a FILE being written, and
the defect is the sibling rather than the same one:

    bash scripts/release_preflight.sh > run.log 2>&1 || { tail -40 run.log; exit 1; }

The exit code here is handled correctly — the output went to a file and the status came from the
command. What fails is the REPORT. A preflight log ends with its per-stage timing table, so `tail`
returns forty stages that PASSED and never the one that failed. Measured 30 August 2026: a hand-over
script did exactly this, the owner ran it, and the message he got back named no failing stage at
all. He had to ask.

WHY A HOOK RATHER THAN A RULE, and this is the part that decided it: the command-side hook cannot
see this. It inspects what is being RUN, and a `tail` inside a `.sh` file is not run until later —
often on the owner's machine, where no hook of mine exists. The only moment this is visible to
anything is when the file is written. So it is checked there.

Scope is narrow on purpose: it fires only when the SAME script both sends a gate's output to a file
and then reads that file back with `tail`/`head`. A `tail` on a log some other process wrote, or on
a file the script never filled from a gate, is left alone.

AND A SCRIPT WRITTEN FROM THE SHELL IS A SCRIPT TOO (#1943). Only a file the Edit and Write tools
wrote was read, so the same hand-over script written by `cat > x.sh <<'EOF'` in a shell command was
never seen. After a Bash command, each heredoc that command writes into a `.sh` or `.bash` file
(`cat >`, `cat >>`, `tee`, `tee -a`) is read as that script. The gate list follows
`no_piped_gate.py`'s: the preflight behind `make` or `sh` is the same gate.

Fails OPEN — it guards a reporting habit, not an irreversible action.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

# Same family as `no_piped_gate.py`'s list: commands whose verdict is the thing being reported.
_GATE = re.compile(
    r"""(?x)
    (^|[\s;&(])(
        ((ba|z|da|k)?sh\s+(-\S+\s+)*\S*)?release_preflight\.sh
      | make\s+(gate|preflight|backend-gate|frontend-gate|test|lint|smoke-public)\b
      | (uv\s+run\s+)?(pytest|mypy|alembic)\b
      | (npx\s+)?(vitest|tsc|eslint|playwright)\b
      | npm\s+(run\s+)?(lint|type-check|test|build|i18n:check)\b
      | (ba|z|da|k)?sh\s+(-\S+\s+)*\S*(smoke_check|smoke_public|apply_update|e2e_local)\.sh
    )
    """
)

# `<gate> … > FILE` / `>> FILE`, capturing the file the verdict was written to.
_REDIRECT = re.compile(r">>?\s*(\"[^\"]+\"|'[^']+'|\$?[\w./{}$-]+)")

# `tail -40 FILE` / `head -n 20 FILE` — a positional read of that same file.
#
# ANCHORED TO A COMMAND POSITION, because `\b(tail|head)\b` found the word `head` in
# `alembic upgrade head` — an Alembic revision, not a command. Six such lines sit in the committed
# preflight, so this hook fired on every single edit of that file, including one identical to HEAD.
# A hook that always cries wolf is one that gets clicked away, and then it is not there on the day
# a real `tail -40 run.log` slips in.
_POSITIONAL = re.compile(
    r"(?:^|[|;&({]|\bthen\b|\belse\b|\bdo\b)\s*(?:tail|head)\b[^|;&\n]*", re.M
)

# `/dev/null` is where output goes to be DISCARDED — it is never a log somebody reads back, and
# treating it as one is what made `alembic upgrade head >/dev/null` look like a gate whose log is
# summarised by position.
_NOT_A_LOG = {"/dev/null", "/dev/stdout", "/dev/stderr"}

_REASON = (
    "This script sends a gate's output to {log} and then reports it with `{cmd}` — a summary by\n"
    "POSITION. A preflight log ends with its per-stage TIMING TABLE, so `tail` returns stages that\n"
    "PASSED and never the one that failed. Measured 30 Aug 2026: a hand-over script did this, and\n"
    "the message named no failing stage at all.\n\n"
    "Summarise by CONTENT instead — there is a helper for it:\n"
    "    source scripts/lib/gate_summary.sh\n"
    "    <gate> > {log} 2>&1 || {{ gate_report {log}; exit 1; }}\n"
    "It prints the ✗ stages, the gate's own verdict line, and anything the run did not measure."
)


def _clean(token: str) -> str:
    return token.strip().strip("\"'")


def scan(text: str) -> str | None:
    """Return a reason when a gate's log is read back positionally in the same script."""
    gate_logs: set[str] = set()
    for line in text.splitlines():
        if _GATE.search(line):
            for match in _REDIRECT.finditer(line):
                target = _clean(match.group(1))
                # `2>&1` and friends are not files, and `/dev/null` is not a log. The
                # parenthesis is deliberate: `and` binds tighter than `or`, so the old line read
                # `(target and not &… and "/" in target) or target.endswith(".log")` — a `.log`
                # target sailed past the `&` test entirely.
                if not target or target in _NOT_A_LOG or target.startswith("&"):
                    continue
                # A log named by a variable (#2176): `$LOG` and `${LOG}` are one file, and so is a
                # value the script gives the variable.
                var = re.fullmatch(r"\$\{?([A-Za-z_]\w*)\}?", target)
                if var:
                    name = var.group(1)
                    values = re.findall(rf"(?:^|[\s;&])(?:export\s+)?{name}=(\S+)", text, re.M)
                    gate_logs.update({f"${name}", f"${{{name}}}"} | {_clean(v) for v in values} - _NOT_A_LOG)
                elif "/" in target or target.endswith(".log"):
                    gate_logs.add(target)

    if not gate_logs:
        return None

    for line in text.splitlines():
        for hit in _POSITIONAL.finditer(line):
            fragment = hit.group(0)
            for log in gate_logs:
                # The whole name: `$LOG` is not `$LOG_OLD`.
                if re.search(re.escape(log) + r"(?!\w)", fragment):
                    return _REASON.format(log=log, cmd=fragment.strip()[:60])
    return None


# A heredoc's opening (`<<'EOF'`, `<<-EOF`, `<< "END"`), and on the same line the shell script it is
# written into: `> x.sh`, `>> x.sh`, `tee x.sh`, `tee -a x.bash`.
_HEREDOC_OPEN = re.compile(r"<<(-?)[ \t]*(['\"]?)([\w.-]+)\2")
_SCRIPT_TARGET = re.compile(
    r"(?:>>?|\btee(?:[ \t]+-a)?)[ \t]*['\"]?([^\s'\";&|<>]+\.(?:sh|bash))['\"]?(?=[\s;&|)]|$)"
)


def _heredoc_scripts(command: str) -> list[str]:
    """The text of each shell script the command writes from a heredoc (#1943)."""
    lines = command.split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        opener = _HEREDOC_OPEN.search(line)
        if not opener:
            continue
        body: list[str] = []
        while i < len(lines) and (lines[i].lstrip("\t") if opener.group(1) else lines[i]) != opener.group(3):
            body.append(lines[i])
            i += 1
        i += 1
        if _SCRIPT_TARGET.search(line.replace(opener.group(0), " ")):
            out.append("\n".join(body) + "\n")
    return out


def main() -> int:
    try:
        data = json.load(sys.stdin)
        tool_input = data.get("tool_input") or {}
        target = tool_input.get("file_path")
        command = tool_input.get("command")
    except Exception:
        return 0  # fail open — see the module docstring
    if isinstance(command, str):
        for text in _heredoc_scripts(command):
            reason = scan(text)
            if reason is not None:
                print(reason, file=sys.stderr)
                return 2
        return 0
    if not target:
        return 0
    path = Path(target)
    if path.suffix not in {".sh", ".bash"}:
        return 0
    try:
        text = path.read_text(encoding="utf-8")
    except Exception:
        return 0
    reason = scan(text)
    if reason is None:
        return 0
    print(reason, file=sys.stderr)
    return 2  # PostToolUse: feed it back so the file can be fixed now


if __name__ == "__main__":
    raise SystemExit(main())
