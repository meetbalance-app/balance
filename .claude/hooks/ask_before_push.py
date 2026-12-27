#!/usr/bin/env python3
"""PreToolUse gate — require explicit human approval for a risky `git push` or merge.

RISK-BASED SINCE 16 OCTOBER 2026 (the owner): an ordinary feature branch is pushed and its pull
request opened without a question; merging and what can rewrite or skip the protected history still
ask. Two forms pass, and only as the whole command line (`_standalone`): one command, `git` or `gh`
its first word, no second command, assignment, wrapper, expansion, redirection or subshell — what the
gate reads of the repository is then what the command runs against:

* `git [-C dir] push [-u|-q|-v|--progress] origin (HEAD|<b>):refs/heads/<b>`, the destination
  written in full and outside main, master, release/* and the merge queue's branches, `origin` this
  repository on GitHub with no `pushurl`, `insteadOf`, push mapping, mirror, `push.followTags`,
  `core.hooksPath` or `core.sshCommand` setting in any config, no `core.askpass`, `core.fsmonitor`,
  `credential.*`, `http.*`, `include.*` or `includeIf.*` setting outside the owner's global and system
  config, and no pre-push, reference-transaction, post-update or push-to-checkout hook. `git push
  origin <b>` still asks: its
  destination is implicit, and `push.default=upstream` or `remote.origin.push` can make it main;
* `gh pr create` (and `gh pr ready`, which never asked), unless gh would push a protected branch.

One form passes inside a script file the command runs (the owner, 4 November 2026), because the line
itself cannot push: `gh pr create` as a line of its own carrying `-R` and `--head` with a value that
cannot be empty (`_script_pr_create`). gh 2.103.2 pushes nothing when the value is not empty, and treats
an empty one as no `--head`, so `--head "$b"` keeps asking and `--head "${b:?}"` does not. The rest of
such a script is read as before.

Everything else still asks as before: `gh pr merge`, a force push in any spelling, `+refspec`,
`--delete`, `:ref`, `--tags`, `--mirror`, `--all`, a push to a protected ref or with no refspec,
`-c`/`GIT_*` settings, `--no-verify`, `gh api` ref writes and merges, and every form this gate cannot
read.

The history below describes the gate as it asked about every push.

CLAUDE.md's standing rule is "never commit or push without explicit approval,"
but nothing enforced it: the STOP-path guard and the gitleaks-on-commit hook are
real, yet the approval rule lived only in prose, so an allowlisted push (or a
slash command that instructs an autonomous push) went through silently. This hook makes the rule mechanical: on any `git … push` it returns a
PreToolUse `permissionDecision: "ask"`, so the operator is prompted every time.

Two deliberate departures from the linter/gitleaks hooks:

* **FAIL CLOSED, not open.** A linter that crashes should not block work, so
  those hooks fail open. An *approval gate* that fails open means "the hook
  crashed, so the push slipped through" — exactly the bug being fixed. So on ANY
  internal error (unreadable stdin, missing/odd fields) this hook still emits
  "ask". It never silently allows and never wedges the session.
* **No `if:` matcher scoping.** Wired with `matcher: "Bash"` and no `if`, so it
  sees every Bash command and can catch a push buried in a compound
  (`cd … && git push`) — a shape native to this repo (apply_update.sh uses
  `( cd backend && uv sync )`). It exits fast (code 0, no decision) for the
  common non-push case, so the added cost is ~one Python startup.

Reads the hook JSON on stdin; prints a PreToolUse decision as JSON on stdout.
The command is read as bash reads it, through the reader the guards share
(`_shell_words.py`, #1943): quoted values (e.g. `-c credential.helper='store
--file X'`) don't fool it, only the actual git subcommand — not the word "push"
in a commit message — triggers the ask, and a line continuation, `$'…'`, a
redirection before the subcommand, a `&` without a space, git by its exec path,
a variable, a function or a `--config-env` alias as the subcommand are read as
bash runs them. A subcommand it cannot read asks.

A push handed to another shell is still a push (#1382): `bash -c 'git push'`,
`sh -c "…"`, `eval 'git push'`, and `(git push)` / `$(git push)` / a backtick
form. shlex reads the first kinds as ONE quoted word and the last as a word glued
to its bracket, so none of them was `git` and none of them asked. The string a
shell is handed is now asked the same question, and a bracket is not part of a
name. `guard_commit_message.py` reads a commit the same way.

THE SAME READING AS THE SHELL GUARD (#1931). What runs inside `$(…)` is found by the
reader the guards share (`_shell_words.substitutions`, #1943), which ends a body where
it ends the word, so `x=$(git push)` and `T="$(gh release create …)"`
ask, and a heredoc whose reader takes it as text is taken out first (`_text_heredocs`),
so a commit message that only talks about a push does not — but a `$(…)` or a backtick
in the body of one whose delimiter is unquoted runs, and asks. An alias is read with its
helpers too, by its name in any case, as git reads it: one the command defines
(`git config alias.pu push`, `-c alias.…`, `GIT_CONFIG_KEY_<n>`), one in git's config
where the command runs (behind a `cd` or a `-C`), and a gh alias (`gh alias set`, or
gh's own `config.yml`). A release or a merge written through `gh api` asks as a ref does. So do a
trap's command, the string `env -S` splits, a here-string or an `echo` fed to a shell, `${IFS}`
between two words and an array in the command's place (#2177). Since #2228 a
merge, a branch update or a ref write through `gh api` or GraphQL, a script run by
its path or behind `find -exec`/`xargs`, a make recipe and an npm script where they
run, a `mapfile -C` callback, a word IFS splits and a value arithmetic evaluates are
read too; and on the command line a shell or `eval` of text it cannot read asks
(Besluit A), and so does code for another language that names a push (Besluit D). And an
internal error asks: a hook that exits 1 is a hook error to the harness, which then
runs the command. Since #2690 so do a name that steers git or gh handed to a command, gh's pager,
editor or browser that pushes, an exported function, a nameref or a brace form of a startup name,
and a gh alias definition behind `find -exec` or `xargs` or inside a script (the full list is in
docs/rules/working-practice.md).
"""
import fnmatch
import functools
import itertools
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path

# The reading of a command the guards share (#1943) lives beside this file. An import that fails
# leaves `sw` unset, and main() asks: exiting 1 here would be a hook error, which lets the push by.
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import _shell_words as sw
except Exception:
    sw = None

_ASK_REASON = (
    "This push or merge needs your explicit approval — CLAUDE.md: only a feature branch pushed "
    "as `origin <b>:refs/heads/<b>` and `gh pr create` pass; a merge, a force push, a protected "
    "ref, a tag, a delete and any form the gate cannot read ask. Approve to go on, or decline to hold."
)
_FAIL_REASON = (
    "Push gate could not read the tool input reliably; asking for approval "
    "(fail-closed — this gate never silently allows a push)."
)
_ERROR_REASON = (
    "Push gate failed while reading this command; asking for approval "
    "(fail-closed — this gate never silently allows a push)."
)
_TIME_REASON = (
    "Push gate ran out of its time budget before it finished reading this command; asking for "
    "approval (fail-closed — a hook the harness stops at its timeout lets the command through)."
)

# THE GATE'S OWN BUDGET (#1943). The harness stops a hook at the timeout settings.json gives it, and a
# stopped hook is a non-blocking error: the command it was reading runs, push or not. So the gate
# stops its own reading first, below that timeout, and asks — as the commit guard and the secret scan
# refuse when theirs runs out. Counted from the moment the module loads; `test_hook_wiring.py` holds
# the setting above it.
BUDGET_S = 7.0
_STARTED = time.monotonic()


class _OutOfTime(BaseException):
    """The budget ran out: a BaseException, so no `except Exception` on the way swallows it."""


def _out_of_time(_signum, _frame):
    raise _OutOfTime


# PAST A BOUND IT READS TO, THE GATE ASKS (Besluit A of #2228, its final review). Each bound — the
# scripts, their depth, a find's files, a makefile's size, its rules, the makes deep, the lines a
# quote joins, a script's size — stopped the reading and asked nothing, so a push just past one went
# out unasked. The shared reader's own (`sw.PastCap`), so the discard rule, which reads through some
# of these, catches it and refuses while the tree holds work.
class _PastCap(getattr(sw, "PastCap", Exception)):
    """The reading reached one of its bounds: what lies past it is unread."""


_CAP_REASON = (
    "Push gate reached a bound of what it reads (scripts, depth, size or rules) before it finished "
    "this command; asking for approval (fail-closed — what it did not read may push)."
)

# Shells that run the string after `-c` as a command line of their own.
_SHELLS = {"bash", "sh", "zsh", "dash", "ksh", "ash", "hush", "mksh"}
# Those that read a `$'…'` as sh does (#2554): /bin/sh is dash here.
_SH = {"sh", "dash"}

# Where a git alias is looked up: the directory the payload says the shell is in (set in `main`).
_CWD = [Path.cwd()]
# How deep an alias that names another is followed; git refuses a loop, this stops anyway.
_MAX_ALIAS_DEPTH = 4
# Set while a line of a script the command runs is read: there, what it cannot read asks nothing.
_IN_SCRIPT = [False]
# How deep a function called inside a function is followed.
_MAX_CALLS = 4

# A variable assignment (`G=git`).
_ASSIGNMENT = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", re.DOTALL)


def _shell_c_string(args):
    """The string `bash -c '<string>'` (or `-lc`, `-o pipefail -c`, …) is handed, or None."""
    at, letters = _shell_operand(args)
    # Without `-c` the operand is a script file: what it runs is not in this command.
    return args[at] if "c" in letters and at < len(args) else None


# A shell's long options that take the next word as their value (#2228).
_SHELL_LONG_VALUES = {"--rcfile", "--init-file"}


def _shell_operand(args):
    """(the index in a shell's `args` of its first operand — its script, or its `-c` string — and
    the letters of its `-` options), as bash reads them: `-o`, `-O`, `+o` and `+O` take the next
    word, so do `--rcfile` and `--init-file`, any other `--long` none, and `-` or `--` ends them
    (#2228: `--rcfile /dev/null` and `+x` were read as the script)."""
    k, letters = 0, ""
    while k < len(args):
        a = args[k]
        if a in ("-", "--"):
            return k + 1, letters
        if a.startswith("--"):
            k += 2 if a in _SHELL_LONG_VALUES else 1
            continue
        if a[:1] not in ("-", "+") or len(a) < 2:
            break
        letters += a[1:] if a[0] == "-" else ""
        k += 2 if "o" in a[1:] or "O" in a[1:] else 1
    return k, letters


def _shell_rcfiles(args):
    """The file `--rcfile` or `--init-file` names, which an interactive shell (`-i`) runs before its
    script or its `-c` string (#2228 review: skipped as an option, a push in it went unasked)."""
    at, letters = _shell_operand(args)
    if "i" not in letters:
        return []
    return [args[k + 1] for k in range(min(at, len(args)) - 1)
            if args[k] in _SHELL_LONG_VALUES and args[k + 1] != "/dev/null"]


def _shell_c_pushes(args, assigned=None, where=None, sh=False):
    """True when `bash -c '<string>'` (or `-lc`, `-o pipefail -c`, …) is handed a string that pushes;
    with `sh`, as sh reads it too (#2554)."""
    string = _shell_c_string(args)
    if string is None:
        return False
    return _handed_pushes([string], assigned, where) or sh and _sh_text_pushes(
        string, lambda s: _handed_pushes([s], assigned, where))


def _handed_pushes(words, assigned, where):
    """True when the command line `words` hand to `eval`, a trap or a shell pushes: as written, or as
    what an `echo` or a `printf` in a substitution there prints (#2228)."""
    line = " ".join(words)
    if _is_git_push(line, assigned, where=where):
        return True
    readings = _handed_readings(words)
    if readings is None:
        return not _IN_SCRIPT[0]  # Besluit A: a line it cannot read, run by eval or a shell, asks
    return any(r != line and _is_git_push(r, assigned, where=where) for r in readings)


def _emit_ask(reason):
    """Print an `ask` PreToolUse decision and exit — the only way out on a match."""
    signal.setitimer(signal.ITIMER_REAL, 0)  # the answer is written whole, whatever the budget says
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
            "permissionDecisionReason": reason,
        }
    }))
    sys.exit(0)


# A HEREDOC'S BODY IS COMMANDS UNLESS ITS READER IS KNOWN TO TAKE IT AS TEXT (#1931 stop-2 review).
# Taking out every body the shell guard calls data let `bash -s -- x <<EOF`, `cat <<EOF | env bash`,
# `source /dev/stdin <<EOF` and a script written and then run push unasked: that guard knows the
# shells it names, not every road a body takes to one. A body is taken out for these readers only:
# git's message on stdin, gh's body on stdin, a `cat` or `tee` into a file, and a `cat` whose output
# a `$(…)` takes as a value. Any other stays in the line.
# AND ONLY WHEN NOTHING RUNS IT AFTERWARDS (#1931, third review). A file runs without being named —
# a git hook, a Makefile, a login file, a script directory, a listing fed to a runner — and a reader
# can be a function of that name. So the file may not stand where something runs it (`_runs_from`),
# the reader is the command itself, and every other command in the line runs no file (`_inert`).
_STDIN_TEXT_FLAGS = {"git": {"-F", "--file"}, "gh": {"-F", "--body-file", "--notes-file"}}
_GH_TEXT_COMMANDS = {"pr", "issue", "release"}
_INERT = {"cat", "ls", "wc", "grep", "head", "tail", "echo", "printf"}
_INERT_GIT = {"add", "diff", "status", "log", "show"}
# A directory something runs files from, and a name a tool runs: a dot file or directory
# (`.git/hooks`, `.bashrc`, `.envrc`), hooks, scripts, bin and `*.d` directories, a Makefile, an rc
# or login file.
_RUNS_FROM_DIR = re.compile(r"\..+|.*hooks|scripts|s?bin|.+\.d")
_RUNS_AS_NAME = re.compile(r"\..+|(GNU)?[Mm]akefile|.+\.(mk|mak)|.*(rc|profile)|bash_log(in|out)"
                           r"|z(shenv|login|logout)|environment|crontab")
# A redirection, its target glued or the next word; `>(…)` and `<(…)` are words, not redirections.
_REDIRECTION = re.compile(r"^(\d*|&)(<<<|<<-?|>>|>\||>&|>|<)(?!\()(.*)$", re.DOTALL)
_KEYWORDS = {"do", "then", "else", "elif", "if", "while", "until", "{", "!", "time"}


def _text_heredocs(command, captured=False):
    """(the command with the bodies a reader takes as text taken out, [(body, delimiter quoted)] of
    every heredoc in it). `captured`: a `$(…)` takes what the command prints as a value."""
    from guard_protected_paths_bash import _HEREDOC_OPEN_RE, _opens_heredoc

    lines = command.split("\n")
    found, i = [], 0  # (opener line, its match, first body line, delimiter line)
    while i < len(lines):
        opener, i = i, i + 1
        for m in _HEREDOC_OPEN_RE.finditer(lines[opener]):
            if not _opens_heredoc(lines[opener], m.start()):
                continue
            delim = m.group(2) or m.group(3) or m.group(4)
            end = i
            while end < len(lines) and (lines[end].lstrip("\t") if m.group(1) else lines[end]) != delim:
                end += 1
            if end >= len(lines):
                continue  # never delimited: no heredoc, and its lines stay commands
            found.append((opener, m, i, end))
            i = end + 1
    bodies = {k for _o, _m, first, end in found for k in range(first, end + 1)}
    docs, taken = [], set()
    for opener, m, first, end in found:
        docs.append(("\n".join(lines[first:end]), m.group(4) is None or "\\" in m.group(0)))
        # The rest of the line is every command but this reader; a body is no command, its reader is.
        elsewhere = [text for k, text in enumerate(lines) if k != opener and k not in bodies]
        if _reads_as_text(lines[opener], m.start(), elsewhere, captured):
            taken.update(range(first, end + 1))
    return "\n".join(text for k, text in enumerate(lines) if k not in taken), docs


def _reads_as_text(line, pos, elsewhere, captured):
    """Whether the command on `line` whose heredoc opens at `pos` takes the body as text, never as
    commands; `elsewhere` is the rest of the command line, where a file it writes could be run."""
    from guard_protected_paths_bash import _split_outside_quotes

    head, tail = _split_outside_quotes(line[:pos]), _split_outside_quotes(line[pos:])
    start, stop = pos - len(head[-1][1]), pos + len(tail[0][1])
    if len(tail) > 1 and tail[1][0] == "|":
        return False  # piped on: what reads it next is not known to take it as text
    try:
        args, outputs = _redirections(shlex.split(line[start:stop]))
    except ValueError:
        return False
    # The command itself: an assignment (`PATH=…`, `GIT_EDITOR=…`) or a path may make it another.
    word = args[0].lstrip("(") if args else ""
    if ("/" in word and not word.startswith(("/bin/", "/usr/bin/"))) or _ASSIGNMENT.match(word):
        return False
    name, rest = word.rsplit("/", 1)[-1], args[1:]
    if name in _STDIN_TEXT_FLAGS:
        if name == "git":
            while rest and rest[0].startswith("-"):
                rest = rest[2:] if rest[0] in sw.GIT_VALUE_OPTIONS else rest[1:]
        if rest[:1] not in ([["commit"], ["tag"], ["notes"]] if name == "git" else [[c] for c in _GH_TEXT_COMMANDS]):
            return False
        if not _message_from(rest, _STDIN_TEXT_FLAGS[name], {"-"}) or any(_edits(a) for a in rest):
            return False
        files = []
    elif name in ("cat", "tee"):
        files = outputs + ([a for a in rest if not a.startswith("-")] if name == "tee" else [])
        if not files and not (captured and name == "cat"):
            return False  # what it prints goes on, unless it is the value of a `$(…)`
        if any(_runs_from(f) for f in files):
            return False
    else:
        return False
    others = "\n".join([line[:start] + " " + line[stop:], *elsewhere])
    return not any(_may_run(f, others) for f in files) and _inert(others, files)


def _redirections(words):
    """(the words that are not redirections, the files written on stdout)."""
    args, outputs, k = [], [], 0
    while k < len(words):
        m = _REDIRECTION.match(words[k])
        if not m:
            args.append(words[k])
        else:
            fd, op, target = m.groups()
            if not target and k + 1 < len(words):
                k, target = k + 1, words[k + 1]
            if op in (">", ">>", ">|") and fd in ("", "1", "&"):
                outputs.append(target)
        k += 1
    return args, outputs


def _message_from(args, flags, sources):
    """Whether `args` read a message from one of `sources` through one of `flags`."""
    sources = {os.path.normpath(os.path.expanduser(s)) for s in sources}
    pairs = [(a, b) for a, b in zip(args, args[1:], strict=False) if a in flags]
    pairs += [a.split("=", 1) for a in args if a.partition("=")[0] in flags and "=" in a]
    return any(os.path.normpath(os.path.expanduser(b)) in sources for _a, b in pairs)


def _edits(arg):
    """Whether `arg` opens an editor on the message, which then runs the file it is given: `-e`
    alone or in a cluster, `--edit`, `--editor`, and a prefix of either, as git reads one."""
    flag = arg.partition("=")[0]
    if flag.startswith("--"):
        return len(flag) > 2 and ("--edit".startswith(flag) or "--editor".startswith(flag))
    return bool(re.match(r"-[A-Za-z]*e", flag))


def _runs_from(path):
    """Whether a file written to `path` may run without being named: it stands where something runs
    files from, has a name a tool runs, is an executable `cat >` keeps the mode of, or its path
    cannot be read here. Judged on the path as written and on where a link leads."""
    if path == "/dev/null":
        return False
    path = os.path.expanduser(path)
    if re.search(r"[$`*?\[{(]", path) or path.startswith(("/dev/", "/proc/", "/sys/", "/etc/")):
        return True
    full = os.path.join(str(_CWD[0]), path)  # an absolute path stays itself
    for where in (os.path.normpath(full), os.path.realpath(full)):
        parts = [p for p in where.split("/") if p not in ("", ".", "..")]
        if parts and _RUNS_AS_NAME.fullmatch(parts[-1]) or any(_RUNS_FROM_DIR.fullmatch(p) for p in parts[:-1]):
            return True
    return os.path.isfile(full) and os.access(full, os.X_OK)


def _inert(text, files):
    """Whether every command in `text` runs no file: an `_INERT` reader, `sed -n` printing a range, a
    git that reads (`_INERT_GIT`), and a git or gh that takes one of `files` as its message. A
    function or an assignment is no such command, and neither is a `$(…)` or a process substitution."""
    from guard_protected_paths_bash import _split_outside_quotes

    if re.search(r"\$\(|`|<\(|>\(", text):
        return False
    for _op, segment in _split_outside_quotes(text):
        try:
            words, _out = _redirections(shlex.split(segment))
        except ValueError:
            if segment.lstrip().startswith("#"):
                continue
            return False
        if not words or words[0].startswith("#"):
            continue
        name, args = words[0], words[1:]
        if name in _INERT:
            continue
        if name == "sed" and args[:1] == ["-n"] and len(args) > 1 and re.fullmatch(
                r"(\d+|\$)(,(\d+|\$))?p", args[1]) and not any(a.startswith("-") for a in args[2:]):
            continue
        if name == "git":
            while args[:1] == ["-C"] and len(args) > 1:
                args = args[2:]
            if args[:1] and args[0] in _INERT_GIT:
                continue
            if args[:1] and args[0] in ("commit", "tag", "notes") and _message_from(
                    args, _STDIN_TEXT_FLAGS["git"], files) and not any(_edits(a) for a in args):
                continue
        if name == "gh" and args[:1] and args[0] in _GH_TEXT_COMMANDS and _message_from(
                args, _STDIN_TEXT_FLAGS["gh"], files) and not any(_edits(a) for a in args):
            continue
        return False
    return True


def _may_run(path, text):
    """Whether `text` may run the file `path`: a word names it, other than as the value of a flag a
    message is read from, or a glob that matches it does, or a script or a command is named by a
    variable or a glob."""
    from guard_protected_paths_bash import _split_outside_quotes

    base = path.rstrip("/").rsplit("/", 1)[-1]
    reads = {"-F", "--file", "--body-file", "--notes-file"}
    for _op, segment in _split_outside_quotes(text):
        try:
            words = shlex.split(segment)
        except ValueError:
            if base in segment:
                return True
            continue
        for k, word in enumerate(words):
            if word.partition("=")[0] in reads or (k and words[k - 1] in reads):
                continue
            if base in word or (re.search(r"[*?[]", word) and fnmatch.fnmatch(base, word.rsplit("/", 1)[-1])):
                return True
        while words and (words[0] in _KEYWORDS or _ASSIGNMENT.match(words[0])):
            words = words[1:]
        if any(re.search(r"[$`*?]|\[[^\[]", w) for w in _scripts_run(words) + words[:1]):
            return True
    return False


def _is_git_push(command, *args, **kwargs):
    """`_reads_push`, counting how deep the readings nest: only the command line itself (depth 1,
    `_PLAIN_OK` set) may hold a push or a gh command that passes unasked. A nested reading is
    answered once for the same text and arguments: a `$(…)` in the command's place is read both as a
    value and as the command, so each level nested across lines doubled the work (#2556)."""
    try:
        # A text that nests no reading of its own is cheaper to read again than to key (#2556 review).
        nests = _NESTS.search(str(command))
        key = _key((command, args, kwargs, _IN_SCRIPT[0])) if _NESTING[0] and nests else None
        hash(key)
    except (TypeError, RecursionError):
        key = None  # an argument of another kind: read it again
    if key in _ANSWERED:
        return _ANSWERED[key]
    _NESTING[0] += 1
    try:
        answer = _reads_push(command, *args, **kwargs)
    finally:
        _NESTING[0] -= 1
        if not _NESTING[0]:
            _ANSWERED.clear()  # it holds the texts it was asked about: no longer than the reading
            _HELD[0] = 0
    if key is not None:
        # The texts a key holds would otherwise live past the readings that built them: past 64 MB
        # (each counted at each key, shared or not, with its parts) what was answered is let go.
        _HELD[0] += _size(key)
        if _HELD[0] > _MAX_HELD:
            _ANSWERED.clear()
            _HELD[0] = 0
        else:
            _ANSWERED[key] = answer
    return answer


_NESTS = re.compile(r"\$\(|`|[<>]\(")
_ANSWERED = {}  # nested readings already answered, by what they read (#2556)
_HELD = [0]  # the bytes of text its keys hold
_MAX_HELD = 64 * 1024 * 1024
# Past this many parts a reading is not kept: walking a line's many variables for each `$(…)` cost
# more than reading it again (#2556 review: 1000 variables and 1000 `$(…)` took 5 s and 320 MB).
_MAX_KEY_PARTS = 256


def _size(key):
    """The bytes a key of `_ANSWERED` holds: its texts, and about 100 for each part around them."""
    if isinstance(key, (str, bytes)):
        return 100 + sys.getsizeof(key)  # an emoji is 4 bytes a character (#2556 review)
    return 100 + (sum(map(_size, key)) if type(key) is tuple else 0)


def _key(value, left=None):
    """`value` as a key of `_ANSWERED`, with the type of each part: a `sw.Unread` is not the text
    it equals. It holds the texts themselves, not copies (a copy of a 10 MB variable per reading
    took gigabytes); a part of a kind it does not know, a container that holds more than its
    items, or more than `_MAX_KEY_PARTS` parts raises `TypeError`."""
    left = [_MAX_KEY_PARTS] if left is None else left
    left[0] -= 1
    if left[0] < 0:
        raise TypeError("too many parts")
    if type(value) is dict:
        return dict, tuple((_key(k, left), _key(v, left)) for k, v in value.items())
    if type(value) in (list, tuple, set, frozenset):
        return type(value), tuple(_key(v, left) for v in value)
    if isinstance(value, str) and any("__slots__" in vars(kind) for kind in type(value).__mro__[:-2]):
        raise TypeError(type(value).__name__)  # a subclass of str that holds more in slots
    if isinstance(value, (str, int, float, bytes, Path)) or value is None:
        more = getattr(value, "__dict__", None)  # what a subclass of str may carry beside its text
        return type(value), value, _key(more, left) if more else None
    raise TypeError(type(value).__name__)


def _reads_push(command, outer=None, depth=0, where=None, captured=False, params=None, defined=None,
                calls=0, aliases=None):
    """True if `command` pushes in any segment (compound-safe): `git … push`, or a gh command that does.

    The line is cut and its words read by the reading the guards share (`_shell_words`, #1943), so
    the subcommand is what bash hands git. `outer` holds the variables an enclosing command line
    set, for a string it hands to `eval` or `bash -c`; `depth` counts the aliases expanded on the
    way here; `where` is the directory the command runs in, where a git alias is looked up;
    `captured` says a `$(…)` takes what this command prints as a value; `params` are the arguments
    of the function call whose body this is, `defined` the functions the line defines, `calls`
    how deep the calls go, and `aliases` the git aliases the enclosing git call defined.
    """
    from guard_protected_paths_bash import (
        _command_aliases,
        _exported_aliases,
        _heredocs,
        _received_aliases,
    )

    # The body of a heredoc another language reads is its code (Besluit D, #2228).
    heredocs = _heredocs(command)[1]
    if any(kind == "code" and _CODE_PUSHES.search(body) for kind, body, _quoted in heredocs):
        return True
    command, docs = _text_heredocs(command, captured)  # a body read as text runs nothing
    # A function's definition runs nothing; its body runs where it is called (#1943).
    found, command = sw.functions(command)
    defined = {name: [*(defined or {}).get(name, []), *found.get(name, [])] for name in {*(defined or {}), *found}}
    assigned = sw.assignments(command, outer, refills=not _IN_SCRIPT[0])
    # Besluit A: a shell runs the body of its heredoc as expanded, and a `$(…)` or a variable this
    # cannot know there may print any command (#2228 review).
    if not _IN_SCRIPT[0] and any(kind == "shell" and not quoted and _expands_unread(body, assigned)
                                 for kind, body, quoted in heredocs):
        return True
    env = sw.Env(assigned, params)
    # But the shell expands `$(…)` and backticks in the body of a heredoc whose delimiter is
    # unquoted, whatever reads it (#1931 review): `cat <<EOF > x` holding `$(git push)` pushes.
    expanded = [inner for body, quoted in docs if not quoted
                for inner in sw.substitutions(_joined(body), heredoc=True)]
    # …and arithmetic runs one a variable's value holds (#2228).
    expanded += sw.arithmetic_bodies(command, assigned)
    if any(_is_git_push(inner, assigned, depth, captured=True, params=params, defined=defined, calls=calls)
           for inner in sw.substitutions(command) + expanded):
        return True
    git_aliases = {**(aliases or {}), **_command_aliases(command, assigned, prefixes=False, defined=defined)}
    # An exported alias reaches git only if the export ran: without it, git runs the config's (#2177).
    doubtful = _exported_aliases(command, assigned, defined)
    alias_readings = [git_aliases] + ([{k: v for k, v in git_aliases.items() if k not in doubtful}] if doubtful else [])
    gh_aliases = {**_gh_config_aliases(), **_gh_command_aliases(command)}
    here = where or _CWD[0]
    called = set()
    printed = []  # what the command before a pipe prints: a shell after it runs that (#2177)
    # Everything this line prints: a group or a compound command piped into a shell hands it any of
    # it (`{ echo …; } | bash`), and this does not follow which (#2177 review).
    all_printed = []
    readable = True  # whether this reads what the command before a pipe hands on (#2228)
    keywords = sw.keyword_mode(command)
    for op, segment in sw.split(command):
        cmd = sw.with_keywords(sw.simple(segment)) if keywords else sw.simple(segment)
        # A quote or a substitution that never closes is not evidence that the segment holds no push.
        if cmd.unterminated and re.search(r"\bgit\b", segment) and re.search(r"\bpush\b", segment):
            return True
        environment = sw.environment(assigned, cmd)
        fed, printed = (printed if op == "|" else []), []
        fed_readably, readable = readable or op != "|", False
        strings = [r[0] for o, t in cmd.redirections if t is not None and o.endswith("<<<")
                   for r in sw.expand(t, env, split=False)]
        # Besluit A (10 October 2026): a shell that runs what it cannot read asks — fed by a pipe,
        # a process substitution or a here-string this cannot read. Only a question, and only on
        # the command line itself: a script it reads keeps the rule of 26 September.
        unread_input = not fed_readably or any(isinstance(t, sw.Unread) and re.search(r"[$`]", t) for t in strings) or any(
            o in ("<", "0<") and any(part[0] == "run" for part in t.parts) for o, t in cmd.redirections if t is not None)
        for argv in sw.argvs(cmd.words, env):
            # A `cd` moves where the git after it looks an alias up (#1931 review); one it cannot
            # resolve leaves it where it was.
            if len(argv) > 1 and argv[0] in ("cd", "pushd"):
                here = _resolve_dir(os.path.expanduser(argv[1]), [here]) or here
            # `gh release create`, `gh repo sync` and a ref written through `gh api` were read only
            # inside a script the command ran; typed directly, or handed to `bash -c`, they went
            # through unasked (#1712).
            if _gh_pushes(argv, gh_aliases, assigned, here, env_names=environment):
                return True
            runs, wrapped, _dirs = sw.unwrapped(argv)
            # A text a shell runs pushes as bash reads it, or, run by sh, as sh reads it (#2554).
            judge = functools.partial(_is_git_push, outer=assigned, depth=depth, where=here,
                                      params=params, defined=defined, calls=calls)
            sh = bool(runs) and runs[0].rsplit("/", 1)[-1] in _SH
            runs_push = functools.partial(_sh_runs_push, judge=judge, sh=sh)
            if _hands_shell_startup(cmd, argv, runs, wrapped, judge, environment):
                return True
            if (_hands_steering(cmd, argv, runs, wrapped, assigned, here) or _exports_function(runs)
                    or _declares_unread(runs) or _gh_given_command_pushes(runs, environment, wrapped, judge)):
                return True
            if _gh_alias_definition_pushes(runs, judge, assigned, here):
                return True
            # A shell that reads its commands from stdin runs a here-string, and what an `echo` or a
            # `printf` in front of the pipe prints (#2177).
            if _runs_stdin(runs) and (unread_input and not _IN_SCRIPT[0] or any(map(runs_push, [*fed, *strings]))):
                return True
            # A shell or `source` whose script is a process substitution runs what that prints (#2228).
            for script in _scripts_run(list(runs)):
                readings = _handed_readings([script]) if isinstance(script, sw.Unread) and script.startswith("<(") else []
                if readings is None and not _IN_SCRIPT[0] or any(map(runs_push, readings or [])):
                    return True
            # Besluit D (10 October 2026): code handed to another language that names a push asks.
            if any(_CODE_PUSHES.search(text) for text in _interpreter_code(runs, [*fed, *strings])):
                return True
            printed += _printed(runs) or (fed if runs[:1] == ["tee"] else strings if runs in (["cat"], ["cat", "-"]) else [])
            readable = readable or _feeds_readably(runs, cmd, fed_readably and op == "|")
            if runs and runs[0] in defined:
                called.add(runs[0])
                # Calls nested deeper than this reads are no answer: they ask. Every body the name was
                # given is read: which one a call runs depends on where it stands (#1943 review).
                if calls >= _MAX_CALLS or any(_is_git_push(body, assigned, depth, here, params=runs[1:],
                                                           defined=defined, calls=calls + 1)
                                              for body in defined[runs[0]]):
                    return True
            # `env -S` hands its command as one string, which the wrapper reading splits (#2177).
            at = len(argv) - len(runs)
            words, at = (argv, at) if argv[at:] == runs else (runs, 0)
            # sudo hands a variable on only where its policy lets it: git may run without them (#2177).
            sudo = bool(wrapped) and any(w.rsplit("/", 1)[-1] == "sudo" for w in argv)
            received = [_received_aliases(cmd, handed, assigned) for handed in [wrapped] + ([{}] if sudo else [])]
            if any(_argv_pushes(words, at, environment, here, {**reading, **given}, assigned, depth)
                   for reading in alias_readings for given in received):
                return True
        all_printed += printed
        if [w.text for w in cmd.words if w.bare][:1] in (["}"], ["fi"], ["done"], ["esac"]):
            printed = list(dict.fromkeys(all_printed))
    # A function this line defines and does not call by its name may still run — behind `bash -c`, a
    # trap, a name built at run time — with arguments this cannot know.
    return any(calls >= _MAX_CALLS or _is_git_push(body, assigned, depth, here, params=None, defined=defined,
                                                   calls=calls + 1)
               for name, bodies in found.items() if name not in called for body in bodies)


# BESLUIT D (the owner, 10 October 2026): code handed to python, node, perl or ruby — after `-c` or
# `-e`, in a heredoc, on stdin — that names a push, a pull request merge or a merge through `gh api`
# asks. A literal match on the text, never a reading of the language: `os.system("git push")`, and
# `["git", "push"]` as well, since the two words may stand apart in a list.
_CODE_RUNNERS = re.compile(r"(?:python|pypy)[\d.]*|node(?:js)?|perl[\d.]*|ruby[\d.]*")
_CODE_PUSHES = re.compile(
    r"\bgit\b[^\n;|&]{0,80}?\bpush\b|\bgh\b[^\n;|&]{0,80}?\bpr\b[^\n;|&]{0,20}?\bmerge\b"
    r"|\bgh\b[^\n;|&]{0,80}?\bapi\b[^\n]{0,200}?(?:/merges?\b|merge-upstream|update-branch|mergePullRequest"
    r"|enablePullRequestAutoMerge)")


# Per language, read as its own option parser reads a cluster (#2228 review: `-c"…"`, `--eval=…` and
# `-W ignore` were misread): the letters whose value is code, the letters that take a value glued or
# in the next word, and the letters that take only the rest of their cluster.
_CODE_LETTERS = {"python": ("c", "WXQm", ""), "pypy": ("c", "WXQm", ""), "node": ("ep", "rC", ""),
                 "perl": ("eE", "MmI", "0lixdDFCV"), "ruby": ("e", "rICEF", "0xTKW")}
_CODE_LONG_VALUES = {"--require", "--import", "--input-type", "--loader", "--experimental-loader",
                     "--conditions", "--check-hash-based-pycs"}


def _interpreter_code(runs, stdin):
    """The code `runs` hands to python, node, perl or ruby: the value of `-c`, `-e`, `-E`, `-p` (in a
    cluster too, glued or not: `-ne`, `-c'…'`) or `--eval`/`--print` (`=` too), and what it reads on
    stdin when it is given no script, or `-` or `/dev/stdin` for one, arguments after it or not."""
    name = runs[0].rsplit("/", 1)[-1] if runs and not isinstance(runs[0], sw.Unread) else ""
    if not _CODE_RUNNERS.fullmatch(name):
        return []
    code_letters, value_letters, rest_only = _CODE_LETTERS[re.match(r"[a-z]+", name).group(0).replace("nodejs", "node")]
    code, k = [], 1
    while k < len(runs):
        a = runs[k]
        if a == "--":
            k += 1
            break
        if a.startswith("--"):
            opt, eq, value = a.partition("=")
            if opt in ("--eval", "--print"):
                code += [value] if eq else runs[k + 1:k + 2]
            k += 2 if (opt in ("--eval", "--print") or opt in _CODE_LONG_VALUES) and not eq else 1
            continue
        if a[:1] != "-" or a == "-":
            break  # the script, or `-`: the program on stdin
        k += 1
        for j, letter in enumerate(a[1:], 2):
            rest = a[j:]
            if letter in code_letters:
                if not rest or set(rest) <= set(code_letters):  # `-pe 'code'`
                    code, k = code + runs[k:k + 1], k + 1
                else:
                    code.append(rest)
                break
            if letter in value_letters:
                if letter == "m" and name.startswith(("python", "pypy")):
                    return code  # `-m <module>`: the module runs, with the words after it
                k += 0 if rest else 1
                break
            if letter in rest_only:
                break
    if code:
        return code
    script = runs[k] if k < len(runs) else None
    return list(stdin) if script is None or script in _STDIN_PATHS else []


def _expands_unread(body, assigned):
    """Whether the unquoted body of a heredoc holds a `$(…)`, a backtick or a variable `assigned`
    gives no value this reads: what a shell then runs from it this cannot know."""
    if re.search(r"(?<!\\)(?:\$\((?!\()|`)", body):
        return True
    names = re.findall(r"(?<!\\)\$\{?([A-Za-z_][A-Za-z0-9_]*)", body)
    return any(not assigned.get(n) or any(isinstance(v, sw.Unread) for v in assigned[n]) for n in names)


def _feeds_readably(runs, cmd, fed):
    """Whether what `runs` prints into a pipe is text this reads: an `echo` or a `printf` of words it
    reads (#2228 review: `echo "$(curl …)" | bash` counted), a `cat` of files named on the line or of
    a heredoc or here-string, and a `cat` or a `tee` that hands on what it was fed readably (`fed`).
    A compound command, or any other program, is not."""
    name = runs[0].rsplit("/", 1)[-1] if runs and not isinstance(runs[0], sw.Unread) else ""
    if name in ("echo", "printf"):
        return not any(isinstance(a, sw.Unread) for a in runs[1:])
    if name not in ("cat", "tee"):
        return False
    files = [a for a in runs[1:] if not a.startswith("-")]
    given = any(o.startswith("<") and t is not None and t.literal for o, t in cmd.redirections)
    if name == "tee" or not files:
        return fed or given
    return not any(isinstance(f, sw.Unread) for f in files)


def _argv_pushes(argv, at, environment, here, git_aliases, assigned, depth):
    """True when one reading of a command pushes; `argv[at]` is the command it runs, past wrappers."""
    from guard_protected_paths_bash import _git_builtins
    for i, word in enumerate(argv):
        name = word.rsplit("/", 1)[-1]
        # `eval` runs the words after it as a command line and `bash -c` runs the string after
        # `-c`; both hand over words that are not `git`, so ask the same question.
        if name == "eval" and not isinstance(word, (sw.Expanded, sw.Unread)):
            # More nested `eval`s than anyone writes is a line no one can read in time: it asks.
            if argv[i + 1:].count("eval") > 50:
                return True
            # The words after `eval` are its command line, judged once: reading them again here
            # judged every later `eval` once per earlier one, and twenty took a minute.
            return _handed_pushes(argv[i + 1:], assigned, here)
        if name in _SHELLS and _shell_c_pushes(argv[i + 1:], assigned, here, name in _SH):
            return True
        # A trap's command runs when its signal comes, and an array this line does not fill, in the
        # command's place, may be any command (#2177).
        if name == "trap" and i == at and not isinstance(word, (sw.Expanded, sw.Unread)):
            handed = sw.trap_command(argv[i + 1:])
            return handed is not None and _handed_pushes([handed], assigned, here)
        if name in ("mapfile", "readarray") and i == at and not isinstance(word, (sw.Expanded, sw.Unread)):
            handed = sw.mapfile_callback(argv[i + 1:])  # run for each line it reads (#2228)
            return handed is not None and _handed_pushes([handed], assigned, here)
        if i == at and isinstance(word, sw.Unread) and (sw.ARRAY_WORD.search(word) or isinstance(
                word, sw.Split)) and not _IN_SCRIPT[0]:
            return True  # …and so may a word IFS splits in a way this cannot read (#2228)
        if i == at and isinstance(word, sw.Many):
            return True  # …and a command past the readings the reader follows (#2228 final review)
        # Git's subcommand is read where bash runs git: past a wrapper, by its exec path, and named
        # by a variable. A command word it cannot read (`$G`, `$(which git)`) is taken for git, as a
        # variable this line did not set always was (#1712, #1784). A word elsewhere is git only
        # when it is written so, never the value of a variable (`P="git push"; echo $P`).
        if i != at and isinstance(word, (sw.Expanded, sw.Unread)):
            continue
        # What a substitution in the command's place prints is the command (#1784): `$(cat <<EOF`
        # holding `git push` runs it. Its body is read as commands, not as a value.
        substituted = re.fullmatch(r"\$\((.*)\)|`(.*)`", word, re.S) if (
            i == at and isinstance(word, sw.Unread)) else None
        if substituted and _is_git_push(substituted.group(1) or substituted.group(2) or "", assigned,
                                        where=here):
            return True
        call = sw.git_call(argv[i:], environment, unknown_is_git=i == at)
        if call is None:
            continue
        # `echo push | xargs git`: the subcommand is whatever xargs reads, which this cannot see.
        if _xargs_supplies(argv[:i], call.sub):
            return True
        sub = call.sub
        if sub is None:
            continue
        # A SUBCOMMAND IT CANNOT READ ASKS (#1943): `git "$x"` with an `x` set elsewhere, `git
        # $(echo push)`, or a name that may be an alias a `-c` it cannot read defines. What it cannot
        # read is no answer, as for everything else this gate reads — where the command is git, not
        # only taken for it (`"$PY" "$SCRIPT"` would ask on every run).
        unread = isinstance(sub, sw.Unread) or (
            any(isinstance(key, sw.Unread) for key, _value in call.config) and sub not in _git_builtins())
        if unread and i == at and not call.assumed:
            return True
        # THIS USED TO `return tok == "push"`, AND THAT ANSWERED FOR THE WHOLE COMMAND. The
        # first `git` in the command decided it: `git status && git push origin main` returned
        # False at `status` and never looked at the push, and so did
        # `git add . && git commit -m x && git push` — which is how a push is written when the
        # staging, the commit and the push belong together. Measured 5 September 2026: four of
        # seven realistic compound shapes went through an approval gate that is meant to have
        # no exceptions. A `git` that ran something else is not an answer about the command;
        # it is one word that is not `push`, so keep reading.
        # `send-pack` is the plumbing under a push, and `subtree push` pushes a split (#1712).
        # Since 16 October 2026 an ordinary push of a feature branch passes (`_plain_push`): `git`
        # itself as the command word, no wrapper in front that could hand it a setting.
        if sub == "send-pack" or sub == "push" and not (
                i == 0 and word == "git" and _plain_push(call, environment, here, depth)):
            return True
        tree = here
        for cdir in call.cdirs:
            tree = tree / os.path.expanduser(cdir)
        # `git -c alias.p=push p` pushes under another name (#1512), and so does an alias the
        # command or git's config defines (#1931): it is read, never run, and asked about as
        # what it expands to — a shell alias (`!…`) as the command line it runs.
        if git_aliases is not None and not isinstance(sub, sw.Unread) and _alias_pushes(
                sub, call.args, tree, git_aliases, assigned, depth):
            return True
        if sub == "subtree" and _subtree_pushes(call.args):
            return True
    return False


def _alias_pushes(sub, args, tree, aliases, assigned, depth):
    """True when `git <sub> <args>` is an alias whose expansion pushes."""
    from guard_protected_paths_bash import _git_alias

    value = _git_alias(str(tree) if tree.is_dir() else str(_CWD[0]), sub, aliases)
    if not value:
        return False
    if isinstance(value, sw.Unread):
        return True  # an alias whose value it cannot read may be a push (#2177 review)
    if depth >= _MAX_ALIAS_DEPTH:
        return True  # an alias chain longer than this follows is no answer: it asks (#1943)
    line = f"{value[1:]} {shlex.join(args)}" if value.startswith("!") else f"git {value} {shlex.join(args)}"
    return _is_git_push(line, assigned, depth + 1, where=tree, aliases=aliases)


def _gh_command_aliases(command):
    """The gh aliases this command sets itself: `gh alias set [--shell] <name> <expansion>`."""
    found = {}
    for segment in re.split(r"&&|\|\||;|\|", command):
        # shlex takes seconds on one long quoted word (#2281: a 512 KB quote), and its words keep the
        # letters of the text without its quotes and backslashes, so one with no `alias` sets none.
        if "alias" not in re.sub(r"[\"'\\]", "", segment):
            continue
        try:
            tokens = shlex.split(segment)
        except ValueError:
            continue
        for i, tok in enumerate(tokens):
            if tok.rsplit("/", 1)[-1] != "gh" or tokens[i + 1:i + 3] != ["alias", "set"]:
                continue
            rest = tokens[i + 3:]
            # `--shell=true` and `-s=1` are the flag too (#2670 review).
            shell = any((m := _GH_ALIAS_FLAG.fullmatch(t)) and (m.group(1).startswith("-s") or m.group(1) == "--shell")
                        and (m.group(2) or "true").lower() in ("true", "1", "t") for t in rest)
            words = [t for t in rest if not t.startswith("-")]
            if len(words) >= 2:
                found[words[0]] = ("!" if shell and not words[1].startswith("!") else "") + words[1]
    return found


@functools.lru_cache(maxsize=1)
def _gh_config_aliases():
    """The aliases in gh's own `config.yml` — read as text, never by running gh."""
    base = os.environ.get("GH_CONFIG_DIR") or os.path.join(
        os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "gh")
    try:
        text = Path(base, "config.yml").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    found, inside = {}, False
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line.startswith((" ", "\t")):
            inside = line.split(":", 1)[0].strip() == "aliases"
            continue
        name, sep, value = line.strip().partition(":")
        if inside and sep:
            value = value.strip()
            if value[:1] in ("'", '"') and value[-1:] == value[:1] and len(value) > 1:
                value = value[1:-1].replace("''", "'") if value[0] == "'" else value[1:-1]
            elif not value or value[:1] in ("|", ">", "&", "*", "[", "{", "'", '"', "!"):
                # A block, a flow, an anchor or a quote that does not close on its line is YAML this
                # line reader does not read; `!` there starts a YAML tag. Its call asks (#2690).
                value = sw.Unread(value)
            found[name.strip().strip("'\"")] = value
    return found


# gh's own commands: an alias cannot take one of these names, so the word is never expanded.
_GH_COMMANDS = {"alias", "api", "auth", "browse", "cache", "codespace", "completion", "config",
                "extension", "gist", "gpg-key", "issue", "label", "org", "pr", "project", "release",
                "repo", "ruleset", "run", "search", "secret", "ssh-key", "status", "variable",
                "workflow", "attestation", "help"}
# gh's options that take a value and may stand before the subcommand: `gh release -R o/r create`.
_GH_VALUE_OPTS = {"-R", "--repo", "--hostname"}


def _subtree_pushes(args):
    """True when the words after `git subtree` name its `push` command."""
    k = 0
    while k < len(args):
        if args[k] in ("-P", "--prefix", "-m", "--message"):
            k += 2
            continue
        if args[k].startswith("-"):
            k += 1
            continue
        return args[k] == "push"
    return False


def _xargs_supplies(before, sub):
    """True when `xargs` runs this git and hands it the subcommand: none written, or its -I string."""
    runner = next((k for k, t in enumerate(before) if t.rsplit("/", 1)[-1] == "xargs"), None)
    if runner is None:
        return False
    opts = before[runner + 1:]
    marks = {"{}"} | {opts[k + 1] for k in range(len(opts) - 1) if opts[k] == "-I"}
    marks |= {o[2:] for o in opts if o.startswith("-I") and len(o) > 2}
    return sub is None or sub in marks


# THE GATE READS A COMMAND STRING, AND A SCRIPT IS NOT ITS COMMANDS. `make release` is eleven
# characters and pushes a tag — the one push that starts a public release build — so the approval
# prompt that is supposed to have no exceptions never fired for it. Measured 5 September 2026:
# `_is_git_push("make release")` returned False.
#
# It resolves the target by READING the Makefile, never by running it. `make -n` would be the
# obvious way and it is not available to a guard: expanding a recipe evaluates `$(shell …)`, so a
# hook whose whole job is to run before a command would be running part of it to decide.
#
# The makefile is the one make reads: in the directory `-C` names, or the one `-f` names, from where
# the command stands; and a target's prerequisites run too. An `npm run` script is read the same way
# from package.json (#2228: `make -C s pub` and `npm --prefix s run wipe` were never read).
_MAKE_VALUE_OPTS = {"--file", "--makefile", "--directory", "--jobs", "--old-file", "--assume-old",
                    "--what-if", "--new-file", "--assume-new", "--include-dir", "--load-average", "--eval"}
_MAKE_COUNTS = {"--jobs", "--load-average"}  # their value is optional, and a number
# make's short options, read as getopt reads a cluster (#2228 review: `-sC dir` and `-kf file` were
# taken for flags and a target): the letters that take the rest of the cluster or the next word, and
# the ones whose value is optional (a number after `-j` or `-l`).
_MAKE_SHORT_VALUES = {"C": "--directory", "f": "--file", "I": "--include-dir", "o": "--old-file",
                      "W": "--what-if", "E": "--eval"}
_MAKE_SHORT_OPTIONAL = "jlO"
_MAKEFILES = ("GNUmakefile", "makefile", "Makefile")
_MAX_MAKE_DEPTH = 3
_MAX_RULES = 32


def _make_parts(args):
    """(the targets, the `-C` directories, the `-f` files, the `--eval` texts) of make's words after
    its name."""
    targets, found, k = [], {"--directory": [], "--file": [], "--eval": []}, 0
    while k < len(args):
        a, k = args[k], k + 1
        if a == "--":
            targets += [t for t in args[k:] if "=" not in t]
            break
        if a.startswith("--"):
            opt, eq, value = a.partition("=")
            opt = "--file" if opt == "--makefile" else opt
            if opt in _MAKE_VALUE_OPTS and not eq and (opt not in _MAKE_COUNTS or args[k:k + 1] and args[k].isdigit()):
                value, k = (args[k] if k < len(args) else ""), k + 1
            found.get(opt, []).append(value)
            continue
        if a[:1] == "-" and len(a) > 1:
            for j, letter in enumerate(a[1:], 2):
                rest = a[j:]
                if letter in _MAKE_SHORT_VALUES:
                    if not rest:
                        rest, k = (args[k] if k < len(args) else ""), k + 1
                    found.get(_MAKE_SHORT_VALUES[letter], []).append(rest)
                    break
                if letter in _MAKE_SHORT_OPTIONAL:
                    k += 1 if not rest and letter in "jl" and args[k:k + 1] and args[k].isdigit() else 0
                    break
            continue
        if "=" not in a:
            targets.append(a)
    return targets, found["--directory"], found["--file"], found["--eval"]


def _rules(text, target):
    """(the recipe lines of `target` as one string, its prerequisites): every rule that names it, its
    recipe's lines without make's `@`, `-` and `+`, and `$$` read as `$`."""
    lines, deps, collecting = [], [], False
    for line in text.splitlines():
        if line.startswith("\t"):
            if collecting:
                lines.append(re.sub(r"^[@+-]+", "", line[1:].lstrip()).replace("$$", "$"))
            continue
        if line.lstrip().startswith("#") or not line.strip():
            continue
        header = re.match(r"([^:#=]+?)\s*::?(?!=)(.*)", line)
        collecting = bool(header) and target in header.group(1).split()
        if collecting:
            deps += [d for d in header.group(2).split("#", 1)[0].split() if d != "|"]
    return "\n".join(lines), deps


def _make_recipes(args, base, fallback=None):
    """[(recipe, the directory it runs in)] for `make <args>` run in `base`: the targets it names, or
    the first one, and their prerequisites; None when its `-C` or `-f` names what this cannot read,
    a `-f` file among them (`-f -`, `-f <(…)`, one not there yet). Where no makefile stands, the one
    in `fallback` is read, as the push gate read the repository's before #2228."""
    targets, dirs, files, evals = _make_parts(args)
    if any(re.search(r"[$`]", p) for p in dirs + files):
        return None
    where = Path(base, *(os.path.expanduser(d) for d in dirs))
    texts = []
    for name in files:
        try:
            texts.append(_read_capped(where / os.path.expanduser(name)))
        except OSError:
            return None
    for path in [] if files else [where / n for n in _MAKEFILES] + ([Path(fallback, "Makefile")] if fallback else []):
        try:
            texts.append(_read_capped(path))
            break  # make reads the first of its default names it finds
        except OSError:
            continue
    else:
        if not files and fallback:
            return None  # not even the fallback could be read
    text = "\n".join(texts + evals)
    first = re.search(r"^([^.\s:#=%][^\s:#=%]*)\s*::?(?!=)", text, re.M)
    todo, done, out = list(targets) or ([first.group(1)] if first else []), set(), []
    while todo and len(done) < _MAX_RULES:
        target = todo.pop(0)
        if target in done:
            continue
        done.add(target)
        recipe, deps = _rules(text, target)
        todo += deps
        out += [(recipe, where)] if recipe else []
    if any(t not in done for t in todo):
        raise _PastCap  # rules left over, unread (#2228 final review)
    return out


def _read_capped(path):
    """The text of a file this reads whole: one past `_SCRIPT_MAX_BYTES` is no text it has read, and
    raises `_PastCap` (#2228 final review: a makefile was cut there and a rule after it went unread)."""
    with open(path, "rb") as fh:
        data = fh.read(_SCRIPT_MAX_BYTES + 1)
    if len(data) > _SCRIPT_MAX_BYTES:
        raise _PastCap
    return data.decode("utf-8", errors="replace")


# npm's own names for running a script, and the script each runs.
_NPM_RUNS = {"run": None, "run-script": None, "rum": None, "urn": None, "test": "test", "t": "test",
             "tst": "test", "start": "start", "stop": "stop", "restart": "restart"}


def _npm_scripts(args, base):
    """[(script, the directory it runs in)] for `npm <args>` run in `base`: the package.json script
    `run` names (`test`, `start`, … too), with its `pre` and `post` scripts, from the nearest
    package.json of the directory `--prefix` names; None when the name or the directory cannot be
    read. An option it does not know may take the next word as its value or not (`--loglevel warn`),
    so both readings are read (#2228 review)."""
    readings = _npm_readings(args)
    out = []
    for prefix, words in readings:
        if not words or words[0] not in _NPM_RUNS:
            continue
        name = _NPM_RUNS[words[0]] or (words[1] if len(words) > 1 else "")
        if re.search(r"[$`]", prefix + name):
            return None
        where = Path(base, os.path.expanduser(prefix))
        for place in [where, *where.parents]:
            try:
                scripts = json.loads((place / "package.json").read_text(encoding="utf-8")).get("scripts")
            except (OSError, ValueError, AttributeError):
                continue
            scripts = scripts if isinstance(scripts, dict) else {}
            out += [(scripts[n], place) for n in (f"pre{name}", name, f"post{name}") if isinstance(scripts.get(n), str)]
            break
    return list(dict.fromkeys(out))


def _npm_readings(args):
    """[(the `--prefix` directory, the first two words that are no option)] npm may read `args` as;
    past the readings this follows it raises `_PastCap` (#2228 final review)."""
    states, done = [("", [], 0)], []
    while states:
        prefix, words, k = states.pop()
        if k >= len(args) or len(words) >= 2:
            done.append((prefix, words))
        elif args[k] in ("--prefix", "-C"):
            states.append((args[k + 1] if k + 1 < len(args) else "", words, k + 2))
        elif args[k].startswith("--prefix="):
            states.append((args[k].split("=", 1)[1], words, k + 1))
        elif args[k].startswith("-"):
            states.append((prefix, words, k + 1))
            if "=" not in args[k] and args[k + 1:k + 2] and not args[k + 1].startswith("-"):
                states.append((prefix, words, k + 2))  # the next word may be its value
        else:
            states.append((prefix, [*words, args[k]], k + 1))
        if len(states) + len(done) > _MAX_READINGS:
            raise _PastCap
    return done


def _recipes_run(argv, base, fallback=None):
    """What a `make` or an `npm` command runs, read from its makefile or package.json: [(command
    line, the directory it runs in)]; None when it cannot be read; [] for any other command. A make
    run where no makefile stands reads the one in `fallback`."""
    name = argv[0].rsplit("/", 1)[-1] if argv else ""
    if name in ("make", "gmake"):
        return _make_recipes(argv[1:], base, fallback)
    return _npm_scripts(argv[1:], base) if name == "npm" else []


def _cd_target(tokens):
    """The directory a `cd` or a `pushd` moves to, past its options; "" when this cannot know it (`cd
    -`, `popd`, a `pushd` with no directory or a `+N`); None when `tokens` is no such command."""
    if tokens[:1] not in (["cd"], ["pushd"], ["popd"]):
        return None
    args = tokens[1:]
    while args and args[0][:1] == "-" and args[0] != "-":
        ended, args = args[0] == "--", args[1:]
        if ended:
            break
    if tokens[0] == "popd" or (not args and tokens[0] == "pushd") or args[:1] == ["-"] or args[:1] and args[0][:1] == "+":
        return ""
    return args[0] if args else "~"


def _make_target_pushes(command, depth=0, base=None):
    """True when a `make <target>` or an `npm run <script>` in `command` runs a push, following make
    and npm inside what they run. On the command line, a makefile or a package.json it cannot read
    asks, and where no makefile stands the repository's is read (#2228 review). A make or an npm
    script past `_MAX_MAKE_DEPTH` is unread, and asks (#2228 final review)."""
    heres = [base or _CWD[0]]
    # Cut and read as bash does (#1943): `true&make release` is a `make` of its own.
    for _op, segment in sw.split(command):
        tokens = [word.text for word in sw.simple(segment).words]
        target = _cd_target(tokens)
        if target is not None:
            # A `cd` it cannot follow leaves the directory unknown: where it stood, or the repository.
            target = os.path.expanduser(target)
            moved = _resolve_dir(target, heres) if target and (len(heres) == 1 or target.startswith("/")) else None
            heres = [moved] if moved else list(dict.fromkeys([*heres, _REPO]))
            continue
        at = len(tokens) - len(sw.unwrap(tokens))
        for i in range(len(tokens)):
            for here in heres:
                recipes = _recipes_run(tokens[i:], here, _REPO)
                if recipes is None and depth == 0 and i == at:
                    return True
                if recipes and depth >= _MAX_MAKE_DEPTH:
                    raise _PastCap
                for text, where in recipes or []:
                    _IN_SCRIPT[0] = True  # a recipe is read as a script is: what it cannot read asks nothing
                    try:
                        if _is_git_push(text, where=where):
                            return True
                    finally:
                        _IN_SCRIPT[0] = False
                    if _make_target_pushes(text, depth + 1, where):
                        return True
    return False


# A SCRIPT THE COMMAND RUNS IS READ THE SAME WAY (#1512). `bash push.sh main` handed the gate a
# string with no `git` in it, so a push inside the script went out unasked; measured 25 September
# 2026 on the scripts that fetch a branch, check it and push it. The gate now reads a script the
# command runs — `bash`/`sh`/`source`/`.` with a file, or a path to a `.sh` in the command's place,
# also behind `setsid`, `nohup`, `timeout`, `env` and a redirection — and the scripts that script
# runs, and asks when one of them pushes: `git push`, a git alias that pushes, or a gh command that
# pushes (pr create, pr merge, release create, repo sync). A script a shell reads on its stdin is run
# as surely (#1943): `bash < push.sh`, `cat push.sh | bash`, through a `tee` too (#2176), and so is
# one run by a string handed to `bash -c` or `eval`, or inside a `$(…)` (#2176). The owner's rule (26 September 2026):
# smarter, not broader. A script it cannot read — missing, unreadable, a path built from a variable,
# behind a `cd` it cannot follow — draws no question, as before; reading a script is not running it.
# Each line is read once, a quote that spans lines joins them as bash does (#1943 review). Past a
# bound — four scripts deep, eight in all read from at most 32 places, a script past 512 KB (the
# installer is 159 KB), a quote over 64 lines — it asks (Besluit A of #2228, its final review).
_REPO = Path(__file__).resolve().parents[2]
_SCRIPT_MAX_BYTES = 512 * 1024
_MAX_SCRIPT_DEPTH = 4
_MAX_SCRIPTS = 8
_MAX_SCRIPT_RUNS = 32  # readings of those scripts, each from the directories it runs in (#2556)
_WRAPPERS = {"setsid", "nohup", "timeout", "env", "nice", "ionice", "stdbuf", "sudo", "runuser",
             "exec", "time", "command", "flock"}
_WRAPPER_VALUE_OPTS = {"-n", "-u", "-g", "-s", "-k", "-c", "--signal", "--kill-after", "-w"}
# A redirection that carries its target (`2>&1`, `>log`, `&>log`) and one whose target is the next word.
_REDIRECT_WHOLE = re.compile(r"\d*>&(?:\d+|-)|&>>?\S+|\d*>>?\S+|\d*<\S+")
_REDIRECT_OPEN = re.compile(r"\d*>>?|\d*<|&>>?")
# `gh pr merge` lands a branch's commits on main, which is a push by another hand (#1943).
# `pr new` and `release new` are gh's own aliases of `create` (#2670 review).
_GH_PUSHES = {("pr", "create"), ("pr", "new"), ("pr", "merge"), ("release", "create"), ("release", "new"),
              ("repo", "sync")}

# RISK-BASED (the owner, 16 October 2026). What may pass unasked, and only where `_PLAIN_OK` holds:
# the command line is one plain command (`_standalone`), read at nesting depth 1 (see the docstring).
_PLAIN_OK = [False]
_NESTING = [0]
_SHELL_SYNTAX = re.compile(r"[;&|<>()`$\\\n\r*?\[\]{}~!#]")
_GITHUB_ORIGIN = re.compile(r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)"
                            r"meetbalance-app/balance(?:\.git)?/?")
# Settings that cannot change where an explicit `src:refs/heads/<b>` lands, nor push more refs.
_ORIGIN_KEYS = {"remote.origin.url", "remote.origin.fetch", "remote.origin.gh-resolved", "push.default",
                "push.autosetupremote"}
_PROTECTED_BRANCH = re.compile(r"main|master|HEAD|(?:release|gh-readonly-queue)/.*|[A-Z_]+")
_BRANCH_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*")
# Settings that run code during a push but belong to the owner when they come from the global or
# system config; in the repository's own (local, worktree) or a command's config they ask.
_TRUSTED_SCOPES = {"global", "system"}
_TRUSTED_WHEN_OWNERS = re.compile(r"(?:credential|http|include|includeif)\..*|core\.(?:askpass|fsmonitor)")
_PUSH_HOOKS = ("pre-push", "reference-transaction", "post-update", "push-to-checkout")
_PLAIN_PUSH_FLAGS = {"-u", "--set-upstream", "-q", "--quiet", "-v", "--verbose", "--progress", "--no-progress"}
_LOOKUP_S = 3


def _run(argv, where):
    """stdout of a read-only `git` lookup run in `where`; None on any failure."""
    try:
        proc = subprocess.run(argv, cwd=str(where), capture_output=True, text=True, timeout=_LOOKUP_S,
                              env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return proc.stdout if proc.returncode == 0 else None


def _standalone(command):
    """True when the line is one plain command — `git [-C <dir>] push …` or `gh pr create …` — with no
    second command, assignment, wrapper, expansion, redirection or subshell around it."""
    if _SHELL_SYNTAX.search(command):
        return False
    try:
        words = shlex.split(command)
    except ValueError:
        return False
    if words[:2] == ["gh", "pr"]:
        # The subcommand as the third word: `gh pr -A create merge` runs `merge` (`create` is -A's value).
        return words[2:3] == ["create"]
    if words[:2] == ["git", "-C"]:
        words = words[:1] + words[3:]
    return words[:2] == ["git", "push"]


def _sure(environment_names):
    """True where an allowance may apply: the command line itself, its directory known, no GIT_/GH_
    setting on the line that could point git or gh elsewhere."""
    return (_PLAIN_OK[0] and _NESTING[0] == 1 and not _IN_SCRIPT[0]
            and not any(n.startswith(("GIT_", "GH_")) for n in environment_names))


def _plain_push(call, environment, here, depth):
    """True when `git push` writes one feature branch named in full: `origin (HEAD|<b>):refs/heads/<b>`,
    no option outside `_PLAIN_PUSH_FLAGS`, `origin` this repository on GitHub with nothing that sends
    the push elsewhere, pushes tags beside it or runs a hook. An implicit destination (`git push origin
    <b>`, which `push.default=upstream` or `remote.origin.push` can send to main) and anything else this
    cannot establish is False, and the push asks."""
    if depth or not _sure(environment) or call.assumed or call.config or call.git_dir or call.work_tree:
        return False
    if any(isinstance(a, sw.Unread) for a in [*call.args, *call.cdirs]):
        return False
    flags = [a for a in call.args if a.startswith("-")]
    names = [a for a in call.args if not a.startswith("-")]
    if any(f not in _PLAIN_PUSH_FLAGS for f in flags) or len(names) != 2:
        return False
    remote, (src, _colon, dst) = names[0], names[1].partition(":")
    branch = dst.removeprefix("refs/heads/")
    if (remote != "origin" or not dst.startswith("refs/heads/") or src not in ("HEAD", branch)
            or not _BRANCH_NAME.fullmatch(branch) or _PROTECTED_BRANCH.fullmatch(branch)
            or ".." in branch or "//" in branch or branch.endswith(("/", ".lock", ".")) or "@{" in branch):
        return False
    tree = here
    for cdir in call.cdirs:
        tree = tree / os.path.expanduser(cdir)
    return _clean_origin(tree, here)


def _clean_origin(tree, here):
    """True when a push from `tree` goes only to `origin`, this repository on GitHub: no push, url,
    credential, http, include or hook setting that sends it elsewhere or runs code, and no push hook.
    `git push` and the push `gh pr create` makes without `--head` (#3053) are both held to it."""
    config = _run(["git", "-C", str(tree), "config", "--show-scope", "-z", "--get-regexp",
                   r"^(remote\.origin\..*|remote\.pushdefault|branch\..*\.pushremote|push\..*|url\..*|credential\..*|http\..*"
                   r"|include\..*|includeif\..*"
                   r"|core\.(hookspath|sshcommand|askpass|fsmonitor))$"], here)
    hooks = _run(["git", "-C", str(tree), "rev-parse", "--path-format=absolute",
                  *(a for name in _PUSH_HOOKS for a in ("--git-path", f"hooks/{name}"))], here)
    paths = hooks.splitlines() if hooks is not None else []
    if config is None or len(paths) != len(_PUSH_HOOKS) or any(os.path.lexists(p) for p in paths):
        return False
    # `-z`: `scope NUL key LF value NUL` per entry, so a value cannot pose as another entry.
    fields = config.split("\0")
    if fields.pop() != "" or len(fields) % 2:
        return False
    rows = [(scope, *(entry.partition("\n")[::2])) for scope, entry in zip(fields[::2], fields[1::2], strict=True)]
    urls = [value for _s, key, value in rows if key.lower() == "remote.origin.url"]
    return (len(urls) == 1 and bool(_GITHUB_ORIGIN.fullmatch(urls[0]))
            and all(key.lower() in _ORIGIN_KEYS
                    or (scope in _TRUSTED_SCOPES and _TRUSTED_WHEN_OWNERS.fullmatch(key.lower()))
                    for scope, key, _v in rows))


def _gh_allowed(args, where):
    """True when `gh pr create` with `args` may pass unasked: `--head` (gh pushes nothing), or the
    current branch is a feature branch and its push would pass as a `git push` does. An empty `--head` is none to gh, and the last one wins, so one
    empty value counts as no `--head`. Anything it cannot establish is False, and it asks."""
    if any(isinstance(a, sw.Unread) for a in args):
        return False
    heads = [a.partition("=")[2] if a.startswith("--head=") else args[k + 1] if k + 1 < len(args) else ""
             for k, a in enumerate(args) if a in ("-H", "--head") or a.startswith("--head=")]
    if heads and all(heads):
        return True
    head = _run(["git", "symbolic-ref", "-q", "HEAD"], where)
    branch = head.strip().removeprefix("refs/heads/") if head and head.startswith("refs/heads/") else ""
    # Without `--head` gh pushes the current branch itself (#3053): it passes only where a `git push`
    # would, to a single GitHub `origin` with no push config and no push hook.
    return bool(branch) and not _PROTECTED_BRANCH.fullmatch(branch) and _clean_origin(where, where)


# THE ONE `gh pr create` A SCRIPT MAY HOLD UNASKED (the owner, 4 November 2026). pkg/cmd/pr/create/create.go
# of gh 2.103.2: `if opts.HeadBranch != ""` returns `skipPushRefs`, and handlePush returns at once for those
# refs, so a non-empty `--head` never pushes. An empty value is no `--head` at all: gh then looks at the
# current branch, and on a terminal offers to push it. pflag gives a value flag the next word whatever it
# starts with, and the last of two wins. So every word has to be read as exactly one word, and every
# `--head` value has to be a plain name or `"${name:?}"`, with which the shell stops before running the
# command when the value is empty. Any other flag, `-H` among them, an array, `"$@"`, a word that splits,
# and a `$(…)` ask. It holds for a line read from a script file, not for text a shell is handed: a variable
# in an unquoted heredoc is expanded before that shell reads its quotes, so `"$x"` there may be `--head ""`.
# What this does not read, as everywhere in a script (CLAUDE.md, accepted boundary B): a script that moves
# PATH, or defines `gh` as an alias, or `t` as a nameref to an array, can change what the line runs or what
# `"$t"` gives, as it can under any other name. Without a terminal gh then aborts rather than push.
_SCRIPT_PR_VALUES = {"-R", "--repo", "--head", "--title", "--body", "--body-file", "--base"}
_SCRIPT_PR_SWITCHES = {"--draft"}
_SCRIPT_PR_HEAD = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*|\"\$\{[A-Za-z_][A-Za-z0-9_]*:\?\}\"")
_SCRIPT_PR_BARE = re.compile(r"[A-Za-z0-9._/:@%+,-]+")  # no `=`: after `set -k` it would be no argument
_SCRIPT_PR_VARIABLE = re.compile(r"\$(?:[A-Za-z_][A-Za-z0-9_]*|\{[A-Za-z_][A-Za-z0-9_]*\})")
# Any at all, a `<<` in a quote too: asking is the safe side. Searched with the line joins out, since
# a backslash and a line break between its two `<` still make a heredoc.
_HEREDOC = re.compile(r"(?<!<)<<(?!<)")


def _one_word(word):
    """Whether the shell hands `word` to the command as exactly one word: text with no glob or brace in
    it, or a quote holding text and plain variables, nothing that runs or that may give several. A `$`
    the reader takes for text stays out: `"$[x]"` is arithmetic, which can run what `x` holds."""
    return all((kind == "lit" and "$" not in value and (quoted or _SCRIPT_PR_BARE.fullmatch(value)))
               or (kind == "var" and quoted and _SCRIPT_PR_VARIABLE.fullmatch(spelled))
               for kind, value, quoted, spelled in word.parts)


def _script_pr_create(cmd, line):
    """True when a line of a script file is the form that cannot push: see above. It is one command
    and the whole line, so no pipe stands on it, though a block around it may be piped on from a later
    line (`} |& bash`), which is not read here, as for any command in a script (accepted boundary B);
    no redirection or parenthesis,
    and `gh` itself the first word of the text, so no assignment, subshell or keyword in front (the
    reader takes `if`, `{` and `!` away, and words before a `)`, so `line` is asked)."""
    words = cmd.words
    if (len(sw.split(line)) != 1 or cmd.redirections or cmd.unterminated or cmd.parens != (0, 0)
            or line.split(None, 1)[:1] != ["gh"]
            or [w.text for w in words[:3]] != ["gh", "pr", "create"] or not all(w.bare for w in words[:3])):
        return False
    given, k = set(), 3
    while k < len(words):
        flag = words[k].text if words[k].bare else ""
        if flag in _SCRIPT_PR_SWITCHES:
            k += 1
            continue
        if flag not in _SCRIPT_PR_VALUES or k + 1 == len(words):
            return False
        if not (_SCRIPT_PR_HEAD.fullmatch(words[k + 1].raw) if flag == "--head" else _one_word(words[k + 1])):
            return False
        given.add(flag)
        k += 2
    return "--head" in given and bool(given & {"-R", "--repo"})


# A word that may run a heredoc's body as commands: a shell, `eval`, `source`, `.`.
_RUNS_BODY = re.compile(r"(?:^|[\s;&|(`\"/])(?:bash|sh|zsh|dash|ksh|eval|source|\.)(?=$|[\s;&|)`\"])")
_SH_BODY = re.compile(r"(?:^|[\s;&|(`\"/])(?:sh|dash)(?=$|[\s;&|)`\"])")  # sh among them (#2554)


def _handed(runs):
    """The command line a command hands to another shell: the words after `eval`, a trap's command,
    or the string after a shell's `-c`; None for any other command."""
    words = _handed_words(runs)
    return None if words is None else " ".join(words)


def _handed_words(runs):
    """The words of the command line `_handed` reads, each as the reader gave it (an `Unread` too)."""
    name = runs[0].rsplit("/", 1)[-1] if runs else ""
    if name == "eval":
        return list(runs[1:])
    handed = sw.trap_command(runs[1:]) if name == "trap" else sw.mapfile_callback(runs[1:]) if name in (
        "mapfile", "readarray") else _shell_c_string(runs[1:]) if name in _SHELLS else None
    return None if handed is None else [handed]


# How many readings of a handed command line (or of npm's options) are followed; past it, a bound.
_MAX_READINGS = 16


def _handed_readings(words):
    """The command lines `words` handed to `eval` or a shell may be, a `$(…)` or a backtick in a word
    that only runs an `echo` or a `printf` of literal words read as what it prints (#2228); None when
    a word holds anything else this reader cannot know. Past the readings it follows, or given a word
    past the shared reader's, it raises `_PastCap` (#2228 final review)."""
    readings = [""]
    for k, word in enumerate(words):
        options = [word]
        if isinstance(word, sw.Many):
            raise _PastCap
        if isinstance(word, sw.Unread):
            template, fills = str(word), []
            for body in sw.substitutions(word):
                segments = [s for _op, s in sw.split(body) if s.strip()]
                cmd = sw.simple(segments[0]) if len(segments) == 1 else None
                printed = _printed([w.text for w in cmd.words]) if cmd and not (cmd.prefix or cmd.redirections) and all(
                    w.literal for w in cmd.words) else []
                spelled = next((s for s in (f"$({body})", f"`{body}`", f"<({body})") if s in template), None)
                if not printed or spelled is None:
                    return None
                template, fills = template.replace(spelled, f"\0{len(fills)}\0", 1), [*fills, printed]
            if re.search(r"[$`]", template):
                return None
            options = [template]
            for n, printed in enumerate(fills):
                options = [o.replace(f"\0{n}\0", p.strip("\n")) for o in options for p in printed]
        readings = [f"{r} {o}" if k else o for r in readings for o in options]
        if len(readings) > _MAX_READINGS:
            raise _PastCap
    return readings


# A bash started with BASH_ENV in its environment reads that file before its script, and one handed
# `BASH_FUNC_<name>%%` defines <name> from the value, which the script then calls in place of the
# command of that name (#2670): `env 'BASH_FUNC_gh%%=() { git push …; }' bash x.sh` and
# `BASH_ENV=./e.sh bash x.sh` pushed unasked. ENV is sh's BASH_ENV; SHELLOPTS and BASHOPTS switch on
# xtrace or a startup behaviour, under which PS4 is expanded before every command; PROMPT_COMMAND
# and PS0 to PS3 run what they expand where a prompt is drawn. What any of them runs is not on the
# line, and any command may start a bash, so a command handed one asks: in front of it, as a wrapper's variable (env takes a word
# with `=` in it as a variable, whatever its name, and `env -S` splits its string first), or
# exported. And a value handed on that holds a `$(…)` or a backtick is read as the shell text it
# becomes, as bash and as sh read it, so a variable the list does not name cannot carry a push past
# it either (#2670 review).
_SHELL_STARTUP = re.compile(
    r"(BASH_ENV|ENV|SHELLOPTS|BASHOPTS|PS[0-4]|PROMPT_COMMAND|BASH_FUNC_[^=]*)(=.*)?", re.DOTALL)
_SUBSTITUTES = re.compile(r"\$\(|`")
# The same names as an assignment anywhere inside a word: `--opt=BASH_ENV=…`, `-XBASH_ENV=…`,
# bundled short options (`-abBASH_ENV=…`); ENV alone only where no name letter stands before it or
# behind a short option (`-eENV=…`), so NODE_ENV is not one (#2670 review).
_EMBEDDED_STARTUP = re.compile(
    r"(BASH_ENV|SHELLOPTS|BASHOPTS|PS[0-4]|PROMPT_COMMAND|BASH_FUNC_[^=\s]*)\+?="
    r"|(?:(?<![A-Za-z0-9_])|(?<=-[A-Za-z]))ENV\+?=|(?:^|\s)-[A-Za-z]+ENV\+?=")


def _hands_shell_startup(cmd, argv, runs, wrapped, judge, environment):
    # The values in front of the command as bash hands them on (quotes taken off), and as written.
    pairs = [(name, str(environment.get(name, ""))) for name, _value, _appends in cmd.prefix]
    pairs += [(name, str(getattr(value, "raw", value))) for name, value, _appends in cmd.prefix]
    # A bare assignment to one of the names asks as well: `set -a` or a later export hands it on
    # (#2670 review). What a bare value substitutes runs now, which the reading of the line judges.
    if not runs:
        return any(_SHELL_STARTUP.fullmatch(name.rstrip("+")) for name, _value in pairs)
    pairs += [(name, str(value)) for name, value in wrapped.items()]
    # Every word with `=` in it before the command, as written (up to the command word, or all of it
    # where the wrappers built the command, as `env -S` and `runuser -c` do) and as they hand it on
    # (the words in front of what runs, where a name env takes and this reader does not stays).
    at = next((k for k, w in enumerate(argv) if w is runs[0] or w == runs[0]), len(argv))
    handed = list(itertools.takewhile(lambda w: isinstance(w, str) and "=" in w, runs))
    pairs += [tuple(w.split("=", 1)) for w in [*argv[: at + 1], *handed] if isinstance(w, str) and "=" in w]
    # An export behind `builtin` or `command`, and `local -x` or `readonly` beside it (#2670 review).
    said = list(itertools.dropwhile(lambda w: w in ("builtin", "command", "--", "-p"), runs))
    declared = []
    if said and said[0] in ("export", "declare", "typeset", "local", "readonly"):
        declared = [(*w.split("=", 1), "")[:2] for w in said[1:] if isinstance(w, str)]
        pairs += declared
    # `NAME+=value` appends and hands the name on as well (#2670 review).
    if any(_SHELL_STARTUP.fullmatch(name.rstrip("+")) for name, _value in pairs):
        return True
    # A name joined to an expansion that is empty when it runs is that name (#2690): `env
    # "BASH_ENV${X}=…"`, `export BASH_ENV$(true)=…`, env -S's own `${X}` (`BASH${X}_ENV=…`). And on the
    # command line an operand of a wrapper that takes `NAME=value` words (env, sudo) or of a
    # declaration whose name an expansion builds at all asks (`env $(echo BASH_ENV)=…`, `export "$N"=…`).
    if any(re.search(r"[$`]", name) and _SHELL_STARTUP.fullmatch(_without_expansions(name).rstrip("+"))
           for name, _value in pairs):
        return True
    # A brace form bash expands before env, a wrapper or a declaration sees it (`env BASH_{ENV,X}=…`,
    # `export {BASH_ENV,X}=…`, `env BASH_{ENV=a,X=b}`): any word before the command, any word a
    # wrapper takes as `NAME=value` and any operand of a declaration that holds a comma or a range
    # brace asks, wherever it stands, without splitting it at `=` first (#2690 review).
    braced = [*argv[: at + 1], *handed, *(w for w in said[1:] if declared)]
    # Any `{` with a `}` after it asks, nested or odd ones too: when unsure, ask (#2690 review).
    # (`${x,,}` and the like are expansions, no brace form: taken out first.)
    if any(isinstance(w, str) and "{" in w and _brace_in_name(w) for w in braced):
        return True
    wrapper = bool(argv) and isinstance(argv[0], str) and argv[0].rsplit("/", 1)[-1] in _WRAPPERS
    operands = declared + [tuple(w.split("=", 1)) for w in ([*argv[1: at + 1], *handed] if wrapper else [])
                           if isinstance(w, str) and "=" in w]
    if not _IN_SCRIPT[0] and any(_without_expansions(name) != name for name, _value in operands):
        return True
    # A wrapper this reader does not unwrap may still hand one on: `find -exec env BASH_ENV=… bash`,
    # `xargs env …`, `bwrap --setenv BASH_ENV …`. So the name as a `NAME=` word anywhere in the
    # command, or after a `--setenv`, asks too (#2670 review); a word in a message that spells one
    # asks with it, which is the price of reading no wrapper's options.
    words = [w for w in [*argv, *runs] if isinstance(w, str)]
    if any(_EMBEDDED_STARTUP.search(w) or "=" in w and re.search(r"[$`]", w) and _EMBEDDED_STARTUP.search(
            _without_expansions(w)) for w in words) or any(
            a in ("--setenv", "--set-env") and _SHELL_STARTUP.fullmatch(b) for a, b in zip(words, words[1:], strict=False)):
        return True
    return any(_SUBSTITUTES.search(value) and _sh_runs_push(value, judge=judge, sh=True)
               for _name, value in pairs)


def _brace_in_name(word):
    """Whether the name part of a `NAME=value` word (all of a word with no `=`), its expansions taken
    out, holds a `{`: fail closed, nested or odd braces included (`BASH_E{{NV=…,X=1},Y=1}`,
    `{X+=1,PATH=/x}`), since a plain identifier never holds one (#2690 review)."""
    return "{" in _without_expansions(word).split("=", 1)[0]


_EXPANSION = re.compile(r"\$\{[^{}]*\}|\$\([^()]*\)|\$[A-Za-z_][A-Za-z0-9_]*|\$[0-9@*#?$!-]|`[^`]*`")


def _without_expansions(word):
    """`word` with every `${…}`, `$(…)`, `$NAME` and backtick taken out, innermost first."""
    word = str(word)
    for _ in range(64):
        bare = _EXPANSION.sub("", word)
        if bare == word:
            return bare
        word = bare
    return word


# THE NAMES THAT STEER WHICH GIT OR GH RUNS, AND WHAT THEY READ (#2690): git's and gh's own variables,
# the PATH that finds them, and the HOME and XDG directories their global config (and so its aliases)
# lives in. Handed to a git directly they are read where git is (`GIT_CONFIG_*`), but handed to a
# script the git inside it was read without them: `GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=alias.st
# GIT_CONFIG_VALUE_0=push bash st.sh` pushed unasked through the script's `git st origin main`.
_STEERING = re.compile(r"(?:GIT|GH)_[A-Za-z0-9_]*|PATH|HOME|XDG_CONFIG_HOME|XDG_CONFIG_DIRS")
# The ones of those that move the git or gh a direct call reaches, or the config it reads aliases from.
_STEERING_DIRECT = re.compile(r"PATH|HOME|XDG_CONFIG_HOME|XDG_CONFIG_DIRS|GH_CONFIG_DIR")
_STEERING_WORD = re.compile(r"(?:(?:GIT|GH)_[A-Za-z0-9_]*|PATH|HOME|XDG_CONFIG_HOME|XDG_CONFIG_DIRS)\+?=")
# The startup names as a word of their own: what a two-word setter or `read`, `printf -v`, `for` or a
# `${NAME:=…}` under `set -a` takes.
_STARTUP_NAME = re.compile(r"BASH_ENV|ENV|SHELLOPTS|BASHOPTS|PS[0-4]|PROMPT_COMMAND|BASH_FUNC_[^=\s]*")
_STARTUP_WORD = re.compile(r"(?<![A-Za-z0-9_])(?:BASH_ENV|ENV|SHELLOPTS|BASHOPTS|PS[0-4]|PROMPT_COMMAND"
                           r"|BASH_FUNC_[^=\s]*)(?![A-Za-z0-9_])")
# Commands that take a variable's name and its value as words of their own (`tmux setenv -g NAME
# VALUE`, `tmux set-environment`, `launchctl setenv`, `screen -X setenv`, bwrap's `--setenv`) and hand
# it to what they start later.
_SETTERS = {"setenv", "set-environment", "--setenv", "--set-env", "set-env", "setenv-global"}


def _hands_steering(cmd, argv, runs, wrapped, assigned, _here):
    """True when a command hands a name that steers git or gh to a script, recipe or wrapper whose git
    this reads without it (#2690); see `_STEERING`."""
    if not runs or not isinstance(runs[0], str):
        return False
    head = runs[0].rsplit("/", 1)[-1]
    words = [w for w in [*argv, *runs] if isinstance(w, str)]
    # A setter hands the name to what the same server, manager or sandbox starts later: `tmux setenv
    # -g BASH_ENV ./e.sh; tmux new bash x.sh` (#2690). Its options may stand between, so any later word.
    first = argv[0].rsplit("/", 1)[-1] if argv and isinstance(argv[0], str) else head  # bwrap, not its git
    for k, w in enumerate(words):
        if first not in ("git", "gh") and first not in _INERT and w in _SETTERS and any(
                _STEERING.fullmatch(b) or _STARTUP_NAME.fullmatch(b) for b in words[k + 1:]):
            return True
    # The rest holds on the command line; inside a script a variable that moves PATH or git's config
    # is accepted boundary B (CLAUDE.md), as the installer's own `env HOME=… git …` lines are.
    if _IN_SCRIPT[0]:
        return False
    # Any command may start a git or a gh, or a script that does (a shell on stdin, `-c`, `eval`, a
    # program in another language, a wrapper this reader does not unwrap), so a name that steers them
    # handed to any command but one that runs nothing asks (#2690, fail closed): in front of it, as a
    # wrapper's variable, set anywhere on the line (an exported or inherited name such as PATH reaches
    # it either way), or as a `NAME=` word past the command (`find -exec env GIT_CONFIG_…=… git st`,
    # `xargs env …`, a make variable). git and gh called directly read their own `GIT_*` and `GH_*`
    # where they are; for them only what moves the binary or the config they read asks.
    names = [*(name for name, _value, _appends in cmd.prefix), *wrapped, *(assigned or {})]
    names += [w.split("=", 1)[0] for w in itertools.takewhile(lambda w: isinstance(w, str) and "=" in w, runs)]
    # A moved PATH finds another program under an inert name (`PATH=/x:$PATH cat f`): with PATH
    # handed on, only a builtin with no wrapper in front stays inert (#2690 review).
    moved = any(str(n).rstrip("+") == "PATH" for n in names)
    # A path-qualified name is the file at that path, never the inert command of that name (`/tmp/true`).
    pathed = "/" in runs[0]
    if head in _STEERING_INERT and not pathed and not (
            moved and (head not in _STEERING_BUILTINS or wrapped or argv[:1] != runs[:1])):
        return False
    if head in ("git", "gh"):
        return any(_STEERING_DIRECT.fullmatch(str(n).rstrip("+")) for n in names)
    # A `NAME=` word past the command, its expansions taken out (`"HOME${X}=…"`); one with a brace form
    # in it asks whole (`BASH_{ENV,X}=…`, #2690 review).
    return any(_STEERING.fullmatch(str(n).rstrip("+")) for n in names) or any(
        isinstance(w, str) and "=" in w and (_STEERING_WORD.match(_without_expansions(w))
                                             or "{" in w and _brace_in_name(w))
        for w in runs[1:])


# Commands that run nothing a name could steer: they read, print, move the shell or declare.
_STEERING_INERT = {*_INERT, "export", "declare", "typeset", "local", "readonly", "cd", "pushd", "popd", "true", "false", ":", "test", "[", "[[",
                   "unset", "set", "shopt", "read", "sleep", "mkdir", "rm", "cp", "mv", "touch", "ls"}
# Those of them bash runs itself, which no PATH can replace.
_STEERING_BUILTINS = {"echo", "printf", "export", "declare", "typeset", "local", "readonly", "cd", "pushd", "popd",
                      "true", "false", ":", "test", "[", "[[", "unset", "set", "shopt", "read"}


def _declaration(runs):
    """(the builtin, its flag letters, its operands) of an `export`, `declare`, `typeset`, `local` or
    `readonly` (behind `builtin` or `command` too), or None."""
    said = list(itertools.dropwhile(lambda w: w in ("builtin", "command", "--", "-p"), runs))
    if not said or said[0] not in ("export", "declare", "typeset", "local", "readonly"):
        return None
    flags = "".join(w[1:] for w in said[1:] if isinstance(w, str) and w[:1] == "-" and w[:2] != "--")
    return said[0], flags, [w for w in said[1:] if isinstance(w, str) and w[:1] not in ("-", "+")]


def _exports_function(runs):
    """True when a function is exported to the commands after it (`export -f gh`, `declare -fx gh`):
    one defined in an earlier command, which this line does not show, runs in the bash it starts in
    place of the command of that name (#2690). On the command line any; inside a script one named as
    git, gh or a shell."""
    found = _declaration(runs)
    if found is None:
        return False
    builtin, flags, operands = found
    if "f" not in flags or builtin == "export" and "n" in flags or builtin not in ("export", "declare", "typeset"):
        return False
    if builtin != "export" and "x" not in flags:
        return False
    return not _IN_SCRIPT[0] or any(str(n).rsplit("/", 1)[-1] in {"git", "gh", *_SHELLS} for n in operands)


def _declares_unread(runs):
    """True when a declaration sets a startup name in a form the reading of `_hands_shell_startup` does
    not see (#2690): a nameref to one (`declare -n r=BASH_ENV; export r=…`), and a brace form
    (`export {BASH_ENV,X}=…`). On the command line every nameref and every brace or expansion in a
    name asks: what it refers to or expands to is not read here."""
    found = _declaration(runs)
    if found is None:
        return False
    builtin, flags, operands = found
    for word in operands:
        name, eq, value = word.partition("=")
        if "n" in flags and builtin != "export" and (
                _STARTUP_NAME.fullmatch(_without_expansions(value) if eq else name) or not _IN_SCRIPT[0]):
            return True
        if "{" in name:
            names = sw._braces(_without_expansions(name).rstrip("+"))
            if not _IN_SCRIPT[0] or names is None or any(_STARTUP_NAME.fullmatch(n) for n in names):
                return True
    return False


# The variables and the config keys gh takes a command from (#2690): its pager (GH_PAGER, then the
# config's `pager`, then PAGER), its editor and its browser. `GH_FORCE_TTY=1 GH_PAGER='git push origin
# main' gh pr list` and `gh config set pager 'git push origin main'` pushed unasked.
_GH_COMMAND_VARS = ("GH_PAGER", "PAGER", "GH_EDITOR", "GIT_EDITOR", "VISUAL", "EDITOR", "GH_BROWSER", "BROWSER")
_GH_COMMAND_KEYS = {"pager", "editor", "browser"}


def _gh_given_command_pushes(runs, environment, wrapped, judge):
    """True when a gh is handed a command to run, in its environment or written into its config, that
    pushes, runs a script, or (on the command line) cannot be read."""
    head = runs[0].rsplit("/", 1)[-1] if runs and isinstance(runs[0], str) else ""
    if head in _INERT or head == "git":
        return False
    for k, word in enumerate(runs):
        if not (isinstance(word, str) and word.rsplit("/", 1)[-1] == "gh"):
            continue
        values = [v for n in _GH_COMMAND_VARS for v in (environment.get(n), wrapped.get(n)) if v is not None]
        rest, j = [], k + 1
        while j < len(runs):
            if runs[j] in ("-h", "--host", *_GH_VALUE_OPTS):
                j += 2
                continue
            if isinstance(runs[j], str) and not runs[j].startswith("-"):
                rest.append(runs[j])
            j += 1
        if rest[:2] == ["config", "set"] and len(rest) > 2 and rest[2] in _GH_COMMAND_KEYS:
            values.append(rest[3] if len(rest) > 3 else sw.Unread(""))
        for value in values:
            if isinstance(value, sw.Unread):
                if not _IN_SCRIPT[0]:
                    return True
                continue
            try:
                words = shlex.split(str(value))
            except ValueError:
                return True
            if judge(str(value)) or _scripts_run(words) or _runs_stdin(words):
                return True
    return False


# SET -A EXPORTS WHAT IS ASSIGNED WITHOUT A `NAME=` WORD TOO (#2690): `read`, `printf -v`, a `for`
# loop's name, `${NAME:=…}`, `mapfile`, `getopts`, arithmetic. Where allexport may be on, a startup name
# standing as a word of its own anywhere in the text asks. Read coarsely, never by set's own option
# parsing (each precise reading was passed: a word's position, the options of `command` or `time`,
# `set -o -a`): a command counts as "allexport possibly on" when a word of it unquotes to `set`,
# `shopt` or `eval` and a later word is `-a`-like (a `-` or `+` word holding `a`), is `allexport`, or
# is `-o` or `+o`, whatever follows, or is a word it cannot read (in a script too). On the command
# line a command with any word it cannot read counts as well, and so does any `eval`.
# A line it cannot parse counts, and so does the plain spelling (`_ALLEXPORT_ON`). When unsure, ask.
_ALLEXPORT_ON = re.compile(r"(?<![\w.-])set\s+(?:[^\n;&|]*\s)?(?:-[A-Za-z]*a[A-Za-z]*(?![\w-])|-o\s*allexport"
                           # a cluster holding `o` takes a later word for its value (`set -eo allexport`, `-oe "$O"`)
                           r"|[-+][A-Za-z]*[oO][A-Za-z]*\s+(?:[^\n;&|]*\s)?(?:allexport|[\"']?[$`]))")


def _turns_allexport_on(word):
    # A cluster with an `o` in it (`-oe allexport`) is caught by its value: `allexport` counts as a word.
    return word in ("-o", "+o", "allexport") or bool(re.fullmatch(r"[-+]\S*a\S*", word))


# A STARTUP NAME FORMED INDIRECTLY (#2728). `_startup_named_under_allexport` looks for the name as a
# word; three spellings build it so no word holds it: `read "${N}NV"` under `set -a`, a shell started
# with allexport on whose script this does not read (`bash -a x.sh`), and `env $(: "(=)")BASH_E{NV,X}=…`.
# So, fail closed: where allexport may be on, any command with a word it cannot read asks (a name may
# be assigned through `read`, `declare`, `printf -v`, `wait -p`, `${!name:=…}` and more); a shell
# started with an allexport option asks whatever it runs; and an `env` word holding an expansion
# beside a brace expansion asks.
# A brace expansion (`{NV,X}`, `{a..b}`), not a parameter's `${…}`.
_BRACE_EXPANSION = re.compile(r"(?<!\$)\{[^{}]*(?:,|\.\.)[^{}]*\}")


# A shell's own options as bash takes them before its first operand (#2728 review): long ones with
# `--` or a single dash, and the letters of a short cluster. Anything else there asks.
_SHELL_LONG_OPTIONS = {"login", "norc", "noprofile", "posix", "rcfile", "init-file", "debugger", "dump-strings",
                       "dump-po-strings", "help", "verbose", "version", "wordexp", "restricted", "pretty-print"}
_SHELL_SHORT_LETTERS = set("abcefhiklmnprstuvxBCDEHPToO")
# The shells, by name: up to two letters, then `sh` and a version (`ksh93`, `bash5`, `bash5.2`), but ssh
# and `push` (`git push`, `pnpm push`), and this set besides. A wider net (`unshare`, `openssl -sha256`,
# `npm publish`) read their options as a shell's and asked on ordinary lines.
_SHELL_NAME = re.compile(r"(?!ssh$|push$)[a-z]{0,2}sh[\d.]*|busybox")
_ALLEXPORT_SHELLS = {"sh", "bash", "rbash", "dash", "zsh", "ksh", "mksh", "lksh", "oksh", "pdksh", "ash", "hush",
                     "yash", "busybox"}


def _starts_allexport(words, shell="bash"):
    """Whether a shell's own options, the words before its first operand, may turn allexport on. Fails
    closed: an option word that is not exactly a known form asks. A known long option (`--norc`,
    `-noprofile`; `rcfile` and `init-file` with their value) passes; a short cluster asks when it holds
    `a`, a letter bash does not take, or an `o`/`O` whose value (one per letter, in order) is
    `allexport` or a word it cannot read. A word it cannot read where an option may stand counts as the
    operand (`bash "$SCRIPT"`, as the rest of this gate reads it). `-c` takes no value: its string is the
    first operand."""
    i = 0
    while i < len(words):
        w = words[i]
        if not w.literal or not re.match(r"[-+]", w.text) or w.text in ("-", "--"):
            return False
        # A long option with one dash is bash's and rbash's only; another shell reads it as a cluster.
        long = w.text[2:] if w.text.startswith("--") else w.text[1:] if shell in ("bash", "rbash") else None
        if long in _SHELL_LONG_OPTIONS and w.text[0] == "-":
            i += 2 if long in ("rcfile", "init-file") else 1
            continue
        cluster = w.text[1:]
        if w.text.startswith("--") or not cluster or "a" in cluster or not set(cluster) <= _SHELL_SHORT_LETTERS:
            return True
        n = sum(c in "oO" for c in cluster)
        if any(not v.literal or v.text == "allexport" for v in words[i + 1:i + 1 + n]):
            return True
        i += 1 + n
    return False


def _is_shell(name, before):
    """Whether a word names a shell (`_SHELL_NAME`, `_ALLEXPORT_SHELLS`), so versioned names count
    (`ksh93`, `bash5`); git's own subcommands are none."""
    return name in _ALLEXPORT_SHELLS or (before != "git" and bool(_SHELL_NAME.fullmatch(name)))


def _set_turns_allexport_on(words):
    """Whether `set` or `shopt` with these parsed words (quotes and backslashes out) may turn allexport
    on: a word it cannot read, a cluster holding `a` (set's), or a value of an `o` that unquotes to
    `allexport` or cannot be read (`set -eo allexport`, `set -o all""export`, `shopt -so allexport`)."""
    name = words[0].text.rsplit("/", 1)[-1]
    for k, w in enumerate(words[1:], 1):
        if not w.literal:
            return True
        if not re.match(r"[-+]", w.text) or w.text in ("-", "--"):
            continue
        if name == "set" and "a" in w.text[1:] and not w.text.startswith("--"):
            return True
        if "o" in w.text[1:] and any(not v.literal or v.text == "allexport" for v in words[k + 1:]):
            return True
    return False


def _startup_formed_indirectly(text, in_script=False):
    text = str(text)
    try:
        segments = sw.split(text) + [(op, inner) for inner in sw.substitutions(text) for op, inner in sw.split(inner)]
        allexport = bool(_ALLEXPORT_ON.search(text))
        for _op, segment in segments:
            words = list(sw.simple(segment).words)
            names = [w.text.rsplit("/", 1)[-1] if w.literal else None for w in words]
            for k, name in enumerate(names):
                before = names[k - 1] if k else None
                # `set` and `shopt` as a command (`env_after_hardening set "$f"` is another's argument).
                if name in ("set", "shopt") and (k == 0 or before in ("builtin", "command", "eval")) and (
                        _set_turns_allexport_on(words[k:])):
                    allexport = True
                # A command word it cannot read may be a shell (`$SH -a x`): read as one on the command
                # line. In a script, where `[[ "$x" -eq 0 ]]` stands on every page, only a named shell.
                shell = (name is None and k == 0 and not in_script) or (name is not None and _is_shell(name, before))
                if shell and _starts_allexport(words[k + 1:], name or ""):
                    allexport = True
                    if not in_script:
                        return True
                if name == "env" and any(re.search(r"[$`]", w.text) and _BRACE_EXPANSION.search(w.text)
                                         for w in words[k + 1:]):
                    return True
            # Any word it cannot read, where allexport may be on: a list of the commands that assign by
            # name stays short of one (`wait -p`, `${!name:=…}`), so none is kept (#2728 review).
            if allexport and any(not w.literal for w in words):
                return True
    except Exception:
        return True
    return False


def _startup_named_under_allexport(text, in_script=False):
    text = str(text)
    # The startup name as bash reads the word, quotes and backslashes out (`BASH_E''NV`, #2690 review).
    if not (_STARTUP_WORD.search(text) or _STARTUP_WORD.search(re.sub(r"[\"'\\]", "", text))):
        return False
    if _ALLEXPORT_ON.search(text):
        return True
    try:
        segments = sw.split(text) + [(op, inner) for inner in sw.substitutions(text) for op, inner in sw.split(inner)]
        for _op, segment in segments:
            words = list(sw.simple(segment).words)
            if not in_script and any(not w.literal for w in words):
                return True
            # Every word, read or not: after `set`, `shopt` or `eval` a word it cannot read may be `-a`
            # (`set "$x"` in a script too, #2690 review). And any command followed by an `-a`-like
            # option, `-o`, `+o` or `allexport` may be a shell started with allexport on (`/bin/mksh -a`,
            # `busybox sh -a`, `bash -o allexport`): no list of shells (#2690 review). In a script,
            # where `cp -a` and `ls -la` are everyday lines, only a word that names a shell by its form
            # (`*sh`, busybox) counts. One pass from the end, so a long command stays linear.
            unread_or_on = literal_on = False
            for w in reversed(words):
                name = w.text.rsplit("/", 1)[-1] if w.literal else None
                if name == "eval" and not in_script:
                    return True
                if name in ("set", "shopt", "eval") and unread_or_on:
                    return True
                shellish = not in_script or w.literal and re.fullmatch(r".*sh|busybox", name or "")
                if shellish and literal_on:
                    return True
                on = w.literal and _turns_allexport_on(w.text)
                unread_or_on = unread_or_on or on or not w.literal
                literal_on = literal_on or on
    except Exception:
        return True
    return False


# A gh alias is read where the command line that sets it also runs it (`_gh_command_aliases`), and
# from gh's config.yml. A script reads line by line, so an alias set on one line and run on the next
# went unasked, and so did one set to a value this cannot read (`gh alias set up "$CMD"`) or brought
# in by `gh alias import` (#2670). So the definition itself is judged: one that pushes when it runs
# asks wherever it stands, and so do one whose name or expansion is not readable and every import:
# on the command line since #2670, and inside a script since #2690, an exception to the rule of 26
# September (what a script holds that this cannot read asks nothing), because an alias a script sets
# outlives it in gh's config and runs wherever its name is called later. A `gh` behind a wrapper this
# reader does not unwrap (`find -exec`, `xargs`) is judged where it stands (#2690).
def _gh_alias_definition_pushes(runs, judge, assigned, here):
    head = runs[0].rsplit("/", 1)[-1] if runs and isinstance(runs[0], str) else ""
    if head in _INERT or head == "git":
        return False  # a word that only spells one (`echo gh alias set …`) sets nothing
    return any(_gh_alias_defines_push(runs[k:], assigned, here) for k, w in enumerate(runs)
               if isinstance(w, str) and w.rsplit("/", 1)[-1] == "gh")


def _gh_alias_defines_push(runs, assigned, here):
    if len(runs) < 3 or runs[1] != "alias":
        return False
    if runs[2] == "import":
        return True
    if runs[2] != "set":
        return False
    rest = runs[3:]
    # Its own flags are `--shell` and `--clobber`, bare or with a bool literal (`--shell=true`), read
    # as pflag reads them: anywhere before `--`, since cobra takes flags between the positionals too;
    # after `--` every word, a dash first or not, is a name or the expansion. Another dash word before
    # `--` is a flag gh refuses, and a removed flag that holds a shell character is no flag this
    # reads: both ask (#2670 review; inside a script too since #2690).
    words, shell, dashdash = [], False, False
    for t in rest:
        if dashdash or t == "-" or not t.startswith("-"):
            words.append(t)
        elif t == "--":
            dashdash = True
        elif m := _GH_ALIAS_FLAG.fullmatch(t):
            if m.group(1).startswith("-s") or m.group(1) == "--shell":
                shell = m.group(2) is None or m.group(2).lower() in ("true", "1", "t")
        else:
            return True
    if len(words) < 2 or any(isinstance(w, sw.Unread) or w == "-" for w in words[:2]):
        return True
    expansion = words[1]
    # A shell alias runs through sh: read as bash and as sh read it (#2554).
    # A shell alias runs its body with the call's words (`"$@"`, `eval "$1"`, a `for` over them), so
    # what it runs is decided by the call, not by this line: every shell alias asks (#2670 review).
    if shell or expansion.startswith("!"):
        return True
    # gh splits an expansion as google/shlex does, which Python's shlex reads apart where a quote, a
    # backslash or a `#` stands (`"\p"r merge` is `pr merge` to gh): such an expansion asks (#2670 review).
    if re.search(r"[\\\"'#]", expansion):
        return True
    try:
        tokens = shlex.split(expansion)
    except ValueError:
        return True
    # gh fills `$1`… from the call and appends what is left, so an expansion with a placeholder, any
    # `api`, and a `pr`, `release` or `repo` without a subcommand known to push nothing become
    # whatever the call adds. Its words are found as `_gh_pushes` finds them: past every option and
    # the value of `-R`, `--repo` and `--hostname` (#2670 review).
    if any(_ALIAS_PLACEHOLDER.search(t) for t in tokens):
        return True
    words, k = [], 0
    while k < len(tokens) and len(words) < 2:
        if tokens[k] in _GH_VALUE_OPTS:
            k += 1
        elif not tokens[k].startswith("-"):
            words.append(tokens[k])
        k += 1
    # An alias of `alias` defines aliases the call names, which no line here shows (#2670 review). One
    # of `extension` runs an extension's code, and so does one of a word that is no gh command of its
    # own, an installed extension's name (#2690: `gh alias set up 'ext exec x'`).
    if words[:1] in (["api"], ["alias"], ["extension"]) or not words or words[0] not in _GH_COMMANDS:
        return True
    if words[:1] in (["pr"], ["release"], ["repo"]) and words[1:2] not in [[w] for w in _GH_SAFE_SUB[words[0]]]:
        return True
    return _gh_pushes(["gh", *tokens], None, assigned, here, direct=False)


_ALIAS_PLACEHOLDER = re.compile(r"\$(\d|@|\*|\{)")
# pflag reads a repeated bool shorthand (`-ss`) as the flag again (#2670 review). Its names are read
# as pflag reads them, case and all, and so are the literals strconv.ParseBool takes (#2690): `--Shell`
# and `-S` are no flag of gh's, and a word that is none asks.
_GH_ALIAS_FLAG = re.compile(r"(-s+|--shell|--clobber)(?:=(1|t|T|TRUE|true|True|0|f|F|FALSE|false|False))?")
# The subcommands of each that read and push nothing, whatever the call appends.
_GH_SAFE_SUB = {
    "pr": ("view", "list", "status", "diff", "checks", "checkout"),
    "release": ("view", "list", "download"),
    "repo": ("view", "list", "clone"),
}


def _scripts_run(tokens, stdin=()):
    """The script paths one segment's words run, in the order they appear; `stdin` holds the files
    fed to it on its standard input, which a shell given no script runs."""
    k = 0
    # Assignments, and wrappers with their options, before the command itself.
    while k < len(tokens):
        tok = tokens[k]
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tok):
            k += 1
            continue
        if tok not in _WRAPPERS:
            break
        k += 1
        while k < len(tokens) and tokens[k].startswith("-"):
            k += 2 if tokens[k] in _WRAPPER_VALUE_OPTS else 1
        if tok == "timeout" and k < len(tokens) and re.match(r"^[\d.]+[smhd]?$", tokens[k]):
            k += 1  # the duration
    if k >= len(tokens):
        return []
    head = re.sub(r"^(?:\$\(|[(`])+", "", tokens[k])  # a `$HOME/x.sh` keeps its `$` (#2176 extra review)
    name = head.rsplit("/", 1)[-1]
    if head.endswith(".sh"):
        return [head]
    if "/" in head and name not in _SHELLS:
        return [_ByPath(head)]  # `./pushit`: a script if the file is one (#2228)
    if name not in _SHELLS and head not in ("source", "."):
        return []
    args, k = [], k + 1
    while k < len(tokens):  # a redirection is no argument
        if _REDIRECT_WHOLE.fullmatch(tokens[k]):
            k += 1
        elif _REDIRECT_OPEN.fullmatch(tokens[k]):
            k += 2
        else:
            args.append(tokens[k])
            k += 1
    if name not in _SHELLS:
        return args[:1]
    at, letters = _shell_operand(args)
    rc = _shell_rcfiles(args)
    if "n" in letters:
        return []  # `bash -n`: read, not run
    if "c" in letters:
        return rc  # `bash -c '…'`: the string is read by _is_git_push
    if "s" in letters:
        return rc + list(stdin)  # `bash -s <args>`: the arguments are the script's, stdin the script
    return rc + (args[at:at + 1] or list(stdin))


class _ByPath(str):
    """A command word that is a path to a file not named `.sh`: a script only if the file is one."""


def _shell_script(path):
    """Whether bash runs the file at `path` as a shell script: its `#!` names a shell, or it has none
    and no NUL before its first newline in its first 80 bytes, as bash's own binary check reads it
    (#2228). An ELF program is none."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(4096)
    except OSError:
        return False
    if not head.startswith(b"#!"):
        return b"\0" not in head[:80].split(b"\n", 1)[0]
    names = [w.rsplit("/", 1)[-1] for w in head[2:].split(b"\n", 1)[0].decode(errors="replace").split()
             if not w.startswith("-")]
    names = names[1:] if names[:1] == ["env"] else names
    return names[:1] != [] and names[0] in _SHELLS


# Where a shell reads its script from when it reads stdin (#2177).
_STDIN = "\0stdin"
_STDIN_PATHS = {_STDIN, "-", "/dev/stdin", "/dev/fd/0", "/proc/self/fd/0"}


def _runs_stdin(runs):
    """Whether `runs` is a shell that reads the commands it runs from stdin: one given no script and
    no `-c`, one given `-s`, or a script named `/dev/stdin` (`source /dev/stdin` too)."""
    return bool(runs) and any(s in _STDIN_PATHS for s in _scripts_run(list(runs), [_STDIN]))


def _printed(runs):
    """[the text an `echo` or a `printf` writes: as written and with its backslash escapes read], or []
    for any other command. A `printf` takes its arguments where its format has a `%`; one it cannot
    place is added. Both readings are judged: `echo -e` and `printf` read the escapes, a plain `echo`
    does not."""
    name = runs[0].rsplit("/", 1)[-1] if runs else ""
    args = list(runs[1:])
    if name == "echo":
        while args and re.fullmatch(r"-[neE]+", args[0]):
            args = args[1:]
        text = " ".join(args)
    elif name == "printf" and args and args[0] != "-v":
        args = args[1:] if args[0] == "--" else args
        if not args:
            return []
        rest = args[1:]
        text = re.sub(r"%[-+ #0-9.]*[a-zA-Z]", lambda _m: rest.pop(0) if rest else "", args[0])
        text = " ".join([text, *rest])
    else:
        return []
    return list(dict.fromkeys([text, sw.decoded(text)]))


def _gh_pushes(tokens, aliases=None, assigned=None, where=None, direct=True, env_names=()):
    """True when the words run `gh pr create`, `gh release create`, `gh repo sync`, write a ref or a
    release or merge via `gh api`, or run a gh alias that does one of those — save a `gh pr create`
    typed directly that `_gh_allowed` lets pass (16 October 2026)."""
    aliases = _gh_config_aliases() if aliases is None else aliases
    for i, tok in enumerate(tokens):
        if tok.lstrip("($`").rsplit("/", 1)[-1] != "gh":
            continue
        words, k = [], i + 1
        while k < len(tokens) and len(words) < 2:
            if tokens[k] in _GH_VALUE_OPTS:
                k += 1
            elif not tokens[k].startswith("-"):
                words.append((tokens[k], k))
            k += 1
        names = tuple(w for w, _k in words)
        if names in _GH_PUSHES:
            # Only the word `gh` itself, read on the command line, with nothing set in front of it.
            if (names == ("pr", "create") and direct and tok == "gh" and tokens[i + 1:i + 3] == ["pr", "create"]
                    and not any("=" in t for t in tokens[:i]) and _sure([*(assigned or {}), *env_names])
                    and _gh_allowed([t for j, t in enumerate(tokens[i + 1:], i + 1)
                                     if j not in (words[0][1], words[1][1])], where or _CWD[0])):
                continue
            return True
        if names[:1] == ("api",) and _gh_api_writes_ref(tokens[words[0][1] + 1:]):
            return True
        if words and names[0] in aliases and names[0] not in _GH_COMMANDS:
            expansion, args = aliases[names[0]], tokens[words[0][1] + 1:]
            if _gh_expansion_unread(expansion):
                return True
            if expansion.startswith("!"):
                if _is_git_push(f"{expansion[1:]} {shlex.join(args)}", assigned):
                    return True
            elif _gh_pushes(["gh", *shlex.split(expansion), *args], {}, assigned, direct=False):
                return True
    return False


# A call of an alias whose expansion this reads apart from gh, or which becomes what no line shows,
# asks (#2690), as its definition does on a line here: one in gh's config.yml was split with Python's
# shlex where a quote, a backslash or a `#` stands, which google/shlex reads otherwise; a placeholder
# gh fills from the call was left in as a word; and one of `alias` (an `alias set` written into the
# config outside Bash), of `extension` or of a word that is no gh command of its own (an installed
# extension) went unjudged. A config value this reader cannot read as one line of text is unread.
def _gh_expansion_unread(expansion):
    if isinstance(expansion, sw.Unread):
        return True
    if expansion.startswith("!"):
        return False  # a shell alias: its line is judged as the command it runs
    if re.search(r"[\\\"'#]", expansion) or _ALIAS_PLACEHOLDER.search(expansion):
        return True
    tokens, k, first = expansion.split(), 0, None
    while k < len(tokens) and first is None:
        if tokens[k] in _GH_VALUE_OPTS:
            k += 1
        elif not tokens[k].startswith("-"):
            first = tokens[k]
        k += 1
    return first is None or first in ("alias", "extension") or first not in _GH_COMMANDS


# `gh api`'s options that carry a value, and the ones among them that make a request body.
_GH_API_VALUE_OPTS = {"-X", "--method", "-f", "--raw-field", "-F", "--field", "-H", "--header",
                      "--input", "-q", "--jq", "-t", "--template", "--hostname", "--cache", "-p",
                      "--preview"}
_GH_API_BODY_OPTS = {"-f", "--raw-field", "-F", "--field", "--input"}


def _gh_api_writes_ref(args):
    """True when `gh api <args>` writes under `git/refs` or `releases` (#1931), merges a pull request
    (`pulls/<n>/merge`) or a branch (`merges`, #2176), updates a pull request's branch, syncs a fork
    (`merge-upstream`) or commits a file (`contents/…` with PUT or DELETE, #2228): a method other than
    GET, which a field implies. A GraphQL query that names a merge or a ref write asks, and so does
    one from a file, `--input` or a value it cannot read."""
    endpoint, method, body, queries = "", None, False, []
    args, k = _gh_short_options(args), 0
    while k < len(args):
        opt, eq, value = args[k].partition("=") if args[k].startswith("--") else (args[k], "", "")
        if opt in _GH_API_VALUE_OPTS:
            if not eq:
                value = args[k + 1] if k + 1 < len(args) else ""
            if opt in ("-X", "--method"):
                method = value
            if opt in _GH_API_BODY_OPTS:
                key, _sep, field = value.partition("=")
                unread = isinstance(value, sw.Unread) and re.search(r"[$`]", field)
                queries += [None] if opt == "--input" or unread else [(field, opt in ("-F", "--field"))] if (
                    key == "query") else []
            body = body or opt in _GH_API_BODY_OPTS
            k += 1 if eq else 2
            continue
        if not opt.startswith("-") and not endpoint:
            endpoint = opt
        k += 1
    if re.search(r"(?:^|/)graphql/?(?:$|\?)", endpoint):
        return any(q is None or (q[1] and q[0].startswith("@")) or _GRAPHQL_WRITES.search(q[0]) for q in queries)
    unread = [v for v in (endpoint, method) if isinstance(v, sw.Unread) and re.search(r"[$`]", v)]
    method = "?" if method in unread else (method or ("POST" if body else "GET")).upper()
    writes = "git/refs" in endpoint or endpoint in unread or re.search(
        r"(?:^|/)(?:releases(?:/|$)|pulls/[^/?]+/(?:merge|update-branch)/?(?:$|\?)|(?:merges|merge-upstream)/?(?:$|\?)"
        r"|branches/[^?]+/rename/?(?:$|\?))", endpoint)
    # A pull request opened, as `gh pr create` opens one; a file committed through the contents API.
    opens = re.search(r"(?:^|/)pulls/?(?:$|\?)", endpoint) and method in ("POST", "?")
    commits = re.search(r"(?:^|/)contents(?:/|$)", endpoint) and method in ("PUT", "DELETE", "?")
    return bool(writes or opens or commits) and method != "GET"


def _gh_short_options(args):
    """`args` with gh's short options split as its flag parser reads them (#2228 review): a value glued
    to its letter (`-fquery=…`, `-f=…`, `-XPOST`) and a cluster (`-if q=…`) become the letter and
    its value, so `-fquery=…` is read as `-f query=…`."""
    out = []
    for a in args:
        if not (a[:1] == "-" and a[1:2] not in ("-", "") and len(a) > 2):
            out.append(a)
            continue
        for j, letter in enumerate(a[1:], 2):
            out.append(f"-{letter}")
            if letter in "XfFHqtp":
                rest = a[j:][1:] if a[j:j + 1] == "=" else a[j:]
                out += [type(a)(rest)] if rest or a[j:j + 1] == "=" else []
                break
    return out


# The GraphQL mutations that merge, queue a merge, update or open a pull request's branch, commit or
# write a ref (#2228).
_GRAPHQL_WRITES = re.compile(r"\b(?:mergePullRequest|enablePullRequestAutoMerge|enqueuePullRequest|"
                             r"updatePullRequestBranch|createPullRequest|revertPullRequest|createCommitOnBranch|"
                             r"updateRefs?|createRef|deleteRef|mergeBranch)\b")


def _resolve(path, bases, home=True):
    """The file `path` names, tried against each base directory; None when it names nothing readable.
    A leading `~`, `$HOME` or `${HOME}` is this shell's home (#2176 extra review), unless `home` is
    False: the command line gives HOME a value of its own. A shell script past `_SCRIPT_MAX_BYTES`
    raises `_PastCap` (#2228 final review); a larger program that is no script is None. A shell given
    the file reads any text, whatever its `#!` names; a file run by its path is a script by its `#!`."""
    by_path = isinstance(path, _ByPath)
    named = re.match(r"(?:~|\$HOME|\$\{HOME\})(?=/|$)", path or "") if home else None
    if named:
        path = os.path.expanduser("~") + path[named.end():]
    if "$" in path or "`" in path or not path or path.startswith("~"):
        return None
    candidates = [Path(path)] if path.startswith("/") else [b / path for b in bases]
    for candidate in candidates:
        try:
            if not candidate.is_file():
                continue
            if candidate.stat().st_size <= _SCRIPT_MAX_BYTES:
                return candidate.resolve()
            with open(candidate, "rb") as fh:
                first = fh.read(80).split(b"\n", 1)[0]
        except OSError:
            continue
        if _shell_script(candidate) if by_path else b"\0" not in first:
            raise _PastCap
    return None


# How many lines a quote may span before the walk stops joining them (#1943 review): past it, the rest
# of the script is unread, and asks (#2228 final review).
_MAX_JOINED_LINES = 64


def _script_lines(text):
    """The command lines of a script as bash reads them: a quote or a substitution still open at the
    end of a line reads on into the next (#1943 review: `git commit -m "first` / `second" && git push`
    was cut in two, and the push lost with the second half), and so does a backslash that ends a line
    outside a comment; the body of a here-document is data unless a shell, `eval` or `source` may
    read it, and it ends at the line that is its delimiter as bash reads it (the security review of
    51615fb7f: `<<E"O"F` ended at a line `E`, a body line ending in a backslash swallowed the
    delimiter, and a line `EOF ` ended the body bash reads on). A line ends at a newline alone: a
    carriage return or a form feed is part of it, as in bash (the review of 0ed747d75)."""
    lines = text.split("\n")
    skipped, ends, pending, joined = set(), set(), "", 0
    inside: set[int] = set()  # lines within a single quote, which only a `'` ends (#2235)
    # Heredocs opened outside a `$(…)` on the command line so far: bash reads their bodies from the
    # line after the one that ends it, past a backslash or a quote that runs on (POSIX 2.7.4: after
    # the next newline token), and one inside an open `$(…)` from the next line when the text in it
    # ends there (#2235 review).
    deferred: list[tuple] = []
    free = 0  # the first line past the bodies placed so far
    expanded: list[str] = []  # the commands in data bodies that bash expands, not yet handed on

    def place(found, at, runs, by_sh):
        """Mark the bodies of `found`, in order from line `at`; return the line past the last one."""
        for opener in found:
            body = _body_end(lines, at, *opener[2:])
            if body is None:
                break  # never delimited: no heredoc to this reader, and its lines stay commands
            first, last = body
            # A here-document a shell may read is lines it runs; any other is data (a PR body), but
            # under a delimiter with no quote in it its `$(…)` and backticks run (#2281).
            skipped.update(range(first, last + 1) if runs else range(at, last + 1))
            ends.update([last] if runs else [])
            if runs and by_sh:
                expanded.append(_ShText("\n".join(lines[at:first])))  # read as sh reads it too
            if not runs and opener[4]:
                body = _joined("\n".join(lines[at:first]))
                expanded.extend(_Subshell(x) for x in sw.substitutions(body, True))
            at = last + 1
        return at

    for k, line in enumerate(lines):
        if k in inside:
            continue  # joined to `pending` already, at the line that opened the quote
        if k in skipped:
            if k in ends and pending:  # a body a shell reads ends with its own last line
                yield pending
                pending = ""
                yield from expanded
                expanded.clear()
            continue  # a delimiter, or data a command reads, not lines a shell runs
        # A line that a quote or a backslash joins to the one before it opens heredocs too, read in
        # that context (#2235: `echo \` / `&& cat <<EOF` read its body as commands, and a body line
        # `it's` hid the push after it inside a quote).
        context = f"{pending}\n" if pending else ""
        found = [o for o in _heredoc_openers(context + line) if o[0] >= len(context)]
        if found:
            ends_inside = _newline_in_substitution(context + line)
            now = [o for o in found if ends_inside and _in_substitution(context + line, o[0])]
            deferred += [o for o in found if o not in now]
            line = _without(line, [(o[0] - len(context), o[1] - len(context)) for o in found])
            if now:
                free = place(now, max(k + 1, free), bool(_RUNS_BODY.search(context + line)),
                             bool(_SH_BODY.search(context + line)))
        line, joined = (f"{pending}\n{line}", joined + 1) if pending else (line, 0)
        if sw.simple(line).unterminated or _continues(line):
            if joined >= _MAX_JOINED_LINES:
                raise _PastCap
            pending = line
            # Within a single quote nothing but a `'` ends it: the lines up to the next that holds one
            # join it unread, and count nothing against the bound (#2235: a 70-line awk program in
            # single quotes in the installer asked at every run), in one join (#2281: one at a time,
            # a 512 KB quote took seconds).
            if _ends_in_single_quote(line):
                at = k + 1
                while at < len(lines) and "'" not in lines[at] and at not in skipped:
                    at += 1
                inside.update(range(k + 1, at))
                pending = "\n".join([line, *lines[k + 1:at]])
            continue
        if deferred:
            free = place(deferred, max(k + 1, free), bool(_RUNS_BODY.search(line)), bool(_SH_BODY.search(line)))
            deferred = []
        pending = ""
        yield line
        # A data body's commands follow the line that holds its opener, once that line is whole: one
        # in an open `$(…)` (`cd sub; x=$(cat <<E`) runs where that line takes it (#2281 review).
        yield from expanded
        expanded.clear()
    if pending:
        yield pending
    yield from expanded


class _Subshell(str):
    """The text of a `$(…)` or backticks in a data heredoc: a subshell's commands, read on their own so
    that a `cd` in them moves nothing after them (#2281 review)."""


def _ends_in_single_quote(text):
    """Whether `text` ends inside a single quote: one it leaves open, or one inside a `$(…)` it leaves
    open, where a `'` quotes as it does outside (#2281: `x=$(awk '` and an 80-line program asked).
    Likewise in a `<(…)` or `>(…)`; not inside backticks, which end at the first backtick whatever the
    quotes."""
    if not sw.simple(text + "'").unterminated:
        return sw.simple(text).unterminated
    tokens = [t for t in sw._lex(text)[0] if t[0] == "word"]
    if not tokens or tokens[-1][3] != len(text):
        return False
    kind, inner, _quoted, spelled = tokens[-1][1].parts[-1]
    if kind != "run" or not spelled.startswith(("$(", "<(", ">(")) or spelled.startswith("$((") or spelled != spelled[:2] + inner:
        return False  # not a `$(…)` or `<(…)` left open
    # The shared reader's caches keep each text it lexes: 24 levels around 200 KB, each line of them
    # lexed again, held 700 MB (#2556 review). Past 8 MB of texts not lexed before it asks.
    if inner not in _LEXED:
        _LEXED.add(inner)
        _LEXED_SIZE[0] += sys.getsizeof(inner)  # bytes: an emoji is 4 a character
        if _LEXED_SIZE[0] > _MAX_LEXED:
            raise _PastCap
    return _ends_in_single_quote(inner)


_LEXED = set()
_LEXED_SIZE = [0]
_MAX_LEXED = 8 * 1024 * 1024


def _body_end(lines, at, delimiter, strip, joins):
    """(first, last) of the lines from `at` on that make a heredoc's delimiter line, or None when it
    never comes: the reader's `body_end`, which the shell and commit guards read a body with too (#3032)."""
    return sw.body_end(lines, at, delimiter, strip, joins)


def _joined(body):
    """The body of a heredoc whose delimiter is unquoted with each backslash-newline taken out, as bash
    and sh expand it (#2554: `$\\` and `(git push)` on the next line run as `$(git push)`)."""
    return re.sub(r"(?<!\\)((?:\\\\)*)\\\n", r"\1", body)


def _odd_backslash(text):
    """Whether `text` ends in a backslash no other backslash escapes (the reader's `odd_backslash`)."""
    return sw.odd_backslash(text)


def _continues(line):
    """Whether `line` ends in a backslash that joins the next line: one outside a comment (a backslash
    there ends nothing, as bash reads it), not itself escaped."""
    return _odd_backslash(sw.uncommented(line))


# Where a `<<` or `<<-` stands; whether it opens a heredoc, and its delimiter, are read past it.
_HEREDOC_OP = re.compile(r"(?<!<)<<(?!<)(-?)")


def _heredoc_openers(line):
    """[(start, end, delimiter, tabs stripped, body joins)] of the heredocs `line` opens as bash reads them: a `<<`
    outside quotes and comments and arithmetic, the guards' own reading (#2228 final review: one in a
    comment, in quotes, a `<<<` or a shift in `$((…))` was taken for one), or inside a `$(…)` still
    open there (`git commit -m "$(cat <<'EOF'`), where bash opens one too. The delimiter is the word
    after it with its quotes removed (`E"O"F`, `'E'OF` and `\\EOF` are `EOF`), by the shared reader."""
    from guard_protected_paths_bash import _opens_heredoc

    out = []
    for m in _HEREDOC_OP.finditer(line):
        if out and m.start() < out[-1][1]:
            continue  # a `<<` inside the word of the delimiter before it
        if not (_opens_heredoc(line, m.start()) is True or _in_substitution(line, m.start())):
            continue
        rest = line[m.end():]
        lead = len(rest) - len(rest.lstrip(" \t"))
        tokens = sw._lex(rest[lead:])[0]
        if not tokens or tokens[0][0] != "word" or tokens[0][2] != 0:
            continue
        word = tokens[0][1]
        joins = not any(quoted for _kind, _value, quoted, _spelled in word.parts)
        out.append((m.start(), m.end() + lead + tokens[0][3], word.text, bool(m.group(1)), joins))
    return out


def _in_substitution(line, pos):
    """Whether the `<<` at `pos` opens a heredoc inside a `$(…)` or backticks that `line` leaves open
    there, quoted or not; a `$((…))` is arithmetic."""
    from guard_protected_paths_bash import _opens_heredoc

    tokens = [t for t in sw._lex(line[:pos])[0] if t[0] == "word"]
    if not tokens or tokens[-1][3] != pos:
        return False
    kind, inner, _quoted, spelled = tokens[-1][1].parts[-1]
    if kind != "run" or spelled.startswith("$((") or spelled.endswith(")" if spelled[:1] == "$" else "`"):
        return False
    rest = inner + line[pos:]
    return _opens_heredoc(rest, len(inner)) is True or _in_substitution(rest, len(inner))


def _newline_in_substitution(text):
    """Whether `text` ends inside a `$(…)` or backticks whose own text ends at a newline bash reads as
    one: no quote open in it and no backslash going on, so a heredoc opened in it begins on the next
    line (#2235 review: `x=$(cat <<EOF \\` and `x=$(cat <<EOF; echo "` begin it later)."""
    tokens = [t for t in sw._lex(text)[0] if t[0] == "word"]
    if not tokens or tokens[-1][3] != len(text):
        return False
    kind, inner, _quoted, spelled = tokens[-1][1].parts[-1]
    if kind != "run" or spelled.startswith("$((") or spelled.endswith(")" if spelled[:1] == "$" else "`"):
        return False
    return _newline_in_substitution(inner) or not (sw.simple(inner).unterminated or _continues(inner))


def _without(line, openers):
    """`line` with each heredoc opener in `openers`, its delimiter included, taken out."""
    out, last = [], 0
    for start, end, *_rest in openers:
        out.append(line[last:start])
        last = end
    return "".join(out) + line[last:]


# A `$'` no backslash escapes, and one whose quote holds a `\'` before any other `'` ends it.
_ANSI_C_QUOTE = re.compile(r"(?<!\\)((?:\\\\)*)\$'")
_ANSI_C_SPLIT = re.compile(r"(?<!\\)(?:\\\\)*\$'(?:[^'\\]|\\[^'])*\\'")


def _as_sh(text):
    """`text` as sh reads it where that parts from bash, else None. Sh (dash) has no `$'…'`: it reads
    the `$` as text and the `'` as a plain quote, as bash reads `\\$'`, so a `\'` in it ends that quote
    under sh and what follows runs (#2554: `echo $'a\'`, a push, `echo '`, `'`)."""
    return _ANSI_C_QUOTE.sub(r"\1\\$'", text) if _ANSI_C_SPLIT.search(text) else None


def _sh_text_pushes(text, judge):
    """Whether sh, running `text`, may run what bash reads as text, where `judge` reads a text as
    bash does (#2554): a `${…}` it ends at another `}` asks as in a script (#2281), and a `$'…'` it
    ends at a `\\'` is judged as sh reads it."""
    as_sh = _as_sh(text)
    return _sh_ends_otherwise(text) or as_sh is not None and judge(as_sh)


def _sh_runs_push(text, judge, sh):
    """Whether a shell running `text` pushes: as bash reads it, and when `sh`, as sh does (#2554)."""
    return judge(text) or sh and _sh_text_pushes(text, judge)


class _ShText(str):
    """The body of a heredoc sh runs, where sh reads it apart from bash (#2554)."""


# The words in front of a command bash runs it with itself, not through another program.
_BASH_OWN = {"command", "exec", "builtin", "time", "do", "then", "else", "elif", "if", "while", "until",
             "{", "!", "("}


def _sh_runs(run, found, sh, handed):
    """Whether sh runs the script `found` that the words `run` run, in a text sh runs when `sh`: one
    named to sh or dash, one `source` reads there, or one run by its path whose `#!` names sh, or
    that has none: the shell that meets it as a command runs that itself, and any program that
    hands it on (`env`, `find -exec`, `xargs`, `handed`) runs /bin/sh."""
    unwrapped = sw.unwrap(list(run))
    lead = list(run)[:len(run) - len(unwrapped)]  # the wrappers: bash's own words, or programs
    handed = handed or list(run)[len(lead):] != unwrapped or any(
        w not in _BASH_OWN and not w.startswith("-") and not sw.ASSIGN_RE.match(w) for w in lead)
    name = (unwrapped[:1] or [""])[0].rsplit("/", 1)[-1]
    if name in _SHELLS or name in ("source", "."):
        return name in _SH or name not in _SHELLS and sh
    try:
        with open(found, "rb") as fh:
            head = fh.readline(4096)
    except OSError:
        return True
    words = [w.rsplit("/", 1)[-1] for w in head[2:].decode(errors="replace").split() if not w.startswith("-")]
    words = words[1:] if words[:1] == ["env"] else words
    if not head.startswith(b"#!"):
        return sh or handed
    return words[:1] in (["sh"], ["dash"])


def _restored(as_sh):
    """The lines of sh's reading `as_sh` that hold a `$'`, with it as written, each joined to the
    lines after it while bash reads on (#2554 review: a `$'…'` over two lines in `bash <<E`). Each
    chunk is read whole, its lines joined again as it is read: 60 lines of 4 KB that each open one
    take seconds, and past the budget the gate asks. Left so (#2556): making it linear means
    rewriting how chunks are joined, and the budget already fails closed."""
    lines = [str(line).replace("\\$'", "$'") for line in _script_lines(as_sh)]
    for k, line in enumerate(lines):
        if "$'" not in line:
            continue
        at = k + 1
        while sw.simple(line).unterminated and at < len(lines):
            if at - k > _MAX_JOINED_LINES:
                raise _PastCap
            line, at = f"{line}\n{lines[at]}", at + 1
        yield line


def _script_pushes(text, bases, seen, depth, reached=None, sh=False, a_file=False):
    """True when a command line (or a script's text) pushes, or runs a script that does; past four
    scripts deep, eight in all or 32 readings of them it raises `_PastCap` (#2228 final review).
    With `reached`, the directories a `cd` in it moves to are added there. With `sh`, sh runs it
    (#2554): it is read as sh reads it too, and so is every text that inherits its shell. With
    `a_file`, it is the text of a script file, the only text `_script_pr_create` applies to, and
    only in a file with no heredoc, since `_script_lines` hands on the body a shell reads as lines."""
    if depth > _MAX_SCRIPT_DEPTH:
        raise _PastCap
    # A text read already from the same directories, as deep and by the same shell, found no push:
    # it is not read again (#2556). Each nested `sh <<E` body was read again from every reading
    # around it, twice per level. `seen` holds it beside the scripts, in a key of five.
    a_file = a_file and not _HEREDOC.search(str(text).replace("\\\n", ""))
    clean = (str(text), tuple(bases), depth, sh, a_file) if reached is None else None
    if clean in seen:
        return False
    if _startup_named_under_allexport(text, in_script=depth > 0) or _startup_formed_indirectly(
            text, in_script=depth > 0):
        return True
    # One rule for all that sh runs: a script, a `-c` string, its stdin, a heredoc (#2554). Read so,
    # the text as written is bash's reading, and its parts are not read as sh again.
    as_sh = _as_sh(text) if sh else None
    if as_sh is not None and _script_pushes(as_sh, bases, seen, max(depth, 1), reached, sh, a_file):
        return True
    # What sh hands to bash in it (`bash <<E`, `bash -c '…'`) bash reads with its `$'` as written.
    if as_sh is not None and any(_script_pushes(chunk, bases, seen, max(depth, 1), reached)
                                 for chunk in _restored(as_sh)):
        return True
    sh = sh and as_sh is None
    before, near = bases, []  # where the line before ran, and where a `cd` in its `$(…)` moved
    for line in _script_lines(text):
        if isinstance(line, _ShText):
            if _script_pushes(line, bases, seen, depth, reached, True):
                return True
            continue
        if isinstance(line, _Subshell):
            # The body runs where its command does: before a `cd` after its opener (`cat <<E; cd sub`),
            # after one before it, or in the `$(…)` that holds it (`x=$(cd sub; cat <<E`). Each reading
            # reads the scripts it reaches from its own directories (#2281 reviews), and all count
            # toward one bound: a script read from a directory once is not read from it again (#2556).
            readings = dict.fromkeys(map(tuple, (before, *near, bases)))
            if any(_script_pushes(str(line), list(dirs), seen, depth, sh=sh) for dirs in readings):
                return True
            continue
        before, near = bases, []
        if _sh_ends_otherwise(line):
            return True  # text sh may run: a script, or one `sh -c` or `| sh` is handed
        # The files a `cat` in front of a pipe hands on; the text an echo prints, and its words.
        fed, said, items = [], [], []
        for op, segment in sw.split(line):
            cmd = sw.simple(segment)
            tokens = [w.text for w in cmd.words]
            # A script run inside a `$(…)` or backticks runs all the same (#2176).
            if any(_script_pushes(inner, bases, seen, depth, near if reached is None else reached, sh)
                   for inner in sw.substitutions(segment)):
                return True
            if not tokens:
                fed = []
                continue
            # In a script, a quote that never closes is no evidence that the segment holds no push:
            # `_is_git_push` asks on one that names git and push (#1943 review).
            _IN_SCRIPT[0] = depth > 0
            try:
                if depth > 0 and not (a_file and _script_pr_create(cmd, line)) and (
                        _is_git_push(segment) or _gh_pushes(tokens)):
                    return True
            finally:
                _IN_SCRIPT[0] = False
            if cmd.unterminated:  # beyond that, a line it cannot finish runs no script it can name
                fed = []
                continue
            if tokens[0] == "cd" and len(tokens) > 1:
                target = _resolve_dir(tokens[1], bases)
                bases = [target, *bases] if target else bases
                near.append(bases)  # a heredoc opened between two `cd`s runs between them (#2554)
                if reached is not None:
                    reached.append(bases)
                continue
            # A shell given no script runs its stdin (#1943): the file after a `<`, or what a `cat`
            # before the pipe prints.
            stdin = [t.text for op_, t in cmd.redirections if t is not None and op_ in ("<", "0<")]
            stdin += fed if op == "|" else []
            runs = sw.unwrap(tokens)
            if runs[:1] != ["tee"] or op != "|":  # a `tee` hands on what it reads (#2176)
                fed = [a for a in runs[1:] if not a.startswith("-")] if runs[:1] == ["cat"] else []
            # A string handed to `bash -c` or `eval` is a command line of its own, run here (#2176).
            name = runs[0].rsplit("/", 1)[-1] if runs else ""
            by_sh = name in _SH or name not in _SHELLS and sh  # `eval`, `source`, a trap: where they are
            handed = _handed(runs)
            if handed is not None and _script_pushes(handed, bases, seen, depth, sh=by_sh):
                return True
            # A shell reading stdin runs a here-string, and what an echo or a printf in front of the
            # pipe prints, as lines of their own (#2554: `"${x:-'}"` there went unread).
            texts = [t.text for op_, t in cmd.redirections if t is not None and op_ in ("<<<", "0<<<")]
            texts += said if op == "|" else []
            if texts and _runs_stdin(runs) and any(_script_pushes(x, bases, seen, depth, sh=by_sh)
                                                   for x in texts):
                return True
            # What `find -exec` and `xargs` run with the files they hand on (#2228).
            runs_on = _handed_scripts(runs, items if op == "|" else [], bases)
            said = said if op == "|" and (runs[:1] == ["tee"] or runs in (["cat"], ["cat", "-"])) else _printed(runs)
            items = list(dict.fromkeys(w for text in said for w in text.split()))
            scripts = [(s, run) for run in [tokens, *runs_on] for s in _scripts_run(run, stdin if run is tokens else [])]
            for script, run in scripts:
                if _FIND_PAST_CAP in script:
                    raise _PastCap  # find hands on more than it walks or reads
                if _FIND_UNREAD in script:
                    if depth == 0:
                        return True  # a find it could not walk to the end, on the command line
                    continue
                found = _resolve(script, bases)
                if found is None or (isinstance(script, _ByPath) and not _shell_script(found)):
                    continue
                # Read once from each directory it runs in: run again after a `cd`, it may reach other
                # scripts (#2554).
                inner = [found.parent, found.parent.parent, found.parent.parent.parent, *bases]
                inner = list(dict.fromkeys(inner))  # the same, read from itself, adds none
                by = _sh_runs(run, found, sh, run is not tokens)  # and as sh reads it, or bash
                if (found, tuple(bases), by) in seen:
                    continue
                # The bound counts scripts, not the directories one is read from, and those readings
                # apart (#2556: a preflight run from four directories in one line asked).
                readings = [key for key in seen if len(key) == 3]
                if len({key[0] for key in readings} | {found}) > _MAX_SCRIPTS:
                    raise _PastCap
                if len(readings) >= _MAX_SCRIPT_RUNS:
                    raise _PastCap
                seen.add((found, tuple(bases), by))
                try:
                    with open(found, encoding="utf-8", errors="replace", newline="") as fh:
                        # A carriage return kept: bash reads it as part of a line. A NUL dropped: bash
                        # and dash read past it, so it would hide a word from this reader alone.
                        body = fh.read().replace("\0", "")
                except OSError:
                    continue
                if _script_pushes(body, inner, seen, depth + 1, sh=by, a_file=True):
                    return True
    if clean is not None:
        seen.add(clean)
    return False


def _sh_ends_otherwise(line):
    """Whether a `${…}` in double quotes holds a `'` with a `}` after it, which bash and sh end apart:
    bash pairs the quote and ends the `${…}` past it, as this reader does, while sh (dash, and bash in
    POSIX mode) takes the `'` as text and ends it at that `}`, so the line may run on as commands there
    (#2281: `echo "${x:-'}"`, a push, `echo "${y:-'}"` pushed under sh, unasked). Only where sh reads
    more than text past that `}`: a `"`, `$`, backtick or backslash; `"${x:-'{}'}"` is one string in both."""
    for kind, word, _start, _end in sw._lex(line)[0]:
        if kind == "word" and any(part == "var" and quoted and spelled.startswith("${")
                                  and re.search(r"[\"$`\\]", body.partition("'")[2].partition("}")[2])
                                  for part, body, quoted, spelled in word.parts):
            return True
    return False


def _handed_scripts(runs, items, bases):
    """The commands `find -exec` and `xargs` run, with the files they hand on where this can know
    them: under find's roots, the files a literal `-name` meets; for xargs, the words an `echo` or a
    `printf` before the pipe prints (`items`). Any other hands on nothing this reads (#2228)."""
    from guard_protected_paths_bash import _HANDED_ON, _find_parts, _handed_on

    name = runs[0].rsplit("/", 1)[-1] if runs else ""
    if name == "xargs":
        return [[item if w is _HANDED_ON else w for w in run] for run in _handed_on(runs) for item in items]
    if name != "find":
        return []
    roots, execs, _deletes, _prints = _find_parts(runs)
    names = [runs[k + 1] for k in range(1, len(runs) - 1) if runs[k] == "-name"]
    if len(names) != 1 or re.search(r"[*?\[\\]", names[0]):
        return []
    found = _files_named(roots, names[0], bases[0])
    return [[w.replace("{}", path) for w in run] for run in execs for path in found]


# How many directories a `find` the push gate follows may walk before it stops reading; from a root it
# cannot read, find may hand on a file this has not seen, which it names so (#2228 review), and past
# the directories or the scripts it reads, it names that so: a cap, which asks wherever it stands.
_MAX_FIND_DIRS = 4096
_FIND_UNREAD = "\0a file find hands on.sh"
_FIND_PAST_CAP = "\0more files than find is followed for.sh"


def _files_named(roots, name, base):
    """The files called `name` under `roots` (relative to `base`), as find would hand them on: at most
    as many as the scripts it reads, from at most `_MAX_FIND_DIRS` directories; `_FIND_PAST_CAP` past
    either, and `_FIND_UNREAD` when the walk could not finish."""
    from guard_protected_paths_bash import _PRUNE

    out, walked, unread = [], 0, []

    def failed(_error):
        unread[:] = [_FIND_UNREAD]

    for root in roots:
        if re.search(r"[$`*?\[]", root):
            unread[:] = [_FIND_UNREAD]
            continue
        top = os.path.join(str(base), os.path.expanduser(root))
        for dirpath, dirnames, filenames in os.walk(top, onerror=failed):
            walked += 1
            dirnames[:] = [d for d in dirnames if d not in _PRUNE]
            if name in filenames:
                out.append(os.path.normpath(os.path.join(root, os.path.relpath(dirpath, top), name)))
            if len(out) > _MAX_SCRIPTS:
                return out[:_MAX_SCRIPTS] + [_FIND_PAST_CAP]
            if walked >= _MAX_FIND_DIRS:
                return out + [_FIND_PAST_CAP]
    return out + unread


def _resolve_dir(path, bases):
    """The directory a literal `cd` names; None for a variable or a path that does not exist."""
    if "$" in path or "`" in path or path == "-":
        return None
    candidates = [Path(path)] if path.startswith("/") else [b / path for b in bases]
    for candidate in candidates:
        if candidate.is_dir():
            return candidate.resolve()
    return None


def main():
    signal.signal(signal.SIGALRM, _out_of_time)
    signal.setitimer(signal.ITIMER_REAL, max(BUDGET_S - (time.monotonic() - _STARTED), 0.01))
    try:
        _decide()
    except _OutOfTime:
        _emit_ask(_TIME_REASON)


def _decide():
    command = None
    cwd = None
    try:
        data = json.load(sys.stdin)
        tool_input = data.get("tool_input")
        if isinstance(tool_input, dict):
            command = tool_input.get("command")
        cwd = data.get("cwd")
    except Exception:
        _emit_ask(_FAIL_REASON)  # unreadable input → fail closed

    if not isinstance(command, str):
        _emit_ask(_FAIL_REASON)  # missing/odd command → fail closed

    if isinstance(cwd, str) and cwd:
        _CWD[0] = Path(cwd)
    if sw is None:
        _emit_ask(_ERROR_REASON)  # the shared reader would not load: no reading, no answer
    _ANSWERED.clear()  # an earlier call in this process left nothing it answered (#2556 review)
    _HELD[0] = 0
    try:
        # Only the command line itself, with no `cd` in it, may hold a push that passes (16 October 2026).
        _PLAIN_OK[0] = _standalone(command)
        try:
            pushes = _is_git_push(command)
        finally:
            _PLAIN_OK[0] = False
        if pushes or _make_target_pushes(command):
            _emit_ask(_ASK_REASON)
        bases = [_CWD[0], _REPO]
        _LEXED.clear()
        _LEXED_SIZE[0] = 0
        # A script walk that cannot finish (a RecursionError) is an error like any other and asks;
        # only a script that cannot be READ draws no question (#1512), and one past a bound asks.
        if _script_pushes(command, bases, set(), 0):
            _emit_ask(_ASK_REASON)
    except sw.PastCap:  # the gate's own bounds and the shared reader's
        _emit_ask(_CAP_REASON)
    except Exception:
        _emit_ask(_ERROR_REASON)  # an error in the analysis is no answer: fail closed (#1931)

    signal.setitimer(signal.ITIMER_REAL, 0)
    sys.exit(0)  # not a push → no decision, stay out of the way


if __name__ == "__main__":
    main()
