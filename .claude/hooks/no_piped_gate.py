#!/usr/bin/env python3
"""PreToolUse gate — refuse a GATE piped into a filter, because the pipe replaces its answer.

WHY THIS IS A HOOK AND NOT A RULE. `docs/rules/working-practice.md` has carried "a status that does
not say what happened is checked, not filled in" for weeks, with the pipe named in it. On 30 August
2026 the rule was extended with the pipe as its own worked example — and it caught its author
**twice within the same hour, the second time two minutes after he wrote it**:

    bash scripts/release_preflight.sh 2>&1 | tail -60     -> reported exit 0; the log said FAILED
    git switch main 2>&1 | tail -3                        -> reported exit 0; the switch had aborted,
                                                             so the `&& git pull` behind it ran anyway

Twice in an hour, by the person who had just written the rule down, is not a knowledge gap. It is a
habit, and a rule does not stop a habit — it only makes the next person feel worse about it. This
is the mechanical form the owner asked for.

WHAT IT REFUSES, and the scope is deliberately narrow. Only when BOTH halves hold:

  * a stage of the pipeline is a gate — something whose exit code is the answer you were after
    (the preflight, pytest, vitest, eslint, tsc, a `check_*.py`, alembic, a build); the first
    stage or one in the middle (`cat x.patch | git apply | tail`, #2176); and
  * a LATER stage truncates or filters, so the pipeline's status becomes that stage's.

An ordinary `grep … | head` is untouched: grep's exit code is not a verdict anybody reports.

Three readings added for #1370. `|&` is a pipe (stderr goes down it too). A pipeline handed to
another shell — `bash -c '… | tail'`, `eval '…'` — is read as the command line it is, unless the
shell keeps pipefail itself (`bash -o pipefail -c …`). And a gate's NAME is not a gate's RUN: when
the stage's own command reads, lists or searches (`ls alembic/versions`, `grep -rn eslint …`, `git
grep pytest`), the name is what it reads about, so only git's own state-changing verbs count after
`git`, and nothing counts after a reader. Two more reads for #2111: `git stash list` and `git stash
show` read the stash, and a gate whose own command line carries `--help` or `-h` asks for help
text, not a verdict. And for #1943: the preflight behind `make` (`make preflight`) or behind `sh`,
`dash` or `zsh` is the same gate, and the line is read without its comments, so a `pipefail` that
only a comment holds keeps nothing.

THE ESCAPE IS THE PROPERTY, NOT A FLAG. `set -o pipefail` and `${PIPESTATUS[0]}` both keep the
gate's own status reachable, so a command that uses either is allowed through. There is no
environment variable and no allowlist, for the same reason `check_help_figure_review.py` has none:
both turn "I preserved the exit code" into "I skipped the check".

Fails OPEN. This is a habit-catcher, not a safety gate: a crash here must never wedge a session.
(`ask_before_push.py` fails CLOSED, and the difference is the point — that one guards an
irreversible outward action; this one guards a reporting mistake.)

Reads the hook JSON on stdin; prints a PreToolUse decision as JSON on stdout.
"""

from __future__ import annotations

import json
import re
import shlex
import sys
from pathlib import Path

# The reading of a command the guards share (#1943), for its comments. Without it the line is read as
# it stands, which is how it was read before: this hook fails open.
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from _shell_words import uncommented as _uncommented
except Exception:
    def _uncommented(text: str) -> str:
        return text

# Commands whose EXIT CODE is the answer. Matched on a stage that some later stage truncates.
_GATES = re.compile(
    r"""(?x)
    (^|[\s;&(])(
        ((ba|z|da|k)?sh\s+(-\S+\s+)*\S*)?release_preflight\.sh
      | make(\s+(                                   # make's options before the target (#2176)
            -[CfIoW]\s+[^\s-]\S* | -[jl]\s+\d+
          | --(directory|file|makefile|include-dir|old-file|what-if|jobs)\s+[^\s-]\S*
          | -(?![CfIoW]\s)\S+ | [A-Za-z_]\w*=\S*
        ))*\s+(gate|preflight|backend-gate|frontend-gate|test|lint|smoke-public)\b
      | (uv\s+run\s+)?(pytest|mypy|alembic)\b
      | (uv\s+run\s+)?ruff\b
      | (npx\s+)?vitest\b
      | (npx\s+)?tsc\b
      | (npx\s+)?eslint\b
      | (npx\s+)?prettier\b
      | (npx\s+)?playwright\b
      | npm\s+(run\s+)?(lint|type-check|test|build|format:check|i18n:check|help:gen)\b
      | python3?\s+\S*(check_|gen_)\w+\.py
      | (ba|z|da|k)?sh\s+(-\S+\s+)*\S*(smoke_check|smoke_public|apply_update|e2e_local)\.sh
    )
    """
)

# Git verbs that CHANGE state — their exit code is the answer to "did it happen". The read-only
# ones (status, log, diff, show, rev-parse, and `stash list` / `stash show`, #2111) are deliberately
# absent: piping those into a filter is ordinary work and nobody reports their status as a verdict.
# The second bite of 30 Aug was `git switch main | tail -3`, which returned 0 after aborting.
_GIT_GATE = re.compile(
    r"(^|[\s;&(])git\s+(-C\s+\S+\s+)?"
    r"(switch|checkout|pull|fetch|merge|rebase|restore|clean|reset|apply|commit|push"
    r"|stash(?!\s+(?:list|show)\b))\b"
)

# Commands that read, list or search. A gate's name after one of these is what it reads about,
# never what it runs (#1370): `ls alembic/versions | tail` and `grep -rn eslint … | head` were
# refused. Only the stage's own command word is looked up here.
_READERS = {
    "ls", "grep", "egrep", "fgrep", "rg", "cat", "head", "tail", "sed", "awk", "find", "echo",
    "printf", "wc", "stat", "file", "du", "diff", "tree", "less", "more", "jq", "sort", "uniq",
    "cut", "tr", "which", "type", "realpath", "readlink", "basename", "dirname", "tee",
    "pgrep", "pkill", "pidof", "ps",  # a process listing names the gate it looks for (#2229)
}

# `xargs` runs the command after its options (#2176): that command is the stage's, and these
# options take the next word as their value.
_XARGS_VALUE_OPTS = {"-I", "-n", "-P", "-L", "-d", "-E", "-s", "-a"}

# Shells that run the string after `-c` as a command line of their own.
_SHELLS = {"bash", "sh", "zsh", "dash", "ksh", "ash", "hush", "mksh"}

# A heredoc's opening (`<<'EOF'`, `<<-EOF`, `<< "END"`), never a here-string's `<<<`.
_HEREDOC = re.compile(r"(?<!<)<<(?!<)(-?)[ \t]*(?:'([^'\n]*)'|\"([^\"\n]*)\"|\\?([^\s;&|<>()]+))")

# A gate called BY ITS PATH — `./scripts/release_preflight.sh`, `backend/.venv/bin/pytest`,
# `./node_modules/.bin/vitest`, `./scripts/check_x.py` (#1382). `_GATES` wants a space or a
# separator in front of the name, so a slash there read as "not a gate". Matched on the stage's
# FIRST word only: further along, the same path is an argument, and
# `grep -n x scripts/release_preflight.sh | head` reads a gate without running it.
_GATE_BY_PATH = re.compile(
    r"""(?x)^\s*\(?\s*\S*/(
        release_preflight\.sh
      | pytest | mypy | alembic | ruff | vitest | tsc | eslint | prettier | playwright
      | (check_|gen_)\w+\.py
      | (smoke_check|smoke_public|apply_update|e2e_local)\.sh
    )(\s|$)"""
)

# Stages that swallow the status by standing last in the pipe. `tee` is the one that looks safe and
# is not (#1382): the log it writes is complete, and the status the pipeline reports is still tee's
# own 0. `cat`, `less`, `more`, `xargs` and `perl` answer the same way.
_TRUNCATORS = re.compile(
    r"""(?x)^\s*(
        tail | head | grep | rg | sed | awk | wc | sort | uniq | cut | jq | tr
      | tee | cat | less | more | xargs | perl
      | python3? | node
    )\b"""
)

# Either of these keeps the gate's own status reachable, so the shape is no longer the defect.
_PRESERVES = re.compile(r"PIPESTATUS|set\s+-o\s+pipefail|set\s+-[a-z]*o\s+pipefail")

_REASON = (
    "A gate piped into a filter reports the FILTER's exit code, not the gate's.\n"
    "Measured twice on 30 Aug 2026: `release_preflight.sh … | tail -60` came back exit 0 while\n"
    "its own last line read `[preflight] FAILED`, and `git switch main | tail -3` returned 0 after\n"
    "aborting, so the `&&` behind it ran anyway.\n\n"
    "Send the gate's output to a file and read the file:\n"
    "    <gate> > /tmp/…/gate.log 2>&1; echo \"EXIT=$?\"\n"
    "    tail -40 /tmp/…/gate.log\n"
    "Or keep the status reachable in the pipeline itself: `set -o pipefail`, or read\n"
    "`${PIPESTATUS[0]}` afterwards."
)


def _split_pipeline(command: str) -> list[str]:
    """Split on `|`, ignoring `||` and pipes inside quotes.

    Crude on purpose: a shell parser here would be a second implementation of bash, and this hook
    only has to recognise a SHAPE. Anything it cannot parse falls through as "not a pipeline",
    which is the fail-open side.
    """
    stages: list[str] = []
    buf: list[str] = []
    quote: str | None = None
    i = 0
    while i < len(command):
        ch = command[i]
        if quote:
            if ch == quote:
                quote = None
            buf.append(ch)
        elif ch in "'\"":
            quote = ch
            buf.append(ch)
        elif ch == "|":
            if i + 1 < len(command) and command[i + 1] == "|":
                buf.append("||")
                i += 2
                continue
            stages.append("".join(buf))
            buf = []
            if command[i + 1:i + 2] == "&":
                i += 2  # `|&` pipes stderr as well, and is a pipe all the same (#1370)
                continue
        else:
            buf.append(ch)
        i += 1
    stages.append("".join(buf))
    return stages


def _without_quoted(stage: str) -> str:
    """Blank out quoted spans — what sits inside quotes is DATA, never the command being run.

    Paid for within the hour this hook went live. It denied

        grep -n 'npx playwright test' scripts/e2e_local.sh | head -5

    because the gate pattern matched inside grep's own search string, and then denied the command
    that was fixing it, because the fix quoted the same example. A hook that blocks reading a file
    ABOUT a gate is exactly the noise that gets a hook switched off, so a stage is stripped
    of quoted text before it is judged.
    """
    out: list[str] = []
    quote: str | None = None
    for ch in stage:
        if quote:
            if ch == quote:
                quote = None
            out.append(" ")
        elif ch in "'\"":
            quote = ch
            out.append(" ")
        else:
            out.append(ch)
    return "".join(out)


def _split_commands(command: str) -> list[str]:
    """Split on `;`, `&&`, `||`, a newline and a lone `&` outside quotes — a pipe belongs to ONE of
    these, not to the line.

    The second false positive of the hour, and the sharper one:

        npx playwright test … > log 2>&1; echo "EXIT=$?"; grep -n rate auth.py | head -5

    Here the pipe is the grep's. Judging the whole line made the playwright run the "first stage"
    of a pipeline it has nothing to do with — its output already goes to a file, which is the very
    thing this hook asks for. So segments first, pipelines within a segment second.

    A newline and a lone `&` end a command too (#2176): `ls` on the line before made the piped
    vitest behind it the stage of a reader. A heredoc's body stays with the command that opens it,
    so a script written to a file is not read as lines of this one, and a backslash-newline joins.
    """
    out: list[str] = []
    buf: list[str] = []
    quote: str | None = None
    heredocs: list[tuple[str, bool]] = []  # (delimiter, `<<-` strips tabs) opened on this line
    no_heredoc = 0  # before this index a `<<` stands inside `$[...]` or `${...}`
    i = 0
    while i < len(command):
        ch = command[i]
        if quote:
            if ch == quote:
                quote = None
            buf.append(ch)
            i += 1
            continue
        if ch in "'\"":
            quote = ch
            buf.append(ch)
            i += 1
            continue
        if ch == "\\":
            buf.append(command[i : i + 2])
            i += 2
            continue
        # A `<<` in arithmetic is a shift, and a `&` there no end (#2228): `$((1<<2))` is one word.
        arithmetic = _arithmetic_end(command, i) if command.startswith("((", i) else None
        if arithmetic is not None:
            buf.append(command[i:arithmetic])
            i = arithmetic
            continue
        if command.startswith("$$", i):  # the PID, not the start of `${` or `$[`: `$${`
            buf.append("$$")
            i += 2
            continue
        # Up to the end of `$[1<<2]` or `${a[1<<2]}` a `<<` is no heredoc (#2235); the inside is still
        # split, so a gate in a `$(...)` there is judged: `${x:-$(true; npx vitest run | tail -5)}`.
        if i >= no_heredoc and command.startswith(("$[", "${"), i):
            no_heredoc = _bracket_end(command, i + 1) or 0
        opened = _HEREDOC.match(command, i) if i >= no_heredoc else None
        if opened:
            heredocs.append((next(g for g in opened.groups()[1:] if g is not None), bool(opened.group(1))))
            buf.append(opened.group(0))
            i = opened.end()
            continue
        if ch == "\n" and heredocs:
            # The body runs to its delimiter line, each heredoc in the order the line opened them.
            for delimiter, tabs in heredocs:
                while i < len(command):
                    end = command.find("\n", i + 1)
                    end = len(command) if end < 0 else end
                    buf.append(command[i:end])
                    line, i = command[i + 1 : end], end
                    if (line.lstrip("\t") if tabs else line) == delimiter:
                        break
            heredocs = []
            continue
        two = command[i : i + 2]
        if two in ("&&", "||"):
            out.append("".join(buf))
            buf = []
            i += 2
            continue
        lone = ch == "&" and command[i - 1 : i] not in ("<", ">", "|") and command[i + 1 : i + 2] != ">"
        if ch in ";\n" or lone:
            out.append("".join(buf))
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    out.append("".join(buf))
    return out


def _arithmetic_end(command: str, start: int) -> int | None:
    """Where the `((` at `start` ends when bash reads it as arithmetic, past its `))`; None when its
    first `)` at its own depth is not doubled (`((echo hi); …)` is two subshells)."""
    depth, quote = 0, None
    for i in range(start + 2, len(command)):
        ch = command[i]
        if quote:
            quote = None if ch == quote else quote
        elif ch in "'\"":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            if depth == 0:
                return i + 2 if command[i + 1:i + 2] == ")" else None
            depth -= 1
    return None


def _bracket_end(command: str, start: int) -> int | None:
    """Where the `[` or `{` at `start` ends, past its matching bracket; None when it does not close."""
    close = "]" if command[start] == "[" else "}"
    depth, quote, i = 0, None, start + 1
    while i < len(command):
        ch = command[i]
        if quote:
            quote = None if ch == quote else quote
        elif ch == "\\" or command.startswith("$$", i):
            i += 1
        elif ch in "'\"":
            quote = ch
        elif ch == "[" == command[start] or command.startswith("${", i) and close == "}":
            depth += 1  # in `${...}` only a `${` nests, not a bare `{`: `${s//{/}`
            i += ch == "$"
        elif ch == close:
            if depth == 0:
                return i + 1
            depth -= 1
        i += 1
    return None


def _is_gate(stage: str) -> bool:
    """Whether a pipeline's stage runs a gate, judged by the command the stage runs."""
    first = _without_quoted(stage)
    words = first.lstrip(" \t(").split()
    while words and re.match(r"^[A-Za-z_]\w*=", words[0]):
        words.pop(0)  # `VAR=value` before the command
    # Help is asked on the gate's own command line only: a `-h` on an earlier line or before a lone
    # `&` is another command's (`df -h /tmp`), and the preflight behind it still runs.
    own = re.split(r"\n|(?<![<>])&(?!>)", first.replace("\\\n", ""))[-1].split()
    if "--help" in own or "-h" in own:
        return False  # its help text checks nothing (#2111)
    command = words[0].rsplit("/", 1)[-1] if words else ""
    if command in _READERS:
        return False
    if command == "xargs":
        rest = words[1:]
        while rest and rest[0].startswith("-"):
            rest = rest[2:] if rest[0] in _XARGS_VALUE_OPTS else rest[1:]
        return _is_gate(" ".join(rest))
    if command == "git":
        return bool(_GIT_GATE.search(first))  # its words are git's: `git grep pytest` only reads
    return bool(_GATES.search(first) or _GATE_BY_PATH.match(first) or _GIT_GATE.search(first))


def _handed(segment: str) -> str | None:
    """The command line a segment hands to another shell — the string after `bash -c` (behind a
    wrapper too), or the words after `eval` — or None. A shell told `-o pipefail` keeps the gate's
    status itself, so it hands nothing to judge."""
    try:
        tokens = shlex.split(segment)
    except ValueError:
        return None
    for k, tok in enumerate(tokens):
        name = tok.rsplit("/", 1)[-1]
        if name == "eval":
            return " ".join(tokens[k + 1:])
        if name not in _SHELLS:
            continue
        j = k + 1
        while j < len(tokens) and tokens[j].startswith("-"):
            if tokens[j] in ("-o", "-O"):
                if tokens[j + 1:j + 2] == ["pipefail"]:
                    return None
                j += 2
                continue
            if not tokens[j].startswith("--") and "c" in tokens[j][1:]:
                return tokens[j + 1] if j + 1 < len(tokens) else None
            j += 1
        return None
    return None


def verdict(command: str) -> str | None:
    # A comment is never run: a `pipefail` or a pipe written only there keeps or pipes nothing (#1943).
    command = _uncommented(command)
    if not command or "|" not in command:
        return None
    if _PRESERVES.search(command):
        return None
    for segment in _split_commands(command):
        if "|" not in segment:
            continue
        inner = _handed(segment)
        if inner is not None and verdict(inner):
            return _REASON
        stages = _split_pipeline(segment)
        # A gate anywhere before a truncator loses its status to it, not only the first (#2176).
        for k in range(len(stages) - 1):
            if _is_gate(stages[k]) and any(_TRUNCATORS.match(s) for s in stages[k + 1:]):
                return _REASON
    return None


def main() -> int:
    try:
        data = json.load(sys.stdin)
        command = (data.get("tool_input") or {}).get("command") or ""
    except Exception:
        return 0  # fail open — see the module docstring
    reason = verdict(command)
    if reason is None:
        return 0
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": reason,
                }
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
