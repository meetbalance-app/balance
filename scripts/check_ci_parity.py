#!/usr/bin/env python3
"""Every step the preflight runs is run by CI too — or is named here as local-only, with why (#1367).

WHY THIS EXISTS. CONTRIBUTING.md and a comment in `ci.yml` said CI mirrors the full gate. Measured
on 24 September 2026: 54 of the 86 scripts the preflight runs were in no workflow — the NaN
absorbers on money paths, the frontend money guard, the landing's claims, the help and i18n gates,
the self-tests of the local hooks. A Dependabot pull request, an edit made on the website or a push
with `--no-verify` went past all of them. They now run in `ci.yml`'s "Preflight repo checks, second
layer" job, and this check keeps it that way: a stage added to `release_preflight.sh` that no
workflow runs fails here until it is added to one, or to `LOCAL_ONLY` with a reason.

IT READS COMMANDS, NOT TEXT (#1592). Its first version counted a script as run when a workflow NAMED
it anywhere — two comments, in `ci.yml` and `help-wiki.yml`, stood in for `check_ci_shards.py` and
`gen-help.mjs`, which no job ran — and it read only the first line of a stage, so `npm run
design:check`, `categories:names`, the read-model constraints and the frontend's English-only source
ran in no job while it reported every one covered. Both sides are now parsed the same way:

  · the preflight: each `run_stage` / `slow_stage` / `heavy_stage` command, its continuation lines
    and the body of its `bash -c '…'` included;
  · the workflows: each `run:` — one line, a block, or a matrix entry fed to `${{ matrix.*.run }}`
    — in its step's `working-directory:`;
  · on both, comments are dropped, a line ending in a backslash joins the next, and `cd` is
    followed (a subshell's ends with it).

What counts is what a command RUNS: a script in command position with its arguments (`python3
x.py --check`, `bash x.sh`, `node x.mjs`, `uv run python x.py`, `python -m scripts.x`), and an
`npm run` target in the package it runs in. The arguments are part of the step, so
`check_api_docs.py --source app` does not cover `--source ../frontend/src`. A target also counts
when a workflow runs its package.json command itself: `npx vitest run --coverage …`, sharded, is
`test:coverage`.

A STEP THAT CANNOT FAIL IS NOT A GATE (#1995). A command whose failure is swallowed (`… || true`,
`|| :`, `|| exit 0`, which reach back over the whole `&&`/`||` list; a pipe into a filter where
no `set -o pipefail` stands, #2111; the condition of an `if`, `elif`, `while` or `until`, whose
failure picks a branch under `bash -e` and fails nothing, #2157), a step with
`continue-on-error: true`, and every step of a workflow that runs on no `push` or `pull_request`
(a schedule, a dispatch by hand) let a change through whatever the script says, so none of them
counts as CI running it.

WHAT IT CANNOT SEE, printed on every run: a stage that calls a tool directly — ruff, mypy, pytest,
alembic, gitleaks, osv-scanner, lychee, markdownlint, sqlite3, diff — runs no script from the tree
and no npm target, so it is not counted; those are mirrored by hand. Nor does it check that a step
is reached: the job's own green is that proof.

Stdlib only; runs in the preflight and in CI.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
import textwrap
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PREFLIGHT = REPO / "scripts" / "release_preflight.sh"
WORKFLOWS = REPO / ".github" / "workflows"

#: Scripts the preflight runs that CI deliberately does not, each with the reason; any arguments.
LOCAL_ONLY: dict[str, str] = {
    "scripts/check_installed_hooks_match.py": "compares the hooks installed in THIS clone's .git/hooks; a runner installs none",
    "scripts/check_venv_points_here.py": "asks whether this machine's venv points at this checkout; a runner builds its own",
    "scripts/check_data_dir_owner.py": "reads the ownership of an installed backend/data; a checkout has none",
    "scripts/measure_categorisation.py": "measures one reader's hand-labelled truth against his own ledger; neither is in a checkout, by design",
    "landing/scripts/gen-og-image.mjs": "holds the share cards byte for byte to PNGs rendered on the maintainer's box; a runner's Chromium and fonts are not that box's, and the landing job refuses pixels by design",
    "scripts/check_awk_programs.py": "parses the awk programs under gawk for a box whose awk is mawk; a runner's awk is gawk, so CI runs them under it already",
    "scripts/unprivileged_restore_update_tests.sh": "runs the restore and update tests as a user that is not root, for a gate that runs as root; CI runs the backend suite as a runner user already",
}

#: One form of a script, with its arguments, that the preflight runs and CI deliberately does not,
#: while CI runs the script's whole form; each with the reason. Stale once the preflight stops running
#: the form or a gating workflow runs it.
LOCAL_ONLY_FORMS: dict[str, str] = {
    "scripts/check_dependency_licenses.py --skip-landing": "the gate's form on a box without the "
    "landing's packages, which lists the landing's licences as NOT RUN (#2661); CI installs all three "
    "and runs the whole form",
}

#: Scripts the preflight runs that CI runs only after the fact, on a schedule, on purpose: what they
#: read is not in a change. Each must be run by such a workflow, or it is stale.
SCHEDULED: dict[str, str] = {
    "scripts/check_ci_health.py": "reads the conclusions of CI's own past runs on main; a pull request "
    "cannot change them, so ci-health.yml asks every morning",
}

#: The workflows that gated every change until 6 November 2026 and since then run weekly and on dispatch
#: (the owner's "BALANCE TURBO MODE": one required check, fast.yml's `fast check`, per change; the full
#: run is the weekly backstop). What they run still counts as CI running it: the parity this check holds
#: is between the preflight and these runs, now a week behind a change rather than in front of it.
FULL_RUNS: frozenset[str] = frozenset({
    "ci.yml", "codeql.yml", "dependency-audit.yml", "docs.yml", "install-test.yml", "build-ceiling.yml",
    "zap-baseline.yml", "api-fuzz.yml",
})

_STAGE = re.compile(r'^[ \t]*(run_stage\w*|slow_stage|heavy_stage)[ \t]+"([^"$][^"]*)"[ \t]+(.*)$')
_BASH_C = re.compile(r"\bbash\s+-c\s+'([^']*)'")
_TRAILING_COMMENT = re.compile(r"\s+#(?:\s.*)?$")
_RUN_KEY = re.compile(r"^(\s*)(-\s+)?run:[ \t]*(.*?)\s*$")
_WORKDIR_KEY = re.compile(r"^(\s*)(-\s+)?working-directory:[ \t]*(\S+)")
_FLOW_RUN = re.compile(r'[{,]\s*run:\s*"((?:[^"\\]|\\.)*)"')
_MATRIX_RUN = re.compile(r"\$\{\{\s*matrix\.[\w.]+\.run\s*\}\}")
_ASSIGNMENT = re.compile(r"^[A-Za-z_]\w*=")
_CONTINUE_KEY = re.compile(r"^(\s*)(-\s+)?continue-on-error:[ \t]*true\b")
#: What stands after `||` when the command's failure is meant to be ignored.
_SWALLOWS = (["true"], [":"], ["exit", "0"])
_PIPEFAIL = re.compile(r"\bset\s+(?:-\w+\s+)*-\w*o\s+pipefail\b")
#: The events a workflow gates a change on; one that has neither runs after the fact.
_GATING_EVENTS = ("push", "pull_request", "pull_request_target", "merge_group")
#: Words in front of a command that do not change what it runs.
_PREFIXES = {"if", "then", "else", "elif", "do", "while", "until", "!", "{", "time", "exec", "nohup", "env", "sudo"}
#: The keywords a condition starts after, and those it ends at: what stands between them only picks a branch.
_CONDITION_OPENS = {"if", "elif", "while", "until"}
_CONDITION_CLOSES = {"then", "do", "else"}
_INTERPRETERS = {"python", "python3", "node", "bash", "sh"}
_UV_VALUE_OPTIONS = {"--project", "--directory", "--extra", "--with", "--python", "--group"}
_SCRIPT_SUFFIXES = (".py", ".sh", ".mjs", ".js")
_OPERATORS = set("();<>|&")


def _uncommented(text: str) -> str:
    return "\n".join(
        _TRAILING_COMMENT.sub("", line) for line in text.splitlines() if not line.lstrip().startswith("#")
    )


def _tokens(text: str) -> list[str]:
    """Shell words and operators; a line with an unbalanced quote is split on spaces, not dropped."""

    def lex(chunk: str) -> list[str]:
        lexer = shlex.shlex(chunk, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        lexer.commenters = ""
        return list(lexer)

    try:
        return lex(text.replace("\n", " ; "))
    except ValueError:
        out: list[str] = []
        for line in text.splitlines():
            try:
                out += lex(line)
            except ValueError:
                out += line.split()
            out.append(";")
        return out


def _plain(words: list[str]) -> list[str]:
    """The command without what only prefixes it: keywords, `VAR=value`, `env`, `uv run`, `npx`."""
    words = list(words)
    while words:
        if words[0] in _PREFIXES or _ASSIGNMENT.match(words[0]):
            words.pop(0)
        elif words[:2] == ["uv", "run"]:
            words = words[2:]
            while words and words[0].startswith("-"):
                if words.pop(0) in _UV_VALUE_OPTIONS and words:
                    words.pop(0)
        elif words[0] == "npx":
            words.pop(0)
            while words and words[0] in ("--yes", "-y"):
                words.pop(0)
        else:
            break
    return words


def commands(script: str, cwd: str = ".") -> list[tuple[str, list[str]]]:
    """(directory, words) for every simple command of a shell text, following `cd`."""
    text = re.sub(r"\\\n", " ", _uncommented(script))
    text = _BASH_C.sub(lambda m: "\n" + m.group(1) + "\n", text)
    # Without pipefail a pipeline's status is its last command's: the ones before it cannot fail it.
    pipefail = _PIPEFAIL.search(text) is not None
    out: list[tuple[str, list[str]]] = []
    saved: list[tuple[str, int]] = []
    words: list[str] = []
    redirect_target = False
    list_start = 0  # the first command of the and-or list being read: a `||` reaches back to it
    before_or: range | None = None  # the commands a `||` follows, until the next one is read
    last: int | None = None  # the command just read, None when it was a `cd`
    swallowed: set[int] = set()
    condition = False  # between `if`/`elif`/`while`/`until` and its `then`/`do`

    def flush() -> None:
        nonlocal cwd, words, before_or, last, condition
        for word in words:
            if word in _CONDITION_OPENS or word in _CONDITION_CLOSES:
                condition = word in _CONDITION_OPENS
            elif word not in _PREFIXES:
                break
        plain, words = _plain(words), []
        if not plain:
            return
        if before_or is not None and plain in _SWALLOWS:
            swallowed.update(before_or)
        before_or, last = None, None
        if plain[:1] == ["cd"]:
            cwd = os.path.normpath(os.path.join(cwd, plain[1] if len(plain) > 1 else "~"))
        else:
            last = len(out)
            if condition:
                swallowed.add(last)
            out.append((cwd, plain))

    for token in _tokens(text):
        if redirect_target:
            redirect_target = False
        elif token and set(token) <= _OPERATORS:
            if "<" in token or ">" in token:  # a redirection: it, its target, and an fd before it
                if words and words[-1].isdigit():
                    words.pop()
                redirect_target = True
                continue
            for mark in token:
                flush()
                if mark == "(":
                    saved.append((cwd, list_start))
                elif mark == ")" and saved:
                    cwd, list_start = saved.pop()
            if token == "||" and out:  # noqa: S105 — the shell's or-operator, not a password
                before_or = range(list_start, len(out))
            elif token in ("|", "|&") and last is not None and not pipefail:
                swallowed.add(last)
            elif ";" in token or token in {"&"}:
                list_start = len(out)
        else:
            words.append(token)
    flush()
    return [command for i, command in enumerate(out) if i not in swallowed]


def _script(cwd: str, path: str, args: list[str]) -> tuple[str, str] | None:
    where = os.path.normpath(os.path.join(cwd, path))
    outside = path.startswith("$") or where.startswith("$")  # a directory only the shell knows
    if outside or os.path.isabs(where) or where.startswith("..") or not where.endswith(_SCRIPT_SUFFIXES):
        return None
    return ("script", " ".join([Path(where).as_posix(), *args]))


def unit(cwd: str, words: list[str]) -> tuple[str, str] | None:
    """What one command runs: ("script", "path args…"), ("npm", "dir:target"), or None for a tool."""
    prog, args = words[0], words[1:]
    if prog == "npm":
        targets = [a for a in args[args.index("run") + 1 :] if not a.startswith("-")] if "run" in args else []
        return ("npm", f"{Path(cwd).as_posix()}:{targets[0]}") if targets else None
    if os.path.basename(prog) in _INTERPRETERS:
        while args and args[0].startswith("-"):
            flag = args.pop(0)
            if flag == "-m" and args:
                return _script(cwd, args[0].replace(".", "/") + ".py", args[1:])
            if flag in ("-c", "-e", "-p", "--eval", "--print"):  # code on the command line
                return None
        return _script(cwd, args[0], args[1:]) if args else None
    return _script(cwd, prog, args) if prog.endswith(_SCRIPT_SUFFIXES) else None


def units(script: str, cwd: str = ".") -> list[tuple[str, str]]:
    return [found for where, words in commands(script, cwd) if (found := unit(where, words))]


def stage_commands(text: str) -> list[tuple[str, str]]:
    """(name, command) for every stage of the preflight, the command whole."""
    lines = text.splitlines()
    out: list[tuple[str, str]] = []
    i = 0
    while i < len(lines):
        m = _STAGE.match(lines[i])
        i += 1
        if not m:
            continue
        kind, name, command = m.groups()
        # An open `bash -c '` or a trailing backslash carries the command onto the next line.
        while i < len(lines) and not _STAGE.match(lines[i]) and (
            _uncommented(command).count("'") % 2 or command.rstrip().endswith("\\")
        ):
            command += "\n" + lines[i]
            i += 1
        if kind == "heavy_stage":  # its first argument is the binary it needs, not the command
            command = re.sub(r'^("[^"]*"|\S+)', "", command, count=1)
        out.append((name, command))
    return out


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def _step_lines(lines: list[str], at: int, col: int) -> list[str]:
    """The lines of the step whose `run:` key sits at column `col` of line `at`."""
    lo = at
    while lo > 0 and not re.match(rf"^ {{{max(col - 2, 0)}}}- ", lines[lo]):
        lo -= 1
    hi = at + 1
    while hi < len(lines) and (not lines[hi].strip() or lines[hi].lstrip().startswith("#") or _indent(lines[hi]) >= col):
        hi += 1
    return lines[lo:hi]


def _working_directory(lines: list[str], at: int, col: int) -> str:
    """The `working-directory:` of the step whose `run:` key sits at column `col` of line `at`."""
    for line in _step_lines(lines, at, col):
        m = _WORKDIR_KEY.match(line)
        if m and len(m.group(1)) + len(m.group(2) or "") == col:
            return m.group(3).strip("\"'")
    return "."


def _may_fail(lines: list[str], at: int, col: int) -> bool:
    """True when the step carries `continue-on-error: true`: its red never fails the job."""
    return any(
        (m := _CONTINUE_KEY.match(line)) and len(m.group(1)) + len(m.group(2) or "") == col
        for line in _step_lines(lines, at, col)
    )


def gates_a_change(text: str) -> bool:
    """True when a workflow runs on a push or a pull request, not only on a schedule or by hand."""
    found = re.search(r"^on:[ \t]*(.*)$((?:\n(?:[ \t]+.*|[ \t]*))*)", text, re.MULTILINE)
    if not found:
        return False
    events = set(re.findall(r"[\w-]+", found.group(1))) | set(re.findall(r"^  ([\w-]+):", found.group(2), re.MULTILINE))
    return any(event in events for event in _GATING_EVENTS)


def workflow_steps(text: str) -> list[tuple[str, str]]:
    """(working directory, shell text) for every `run:` of one workflow, matrix entries fed in."""
    lines = text.splitlines()
    steps: list[tuple[str, str]] = []
    matrix: list[str] = []
    i = 0
    while i < len(lines):
        line, at = lines[i], i
        i += 1
        if line.lstrip().startswith("#"):
            continue
        flow = _FLOW_RUN.findall(line)
        if flow:
            matrix += [value.replace('\\"', '"') for value in flow]
            continue
        m = _RUN_KEY.match(line)
        if not m:
            continue
        col = len(m.group(1)) + len(m.group(2) or "")
        value = m.group(3)
        body: list[str] = []
        while i < len(lines) and (not lines[i].strip() or _indent(lines[i]) > col):
            body.append(lines[i])
            i += 1
        if _may_fail(lines, at, col):
            continue
        if value[:1] in ("|", ">"):
            script = textwrap.dedent("\n".join(body))
        elif len(value) > 1 and value[0] in "\"'" and value[-1] == value[0]:
            script = value[1:-1]
        else:
            script = " ".join([value, *(b.strip() for b in body)])
        steps.append((_working_directory(lines, at, col), script))
    fed = [step for step in steps if _MATRIX_RUN.search(step[1])]
    if not matrix:
        return steps
    if not fed:
        return steps + [(".", value) for value in matrix]
    out = [step for step in steps if step not in fed]
    for cwd, script in fed:
        out += [(cwd, _MATRIX_RUN.sub(lambda _m, v=value: v, script)) for value in matrix]
    return out


def _package_command(key: str) -> str | None:
    where, target = key.split(":", 1)
    try:
        scripts = json.loads((REPO / where / "package.json").read_text(encoding="utf-8")).get("scripts", {})
    except (OSError, ValueError):
        return None
    return scripts.get(target)


def _label(found: tuple[str, str]) -> str:
    if found[0] == "npm":
        where, target = found[1].split(":", 1)
        return f"npm run {target} (in {where})"
    return found[1]


def _path(found: tuple[str, str]) -> str:
    return found[1].split(" ", 1)[0]


def main() -> int:
    stages = [(name, units(command)) for name, command in stage_commands(PREFLIGHT.read_text(encoding="utf-8"))]
    preflight = {found for _, in_stage in stages for found in in_stage}
    blind = [name for name, in_stage in stages if not in_stage]
    if not preflight:
        print("[ci-parity] FAIL — no stage of the preflight ran a script or an npm target; the parser no longer fits it")
        return 1

    ci: set[tuple[str, str]] = set()
    after: set[str] = set()  # the scripts a workflow that gates no change runs
    ran: set[tuple[str, str]] = set()  # (directory, command): what a target's own command is held to
    for workflow in sorted(WORKFLOWS.glob("*.y*ml")):
        text = workflow.read_text(encoding="utf-8")
        gating = gates_a_change(text) or workflow.name in FULL_RUNS
        for cwd, script in workflow_steps(text):
            for where, words in commands(script, cwd):
                found = unit(where, words)
                if not gating:
                    after.update(_path(found) for found in [found] if found and found[0] == "script")
                    continue
                ran.add((where, " ".join(words)))
                if found:
                    ci.add(found)

    def in_ci(found: tuple[str, str]) -> bool:
        if found in ci:
            return True
        body = _package_command(found[1]) if found[0] == "npm" else None
        where = found[1].split(":", 1)[0]
        return bool(body) and any(w == where and f"{c} ".startswith(f"{body} ") for w, c in ran)

    local = {found for found in preflight if found[0] == "script"
             and (_path(found) in {*LOCAL_ONLY, *SCHEDULED} or found[1] in LOCAL_ONLY_FORMS)}
    uncovered = sorted(found for found in preflight - local if not in_ci(found))
    in_preflight = {_path(found) for found in preflight if found[0] == "script"}
    in_workflows = {_path(found) for found in ci if found[0] == "script"}
    stale = sorted(s for s in LOCAL_ONLY if s not in in_preflight or s in in_workflows)
    stale += sorted(s for s in SCHEDULED if s not in in_preflight or s in in_workflows or s not in after)
    stale += sorted(f for f in LOCAL_ONLY_FORMS if ("script", f) not in preflight or ("script", f) in ci)

    if uncovered or stale:
        print("[ci-parity] FAIL")
        for found in uncovered:
            print(f"  {_label(found)}: the preflight runs it and no workflow does — add it to ci.yml, "
                  f"or to LOCAL_ONLY in scripts/check_ci_parity.py with the reason")
        for s in stale:
            print(f"  {s}: on LOCAL_ONLY or SCHEDULED but the preflight no longer runs it, a gating "
                  f"workflow does, or (SCHEDULED) no scheduled one does — remove it")
    else:
        print(f"[ci-parity] OK — {len(preflight)} step(s) the preflight runs, each a script with its "
              f"arguments or an npm target: {len(preflight) - len(local)} run in CI, "
              f"{len(local)} local-only or scheduled with a reason")
    if blind:
        print(f"[ci-parity] not counted — {len(blind)} stage(s) run no script from the tree and no npm "
              f"target (a tool called directly), so whether CI runs them is not measured here: "
              f"{'; '.join(blind)}")
    return 1 if uncovered or stale else 0


if __name__ == "__main__":
    sys.exit(main())
