#!/usr/bin/env python3
"""A hook that only fires on a command that STARTS with something is a hook that mostly does not fire.

`gitleaks_precommit.py` carried `if: "Bash(git commit*)"` for weeks. That is a PREFIX pattern, so
it matched `git commit -m x` and not `git add -A && git commit -m x` — which is how a commit is
actually written when the staging and the commit belong together. Measured 22 August 2026: an
entire session's commits went through the compound form and the secret scan never ran once. The
hook itself was correct the whole time; its trigger was narrower than the thing it guards, and
nothing anywhere said so.

Nothing else in the repo reads `.claude/settings.json`, so this is the only place that can.

Run: python3 .claude/hooks/test_hook_wiring.py   (wired as a preflight stage)
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = ROOT / ".claude" / "settings.json"
HOOKS_DIR = ROOT / ".claude" / "hooks"

# Two hooks' own limits, READ from them rather than restated here: a copy of a number is a second
# number, and it drifts from the one the hook actually waits.
sys.path.insert(0, str(HOOKS_DIR))
import ask_before_push  # noqa: E402 — the hooks directory is on sys.path only from the line above
import fast_test_gate  # noqa: E402 — after the sys.path line, like the ones beside it
import gitleaks_precommit  # noqa: E402 — after the sys.path line, like the two beside it
import guard_ai_attribution  # noqa: E402 — after the sys.path line, like the ones beside it
import guard_commit_message  # noqa: E402 — after the sys.path line, like the ones above
import guard_pr_closes  # noqa: E402 — after the sys.path line, like the one above
import guard_protected_paths_bash  # noqa: E402 — after the sys.path line, like the ones above

# A PREFIX PATTERN CANNOT SEE THE RIGHT-HAND SIDE OF `&&`. Any Bash hook that must inspect the
# whole command line has to be registered without one; the hooks all re-check their own trigger in
# Python, where a substring test sees a compound command.
PREFIX_IF = re.compile(r"^Bash\([^*]*\*\)$")

# Hooks that guard something a compound command can reach. Named rather than inferred: a list that
# says "every Bash hook" would be an invitation to add an `if` and then add the hook here too.
MUST_SEE_COMPOUND = {
    "gitleaks_precommit.py",
    "guard_protected_paths_bash.py",
    "guard_commit_message.py",
    # The footer arrives on `gh pr create --body-file …`, which is never the first word of the
    # command that writes the file — so a prefix `if` would miss the exact shape it exists for.
    "guard_ai_attribution.py",
    # Same shape, same reason: the body file is written first and the `gh pr create` that reads
    # it is never the command's first word.
    "guard_pr_closes.py",
    "ask_before_push.py",
    # The gate this one guards is usually buried behind a `cd`: `cd frontend && npm run lint |
    # tail -2` is the shape it exists for, and a prefix `if` would miss every one of them.
    "no_piped_gate.py",
    # `gate_log_summary.py` is deliberately NOT here: it is a PostToolUse hook that reads a script
    # once it is written, never a command before it runs, so "can it see a compound command" is not
    # a question about it. Where it is wired is held below; what it decides, by its own test file.
}

# THE REST OF THE WIRING (#1382). Until then the two checks above were the only ones, and each of
# these was held by nothing:
#   * the path guard on all four file tools — NotebookEdit writes a file too;
#   * the protected-path notice after the file tools as well as after Bash. CLAUDE.md (#973)
#     records that the file-tool guard's denial was measured not arriving, which leaves this notice
#     as the one mechanism that sees an Edit land on a STOP path;
#   * the Stop gate at all, and every hook in this directory wired somewhere — a hook file nothing
#     runs reads as coverage;
#   * a timeout on every hook, above the hook's own budget where it has one. Below it the harness
#     kills the hook before it can say what happened, and a killed hook is a non-blocking error:
#     the command it guards goes ahead. The Stop gate had 320 s against a budget of 435.
FILE_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")

BUDGETS_S = {
    "fast_test_gate.py": fast_test_gate.STATUS_TIMEOUT_S
    + fast_test_gate.BACKEND_TIMEOUT_S
    + fast_test_gate.FRONTEND_TIMEOUT_S,
    # Reads the line within its own budget, then checks the bodies within one limit (#2547).
    "guard_pr_closes.py": guard_pr_closes.READ_BUDGET_S + guard_pr_closes.CHECK_TIMEOUT_S,
    "guard_ai_attribution.py": guard_ai_attribution.BUDGET_S,
    "gitleaks_precommit.py": gitleaks_precommit.BUDGET_S,
    # Refuses when its budget runs out (#1370), which only helps while the harness waits longer.
    "guard_commit_message.py": guard_commit_message.BUDGET_S,
    # Ask and refuse when theirs runs out (#1943), for the same reason.
    "ask_before_push.py": ask_before_push.BUDGET_S,
    "guard_protected_paths_bash.py": guard_protected_paths_bash.BUDGET_S,
}


def _registered(settings: dict) -> list[tuple[str, set[str], dict, str]]:
    """(event, matcher tools, hook entry, script name) for every hook in settings.json."""
    out = []
    for event, entries in settings.get("hooks", {}).items():
        for entry in entries:
            tools = set((entry.get("matcher") or "").split("|"))
            for hook in entry.get("hooks", []):
                name = (hook.get("command") or "").split("/")[-1].strip('"')
                out.append((event, tools, hook, name))
    return out


def _wiring_problems(settings: dict) -> list[str]:
    hooks = _registered(settings)
    problems: list[str] = []

    def wired(event, name, tool=None):
        return any(
            e == event and n == name and (tool is None or tool in t) for e, t, _h, n in hooks
        )

    for tool in FILE_TOOLS:
        if not wired("PreToolUse", "guard_protected_paths.py", tool):
            problems.append(
                f"guard_protected_paths.py is not wired before {tool} — that tool reaches a STOP "
                f"path unguarded."
            )
    # Monitor runs a shell command as Bash does (#1931): what it writes is reported the same way.
    for tool in ("Bash", "Monitor", *FILE_TOOLS):
        if not wired("PostToolUse", "notice_protected_changed.py", tool):
            problems.append(
                f"notice_protected_changed.py is not wired after {tool} — a write through it to a "
                f"STOP path is reported by nothing."
            )
    # A script is written by the file tools and by a heredoc in a shell command alike (#1943).
    for tool in ("Bash", "Edit", "Write", "MultiEdit"):
        if not wired("PostToolUse", "gate_log_summary.py", tool):
            problems.append(
                f"gate_log_summary.py is not wired after {tool} — a gate script written through it "
                f"is read by nothing."
            )
    if not wired("Stop", "fast_test_gate.py"):
        problems.append("fast_test_gate.py is not wired on Stop — a turn can end red.")

    # A module whose name starts with `_` is a helper the hooks import (`_shell_words.py`, #1943),
    # not a hook: it runs inside the hooks that import it, and its own test file holds it.
    on_disk = {p.name for p in HOOKS_DIR.glob("*.py") if not p.name.startswith(("test_", "_"))}
    for name in sorted(on_disk - {n for _e, _t, _h, n in hooks}):
        problems.append(
            f"{name} is in .claude/hooks/ and wired nowhere — a hook nothing runs reads as coverage."
        )

    for event, _tools, hook, name in hooks:
        timeout = hook.get("timeout")
        if not timeout:
            problems.append(
                f"{name} ({event}) has no timeout — the harness default then decides when it dies."
            )
        elif name in BUDGETS_S and timeout <= BUDGETS_S[name]:
            problems.append(
                f"{name} ({event}) is given {timeout}s against its own budget of "
                f"{BUDGETS_S[name]:g}s — the harness kills it before it can report, and a killed "
                f"hook lets the command through."
            )
    return problems


# THE MONITOR TOOL RUNS A SHELL COMMAND TOO (#1370), in the same shell environment as Bash, and
# every guard here was registered on Bash alone — so a write, a commit or a push started as a
# monitor met none of them. Each must be registered on both.
SHELL_TOOLS = ("Bash", "Monitor")

# ONE EXCEPTION, AND IT IS THE FILTER (#1370 review). `no_piped_gate.py` refuses a gate piped into a
# filter because the pipeline then reports the filter's exit code. A monitor's `<gate> 2>&1 | grep
# --line-buffered …` is the shape the Monitor tool is built on: its lines are the events, and nobody
# reads the status it ends with as the gate's verdict. Registered on Monitor it would refuse the
# watch the tool exists for, so it stays on Bash alone — and this names why.
NOT_ON_MONITOR = {"no_piped_gate.py"}


def main() -> int:
    settings = json.loads(SETTINGS.read_text())
    problems: list[str] = []
    seen: dict[str, set[str]] = {tool: set() for tool in SHELL_TOOLS}

    for entry in settings.get("hooks", {}).get("PreToolUse", []):
        tools = [t for t in SHELL_TOOLS if t in (entry.get("matcher") or "").split("|")]
        if not tools:
            continue
        for hook in entry.get("hooks", []):
            name = (hook.get("command") or "").split("/")[-1].strip('"')
            if name not in MUST_SEE_COMPOUND:
                continue
            for tool in tools:
                seen[tool].add(name)
            condition = hook.get("if")
            if condition and PREFIX_IF.match(condition):
                problems.append(
                    f"{name} is gated on {condition!r}, a PREFIX pattern — it cannot fire on "
                    f"`git add -A && …`, which is how the command is usually written. Drop the "
                    f"`if` and let the hook's own check decide; it already has one."
                )

    for tool in SHELL_TOOLS:
        missing = MUST_SEE_COMPOUND - seen[tool] - (NOT_ON_MONITOR if tool == "Monitor" else set())
        if missing:
            problems.append(
                f"not registered on {tool} at all: {', '.join(sorted(missing))} — a guard that "
                f"is not wired is not a guard."
            )

    problems += _wiring_problems(settings)

    if problems:
        print("[hook-wiring] " + f"{len(problems)} problem(s):")
        for problem in problems:
            print(f"  - {problem}")
        return 1

    print(
        f"[hook-wiring] OK — {len(seen['Bash'])} shell guard(s) can see a compound command on Bash, "
        f"{len(seen['Monitor'])} on Monitor (not there by design: {', '.join(sorted(NOT_ON_MONITOR))}); "
        "the file tools, the notice and the Stop gate are wired, and every timeout is above its hook's budget."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
