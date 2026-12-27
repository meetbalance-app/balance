#!/usr/bin/env python3
"""PreToolUse Bash companion to guard_protected_paths — closes the shell bypass (#172).

The Edit/Write guard is path-based; a `sed -i`, `tee`, redirect or `git apply` aimed at a
STOP-list file would otherwise sail through from Bash. This hook denies a Bash command when a
write reaches a STOP path.

Design (rewritten 2026-07-25 after a review found 17 real writes allowed and 10 read-only
commands denied):

* **Per-segment, not per-command.** The command is split on `;`, `&&`, `||` and `|`, and each
  segment is judged on its own. Previously any write verb anywhere plus any STOP token anywhere
  denied the whole command, so `rm -rf /tmp/x && grep -n def backend/app/services/fx.py` was
  blocked — the false positives that teach people to route around a guard.
* **`cd` is tracked.** A leading `cd <dir>` in an earlier segment (or `cd x && …` in the same
  one) shifts the directory that later relative paths resolve against, so the repo's own
  canonical `cd backend && …` idiom is no longer a blind spot.
* **Write targets are resolved per tool.** Each known writer declares WHICH of its arguments it
  writes (all positionals for `sed -i`, the `-o`/`-O` value for curl/wget, `of=` for dd, the last
  argument for `cp`/`mv`/`install`/`ln`, everything after `--`/a revision for `git checkout`/
  `git restore`, …). A STOP path merely *mentioned* in a read position does not trip the guard.
* **Redirect targets** (`>`, `>>`, `>|`, `2>`) are checked separately.

* **A relative path is judged against every base it could have.** Added 2026-08-17 — see
  `_norm_candidates`. The Bash tool's working directory SURVIVES between invocations, and this
  hook only ever sees one command's text, so `cd frontend` in an earlier call is invisible here.
  Every later relative token resolved against the repo root, matched nothing, and was allowed.

Since #1370 it also sees a command run THROUGH another (`sudo`, `env`, `timeout`, `uv run`, …),
git's own options in front of the subcommand, a flag cluster like `-Ei` or `-0pi`, a copy INTO a
directory and the source a move takes away, formatters that write in place, a variable the same
command assigns (or lists in `for … in`), and files it does not list at all — `find -exec`,
`… | xargs`, `$(…)` — by judging the scope they are drawn from.

Since #1784 a path is judged by the checkout it lies in, as the discard rule below judges the tree a
command reaches: a file in another Balance checkout (a work clone) is that clone's, a link into this
checkout is judged where it lands, and a `cd` out of the repo moves to that directory rather than to
a subdirectory of the same name here.

The second round of #1370 made it judge what a command REACHES rather than what it names: a
directory above a STOP path (`rm -rf`, `cp -r`, `mv`, `tar -C`, `unzip -d`), a migration alembic
writes, a command handed over as a string (`eval`, `bash -c`) or run inside `$(…)`, after a lone `&`
or in a subshell, `$CLAUDE_PROJECT_DIR` (this checkout), a glob in a directory name, and a working
directory it cannot resolve, which it treats as unknown — a relative path after it is judged as if it
lay in this checkout. A heredoc is read by what its command does with it: commands for a shell, a
script for an interpreter, and data — no commands at all — for anything else.

Deliberately out of scope, and documented in CLAUDE.md rather than half-guarded: content-level
bypasses (`git apply` of a patch whose hunks target a STOP path — the path is not in argv), and
writes through a shell variable whose value this hook cannot know (one set by an EARLIER command). This is defense in
depth for the shell, not a sandbox — and not, as this line used to say, a second layer behind an
Edit/Write guard that holds: that guard's denial was measured not arriving in any process (CLAUDE.md,
#973). What stands behind both is `notice_protected_changed.py`, which asks git what changed after
every tool, and the commit guard, which refuses an index holding a STOP path.

THE GENERAL SHAPE, worth carrying past this file: **a guard that matches on a NORMALISED form of
its input is blind to every input that does not arrive in that form.** Both holes this hook has
had are the same defect wearing different clothes — an unresolvable `$f`, and a path spelled
relative to a directory the hook cannot observe. The normalisation is where the assumption lives,
and the caller is the one who chooses the spelling. So: wherever a check matches on something the
caller writes, ask what it does with a spelling it did not anticipate, and make the unknown case
refuse rather than pass. Silence from a matcher is not evidence of safety; it is evidence of a
miss OR of a match, and the two look identical from outside.

Fails OPEN on input it cannot read: a payload with no command in it is no command to refuse. An
error while judging a command refuses it (#1931): an error is no answer about what it writes.
"""
import ast
import bisect
import fnmatch
import functools
import hashlib
import json
import os
import re
import shlex
import signal
import stat
import subprocess
import sys
import time
from collections.abc import Iterable

# The oldest Python this guard is held to (its test runs it there). Below it, or when the module itself
# will not load (an import, a pattern an older `re` cannot compile), the guard refuses: an uncaught
# error exits 1, and a hook that exits 1 lets the command run.
MIN_PYTHON = (3, 10)


def _refuse_unloaded(kind: type, value: BaseException, _tb: object) -> None:
    """A guard that cannot judge refuses: a deny, and exit 2, which blocks the command on its own."""
    reason = f"The Bash guard could not run ({kind.__name__}: {value}); the command is refused until it loads."
    try:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                 "permissionDecisionReason": reason}}), flush=True)
        print(reason, file=sys.stderr, flush=True)
    finally:
        os._exit(2)


if __name__ == "__main__":
    sys.excepthook = _refuse_unloaded
    if sys.version_info < MIN_PYTHON:
        _refuse_unloaded(RuntimeError, RuntimeError(
            f"Python {sys.version_info[0]}.{sys.version_info[1]} is older than {MIN_PYTHON[0]}.{MIN_PYTHON[1]}"), None)

from guard_protected_paths import _RULES, REPO_ROOT, _other_checkout

# The reading of a command the guards share (#1943). One that will not load leaves `sw` unset: every
# judge then fails, and a judge that fails refuses (main). Exiting 1 here would let the command run.
try:
    import _shell_words as sw
except Exception:
    sw = None

_ROOT = REPO_ROOT.as_posix().rstrip("/")

# Writers whose write target is every positional argument (the file is edited in place).
_INPLACE_EDITORS = {"sed", "perl", "ruby", "gawk", "awk", "ed", "ex", "shred", "truncate", "sponge"}
# Flags that make the above actually write in place (any form: -i, -i.bak, --in-place, -pi, …).
#
# A CLUSTER OF ANY CASE, DIGITS INCLUDED (#1370). The class was `[a-z]`, so `sed -Ei` (an upper-case
# E before the i) and `perl -0pi` (a digit) were read as read-only and their files were never
# judged. What stays out is a cluster whose first letter takes an attached ARGUMENT that may itself
# hold an `i` — perl's `-Ilib`, `-Mstrict`, `-mData::Dumper`, awk's `-F`, `-C`, `-D`, `-V`, `-x`,
# `-d:Trace` — because there the `i` is part of a value, not a flag.
_INPLACE_FLAG_RE = re.compile(
    r"^-(?![IMmFCDVxd])[A-Za-z0-9]*i[A-Za-z0-9]*(?:[=.].*)?$|^--in-?place(?:=.*)?$"
)

# A redirection, as `shlex.split` leaves it in argv. These are NOT arguments to the command, and
# leaving them in is how a protected destination walked straight past this hook: `cp src dest 2>&1`
# put `2>&1` last, and the rules that judge "the last positional" (cp/mv/install/rsync/ln) judged
# that instead of `dest`. Measured on a real write to a STOP path that should have been refused.
# Self-contained forms (`2>&1`, `>&2`, `>out.txt`) drop alone; a bare operator takes its target
# with it, and both targets are judged anyway by the redirect pass in `_judge`.
_REDIR_ALONE_RE = re.compile(r"^(?:\d*(?:>>|>|<)\S+|\d*>&\d*|&>>?\S*)$")
_REDIR_OPERATOR_RE = re.compile(r"^(?:\d*(?:>>|>|<)|&>>?)$")


def _drop_redirects(rest: list[str]) -> list[str]:
    """argv minus its redirections, so a trailing `2>&1` cannot pass for a destination."""
    out: list[str] = []
    skip_next = False
    for token in rest:
        if skip_next:
            skip_next = False
            continue
        if _REDIR_OPERATOR_RE.match(token):
            skip_next = True
            continue
        if _REDIR_ALONE_RE.match(token):
            continue
        out.append(token)
    return out


# ── A command run THROUGH another (#1370) ───────────────────────────────────────────────────────
#
# `sudo -u balance sed -i …`, `env LC_ALL=C cp …` and a bare `LC_ALL=C sed -i …` hid the writer behind
# the command that runs it. The wrappers, with the options each takes, are read by the reader the
# guards share (`_shell_words.unwrap`, #1943), and the command behind them is judged as if typed alone.
def _unwrap(argv: list[str]) -> list[str]:
    runs = sw.unwrap(argv)
    # `busybox rm …`, `toybox ln -s …`: a multicall binary runs the tool its first word names (#2555, #2560),
    # itself too (`busybox busybox rm …`)
    while runs and os.path.basename(str(runs[0])) in ("busybox", "toybox"):
        runs = sw.unwrap(runs[1:])
    return runs


# git's own options, which come BEFORE the subcommand and hid it: `git -C backend checkout -- x`
# read `backend` as the subcommand, and `git -c core.x=y reset --hard` read `core.x=y`.
_GIT_VALUE_OPTS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path",
                   "--super-prefix", "--config-env"}


def _git_split(rest: list[str]) -> tuple[list[str], str | None]:
    """(git's arguments from the subcommand on, the `-C` directory or None)."""
    cdir: str | None = None
    i = 0
    while i < len(rest):
        a = rest[i]
        if a in _GIT_VALUE_OPTS and i + 1 < len(rest):
            if a == "-C":
                joined = rest[i + 1] if cdir is None else os.path.join(cdir, rest[i + 1])
                # A directory it cannot read stays one, joined to another or not (#2560 review).
                cdir = sw.Unread(joined) if isinstance(cdir, sw.Unread) or isinstance(rest[i + 1], sw.Unread) else joined
            i += 2
            continue
        if a.startswith("--") and "=" in a and a.split("=", 1)[0] in _GIT_VALUE_OPTS:
            i += 1
            continue
        if a.startswith("-"):
            i += 1
            continue
        break
    return rest[i:], cdir


# ── A write whose files the command does not list (#1370) ────────────────────────────────────────
#
# `find <roots> -exec sed -i … {} ;`, `grep -rl … <dir> | xargs sed -i …` and
# `sed -i … $(grep -rl … <dir>)` write to files the shell or the tool picks, so no argument names
# them. What the command does name is the SCOPE — the directories the list is drawn from — and a
# scope that holds a protected file is refused: the guard cannot tell which files will be picked,
# so it judges every file that could be.
_PRUNE = {".git", "node_modules", ".venv", "venv", "__pycache__", ".next", ".next-preflight",
          ".next-shots", ".pytest_cache", ".mypy_cache", ".ruff_cache", "dist", "coverage",
          ".auth", "test-results", "playwright-report", ".uv-cache", ".uv-python", ".cache"}


def _scope_hit(token: str, cwd: str, known: bool = False) -> tuple[str, str] | None:
    """(path, rule) for a protected file at or under this token, or None."""
    # A DIRECTORY ABOVE THE CHECKOUT holds every STOP path in it (#1370): `rm -rf ..` from the root.
    stripped = token.strip("'\"`,()")
    if stripped and not stripped.startswith("-") and not _UNRESOLVED_RE.search(stripped):
        absolute = os.path.normpath(stripped if stripped.startswith("/") else os.path.join(cwd, stripped))
        if _ROOT.startswith(absolute.rstrip("/") + "/"):
            return _scope_hit(_ROOT, _ROOT, True)
    for candidate in _norm_candidates(token, cwd, known):
        label = _stop_label(candidate)
        if label:
            return (candidate, label)
        # No STOP path lives under a cache or a dependency tree, and walking one costs seconds.
        if any(part in _PRUNE for part in candidate.split("/")):
            continue
        base = os.path.join(_ROOT, candidate) if not candidate.startswith("/") else candidate
        if not candidate or not os.path.isdir(base):
            if candidate == "" and os.path.isdir(_ROOT):
                base = _ROOT
            else:
                continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if d not in _PRUNE]
            for f in filenames:
                full = os.path.join(dirpath, f)
                rel = full[len(_ROOT) + 1:] if full.startswith(_ROOT + "/") else full.lstrip("/")
                label = _stop_label(rel)
                if label:
                    return (rel, label)
    return None


def _norm(token: str, cwd: str) -> str | None:
    """Repo-relative POSIX path for a token, or None when it is not a path we can judge."""
    token = token.strip("'\"`,()")
    if not token or token.startswith("-"):
        return None
    path = token if token.startswith("/") else f"{cwd}/{token}"
    path = os.path.normpath(path)
    if path.startswith(_ROOT + "/"):
        return path[len(_ROOT) + 1:]
    if path == _ROOT:
        return ""
    # Outside the repo by its spelling (#1784): a link may still land in it, and then the file it
    # lands on is judged; a path in another Balance checkout is that clone's, not this guard's.
    try:
        real = os.path.realpath(path)
    except (OSError, ValueError):
        real = path
    if real.startswith(_ROOT + "/"):
        return real[len(_ROOT) + 1:]
    if real == _ROOT:
        return ""
    if _other_checkout(real):
        return None
    # Outside the repo (e.g. /tmp, /etc/sudoers.d/...) — still judged, rules anchor themselves.
    return path.lstrip("/")


# The repo's own top-level directories, read once. Used as the set of plausible bases a relative
# token could have been written against — see `_norm_candidates`.
try:
    _SUBROOTS = sorted(
        e for e in os.listdir(_ROOT)
        if not e.startswith(".") and os.path.isdir(os.path.join(_ROOT, e))
    )
except OSError:
    _SUBROOTS = []


def _norm_candidates(token: str, cwd: str, known: bool = False) -> list[str]:
    """Every repo-relative path this token could denote.

    THE SHELL'S WORKING DIRECTORY SURVIVES BETWEEN COMMANDS AND THIS HOOK CANNOT SEE IT. Each
    invocation arrives as a bare command string, so `cwd` here is the repo root plus whatever `cd`
    appears in THIS command — while the real shell may have been left in `frontend/` by an earlier
    one. A relative token then resolves against the wrong base, matches no rule, and is allowed.

    Measured, 2026-08-17: six protected frontend files were rewritten through
    `python3 - <<'PY'` heredocs holding `src/components/reports/report-tab-overview.tsx` (a tab
    of the Reports page, deleted when Insights replaced it on 25 September 2026). The
    hook was demonstrably awake — it refused a read-only probe naming the same file as
    `frontend/src/...` minutes later — and it was looking at `<repo>/src/components/...`, which
    does not exist. Green for six files, for a reason that had nothing to do with them.

    The fix is the one this file already applies to an unresolvable `$f` (see `_expansions`): when
    the guard cannot know the answer, it judges every answer it COULD be. A relative token whose
    repo-root resolution does not exist on disk is tested against each top-level directory as
    well, and one protected match is enough to refuse.

    Anchored on "does not exist" so it cannot widen the common case: when `<repo>/<token>` is a
    real file the token unambiguously means that file and nothing else is considered. What remains
    is over-refusal of a relative write to a non-existent path that happens to spell a protected
    file under some other subroot — the direction a guard is supposed to err in.

    THE BASES REACH EVERY DIRECTORY ABOVE A STOP FILE (#1370), and the checkout's root itself: from
    `backend/app`, `sed -i services/fx.py` is the money file, and after a `cd ..` from `backend`,
    `backend/app/…` is too. None of those was a base. `known` is True when this command's own `cd`
    put the shell in a directory this hook can name (`cd /tmp`): then the path is that directory's,
    and nothing is guessed.
    """
    primary = _norm(token, cwd)
    out = [primary] if primary is not None else []
    stripped = token.strip("'\"`,()")
    if known or not stripped or stripped.startswith(("-", "/")):
        return out
    # Placed in another Balance checkout by this command's own `cd` (#1784): the clone's file. The
    # bases below are guesses at a cwd in THIS checkout, and this token is not in it.
    if primary is None:
        return out
    if os.path.exists(os.path.join(_ROOT, primary)):
        return out
    for base in _guess_bases():
        candidate = _norm(f"{base}/{stripped}" if base else stripped, _ROOT)
        if candidate is not None and candidate not in out:
            out.append(candidate)
    return out


@functools.lru_cache(maxsize=1)
def _tracked() -> frozenset[str]:
    """The files git tracks in this checkout, repo-relative; empty when git cannot be asked."""
    try:
        listed = subprocess.run(  # noqa: S603 — a fixed argv, nothing from the command under judgement
            ["git", "ls-files", "-z"],  # noqa: S607 — the session's own git, as in `_porcelain`
            cwd=_ROOT, capture_output=True, text=True, timeout=5, check=False,
        ).stdout
    except Exception:
        return frozenset()
    return frozenset(p for p in listed.split("\0") if p)


@functools.lru_cache(maxsize=1)
def _guess_bases() -> tuple[str, ...]:
    """The directories a working directory this hook cannot see is guessed to be (#1370).

    The root (""), each top-level directory, and every directory above a tracked STOP file. A
    directory whose EVERY file is protected (`deploy/systemd`, `backend/alembic/versions`) is left
    out: guessed as the cwd, it would turn every relative path into a hit.
    """
    bases = {"", *_SUBROOTS}
    for path in _tracked():
        if _stop_label(path):
            parent = os.path.dirname(path)
            while parent:
                bases.add(parent)
                parent = os.path.dirname(parent)
    return tuple(sorted(b for b in bases if not (b and _stop_label(f"{b}/\x00"))))


# A path the shell will expand before it reaches disk: `$f`, `*`, `?`, a brace list, a backtick.
_UNRESOLVED_RE = re.compile(r"[$`*?\[\]{}]")


def _expansions(token: str, cwd: str) -> list[str]:
    """What this write target COULD be, when the guard cannot read it literally.

    A GUARD THAT CANNOT SEE A THING CANNOT FAIL ON IT. `for f in a b c; do cp src dir/$f.tsx`
    reaches the hook as the literal token `dir/$f.tsx`, which matches no rule and was therefore
    allowed — seven protected files were overwritten that way, by me, on 13 August. The variable
    is not resolvable here, so the honest answer is not "it is fine", it is "it could be any of
    these": every entry in the directory the target names is judged, and one protected entry is
    enough to refuse. That over-refuses a variable write to an unrelated file in a guarded
    directory, which is the direction a guard is supposed to err in.
    """
    if not _UNRESOLVED_RE.search(token):
        return [token]
    head = os.path.dirname(_UNRESOLVED_RE.split(token, 1)[0])
    # A DIRECTORY IS WHAT MAKES THIS JUDGEABLE. `$OUT/verify` begins with the variable, so there
    # is no directory to enumerate and expanding it would list the working directory instead —
    # which refuses scratch paths that name nothing in the repo at all. Without an anchor the
    # honest answer is that the guard cannot tell, and it says so by leaving the token alone.
    if not head or _UNRESOLVED_RE.search(head):
        return [token]
    # EACH PART IS EXPANDED, AND THE PARTS AFTER IT KEPT (#1370). Only the entries of `head` were
    # listed, so `backend/app/serv*/fx.py` was judged as `backend/app/services` — a directory no
    # rule names — and the file the glob reaches never was. A part the shell expands is matched as a
    # pattern against the entries of the directory before it; a variable in it may be anything.
    found = [head]
    for part in token[len(head):].strip("/").split("/"):
        if not _UNRESOLVED_RE.search(part):
            found = [os.path.join(f, part) for f in found]
            continue
        pattern = _SHELL_WORD_RE.sub("*", part)
        reached: list[str] = []
        for f in found:
            try:
                entries = sorted(os.listdir(f if f.startswith("/") else os.path.join(cwd, f)))
            except OSError:
                continue
            reached.extend(os.path.join(f, e) for e in entries if fnmatch.fnmatchcase(e, pattern))
        found = reached[:256]
    return found or [token]


# What the shell replaces in a word before a command sees it: a variable, a substitution, a brace list.
_SHELL_WORD_RE = re.compile(r"\$\{[^}]*\}|\$\([^)]*\)|\$[A-Za-z_][A-Za-z0-9_]*|\$.|`[^`]*`|\{[^}]*\}")


def _stop_label(path: str | None) -> str | None:
    if not path:
        return None
    for label, rx in _RULES:
        if rx.search(path):
            return label
    return None


# GNU sort's options (coreutils 9): the short ones that take a value, and the long ones with and
# without one (`--check` takes one only after `=`). `-o`/`--output` names the file it writes.
_SORT_SHORT_VALUE = set("kotST")
_SORT_LONG_VALUE = ("key", "output", "buffer-size", "field-separator", "temporary-directory", "parallel",
                    "batch-size", "compress-program", "files0-from", "random-source", "sort")
_SORT_LONG_FLAG = ("ignore-leading-blanks", "dictionary-order", "ignore-case", "general-numeric-sort",
                   "ignore-nonprinting", "month-sort", "human-numeric-sort", "numeric-sort", "random-sort",
                   "reverse", "version-sort", "check", "merge", "stable", "unique", "zero-terminated",
                   "debug", "help", "version")


def _write_targets(argv: list[str]) -> list[str]:
    """The arguments this command WRITES to, given its argv. Empty when it writes nothing."""
    argv = _unwrap(argv)
    if not argv:
        return []
    cmd = os.path.basename(argv[0])
    rest = _drop_redirects(argv[1:])
    positionals = [a for a in rest if not a.startswith("-")]

    if cmd in _INPLACE_EDITORS:
        if cmd == "truncate" or cmd == "shred" or cmd == "sponge":
            return positionals
        if any(_INPLACE_FLAG_RE.match(a) for a in rest if a.startswith("-")):
            # sed/perl/awk take the script as the first positional when not given via -e/-f.
            has_script_flag = any(a.startswith(("-e", "-f", "--expression", "--file")) for a in rest)
            return positionals if has_script_flag else positionals[1:]
        # PERL AND RUBY RUN CODE, TOO (#1370): `ruby -e "File.write('<path>', …)"` edits nothing in
        # place, and was read as writing nothing. The program given inline is scanned as an
        # interpreter's is; the files after it stay input (`perl -ne 'print' <file>` reads it).
        if cmd in {"perl", "ruby"}:
            return [p for i, a in enumerate(rest[:-1]) if _INLINE_PROGRAM_RE.match(a)
                    for p in _EMBEDDED_PATH_RE.findall(rest[i + 1])]
        return []
    if cmd in {"tee"}:
        return positionals
    if cmd in {"rm", "shred", "unlink"}:
        return positionals
    if cmd in {"cp", "mv", "install", "rsync"}:
        # INTO A DIRECTORY (#1370). `cp /tmp/fx.py backend/app/services/` writes
        # `backend/app/services/fx.py`, and the guard judged the directory, which no rule names.
        # Each source's name under the destination is judged too (harmless when the destination
        # is a file: that path matches nothing), and `-t DIR` names the destination up front.
        sources, dest = _copy_parts(rest, cmd)
        joined = [os.path.join(d, os.path.basename(src.rstrip("/"))) for d in dest for src in sources]
        # A MOVE TAKES ITS SOURCE AWAY: `mv backend/app/services/fx.py /tmp/` removes the file as
        # surely as `rm`. A copy only reads its source, and snapshotting a protected file out
        # (`cp … /tmp/before.py`) stays allowed.
        moved = sources if cmd == "mv" or cmd == "rsync" and any(
            a.startswith("--remove-s") for a in rest) else []  # rsync's `--remove-source-files` (#2560)
        return dest + joined + _backups(dest + joined, rest, cmd) + moved
    if cmd == "ln":
        # Its destination is read as cp's (#2560, item 3): `ln -sft DIR SRC`, `ln -s SRC DIR/`.
        # Its source too: a link to a file is a name that writes it, and a relative one points from
        # the link's folder (#2560 review).
        sources, dest = _copy_parts(rest, cmd)
        joined = [os.path.join(d, os.path.basename(src.rstrip("/"))) for d in dest for src in sources]
        return list(dict.fromkeys(dest + sources + joined + _backups(dest + joined, rest, cmd) + [
            p for d in dest for src in sources
            for p in (os.path.join(d, src), os.path.join(os.path.dirname(d), src))]))
    # A NEW MIGRATION (#1370). `alembic revision`, `merge` and `edit` write a file into the versions
    # directory beside the `alembic.ini` they read — the working directory's, or the one `-c` names —
    # and no argument names that file.
    if cmd == "alembic":
        base, words, i = ".", [], 0
        while i < len(rest):
            a = rest[i]
            if a in {"-c", "--config", "-n", "--name", "-x"} and i + 1 < len(rest):
                if a in {"-c", "--config"}:
                    base = os.path.dirname(rest[i + 1]) or "."
                i += 2
                continue
            if a.startswith("--config="):
                base = os.path.dirname(a.split("=", 1)[1]) or "."
            elif not a.startswith("-"):
                words.append(a)
            i += 1
        if words[:1] and words[0] in {"revision", "merge", "edit"}:
            return [os.path.join(base, "alembic", "versions", "new-revision.py")]
        return []
    # `uniq IN OUT` writes its second operand, and `sort -o OUT` the file its option names (#2593).
    if cmd in {"uniq", "sort"}:
        out, words, i, ended = [], [], 0, False
        while i < len(rest):
            a = rest[i]
            if ended or a == "-" or not a.startswith("-"):
                words.append(a)
            elif a == "--":
                ended = True
            elif cmd == "uniq" and a in {"-f", "-s", "-w", "--skip-fields", "--skip-chars", "--check-chars"}:
                i += 1  # the option's number, not an operand
            elif cmd == "sort" and a.startswith("--"):
                # GNU takes a long option by an unambiguous prefix; one that takes a value takes the
                # next word when it has no `=`. A name it does not know, or one that may be two, may
                # be `--output`: every word after it counts as written (security review of #2593).
                name, eq, value = a[2:].partition("=")
                found = [n for n in (*_SORT_LONG_VALUE, *_SORT_LONG_FLAG) if n.startswith(name)] if name else []
                found = [name] if name in found else found
                if len(found) != 1:
                    out += rest[i + 1:]
                    break
                if found[0] in _SORT_LONG_VALUE:
                    if not eq:
                        value = rest[i + 1] if i + 1 < len(rest) else ""
                        i += 1
                    if found[0] == "output":
                        out.append(value)
            elif cmd == "sort":
                # A cluster read letter by letter: a letter that takes a value takes the rest of the
                # cluster, or the next word, and ends it; only `-o`'s value is a file written.
                for j in range(1, len(a)):
                    if a[j] in _SORT_SHORT_VALUE:
                        value = a[j + 1:]
                        if not value:
                            value = rest[i + 1] if i + 1 < len(rest) else ""
                            i += 1
                        if a[j] == "o":
                            out.append(value)
                        break
            i += 1
        return [w for w in out if w] + (words[1:] if cmd == "uniq" else [])
    if cmd == "dd":
        return [a.split("=", 1)[1] for a in rest if a.startswith("of=")]
    if cmd in {"curl", "wget"}:
        out: list[str] = []
        for i, a in enumerate(rest):
            if a in {"-o", "--output", "-O", "--output-document"} and i + 1 < len(rest):
                out.append(rest[i + 1])
            elif a.startswith(("--output=", "--output-document=")):
                out.append(a.split("=", 1)[1])
            elif re.fullmatch(r"-[^-].+", a, re.S):
                # A cluster read left to right: the first letter that takes a value takes the rest of
                # the word, or the next one (#2228: `curl -so <file>` was no write).
                k = next((k for k, letter in enumerate(a[1:], 2) if letter in _FETCH_VALUES[cmd]), None)
                value = None if k is None else a[k:] or (rest[i + 1] if i + 1 < len(rest) else "")
                out += [value] if value is not None and a[k - 1] in "oO" else []
        return out
    if cmd == "patch":
        return positionals + [
            rest[i + 1] for i, a in enumerate(rest) if a in {"-i", "--input"} and i + 1 < len(rest)
        ]
    if cmd == "git":
        rest, cdir = _git_split(rest)
        positionals = [a for a in rest if not a.startswith("-")]
        sub = positionals[0] if positionals else None
        # `mv` and `rm` reach the file without writing INTO it — they rename it away or delete
        # it, which is every bit as much a change as an edit, and neither was covered.
        #
        # `add` is deliberately NOT here, and the self-test beside this file is why: it lists
        # staging under "read-only work that must stay allowed", and that is right — `git add`
        # does not touch the file. The moment that matters is the COMMIT, and
        # `guard_commit_message.py` refuses an index holding a protected path, with a message
        # saying what to do instead. One refusal at the moment it counts beats two.
        if sub in {"checkout", "restore", "apply", "stash", "mv", "rm"}:
            # Every non-flag argument after the subcommand can name a path that gets overwritten;
            # a revision among them is harmless (it will not match a STOP rule). Behind `-C dir`
            # a relative path is relative to that directory.
            return [a if cdir is None or a.startswith("/") else os.path.join(cdir, a)
                    for a in positionals[1:]]
        return []
    # FORMATTERS WRITE IN PLACE (#1370): `prettier --write`, `eslint --fix`, `ruff format`,
    # `ruff check --fix`, `black` and `isort` rewrite every file they are given, unless told only
    # to check.
    if cmd in {"prettier", "eslint", "ruff", "black", "isort"}:
        checking = any(a in {"--check", "-c", "--diff", "--list-different", "-l"} for a in rest)
        if cmd == "prettier" and any(a in {"--write", "-w"} for a in rest):
            return positionals
        if cmd == "eslint" and any(a.startswith("--fix") for a in rest):
            return positionals
        if cmd == "ruff" and positionals[:1] == ["format"] and not checking:
            return positionals[1:]
        if cmd == "ruff" and positionals[:1] == ["check"] and "--fix" in rest:
            return positionals[1:]
        if cmd in {"black", "isort"} and not checking:
            return positionals
        return []
    if _INTERPRETER_RE.match(cmd):
        # An inline script can write anything, and its paths are embedded in the script text
        # rather than being argv entries — pull every path-shaped substring out of it.
        #
        # THE SCRIPT ITSELF IS EXECUTED, NOT WRITTEN (#633). `bash scripts/apply_update.sh` was
        # refused as a write to apply_update.sh, and `bash -n /tmp/x/install.sh` as a write to a
        # scratch copy, because the first positional went through the same scan as everything
        # after it. The first non-flag argument of an interpreter is the file it runs; skipping
        # it changes nothing about the arguments behind it, which stay write candidates
        # (`python3 fix.py backend/app/services/fx.py` is still refused). The skip is withheld
        # when the code arrives inline (`-c`, `-e`, `--eval`, `-p`): there the first positional
        # IS the program text, and its paths are the ones this scan exists for. A shell takes its
        # code inline by `-c` only; its `-e` and `-p` are errexit and privileged mode, and its
        # options are read as bash reads them, `-o pipefail` and `--rcfile <file>` (#2229).
        # Whether a script under the maintainer's plans directory may run at all is a separate
        # judge (`_judge_execution`), which this does not touch.
        #
        # `python -m alembic` is alembic (#1370).
        if "-m" in rest and rest[rest.index("-m") + 1:rest.index("-m") + 2] == ["alembic"]:
            return _write_targets(["alembic", *rest[rest.index("-m") + 2:]])
        inline = any(a in {"-c", "-e", "--eval", "-p"} for a in rest if a.startswith("-"))
        if re.fullmatch(_SHELLS, cmd):
            from ask_before_push import _shell_operand

            at = _shell_operand(rest)[0]
            inline, rest = "-c" in rest[:at], rest[at:]
        targets: list[str] = []
        script_skipped, program = inline, inline
        for a in rest:
            if a.startswith("-"):
                continue
            if not script_skipped:
                script_skipped = True
                continue
            # The program given inline: the paths it may write, not those it only reads (#2177).
            targets.extend(_written_paths(a) if program else _EMBEDDED_PATH_RE.findall(a))
            if "/" in a and not program:
                targets.append(a)
            program = False
        return targets
    return []


# The short options of curl and wget that take a value, which ends a cluster.
_FETCH_VALUES = {"curl": set("AbcCdDeEFHKmoPQrtTuUwxXyYz"), "wget": set("aABDeiIlOoPQRtTUwX")}


# An interpreter by any of its names: `python3.11` and `/usr/bin/python3.12` are python too (#1370).
_INTERPRETER_RE = re.compile(r"^(?:python[\d.]*|pypy[\d.]*|node|deno|bun|tsx|ts-node|sh|bash|zsh"
                             r"|dash|ksh|ruby|perl)$")


# A path-shaped substring inside an inline script or a quoted argument.
_EMBEDDED_PATH_RE = re.compile(r"[\w./-]*/[\w./-]+")


_REDIRECT_RE = re.compile(r"\d?>>?\|?\s*([^\s;|&<>]+)")
# An input redirection, `< file` (not `<<`, `<<<` or `<(`).
_INPUT_REDIRECT_RE = re.compile(r"(?<![<\d])<\s*([^\s;|&<>()]+)")
# A flag that hands perl or ruby its program inline: `-e`, `-E`, and a cluster ending in one (`-ne`).
_INLINE_PROGRAM_RE = re.compile(r"^-[A-Za-z0-9]*[eE]$")


def _copy_parts(rest: list[str], cmd: str = "") -> tuple[list[str], list[str]]:
    """(sources, destinations) of a cp/mv/install/rsync/ln argv; `-t DIR` names the destination.
    `-tDIR`, `-st DIR` and `--target=DIR` name it too, beside the last word as before, but not for
    rsync, whose `-t` keeps times; and `ln TARGET` links it here, by its name (#2555). The word after
    `-S`/`--suffix` may be the backup suffix, no path (rsync's `-S` is sparse), so the
    line is read with it and without it, and both readings count (#2560 review): `-tS` names a folder,
    and in `-S -t DIR` the `-t` is the suffix."""
    suffix: set[int] = set()
    for i in range(1, len(rest)):  # left to right: a word taken as a suffix takes none itself
        if i - 1 not in suffix and (cmd != "rsync" and re.fullmatch(r"-[^-Sgmot]*S", rest[i - 1])
                                    or len(rest[i - 1]) > 3 and "--suffix".startswith(rest[i - 1])):
            suffix.add(i)
    readings = [_copy_reading(rest, cmd, s) for s in ([set(), suffix] if suffix else [set()])]
    return (list(dict.fromkeys(s for r in readings for s in r[0])),
            list(dict.fromkeys(d for r in readings for d in r[1])))


def _backups(targets: list[str], rest: list[str], cmd: str) -> list[str]:
    """The backups a cp/mv/install/rsync/ln line makes of `targets`: each with the suffix `-S`/
    `--suffix` gives, glued or not, appended. `cp -S .py /tmp/x backend/app/services/fx` writes
    `fx.py` (#2560 review). cp, mv, install and ln may take the suffix from the environment, which
    this does not read: their `-b` or `--backup` also writes DEST plus any name, a glob, `./` before
    a bare name so the glob is matched where the line stands. A DEST ending in `/` is a folder: its
    backups are those of the files the line puts in it."""
    sfx = [rest[i] for i in range(1, len(rest)) if cmd != "rsync" and re.fullmatch(r"-[^-Sgmot]*S", rest[i - 1])
           or len(rest[i - 1]) > 3 and "--suffix".startswith(rest[i - 1])]
    sfx += [m.group(1) for a in rest if cmd != "rsync" and (m := re.fullmatch(r"-[^-Sgmot]*S(.+)", a, re.S))]
    sfx += [a.split("=", 1)[1] for a in rest if "=" in a and len(a.split("=", 1)[0]) > 3
            and "--suffix".startswith(a.split("=", 1)[0])]
    if cmd != "rsync" and any(re.match(r"-[^-Sgmot]*b", a) or len(a.split("=", 1)[0]) > 2
                              and "--backup".startswith(a.split("=", 1)[0]) for a in rest):
        sfx.append("*")
    return [(t if os.path.dirname(t) else os.path.join(".", t)) + s
            for t in targets if not t.endswith("/") for s in sfx]


def _copy_reading(rest: list[str], cmd: str, suffix: set[int]) -> tuple[list[str], list[str]]:
    """`_copy_parts` with the words at the indexes in `suffix` read as backup suffixes."""
    positionals = [a for i, a in enumerate(rest) if not a.startswith("-") and i not in suffix]
    target_dir = next(
        (rest[i + 1] for i, a in enumerate(rest)
         if a in {"-t", "--target-directory"} and i + 1 < len(rest) and i not in suffix),
        next((a.split("=", 1)[1] for i, a in enumerate(rest)
              if a.startswith("--target-directory=") and i not in suffix), None),
    ) if cmd != "rsync" else None  # rsync's -t keeps times; it has no target directory
    if target_dir is not None:
        return [a for a in positionals if a != target_dir], [target_dir]
    for i, a in enumerate(rest if cmd != "rsync" else []):
        if i in suffix:
            continue
        glued, (long, eq, value) = re.fullmatch(r"-[^-Sgmot]*t(.*)", a, re.S), a.partition("=")
        if glued or len(long) > 2 and "--target-directory".startswith(long):
            value = glued.group(1) if glued else value
            if named := value if value or eq else rest[i + 1] if i + 1 < len(rest) else "":
                # each word read as before, and more; `ln -st DIR SRC` links no DIR (#2560 review)
                return [a for a in positionals if a != named], [named, *positionals[-1:]]
    if cmd == "ln" and len(positionals) == 1:
        return positionals, [".", *positionals]
    return (positionals[:-1] if len(positionals) >= 2 else []), positionals[-1:]


# ── A write that reaches everything under a directory (#1370) ───────────────────────────────────────
#
# `rm -rf backend/app/services`, `cp -r /tmp/app backend`, `mv backend/app/services /tmp` and
# `tar -xf x.tar -C backend/app` name a DIRECTORY, and no rule names a directory, so all four were
# allowed while each reaches every money file under it. `rm -rf backend` takes the ignored `.env` and
# the database with it, which no later hook and no git command gives back (#1704). So a directory a
# command writes under is judged as a scope, the way `find -exec` is: one STOP path at or under it,
# or a directory above this checkout, is a hit.
def _tree_targets(argv: list[str]) -> list[str]:
    """The directories this command writes everything under. Empty when it writes no tree."""
    argv = _unwrap(argv)
    if not argv:
        return []
    cmd = os.path.basename(argv[0])
    rest = _drop_redirects(argv[1:])
    flags = [a for a in rest if a.startswith("-") and a != "-"]
    short = "".join(a[1:] for a in flags if not a.startswith("--"))
    positionals = [a for a in rest if not a.startswith("-")]
    if cmd == "rm" and ("r" in short or "R" in short or "--recursive" in flags):
        return positionals
    if cmd == "ln":  # a link to a folder is a name that writes under it (#2560 review)
        sources, dest = _copy_parts(rest, cmd)
        return sources + [os.path.join(at, s) for d in dest for at in (d, os.path.dirname(d)) for s in sources]
    if cmd in {"cp", "mv", "rsync"}:
        if cmd != "mv" and not ({"--recursive", "--archive"} & set(flags) or set("rRa") & set(short)):
            return []
        sources, dest = _copy_parts(rest, cmd)
        # A tree lands at `<dest>/<its name>`; `cp -T`, and rsync's `src/`, pour it INTO `<dest>`.
        into = ("-T" in flags or cmd != "rsync" and "T" in short or "--no-target-directory" in flags
                or cmd == "rsync" and any(f.startswith("--delete") for f in flags))
        out = [os.path.join(d, os.path.basename(s.rstrip("/"))) for d in dest for s in sources
               if not (cmd == "rsync" and s.endswith("/"))]
        if into or (cmd == "rsync" and any(s.endswith("/") for s in sources)):
            out += dest
        return out + (sources if cmd == "mv" or cmd == "rsync" and any(
            f.startswith("--remove-s") for f in flags) else [])  # a move takes its trees away
    if cmd in {"tar", "gtar", "bsdtar"}:
        clusters = [a[1:] for a in rest if a.startswith("-") and not a.startswith("--")]
        if rest and not rest[0].startswith("-"):
            clusters.append(rest[0])  # old-style `tar xzf …`
        if not (any("x" in c for c in clusters) or {"--extract", "--get"} & set(rest)):
            return []
        dirs = [rest[i + 1] for i, a in enumerate(rest) if a in {"-C", "--directory"} and i + 1 < len(rest)]
        dirs += [a.split("=", 1)[1] for a in rest if a.startswith("--directory=")]
        return dirs or ["."]
    if cmd == "unzip":
        if {"-l", "-t", "-p", "-v", "-z", "-Z", "-c"} & set(flags):
            return []  # listing, testing, printing: nothing lands on disk
        dirs = [rest[i + 1] for i, a in enumerate(rest) if a == "-d" and i + 1 < len(rest)]
        return dirs or [a[2:] for a in flags if a.startswith("-d") and len(a) > 2] or ["."]
    if cmd == "git":
        sub_rest, cdir = _git_split(rest)
        words = [a for a in sub_rest if not a.startswith("-")]
        sub_short = "".join(a[1:] for a in sub_rest if a.startswith("-") and not a.startswith("--"))
        if words[:1] == ["rm"] and "r" in sub_short and "--cached" not in sub_rest:
            paths = words[1:]
        elif words[:1] == ["mv"]:
            paths = words[1:-1]  # the trees it moves away
        else:
            return []
        return [p if cdir is None or p.startswith("/") else os.path.join(cdir, p) for p in paths]
    return []


# ── Heredocs, read as the shell reads them (#1370) ──────────────────────────────────────────────
#
# THE BODY OF A HEREDOC IS WHAT ITS COMMAND READS, and that decides how it is judged. Fed to a shell
# (`bash <<SH`, `cat <<SH | sh`), the body is commands, and is judged as a command. Fed to another
# interpreter (`python3 - <<PY`, `cat <<PY | python3`), it is a script: there is no path in argv for
# the interpreter branch above to find — that is how nearly every edit in a Claude session is
# written — so a path literal in the body is a path this command writes to. Fed to anything else
# (`cat > notes.md <<EOF`, `git commit -F - <<EOF`), it is data: a document that merely NAMES a
# protected path is not a write to it, and its lines are not commands. They were read as commands,
# one per line, and a commit message quoting `git checkout -- .` was refused as the discard it quoted.
#
# THE OPENER WHEREVER IT STANDS: `python3 - <<'PY' 2>&1` put a redirect after the delimiter, and the
# pattern that wanted a newline right after it never saw that script. A delimiter may be bare,
# single- or double-quoted, or escaped. A heredoc whose delimiter never comes is not taken for one.
#
# WHAT THIS STILL CANNOT SEE, and it is not closable by reading the command: a path the script
# COMPOSES (`"dashboard/" + name`), a glob, a directory handed to a codemod, or a script in a file.
# Those are why `notice_protected_changed.py` watches the RESULT instead.
_HEREDOC_OPEN_RE = re.compile(r"(?<!<)<<(?!<)(-?)[ \t]*(?:'([^'\n]+)'|\"([^\"\n]+)\"|\\?([\w.-]+))")

# ANY SPELLING OF THE INTERPRETER, AND WITHOUT THE DASH (#1370): `python3.11 - <<PY`, `uv run
# python - <<PY` and a bare `python3 <<PY` all read their script from stdin. A WHOLE WORD, optionally
# behind a directory: `.sh` in `cat > x.sh <<EOF` is a file name, and that heredoc is data. A `-` or
# `/dev/stdin` with arguments after it, and python's `-W`/`-X` with their value, read it too (#2228).
#
# READ IN TIME ON ANY LINE (#2344, #2378): written as one pattern, every start (each `;`, each `(`,
# each interpreter word) re-read the rest of the line, so a line of 100,000 of them took a minute,
# and a `-W`/`-X` value that is itself a flag doubled the readings per pair. So the line is cut where
# a word cannot reach (`;`, `&`, `|`, `<`), only a piece that a `<<` closes is read, and that piece
# is read once, right to left: whether the words from here to the `<<` can follow the interpreter
# is known for the next word before this one is asked. It sees exactly what the pattern saw:
#   START INTERPRETER(?:\s+(?:-[WX]\s+VALUE|-[-\w]*))*
#   (?:\s+(?:-|/dev/stdin)(?=\s)[^;&|\n<]*)?\s*<<       VALUE: a word that is not -[-\w]*
# START is the old pattern's own `(?:^|[;&|(]\s*)(?:[^;&|\n<]*?\s)?(?:\S*/)?`, read by `_starts`. A
# looser start (after a `)`, or past a `<`) took `$(python3 <<'PY')sh <<'EOF'` for a shell-fed line,
# and its Python body for commands, where the old pattern read it as code (#2394 review).
_INTERPRETER = r"(?:python[\d.]*|pypy[\d.]*|node|deno|bun|ruby|perl|sh|bash|zsh|dash|ksh)"
_INTERPRETER_WORD_RE = re.compile(rf"(?<![^()/`!]){_INTERPRETER}\Z")
_PIECE_RE = re.compile(r"[^;&|<]+")
# A redirection between the interpreter and its `<<` holds a `&`, `<` or `|` that cut the piece there
# (`python3 - 2>&1 <<'PY'`, `>&2`, `&>/dev/null`, `<&0`, `< /dev/null`, `<> f`, `>| f`), and the body was
# read as data (#3053). Bash applies redirections in order, so the heredoc after them is still the program's
# stdin. `_line_reading` reads the line again with every redirection the tokenizer knows (`>>`, `>|`,
# `>&`, `<>`, `<&`, `&>`, `>`, `<`) and its target blanked to spaces of its own length; a `<<`, a
# here-string and a process substitution are left as they are.
_HEREDOC_REDIRECT_RE = re.compile(
    r"(?<![<\d])\d*(?:&>>?|>>|>\||>&|<>|<&|>(?!\()|<(?![<(]))[ \t]*(?:[^\s;&|<>()'\"]+|'[^']*'|\"[^\"]*\")?")
_WORD_RE = re.compile(r"\S+")
_FLAG_RE = re.compile(r"-[-\w]*")


def _starts(line: str) -> list[bool]:
    """Where an interpreter may begin on `line`: exactly where the old patterns' start,
    `(?:^|[;&|(]\\s*)(?:[^;&|\\n<]*?\\s)?(?:\\S*/)?`, can end, in one pass. `anchor`: `^` or
    `[;&|(]\\s*` ends here; `reach`: an anchor stands before with no `;&|\\n<` since; `begin`: the
    start up to its `(?:\\S*/)?` ends here; `word`: such an end stands before with no space since."""
    starts = []
    anchor = reach = word = False
    for i in range(len(line) + 1):
        c = line[i - 1] if i else ""
        opened = bool(c) and (c in ";&|(" or (c.isspace() and anchor and i > 1))
        anchor = i == 0 or opened
        begin = anchor or (c.isspace() and reach)
        reach = anchor or (reach and c not in ";&|\n<")
        starts.append(begin or (c == "/" and word))
        word = begin or (word and bool(c) and not c.isspace())
    return starts


def _stdin_interpreter(line: str) -> bool:
    """Whether an interpreter on `line` reads a heredoc there as its program, in time linear in the line."""
    return _interpreter_reads(line)[0]


def _interpreter_reads(line: str) -> tuple[bool, bool, bool]:
    """(main's reading, a looser one, the looser one by a shell): whether an interpreter on `line`
    reads a heredoc there as its program where main's pattern began one, and whether one other than
    a shell, or a shell, may where only bash begins a word, after a `)` or a backtick
    (`$(true)python3 <<PY`, `$(true)sh - x <<EOF`) or past a `<`. Main's reading is the floor; the
    looser one only adds."""
    starts, strict, loose, loose_shell = None, False, False, False
    for piece in _PIECE_RE.finditer(line):
        if line[piece.end():piece.end() + 2] != "<<":
            continue
        text = piece.group()
        words = [(w.group(), w.start(), w.end()) for w in _WORD_RE.finditer(text)]
        # A `-` reads to the `<<` whatever follows it on the line, but not across a newline.
        newline = text.rfind("\n", 0, len(text.rstrip()))
        follows, after = True, False  # whether words[j + 1:] and words[j + 2:] can follow it
        for j in range(len(words) - 1, -1, -1):
            word, start, end = words[j]
            found = _INTERPRETER_WORD_RE.search(word)
            if follows and found:
                starts = starts or _starts(line)
                if starts[piece.start() + start + found.start()]:
                    strict = True
                elif found.start() or start or piece.start() == 0 or line[piece.start() - 1] != "<":
                    if re.fullmatch(_SHELLS, found.group()):
                        loose_shell = True
                    else:
                        loose = True
            flag = _FLAG_RE.fullmatch(word) is not None
            here = (
                (word in ("-", "/dev/stdin") and end < len(text) and newline < end)
                or (flag and follows)
                or (word in ("-W", "-X") and j + 1 < len(words)
                    and _FLAG_RE.fullmatch(words[j + 1][0]) is None and after)
            )
            follows, after = here, follows
    return strict, loose, loose_shell


_SHELLS = r"(?:sh|bash|zsh|dash|ksh|ash|hush|mksh)"
# At the end of a pipe, an interpreter reads its program from stdin only when nothing but flags
# follows it: `| python3 -` does, `| python3 x.py` and `| perl -pe '…'` read the body as data.
# Each start reads only up to where the next could begin (#2378): a directory stops at a `|`, from
# which the same pipe is tried again, and a `sudo` flag stops at a word ending in `|sudo`, from which
# the same `sudo` is; so these see what `(?:\S*/)?` and `(?:-\S+\s+)*` saw, in linear time.
_STDIN_TAIL = r"(?:\s+-[-\w]*)*\s*(?:$|[;&|)<>])"
_SUDO = r"(?:sudo\s+(?:-\S+(?<!\|sudo)\s+)*)?"
# A shell that reads a heredoc as commands begins where `_starts` says, as the old pattern's did;
# where only bash may begin one (after a `)` or a backtick, past a `<`) is the looser reading.
_SHELL_HEREDOC_RE = re.compile(
    rf"(?<![^;&|()\s/`!]){_SHELLS}(?:\s+(?:[-+]\w*[oO]\s+\w[-\w]*|[-+][-\w]*))*\s*<<")
# A shell with any other words before its `<<` (`bash -s x <<`, `bash -o "$o" <<`, `bash 0<&0 <<`,
# a `\` and a newline) is the looser reading: main read its heredoc as data (#2547).
_SHELL_HEREDOC_ANY_RE = re.compile(rf"(?<![^;&|()\s/`!]){_SHELLS}\s(?:[^;&|\n<]|[<>]&|<(?!<)|\\\n)*<<")
_SHELL_PIPED_RE = re.compile(rf"\|\s*{_SUDO}(?:[^\s|]*/)?{_SHELLS}{_STDIN_TAIL}")
# The looser reading of a pipe: the word may end its prefix in a `)` or a backtick (`| $(true)sh`),
# or a `!` (#2395: `!python3 <<'PY'` began no interpreter at all).
_SHELL_PIPED_LOOSE_RE = re.compile(rf"\|\s*{_SUDO}(?:[^\s|]*[/)`!])?{_SHELLS}{_STDIN_TAIL}")


def _shell_fed(line: str) -> bool:
    """Whether a shell on `line` reads a heredoc there, or the stdin a pipe gives it, as commands."""
    return _shell_reads(line)[0]


def _shell_reads(line: str) -> tuple[bool, bool]:
    """(main's reading, the looser one) of `_shell_fed`, as `_interpreter_reads`."""
    strict = bool(_SHELL_PIPED_RE.search(line))
    loose = not strict and bool(_SHELL_PIPED_LOOSE_RE.search(line))
    starts = None
    for found in _SHELL_HEREDOC_RE.finditer(line):  # none begins inside another: each ends at its `<<`
        starts = starts or _starts(line)
        strict = strict or starts[found.start()]
        loose = loose or not starts[found.start()]
    return strict, loose or not strict and bool(_SHELL_HEREDOC_ANY_RE.search(line))


def _line_kinds(line: str) -> tuple[str, ...]:
    """The kinds a heredoc opened on `line` is judged as (`_line_reading`)."""
    return _line_reading(line)[1]


def _line_reading(line: str) -> tuple[str, tuple[str, ...]]:
    """(main's kind, the kinds a heredoc opened on `line` is judged as): main's first, then each a
    word only the looser reading sees adds, never "data" beside another. `$(python3 <<'PY')sh <<'EOF'` feeds
    python and sh: main read the line as code, and a reading that saw only the shell lost the
    Python body's write (#2394). A word spelled with quotes, a backslash or an expansion is read
    by `_spelled_kinds`, for the command that owns the heredoc (#2545)."""
    shell, shell_loose = _shell_reads(line)
    code, code_loose, code_loose_shell = _interpreter_reads(line)
    piped = bool(_PIPED_INTERPRETER_RE.search(line))
    code = code or piped
    code_loose = code_loose or (not piped and bool(_PIPED_INTERPRETER_LOOSE_RE.search(line)))
    # A shell reading its program from stdin (`$(true)sh - x <<EOF`) is code to main where the
    # shell pattern does not see it; where the looser shell reading does, that reading is enough.
    code_loose = code_loose or (code_loose_shell and not shell_loose)
    # A redirection between an interpreter and its `<<` (#3053): read again with it blanked, a looser
    # reading that only adds.
    blanked = _HEREDOC_REDIRECT_RE.sub(lambda m: " " * len(m.group()), line)
    code_loose = code_loose or (blanked != line and any(_interpreter_reads(blanked)))
    main = "shell" if shell else "code" if code else "data"
    kinds = [main] + [k for k, may in (("shell", shell_loose), ("code", code_loose)) if may and k != main]
    return main, tuple(k for k in kinds if k != "data" or len(kinds) == 1)


_PIPED_INTERPRETER_RE = re.compile(
    rf"\|\s*{_SUDO}(?:uv\s+run\s+(?:-\S+\s+)*)?(?:[^\s|]*/)?"
    rf"(?:python[\d.]*|pypy[\d.]*|node|deno|bun|ruby|perl){_STDIN_TAIL}"
)
_PIPED_INTERPRETER_LOOSE_RE = re.compile(
    rf"\|\s*{_SUDO}(?:uv\s+run\s+(?:-\S+\s+)*)?(?:[^\s|]*[/)`!])?"
    rf"(?:python[\d.]*|pypy[\d.]*|node|deno|bun|ruby|perl){_STDIN_TAIL}"
)


def _outside_quotes(line: str, pos: int, older: bool = False) -> bool:
    """Whether `pos` in `line` stands outside single and double quotes. A `$'…'` ends at a `'` no
    backslash escapes, and an escaped quote outside quotes opens none (#2228: `$'it\\'s'` read as
    an open quote hid the code heredoc after it). `older` reads a double quote as the guard did before
    #2545: a `"` after a backslash never closes it, and a backtick in it is text."""
    quote: str | None = None
    i = 0
    while i < pos:
        ch = line[i]
        if quote == "$'" or (quote in ((None,) if older else (None, '"')) and ch == "\\"):
            if ch == "\\":
                i += 2  # (in double quotes too: `"a\\"` closes at its last quote, #2545)
                continue
            quote = None if ch == "'" else quote
        elif (quote == '"' and not older and ch == "`" and (end := _backtick_end(line, i + 1)) is not None
              and end < pos):
            i = end  # a backtick in double quotes runs to its own backtick: `"`echo \\"`"` closes at the last
        elif quote:
            quote = None if ch == quote and not (older and quote == '"' and line[i - 1:i] == "\\") else quote
        elif ch == "$" and line[i + 1:i + 2] == "'":
            quote, i = "$'", i + 1
        elif ch in ("'", '"'):
            quote = ch
        i += 1
    return quote is None


def _backtick_end(line: str, start: int) -> int | None:
    """Where the backtick that closes one opened before `start` stands, a backslash escaping the next sign."""
    i = start
    while i < len(line):
        if line[i] == "\\":
            i += 2
            continue
        if line[i] == "`":
            return i
        i += 1
    return None


# How this pass of `_decide` reads a double quote, whether the other reading would have answered
# differently for an opener, and whether a delimited opener was one it could not tell (#2545 review).
_QUOTE_PASS = {"older": False, "differ": False, "unsure": False}


def _opens_heredoc(line: str, pos: int) -> bool | None:
    """Whether the `<<` at `pos` in `line` opens a heredoc: outside quotes, before a comment, and not a
    shift inside arithmetic, `$(( … ))` or `(( … ))` (#2177: an opener in a comment hid the commands
    on the lines after it as a body). None when a `((` before it does not close on this line, so this
    cannot tell arithmetic from two subshells: the caller reads it both ways (#2177 review), and
    `_decide` refuses the command (#2545 review). Only this line is read: a `((` or a quote left open
    on an earlier line is not seen (#2592).

    Quotes are read as this pass of `_decide` reads them (#2545 review): a backslash and a backtick in
    a double quote as bash reads them, and in a second pass as the guard read them before, run when
    the two readings answer differently, for the `<<` or for a `((` before it. Neither models a
    backtick outside quotes (`python3 - `)"\\`\\""echo <<E`); a command either pass refuses is refused."""
    if pos >= len(sw.uncommented(line)):
        return False
    older = _QUOTE_PASS["older"]
    answer = _opens_as(line, pos, older)
    if answer != _opens_as(line, pos, not older):
        _QUOTE_PASS["differ"] = True
    return answer


def _opens_as(line: str, pos: int, older: bool) -> bool | None:
    """`_opens_heredoc` under one reading of a double quote: the `<<` and each `((` before it."""
    if not _outside_quotes(line, pos, older=older):
        return False
    unsure = False
    for opened in re.finditer(r"\(\(", line[:pos]):
        if not _outside_quotes(line, opened.start(), older=older):
            continue  # a `((` in quotes is text, and opens no arithmetic (#2177 review)
        end = _arithmetic_end(line, opened.start())
        if end is None:
            unsure = True
        elif end > pos:
            return False
    return None if unsure else True


def _arithmetic_end(line: str, start: int) -> int | None:
    """Where the `((` at `start` ends as bash reads it: past its `))`, or -1 when it is two subshells
    (`((echo hi); …`: the first `)` at its own depth is not doubled), or None when that `)` is not on
    this line."""
    depth, quote, i = 0, None, start + 2
    while i < len(line):
        ch = line[i]
        if quote:
            quote = None if ch == quote else quote
            i += 2 if ch == "\\" and quote == '"' else 1
            continue
        if ch == "\\":
            i += 2
            continue
        if ch in "'\"":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            if depth == 0:
                return i + 2 if line[i + 1:i + 2] == ")" else -1
            depth -= 1
        i += 1
    return None


def _command_ends(line: str) -> list[int] | None:
    """Where a command on `line` ends outside quotes (#2395): at each `;`, at a `&` that belongs to no
    redirection (`>&`, `<&`, `&>`) or pipe (`|&`) and at a `||`. A single `|` feeds the next command.
    An end inside a `$(…)`, `<(…)`, `>(…)`, `${…}`, `$[…]` or backticks ends only the command inside
    it: once it closes, its ends are gone (`python3 - $(:;) <<'PY'` is one command, #2545), while one
    left open at the line's end keeps them (`x=$(a; cat <<E`). None when a `)` closes nothing
    (`$(case x in x) :;; esac)`) or a bare `{` stands inside `${…}`, which bash does not nest
    (`${X:-{;}`): the line is not read as bash reads it."""
    ends: list[int] = []
    quote: str | None = None
    # each open construct: its sign (`(`, `{`, `[`, `` ` ``), the ends before it, the quote around it,
    # and the `(`, `{` or `[` open inside it
    opened: list[list] = []
    parens = 0
    i = 0
    while i < len(line):
        ch, top = line[i], opened[-1][0] if opened else ""
        if quote == "$'" or (quote in (None, '"') and ch == "\\"):
            if ch == "\\":
                i += 2
                continue
            quote = None if ch == "'" else quote
        elif quote == '"' and ch == "$" and line[i + 1:i + 2] in ("(", "{", "["):
            opened.append([line[i + 1], len(ends), quote, 0])
            quote, i = None, i + 1
        elif quote == '"' and ch == "`":
            opened.append(["`", len(ends), quote, 0])
            quote = None
        elif quote:
            quote = None if ch == quote else quote
        elif ch == "$" and line[i + 1:i + 2] == "'":
            quote, i = "$'", i + 1
        elif ch in ("'", '"'):
            quote = ch
        elif ch == "`" and top == "`":
            _, before, quote, _ = opened.pop()
            del ends[before:]
        elif ch in "$<>" and line[i + 1:i + 2] == "(" or ch == "$" and line[i + 1:i + 2] in ("{", "[") or ch == "`":
            opened.append([line[i + 1] if ch != "`" else "`", len(ends), None, 0])
            i += ch != "`"
        elif top == "{" and ch == "{":
            return None
        elif top and ch == {"(": "(", "[": "["}.get(top):
            opened[-1][3] += 1
        elif top and ch == {"(": ")", "{": "}", "[": "]"}.get(top):
            if opened[-1][3]:
                opened[-1][3] -= 1
            else:
                _, before, quote, _ = opened.pop()
                del ends[before:]
        elif top in ("", "`") and ch == "(":
            parens += top == ""
        elif top in ("", "`") and ch == ")":
            if top == "":
                if not parens:
                    return None
                parens -= 1
        elif (ch == ";" or (ch == "|" and line[i + 1:i + 2] == "|") or (
                ch == "&" and (i == 0 or line[i - 1] not in "<>|") and line[i + 1:i + 2] != ">")):
            ends.append(i)
            i += 2 if ch == "|" else 1
            continue
        i += 1
    return ends


_ASSIGNED_RE = re.compile(r"[A-Za-z_]\w*\+?=")
# A word whose quotes or backslashes may go without changing how the line is cut.
_PLAIN_WORD_RE = re.compile(r"[\w./+@%:=,-]+")


def _globbed(word: "sw.Word") -> bool:
    """Whether a word holds a glob or brace list bash expands against the file system (`pyth?n3`)."""
    return any(kind == "lit" and not quoted and sw.GLOB_OR_BRACE.search(value) for kind, value, quoted, _s in
               word.parts)


# A quoted expansion that stays one word: a name, a positional or a special parameter that cannot split
# (not `$@`, `$*`), bare or with an operator, with no `!` (`"${!p}"` may be `"$@"`), `@` or `[` in it
# (`"${a[@]}"`, `"${X:-$@}"`, `"${!pre@}"`).
_ONE_WORD_VAR_RE = re.compile(r"(?P<name>[A-Za-z_]\w*)?(?(name)|(?:[1-9]\d*|[0#?$!-]))(?:[-:#%/^,+=?][^@\[!]*)?")
# Programs that run nothing they are given and read their stdin as data, whatever their words.
_DATA_READERS = {"cat", "tee", "head", "tail", "wc", "grep", "egrep", "fgrep", "jq", "base64", "tr", "cut", "uniq",
                 "md5sum", "sha256sum", "xxd", "od"}
# The text of a word whose expansions are positional or special parameters only (`"$1"`, `"${2:-x}"`):
# no name, which `declare -n r='a[@]'` (spelled any way, or in a sourced file) may make split as `"$@"`.
_POSITIONAL_ONLY_RE = re.compile(r"(?:[^$`]|\$(?:[0-9#?!$-]|\{[0-9]+(?:[-:#%/^,+=?][^$`@\[!}]*)?\}))*")


def _one_word(word: "sw.Word") -> bool:
    """Whether a word with an expansion in it stays one word bash neither splits nor globs: every
    expansion quoted and of one value, and no glob."""
    return not _globbed(word) and all(q and (k == "run" or _ONE_WORD_VAR_RE.fullmatch(v)) for k, v, q, _s in
                                      word.parts if k != "lit")


def _spelled_kinds(command: str) -> tuple[str, ...]:
    """What a heredoc of `command` feeds beyond `_line_reading`, where a word is spelled with quotes
    or a backslash (`"python3" - <<'PY'`, `py\\thon3`): the command read again with those removed;
    and where the command word, past any wrapper, is an expansion, a glob or a quoted word it cannot
    rebuild (`$p - <<'PY'`, `env "$P" -`, `pyth?n3 -`), a shell and code, since what it runs is not
    read; an interpreter handed an expansion before what it runs, what that interpreter reads; and the
    string `eval` or a shell's `-c` runs, as a command line of its own (#2545)."""
    # An owner inside a `$(…)` or backticks is read as a command of its own.
    kinds: list[str] = [k for inner in sw.substitutions(command) if "<<" in inner for k in _spelled_kinds(inner)]
    for op, segment in sw.split(command):
        # `tee >(bash)`, `cat > >(python3 -)`: what the owner writes to a process substitution is that
        # command's stdin (a `<(…)` reads the shell's own stdin, not the heredoc)
        if ">(" in segment or "$[" in segment:  # (`$[1||0]`: a `$[…]` is cut where it is not cut)
            kinds += ["shell", "code"]
            continue
        words = sw.simple(segment).words
        # (a plain line is main's to read, but for one with an option: `bash -s a`, `bash -euo pipefail`,
        # `node -r ./a.js`, whose stdin is still its program)
        if all(word.bare and not _globbed(word) for word in words) and not re.search(r"\s[-+]\S", segment):
            continue
        # `X="$Y" cat`, `env X=1 cat`; past `nice` it is the command run. Only bash's own assignments in
        # front are not split: one `env` or `sudo` is given (`env X=$Y cat`, `Y='1 python3 -'`) is a word.
        read, assigning, prefix = [], True, True
        for w in words:
            plain = w.literal and not _globbed(w) and (w.bare or _PLAIN_WORD_RE.fullmatch(w.text))
            a = _ASSIGNED_RE.match(w.raw)
            # "\0" a word bash may split or glob (an unquoted expansion or substitution, a glob, `"$@"`,
            # `"${a[@]}"`, `"${!p}"`), "\1" before a quoted word's known text (`-c 'import sys'`), "\2"
            # before a word that stays one word (`"$A"`, `"print if /$P/"`, `"$ROOT"/x.py`), its text known
            # in part. Both are unread to `env -S`, whose string they may be (`env -S "$X"`).
            read.append(w.text if plain else a.group() if a and assigning and (prefix or w.literal) else "\1" + w.text if w.literal and not
                        _globbed(w) else sw.Unread("\2" + w.text) if _one_word(w) else sw.Unread("\0"))
            assigning = bool(a) and assigning or bool(plain) and os.path.basename(w.text) in ("env", "sudo")
            prefix = prefix and bool(a)
        run = sw.unwrap(read)
        # What a wrapper took (`nice -n $X`, `sudo -u "$U"`, `exec -a $N`): a word that may split may hold
        # the command (`X='5 python3 -'`), and a name may be a reference (see _POSITIONAL_ONLY_RE).
        taken = read[:len(read) - len(run)] if run and read[len(read) - len(run):] == run else read
        if run[:1] and run[0][:1] in ("\0", "\1", "\2") or any(
                w[:1] == "\0" or w[:1] == "\2" and not _POSITIONAL_ONLY_RE.fullmatch(w[1:]) for w in taken):
            kinds += ["shell", "code"]
            continue
        name = os.path.basename(run[0]) if run else ""
        shell = bool(re.fullmatch(_SHELLS, name))
        # A program this guard does not know may run its words (`unshare "$P" -`, `xargs -a f python3 "$X"`,
        # `unshare sh -c 'python3 -'`, `su -c 'python3 -'`): an expansion among them may be an interpreter
        # or `-`, and a quoted word with a space or a sign in it a command line; only a reader that runs
        # none (by its name or in /bin, /usr/bin: not `./cat`) is data.
        reader = name in _DATA_READERS and run[0] in (name, "/bin/" + name, "/usr/bin/" + name)
        if not (shell or name == "eval" or re.fullmatch(_INTERPRETER, name) or reader) and any(
                a[:1] in ("\0", "\1", "\2") for a in run[1:]):
            kinds += ["shell", "code"]
            continue
        # `eval "python3 -"`, `sh -c 'python3 -'`: the string is a command line of its own; a shell's
        # string is its first operand after an option cluster holding `c` (`-xc`, `-O extglob -c`, `--`)
        # (`bash -s "$A"`: a last word after `-s` is an argument, or a `-c` with no string; `bash -s $A`
        # may split into `-c CMD`)
        cut, seen_c, seen_s, skip, operand = 0, False, False, 0, False
        for i, a in enumerate(run[1:] if shell else (), 1):
            t, unknown = a.lstrip("\1"), a[:1] in ("\0", "\2")
            if skip and unknown:
                kinds += ["shell", "code"]  # `bash -o $X`, `bash --rcfile "$@"`: a value that may split
                break
            elif skip:
                skip -= 1
            elif unknown and not seen_c and not (seen_s and i == len(run) - 1 and a[:1] == "\2"
                                                 and _POSITIONAL_ONLY_RE.fullmatch(a[1:])):
                kinds += ["shell", "code"]  # `bash "$O" -c '…'`: an option or `-c` it cannot read
                break
            elif t == "--" or unknown or not re.match(r"[-+]", t):
                cut = (i + (t == "--")) if seen_c else 0
                operand = t != "--" or i < len(run) - 1
                break
            elif re.fullmatch(r"--(?:rcfile|init-file)", t):
                skip = 1
            elif not t.startswith("--"):
                seen_c, seen_s = seen_c or "c" in t, seen_s or "s" in t
                skip = len(re.findall("[oO]", t))
        else:
            cut = len(run) if seen_c else 0  # `bash -c` with no string: nothing read, refused below
        if seen_s and not seen_c or shell and not (seen_c or operand):
            # `bash -s 'a b'`, `sh -s ""`, `bash -euo pipefail`, `bash --`: its stdin is its script
            kinds.append("shell")
        if name == "eval":
            cut = 2 if run[1:2] == ["--"] else 1
        if cut:
            given = run[cut:cut + 1] if name != "eval" else run[cut:]
            line = " ".join(a.lstrip("\1") for a in given)
            # more than one command (`python3 -; echo ok`, `(python3 -)`): each may read the heredoc
            if not given or any(a[:1] in ("\0", "\2") for a in given) or given[0].lstrip("\1").startswith("-") or len(
                    list(sw.split(line))) > 1 or re.match(r"\s*(?:[({!]|(?:if|while|until|for|case|select|time|coproc"
                                                          r"|function)\b)", line):
                kinds += ["shell", "code"]
            else:
                line = ("x | " if op == "|" else "") + line + (" <<X" if "<<" in segment else "")
                kinds += [*_spelled_kinds(line), *_line_reading(line)[1]]
        # `python3 ${X:--}`, `node "$S"`, `python3 -W ignore "$X"`: an expansion before what the
        # interpreter runs (a script with its extension, `-`, or the value of `-c`, `-m`, `-e`, which
        # reads the heredoc as data)
        python, script = name.startswith(("python", "pypy")), r"\.(?:py|js|mjs|cjs|ts|mts|rb|pl|sh)$"
        # (an option that takes a value also ends a cluster, `-bW x.py`; any long option of node's without
        # `=` but a `--no-…` may take the next word, `--title a.js`)
        valued, takes = ((r"[-+][A-Za-z]*c[A-Za-z]*", "") if shell else (r"-[A-Za-z]*[cm]", r"-[A-Za-z]*[WX]|--[^=]+")
                         if python else (r"-[A-Za-z]*e", r"-[A-Za-z]*[rICE]|--[^=]+") if name == "ruby"
                         else (r"-[A-Za-z]*[eE]", r"-[A-Za-z]*[IMm]") if name == "perl"
                         else (r"-[A-Za-z]*[ep]|--eval|--print", r"-[A-Za-z]*[rC]|--(?!no-)[^=]+"))
        args = run[1:] if re.fullmatch(_INTERPRETER, name) else []
        given = False  # a word that is no option nor an option's value: what it runs (`x.py`, `tool`)
        for i, a in enumerate(args):
            # an expansion, also a quoted one with text, unless it is a script that starts with known text
            # (`"$ROOT/x.py"` may start `-c…`: an option); a value of `-c`, `-m` or `-e` with an expansion
            # in it is a program that is not known (`-c "$X;"`, `-ne "print if /$P/"`)
            t = a.lstrip("\1")
            unknown = a == "\0" or a[:1] == "\2" and not (re.search(script, a) and a[1:2] not in ("", "-", "$", "`"))
            # an empty quoted word (`perl ''`, `node ''` read stdin) or quoted options with a space (`perl '-w -l'`)
            unknown = unknown or a[:1] == "\1" and (not t or t[:1] == "-" and bool(re.search(r"\s", t)))
            if unknown or re.fullmatch(valued, t) and args[i + 1:i + 2] and args[i + 1][:1] in ("\0", "\2"):
                kinds.append("shell" if shell else "code")
            # a script word right after an option that takes a value is that value (`node -r ./a.js "$S"`)
            value = bool(i and takes and re.fullmatch(takes, args[i - 1].lstrip("\1")))
            given = given or not t.startswith("-") and not value
            if unknown or t == "-" or re.fullmatch(valued, t) or not t.startswith("-") and re.search(
                    script, t) and not value:
                break
        else:
            if args and not (shell or given):
                kinds.append("code")  # `node -r ./a.js`, `perl -I lib`, `python3 -W ignore`: stdin is its program
        # main's reading of the words, a word it might cut in the wrong place (`'a;b'`, `-W 'a b'`, `a\;b`)
        # given as one word it cannot misread: `x`, or `-x` for an option
        text = " ".join(w.text if w.literal and _PLAIN_WORD_RE.fullmatch(w.text) else w.raw
                        if re.fullmatch(r"[^\s;&|<>()]+", w.raw) else "-x" if w.literal and w.text[:1] == "-" else "x"
                        for w in words)
        kinds += _line_reading(("x | " if op == "|" else "") + text + (" <<X" if "<<" in segment else ""))[1]
    return tuple(kind for kind in kinds if kind != "data")


_HEREDOC_PAREN = ("a heredoc body holds a line that is its word with a `)` or a backtick after it, where bash "
                  "ends a heredoc inside `$(…)` or backticks, so this guard cannot say where the body ends")


def _body_end(lines: list[str], at: int, delimiter: str, strip: bool, joins: bool) -> tuple[int, int] | None:
    """(first, last) of the lines from `at` on that make a heredoc's delimiter line, or None: the
    reader's `body_end`, which the push gate reads a body with (#3032)."""
    return sw.body_end(lines, at, delimiter, strip, joins)


def _ends_at_a_paren(lines: list[str], at: int, stop: int, delimiter: str, strip: bool, joins: bool) -> bool:
    """Whether a body line from `at` to before `stop`, joined as `_body_end` joins them, is the
    delimiter with a `)` or a backtick after it, where bash ends a heredoc inside `$(…)` or `` `…` `` (#3032)."""
    if delimiter not in _joined("\n".join(lines[at:stop])):
        return False
    pattern = re.compile(("\t*" if strip else "") + re.escape(delimiter) + r"[ \t]*[)`]")
    k = at
    while k < stop:
        line = lines[k]
        while joins and sw.odd_backslash(line) and k + 1 < stop:
            k += 1
            line = line[:-1] + lines[k]
        if pattern.match(line):
            return True
        k += 1
    return False


def _heredocs(command: str, keep_code: bool = False, keep_loose: bool = False,
              loose: list[str] | None = None) -> tuple[str, list[tuple[str, str, bool]]]:
    """(the command with its heredoc bodies taken out, [(kind, body, quoted delimiter)]).

    `kind` is "shell", "code" (another interpreter) or "data"; a body that may be read two ways is
    listed once for each (`_line_kinds`), and as the command that opens it reads it too (#2395:
    `echo bash <<'Z'; python3 - <<'PY'` read the Python body as shell text only). With `keep_code`, only the bodies main's kind reads as
    data are taken out, and the others stay in the text where they stood; with `keep_loose` too, a
    body only the looser reading feeds to an interpreter stays as well (#2394), and `loose` collects
    each such body.
    """
    lines = command.split("\n")
    kept: list[str] = []
    docs: list[tuple[str, str, bool]] = []
    i = 0
    continued = ""  # the lines a `\` at their end joins to this one, as bash reads them (#2547)
    while i < len(lines):
        line = lines[i]
        kept.append(line)
        i += 1
        reading: tuple[str, tuple[str, ...]] | None = None
        ends: list[int] | None = None
        unread: tuple[str, ...] = ()
        owned: dict[int, tuple[str, ...]] = {}  # the kinds of each command on the line, read once
        for m in _HEREDOC_OPEN_RE.finditer(line):
            opens = _opens_heredoc(line, m.start())
            if opens is False:
                continue
            delim = m.group(2) or m.group(3) or m.group(4)
            # Where bash ends the body (#3032): under a delimiter with no quote in it a body line ending
            # in a backslash joins the next before it is compared (`EO\` and `F` end a `<<EOF`), as the
            # push gate reads it; and inside a `$(…)` bash 5.2 ends it at the word with a `)` after it
            # (`EOF)`), which this reading does not follow, so a line like that refuses the command.
            # Joined only where the word is surely unquoted: `<<EOF""` is quoted too, and joining it
            # would hide lines bash runs (#3032 review).
            unquoted = not (m.group(4) is None or "\\" in m.group(0)) and re.match(
                r"[\s;&|<>()]|$", line[m.end():]) is not None
            found = _body_end(lines, i, delim, bool(m.group(1)), unquoted)
            if found is None:
                continue  # never delimited: not a heredoc to this guard, and its lines stay commands
            end, last = found
            if _ends_at_a_paren(lines, i, end, delim, bool(m.group(1)), unquoted):
                _QUOTE_PASS["unsure"] = _HEREDOC_PAREN
            # The line's kinds, read once however many heredocs it opens (#2378); a body is judged as each.
            reading = reading or _line_reading(continued + line)
            main, kinds = reading
            if ends is None:
                # a line not read as bash reads it has no command this guard can name: a shell and code
                found = _command_ends(line)
                ends, unread = (found, ()) if found is not None else ([], ("shell", "code"))
            k = bisect.bisect_left(ends, m.start())
            if k not in owned:
                command_at = line[ends[k - 1] + 1 if k else 0:ends[k] if k < len(ends) else len(line)]
                owned[k] = (_line_reading(command_at)[1] if ends else ()) + _spelled_kinds(command_at) + unread
                if continued and not k:
                    # a `\` at a line's end joins it to this one, so the first command here starts on
                    # those lines: its owner is read from all of them (`"python3" \` then `- <<'PY'`, #2545 review)
                    joined = "".join(part[:-1] for part in continued.split("\n")[:-1]) + command_at
                    owned[k] += _line_reading(joined)[1] + _spelled_kinds(joined)
            kinds = tuple(dict.fromkeys(kinds + owned[k]))
            kinds = tuple(kind for kind in kinds if kind != "data" or len(kinds) == 1)
            for kind in kinds:
                docs.append((kind, "\n".join(lines[i:end]), m.group(4) is None or "\\" in m.group(0)))
            if loose is not None and main == "data" and kinds != ("data",):
                loose.append("\n".join(lines[i:end]))
            if opens is None:
                _QUOTE_PASS["unsure"] = _QUOTE_PASS["unsure"] or True  # `_decide` refuses the command (#2545 review)
            if (keep_code and (main != "data" or (keep_loose and kinds != ("data",)))) or opens is None:
                kept.extend(lines[i:last + 1])
            i = last + 1
        continued = continued + line + "\n" if re.search(r"(?<!\\)(?:\\\\)*\\$", line) else ""
    return "\n".join(kept), docs


def _code_paths(body: str) -> list[str]:
    """Path literals in a script, its full-line comments left out: a comment writes nothing (#1370)."""
    code = "\n".join(ln for ln in body.split("\n") if not ln.lstrip().startswith(("#", "//")))
    return _written_paths(code)


# The calls that only read the file their one literal names (#2177): `open(<p>)` with no mode or a
# reading one whose file is read at once (`.read()`, `.readline()`, `.readlines()`), and `Path(<p>)` or `pathlib.Path(<p>)` asked for its text, its bytes or whether it is
# there. Decided on Python's own parse of the code, never on what a call is named (#2177 review).
_PATH_READS = {"read_text", "read_bytes", "exists", "is_file", "is_dir", "stat"}
_OPEN_READS = {"read", "readline", "readlines"}
_READ_MODES = {"r", "rb", "rt", "br", "tr"}
_OPEN_OPTIONS = {"mode", "encoding", "errors", "newline"}
_READER_NAMES = {"open", "Path", "pathlib"}
# Names that reach or rebind a name at run time, where this reading cannot follow.
_INDIRECT = {"globals", "vars", "locals", "exec", "eval", "compile", "setattr", "getattr", "delattr",
             "__import__", "type", "builtins", "__builtins__", "importlib", "sys"}


def _read_literals(code: str) -> list[str]:
    """The string literals in `code` that a reading call is handed, each as often as it is; none when
    the code does not parse as Python or may give a reader another meaning: a definition, a reader's
    name bound anew (an assignment, a loop, a walrus, an import, a match capture), a store into an
    attribute or an item, a dunder, a star import, or a name that reaches names at run time."""
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return []
    parents: dict[ast.AST, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)) or type(
                node).__name__ in ("Match", "TypeAlias", "ExceptHandler", "Global", "Nonlocal"):
            return []
        if isinstance(node, (ast.Import, ast.ImportFrom)) and any(
                a.name == "*" or a.name.split(".")[0] in _INDIRECT or (a.asname or a.name.split(".")[0]) in _READER_NAMES
                and not (a.asname is None and (a.name == "pathlib" if isinstance(node, ast.Import) else (
                    node.module, a.name) == ("pathlib", "Path"))) for a in node.names):
            return []
        if isinstance(node, ast.Name) and (node.id in _INDIRECT or (
                node.id in _READER_NAMES and not isinstance(node.ctx, ast.Load))):
            return []
        if isinstance(node, (ast.Attribute, ast.Subscript)) and not isinstance(node.ctx, ast.Load):
            return []
        if isinstance(node, ast.Attribute) and (node.attr.startswith("__") or node.attr in _INDIRECT):
            return []
    found: list[str] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)):
            continue
        func, up = node.func, parents.get(node)
        call = parents.get(up) if up is not None else None
        if isinstance(func, ast.Name) and func.id == "open":
            # Only a file read at once: kept in a name or a `with`, or asked for its `.name` or its
            # descriptor, it hands the path on to a write (#2177, extra review).
            modes = node.args[1:] + [k.value for k in node.keywords if k.arg == "mode"]
            reads = len(node.args) <= 2 and all(k.arg in _OPEN_OPTIONS and isinstance(k.value, ast.Constant)
                                                for k in node.keywords) and all(
                isinstance(m, ast.Constant) and m.value in _READ_MODES for m in modes) and isinstance(
                up, ast.Attribute) and up.attr in _OPEN_READS and isinstance(call, ast.Call) and call.func is up
        elif (isinstance(func, ast.Name) and func.id == "Path") or (
                isinstance(func, ast.Attribute) and func.attr == "Path"
                and isinstance(func.value, ast.Name) and func.value.id == "pathlib"):
            reads = len(node.args) == 1 and not node.keywords and isinstance(up, ast.Attribute) and (
                up.attr in _PATH_READS and isinstance(call, ast.Call) and call.func is up)
        else:
            reads = False
        if reads:
            found.append(node.args[0].value)
    return found


def _written_paths(code: str) -> list[str]:
    """The path literals in an interpreter's code it may write: all of them but a path whose every
    occurrence is a literal a reading call is handed. A script that read the installer's text was
    refused as a write to it; a write call, the path handed on to anything else, or code that may
    give a reader another meaning keeps it a write target."""
    read = _read_literals(code)
    return [path for path in _EMBEDDED_PATH_RE.findall(code)
            if not read.count(path) or read.count(path) < code.count(path)]


def _closing_paren(text: str, start: int) -> int:
    """The index of the `)` that closes the `(` at `start`, quotes inside respected."""
    depth, quote = 0, None
    for i in range(start, len(text)):
        ch = text[i]
        if quote:
            quote = None if ch == quote else quote
        elif ch in ("'", '"', "`"):
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return i
    return len(text) - 1


def _substitutions(text: str, heredoc: bool = False) -> list[str]:
    """The commands inside `$(…)`, backticks, `<(…)` and `>(…)`: the shell runs each (#1370).

    Outside single quotes only, where the shell leaves them alone; inside double quotes they run.
    In the body of a heredoc whose delimiter is unquoted (`heredoc`), a quote is plain text, so
    `$(…)` and backticks run wherever they stand, and `<(…)` is text (#1931).
    """
    out: list[str] = []
    quote: str | None = None
    i = 0
    while i < len(text):
        ch = text[i]
        if quote == "'":
            quote = None if ch == "'" else quote
            i += 1
            continue
        if ch == "\\":
            i += 2
            continue
        if heredoc and ch in ("'", '"', "<", ">"):
            pass
        elif ch == "'" and quote is None:
            quote = "'"
        elif ch == '"':
            quote = None if quote == '"' else '"'
        elif ch == "`":
            end = text.find("`", i + 1)
            if end == -1:
                break
            out.append(text[i + 1:end])
            i = end + 1
            continue
        elif text.startswith("$(", i) or (quote is None and text[i:i + 2] in ("<(", ">(")):
            end = _closing_paren(text, i + 1)
            out.append(text[i + 2:end])
            i = end + 1
            continue
        i += 1
    return out


def _split_outside_quotes(text: str) -> list[tuple[str, str]]:
    """(operator before it, segment) for every command in `text`, honouring quotes.

    Operators are `&&`, `||`, `;`, `|`, `|&`, a lone `&` and a newline — but only when they sit
    outside single quotes, double quotes and backticks, and are not escaped. A `>|` is a redirect,
    not a pipe, and `2>&1`, `&>` and `>&2` are redirects, not a background `&`. The commit guard
    cuts a command with this too, so the two hooks read the same segments; what runs inside `$(…)`
    is judged whole by each judge here (`_substitutions`).

    A LONE `&` ENDS A COMMAND (#1370): `sleep 1 & sed -i … <file>` was one segment whose command was
    `sleep`, and the write behind the `&` was never judged. A `|` INSIDE QUOTES IS NO PIPE: `grep -lE
    'a|b' docs/*.md | xargs sed -i …` was split inside the pattern, and the half-quoted producer it
    left could not be read, so a write to docs was refused as one fed from an unknown list.
    """
    out: list[tuple[str, str]] = []
    buf: list[str] = []
    quote: str | None = None
    op = ""
    i = 0
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\" and quote == '"':
                # inside double quotes a backslash takes the next character with it: `"a\\"` ends
                # at its second quote, so the command after it is judged (#2593)
                buf.append(text[i:i + 2])
                i += 2
                continue
            buf.append(ch)
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch == "\\":
            buf.append(text[i:i + 2])
            i += 2
            continue
        if ch in ("'", '"', "`"):
            quote = ch
            buf.append(ch)
            i += 1
            continue
        two = text[i:i + 2]
        if two in ("&&", "||", "|&"):
            out.append((op, "".join(buf)))
            buf, op = [], "|" if two == "|&" else two
            i += 2
            continue
        pipe = ch == "|" and text[i - 1:i] not in (">", "|")
        background = ch == "&" and text[i - 1:i] not in (">", "<") and text[i + 1:i + 2] != ">"
        if ch in ("\n", ";") or pipe or background:
            out.append((op, "".join(buf)))
            buf, op = [], ch
            i += 1
            continue
        buf.append(ch)
        i += 1
    out.append((op, "".join(buf)))
    return out


def _segments(command: str) -> list[str]:
    """The commands in `command`, split as `_split_outside_quotes` splits them."""
    return [s for _, s in _split_outside_quotes(command) if s.strip()]


def _unfolded(segment: str) -> str:
    """`segment` with each backslash-newline joined and each `$'…'` written as the quoted word
    bash reads it as, outside single quotes (#2547): `r\\<newline>m` and `$'rm'` are `rm` to
    bash, and shlex read the first as a word with a newline in it and the second as `$rm`."""
    if "\\\n" not in segment and "$'" not in segment:
        return segment
    out: list[str] = []
    quote: str | None = None
    i = 0
    while i < len(segment):
        ch = segment[i]
        if ch == "\\" and quote != "'":
            if segment[i + 1:i + 2] != "\n":
                out.append(segment[i:i + 2])
            i += 2
            continue
        if quote != "'" and (segment.startswith("$(", i) or ch == "`"):  # its own quotes inside
            opener = "$(" if ch == "$" else "`"
            end = sw._close_paren(segment, i + 1) if ch == "$" else sw._close_backtick(segment, i + 1)
            out.append(opener + _unfolded(segment[i + len(opener):end]) + segment[end:end + 1])
            i = end + 1
            continue
        if quote is None and segment.startswith("$'", i):
            value, i, _ = sw._ansi_c(segment, i + 2)
            out.append(shlex.quote(value.split("\x00", 1)[0]))  # bash ends the word at a NUL
            continue
        if ch in ("'", '"') and quote in (None, ch):
            quote = None if quote else ch
        out.append(ch)
        i += 1
    return "".join(out)


def _redirections_last(segment: str) -> str:
    """`segment` with each redirection outside quotes, its target with it, moved to the end (#2547):
    bash takes one from any place in a command, so `>/dev/null rm x`, `sudo >/dev/null rm x` and
    `rm>/dev/null x` run `rm x`, and the readers took the redirection for the command word. A
    here-string and a heredoc's delimiter move too (`<<<x rm x`); `<(…)` and `>(…)` stay where they
    are, and a target that is one, `$(…)` or a backtick is read to its close."""
    if "<" not in segment and ">" not in segment:
        return segment
    kept: list[str] = []
    moved: list[str] = []
    quote: str | None = None
    i, n = 0, len(segment)
    while i < n:
        ch = segment[i]
        if ch == "\\" and quote != "'":
            kept.append(segment[i:i + 2])
            i += 2
            continue
        if ch == "$" and quote != "'" and segment[i + 1:i + 2] in ("(", "{"):
            end = (sw._close_paren if segment[i + 1] == "(" else sw._close_brace)(segment, i + 1) + 1
            kept.append(segment[i:end])  # a `<` or `>` inside `$(…)` or `${…}` is its own
            i = end
            continue
        if ch in ("'", '"', "`") and quote in (None, ch):
            quote = None if quote else ch
        elif quote is None and segment.startswith(("<(", ">("), i):
            opener = segment[i:i + 2]
            kept.append(opener)
            i += len(opener)
            continue
        elif quote is None and ch in "<>":
            tail = "".join(kept[-64:])  # `2>`, `{fd}>`, `x&>`; an `x` keeps a cut word from `^`
            word = re.search(r"(?:(?:^|(?<=\s))(\d+|\{\w+\})|(?<!\\)(&))?$",
                             "x" + tail[-64:] if len(kept) > 64 or len(tail) > 64 else tail)
            lead = (word[1] or word[2] or "") if word else ""
            drop = len(lead)
            while drop:
                last = kept.pop()
                if len(last) > drop:
                    kept.append(last[:-drop])
                drop = max(0, drop - len(last))
            op = re.match(r"<<<|<<-?|>>|>\||>&|<>|<&|[<>]", segment[i:])[0]
            j = i + len(op)
            while j < n and segment[j] in " \t":
                j += 1
            k, q = j, None
            if segment.startswith(("<(", ">("), j):
                k = sw._close_paren(segment, j + 1) + 1
            while k < n and (q or segment[k] not in " \t\n;|&<>()"):
                if segment[k] == "\\" and q != "'":
                    k += 1
                elif segment[k] == "$" and q != "'" and segment[k + 1:k + 2] in ("(", "{"):
                    k = (sw._close_paren if segment[k + 1] == "(" else sw._close_brace)(segment, k + 1)
                elif segment[k] == "`" and q != "'":
                    k = sw._close_backtick(segment, k + 1)
                elif segment[k] in ("'", '"') and q in (None, segment[k]):
                    q = None if q else segment[k]
                k += 1
            moved.append(lead + op + segment[j:k])
            kept.append(" ")
            i = k
            continue
        kept.append(ch)
        i += 1
    return " ".join(["".join(kept), *moved]) if moved else segment


def _tokens(segment: str) -> list[str]:
    """A segment's words as the shell splits them, with a subshell's `(` taken off the first."""
    segment = _redirections_last(_unfolded(segment))
    try:
        argv = shlex.split(segment, comments=True)
    except ValueError:
        argv = segment.split()
    if argv and argv[0].startswith("(") and argv[0] != "(":
        argv[0] = argv[0].lstrip("(")
    return argv


# A command written out through its aliases may grow by this much; past it, it is refused (#2547).
_ALIAS_CAP = 20_000


# The words before `alias` that leave it the command a segment runs (`builtin alias`, `if alias`).
_ALIAS_LEADS = frozenset({"builtin", "command", "if", "then", "else", "elif", "do", "while", "until", "!",
                          "{", "(", "time", "eval", "--", "case", "function"})


# A character an escape spells (`\x61`, `\141`, `\u0061`), behind any number of backslashes, since a
# string nested in quotes doubles them and a later `$'…'` or printf still reads the character. Bash
# takes at most four hex digits after `\u`.
_ESCAPED_CHAR_RE = re.compile(
    r"(?<!\\)\\+(?:x([0-9a-fA-F]{1,2})|u([0-9a-fA-F]{1,4})|U([0-9a-fA-F]{1,8})|([0-7]{1,3}))")


def _unquoted(text: str) -> str:
    """`text` without the quotes and backslashes that split a word bash reads whole, read twice: as
    written, and with its backslash-newlines joined and each character an escape spells written out,
    at any depth of quoting. Either may be what bash reads, so a test of either refuses (#2547)."""
    strip = {ord(c): None for c in "\\'\""}
    spelled = _ESCAPED_CHAR_RE.sub(
        lambda m: chr(min(int(m[1] or m[2] or m[3], 16), 0x10FFFF) if m[4] is None else int(m[4], 8)),
        re.sub(r"\\+\n", "", text))
    return text.translate(strip) + "\n" + spelled.translate(strip)


def _unquoted_lower(text: str) -> str:
    """`_unquoted(text)`, lowered."""
    return _unquoted(text).lower()


# The commands that set a variable a name built from `$` may make BASH_ALIASES (#2547 review).
_SETS_A_NAME = frozenset({"declare", "typeset", "local", "export", "readonly", "printf", "read",
                          "mapfile", "readarray"})


def _built_name(words: list[str]) -> bool:
    """Whether a segment's command word, or a name it sets, is built from `$` or a backtick, or is
    a nameref: `${a}as e=eval`, `declare -n r=BASH_$n`, `printf -v "BASH_$n[e]" eval` (#2547)."""
    while words and (words[0] in _ALIAS_LEADS or re.fullmatch(r"\w+=.*", words[0], re.S)):
        if words[0] == "case":  # its subject is no command; the one after its first `pattern)` is
            rest = words[words.index("in") + 1:] if "in" in words else []
            at = next((i for i, w in enumerate(rest) if ")" in w), len(rest))
            words = [w for w in [*(w.split(")", 1)[1] for w in rest[at:at + 1]), *rest[at + 1:]]
                     if w]  # what follows its `)`, glued too: `x)${a}as`
            continue
        words = words[1:]
    if words and ")" in words[0] and not any(c in words[0].split(")", 1)[0] for c in "$`"):
        words = [w for w in [words[0].split(")", 1)[1], *words[1:]] if w]  # a `pattern)` of a case
        return _built_name(words)
    if not words:
        return False
    command, rest = words[0], words[1:]
    if command in ("declare", "typeset", "local") and any(re.fullmatch(r"-\w*n\w*", w) for w in rest):
        return True  # a nameref: `declare -n r=BASH_$n`
    if command == "printf":  # only the name after -v is set
        rest = [w[2:] or after for w, after in zip(rest, [*rest[1:], ""], strict=True)
                if w.startswith("-v")]
    elif command not in _SETS_A_NAME:
        rest = []
    return any(c in command for c in "$`") or any(
        c in re.split(r"[=\[]", w, maxsplit=1)[0] for w in rest for c in "$`")


def _aliases_defined(text: str, defined: dict[str, str], depth: int = 0, built: bool = False,
                     git: bool = True) -> None:
    """Add each alias `text` defines to `defined`, in a quoted word too: `eval 'alias e=eval'`. One
    whose name is in a variable or a substitution (`alias "$x"`) is unread, and refused (#2547);
    so, where the line may turn aliases on (`built`), is a command word or a name it sets built
    from `$`. A message to `git` is no code, unless the line makes `git` a function or an alias
    (`git` False)."""
    for words in map(_tokens, _segments(text)):
        if built and _built_name(words):
            raise ValueError("a command or a name built from $ where aliases may be on")
        # The code handed to a POSIX shell by `-c` runs where aliases are on; only that code does.
        posix = {_posix_code(words[at + 1:]) for at, w in enumerate(words)
                 if re.fullmatch(r"(?:da|a|k|mk|z)?sh", w.rsplit("/", 1)[-1])} - {None}
        command = next((w for w in words if not re.fullmatch(r"\w+=.*", w, re.S)), "")
        for at in (i for i, word in enumerate(words) if word == "alias"):
            head = next((w for w in words[:at] if not re.fullmatch(r"\w+=.*", w)), None)
            led = head is None or head in _ALIAS_LEADS or not re.fullmatch(r"[\w.+/-]+", head)
            for word in words[at + 1:]:  # a lead such as `f()` or `1)` is no word, so it leads too
                name, eq, value = word.partition("=")
                if led and any(c in name for c in "$`{*?["):  # `alias {e,f}=eval` names two
                    raise ValueError("an alias whose definition this guard cannot read")
                if eq and name and not any(c.isspace() for c in name):
                    defined[name] = value
        for before, word in zip(["", *words], words, strict=False):
            as_code = built or word in posix
            if as_code and git and command.rsplit("/", 1)[-1] == "git" and before in ("-m", "-am", "--message"):
                as_code = False  # a message is no code; what it runs in `$(…)` or backticks is
                for ran in re.findall(r"\$\((.*)\)|`(.*)`", word, re.S):
                    _aliases_defined(ran[0] or ran[1], defined, depth + 1, True, git)
            word = word.partition("=")[2] if re.fullmatch(r"\w+=.*", word, re.S) else word
            if not any(c.isspace() or c in ";&|" for c in word) and word not in posix:
                continue
            inner = re.fullmatch(r"\$\((.*)\)|`(.*)`", word, re.S)  # `x="$(id -u)"` runs `id -u`
            word = next(g for g in inner.groups() if g is not None) if inner else word
            if depth < 2:
                code, docs = _heredocs(word, keep_code=True, keep_loose=True)
                runs = any(not quoted and any(c in body for c in "$`") for _kind, body, quoted in docs)
                _aliases_defined(word if runs else code, defined, depth + 1, as_code, git)
            elif "alias" in _unquoted_lower(word) or as_code and any(c in word for c in "$`"):
                raise ValueError("an alias nested deeper than this guard reads")


# Where aliases may be on, so a name built from `$` may define one without the word `alias`: turned
# on (a `shopt` of any but the glob options below, BASHOPTS), POSIX mode (`set -o posix`,
# POSIXLY_CORRECT by any spelling of its tail, SHELLOPTS, the word each `o` of `set -ob` or `bash -oo`
# takes, in a variable too, a value naming posix, a variable whose name the line builds: `export
# ${a}${b}=1`, `printf -v $v`, a nameref), a POSIX shell or one that keeps them on (dash, ksh, zsh)
# reading its stdin (`| sh`), an
# interactive shell (`bash -i`) (#2547 security review). The code such a shell takes by `-c` is
# read on its own (`_posix_code`).
_ALIASES_MAY_BE_ON = re.compile(
    r"expand_aliases|bashopts|shellopts|posixly_|_correct\b|--posix|-[a-z]*o\s*posix|\w=\S*posix"
    r"|(?<![\w.-])(?:export|declare|typeset|readonly|local)\s+(?:[-+]\w+\s+)*"
    r"[^\s=]*(?:\$[\w{(]|`[^`\n]*`\S*=)"
    r"|(?<![\w.-])(?:declare|typeset|local)\s+-\w*n"
    r"|(?<![\w.-])env\s+(?:-\S+\s+)*(?:[^\s=$`]+=\S*\s+)*[^\s=]*[$`][\w{(][^\s=]*="
    r"|(?<![\w.-])printf\s+-v\s*[^\s=]*[$`][\w{(]")
_SHOPT_KEEPS_ALIASES_OFF = frozenset({"-s", "-u", "-q", "nullglob", "extglob", "globstar", "dotglob",
                                      "nocaseglob", "failglob", "lastpipe", "inherit_errexit"})


def _posix_code(words: list[str]) -> str | None:
    """The word a POSIX shell's `-c` runs, from the words after the shell: `sh -ec 'code'`."""
    runs, rest = False, iter(words)
    for word in rest:
        if re.fullmatch(r"[-+]\w+", word):  # each `o` takes a word: `-o posix`, `-co vi`, `-oo a b`
            runs = runs or word[0] == "-" and "c" in word
            for _ in range(word.count("o")):
                next(rest, None)
        elif word not in ("-", "--") and not re.fullmatch(r"--\w[\w-]*", word):
            return word if runs else None
    return None


def _literal(word: str) -> str:
    """`word` without its expansions, innermost first: the `/` of `${v/a/-o}` or `$(cd /; …)` is
    no path. A `${` runs to the word's last `}`, since an escaped or quoted one (`${x/\\}/}`) ends
    nothing and the quotes are gone by now."""
    while (bare := re.sub(r"\$\{.*\}|\$?\([^()]*\)|`[^`]*`", "", word)) != word:
        word = bare
    return word


def _may_spell_posix(word: str) -> bool:
    """Whether `word` names posix, or is built of parameters with only its letters beside them:
    `pos${z}ix`, `"pos$2"`, `"$2$3"ix`, `$2$3`, `posi{x,}`, a glob such as `pos?x`, `posi[x]`, `p*`,
    `posi[[:lower:]]`, `@(p)osix` or an alternative that brings its own letter (`pos{i,q}x`, `pos!(a)ix`)
    -- but not one parameter or glob alone (`"$2"`, `"$@"`, `*`)."""
    parts = re.sub(r"\$(?:\{[^}]*\}|\([^)]*\)|[0-9@*#?!$-]|[a-z_]\w*)|`[^`]*`|\[[^]]*\]|\{[^}]*\}"
                   r"|[?*+@!]\([^)]*\)?|[?*]", "\0",  # an extglob the line's `|` cut: `pos@(i`
                   re.sub("[\"'\\\\]", "", word))
    letters = re.sub(r"[{},\0\[\]()|@!+^:]", "", parts)  # a class's `]`, an extglob's `@(…)`
    return ("posix" in word + letters or parts.count("\0") > 1
            or "\0" in parts and bool(letters) and set(letters) <= set("posix"))


def _shell_turns_aliases_on(shell: str, rest: str) -> bool:
    """Whether `bash` with the options in `rest` is interactive, or a POSIX `shell` reads stdin."""
    words, on = iter(rest.split()), r"--interactive|-[a-z]*i[a-z]*" if shell == "bash" else r"<.*|-[a-z]*s[a-z]*"
    for word in words:
        if re.fullmatch(on, word, re.S):
            return True
        if re.fullmatch(r"--rcfile|--init-file", word):
            next(words, None)
        elif re.fullmatch(r"[-+][a-z]+", word):
            for _ in range(word.count("o")):  # each `o` takes a word: `-o vi`, `-io vi`, `-oo a b`
                next(words, None)
            if word[0] == "-" and "c" in word:
                return False  # the code of `-c`, which `_posix_code` reads
        elif re.fullmatch(r"[-+][a-z]*[$`].*", word, re.S):
            return True  # an option it cannot read: `sh -$x`
        elif re.search(r"[$`][\w{(@*]", word) and "/" not in _literal(word) and any(
                _may_spell_posix(w) or re.search(r"[*?[{(]", w) for w in words):
            return True  # a word it cannot read before one that may spell posix: `"$x" pos${z}ix`,
            # or a glob or alternative whose nesting or quoting it does not follow, `pos{{i,q},r}x`;
            # a path (`"$ROOT/x.sh"`) is the script, and no option
        elif word not in ("-", "--") and not re.fullmatch(r"--[a-z][a-z-]*", word):
            return False  # a script it runs; `-` and `--` only end the options
    return shell != "bash"


def _first_words(rest: str, count: int) -> list[str]:
    """The first `count` words of `rest` where `;`, `&`, `|` and a newline part words too: from its
    start where that holds one word more, which ends the last of them, else from all of it (#2682)."""
    for text in (rest[:4096], rest):
        words = re.sub(r"[;&|\n]", " ", text).split()
        if len(words) > count or text is rest:
            return words[:count]
    return []


def _aliases_may_be_on(plain: str) -> bool:
    """Whether the lowered line `plain` may turn aliases on (`_ALIASES_MAY_BE_ON`)."""
    if _ALIASES_MAY_BE_ON.search(plain) or any(
            _shell_turns_aliases_on(m[1], m[2])
            for m in re.finditer(r"(?<![\w.-])(bash|(?:da|a|k|mk|z)?sh)\b(?=([^;&|\n)]*))", plain)):
        return True
    # A substitution is one word it cannot read, whatever it holds: `set "$(echo /; echo -o)" posix`.
    flat = plain
    while (bare := re.sub(r"\$\([^()]*\)|`[^`]*`", "${_}", flat)) != flat:
        flat = bare
    for m in re.finditer(r"(?<![\w.-])(?:set|bash|(?:da|a|k|mk|z)?sh)\b(?=([^;&|\n]*))", flat):
        seg, owed = m[1].split(), 0
        if m[0] == "set":
            # a `;`, `|`, `&` or newline `set` was handed quoted or escaped stands bare in `plain`, so
            # `set -o";" posix` reads `set -o; posix` here: the words its last option still takes,
            # or the one after a last word it cannot read, come from past it
            for word in seg:
                lead = None if owed else re.match(r"--[a-z][a-z-]*|[-+][a-z]+", word)
                owed = lead[0].count("o") if lead else max(owed - 1, 0)
            if not owed and seg and re.search(r"[$`]", seg[-1]):
                owed = 1
            if owed:  # the rest of the line read once per `set` that is owed a word, not per `set` (#2682)
                rest = flat[m.end(1):]
                if m[1][-1:].strip():  # the word goes on past it: `-o";x" posix`
                    rest = re.sub(r"^[^ \t]*", "", rest)
                seg += _first_words(rest, owed)
        words = iter(seg)
        for word in words:  # each `o` of its options takes a word: `-ob posix`, `-oo pipefail "$o"`
            if re.fullmatch(r"[-+][a-z]*[$`][\w{(@*].*", word, re.S):
                return True  # an option it cannot read: `set -$f posix`
            if re.search(r"[$`][\w{(@*]|[*?[{]|[+@!]\(", word) and (
                    "/" not in _literal(word) or m[0] == "set" or re.search(r"(?<![$\\]){", word)) and (any(
                    _may_spell_posix(w) or "${_}" in w or re.search(r"[*?[{(]", w) for w in words)
                    or "-" in word and "o" in word
                    or re.match(r"[-+{[?*@!]", re.sub("[\"'\\\\]", "", word))):
                return True  # a word it cannot read before one that may spell posix: `"$1" "$2$3"ix`,
                # `$(printf -o) $(echo posix)`, a glob or alternative it does not follow: `pos{i,\}q}x`;
                # a glob or brace may be the option itself: `{-o,} posix`, `-? posix`, `bash -{i,}c`,
                # `@(-o) posix`; a brace holding `/` is no path: `{-o,posix,/}`, nor is a `set` word
            # `set` takes its letters before it stops at junk: `set -o/ posix` turns posix on
            lead = re.match(r"--[a-z][a-z-]*|[-+][a-z]+", re.sub("[\"'\\\\]", "", word))
            if not lead or lead[0] != word and m[0] != "set":
                break
            taken = [next(words, "") for _ in range(lead[0].count("o"))]
            if any(_may_spell_posix(w) or re.search(r"[$`*?[{(]", w) for w in taken):
                return True
    return any(  # a bare `shopt` lists; `s=shopt` and `echo shopt` name no option it keeps
        not m[2].split() and m[1] is None or set(m[2].split()) - _SHOPT_KEEPS_ALIASES_OFF
        for m in re.finditer(r"(?:(^|[;&|(\n])[ \t]*)?\bshopt\b([^;&|\n]*)", plain, re.M))


def _aliases_written_out(command: str, stripped: bool = False) -> str | None:
    """`command` with each alias it defines (`alias e=eval`, `builtin alias …`, in a quoted word)
    written out wherever its name stands as a word, through the others it names; None when it
    defines none (#2547). Bash expands an alias only under `expand_aliases`, so the caller judges
    this beside the command itself: without it `alias rm=true; rm x` runs the real rm."""
    code, docs = (command, []) if stripped else _heredocs(command, keep_code=True, keep_loose=True)
    if code != command and _aliases_written_out(code, stripped=True) is None and all(
            quoted or not any(c in body for c in "$`") for _kind, body, quoted in docs):
        return None  # a data heredoc's lines are no commands: a message naming `alias` defines none,
        # but an unquoted one runs the `$(…)` and backticks in it, and an alias they define
        # (#2547 security review); stripped once, since the opener it keeps may pair anew
    unquoted = _unquoted(_unfolded(command))
    plain = unquoted.lower()
    built = _aliases_may_be_on(plain)
    if "alias" not in plain and not built and not re.search(
            r"(?<![\w.-])(?:da|a|k|mk|z)?sh\b[^;&|\n]*\s-\w*c", plain):
        return None  # no alias, and no POSIX shell whose `-c` code `_aliases_defined` reads
    if re.search(r"(?<!\.)bash_aliases", plain):  # `declare -u v=bash_aliases`; not ~/.bash_aliases
        raise ValueError("an alias set through BASH_ALIASES, which this guard does not read")
    command = _unfolded(command)  # `e\<newline> rm x` runs `e rm x`
    defined: dict[str, str] = {}
    _aliases_defined(command, defined, built=built,  # a `git` the line may make another program
                     git=not re.search(r"function\s+git\b|\bgit\s*\(\s*\)|\bgit=|(?<![\w.-])"
                                       r"(?:path=|hash\s)", plain))
    if not defined:
        return None
    named = "|".join(map(re.escape, sorted(defined, key=len, reverse=True)))
    spot = re.compile(rf"(?<![^\s;&|(){{}}!<>'\"`])({named})(?![^\s;&|()<>'\"`])")

    def written(text: str, seen: frozenset[str]) -> str:
        out = spot.sub(lambda m: m[0] if m[0] in seen else written(defined[m[0]], seen | {m[0]}),
                       text)
        if len(out) > len(command) + _ALIAS_CAP:
            raise ValueError("a command too long to read through its aliases")
        return out

    return written(command, frozenset())


def _with_aliases(text: str) -> list[str]:
    """`text`, and `text` as its aliases write it out when they change it: either may be what bash
    runs, so a refusal of either refuses (#2547)."""
    out = _aliases_written_out(text)
    return [text] if out in (None, text) else [text, out]


# How deep a command handed over as a string (`eval`, `bash -c`, `$(…)`) is followed. In a script a
# function calls the next, and past this the call refuses too (#2228 final review: it refused nothing
# there); the installer calls nine deep, the update script six, so a script is followed sixteen deep,
# within the readings its scripts are given.
_MAX_DEPTH = 4
_MAX_DEPTH_IN_SCRIPT = 16


def _command_string(argv: list[str]) -> str | None:
    """The command a word hands to a shell as a string — `eval …`, `bash -c '…'` — or None (#1370)."""
    if not argv:
        return None
    name = os.path.basename(argv[0])
    if name == "eval":
        return " ".join(argv[2:] if argv[1:2] == ["--"] else argv[1:])  # past its `--` (#2547)
    if name == "trap":  # the command a signal runs later (#2177)
        return sw.trap_command(argv[1:])
    if name in ("mapfile", "readarray"):  # the command run for each line it reads (#2228)
        return sw.mapfile_callback(argv[1:])
    if re.fullmatch(_SHELLS, name):
        from ask_before_push import _shell_c_string

        return _shell_c_string(argv[1:])  # its options read as bash reads them (#2228)
    return None


def _cd(argv: list[str], cwd: str, known: bool, assigned: dict[str, list[str]],
        chained: bool) -> tuple[str, bool]:
    """Where `cd`, `pushd` or `popd` leaves the shell, and whether this guard can know it (#1370).

    A DIRECTORY IT CANNOT RESOLVE IS AN UNKNOWN ONE. `cd "$X"` moved the guard to `<root>/$X`, a
    directory that does not exist, and a relative path after it matched nothing there. The shell is
    somewhere this hook cannot see, so the path is judged as it is when no `cd` came at all: as if the
    shell stood in this checkout, at the root or below it. So is `cd -`, `popd`, and a `cd` to a
    literal directory that does not exist when a `;` rather than `&&` runs the next command anyway.
    A literal absolute directory is KNOWN: after `cd /tmp` a relative path is /tmp's.
    """
    words = [a for a in argv[1:] if not a.startswith("-") or a == "-"]
    if argv[0] == "popd" or (argv[0] == "pushd" and not words):
        return _ROOT, False
    if not words:
        return os.path.expanduser("~"), True
    values = _substituted(words[0], assigned)
    if len(values) != 1 or values[0] == "-" or values[0].startswith("+") or _UNRESOLVED_RE.search(values[0]):
        return _ROOT, False
    value = os.path.expanduser(values[0])
    path = os.path.normpath(value if value.startswith("/") else os.path.join(cwd, value))
    sure = known or value.startswith("/")
    if sure and not chained and not os.path.isdir(path):
        return _ROOT, False  # the cd fails, and the command after the `;` runs where the shell was
    return path, sure


# ── The second question: does this command throw away work it does not name? ──────────────────
#
# THE GUARD WAS PATH-SHAPED AND THEREFORE UPSIDE DOWN. Everything above asks "does this command
# name a protected file?", so a command that overwrites ONE guarded file is refused and a command
# that overwrites ALL of them is not: `.` matches no rule and `git reset --hard` has no path
# argument at all. Measured on fifteen forms, one was refused and it was the narrowest.
#
# So this asks the other question — the one about the outcome. A `checkout`, a `restore`, a
# `reset --hard` or a `clean -f` that reaches files it does not name is refused WHEN THERE IS
# SOMETHING TO LOSE, and waved through when it is a no-op, because a guard that fires on a no-op is
# noise. `git status` is what makes that an answer rather than a guess.
#
# A CLEAN TREE IS NOT ALWAYS A NO-OP (#1370). This used to wave every one of them through on a clean
# tree, and a test locked that in. But `git checkout <ref> -- .`, `git restore --source=<ref> .` and
# `git reset --hard <ref>` rewrite the tree to that ref — every file the command did not name — and
# reset moves the branch with it. So a discard that names a ref is at risk on a clean tree too,
# unless the ref IS the commit HEAD holds; `git rev-parse` answers that, and a ref it cannot resolve
# counts as another commit.
#
# Deliberately NOT here: a checkout of one NAMED file (that is the path rule's job above), a branch
# switch (git refuses one that would overwrite work), and `git stash`, which saves rather than
# discards. Nor a branch RESET (`checkout -B`, `switch -C`, `branch -f`): the same words create a
# new branch at a ref, which is routine, and telling the two apart needs the branch list. Nor
# `update-ref` (the reflog keeps the old value) or `reset --keep`/`--merge` (both refuse to lose a
# change).
#
# THE SECOND ROUND (#1370): a glob or a magic pathspec (`'*.py'`, `':/*.py'`, `':!docs'`) names no
# file either; `checkout-index -a -f` and `read-tree -u --reset` are the same discard in plumbing;
# and a discard handed over as a string (`bash -c '…'`, `eval …`) or run inside `$(…)` is judged as
# the command it is.
#
# THE THIRD ROUND (#1931). `-f` is not what makes a clean delete: `clean.requireForce=false` — in a
# `-c`, in the environment's `GIT_CONFIG_*`, in a config file — drops the need for it, so every clean
# without `-n` counts as one. `-e '!…'` takes a name off the ignore list, which reaches the ignored
# files as `-x` does. An alias is read (from the command or the config, never run) and judged as what
# it expands to. And `git apply -R` reverses changes in the tree: every uncommitted one when the patch
# comes from `git diff`, the files it names when it is a patch file this can read. Git takes a long
# option by any prefix only it starts with (`--rev`, `--h`, `--f`), so the flags that decide a
# discard are read that way, against the subcommand's own long options.
#
# THE FOURTH ROUND (#1943). The command is read by the reader the guards share (`_shell_words`), as
# bash runs it: a line continuation, `$'…'`, a redirection before the subcommand, git by its exec
# path, a subcommand in a variable, a function or a `--config-env` alias. A subcommand it cannot read
# reaches every change in the tree. `--git-dir`/`--work-tree` and `GIT_DIR`/`GIT_WORK_TREE` name the
# tree that is judged (a variable set elsewhere in the line than the command's own prefix may not reach
# git, so the tree it stands in is judged too); flags combine (`-qf`) and long ones abbreviate (`--exc`);
# `--pathspec-from-file` names no file on the line; and a `git stash` earlier in the same command puts
# the tree's work in the stash a `drop` or `clear` then deletes. Since #2177 a trap's command, the
# string `env -S` splits, a here-string a shell runs, `${IFS}` and an array count as commands, and a
# `GIT_CONFIG_KEY_<n>` alias only where git receives it; so does what `xargs`, `find -exec`, `watch`,
# `coproc` and `time -p` run, in the tree `env -C`/`sudo -D` and the variables `env`/`sudo` give it,
# and a stash filled in a string or a script the command runs and dropped outside it. Since #2228 an
# `eval` or a shell's `-c` of text it cannot read, a script run by its path, a make recipe and an npm
# script, a write before a run (in a loop, a curl cluster, a git pull), a `mapfile -C` callback, a
# word IFS splits and a value arithmetic evaluates count too, judged in the tree the shell stands in.

_BRANCH_FLAGS = {"-b", "-B", "--orphan", "--detach", "--track", "-t"}
_STATUS_UNAVAILABLE = "<git status unavailable>"
_TREE_UNKNOWN = "<a directory or repository this guard cannot read>"  # past a `cd` subshell, say (#2434)
_SWITCH_LONG = ("--detach", "--track", "--no-track", "--force", "--orphan", "--overwrite-ignore",
                "--no-overwrite-ignore", "--ignore-other-worktrees", "--quiet", "--recurse-submodules",
                "--no-recurse-submodules", "--progress", "--no-progress", "--merge", "--conflict", "--guess",
                "--no-guess")
_LONG_OPTIONS = {
    "apply": ("--exclude", "--include", "--no-add", "--stat", "--numstat", "--summary", "--check",
              "--index", "--intent-to-add", "--cached", "--apply", "--3way", "--ours", "--theirs",
              "--union", "--build-fake-ancestor", "--whitespace", "--ignore-space-change",
              "--ignore-whitespace", "--reverse", "--unidiff-zero", "--reject", "--allow-overlap",
              "--verbose", "--quiet", "--recount", "--directory", "--allow-empty", "--unsafe-paths",
              "--allow-binary-replacement", "--binary", "--inaccurate-eof"),
    "reset": ("--quiet", "--no-quiet", "--mixed", "--soft", "--hard", "--merge", "--keep", "--refresh",
              "--no-refresh", "--recurse-submodules", "--no-recurse-submodules", "--patch",
              "--intent-to-add", "--pathspec-from-file", "--pathspec-file-nul"),
    "checkout": (*_SWITCH_LONG, "--overlay", "--no-overlay", "--ours", "--theirs", "--patch",
                 "--ignore-skip-worktree-bits", "--pathspec-from-file", "--pathspec-file-nul"),
    "switch": (*_SWITCH_LONG, "--create", "--force-create", "--discard-changes"),
    "restore": ("--source", "--patch", "--worktree", "--staged", "--quiet", "--progress", "--no-progress",
                "--ours", "--theirs", "--merge", "--conflict", "--ignore-unmerged",
                "--ignore-skip-worktree-bits", "--recurse-submodules", "--no-recurse-submodules",
                "--overlay", "--no-overlay", "--pathspec-from-file", "--pathspec-file-nul", "--unified",
                "--inter-hunk-context"),
    "clean": ("--dry-run", "--force", "--interactive", "--quiet", "--exclude"),
    "stash": ("--patch", "--staged", "--keep-index", "--no-keep-index", "--include-untracked",
              "--no-include-untracked", "--all", "--quiet", "--message", "--pathspec-from-file",
              "--pathspec-file-nul"),
}
# The short options of a subcommand that take a value, which ends a flag cluster (`-qb new`).
_SHORT_VALUES = {"checkout": "bB", "switch": "cC", "restore": "sU", "clean": "e"}
# A discard whose subcommand this guard cannot read (#1943): any change in the tree may be its, an
# ignored file included. And the tree a `cd` to a directory it cannot read leaves the command in: its
# status cannot be asked.
_UNREAD_KIND = "a subcommand it cannot read"
_UNKNOWN_TREE = "<a directory this guard cannot read>"


def _spells(arg: str, name: str, sub: str) -> bool:
    """Whether `arg` is `git <sub>`'s long option `name`: whole, or a prefix, one letter included,
    that no other of its own starts with (git reads `--h` as `--hard` to reset, never as help)."""
    word = arg.split("=", 1)[0]
    if word == name:
        return True
    return len(word) > 2 and word.startswith("--") and name.startswith(word) and [
        o for o in _LONG_OPTIONS[sub] if o.startswith(word)] == [name]


def _clean_kind(args: list[str]) -> str | None:
    """What `git clean <args>` deletes: None for a dry run or help, else `clean -X`, `clean -x` (the
    ignored files too: `-x`, or an `-e`/`--exclude` that starts with `!`) or `clean -f` (#1931)."""
    letters, negated, i = "", False, 0
    while i < len(args) and args[i] != "--":
        a, value = args[i], None
        if a == "-e" or (a.startswith("--") and "=" not in a and _spells(a, "--exclude", "clean")):
            value, i = (args[i + 1] if i + 1 < len(args) else ""), i + 1
        elif a.startswith("--") and _spells(a, "--exclude", "clean"):
            value = a.split("=", 1)[1]  # `--exclude=…`, or a prefix of it (`--exc=…`, #1943)
        elif a.startswith("--"):
            letters += "h" if a == "--help" else "n" if _spells(a, "--dry-run", "clean") else ""
        elif a.startswith("-"):
            # A cluster is read left to right: an `e` takes the rest of the word, or the next one.
            before, e, after = a[1:].partition("e")
            letters += before
            if e:
                value = after
                if not after:
                    value, i = (args[i + 1] if i + 1 < len(args) else ""), i + 1
        negated = negated or (value or "").startswith("!")
        i += 1
    if "n" in letters or "h" in letters:
        return None
    if "X" in letters:
        return "clean -X"
    return "clean -x" if "x" in letters or negated else "clean -f"


def _reverses(args: list[str]) -> bool:
    """Whether `git apply <args>` reverses a patch in the tree: `-R`/`--reverse`, and not a
    `--check` or a summary (`--stat`, `--numstat`, `--summary`) without `--apply` (#1931)."""
    reverse = any(_spells(a, "--reverse", "apply") for a in args) or any(
        a.startswith("-") and not a.startswith("--") and "R" in a[1:].split("p")[0].split("C")[0]
        for a in args
    )
    reads_only = any(_spells(a, "--check", "apply") for a in args) or (
        any(_spells(a, o, "apply") for a in args for o in ("--stat", "--numstat", "--summary"))
        and not any(_spells(a, "--apply", "apply") for a in args)
    )
    return reverse and not reads_only


def _patch_paths(args: list[str], tree: str) -> set[str] | None:
    """The files a reversed patch rewrites, read from its patch files; None when they cannot be
    known — a patch on stdin, a file it cannot read, or an option that moves or filters its paths."""
    args = _drop_redirects(args)
    moves = ("--directory", "--include", "--exclude", "--build-fake-ancestor")
    if any(any(_spells(a, o, "apply") for o in moves) or (a.startswith("-p") and a != "-p1") for a in args):
        return None
    files = [a for a in args if not a.startswith("-")]
    if not files:
        return None
    paths: set[str] = set()
    for name in files:
        try:
            with open(os.path.join(tree, os.path.expanduser(name)), encoding="utf-8",
                      errors="replace") as patch:
                named = _patch_names(patch.read(_COPY_LIMIT))
        except OSError:
            return None
        if named is None:
            return None
        paths |= named
    return paths or None


_QUOTED_NAME_RE = re.compile(r'"(?:[^"\\]|\\.)*"')
_HUNK_RE = re.compile(r"^@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@")
_C_ESCAPES = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13}


def _c_unquoted(name: str) -> str:
    """A path as git writes it in a patch or a status line — C-quoted, with octal bytes, when it
    holds an odd character — as the file name it stands for (#1931 review)."""
    if not _QUOTED_NAME_RE.fullmatch(name):
        return name
    raw = bytearray()
    for m in re.finditer(r"\\([0-7]{3}|.)|([^\\]+)", name[1:-1], re.S):
        escape, plain = m.groups()
        if plain is not None:
            raw += plain.encode()
        elif len(escape) == 3:
            raw.append(int(escape, 8) & 0xFF)
        else:
            raw.append(_C_ESCAPES.get(escape, ord(escape[0]) & 0xFF))
    return raw.decode("utf-8", errors="replace")


def _patch_names(text: str) -> set[str] | None:
    """The files a patch's headers name, with `-p1` taken off as git takes it; None when a header
    does not read cleanly. A name runs to a tab or the end of its line, or is C-quoted; a hunk's
    lines are counted past, so a removed line that reads `--- a/x` names nothing (#1931 review)."""
    names: set[str] = set()
    old = new = 0
    for line in text.split("\n"):
        line = line.rstrip("\r")
        if old > 0 or new > 0:
            if line[:1] in (" ", "", "-", "+", "\\"):
                old -= line[:1] in (" ", "", "-")
                new -= line[:1] in (" ", "", "+")
                continue
            old = new = 0
        hunk = _HUNK_RE.match(line)
        if hunk:
            old, new = int(hunk.group(1) or 1), int(hunk.group(2) or 1)
            continue
        if line.startswith("diff --git "):
            rest = line[len("diff --git "):]
            pair = re.fullmatch(r'("(?:[^"\\]|\\.)*"|\S+) ("(?:[^"\\]|\\.)*"|\S+)', rest)
            # Unquoted names with a space: git reads them as one name twice, `a/N b/N`.
            half = (len(rest) - 1) // 2
            parts = list(pair.groups()) if pair else [rest[:half], rest[half + 1:]]
            if not pair and (rest[half:half + 1] != " "
                             or parts[0].split("/", 1)[-1] != parts[1].split("/", 1)[-1]):
                return None
        elif line.startswith(("--- ", "+++ ")):
            quoted = _QUOTED_NAME_RE.match(line[4:])
            parts = [quoted.group(0) if quoted else line[4:].split("\t", 1)[0]]
        elif line.startswith(("rename from ", "rename to ", "copy from ", "copy to ")):
            names.add(_c_unquoted(line.split(" ", 2)[2]))  # written whole, with no prefix
            continue
        else:
            continue
        for part in (_c_unquoted(p) for p in parts):
            if part == "/dev/null":
                continue
            if "/" not in part:
                return None
            names.add(part.split("/", 1)[1])
    return names


def _pathspec_magic(token: str) -> tuple[set[str], str]:
    """(the magic words of a `:`-pathspec, the path after them): `:/x`, `:!x`, `:(glob,top)x`."""
    body = token[1:]
    if body.startswith("("):
        end = body.find(")")
        if end == -1:
            return set(), ""
        return {w.split(":", 1)[0].strip() for w in body[1:end].split(",")}, body[end + 1:]
    magic: set[str] = set()
    while body[:1] in {"/", "!", "^"} and body:
        magic.add("top" if body[0] == "/" else "exclude")
        body = body[1:]
    return magic, body[1:] if body.startswith(":") else body


def _is_unnamed_scope(token: str) -> bool:
    """A pathspec that reaches files it does not name: `.`, a trailing slash, a directory, a glob, or
    a magic pathspec that is one of those or excludes (#1370)."""
    if token in {".", "./", "..", "*", "./*"} or token.endswith("/"):
        return True
    literal = False
    if token.startswith(":"):
        magic, token = _pathspec_magic(token)
        if "exclude" in magic or not token:
            return True  # an exclusion reaches everything else; `:/` alone is the whole tree
        literal = "literal" in magic
    if not literal and re.search(r"[*?\[]", token) and not os.path.isfile(os.path.join(_ROOT, token)):
        return True
    resolved = _norm(token, _ROOT)
    if resolved is None:
        return False
    return os.path.isdir(os.path.join(_ROOT, resolved))


def _letters(flags: list[str], sub: str) -> str:
    """The short options in `flags`, each cluster read left to right up to a letter that takes a
    value (`-qf` is `-q -f`, `-qb f` names a branch `f`)."""
    out = ""
    for flag in flags:
        for letter in flag[1:] if not flag.startswith("--") else "":
            out += letter
            if letter in _SHORT_VALUES.get(sub, ""):
                break
    return out


# An argument this guard cannot read where it decides what a subcommand throws away — a flag, a
# pathspec, a stash's action (#1943 review): `git reset $(echo --hard)` and `git checkout -- $(echo .)`
# were read as harmless words. It is judged as the worst it may be: every change but the ignored files
# for reset, checkout, restore and switch, what `clean -x` takes for a clean, the stash for a stash.
_UNREAD_ARG = "an argument it cannot read"
_NAMES_A_BRANCH = {"checkout": ("-b", "-B", "--orphan"),
                   "switch": ("-c", "-C", "--create", "--force-create", "--orphan")}


def _unread_argument(sub: str, args: list[str]) -> str | None:
    """The discard `git <sub> <args>` may be when an argument it cannot read stands where it decides,
    or None. The name a branch-creating option takes decides nothing, nor a stash's words after its
    action, nor anything beside a clean's dry run."""
    if sub == "stash":
        action = next((a for a in args if not a.startswith("-")), None)
        return "stash (an action it cannot read)" if isinstance(action, sw.Unread) else None
    if sub not in ("reset", "checkout", "restore", "switch", "clean"):
        return None
    named = _NAMES_A_BRANCH.get(sub, ())
    if not any(isinstance(a, sw.Unread) and not (k and args[k - 1] in named) for k, a in enumerate(args)):
        return None
    if sub == "clean":
        return "clean -x" if _clean_kind([a for a in args if not isinstance(a, sw.Unread)]) else None
    return _UNREAD_ARG


def _discard_kind(argv: list[str]) -> str | None:
    """What this argv throws away, named by its shape. None when it discards nothing."""
    argv = _unwrap(argv)
    if len(argv) < 2 or os.path.basename(argv[0]) != "git":
        return None
    rest, _cdir = _git_split(argv[1:])
    flags = [a for a in rest if a.startswith("-")]
    words = [a for a in rest if not a.startswith("-")]
    sub = words[0] if words else None

    if sub == "reset" and any(_spells(f, "--hard", "reset") for f in flags):
        return "reset --hard"
    # A STASH DROPPED IS WORK THROWN AWAY (#1370): `stash` saves, and `drop`/`clear` delete what it
    # saved — the commit that holds it becomes unreachable.
    if sub == "stash" and len(words) > 1 and words[1] in {"drop", "clear"}:
        return f"stash {words[1]}"
    # A FORCED SWITCH (#1370). Without force git refuses a switch that would overwrite work; with
    # `-f` (in a cluster too, `-qf`), `--force` or `--discard-changes` it overwrites it instead.
    if sub in {"checkout", "switch"} and ("f" in _letters(flags, sub) or any(
        _spells(f, "--force", sub) or _spells(f, "--discard-changes", sub) for f in flags
    )):
        return f"{sub} --force"
    # A clean deletes unless it is a dry run. With -x or -X it deletes the IGNORED files too — `.env`,
    # the database, the private folder, none of which git can give back (#1704) — so those two are a
    # kind of their own, judged against the ignored list.
    if sub == "clean":
        return _clean_kind(rest[1:])
    if sub == "apply":
        return "apply -R" if _reverses(rest[1:]) else None
    # THE SAME DISCARD IN PLUMBING (#1370). `checkout-index -a -f` writes every tracked file from the
    # index over the tree (`--stdin` takes the list from a pipe, which names nothing either);
    # `read-tree -u --reset` resets the index and updates the tree with it, losing what differs.
    short = "".join(f[1:] for f in flags if not f.startswith("--"))
    if sub == "checkout-index":
        every = "a" in short or "--all" in flags or "--stdin" in flags
        return "checkout-index -a -f" if every and ("f" in short or "--force" in flags) else None
    if sub == "read-tree":
        return "read-tree -u --reset" if "--reset" in flags and "u" in short else None
    if sub not in {"checkout", "restore"}:
        return None
    if any(f in _BRANCH_FLAGS for f in flags):
        return None
    # The paths come from a file or a pipe (#1943): none of them is named on the line.
    if any(_spells(f, "--pathspec-from-file", sub) for f in flags):
        return f"{sub} --pathspec-from-file"

    if "--" in rest:
        pathspec = rest[rest.index("--") + 1:]
    elif sub == "restore":
        pathspec = words[1:]
    else:
        # `git checkout <one thing>`: a branch switch unless the thing is a path in the tree.
        pathspec = [w for w in words[1:] if _is_unnamed_scope(w)]
    if any(_is_unnamed_scope(t) for t in pathspec):
        return f"{sub}" + (" ." if any(t in {".", "./"} for t in pathspec) else " over a directory")
    return None


def _named_ref(argv: list[str], kind: str, tree: str = _ROOT) -> str | None:
    """The ref a discard of this kind rewrites the tree to; None when it names none, or HEAD.

    A redirection is no ref (`git reset --hard 2>&1`), and neither is a word that exists as a path in
    the tree when no `--` separates the two: git reads `git checkout README.md docs/` as paths, and so
    does this (#1370 review — both were refused on a clean tree as refs git could not resolve).
    """
    rest, _cdir = _git_split(argv[1:])
    rest = _drop_redirects(rest)
    words = [a for a in rest if not a.startswith("-")]
    ref: str | None = None
    if kind in {"reset --hard", "read-tree -u --reset"}:
        ref = words[1] if len(words) > 1 else None
    elif kind.startswith("restore"):
        # `--source=<ref>`, `--source <ref>`, `-s <ref>` and `-s<ref>`.
        for i, a in enumerate(rest):
            if a in {"-s", "--source"} and i + 1 < len(rest):
                ref = rest[i + 1]
            elif a.startswith("--source="):
                ref = a.split("=", 1)[1]
            elif a.startswith("-s") and len(a) > 2:
                ref = a[2:]
    elif kind in {"checkout .", "checkout over a directory", "checkout --pathspec-from-file"}:
        # `git checkout <ref> [--] <scope>`: the words after the subcommand, before the scope.
        before = rest[:rest.index("--")] if "--" in rest else rest
        named = [a for a in before if not a.startswith("-")][1:]
        if "--" not in rest:
            named = [w for w in named if not _is_unnamed_scope(w)]
            if named and os.path.exists(os.path.join(tree, named[0])):
                named = []
        ref = named[0] if named else None
    return None if ref in (None, "HEAD", "@") else ref


def _moves_to_other_commit(ref: str, tree: str, git_opts: tuple[str, ...] | None = ()) -> bool:
    """Whether `ref` is a commit other than the one HEAD holds in `tree` (or the repository
    `git_opts` names, #1943).

    A ref git cannot resolve counts as another commit: the guard cannot show the command is a
    no-op, so it does not assume one.
    """
    if ref.startswith("-") or git_opts is None:
        return True
    shas: list[str] = []
    for name in (ref, "HEAD"):
        try:
            shas.append(subprocess.run(  # noqa: S603 — a fixed argv; the ref goes in as one word
                # The session's own `git`, as in `_porcelain`.
                ["git", *git_opts, "rev-parse", "--verify", "--quiet", f"{name}^{{commit}}"],  # noqa: S607
                cwd=tree, capture_output=True, text=True, timeout=5, check=False,
            ).stdout.strip())
        except Exception:
            return True
    return not shas[0] or shas[0] != shas[1]


def _porcelain(tree: str = _ROOT, stashes: bool = False, ignored: bool = False,
               git_opts: tuple[str, ...] | None = ()) -> list[str]:
    """What `git status --porcelain` (or `git stash list`) says about a tree, or a sentinel when it
    cannot be asked. The tree is this repo unless the command moved to another one with `cd` or
    `git -C` (#1370), or named one with `--git-dir`/`--work-tree` (`git_opts`, #1943; None when it
    cannot be read): work thrown away in another clone is still work thrown away. With `ignored`
    the status lists the ignored files as well, as `!!` lines (#1704)."""
    if git_opts is None:
        return [_TREE_UNKNOWN]
    if stashes:
        args = ["git", *git_opts, "stash", "list"]
    else:
        args = ["git", *git_opts, "status", "--porcelain", *(["--ignored"] if ignored else [])]
    try:
        done = subprocess.run(  # noqa: S603 — a fixed argv above; the tree's options are paths, one word each
            # A partial executable path on purpose: the hook must use the same `git` the
            # session does, and the arguments are fixed literals with nothing from the
            # command under judgement.
            args,  # noqa: S607
            cwd=tree, capture_output=True, text=True, timeout=5, check=False,
        )
    except Exception:
        # Cannot ask, so cannot claim the tree is clean: treat it as at risk rather than fail open
        # on the one question this half of the guard exists to answer.
        return [_STATUS_UNAVAILABLE]
    if done.returncode != 0:  # an answer that failed (dubious ownership, a broken index) is none (#2177)
        return [_STATUS_UNAVAILABLE]
    return [ln for ln in done.stdout.splitlines() if ln.strip()]


def _work_at_risk(kind: str, status: list[str] | None = None) -> list[str]:
    """The reported changes this kind of command would destroy.

    `status` is a parameter so the behaviour lock can state a tree instead of depending on the one
    it happens to run in — the shape logic is what regresses, and a test whose verdict changes with
    the working tree is a test that stops testing on a clean checkout.
    """
    return _at_risk_in(kind, _ROOT, status)


def _at_risk_in(kind: str, tree: str, status: list[str] | None = None,
                git_opts: tuple[str, ...] | None = ()) -> list[str]:
    """`_work_at_risk` for a stated tree; a stash kind reads the stash list instead."""
    if kind.startswith("stash "):
        # The stash is what `drop`/`clear` delete. A stated status stands in for it in the lock.
        return list(_porcelain(tree, stashes=True, git_opts=git_opts) if status is None else status)
    if kind == _UNREAD_KIND:
        # Every change, the ignored files too (#1943 review): a subcommand it cannot read may be a
        # `clean -x`, and `.env`, the database and `private/` stand in no status without `--ignored`.
        return list(_porcelain(tree, ignored=True, git_opts=git_opts) if status is None else status)
    if kind == _UNREAD_ARG:
        lines = _porcelain(tree, git_opts=git_opts) if status is None else status
        return [ln for ln in lines if not ln.startswith("!!")]
    if kind.startswith("clean -"):
        # `clean -f` deletes exactly what git does not track yet; `-x` the ignored files too, and
        # `-X` only those (#1704). A status read without `--ignored` holds no `!!` line at all,
        # which is how a clean tree let `git clean -fdx` take `.env` and the database with it.
        lines = _porcelain(tree, ignored=kind != "clean -f", git_opts=git_opts) if status is None else status
        reached = {"clean -f": ("??",), "clean -x": ("??", "!!"), "clean -X": ("!!",)}[kind]
        # A status that could not be read keeps its sentinel: the work at stake is unknown (#1931).
        return [ln for ln in lines if ln.startswith(reached) or ln in (_STATUS_UNAVAILABLE, _TREE_UNKNOWN)]
    lines = _porcelain(tree, git_opts=git_opts) if status is None else status
    return [ln for ln in lines if not ln.startswith(("??", "!!"))]


# ── A git command under another name (#1931) ─────────────────────────────────────────────────────
#
# `git -c alias.wipe='clean -fdx' wipe` names no clean, and neither does `git wipe` after a
# `git config alias.wipe …` in the same command or in the config. An alias is READ — from the command,
# from `GIT_CONFIG_KEY_<n>`/`GIT_CONFIG_VALUE_<n>`, or with `git config --get` — and never run; the push
# gate reads one through these same two functions. Git ignores an alias that shadows its own command.
_CONFIG_VALUE_OPTS = {"-f", "--file", "--blob", "--type", "--default", "--comment", "--value"}


def _command_aliases(text: str, assigned: dict[str, list[str]], prefixes: bool = True,
                     defined: Iterable[str] = ()) -> dict[str, str]:
    """The git aliases this command defines itself, by name in lower case, as git reads both the
    section and the name (#1931 review): `git -c alias.x=…`, `--config-env alias.x=<variable>`
    (#1943), `git config [set] alias.x …` and an `alias.x` in a `GIT_CONFIG_KEY_<n>` git receives:
    exported, or with `prefixes` given to a git command in front of it (#2177). A judge that reads
    one call at a time takes the latter from `_received_aliases` instead: one call's prefix is no
    other call's. The line is read as the guards share it (`_shell_words`): a value it cannot know
    is an `Unread`. `defined` names the functions the line defines, which may export anything."""
    out = _exported_aliases(text, assigned, defined)
    env = sw.Env(assigned)
    for _op, segment in sw.split(text):
        cmd = sw.simple(segment)
        environment = None
        for argv in sw.argvs(cmd.words, env):
            runs, wrapped, _dirs = sw.unwrapped(argv)
            if sw.git_call(runs) is None:
                continue  # git or not, the command word alone tells: the environment is read for git (#2682)
            environment = _Environment(assigned, sw.prefixed(assigned, cmd)) if environment is None else environment
            call = sw.git_call(runs, environment.over(wrapped))
            if prefixes:
                out.update(_received_aliases(cmd, wrapped, assigned))
            for key, value in call.config:
                if key.lower().startswith("alias."):
                    out[key[len("alias."):].lower()] = value
            if call.sub != "config":
                continue
            words, k = [], 0
            while k < len(call.args):
                if call.args[k] in _CONFIG_VALUE_OPTS:
                    k += 2
                    continue
                if not call.args[k].startswith("-"):
                    words.append(call.args[k])
                k += 1
            words = words[1:] if words[:1] == ["set"] else words
            if len(words) >= 2 and words[0].lower().startswith("alias."):
                out[words[0][len("alias."):].lower()] = words[1]
    return out


def _exported_aliases(text: str, assigned: dict[str, list[str]], defined: Iterable[str] = ()) -> dict[str, str]:
    """The aliases the `GIT_CONFIG_*` variables this line exports define; every one it assigns where
    it cannot tell which names it exports (`sw.ANY_NAME`), `defined` the functions it may call."""
    exported = sw.exported(text, frozenset(defined))
    scan = getattr(assigned, "scan", None)  # one look at the `GIT_CONFIG_*` ones (#3047)
    return _config_aliases({name: values[-1] for name, values in (
        scan(_git_config_set) if scan is not None else assigned.items())  # all it reads (#2682)
                            if _git_config_set(name, values) and (name in exported or sw.ANY_NAME in exported)})


def _git_config_set(name: str, values: list[str]) -> bool:
    """Whether a variable is a `GIT_CONFIG_*` one with a value."""
    return bool(values) and name.startswith("GIT_CONFIG_")


def _config_aliases(given: dict[str, str]) -> dict[str, str]:
    """The aliases the `GIT_CONFIG_KEY_<n>`/`GIT_CONFIG_VALUE_<n>` pairs of an environment define. Git
    reads a pair only below `GIT_CONFIG_COUNT`: with no count, or past it, it defines nothing, and
    under a count this cannot read it is an alias this cannot read (#2177 review)."""
    count = given.get("GIT_CONFIG_COUNT")
    known = count is not None and not isinstance(count, sw.Unread) and count.strip().isdigit()
    out: dict[str, str] = {}
    for name, key in given.items():
        n = re.fullmatch(r"GIT_CONFIG_KEY_(\d+)", name)
        value = given.get(f"GIT_CONFIG_VALUE_{n.group(1)}") if n else None
        if n is None or value is None or count is None or (known and int(n.group(1)) >= int(count)):
            continue
        if isinstance(key, sw.Unread) and re.search(r"[$`]", key):
            out[sw.ANY_NAME] = sw.Unread(value)  # a key it cannot read may name any alias (#2228)
        elif key.lower().startswith("alias."):
            out[key[len("alias."):].lower()] = value if known else sw.Unread(value)
    return out


def _received_aliases(cmd: "sw.Simple", wrapped: dict[str, str], assigned: dict[str, list[str]]) -> dict[str, str]:
    """The aliases one command's own `GIT_CONFIG_*` define: in front of it, or set by `env` or `sudo`."""
    return _config_aliases({**sw.prefixed(assigned, cmd), **wrapped})


@functools.lru_cache(maxsize=1)
def _git_builtins() -> frozenset[str]:
    """Git's own command names, as the commit guard lists them; empty when it cannot be imported."""
    try:
        from guard_commit_message import _BUILTINS
    except Exception:
        return frozenset()
    return frozenset(_BUILTINS)


def _git_alias(tree: str, name: str, inline: dict[str, str]) -> str | None:
    """What the alias `name` expands to — from the command, else from git's config for `tree` —
    or None when it is no alias, or one of git's own commands, which an alias cannot shadow."""
    if name in _git_builtins():
        return None
    if name.lower() in inline:
        return inline[name.lower()] or None
    if sw.ANY_NAME in inline:
        return inline[sw.ANY_NAME]
    return _config_alias(tree, name)


@functools.lru_cache(maxsize=1024)
def _config_alias(tree: str, name: str) -> str | None:
    """The alias `name` in git's config for `tree`, asked once per hook call: a script read whole
    asked it at every line (#2228 final review: the installer's lines a heredoc had hidden)."""
    try:
        out = subprocess.run(  # noqa: S603 — a fixed argv; the name goes in as one word
            ["git", "-C", tree, "config", "--get", f"alias.{name}"],  # noqa: S607 — the session's git
            capture_output=True, text=True, timeout=5, check=False,
        )
    except Exception:
        return None
    return (out.stdout.strip() or None) if out.returncode == 0 else None


def _alias_expanded(argv: list[str], tree: str, inline: dict[str, str],
                    remapped: bool = False) -> list[str] | tuple[str, str] | None:
    """`git <alias> …` as the git command it expands to, `(command line, directory)` for a shell
    alias (`!…`), or None when the word is no alias. Where git stands in a tree this cannot place —
    behind a new root or a remapped tree (`remapped`) whatever directory follows — its config is not
    the one read here: a subcommand that is not git's own is one it cannot read (#2560 review)."""
    argv = _unwrap(argv)
    if len(argv) < 2 or os.path.basename(argv[0]) != "git":
        return None
    expanded = False
    for _step in range(5):  # an alias may name another alias; git refuses a loop, this reads four
        rest, cdir = _git_split(argv[1:])
        placed = bool(cdir) and not remapped and not isinstance(cdir, sw.Unread) and (
            tree != _UNKNOWN_TREE or os.path.isabs(cdir))
        where = os.path.normpath(os.path.join(tree, cdir)) if placed else _UNKNOWN_TREE if cdir or remapped else tree
        unread = not rest or isinstance(rest[0], sw.Unread)
        if not unread and where == _UNKNOWN_TREE and rest[0] not in _git_builtins():
            return argv[:len(argv) - len(rest)] + [sw.Unread(rest[0])] + rest[1:]
        value = None if unread else _git_alias(where if os.path.isdir(where) else _ROOT, rest[0], inline)
        if not value:
            break
        if isinstance(value, sw.Unread) or _step == 4:  # a value it cannot read, or a chain past four (#1943)
            # Past four, a bound: a `Many`, refused in a script too (#2228 final review).
            unread = sw.Unread(value) if isinstance(value, sw.Unread) else sw.Many(value)
            return argv[:len(argv) - len(rest)] + [unread] + rest[1:]
        if value.startswith("!"):
            return f"{value[1:]} {shlex.join(rest[1:])}", where
        try:
            argv = argv[:len(argv) - len(rest)] + shlex.split(value) + rest[1:]
        except ValueError:
            break
        expanded = True
    return argv if expanded else None


@functools.lru_cache(maxsize=1024)
def _parsed(command: str) -> tuple[str, list, dict[str, list[str]], list[tuple[str, str]], list["sw.Simple"]]:
    """What the discard judge reads of a command line before its variables and arguments: the line
    without its heredocs and function definitions, the heredocs, the functions, the commands and
    each one read. A function body is judged at every call, so it is read once per text (#2229)."""
    text, docs = _heredocs(command)
    found, text = sw.functions(text)
    segments = sw.split(text)
    keywords = sw.keyword_mode(text)
    cmds = [sw.with_keywords(sw.simple(s)) if keywords else sw.simple(s) for _op, s in segments]
    return text, docs, found, segments, cmds


def _judge_discard(command: str, status: list[str] | None = None, tree: str = _ROOT, depth: int = 0,
                   outer: dict[str, list[str]] | None = None, params: list[str] | None = None,
                   defined: dict[str, str] | None = None, seen: "_ScriptsRead | None" = None,
                   script: bool = False, line: tuple = ()) -> tuple[str, list[str]] | None:
    """(what it discards, the work it would take with it) for the first such command: `_judged`, and
    in a script each reading counted against the bound once (#2349). `line` is the caller's
    `_line_key` of the same `outer` and `defined`, when it holds one: those are frozen once per line.

    A script's line judged before with all it is judged with — its text, where, how deep, the line's
    variables and functions, the status, and what the command wrote, rewrote, stashed or made so far —
    is not judged or counted again when that judgement refused nothing and changed none of those. Of
    the call's arguments only those it read count (`_Args`): the installer's helpers run the same lines
    from many calls, with arguments they read in part or not at all. So it is with the line's
    variables (`_Vars`), what the command wrote or stashed, and the depth (#3047): each counts as far
    as the judgement looked at it. A refusal, or a bound reached, is never kept: it ends the command's
    judgement anyway."""
    if seen is None:
        seen = _ScriptsRead()
        seen.start = tree
    args = params if isinstance(params, _Args) else _Args(params)
    if not script:
        return _judged(command, status, tree, depth, outer, args, defined, seen, script)
    # A line's variables are kept by the names the judgement looked up (`_Vars`, #3047), as its
    # arguments are by the looks it took; variables that cannot be watched are kept whole. What the
    # command wrote and stashed so far is kept only when the judgement looked at it, and how deep it
    # stands only as far as the judgement went: one that never reached the depth it reads judges the
    # same a level higher or lower, while it stays clear of that depth (#3047).
    log = outer.log if isinstance(outer, _Vars) else None
    variables = () if log is not None else (_frozen_vars(outer),)
    functions = line[3] if line else _frozen_functions(defined)
    effects = _effects(seen)
    base = (command, None if status is None else tuple(status), tree, script, *variables, functions,
            effects[1], effects[2])
    kept = seen.judged.setdefault(base, [])
    limit = _MAX_DEPTH_IN_SCRIPT
    for read, values, names, shown, made, deep, room, wrote in kept:
        if (depth == deep or depth + room < limit) and (made is None or made == (effects[0], effects[3])) and (
                args.project(read) == values and (log is None or _shown(outer, names) == shown)):
            args.reads.extend(read)  # what the judgement kept read, this one reads, for whoever handed them on
            if log is not None:
                log.extend(names)
            seen.effect_looks += made is not None
            seen.deepest = max(seen.deepest, depth + room)
            seen.written.update(wrote)  # what it wrote is written again: already there, or taken back since
            return None
    seen.left -= 1
    if seen.left < 0:
        raise _ScriptTooLarge
    start, looked, writes = len(args.reads), len(log) if log is not None else 0, len(seen.wrote)
    looks, deepest = seen.effect_looks, seen.deepest
    seen.deepest = depth
    try:
        loss = _judged(command, status, tree, depth, outer, args, defined, seen, script)
    finally:
        reached, seen.deepest = seen.deepest, max(deepest, seen.deepest)
    if loss is None and _effects(seen) == effects:
        read = args.read_since(start)
        names = _looked_since(log, looked) if log is not None else ()
        # `room`: how far below this line the judgement went; past `limit` it judged at the bound.
        room = reached - depth if reached < limit else limit
        kept.append((read, args.project(read), names, _shown(outer, names) if log is not None else (),
                     None if seen.effect_looks == looks else (effects[0], effects[3]), depth, room,
                     tuple(dict.fromkeys(seen.wrote[writes:]))))
    return loss


# A line that may read a variable its words do not name — through `eval`, a file it sources, an
# indirect expansion (`${!name}`, `${!prefix*}`) or a nameref (`declare -n`) — is kept with every
# variable it was handed, whatever the reader made of it (#3047: the fail-closed rule): the
# expansions by `_reads_any_variable`, the commands by `_runs_any_variable`.
_INDIRECTION = re.compile(r"\$\{!")
_INDIRECTION_BY_NAME = re.compile(r"\$\{!([A-Za-z_]\w*)(?![\w\[*@])")
_A_NUMBER = re.compile(r"-?\d+")
_ONE_ARITHMETIC = re.compile(r"\$\(\((?:[^()]|\([^()]*\))*\)\)")


def _runs_any_variable(runs: list[str]) -> bool:
    """Whether a command may read a variable its words do not name: `eval`, `source` or `.`, or a
    nameref (`declare -n`, `local -n`, an option word it cannot read that is no assignment). A
    command word it cannot read is no command it runs: this reader reads nothing behind it."""
    words = list(runs)
    while len(words) > 1 and str(words[0]) in ("builtin", "command"):
        words = words[1:]
    if not words or isinstance(words[0], sw.Unread):
        return False
    name = os.path.basename(words[0])
    return name in ("eval", "source", ".") or name in _NAMEREF_DECLARES and any(
        re.fullmatch(r"[-+][A-Za-z]*n[A-Za-z]*", str(w)) or isinstance(w, sw.Unread) and not re.match(
            r"[A-Za-z_]\w*(\[[^]]*\])?\+?=", w) for w in words[1:])


_NAMEREF_DECLARES = ("declare", "local", "typeset", "readonly", "export")


def _reads_any_variable(command: str, variables: dict[str, list[str]]) -> bool:
    """Whether `command` may read a variable through an indirect expansion. One reads none only
    through a name all of whose values are numbers, written out or the value of one arithmetic
    expansion, which bash always gives as a number: `${!sub}` with `sub=$((sub + 2))` is a
    positional parameter (the installer's `repo_git`). Any other — a name it cannot read,
    `${!prefix*}`, `${!a[@]}`, `${!1}` — may be any variable."""
    starts = len(_INDIRECTION.findall(command))
    if not starts:
        return False
    names = _INDIRECTION_BY_NAME.findall(command)
    if len(names) != starts:
        return True
    for name in set(names):
        values = variables.get(name)
        if not values or not all(
                _ONE_ARITHMETIC.fullmatch(v) if isinstance(v, sw.Unread) else _A_NUMBER.fullmatch(v) for v in values):
            return True
    return False


# What stands in a `_Vars` log for a look at every variable at once: iterating them, counting them,
# copying them, or a construct whose reading may reach any of them (#3047).
_EVERY_VARIABLE = None


def _looked_since(log: list, start: int) -> tuple:
    """The names looked up since `start`, each once, or `(_EVERY_VARIABLE,)` when a look took them all."""
    names = set(log[start:])
    return (_EVERY_VARIABLE,) if _EVERY_VARIABLE in names else tuple(sorted(names, key=repr))


def _frozen_vars(variables: dict[str, list[str]] | None) -> tuple:
    """Variables as a key, all of them, read without being noted as looked at."""
    return tuple(sorted((k, _frozen(v)) for k, v in dict.items(variables if variables is not None else {})))


def _shown(variables: dict[str, list[str]], names: tuple) -> tuple:
    """What `variables` show to the names in `names` (`_looked_since`): for two sets of variables
    equal here, a judgement that looked up only those names reads both the same. An unset name and
    a name set to no value are told apart."""
    if names == (_EVERY_VARIABLE,):
        return _frozen_vars(variables)
    return tuple(_shown_one(variables, n) for n in names)


def _shown_one(variables: dict[str, list[str]], name) -> tuple | None:
    """What `variables` show to one look of `_Vars`: a name's values, or None when it is unset; for
    `("scan", keep)` the variables `keep` keeps, in order; for `("order", names)` the order those of
    `names` it holds stand in. A line's variables are its caller's followed by those it adds, so
    equal looks here give the line's own variables the same order too."""
    if isinstance(name, tuple) and name[:1] == ("scan",):
        return tuple((k, _frozen(v)) for k, v in dict.items(variables) if name[1](k, v))
    if isinstance(name, tuple) and name[:1] == ("order",):
        wanted = set(name[1])
        return tuple(k for k in dict.keys(variables) if k in wanted)
    return _frozen(dict.__getitem__(variables, name)) if dict.__contains__(variables, name) else None


_ABSENT = object()


class _Environment:
    """The environment a command runs with, as `sw.environment` gives it — each variable's last
    value, the command's own prefix (`top`) over them — looked up one name at a time, so a line's
    variables note only the names asked for (#3047); a look at all of it reads them all. `hidden` are
    names it leaves out unless `top` gives them."""

    __slots__ = ("_variables", "_top", "_hidden")

    def __init__(self, variables: dict[str, list[str]], top: dict[str, str],
                 hidden: frozenset[str] = frozenset()) -> None:
        self._variables, self._top, self._hidden = variables, dict(top), hidden

    def get(self, name, default=None):
        if name in self._top:
            return self._top[name]
        if name in self._hidden:
            return default
        values = self._variables.get(name)
        return values[-1] if values else default

    def __contains__(self, name) -> bool:
        return self.get(name, _ABSENT) is not _ABSENT

    def __getitem__(self, name):
        value = self.get(name, _ABSENT)
        if value is _ABSENT:
            raise KeyError(name)
        return value

    def __setitem__(self, name, value) -> None:
        self._top[name] = value

    def __bool__(self) -> bool:
        return True  # read through `get` alone (`sw.git_call`): an empty one reads as `{}` does

    def without(self, names) -> "_Environment":
        """This environment without `names`: `{k: v for k, v in env.items() if k not in names}`."""
        return _Environment(self._variables, {k: v for k, v in self._top.items() if k not in names},
                            self._hidden | frozenset(names))

    def over(self, given: dict[str, str]) -> "_Environment":
        """`given` over this environment: `{**env, **given}`."""
        return _Environment(self._variables, {**self._top, **given}, self._hidden - frozenset(given))

    def _whole(self) -> dict[str, str]:
        out = {k: v[-1] for k, v in self._variables.items() if v and k not in self._hidden}
        out.update(self._top)
        return out

    def keys(self):
        return self._whole().keys()

    def items(self):
        return self._whole().items()

    def values(self):
        return self._whole().values()

    def __iter__(self):
        return iter(self._whole())

    def __len__(self) -> int:
        return len(self._whole())


class _Vars(dict):
    """A line's variables (name -> every value the line gives it), noting in `log` each name a
    judgement looks up in them (#3047). The log is shared with every line judged inside it, whose
    variables are these and its own, so a judgement's log holds what everything it reads looked up.
    A look at all of them at once — iterating, counting, copying, comparing — notes
    `_EVERY_VARIABLE`, so a judgement that took one is kept with every variable, as before.

    A line read with the whole variable environment in its key was judged again for every caller
    that set some variable it never reads: the installer's `repo_git` was read 136 times."""

    __slots__ = ("log",)

    def __init__(self, items=(), log: list | None = None) -> None:
        dict.__init__(self, items)
        self.log = [] if log is None else log

    def scan(self, keep) -> list[tuple[str, list[str]]]:
        """The variables `keep(name, values)` keeps, in order: one look at those (`_shown`), at each
        of them by name, and at the order they stand in, never at the rest."""
        found = [(k, v) for k, v in dict.items(self) if keep(k, v)]
        self.log.append(("scan", keep))
        self.log.append(("order", tuple(k for k, _v in found)))
        self.log.extend(k for k, _v in found)
        return found

    def fresh(self) -> "_Vars":
        """A copy with every list of values its own, noting the same log, read without a look."""
        return _Vars(((k, list(v)) for k, v in dict.items(self)), self.log)

    def __getitem__(self, name):
        self.log.append(name)
        return dict.__getitem__(self, name)

    def get(self, name, default=None):
        self.log.append(name)
        return dict.get(self, name, default)

    def __contains__(self, name) -> bool:
        self.log.append(name)
        return dict.__contains__(self, name)

    def setdefault(self, name, default=None):
        self.log.append(name)
        return dict.setdefault(self, name, default)

    def pop(self, name, *default):
        self.log.append(name)
        return dict.pop(self, name, *default)

    def __delitem__(self, name) -> None:
        self.log.append(name)
        dict.__delitem__(self, name)

    def __bool__(self) -> bool:
        # Every line's variables hold `CLAUDE_PROJECT_DIR` (`_assigned`): never empty, whatever the
        # caller set. Anything else is a look at them all.
        if dict.__contains__(self, "CLAUDE_PROJECT_DIR"):
            return True
        self.log.append(_EVERY_VARIABLE)
        return dict.__len__(self) > 0

    def _every(self) -> None:
        self.log.append(_EVERY_VARIABLE)

    def __iter__(self):
        self._every()
        return dict.__iter__(self)

    def __reversed__(self):
        self._every()
        return dict.__reversed__(self)

    def __len__(self) -> int:
        self._every()
        return dict.__len__(self)

    def keys(self):
        self._every()
        return dict.keys(self)

    def values(self):
        self._every()
        return dict.values(self)

    def items(self):
        self._every()
        return dict.items(self)

    def copy(self):
        self._every()
        return dict.copy(self)

    def popitem(self):
        self._every()
        return dict.popitem(self)

    def __eq__(self, other) -> bool:
        self._every()
        return dict.__eq__(self, other)

    def __ne__(self, other) -> bool:
        self._every()
        return dict.__ne__(self, other)

    def __or__(self, other):
        self._every()
        return dict.__or__(self, other)

    def __ror__(self, other):
        self._every()
        return dict.__ror__(self, other)

    def __repr__(self) -> str:
        self._every()
        return dict.__repr__(self)

    def __reduce_ex__(self, protocol):
        self._every()
        return dict, (dict(dict.items(self)),)

    __hash__ = None


class _Args(list):
    """A call's arguments — or none known, where `known` is False — and each look a judgement took at
    them through `_WatchedEnv` (#2349): `("all",)`, `("len",)`, or `("at", i)` for one."""

    __slots__ = ("known", "reads")

    def __init__(self, words: list[str] | None) -> None:
        super().__init__(words or [])
        self.known = words is not None
        self.reads: list[tuple] = []

    def read_since(self, start: int) -> tuple:
        """The looks taken since `start`, each once. Each look stands alone — `$3` is one look at the
        third word or none, `$#` one at the count — so looks a kept judgement hands on to the frame
        around it add to that frame's and can take nothing from it (#2349 review)."""
        return tuple(sorted(set(self.reads[start:])))

    def project(self, read: tuple) -> tuple:
        """What these arguments show to the looks in `read`: equal for two lists of arguments, a
        judgement that took those looks reads both the same."""
        words = list(self) if self.known else None
        shown: list = []
        for look in read:
            if words is None or look[0] == "all":
                shown.append(None if words is None else _frozen(words))
            elif look[0] == "len":
                shown.append(len(words))
            else:
                shown.append(_frozen(words[look[1]:look[1] + 1]) or (("unset", ""),))
        return tuple(shown)


class _ArgsView:
    """The arguments as the reader sees them, noting each look in `_Args.reads`; a look this does not
    know reads them all (#2349)."""

    __slots__ = ("_args",)

    def __init__(self, args: _Args) -> None:
        self._args = args

    def _words(self, look: tuple) -> list[str]:
        self._args.reads.append(look)
        return list.__getitem__(self._args, slice(None))

    def __len__(self) -> int:
        return len(self._words(("len",)))

    def __iter__(self):
        return iter(self._words(("all",)))

    def __getitem__(self, index):
        if isinstance(index, int) and index >= 0:
            return self._words(("at", index))[index]
        if isinstance(index, slice) and isinstance(index.start, int) and index.start >= 0 and (
                index.stop == index.start + 1 and index.step is None):
            return self._words(("at", index.start))[index]  # `$N`: the word or none, one look
        return self._words(("all",))[index]

    def __eq__(self, other: object) -> bool:
        return self._words(("all",)) == other

    __hash__ = None

    def __getattr__(self, name: str):
        return getattr(self._words(("all",)), name)


class _WatchedEnv(sw.Env if sw is not None else object):
    """The reader's Env that hands out the arguments through `_ArgsView` (#2349). Without the reader
    the class still defines, so the guard loads and refuses (#1943)."""

    __slots__ = ()

    @property
    def params(self) -> "_ArgsView | None":
        args = sw.Env.params.__get__(self)
        if isinstance(args, _Args):
            if not args.known:
                args.reads.append(("all",))
                return None
            return _ArgsView(args)
        return args

    @params.setter
    def params(self, value: list[str] | None) -> None:
        sw.Env.params.__set__(self, value)


def _effects(seen: "_ScriptsRead") -> tuple:
    """What a judgement may leave behind for the rest of the command: the files written, the trees
    rewritten, made and stashed (#2349). The scripts, bodies and recipes read already only skip."""
    return (frozenset(seen.written), frozenset(seen.written_trees), frozenset(seen.fresh),
            tuple(sorted(seen.stashed.items())))


def _positionals(cmds: list, env, params: "_Args") -> list[list[str]]:
    """Each list of positional parameters a `set` or a `shift` on the line gives, one per reading
    (#2363): `set -- HEAD~1` makes `$1` HEAD~1 as an assignment makes a variable. Options lead
    (`-o`/`+o` take a name), and `--`, `-` or the first word that is no option starts the list; a `set`
    of options alone sets none. A `shift` of any count may drop any number of words from the front of
    the call's parameters or of a `set`'s: each of those lists counts, as a value the line may give."""
    out: list[list[str]] = []
    shifts = False
    for cmd in cmds:
        words = list(cmd.words)
        while len(words) > 1 and words[0].bare and words[0].text in ("builtin", "command"):
            words = words[1:]
        if words and words[0].text == "shift":
            shifts = True
        if not (words and words[0].bare and words[0].text == "set"):
            continue
        for argv in sw.argvs(words[1:], env):
            k, starts = 0, False
            while k < len(argv) and not starts:
                arg = str(argv[k])
                if arg in ("--", "-"):
                    k, starts = k + 1, True
                elif arg[:1] not in ("-", "+") or not arg[1:]:
                    starts = True
                else:
                    k += 2 if not arg.startswith("--") and "o" in arg[1:] else 1  # `-o name`, `-eo name`
            if not starts:
                continue  # options alone: the parameters stay as they were
            if argv[k:] not in out:
                out.append(argv[k:])
    if shifts:
        if params.known:
            params.reads.append(("all",))
            out.append(list(params))
        out = [argv[j:] for argv in out for j in range(len(argv) + 1)]
        own = list(params) if params.known else None
        out = [argv for at, argv in enumerate(out) if argv != own and argv not in out[:at]]
    return out


def _judged(command: str, status: list[str] | None, tree: str, depth: int, outer: dict[str, list[str]] | None,
            params: list[str] | None, defined: dict[str, str] | None, seen: "_ScriptsRead",
            script: bool, positional: bool = True) -> tuple[str, list[str]] | None:
    """(what it discards, the work it would take with it) for the first such command.

    A data heredoc's lines are no commands (#1370): only the text around the bodies is split, and a
    shell heredoc's body, a command handed over as a string and one inside `$(…)` are judged whole,
    as is a `$(…)` in the body of any heredoc whose delimiter is unquoted, which bash runs (#1943).
    The line is read by the reader the guards share; a function's body is judged where it is called,
    with the call's arguments (`params`). `outer` and `defined` are what an enclosing line set, and
    `seen` the scripts this command runs that were read already (#2176). In a `script` only what it
    reads refuses, as the push gate reads one: a part it cannot read refuses nothing.
    """
    from ask_before_push import _handed_readings, _runs_stdin

    limit = _MAX_DEPTH_IN_SCRIPT if script else _MAX_DEPTH
    seen.deepest = max(seen.deepest, depth)
    text, docs, found, segments, cmds = _parsed(command)
    defined = {name: [*(defined or {}).get(name, []), *found.get(name, [])] for name in {*(defined or {}), *found}}
    env = _WatchedEnv({}, params)
    assigned = _assigned(text, outer, refills=not script, args=env)  # `for a;` walks `params` (#2366)
    env.variables = assigned
    if _reads_any_variable(command, assigned):
        assigned.log.append(_EVERY_VARIABLE)  # which variables it reads, the line does not show (#3047)
    if positional:
        # What a `set` makes the positional parameters, the line is judged with too, as a variable
        # holds every value the line gives it (#2363); and with the call's own, for what runs first.
        # All that judgement leaves in `seen` — the files written, the trees rewritten, made or
        # stashed, and the scripts, bodies and recipes read — is undone after it, so the judgement
        # with the call's own parameters reads and marks only its own (#2363 review). The budget stays
        # spent, and the lines it judged stay kept: each is kept with all it was judged with.
        for words in _positionals(cmds, env, params):
            marks = (seen.paths, seen.written, seen.recipes, seen.written_trees, seen.fresh, seen.bodies)
            kept = ([m.copy() for m in marks], dict(seen.stashed), seen.start)
            try:
                loss = _judged(command, status, tree, depth, outer, _Args(words), defined, seen, script, False)
            finally:
                for now, before in zip(marks, kept[0], strict=True):
                    now.clear()  # in place: a caller may hold the same set
                    set.update(now, before) if isinstance(now, _Written) else now.update(before)
                seen.stashed.clear()
                seen.stashed.update(kept[1])
                seen.start = kept[2]
            if loss:
                return loss
    aliases = _command_aliases(text, assigned, prefixes=False, defined=defined)
    # An exported alias reaches git only if the export ran: without it, git runs the config's (#2177).
    doubtful = _exported_aliases(text, assigned, defined)
    alias_readings = [aliases] + ([{k: v for k, v in aliases.items() if k not in doubtful}] if doubtful else [])
    # What a substitution runs ends where the shared reader ends the word that holds it (#1943 review).
    bodies = [b for kind, b, _quoted in docs if kind == "shell"] + sw.substitutions(text)
    bodies += [inner for kind, b, quoted in docs if kind != "shell" and not quoted
               for inner in sw.substitutions(b, heredoc=True)]
    try:
        bodies += sw.arithmetic_bodies(text, assigned)  # what arithmetic runs from a variable's value (#2228)
    except sw.PastCap:
        loss = _unread_loss(tree, status)  # past a bound of the reader, in a script too (#2228 final review)
        if loss:
            return loss
    # What the bodies and substitutions this line runs are read with, frozen once at the first (#2349
    # review): `assigned` and `defined` do not change after this point.
    body_line: tuple = ()

    def frozen() -> tuple:
        nonlocal body_line
        body_line = body_line or _line_key(depth, assigned, defined, script)
        return body_line
    for body in bodies:
        if _inert(body, defined, None if script else depth + 1):  # quiet builtins (#2176 extra review)
            continue
        # Past the depth it reads, a command is no answer: it reaches every change (#1943), and in a
        # script too, since a bound is no part it could not read (#2228 final review).
        loss = _judge_discard(body, status, tree, depth + 1, assigned, params, defined, seen, script,
                              frozen() if script else ()) if depth < limit else _unread_loss(tree, status)
        if loss:
            return loss
    stashed = seen.stashed  # the trees stashed, here or in a string or script this command runs (#2177)
    start = tree
    called: set[str] = set()
    fed: list[str] = []  # the files a `cat` before a pipe prints, which a shell after it runs (#2176)
    # The trees a subshell of the line was entered from (#2434). A `)` may close one, or end a case
    # pattern or a `$(` the lexer closed early: past it the tree stays known only when each is it,
    # and the line has closed no more than it opened (a `cd` in `x=$(case … in y) cd R;; esac)`).
    entered: set[str] = set()
    opens = closes = 0
    # A link call in a code heredoc of the line, or earlier in a pipeline, kept as one flag each so a
    # long line is read once (#2555 review).
    docs_link = any(_LINK_CALL_RE.search(b) for kind, b, _quoted in docs if kind == "code")
    pipe_link = False
    # The segments where a move the order does not show may have left the shell anywhere (#3032); in
    # a script, where an unknown tree refuses nothing, the walk stays main's.
    # An alias map the line fills (`BASH_ALIASES=([c]='cd D')`) may name a move: every tree unknown.
    lost = [not script and bool(re.search(r"BASH_ALIASES|expand_aliases", re.sub(r"[\"'\\]", "", text)))] * len(segments)
    if not script and _joined(text) != text:
        _jt, _jd, jfound, jsegments, jcmds = _parsed(_joined(text))
        jdefined = {name: [*defined.get(name, []), *jfound.get(name, [])] for name in {*defined, *jfound}}
        for k in range(len(jcmds)):
            end = _loop_end(jsegments, k)
            span = range(k, end + 1) if end is not None else [k]
            if any(_hides_a_move(argv, jdefined) for j in span for n, argv in enumerate(sw.argvs(jcmds[j].words, env))
                   if end is not None or not (n == 0 and _plain_move(argv))):
                lost = [True] * len(segments)
                break
    resume: dict[int, str] = {}  # the segment past a backgrounded list's `&`, and the tree it starts in
    background = _background_ends(segments)
    for at, (op, segment) in enumerate(segments):
        tree = resume.pop(at, tree)
        pipe_before = pipe_link and op == "|"
        pipe_link = pipe_before or bool(_LINK_CALL_RE.search(segment))
        if at and op != "&&" and depth == 0 and not script:
            seen.fresh.clear()  # past a `;` the clone may have failed and the tree be another
        cmd = cmds[at]
        if at and cmds[at - 1].parens[1] and (entered - {tree} or closes > opens):
            tree = _UNKNOWN_TREE
        busy = not script and not segment.isspace() and bool(segment)  # an empty segment (`;;`) moves nothing: read at no cost
        if busy and not lost[at]:
            end = _loop_end(segments, at)
            if end is not None and any(_hides_a_move(argv, defined) for j in range(at, end + 1)
                                       for argv in sw.argvs(cmds[j].words, env)):
                lost[at:end + 1] = [True] * (end + 1 - at)
        if lost[at]:
            tree = _UNKNOWN_TREE
        entered |= {tree} if cmd.parens[0] else set()
        opens, closes = opens + cmd.parens[0], closes + cmd.parens[1]
        readings = sw.argvs(cmd.words, env)
        own = len(readings)  # the command's own readings; what `find -exec` or `xargs` hands on follows
        if busy and any(_hides_a_move(argv, defined) for n, argv in enumerate(readings)
                        if not (n == 0 and _plain_move(argv))):
            lost[at + 1:] = [True] * (len(segments) - at - 1)
        readings += [inner for argv in list(readings) for inner in _handed_on(argv)]
        # A loop runs its body again: what a later command in it writes, an earlier one may run (#2228).
        for body in map(sw.simple, _loop_body(segments, at)):
            _record_writes(body, sw.argvs(body.words, env), tree, seen, env, script)
        if cmd.unterminated:
            # A line it cannot finish is read word by word as well, and from each `git` in it: where
            # this reader and bash disagree about a quote's end, a discard behind it still counts.
            words = [w.strip("\"'`$(){};&|") for w in segment.split()]
            readings += [segment.split()] + [["git", *words[k + 1:]] for k, w in enumerate(words)
                                             if os.path.basename(w) == "git"]
        first = readings[0] if readings else []
        # A `cd` in a segment of its own moves every segment after it (#1370). This needed a command
        # BEHIND the cd, so `cd <clone> && git reset --hard` — two segments — was judged by this
        # checkout's status instead of the clone's, in both directions. `pushd` moves the same way,
        # and `$CLAUDE_PROJECT_DIR` is this checkout.
        if first[:1] in (["cd"], ["pushd"]) and len(first) > 1:
            target = first[1]
            # In a pipeline it runs in a subshell of its own and moves nothing, which this walk would
            # follow (#3032 review): the tree is unknown. In a list a lone `&` ends, it moves that list
            # alone: past the `&` the tree is the one before it. In a script, where an unknown tree
            # refuses nothing, the walk stays main's (review A3).
            end = None if script else background[at]
            if end is not None and end >= 0:
                resume.setdefault(end, tree)
            if not script and (_piped(segments, at) or end == -1):
                tree = _UNKNOWN_TREE
            elif isinstance(target, sw.Unread) or (tree == _UNKNOWN_TREE and not target.startswith(("/", "~"))):
                tree = _UNKNOWN_TREE  # a directory it cannot read: its status cannot be asked (#1943)
            elif target.startswith(("-", "+", "~-", "~+")):
                tree = _UNKNOWN_TREE  # an option, `cd -`, `~-` or the stack: read as no directory (#2434)
            elif not script and not target.startswith(("/", "~", ".")) and (
                    "CDPATH" in text or os.environ.get("CDPATH")):
                tree = _UNKNOWN_TREE  # a `CDPATH` may take a relative name anywhere (#3032)
            else:
                tree = os.path.normpath(os.path.join(tree, os.path.expanduser(target)))
            continue
        if first[:1] == ["popd"]:
            # The stack it pops may hold what an earlier command or a `pushd -n`/`+N` put there (#3032);
            # in a script, where an unknown tree refuses nothing, main's reading stays (review B4).
            tree = start if script else _UNKNOWN_TREE
            continue
        # A shell given no script runs its stdin: the file after a `<`, or what a `cat` before the
        # pipe prints, through a `tee` too.
        stdin = [t.text for o, t in cmd.redirections if t is not None and o in ("<", "0<")]
        stdin += fed if op == "|" else []
        head = _unwrap(first)
        if head[:1] != ["tee"] or op != "|":
            fed = [a for a in head[1:] if not a.startswith("-")] if head[:1] == ["cat"] else []
        _record_writes(cmd, readings, tree, seen, env, script, late=own)
        unread_word = not script and any(r and isinstance(r[0], sw.Unread) for r in map(_unwrap, readings[:own]))
        strings = [t for o, t in cmd.redirections if t is not None and o.endswith("<<<")]
        # An interpreter that reads its program from a heredoc, a here-string or a pipe, with a link
        # call in it, may link anything: everything counts as written (#2555 review). Only what may
        # be its program is searched: the code heredocs, its here-strings, the pipe in front of it.
        runs = _unwrap(first)
        name = os.path.basename(str(runs[0])) if runs else ""
        if _INTERPRETER_RE.match(name) and not re.fullmatch(_SHELLS, name) and (
                op == "|" or any("<" in o for o, _t in cmd.redirections)) and (
                pipe_before or docs_link or any(_LINK_CALL_RE.search(str(s)) for s in strings)):
            seen.written.add(_UNREAD_WRITE.join(["", "l", "/"]))
        environment = _Environment(assigned, sw.prefixed(assigned, cmd))
        # GIT_DIR and GIT_WORK_TREE name the tree only when git receives them (#1943 review). The
        # command's own prefix gives them; a value set elsewhere in the line may not reach it (never
        # exported, another command's prefix, unset since, an export that did not run), so the tree
        # it names and the tree the command stands in are both judged. One given two values is unread.
        prefixed = {name for name, _value, _appends in cmd.prefix}
        doubtful = [n for n in ("GIT_DIR", "GIT_WORK_TREE") if n in environment and n not in prefixed]
        for name in doubtful:
            environment[name] = sw.Unread("$" + name) if len(set(assigned.get(name, []))) > 1 else environment[name]
        envs = [environment] + ([environment.without(doubtful)] if doubtful else [])
        for argv in readings:
            runs, wrapped, moves = sw.unwrapped(argv)
            while runs and os.path.basename(str(runs[0])) in ("busybox", "toybox"):  # `busybox sh -c …` (#2560)
                runs, more, after = sw.unwrapped(runs[1:])
                wrapped, moves = {**wrapped, **more}, [*moves, *after]
            if _runs_any_variable(runs):
                assigned.log.append(_EVERY_VARIABLE)  # the fail-closed rule (#3047)
            # A `BASH_FUNC_<name>%%` a wrapper hands on defines <name> in the bash it starts, which then
            # runs that body in place of the command (#3032): judged as a body the line defines.
            for key, value in wrapped.items() if runs else ():
                if not key.startswith("BASH_FUNC_"):
                    continue
                loss = _unread_loss(tree, status, script, _HANDED_UNREAD) if (
                    isinstance(value, sw.Unread) or depth >= limit) else _judge_discard(
                    re.sub(r"^\s*\(\s*\)\s*", "", value), status, tree, depth + 1, assigned, None, defined,
                    seen, script, frozen() if script else ())
                if loss:
                    return loss
            # Behind a new root or a remapped tree no directory names a tree here (#2560 review): git
            # there is judged in an unknown tree to the end, and any other command, which may be a
            # shell, a script or a `cd` this cannot place, is a command it cannot read.
            remapped = any(isinstance(d, sw.Remapped) for d in moves)
            if runs and remapped and os.path.basename(str(runs[0])) != "git":
                loss = _unread_loss(_UNKNOWN_TREE, status, script, "a command behind a new root or a remapped tree")
                if loss:
                    return loss
            # `env -C` and `sudo -D` start the command in another directory (#2177).
            known = tree != _UNKNOWN_TREE and not any(isinstance(d, sw.Unread) for d in moves)
            there = os.path.normpath(os.path.join(tree, *map(os.path.expanduser, moves))) if known else tree
            # What the command runs — a script by its path, a here-string, a make recipe, a git alias, a
            # shell's string — runs where the wrapper starts it, and one it cannot place nowhere it
            # knows (#2560 review).
            place = there if known else _UNKNOWN_TREE if moves else tree
            if runs and runs[0] in defined:
                called.add(runs[0])
                # Every body the name was given: which one a call runs depends on where it stands.
                for body in defined[runs[0]]:
                    # A body that runs no command but quiet builtins, whatever its arguments, is not
                    # read again at every call (#2176 extra review: the installer took 3351 readings),
                    # nor is one read again with what it was read with before (#2229).
                    key = _body_key(body, tree, runs[1:], frozen(), seen)
                    if key in seen.bodies:
                        # What that reading looked at, this call looks at as well (#3047): the variables,
                        # whether it looked at what the command wrote or stashed, and how deep it went.
                        names, looks, reached, wrote = seen.bodies[key]
                        assigned.log.extend(names)
                        seen.effect_looks += looks
                        seen.deepest = max(seen.deepest, reached)
                        seen.written.update(wrote)
                        continue
                    if _inert(body, defined, None if script else depth + 1):
                        continue
                    looked, looks, deepest, writes = len(assigned.log), seen.effect_looks, seen.deepest, len(seen.wrote)
                    seen.deepest = depth + 1
                    try:
                        loss = _judge_discard(body, status, tree, depth + 1, assigned, runs[1:], defined, seen,
                                              script, body_line) if depth < limit else _unread_loss(tree, status)
                    finally:
                        reached, seen.deepest = seen.deepest, max(deepest, seen.deepest)
                    if loss:
                        return loss
                    seen.bodies[key] = (_looked_since(assigned.log, looked), seen.effect_looks - looks, reached,
                                        tuple(dict.fromkeys(seen.wrote[writes:])))
            loss = _script_loss(runs, stdin, op == "|", status, place, seen, script, "HOME" not in assigned,
                                all(w.literal for w in cmd.words)) or _recipe_loss(runs, status, place, seen, script)
            if loss:
                return loss
            if place == _UNKNOWN_TREE and tree != _UNKNOWN_TREE:
                # Where a script that runs in a place this cannot read would discard nothing it can
                # see, in a script too, it is read from where the line stands as well, as before the
                # place was followed (#2560 second review: `env -C "$D" bash /x.sh` in a script).
                loss = _script_loss(runs, stdin, op == "|", status, tree, seen, script, "HOME" not in assigned,
                                    all(w.literal for w in cmd.words))
                if loss:
                    return loss
            # A shell that reads its commands from stdin runs a here-string (#2177); what a pipe
            # feeds it is a script `_script_loss` judges.
            for string in strings if _runs_stdin(runs) else []:
                for given in sw.expand(string, env, split=False):
                    unread = isinstance(given[0], sw.Unread) or depth >= limit
                    # Past the depth or the reader's bound, in a script too (#2228 final review).
                    capped = depth >= limit or isinstance(given[0], sw.Many)
                    loss = _unread_loss(place, status, script and not capped, _SCRIPT_UNREAD) if unread else (
                        _judge_discard(given[0], status, place, depth + 1, assigned, None, defined, seen, script,
                                       frozen() if script else ()))
                    if loss:
                        return loss
            # An array this line does not fill, in the command's place, is any command (#2177), and so
            # is a word IFS splits in a way this cannot read (#2228).
            if runs and isinstance(runs[0], sw.Unread) and (sw.ARRAY_WORD.search(runs[0]) or isinstance(
                    runs[0], (sw.Split, sw.Many))):  # a command past the reader's bound (#2228 final review)
                loss = _unread_loss(tree, status, script and not isinstance(runs[0], sw.Many),
                                    "a command this guard cannot read")
                if loss:
                    return loss
            inner = _command_string(runs)
            if inner is not None:
                # What an `echo` or a `printf` in a `$(…)` there prints is the line; any other word it
                # cannot read makes a line it cannot read (#2228).
                # Past its readings or the depth, a bound: refused in a script too (#2228 final review).
                try:
                    handed = list(runs[2:] if runs[1:2] == ["--"] else runs[1:])  # `eval --`, #2547
                    is_eval = os.path.basename(runs[0]) == "eval"
                    readings = _handed_readings(handed if is_eval else [inner])
                    capped = depth >= limit
                except sw.PastCap:
                    readings, capped = None, True
                # A shell a wrapper starts elsewhere runs its string there (`env -C <dir> sh -c '…'`).
                for line in readings if readings is not None and depth < limit else [None]:
                    loss = _unread_loss(place, status, script and not capped, *[] if readings else [_HANDED_UNREAD]) if (
                        line is None) else _judge_discard(line, status, place, depth + 1, assigned, None, defined,
                                                          seen, script, frozen() if script else ())
                    if loss:
                        return loss
                continue
            # sudo hands a variable on only where its policy lets it: git may run without them (#2177).
            sudo = bool(wrapped) and any(os.path.basename(str(w)) == "sudo" for w in argv)
            for handed in [wrapped] + ([{}] if sudo else []):
                received = _received_aliases(cmd, handed, assigned)
                for reading in alias_readings:
                    expanded = _alias_expanded(runs, place, {**reading, **received}, remapped)
                    if isinstance(expanded, tuple):  # a shell alias: the command line it runs, where it runs it
                        line, where = expanded
                        loss = _judge_discard(line, status, where, depth + 1, assigned, seen=seen, script=script) if (
                            depth < limit) else _unread_loss(place, status)
                        if loss:
                            return loss
                        continue
                    for env_ in envs:
                        call = sw.git_call(_unwrap(expanded or runs), env_.over(handed), unknown_is_git=True)
                        if call is None or call.sub is None or (call.assumed and isinstance(call.sub, sw.Unread)):
                            continue
                        call.cdirs[:0] = moves
                        if not script and not isinstance(call.sub, sw.Unread) and _rewrites_tree(call.sub, call.args):
                            _record_tree(call, tree, seen)
                        loss = _discarded(call, tree, status, stashed, seen.start, seen.fresh)
                        made = _made_tree(call, tree) if depth == 0 and not script else None
                        seen.fresh |= {made} if made else set()
                        if loss and script and not _past_bound(call) and (
                                loss[0].endswith((f"({_UNREAD_KIND})", f"({_UNREAD_ARG})")) or _unknown_where(call, tree)):
                            continue
                        if loss:
                            return loss
        if unread_word:
            # A command named by a word it cannot read (`"$LN" -s …`) may make a link anywhere: everything
            # counts as written for the commands after it, not for its own run, which is the command itself
            # (`"$VENV/bin/python" -m pytest`; #2560); a loop body counts it from the start (`_record_writes`).
            seen.written.update(["/", _UNREAD_WRITE.join(["", "l", "/"])])  # as `_record_writes` counts `/`
    # A function this line defines and does not call by its name may still run — behind `bash -c`, a
    # trap, a name built at run time — with arguments this cannot know; past the depth it reads, the
    # call is no answer either.
    for name, bodies in found.items():
        for body in bodies if name not in called else []:
            if _inert(body, defined, None if script else depth + 1):
                continue
            loss = _judge_discard(body, status, tree, depth + 1, assigned, None, defined, seen, script,
                                  frozen() if script else ()) if depth < limit else _unread_loss(tree, status)
            if loss:
                return loss
    return None


def _past_bound(call: "sw.GitCall") -> bool:
    """Whether a git call carries a word past the shared reader's bound (a `Many`): unread at a bound,
    which refuses in a script too, where an unknowable word refuses nothing (#2228 final review)."""
    words = [call.sub, *call.args, *call.cdirs, call.git_dir, call.work_tree, *(k for k, _v in call.config)]
    return any(isinstance(w, sw.Many) for w in words)


# How many readings the scripts one command runs may take, all together (#2176). Past it, the scripts
# are ones it cannot read, and refused while there is work to lose, ignored files included. A function
# body of quiet builtins is not read at every call (`_inert`): read at every call, the installer took
# 3351 readings and the update script 726 of a bound of 800, so both were refused on every checkout
# (#2176 extra review). A body is read once per call that could read differently, and a line's text is
# parsed once (#2229): then the installer took about 720 and the update script about 190. Measured 10
# October 2026 on twenty cores at load 6 to 10, the whole hook call: the installer 1.3 to 2.5 s (1.8
# to 2.9 s before #2229), the update script 0.3 to 0.6 s, a script that reaches this bound 0.7 to
# 0.8 s, inside the hook's seven. A reading that runs past those seven refuses as surely. The installer
# grew to 1185 by 13 October; a script frame judged once is not read or counted again for the same
# judgement (#2349, `_judge_discard`), and the installer takes 1017, the update script 188. It grew to
# 1387 (read whole) by November; kept by the variables, effects and depth a frame's reading looked at
# (#3047), it takes about 710 and the update script about 160.
_MAX_SCRIPT_READINGS = 1200
_SCRIPT_UNREAD = "a script this guard cannot read"
_HANDED_UNREAD = "a command handed to eval or a shell that this guard cannot read"
_PIPED = "<what the command before the pipe prints>"


class _ScriptTooLarge(Exception):
    """The scripts one command runs took more readings than this guard gives them."""


class _Stashed(dict):
    """The trees a `git stash` in the command emptied, counting each look at them in the
    `effect_looks` of the `_ScriptsRead` they belong to (#3047)."""

    __slots__ = ("_seen",)

    def __init__(self, seen: "_ScriptsRead") -> None:
        dict.__init__(self)
        self._seen = seen

    def get(self, key, default=None):
        self._seen.effect_looks += 1
        return dict.get(self, key, default)

    def __contains__(self, key) -> bool:
        self._seen.effect_looks += 1
        return dict.__contains__(self, key)

    def __getitem__(self, key):
        self._seen.effect_looks += 1
        return dict.__getitem__(self, key)


class _Written(set):
    """The files the command writes, each write also noted in the `wrote` of the `_ScriptsRead`
    they belong to (#3047 review): a line whose write was already there changes nothing and is kept,
    and a later reading that meets it again after the set was taken back (`set --`, a script read
    twice) writes it again from that note. Putting a set back (`set.update`) notes nothing."""

    __slots__ = ("_seen",)

    def __init__(self, seen: "_ScriptsRead") -> None:
        set.__init__(self)
        self._seen = seen

    def add(self, item) -> None:
        self._seen.wrote.append(item)
        set.add(self, item)

    def update(self, *items) -> None:
        for each in items:
            each = list(each)
            self._seen.wrote.extend(each)
            set.update(self, each)

    def __ior__(self, other):
        self.update(other)
        return self


class _ScriptsRead:
    """The scripts one command runs that were read already (and where), the readings left for them,
    the files the command writes, and the trees a `git stash` in it emptied."""

    def __init__(self) -> None:
        self.paths: set = set()  # (script, tree, what the command had done when it was read, its arguments: #2366)
        self.left = _MAX_SCRIPT_READINGS
        self.written: set[str] = _Written(self)  # each a real path, or `_UNREAD_WRITE` and a glob (#2399)
        self.stashed: dict[str, bool] = _Stashed(self)  # the trees stashed, and whether untracked files went too
        self.recipes: set[tuple[str, str]] = set()  # the make recipes and npm scripts read (#2228)
        self.start = _ROOT  # where the command started (#2228)
        self.written_trees: set[str] = set()  # the work trees a pull, a checkout, a merge … rewrote (#2228)
        self.fresh: set[str] = set()  # the trees a clone or an init joined by `&&` makes (#2229)
        # The function bodies read, with all they were read with (#2229), and what each reading
        # looked at: the variables, the looks at what the command wrote or stashed, how deep (#3047).
        self.bodies: dict[tuple, tuple] = {}
        # How often a judgement looked at what the command wrote or stashed, and the deepest a
        # reading went (#3047): a script's line is kept with those only as far as it took them.
        self.effect_looks = 0
        self.wrote: list[str] = []  # every write `written` was given, in order (#3047 review)
        self.deepest = 0
        self.judged: dict[tuple, list[tuple]] = {}  # a script's lines judged, and what they read of the arguments (#2349)
        self.shells: list[str] = []  # the shell each script being read runs under, innermost last (#2400 review)


def _frozen(words: list[str]) -> tuple:
    """Words as a key, each with its kind: an unread word equals its text (#2229)."""
    return tuple((type(w).__name__, str(w)) for w in words)


def _line_key(depth: int, outer: dict[str, list[str]], defined: dict[str, list[str]], script: bool) -> tuple:
    """What every function body one reading of a line calls is read with: its depth, the line's
    variables and functions, and whether it is a script's (#2229)."""
    return (depth, script, _frozen_vars(outer), _frozen_functions(defined))


def _frozen_functions(defined: dict[str, list[str]] | None) -> tuple:
    """A line's functions as a key: each name with every body it was given."""
    return tuple(sorted((k, tuple(v)) for k, v in (defined or {}).items()))


def _body_key(body: str, tree: str, params: list[str], line: tuple, seen: _ScriptsRead) -> tuple:
    """All a function body's reading at a call depends on: the body, where it is read, the call's
    arguments, the line it is called from (`_line_key`), and what the command wrote, rewrote, stashed
    or made before the call. The scripts read already only ever skip a reading, so they are left out."""
    return (body, tree, _frozen(params), line, frozenset(seen.written), frozenset(seen.written_trees),
            frozenset(seen.fresh), tuple(sorted(seen.stashed.items())))


# The options of `git clone` and `git init` that take the next word as their value (#2229).
_MAKE_TREE_VALUES = {"-o", "--origin", "-b", "--branch", "-u", "--upload-pack", "--reference",
                     "--reference-if-able", "--separate-git-dir", "-c", "--config", "--depth", "--shallow-since",
                     "--shallow-exclude", "--template", "-j", "--jobs", "--filter", "--bundle-uri",
                     "--server-option", "--ref-format", "--object-format", "--initial-branch"}


def _made_tree(call: "sw.GitCall", tree: str) -> str | None:
    """The tree a `git clone` or a `git init` makes, when nothing stands there now (or an empty
    directory): it holds no work. None when it is another call, or a word of it cannot be read."""
    if call.sub not in ("clone", "init") or tree == _UNKNOWN_TREE or any(
            isinstance(w, sw.Unread) for w in (*call.cdirs, *call.args)):
        return None
    words, k = [], 0
    while k < len(call.args):
        a = call.args[k]
        if a == "--":
            words += call.args[k + 1:]
            break
        if a.startswith("-"):
            k += 2 if a in _MAKE_TREE_VALUES else 1
            continue
        words.append(a)
        k += 1
    if len(words) > (2 if call.sub == "clone" else 1) or (call.sub == "clone" and not words):
        return None
    if call.sub == "clone" and len(words) == 1:  # git's own name for it: the repository's last part
        last = re.split(r"[/:]", words[0].rstrip("/").removesuffix("/.git"))[-1]
        words.append(last.removesuffix(".git"))
    target = (words[1:] or words or ["."])[0]
    path = os.path.normpath(os.path.join(tree, *map(os.path.expanduser, [*call.cdirs, target])))
    try:
        empty = not os.path.lexists(path) or (os.path.isdir(path) and not os.path.islink(path) and not os.listdir(path))
    except OSError:
        return None
    return path if empty else None


def _within(path: str, trees: set[str]) -> bool:
    """True when `path` lies in one of `trees`."""
    return any(path == t or path.startswith(t.rstrip("/") + "/") for t in trees)


# What `_ScriptsRead.written` holds besides the real path of a file the command writes: this mark,
# a kind and the mark again, then a real path (kind "c", a file copied there) or a glob of a target
# it cannot read (`_write_glob`), the mark and the target as spelled (kind "g", or "G" for a copy).
# A write to a file that is there also keeps the file's device and inode (kind "i", or "I" for a
# copy, `_identity`): a hard link is the same file under another name (#2366). The real path a link
# the command makes leads to, and the one where it lands, is kind "l" (`_linked`): a run of a file at
# it or under it matches, and a run's glob in a script matches when a folder it names may be one.
# Where a folder copied or unpacked whole lands counts the same way, in a checkout or out of it: a script
# may find its helpers under a root the command steers (`INSTALL_DIR=/tmp/x bash install.sh`; #2560 review).
# What a remover takes away is kind "r" (a real path) or "R" (a glob): bash finds a script that is
# gone in PATH only by a name without a `/`, so only a run by such a name matches it.
# (#2399). No real path or shell word holds a NUL. A target it cannot read that a remover takes away,
# or that a script copies itself to (`_copies_itself`), is kept with no spelling: its glob still
# counts, but no run in a script matches it by the spelling alone (#2400 review). A copy is kind "c"
# or "G" only when what it copies is a file as it is: not one this command wrote before it, and not a
# link, which shows a later write to its source (`_copies_a_file`); any other copy is a write.
_UNREAD_WRITE = "\0"
# The commands that put a file another file's content and nothing of their own (#2373). Not `ln`:
# a link is its source, written later or not; nor `cp -l` or `cp -s` (`_copies_a_file`).
_COPIERS = {"cp", "install", "mv"}
# The commands that take a file away. What they take counts as written for a run by a name without
# a `/`: bash then finds the name in PATH, not the file this guard reads (#2400 review).
_REMOVERS = {"rm", "rmdir", "unlink"}


def _record_writes(cmd: "sw.Simple", readings: list[list[str]], tree: str, seen: _ScriptsRead,
                   env: "sw.Env | None" = None, script: bool = False, late: int = 0) -> None:
    """Note what one command writes: a script it writes and then runs is one it cannot read, since
    what it holds now is not what will run. A redirection's target is read with the line's
    variables (`env`): `p=x.sh; echo … > "$p"` writes x.sh (#2399). A target it cannot read is kept
    as a glob, so a later run of a script it may name refuses (`_run_written`). What `rm` or
    `unlink` takes away counts as written too: bash finds a script that is gone in PATH (#2400
    review). A remover's target it cannot read, and a script's copy of itself, keep no spelling. A
    copy of a file this command wrote before it is that write under another name (`_copies_a_file`)."""
    targets: list[tuple[str, bool, bool, bool]] = []  # (path, a copy, kept with no spelling, removed)
    for o, t in cmd.redirections:
        if t is None or ">" not in o or (o.endswith("&") and re.fullmatch(r"\d*-?", t.text)):
            continue  # `2>&1` and `>&-` move or close a descriptor; `>& file` writes the file
        targets += [(r[0] if r else "", False, False, False) for r in sw.expand(t, env, split=False)
                    ] if env is not None else [(t.text, False, False, False)]
    # The first `late` readings are the command's own: a link it may make by a word this cannot read
    # counts once it has run (`_judge_discard`); what it hands on (`find -exec`) runs again, so at once.
    for k, argv in enumerate(readings):  # nameless per target, never per text: a remover does not unname a copier's write
        runs = _unwrap(argv)
        copy = bool(runs) and os.path.basename(runs[0]) in _COPIERS and _copies_a_file(runs, tree, seen, script)
        removed = bool(runs and os.path.basename(runs[0]) in _REMOVERS)
        nameless = removed or (script and seen.shells[-1:] == ["bash"] and _copies_itself(argv))
        targets += [(t, copy, nameless, removed) for t in _written_first(argv)]
        linked = _linked(runs, tree, script, k >= late)
        targets += [(t, False, False, False) for t in linked] + [  # a source it cannot read: all under it
            ((sw.Unread if isinstance(t, sw.Unread) else str)(f"{t}/*"), False, False, False)
            for t in linked if _unread_path(t, tree)]
        if linked:  # a folder linked counts with all under it, where it leads and where it lands (kind "l")
            places = [t for t in linked if not _unread_path(t, tree) and str(t)]
            sources, dests = _copy_parts(_drop_redirects(runs[1:]), os.path.basename(str(runs[0])))
            into = any(re.fullmatch(r"-[^-]*T.*|--no-t\S*", str(w)) for w in runs[1:])  # `-T`: the folder itself
            for at in (os.path.join(tree, os.path.expanduser(str(d))) for d in dests if not _unread_path(d, tree)):
                places += [os.path.join(at, os.path.basename(str(s).rstrip("/"))) for s in sources]
                places += [] if os.path.isdir(at) and not os.path.islink(at) and not into else [at]
            # an end it cannot read may be any place: everything (#2555)
            places += ["/"] if any(_unread_path(t, tree) for t in [*linked, *dests]) else []
            seen.written.update(_UNREAD_WRITE.join(["", "l", os.path.realpath(os.path.join(tree, os.path.expanduser(
                str(t))))]) for t in places)
    for target, copy, nameless, removed in targets:
        text = str(target)
        if _unread_path(target, tree):
            spelled = "" if nameless else _spelled(text, tree)
            kind = "R" if removed else "G" if copy else "g"
            seen.written.add(_UNREAD_WRITE.join(["", kind, _write_glob(text, tree, climb=True), spelled]))
        elif text:
            path = os.path.realpath(os.path.join(tree, os.path.expanduser(text)))
            seen.written.add(_UNREAD_WRITE.join(["", "r" if removed else "c", path]) if copy or removed else path)
            if not removed and (same := _identity(path)):  # the file itself, under any name (#2366)
                seen.written.add(_UNREAD_WRITE.join(["", "I" if copy else "i", same]))


def _identity(path: str) -> str:
    """The file a path names as the system knows it, its device and inode: a hard link of a script is
    that script (#2366). "" for one not there, and for a folder or a device, which no write turns
    into a script."""
    try:
        st = os.stat(path)
    except (OSError, ValueError):
        return ""
    return f"{st.st_dev}:{st.st_ino}" if stat.S_ISREG(st.st_mode) else ""


# A call in inline code that makes a link: `os.link`, `os.symlink`, `hardlink_to`, `fs.symlinkSync`, perl's
# `symlink "a", "b"` (#2555), or moves one: `os.replace` (`posix.`, `nt.`), `os.rename`, `fs.renameSync`, `shutil.move`,
# also imported by name; an import list that holds a backslash, a comment, is starred or too long to read counts
# too (#2560), and so does one that opens a second parenthesis, which no import list holds (read in linear time).
# Every `rename` word counts, a word in text too (`print('please rename')`): a call, a name taken
# (`r = os.rename`), a quoted name or perl's and ruby's call without parentheses read alike (#2560 review).
# Searched only in what an interpreter may run: its code words, heredocs and here-strings, and what is piped into it
# (#2555 review).
_LINK_CALL_RE = re.compile(r"\b(?:(?:sym|hard)?link(?:_to|Sync)?|rename(?:s|Sync)?|(?:os|posix|nt|shutil)\.(?:replace|move)"
                           r"|from\s+(?:os|posix|nt|shutil)\s+import(?=\s*(?:[*\\]|\((?:[^()]{0,2000}?(?:\b(?:replace|move)\b|[#(])"
                           r"|[^()]{2001}))|[^\n;]{0,400}(?:\b(?:replace|move)\b|\\)|[^\n;]{401}))\b")


# rsync's options that take the next word as their value, when it is not joined by `=` (#2560 review):
# a short one last in its cluster (`-e ssh`, `-avf rule`), or a long one by its full name. One missing
# here only makes its value count as a destination too. One that writes where its value points
# (`--backup-dir`, `--partial-dir`, `-T`, `--log-file`, `--write-batch`) lands there too (#2560 review).
_RSYNC_VALUE_OPTION = re.compile(
    r"-[^-efTBM@]*[efTBM@]|--(?:exclude|include|filter|files-from|rsh|rsync-path|log-file|partial-dir|temp-dir|"
    r"compare-dest|copy-dest|link-dest|backup-dir|suffix|chmod|chown|password-file|out-format|max-size|min-size|"
    r"max-delete|max-alloc|timeout|contimeout|bwlimit|port|address|iconv|usermap|groupmap|info|debug|sockopts|"
    r"block-size|remote-option|modify-window|checksum-choice|checksum-seed|compress-choice|compress-level|"
    r"skip-compress|outbuf|stop-after|stop-at|protocol|write-batch|only-write-batch|read-batch|early-input)\S*")


_RSYNC_WRITES_AT = re.compile(r"-[^-T]*T(.*)|--(?:backup-dir|partial-dir|temp-dir|log-file|write-batch|only-write-batch)(?:=(.*))?")


def _rsync_lands(rest: list[str]) -> list[str]:
    """Where rsync writes: its destination and where an option writes. Its words are read left to right, past
    each value an option takes, and every word after `--` (`rsync -e --exclude A D`: `--exclude` is the value,
    D the end); the first of its sources and destination is a source."""
    words: list[str] = []
    also: list[str] = []
    value = writes = ended = False
    for w in rest:
        if value:
            also += [w] if writes else []
            value = False
        elif not ended and str(w) == "--":
            ended = True
        elif not ended and str(w).startswith("-"):
            value = "=" not in str(w) and bool(_RSYNC_VALUE_OPTION.fullmatch(str(w)))
            m = _RSYNC_WRITES_AT.fullmatch(str(w))
            joined = next((g for g in m.groups() if g), None) if m else None
            also += [joined] if joined else []
            writes = bool(m) and not joined
        else:
            words.append(w)
    return words[1:] + also


def _linked(runs: list[str], tree: str, script: bool = False, named: bool = True) -> list[str]:
    """The files a link this command makes leads to (#2366): a later write through the link reaches
    them, so each counts as written from here on. A link `ln`, `link` or `cp -l`/`-s` makes; a
    symbolic link's relative source is read where the link stands as well. `mv` of a link, or of a
    name not there yet, moves where it leads. One this guard does not read, `mount`, `bindfs`, `cpio -p`,
    `rsync --link-dest` or a link call in an interpreter's code, may lead anywhere: `/` (#2555). A folder
    copied, moved or unpacked whole (`cp -r`, `rsync`, `mv` of a folder, `tar -x`, `unzip`) puts files this
    guard did not read where it lands: that place, with all under it (#2560); in a script, a place it cannot
    read is let go, as boundary B reads a script it cannot find (`tar -C "$UV_TMP"`, apply_update.sh)."""
    name = os.path.basename(str(runs[0])) if runs else ""
    rest = _drop_redirects(runs[1:])
    options = [w for w in rest if w.startswith("-")]
    # A command the line names by a word it cannot read (`"$LN" -s …`) may be any of them; in a script
    # one is read leniently, as boundary B reads a script it cannot find (#2560). Unless `named`, the
    # caller counts it once the command has run (`_judge_discard`).
    if name in ("mount", "bindfs") or named and not script and runs and isinstance(runs[0], sw.Unread) or name == "cpio" and any(re.fullmatch(r"-[^-]*p.*|--pass\S*", o) for o in options) or (
            name == "rsync" and any(o.startswith("--link-dest") for o in options)) or (
            _INTERPRETER_RE.match(name) and not re.fullmatch(_SHELLS, name) and any(
                re.search(r"[\s(;,$\"'=]", str(w)) and _LINK_CALL_RE.search(str(w)) for w in rest)):
        return ["/"]
    tar = name in ("tar", "bsdtar", "gtar")
    if tar and any(re.match(r"--(?:ext|ge)|" + (r"-?[^-]*x" if not i else r"-[^-]*x"), str(w)) for i, w in enumerate(rest)) or (
            name == "unzip" and not any(re.fullmatch(r"-[^-Pd]*[lptvcZz].*", o) for o in options)):  # what an archive holds: where it is unpacked
        # names kept absolute (`tar -P`, `unzip -:`) land anywhere
        if any(re.fullmatch(r"-[^-]*P.*|--abs\S*" if tar else r"-[^-]*:.*", o) for o in options):
            return ["/"]
        # `-C D`, `-xC D`, `-CD`, `--dir=D`, unzip's `-d D`; an old-style first word (`tar xCf D a`) takes it further on
        flag = r"-[^-]*?C(.*)|--dir[a-z]*(?:=(.*))?" if tar else r"-[^-]*?d(.*)"
        at: list = []
        for i, w in enumerate(rest):
            if not i and tar and "C" in str(w) and not str(w).startswith("-"):
                at.append(sw.Unread(w))
            elif m := re.fullmatch(flag, str(w)):
                at.append(next((g for g in m.groups() if g), None) or (rest[i + 1] if i + 1 < len(rest) else ""))
        return [a for a in at or ["."] if not (script and _unread_path(a, tree))]
    if name == "rsync" or name == "cp" and any(re.fullmatch(r"-[^-]*[rRa].*|--(r|re|rec\S*|ar\S*)", o) for o in options) and not any(
            re.fullmatch(r"-[^-]*[ls].*|--(l|li|lin|link|sy\S*)(=.*)?", o) for o in options):  # a link copy: below
        lands = _rsync_lands(rest) if name == "rsync" else _copy_parts(rest, name)[1]
        return [d for d in lands if not (script and _unread_path(d, tree))]  # where it lands
    if name == "mv":  # one it cannot read only over a folder (`-T`): `mv "$T" x.sh` stays a write (apply_update.sh)
        into = any(re.fullmatch(r"-[^-]*T.*|--no-t\S*", o) for o in options)
        sources, dests = _copy_parts(rest, name)
        # a folder, or a source not there yet that the line may make one, or on the line one it cannot read
        folder = any(not script if _unread_path(s, tree) else os.path.isdir(at := os.path.join(
            tree, os.path.expanduser(str(s)))) or not os.path.lexists(at) for s in sources)
        return [*(d for d in dests if folder and not (script and _unread_path(d, tree))), *(s for s in sources if (into if _unread_path(s, tree) else os.path.islink(
            at := os.path.join(tree, os.path.expanduser(str(s)))) or not os.path.lexists(at)))]
    if name not in ("ln", "link", "cp"):
        return []
    if name == "cp" and not any(re.fullmatch(r"-[^-]*[ls].*|--(l|li|lin|link|sy\S*)(=.*)?", o) for o in options):
        return []
    sources, dests = _copy_parts(rest, name)
    if not any(re.fullmatch(r"-[^-]*s.*|--sy\S*", o) for o in options):
        return sources
    return [*sources, *((sw.Unread if isinstance(d, sw.Unread) or isinstance(s, sw.Unread) else str)(
        os.path.join(at, s)) for d in dests for at in (d, os.path.dirname(d)) for s in sources)]


def _copies_a_file(runs: list[str], tree: str, seen: _ScriptsRead, script: bool) -> bool:
    """Whether a copier puts a file's content as it is now (#2400 CI): not a link (`cp -l`, `cp -s`,
    `--link`, `--symbolic-link`), and none of its words names a file this command wrote before it,
    judged as a run of that word is (`_run_written`, a copy that is a copy aside). Every word may be
    the source, an option too (`-` and `--` take a value, or end the options); a value an option
    takes, or the target, at worst makes it a write. A source past the reader's bound (`sw.Many`)
    may name any file: a write; the last word is the target, unless a `-t` may name it. A stream
    (`/dev/stdin`, `/proc/self/fd/0`, `<(…)`), a glob or a brace of fixed text (`/de[v]/stdin`,
    `{/dev/stdin,}`, a part of it quoted too: bash may expand it to a stream) and a word it reads
    that is there and no file or folder (a FIFO) are writes too (#2400 review). Not one that is not
    there: a word read with a variable it does not know as empty names a tree file at `/`, and the
    installer copies those."""
    named_target = any(re.fullmatch(r"-[^-]*t.*|--t\S*", str(w)) for w in runs[1:])
    for i, word in enumerate(runs[1:], 1):
        text = str(word)
        if isinstance(word, sw.Many) and (named_target or i < len(runs) - 1):
            return False
        if os.path.basename(runs[0]) == "cp" and (
                re.fullmatch(r"-[^-]*[ls].*", text) or re.fullmatch(r"--(l|li|lin|link|sy\S*)(=.*)?", text)):
            return False
        if text != "--" and _run_written(word, None, tree, seen, script, copies=False):
            return False
        if re.match(r"[<>]\(|/(dev|proc)/", text):  # a stream, `/dev/stdin` or `<(…)`, holds what it is fed
            return False
        if (isinstance(word, sw.Unread) and not isinstance(word, sw.Many) or sw.GLOB_OR_BRACE.search(text)) and not (
                re.search(r"[$`]", text)):  # its quotes removed too: `{"/dev/stdin",}`, `/de["v"]/stdin`
            return False  # a glob or a brace of fixed text, `/de[v]/stdin` or `{/dev/stdin,}`: it may be a stream
        path = "" if _unread_path(word, tree) else os.path.realpath(os.path.join(tree, os.path.expanduser(text)))
        if path.startswith(("/dev/", "/proc/")) or path and os.path.lexists(path) and not (
                os.path.isfile(path) or os.path.isdir(path)):
            return False  # a link to a stream, or a FIFO
    return True


def _unread_path(word: str, tree: str) -> bool:
    """Whether this guard cannot read a path: an expansion in it, or relative to a tree it cannot read."""
    text = str(word)
    return isinstance(word, sw.Unread) or "$" in text or "`" in text or not (
        text.startswith(("/", "~")) or tree != _UNKNOWN_TREE)


def _spelled(text: str, tree: str) -> str:
    """A path as written, where it stands: the same spelling in the same directory is the same file."""
    return text if text.startswith(("/", "~")) else f"{tree}/{text}"


_ITSELF_RE = re.compile(r"\$BASH_SOURCE|\$\{BASH_SOURCE(?:\[0\])?\}")


def _copies_itself(argv: list[str]) -> bool:
    """Whether a command is a plain `cp "${BASH_SOURCE[0]}" DEST`, the installer's run from a copy of
    itself (#2373). Its value cannot be trusted: bash takes it from the environment, and in sh, or on
    the line, it is a variable like any other (#2400 review). So no write is dropped on it:
    `_record_writes` honours the shape only in a script this guard reads that bash runs (even there an
    exported BASH_SOURCE reaches it), and only for a DEST it cannot read: that
    write is still kept as a glob, it only loses its spelling, so the run of `"$copy/…"` that follows
    is a script run through a variable inside a script, as on main (#2228, accepted boundary B). A
    DEST it can read stays a write as any other, so `cp "$BASH_SOURCE" keep.sh; bash keep.sh` refuses."""
    runs = _unwrap(argv)
    if not runs or os.path.basename(runs[0]) != "cp":
        return False
    args = runs[1:][1:] if runs[1:2] == ["--"] else runs[1:]
    return len(args) == 2 and not str(args[0]).startswith("-") and bool(_ITSELF_RE.fullmatch(str(args[0])))


_PARAMETER_RE = re.compile(r"[A-Za-z_]\w*|[0-9@*#?$!-]")


_BRACE_LIST_RE = re.compile(r"\{[^{}]*(?:,|\.\.)[^{}]*\}")


def _expansions_as_stars(text: str) -> str:
    """A word with each expansion in it (`$x`, `${…}`, `$(…)`, a backquote, a brace list) a `*`, its
    quotes gone: `{..,sub}` may hold a `..` too (#2560)."""
    out, k = [], 0
    while k < len(text):
        c = text[k]
        if c == "\\" and k + 1 < len(text):
            out.append(text[k + 1])
            k += 2
        elif c == "`":
            end = text.find("`", k + 1)
            out.append("*")
            k = len(text) if end < 0 else end + 1
        elif c == "$" and text[k + 1:k + 2] in ("(", "{"):
            opening, closing, depth, j = text[k + 1], ")" if text[k + 1] == "(" else "}", 0, k + 1
            while j < len(text):
                depth += (text[j] == opening) - (text[j] == closing)
                if depth == 0:
                    break
                j += 1
            out.append("*")
            k = j + 1
        elif c == "$" and (name := _PARAMETER_RE.match(text, k + 1)):
            out.append("*")
            k = name.end()
        elif c == "{" and (brace := _BRACE_LIST_RE.match(text, k)):
            out.append("*")
            k = brace.end()
        else:
            out.append("" if c in "\"'" else c)
            k += 1
    return "".join(out)


def _write_glob(text: str, tree: str, climb: bool = False) -> str:
    """A path this guard cannot read as a glob (#2399): each expansion in it a `*`, which matches
    across a `/` too. A relative one stands in `tree`, or under any directory when that is unknown;
    one that starts with an expansion may stand anywhere. A write's `..` past an expansion (`climb`)
    may reach anywhere too (#2555), and so may an expansion in a directory part, which may hold a `..`
    itself (#2560), as a file name that starts with one; the file name keeps its own glob. A run's keeps what it reads, so a link before it
    still matches."""
    glob = _expansions_as_stars(os.path.expanduser(text))
    if not glob.startswith(("/", "*")):
        glob = f"{'*' if tree == _UNKNOWN_TREE else tree}/{glob}"
    parts = glob.split("/")
    known = next((k for k, p in enumerate(parts) if "*" in p), len(parts))
    head, rest = parts[:known], parts[known:]
    if known > 1 and head[0] == "":  # the directories before the first unknown part, as their real path
        head = os.path.realpath("/".join(head)).split("/")
    dirs = [k for k, p in enumerate(rest) if "*" in p and (k < len(rest) - 1 or p.startswith("*"))]
    if climb and dirs:  # `$V/x` with `V=../..`, `$HOME/../x`: anywhere; `.` and `//` keep it so (#2555, #2560)
        after = [p for p in rest[dirs[-1] + 1:] if p not in ("", ".")] if dirs[-1] < len(rest) - 1 else rest[-1:]
        after = after[len(after) - after[::-1].index(".."):] if ".." in after else after
        return re.sub(r"\*(?:/?\*)+", "*", "/".join(["*", *after]))
    return re.sub(r"\*(?:/?\*)+", "*", "/".join([*head, *rest]))


def _glob_named(glob: str) -> bool:
    """Whether the last part of a glob holds a character it read: a name, not only an expansion."""
    return glob.rsplit("/", 1)[-1].strip("*") != ""


def _globs_meet(one: str, other: str) -> bool:
    """Whether two globs may match one path: one matches the other, or the text before their first
    `*` and after their last agree."""
    if "*" not in one or "*" not in other:
        return fnmatch.fnmatchcase(one, other) or fnmatch.fnmatchcase(other, one)
    head, tail, head2, tail2 = one.split("*")[0], one.split("*")[-1], other.split("*")[0], other.split("*")[-1]
    return (head.startswith(head2) or head2.startswith(head)) and (tail.endswith(tail2) or tail2.endswith(tail))


def _run_written(name: str, found: "object | None", tree: str, seen: _ScriptsRead, script: bool,
                 copies: bool = True) -> bool:
    """Whether a script this command runs is one it wrote before it (#2373, #2399): what it holds now
    is not what will run, on the line and in a script alike. A script written that is not there yet
    is found by the path it will have. A write or a run this guard cannot read counts by its glob
    (`_write_glob`): on the line any glob that may name the other refuses; in a script one whose
    file name it reads on both sides and that may be the same name, or the same spelling (`> "$1"`
    and `bash "$1"`), since a script writes logs and locks it cannot name and then runs its own
    helpers (#2228, accepted boundary B): there an expansion in a file name stands for a name, not
    for a path with a `/` in it. A file copied there counts only with `copies`, and one taken away
    only for a name without a `/`, which bash then looks up in PATH."""
    exact: set[str] = set()
    same: set[str] = set()
    linked: set[str] = set()
    unread: list[tuple[str, str]] = []
    seen.effect_looks += 1
    for entry in seen.written:
        if not entry.startswith(_UNREAD_WRITE):
            exact.add(entry)
            continue
        kind, *rest = entry[1:].split(_UNREAD_WRITE)
        if kind in ("c", "G", "I") and not copies or kind in ("r", "R") and "/" in str(name):
            continue
        if kind in ("i", "I"):
            same.add(rest[0])
        elif kind == "l":
            linked.add(rest[0])
        elif kind in ("c", "r"):
            exact.add(rest[0])
        else:
            unread.append((rest[0], rest[1]))
    globs = [g for g, _ in unread if not script or _glob_named(g)]
    if found is not None or not _unread_path(name, tree):
        paths = {str(found)} if found is not None else set()
        if not _unread_path(name, tree):
            planned = os.path.join(tree, os.path.expanduser(str(name)))
            paths |= {os.path.realpath(planned), os.path.abspath(planned)}
        return bool(paths & exact) or any(fnmatch.fnmatchcase(p, g) for p in paths for g in globs) or bool(
            same and same & {_identity(p) for p in paths}) or any(_within(p, linked) for p in paths)
    if not script:
        return bool(exact or unread)  # a run it cannot read after any write: it may be that file
    run = _write_glob(str(name), tree)
    if _spelled(str(name), tree) in {s for _, s in unread}:
        return True
    # A `..` past an expansion may climb anywhere: matched that way too, and as read for a link (#2555)
    climbed = _write_glob(str(name), tree, climb=True)
    runs = {run, climbed} if _glob_named(climbed) else {run}  # `$D/v$V/$NAME` names nothing past its climb
    name_run, parts = run.rsplit("/", 1)[-1], run.split("/")
    return "/" in linked or _glob_named(run) and (any(fnmatch.fnmatchcase(p, r) for p in exact for r in runs) or any(
        fnmatch.fnmatchcase(t, "/".join(parts[:k])) for t in linked for k in range(2, len(parts))) or any(
        _globs_meet(name_run, g.rsplit("/", 1)[-1]) and any(_globs_meet(r, g) for r in runs) for g in globs))


# The git commands that rewrite files in the work tree: a script there is not what it was (#2228).
_TREE_WRITERS = {"pull", "checkout", "switch", "merge", "restore", "reset", "rebase", "cherry-pick", "revert",
                 "am", "apply", "stash", "read-tree", "checkout-index"}


def _rewrites_tree(sub: str, args: list[str]) -> bool:
    """Whether `git <sub> <args>` rewrites files in the work tree: not a branch made where HEAD
    stands, a stash read, a reset of the index or HEAD only, a restore of the index only, or an
    apply that checks, summarises or reaches the index only."""
    if sub not in _TREE_WRITERS:
        return False
    words = [a for a in args if not a.startswith("-")]
    if sub in ("checkout", "switch") and any(a in ("-b", "-B", "-c", "-C", "--orphan", "--create") for a in args):
        return len(words) > 1  # `-b new` keeps the files; `-b new <start>` moves to that start
    if sub == "stash":
        return words[:1] not in (["list"], ["show"])
    if sub == "reset":
        return any(_spells(a, o, "reset") for a in args for o in ("--hard", "--merge", "--keep"))
    if sub == "restore":
        return not (any(_spells(a, "--staged", "restore") for a in args)
                    and not any(_spells(a, "--worktree", "restore") for a in args))
    if sub == "apply":
        reads = ("--check", "--stat", "--numstat", "--summary", "--cached")
        return not any(_spells(a, o, "apply") for a in args for o in reads) or any(
            _spells(a, "--apply", "apply") for a in args)
    return True


def _record_tree(call: "sw.GitCall", tree: str, seen: _ScriptsRead) -> None:
    """Note the work tree a git command that rewrites files reaches: the repository its directory lies in."""
    if _unknown_where(call, tree):
        return
    where = os.path.normpath(os.path.join(tree, *(os.path.expanduser(c) for c in call.cdirs)))
    if call.work_tree is not None:
        seen.written_trees.add(os.path.realpath(os.path.join(where, os.path.expanduser(call.work_tree))))
        return
    up = where
    while not os.path.exists(os.path.join(up, ".git")) and os.path.dirname(up) != up:
        up = os.path.dirname(up)
    seen.written_trees.add(os.path.realpath(up if os.path.exists(os.path.join(up, ".git")) else where))


def _in_written_tree(path: str, seen: _ScriptsRead) -> bool:
    """Whether `path` lies in a work tree a git command earlier in the line rewrote."""
    return any(path == t or path.startswith(t.rstrip("/") + "/") for t in seen.written_trees)


_LOOP_OPEN = re.compile(r"\s*(?:!\s*)?(?:for|while|until|select)(?=\s|$)")
_LOOP_CLOSE = re.compile(r"\s*done(?=\s|$|[;&|)])")


def _loop_body(segments: list[tuple[str, str]], at: int) -> list[str]:
    """The commands of the loop that opens at `segments[at]`, to its `done`; none when no loop opens there."""
    if not _LOOP_OPEN.match(segments[at][1]):
        return []
    depth = 0
    for k in range(at, len(segments)):
        text = segments[k][1]
        depth += bool(_LOOP_OPEN.match(text)) - bool(_LOOP_CLOSE.match(text))
        if depth <= 0:
            return [t for _op, t in segments[at + 1:k]]
    return [t for _op, t in segments[at + 1:]]


# ── Moves the order of the segments does not show (#3032) ───────────────────────────────────────────
#
# The tree is followed segment by segment, so it is right only where bash runs them in that order and
# a `cd` stands as a segment of its own. A loop runs its later `cd` before its earlier discard on the
# next pass (`for …; do git reset --hard; cd D; done`), and an `eval`, a function, a `trap`, a
# `mapfile -C` callback, a `.` or `source`, a `builtin cd` or a command word it cannot read (`$(echo cd)`)
# moves the shell where no segment of the line shows it. There the tree is unknown, and a discard
# refuses whatever the tree holds: a loop that may move counts from its first segment to its `done`,
# any other move from the segment after it to the end of the line, since a trap fires again before
# each command. Bash joins a backslash-newline before it reads a reserved word (`fo\<newline>r`,
# `func\<newline>tion`), so a line holding one is read joined as well, and a move found there makes the
# whole line's tree unknown.
def _loop_opens(text: str) -> bool:
    """Whether a loop opens at the start of `text`: `for`, `while`, `until` or `select`, behind any run of
    `(`, `{`, `!`, `then`, `do`, `else`, `elif`, `if` and `time` with its options. The language of the
    pattern it replaces, `\\s*(?:(?:[({!]|(?:then|do|else|elif|if)(?=[\\s({!])|time(?:\\s+-\\S*)*(?=[\\s({!]))\\s*)*`
    `(?:for|while|until|select)(?=[\\s(;]|$)`, read in one pass (CodeQL py/redos): that pattern could end an option
    of `time` before any `(`, `{` or `!` in it or past it, and tried every split, so 24 `time -{` took 8 s. Here
    each position is reached once in each of three states: between words (`seq`), just past `time` (`after`)
    and in an option word (`word`), where either reading goes on."""
    n = len(text)
    seen = {"seq": set(), "after": set(), "word": set()}
    todo = [("seq", 0)]
    while todo:
        state, at = todo.pop()
        if at in seen[state]:
            continue
        seen[state].add(at)
        if state == "seq":
            while at < n and text[at].isspace():
                at += 1
            for word in ("for", "while", "until", "select"):
                past = at + len(word)
                if text.startswith(word, at) and (past == n or text[past].isspace() or text[past] in "(;"):
                    return True
            if at < n and text[at] in "({!":
                todo.append(("seq", at + 1))
            for word in ("then", "do", "else", "elif", "if"):
                past = at + len(word)
                if text.startswith(word, at) and past < n and (text[past].isspace() or text[past] in "({!"):
                    todo.append(("seq", past))
            if text.startswith("time", at):
                todo.append(("after", at + 4))
            continue
        if at >= n:
            continue
        here = text[at]
        if here.isspace() or here in "({!":
            todo.append(("seq", at))  # the option ends here, before what the lookahead saw
        if here.isspace():
            nxt = at
            while nxt < n and text[nxt].isspace():
                nxt += 1
            if nxt < n and text[nxt] == "-":
                todo.append(("word", nxt + 1))
        elif state == "word":
            todo.append(("word", at + 1))
    return False
_STARTS_A_COMMAND = frozenset({"builtin", "command", "time", "!", "{", "(", "then", "do", "else", "elif", "if",
                               "while", "until"})


def _piped(segments: list[tuple[str, str]], at: int) -> bool:
    """Whether the command at `segments[at]` stands in a pipeline, a subshell of its own (#3032 review)."""
    return segments[at][0] == "|" or (at + 1 < len(segments) and segments[at + 1][0] == "|")


def _background_ends(segments: list[tuple[str, str]]) -> list[int | None]:
    """For each segment, the segment after the lone `&` that ends the `&&`/`||` list (or pipeline) it
    stands in, or None: the list runs in a subshell, so a `cd` in it moves the rest of the list and
    nothing past the `&` (`cd C && true & …`, #3032 review). One pass from the end. A segment between
    the `cd` and its `&` that is no plain simple command may put the `&` in another group: there the
    end is -1, and the walk reads the tree as unknown (#3032 reviews A5-B8)."""
    ends: list[int | None] = [None] * len(segments)
    # Only a plain simple command — words of letters, digits and `./:@%+,=~-`, nothing a shell reads as
    # a group, a block, an expansion, a quote or an array — keeps the `&` its own (reviews B6-B8): any
    # other segment may put it in a block, and there the tree is unknown.
    grouped = [not re.fullmatch(r"\s*[\w./:@%+,=~-]+(?:[ \t]+[\w./:@%+,=~-]+)*\s*", text)
               or re.search(r"(?<![\w./-])(?:if|then|elif|else|fi|while|until|do|done|case|esac|for|select|function"
                            r"|coproc|time|in)(?![\w./-])", text) is not None for _op, text in segments]
    for k in range(len(segments) - 2, -1, -1):
        after = segments[k + 1][0]
        ends[k] = k + 1 if after == "&" else ends[k + 1] if after in ("&&", "||", "|") else None
        if ends[k] is not None and (grouped[k] or (after != "&" and (ends[k + 1] == -1 or grouped[k + 1]))):
            ends[k] = -1
    return ends


def _joined(text: str) -> str:
    """`text` with every backslash-newline taken out, as bash joins them before it reads a word (#3032)."""
    return text.replace("\\\n", "")


def _loop_end(segments: list[tuple[str, str]], at: int) -> int | None:
    """The segment of the `done` of a loop that opens at `segments[at]` (the last segment when none
    closes it), or None when no loop opens there; read with backslash-newlines joined (#3032)."""
    if not _loop_opens(_joined(segments[at][1])):
        return None
    depth = 0
    for k in range(at, len(segments)):
        text = _joined(segments[k][1])
        depth += bool(_loop_opens(text)) - bool(_LOOP_CLOSE.match(text))
        if depth <= 0:
            return k
    return len(segments) - 1


def _plain_move(argv: list[str]) -> bool:
    """Whether a command's first reading is a `cd`, `pushd` or `popd` the segment walk follows itself."""
    return (argv[:1] in (["cd"], ["pushd"]) and len(argv) > 1) or argv[:1] == ["popd"]


def _line_moves(text: str, defined: dict[str, list[str]], depth: int) -> bool:
    """Whether a command line run in this shell — an `eval`'s words, a trap's or a callback's command, a
    function's body — may move it (#3032). Past the depth it reads, it may."""
    if depth > _MAX_DEPTH:
        return True
    _text, _docs, found, _segments, cmds = _parsed(_joined(text))
    inner = {name: [*defined.get(name, []), *found.get(name, [])] for name in {*defined, *found}}
    env = sw.Env({}, None)
    # A function the text defines may run later, by a name the walk does not know (`eval 'h() { cd D; }'; h`).
    return any(_line_moves(body, inner, depth + 1) for bodies in found.values() for body in bodies) or any(
        _hides_a_move(argv, inner, depth + 1) for cmd in cmds for argv in sw.argvs(cmd.words, env))


def _hides_a_move(argv: list[str], defined: dict[str, list[str]], depth: int = 0) -> bool:
    """Whether one reading of a command may move the shell (#3032): a `cd`, `pushd` or `popd` behind
    `builtin`, `command` or a keyword too, a `.` or `source`, a command word it cannot read, and an
    `eval`, a trap, a `mapfile -C` callback or a function of the line whose command line may."""
    k = 0
    while k < len(argv) and not isinstance(argv[k], sw.Unread) and argv[k] in _STARTS_A_COMMAND:
        k += 1
        while k < len(argv) and not isinstance(argv[k], sw.Unread) and argv[k].startswith("-") and argv[k] != "-":
            k += 1  # `command -p`, `time -p`
    if k >= len(argv):
        return False
    head, rest = argv[k], [str(w) for w in argv[k + 1:]]
    if isinstance(head, sw.Unread) or head in (".", "source", "cd", "pushd", "popd"):
        return True
    if os.path.basename(head) == "eval":
        return _line_moves(" ".join(rest[1:] if rest[:1] == ["--"] else rest), defined, depth)
    if head == "alias":  # a word an alias makes, where `expand_aliases` is on, runs its value
        return any(_line_moves(word.split("=", 1)[1], defined, depth) for word in rest if "=" in word)
    handed = sw.trap_command(rest) if head == "trap" else sw.mapfile_callback(rest) if head in (
        "mapfile", "readarray") else None
    if handed is not None:
        return _line_moves(handed, defined, depth)
    return head in defined and any(_line_moves(body, defined, depth) for body in defined[head])


# A function body that runs only these, by a plain name no function of the line takes, writes nowhere
# but a terminal or /dev/null, and opens no heredoc, discards nothing and writes no script, whatever
# its arguments (#2176 extra review). The installer's display helpers are called hundreds of times
# with different text; read at every call, they took the installer past the readings bound.
_QUIET_COMMANDS = frozenset({
    "echo", "printf", "local", "declare", "typeset", "readonly", "return", "true", "false", ":", "test",
    "[", "[[", "let", "shift", "read", "mapfile", "readarray", "break", "continue", "unset", "date",
    "tput", "wc", "tr", "cut", "sleep", "basename", "dirname", "seq", "kill", "exit", "grep", "tail",
    "head", "paste", "id", "nproc", "uname", "hostname",
    # Reserved words the shared reader leaves in a command's place.
    "done", "fi", "esac", "then", "else", "elif", "do", "{", "}", "!"})
# Arithmetic, which the shared reader reads as commands (`(( n > 0 ))` as `n` writing to `0`). Only
# what reads as arithmetic, two operands never side by side (`git reset` is no arithmetic), is taken
# for it; a command substitution inside it is kept and read.
_ARITHMETIC = re.compile(r"\$?\(\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\)\)")
_QUIET_TARGET = re.compile(r"\d*-?|/dev/(?:null|stdout|stderr|tty)")
_TEST = re.compile(r"\[\[((?:[^\]\n]|\](?!\]))*)\]\]")
_ELEMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\[[^\]]*\]\+?=")
# A case's patterns, after its `in` or a `;;`, which the shared reader reads as commands; and its header.
_CASE_PATTERN = re.compile(r"(\bin|;;&?|;&)(\s*)\(?[^\s()|;&<>]+(?:\s*\|\s*[^\s()|;&<>]+)*\)")
_CASE_HEADER = re.compile(r"\bcase(\s+\S+\s+)in\b")


def _arithmetic(inner: str) -> bool:
    """Whether the text inside `((…))` or `$((…))` reads as arithmetic, its substitutions as numbers."""
    for sub in sw.substitutions(inner):
        inner = inner.replace(f"$({sub})", "0").replace(f"`{sub}`", "0")
    return not re.search(r"[\w\]}]\s+[A-Za-z_$]|-[A-Za-z]|[`;&|<>]{2}|[;`]", inner)


def _without_arithmetic(text: str) -> str:
    """`text` with its arithmetic and its `[[ … ]]` tests, which the shared reader splits at a `&&`,
    replaced by a quiet `:` and the command substitutions they hold."""
    def quiet(m: re.Match) -> str:
        inner = m.group(0).lstrip("$")[2:-2]
        return " : " + "".join(f" $({sub})" for sub in sw.substitutions(inner)) if _arithmetic(inner) else m.group(0)

    def test(m: re.Match) -> str:
        return " : " + "".join(f" $({sub})" for sub in sw.substitutions(m.group(1)))
    return _TEST.sub(test, _ARITHMETIC.sub(quiet, text))


@functools.lru_cache(maxsize=4096)
def _quiet_parse(body: str) -> frozenset[str] | None:
    """The command words a function body runs, its substitutions' included; None when one is not a
    plain word, or the body writes a file, opens a heredoc or holds a command it cannot finish."""
    if body[:1] == "(" and body[-1:] == ")" and _arithmetic(body[1:-1]):  # the inside of a `$((…))`
        body = f" : {body[1:-1]} "
    text = _CASE_HEADER.sub(r": \1;", _CASE_PATTERN.sub(r"\1\2", _without_arithmetic(body)))
    if re.search(r"(?<!<)<<(?!<)", text):
        return None
    names: set[str] = set()
    for _op, segment in sw.split(text):
        cmd = sw.simple(segment)
        if cmd.unterminated:
            return None
        for op, target in cmd.redirections:
            if ">" in op and (target is None or not _QUIET_TARGET.fullmatch(target.raw)):
                return None
        words = list(cmd.words)
        while words and _ELEMENT.match(words[0].raw):  # `a[i]=x` assigns an element, and runs nothing
            words = words[1:]
        if [w.text for w in words[:2]] in (["command", "-v"], ["command", "-V"]):  # a lookup runs nothing
            words = []
        if words and not (words[0].bare and words[0].text.startswith("-")):  # `-z`: no command bash finds
            if not words[0].bare:
                return None
            names.add(words[0].text)
    for inner in sw.substitutions(text):
        more = _quiet_parse(inner)
        if more is None:
            return None
        names |= more
    return frozenset(names)


@functools.lru_cache(maxsize=4096)
def _nesting(body: str) -> int:
    """How deep the substitutions in `body` nest, as the discard judge reads them."""
    return max((1 + _nesting(inner) for inner in sw.substitutions(body)), default=0)


def _inert(body: str, defined: dict[str, list[str]], depth: int | None,
           visiting: frozenset[str] = frozenset()) -> bool:
    """Whether a body the discard judge would read at `depth` runs nothing but `_QUIET_COMMANDS` and
    functions of `defined` that do the same, whatever arguments it is given, all within the depth the
    judge reads: then reading it can find no discard. Past that depth the judge refuses, and so this
    answers False; in a script `depth` is None, and a body of quiet builtins is skipped at any depth."""
    names = _quiet_parse(body)
    deepest = None if depth is None else depth + _nesting(body)
    if names is None or (deepest is not None and deepest > _MAX_DEPTH):
        return False
    for name in names:
        if name in defined:
            if (deepest is not None and deepest >= _MAX_DEPTH) or name in visiting or not all(
                    _inert(b, defined, None if deepest is None else deepest + 1, visiting | {name})
                    for b in defined[name]):
                return False
        elif name not in _QUIET_COMMANDS:
            return False
    return True


def _written_first(argv: list[str]) -> list[str]:
    """What one command writes before a script it may then run: `_write_targets`, but for a shell
    only the paths among the arguments it hands its script. Its `-c` string is judged where it runs,
    writes and all; its `-e` is errexit, no program; the script it runs it does not write (#2176
    review: every script behind `bash -c` or `bash -e` was refused as one it cannot read)."""
    from ask_before_push import _SHELLS

    runs = _unwrap(argv)
    if not runs or os.path.basename(runs[0]) not in _SHELLS:
        return _write_targets(argv)
    rest, k, script = _drop_redirects(runs[1:]), 0, 1
    while k < len(rest) and rest[k].startswith(("-", "+")) and rest[k] not in ("-", "--"):
        short = not rest[k].startswith("--")
        script = 0 if short and "s" in rest[k][1:] else script  # `-s`: stdin is the script
        k += 2 if (short and ("o" in rest[k][1:] or "O" in rest[k][1:])) or rest[k] in (
            "--rcfile", "--init-file") else 1
    k += 1 if rest[k:k + 1] in (["-"], ["--"]) else 0
    return [p for a in rest[k + script:] for p in [*_EMBEDDED_PATH_RE.findall(a), *([a] if "/" in a else [])]]


# The word xargs or `find -exec` hands the command it runs: one this guard cannot read (#2177).
_HANDED_ON = sw.Unread("<a word xargs or find hands on>") if sw else ""
_XARGS_LONG_VALUE = {"--arg-file", "--delimiter", "--max-args", "--max-procs", "--max-chars", "--process-slot-var"}


def _handed_on(argv: list[str]) -> list[list[str]]:
    """The commands xargs and `find -exec` run, as the push gate reads them through: what they hand
    on is `_HANDED_ON`, at the end or where xargs' `-I` or find's `{}` puts it."""
    if argv[:1] == ["coproc"] and len(argv) > 2:  # `coproc NAME ( … )`: the reader drops the parentheses
        return [argv[2:]]
    runs = _unwrap(argv)
    name = os.path.basename(runs[0]) if runs else ""
    if name == "find":
        return [[_HANDED_ON if "{}" in word else word for word in run] for run in _find_parts(runs)[1]]
    if name != "xargs":
        return []
    i, replace = 1, None
    while i < len(runs) and runs[i].startswith("-") and runs[i] != "-":
        option = runs[i]
        if option == "--":
            i += 1
            break
        if option.startswith("--"):
            long, eq, value = option.partition("=")
            replace = (value if eq else "{}") if long == "--replace" else replace
            i += 2 if long in _XARGS_LONG_VALUE and not eq else 1
            continue
        for k, letter in enumerate(option[1:], 2):
            if letter in "adEILnPs":  # a letter that takes a value ends the cluster
                value = option[k:] or (runs[i + 1] if i + 1 < len(runs) else "")
                i += 0 if option[k:] else 1
                replace = value if letter == "I" else replace
                break
            if letter in "eil":  # a value glued, or none
                replace = (option[k:] or "{}") if letter == "i" else replace
                break
        i += 1
    inner = runs[i:] or ["echo"]
    if replace:
        return [[_HANDED_ON if replace in word else word for word in inner]]
    return [[*inner, _HANDED_ON]]


def _script_loss(argv: list[str], stdin: list[str], piped: bool, status: list[str] | None, tree: str,
                 seen: _ScriptsRead, script: bool, home: bool = True, literal: bool = False) -> tuple[str, list[str]] | None:
    """(what a script this command runs discards, the work it would take with it), the script found
    as the push gate finds one (#2176): `bash`/`sh`/`source`/`.` with a file, a `.sh` in the
    command's place, a shell's stdin. It runs where the command stands, in a shell of its own, so it
    is judged from there with no variable or function of this line. A path under `~` or `$HOME` is
    found in this shell's home, unless the line gives HOME a value of its own (`home` False). Words
    that are not `literal` come from variables this reader may track wrongly (`unset`, `local`,
    `read`, `printf -v`), and dash hands `.` or `source` no words: then a script the line itself
    runs is read with those words and with its arguments unknown, and either reading refuses
    (#2366 review); one run from inside a script is read once, as the installer's readings ask.

    A script the command line itself runs that it cannot read reaches every change, as a subcommand
    it cannot read does: a path built from a variable, one not found here (bash looks in PATH too),
    one past the push gate's size or unreadable, a shell fed by a command other than `cat`. So do,
    at any depth, a script this command writes before it runs it (`_run_written`, in a script too, a
    file not there yet or a target held in a variable: #2373, #2399), and the scripts of one command
    past their number or their readings. A script it cannot find from INSIDE a script it reads
    refuses nothing, as in the push gate: the preflight sources its own library through a variable.
    A file another process changes between this reading and the run is beyond what a reading can see.

    A script named on the command is read with the words after it as its `$1`… (#2366, item 3): a
    script with none is read as before, its `$1`… unknown (a `source` or `.` keeps the arguments of
    whoever runs it, which are not known here)."""
    from pathlib import Path

    from ask_before_push import _MAX_SCRIPTS, _ByPath, _resolve, _scripts_run, _shell_script

    for name in _scripts_run(list(argv), stdin or ([_PIPED] if piped else [])):
        try:
            found = None if name == _PIPED else _resolve(name, [] if tree == _UNKNOWN_TREE else [Path(tree)], home)
        except sw.PastCap:  # a script past the size it reads: a bound, refused in a script too (#2228 final review)
            loss = _bound_loss(tree, status, seen)
            if loss:
                return loss
            continue
        # A file a script runs by its path is not read (#2228, below): one copied there from a file as
        # it is (`_copies_a_file`) is no other, there or not yet, but one the script made itself is
        # (#2373), and so is a copy of a file it wrote or a link.
        copies = not (script and isinstance(name, _ByPath))
        if name != _PIPED and _run_written(name, found, tree, seen, script, copies):
            # Written before it runs, here or by a script it reads, that file absent or not (#2373):
            # refused in a script too, where one it cannot find otherwise refuses nothing.
            # In a tree the line made, it may `cd` back out: judged where the line started (#2434).
            loss = _bound_loss(tree, status, seen)
            if loss:
                return loss
            if found is None:
                continue
            # A file that is there is read as well, as it would be had nothing written it: a write
            # this guard cannot read is a glob that may name every path, an append keeps what the
            # file holds, and in a tree the line made or in a script the write refuses nothing.
        drifted = found is not None and not script and _in_written_tree(str(found), seen)
        at = argv.index(name) + 1 if argv.count(name) == 1 else None
        # Only words bash hands the script: not those of an rcfile, which gets none, nor a redirection,
        # nor a word this cannot read, such as what `xargs` or `find -exec` adds, or one bash cuts at a
        # NUL (#2366 review).
        known = at is not None and at < len(argv) and (at < 2 or str(argv[at - 2]) not in ("--rcfile", "--init-file"))
        params = argv[at:] if known and not any(
            isinstance(w, sw.Unread) or "<" in w or ">" in w or "\0" in w or re.fullmatch(r"\{[A-Za-z_]\w*\}", w) for w in argv[at:]) else None
        # Words this reader may track wrongly, and a sourced file's, which may see other arguments, are
        # read with the arguments and as unknown on the command line, inside a script as unknown only.
        twice = params is not None and (not literal or str(argv[0]) in (".", "source"))
        if twice and script:
            params, twice = None, False
        seen.effect_looks += 1  # whether it was read already depends on all the command did (#3047)
        if isinstance(name, _ByPath) and not drifted and (script or found is None or not _shell_script(found)):
            # A file run by its path is read only when it is a shell script the line itself runs
            # (#2228): read inside a script too, the helper the installer installs and runs took it
            # past the alarm on its readings. One not found here and not written first does not run.
            continue
        elif found is None:
            loss = _unread_loss(tree, status, script and not isinstance(name, sw.Many), _SCRIPT_UNREAD, fresh=seen.fresh)
        elif drifted:
            loss = _unread_loss(tree, status, what=_SCRIPT_UNREAD, fresh=seen.fresh)
        elif (found, tree, _effects(seen), key := None if params is None else _frozen(params)) in seen.paths and (
                not twice or (found, tree, _effects(seen), None) in seen.paths):
            continue  # read already, and nothing the command did since can make it run another (#2366)
        elif (found, tree) not in (read := {(f, t) for f, t, _effects_then, _args in seen.paths}) and len(read) >= _MAX_SCRIPTS:
            loss = _bound_loss(tree, status, seen)
        else:
            seen.paths.update({(found, tree, _effects(seen), key), (found, tree, _effects(seen), None)} if twice else
                              {(found, tree, _effects(seen), key)})
            seen.shells.append(_shell_running(argv, name, found, seen))
            # The second reading starts from what the first did: the files the first wrote and the trees
            # it moved are not the second's, nor the scripts it read, whose writes the second must make
            # again, as with `set --` (#2366 review).
            marks = (seen.written, seen.recipes, seen.written_trees, seen.paths, seen.fresh, seen.bodies)
            kept = ([m.copy() for m in marks], dict(seen.stashed), seen.start) if twice else None
            try:
                body = found.read_text(encoding="utf-8", errors="replace")
                loss = None
                for b in _with_aliases(body):  # the body as bash may run it, its aliases written out too (#2547)
                    loss = _judge_discard(b, status, tree, params=params, seen=seen, script=True)
                    if not loss and kept:
                        first = [set(m) for m in marks[:4]]
                        for now, before in zip(marks, kept[0], strict=True):
                            now.clear()
                            set.update(now, before) if isinstance(now, _Written) else now.update(before)
                        seen.stashed.clear()
                        seen.stashed.update(kept[1])
                        seen.start = kept[2]
                        loss = _judge_discard(b, status, tree, params=None, seen=seen, script=True)
                        for now, wrote in zip(marks[:4], first, strict=True):
                            now.update(wrote)  # what either reading wrote counts for the commands after it
                    if loss:
                        break
            except OSError:
                loss = _unread_loss(tree, status, what=_SCRIPT_UNREAD, fresh=seen.fresh)
            except _ScriptTooLarge:
                loss = _bound_loss(tree, status, seen)
            finally:
                seen.shells.pop()
        if loss:
            return loss
    return None


def _shell_running(argv: list[str], name: str, found: "object", seen: _ScriptsRead) -> str:
    """The shell that runs a script this command runs, as far as the command shows it: `bash`, the
    `#!` of one run by its path, or for `source` and `.` the shell of the script that sources it;
    "" where it cannot tell (a source on the line: `sh -c '. ./x'` reads like `bash -c`; a script
    with no `#!` run by its path, which bash and sh each run in themselves)."""
    from ask_before_push import _ByPath

    runs = _unwrap(argv)
    first = os.path.basename(str(runs[0])) if runs else ""
    if isinstance(name, _ByPath) or (runs and str(runs[0]) == str(name)):  # run by its path: its `#!`
        try:
            with open(str(found), "rb") as fh:
                head = fh.read(256).split(b"\n", 1)[0]
        except OSError:
            return ""
        words = [w.rsplit("/", 1)[-1] for w in head[2:].decode(errors="replace").split()
                 ] if head.startswith(b"#!") else []
        words = words[1:] if words[:1] == ["env"] else words
        return "bash" if words[:1] == ["bash"] else ""
    if first in ("source", "."):
        return seen.shells[-1] if seen.shells else ""
    return "bash" if first == "bash" else ""


def _recipe_loss(argv: list[str], status: list[str] | None, tree: str, seen: _ScriptsRead,
                 script: bool) -> tuple[str, list[str]] | None:
    """(what a make target or an npm script this command runs discards, the work it would take with
    it), read as the push gate reads them (#2228): each recipe a script of its own, judged where it
    runs. A makefile or a package.json the line names and this cannot read refuses, as a script does."""
    from pathlib import Path

    from ask_before_push import _recipes_run

    # A make or an npm where it stands cannot be read runs a makefile or a package.json it cannot
    # read, not the checkout's (#2560 review).
    if argv and tree == _UNKNOWN_TREE and os.path.basename(str(argv[0])) in {"make", "gmake", "npm"}:
        return _unread_loss(tree, status, script, _SCRIPT_UNREAD, fresh=seen.fresh)
    try:
        recipes = _recipes_run(list(argv), Path(_ROOT if tree == _UNKNOWN_TREE else tree))
    except sw.PastCap:  # past a makefile's size, its rules or npm's readings: refused in a script too (#2228 final review)
        return _bound_loss(tree, status, seen)
    # A makefile in a directory it cannot read, or in a work tree a git command before rewrote.
    if recipes is None or (recipes and (tree == _UNKNOWN_TREE or not script and any(
            _in_written_tree(os.path.realpath(where), seen) for _text, where in recipes))):
        return _unread_loss(tree, status, script, _SCRIPT_UNREAD, fresh=seen.fresh)
    # Whether a recipe was read already depends on all the command did, which a reading of `set --`
    # or a script read twice may take back (#3047 review): a look at the effects, as a script's is.
    seen.effect_looks += bool(recipes)
    for text, where in recipes:
        if (text, str(where)) in seen.recipes:
            continue
        seen.recipes.add((text, str(where)))
        try:
            loss = next(filter(None, (_judge_discard(t, status, str(where), seen=seen, script=True)
                                      for t in _with_aliases(text))), None)  # (#2547)
        except _ScriptTooLarge:
            loss = _bound_loss(tree, status, seen)
        if loss:
            return loss
    return None


def _bound_loss(tree: str, status: list[str] | None, seen: _ScriptsRead) -> tuple[str, list[str]] | None:
    """What a script or a recipe past a bound of this guard reaches — its size, the readings, the
    number of scripts — refused in a script too (#2228 final review). In a tree the line made, the
    part it did not read may `cd` back out of it (#2434): the work where the command started counts."""
    if tree != _UNKNOWN_TREE and _within(tree, seen.fresh):
        tree = seen.start
    return _unread_loss(tree, status, what=_SCRIPT_UNREAD)


def _unread_loss(tree: str, status: list[str] | None, script: bool = False,
                 what: str = "a command nested deeper than this guard reads",
                 fresh: set[str] | None = None) -> tuple[str, list[str]] | None:
    """What a command this guard cannot read reaches: every change in the tree (#1943); nothing in
    a script (#2176), nor in a tree a clone or an init in the line made (`fresh`, #2229)."""
    if script or (tree != _UNKNOWN_TREE and _within(tree, fresh or set())):
        return None
    at_risk = _at_risk_in(_UNREAD_KIND, _ROOT if tree == _UNKNOWN_TREE else tree, status,
                          None if tree == _UNKNOWN_TREE else ())
    return (what, at_risk) if at_risk else None


def _unknown_where(call: "sw.GitCall", tree: str) -> bool:
    """True when the tree one git call runs in is a directory this guard cannot read."""
    unknown, remapped = tree == _UNKNOWN_TREE, False
    for cdir in call.cdirs:
        remapped = remapped or isinstance(cdir, sw.Remapped)  # no directory after it clears it (#2560)
        unknown = remapped or isinstance(cdir, sw.Unread) or (unknown and not cdir.startswith(("/", "~")))
    return unknown or any(isinstance(v, sw.Unread) for v in (call.git_dir, call.work_tree))


def _discarded(call: "sw.GitCall", tree: str, status: list[str] | None,
               stashed: dict[str, bool], start: str = _ROOT, fresh: set[str] | None = None) -> tuple[str, list[str]] | None:
    """(what one git call discards, the work it would take with it), or None; `tree` is where it
    runs, `stashed` the trees a `git stash` earlier in the command emptied into the stash, `start`
    where the command started, where a `cd` to a directory that is not there leaves it, and `fresh`
    the trees a clone or an init before it made, which hold no work (#2229)."""
    where, unknown, remapped = tree, tree == _UNKNOWN_TREE, False
    for cdir in call.cdirs:
        remapped = remapped or isinstance(cdir, sw.Remapped)  # no directory after it clears it (#2560)
        unknown = remapped or isinstance(cdir, sw.Unread) or (unknown and not cdir.startswith(("/", "~")))
        where = os.path.normpath(os.path.join(where, os.path.expanduser(cdir)))
    if not unknown and call.git_dir is None and call.work_tree is None and _within(where, fresh or set()):
        return None
    where = where if os.path.isdir(where) else start
    # The repository and the tree it names, from wherever the command runs (#1943); one it cannot
    # read, or a directory it cannot, is a status it cannot ask for.
    git_opts: tuple[str, ...] | None = None if unknown else ()
    work = where
    for flag, value in (("--git-dir", call.git_dir), ("--work-tree", call.work_tree)):
        if value is None or git_opts is None:
            continue
        if isinstance(value, sw.Unread):
            git_opts = None
            continue
        path = os.path.normpath(os.path.join(where, os.path.expanduser(value)))
        git_opts = (*git_opts, f"{flag}={path}")
        work = path if flag == "--work-tree" else work
    sub, args = call.sub, call.args
    if sub == "stash" and (not args or args[0] in ("push", "save") or args[0].startswith("-")):
        stashed[work] = stashed.get(work, False) or any(
            a in ("-u", "-a", "--all") or _spells(a, "--include-untracked", "stash") for a in args)
    # A name that may be an alias a `-c` it cannot read defines is a subcommand it cannot read.
    unread = isinstance(sub, sw.Unread) or (
        any(isinstance(key, sw.Unread) for key, _value in call.config) and str(sub) not in _git_builtins())
    kind = _UNREAD_KIND if unread else _discard_kind(["git", str(sub), *args])
    if not unread and kind in (None, "clean -f"):
        kind = _unread_argument(str(sub), args) or kind
    if not kind:
        return None
    at_risk = _at_risk_in(kind, where, status, git_opts)
    if kind.startswith("stash ") and work in stashed and status is None:
        # `git stash && git stash drop`: the work the first one saved is what the second deletes.
        untracked = stashed[work]
        at_risk += [ln for ln in _porcelain(where, git_opts=git_opts)
                    if not ln.startswith("!!") and (untracked or not ln.startswith("??"))]
    if kind == "apply -R":
        reached = _patch_paths(args, where)
        at_risk = [ln for ln in at_risk if reached is None or ln in (_STATUS_UNAVAILABLE, _TREE_UNKNOWN)
                   or any(_c_unquoted(p) in reached for p in ln[3:].split(" -> "))]
    ref = _named_ref(["git", str(sub), *args], kind, work)
    if ref and _moves_to_other_commit(ref, where, git_opts):
        moves = " — and the branch moves to it" if kind == "reset --hard" else ""
        at_risk = [*at_risk, f"every file that differs in `{ref}`, which is not HEAD{moves}"]
    return (f"{sub} ({kind})" if kind in (_UNREAD_KIND, _UNREAD_ARG) else kind, at_risk) if at_risk else None


# ── Names the command itself gives a value (#1370) ────────────────────────────────────────────────
#
# `f=backend/app/services/fx.py; sed -i … "$f"` and `for f in a b; do sed -i … "$f"; done` reach
# the hook as `$f`, which no rule names. A variable this command ASSIGNS is not unknown: its values
# are right there, so each is judged in the variable's place.
_VAR_RE = re.compile(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)\}?")


def _assigned(command: str, outer: dict[str, list[str]] | None = None, refills: bool = False,
              args: "sw.Env | None" = None) -> dict[str, list[str]]:
    """name -> the values this command gives it: an assignment (one after `export`, `declare` and
    their kind too), or a `for … in` list, read by the reader the guards share (#1943); `outer` holds
    what an enclosing line set."""
    # `$CLAUDE_PROJECT_DIR` IS THIS CHECKOUT (#1370): the hook is run from inside it, so the value is
    # known — and a path spelled through it matched nothing while the variable stood unresolved.
    # Watched (`_Vars`, #3047): the looks of this line and of every line judged inside it are noted
    # in the log of the variables it was handed, or in a new one; copying them in is no look.
    base = _Vars([("CLAUDE_PROJECT_DIR", [_ROOT])], outer.log if isinstance(outer, _Vars) else None)
    dict.update(base, dict.items(outer) if outer is not None else ())
    return sw.assignments(command, base, refills, args)


# How many readings of one word the judges below follow (#1943 review). Past it, the word is one
# they cannot read and refuse, never a list cut short: the cut used to drop a value unjudged.
_MAX_READINGS = 256
_TOO_MANY = "$<more values than this guard reads>"
_TOO_MANY_WHY = "a variable this command gives more values than this guard reads"


def _substituted(token: str, assigned: dict[str, list[str]]) -> list[str]:
    """The token with every variable this command assigned replaced by each of its values; `[_TOO_MANY]`
    when that is more readings than are judged, or a variable grew past what the shared reader follows.
    A value that names another assigned variable is replaced again, as `eval` expands it (#2177)."""
    results = [token]
    for _round in range(_MAX_DEPTH):
        names = list(dict.fromkeys(n for r in results for n in _VAR_RE.findall(r)))
        if not names or any(n not in assigned for n in names):
            return results
        for name in names:
            values = assigned[name]
            if any(isinstance(v, sw.Many) for v in values) or len(results) * len(values) > _MAX_READINGS:
                return [_TOO_MANY]
            # `$X`, `${X}`; `${X:-default}` is the value or, in a shell the value does not reach (a
            # string handed to `bash -c`), the default; `${X:+word}` is the word or nothing (#2177).
            pattern = re.compile(r"\$(?:\{" + re.escape(name) + r"(?:(:?[-=?+])([^}]*))?\}|"
                                 + re.escape(name) + r"(?![A-Za-z0-9_]))")
            results = list(dict.fromkeys(pattern.sub(lambda m, v=v, k=k: _readings(m, v)[k], r)
                                         for r in results for v in values for k in (0, 1)))
    return results


def _readings(m: re.Match[str], value: str) -> tuple[str, str]:
    """The two things one `$X`/`${X…}` may become when X holds `value`."""
    op, word = m.group(1), m.group(2)
    if op is None or op.endswith("?"):
        return value, value
    return (word, "") if op.endswith("+") else (value, word)


def _listed(value: str) -> list[str]:
    """The paths the listers in a value's substitutions draw their names from (#1943 review): `for f
    in $(ls <file>)` writes what `ls` lists, as `sed -i … $(ls <file>)` does. A substitution that is
    no lister adds nothing, and the value stays the word it is."""
    out: list[str] = []
    for body in sw.substitutions(value):
        try:
            argv = shlex.split(body, comments=True)
        except ValueError:
            argv = body.split()
        out += _lister_paths(argv) or []
    return out


def _find_parts(argv: list[str]) -> tuple[list[str], list[list[str]], bool, list[str]]:
    """(roots, commands run by -exec/-ok, whether it -deletes, files -fprint writes)."""
    rest = argv[1:]
    roots: list[str] = []
    i = 0
    while i < len(rest) and not rest[i].startswith(("-", "(", "!")):
        roots.append(rest[i])
        i += 1
    execs: list[list[str]] = []
    prints: list[str] = []
    deletes = False
    while i < len(rest):
        a = rest[i]
        if a in {"-exec", "-execdir", "-ok", "-okdir"}:
            j = i + 1
            inner: list[str] = []
            while j < len(rest) and rest[j] not in {";", "+", "\\;"}:
                inner.append(rest[j])
                j += 1
            execs.append(inner)
            i = j + 1
            continue
        if a == "-delete":
            deletes = True
        if a in {"-fprint", "-fprint0", "-fprintf", "-fls"} and i + 1 < len(rest):
            prints.append(rest[i + 1])
        i += 1
    return (roots or ["."]), execs, deletes, prints


# The producer side of `… | xargs <writer>`: commands that print file NAMES drawn from the paths
# they are given. Their paths are the scope; anything else feeding xargs (`cat list`, a file of
# names) is a list the guard cannot read, and a writer fed from it is refused.
_LISTERS = {"grep", "egrep", "rg", "find", "fd", "ls", "git"}
# The options that take the next word as their value. `-i`, `-e`, `-l` and their long names take
# one only glued (`-i{}`, `--replace=X`): `xargs -i sed …` runs sed (#2228).
_XARGS_VALUE_FLAGS = {"-I", "-n", "-L", "-P", "-s", "-d", "-a", "-E", "--max-args", "--max-procs",
                      "--delimiter", "--arg-file", "--max-chars", "--process-slot-var"}
_ITEM = "\x00XARGS-ITEM\x00"


def _xargs_writes_items(argv: list[str]) -> tuple[bool, str | None]:
    """(does the command xargs runs write to the items it is fed, a `-a FILE` it reads them from)."""
    i = 1
    replace: str | None = None
    arg_file: str | None = None
    while i < len(argv) and argv[i].startswith("-"):
        a = argv[i]
        if a == "-I" and i + 1 < len(argv):
            replace = argv[i + 1]
        elif a.startswith("-I") and len(a) > 2:
            replace = a[2:]
        elif a.startswith("-i") or a.split("=", 1)[0] == "--replace":
            replace = a[2:] if a.startswith("-i") and len(a) > 2 else a.partition("=")[2] or "{}"
        if a in {"-a", "--arg-file"} and i + 1 < len(argv):
            arg_file = argv[i + 1]
        i += 2 if a in _XARGS_VALUE_FLAGS else 1
    inner = argv[i:] or ["echo"]
    inner = [t.replace(replace, _ITEM) for t in inner] if replace else inner + [_ITEM]
    return any(_ITEM in t for t in _write_targets(inner)), arg_file


def _lister_paths(argv: list[str]) -> list[str] | None:
    """The paths a lister draws its names from, or None when this is not a lister."""
    argv = _unwrap(argv)
    if not argv:
        return None
    name = os.path.basename(argv[0])
    rest = [a for a in argv[1:] if not a.startswith("-")]
    if name in {"grep", "egrep", "rg"}:
        has_pattern_flag = any(a.startswith(("-e", "-f", "--regexp", "--file")) for a in argv[1:])
        paths = rest if has_pattern_flag else rest[1:]
        return paths or ["."]
    if name in {"find"}:
        return _find_parts(argv)[0]
    if name in {"fd"}:
        return rest[1:] or ["."]
    if name == "ls":
        return rest or ["."]
    if name == "git":
        sub_rest, cdir = _git_split(argv[1:])
        words = [a for a in sub_rest if not a.startswith("-")]
        if words[:1] in (["ls-files"], ["diff"], ["grep"]):
            paths = words[2:] if words[0] == "grep" else words[1:]
            base = cdir or "."
            return [os.path.join(base, p) for p in paths] or [base]
    return None


def _judge(command: str, cwd: str = _ROOT, known: bool = False,
           depth: int = 0, outer: dict[str, list[str]] | None = None, forget: bool = False) -> tuple[str, str] | None:
    """Return (offending path, rule label) for the first write that reaches a STOP path.

    `cwd` and `known` are where the shell stands and whether this hook can know it (`_cd`); a
    command handed over as a string is judged from where it was handed over, `depth` levels down,
    with the variables the line that hands it over set (`outer`, #2177). With `forget`, a `cd` stops
    counting past a `)` or on a line that may move the shell unseen (#3032); a line like that is judged
    both ways, since either may be where bash stands, and a hit of either refuses.
    """
    # Past four levels of commands handed over or substituted it reads no further, and refuses: it
    # used to pass what it did not read, so `eval` x 5 `rm <a STOP path>` went through (#2504 review).
    if depth > _MAX_DEPTH:
        return (_UNSEEN, "a command nested more than four levels deep, which it does not read")
    assigned = _assigned(command, outer)
    text, docs = _heredocs(command)

    def judged(token: str, where: str, sure: bool) -> tuple[str, str] | None:
        for value in _substituted(token, assigned):
            if value == _TOO_MANY:
                return (_UNSEEN, _TOO_MANY_WHY)
            for expanded in _expansions(value, where):
                for candidate in _norm_candidates(expanded, where, sure):
                    label = _stop_label(candidate)
                    if label:
                        return (token, label)
            for listed in _listed(value) if value != token else []:
                hit = _scope_hit(listed, where, sure)
                if hit:
                    return (hit[0], hit[1])
        return None

    def scope(paths: list[str] | None, where: str, sure: bool, what: str) -> tuple[str, str] | None:
        if paths is None:
            return (_UNSEEN, what)
        for path in paths:
            for value in _substituted(path, assigned):
                if value == _TOO_MANY:
                    return (_UNSEEN, _TOO_MANY_WHY)
                for expanded in _expansions(value, where) + (_listed(value) if value != path else []):
                    hit = _scope_hit(expanded, where, sure)
                    if hit:
                        return (hit[0], hit[1])
        return None

    # A heredoc body is judged whole, not per segment: a script is no list of shell commands. A path
    # in a script fed to an interpreter is a write; a shell's body is a command of its own; and an
    # unquoted data heredoc still runs the `$(…)` in it.
    for kind, body, quoted in docs:
        if kind == "code":
            for token in _code_paths(body):
                for candidate in _norm_candidates(token, cwd, known):
                    label = _stop_label(candidate)
                    if label:
                        return (token, label)
        if kind == "shell" or not quoted:
            for inner_text in [body] if kind == "shell" else _substitutions(body):
                hit = _judge(inner_text, cwd, known, depth + 1, assigned)
                if hit:
                    return hit
    # A command inside `$(…)`, backticks or a process substitution runs where this one does (#1370).
    for body in _substitutions(text):
        hit = _judge(body, cwd, known, depth + 1, assigned)
        if hit:
            return hit

    # Split WITH the operators: the producer of `… | xargs` is the segment before the pipe.
    pieces = _split_outside_quotes(text)
    previous: str | None = None
    # Past a `)` after a `cd`, the shell may be back where the subshell started, and on a line that may
    # move it where no segment shows it, anywhere (#3032): a relative path is judged as if no `cd` came.
    unseen = _moves_unseen(text)
    if not forget and (unseen or ")" in text or "|" in text or "&" in text):
        hit = _judge(command, cwd, known, depth, outer, forget=True)
        if hit:
            return hit
    moved, last = False, ""
    resume: dict[int, tuple[str, bool]] = {}  # the piece past a backgrounded list's `&`, and where it starts
    background = _background_ends(pieces)
    for index, (operator, segment) in enumerate(pieces):
        if not segment.strip():
            continue
        if index in resume:
            cwd, known = resume.pop(index)
        if forget and moved and (unseen or _shuts_a_paren(last)):
            cwd, known = _ROOT, False
        last = segment
        producer = previous if operator == "|" else None
        previous = segment
        argv = _tokens(segment)

        # Redirect targets first — they are written regardless of the command in front.
        for m in _REDIRECT_RE.finditer(_unfolded(segment)):
            hit = judged(m.group(1), cwd, known)
            if hit:
                return hit

        # A `cd` moves the directory later paths resolve against — `pushd` and `popd` too (#1370).
        # The directory itself (#1784): its repo-relative spelling put a cd OUT of the repo under the
        # repo root, so a clone's files were read as this checkout's.
        if argv[:1] in (["cd"], ["pushd"], ["popd"]):
            chained = index + 1 < len(pieces) and pieces[index + 1][0] == "&&"
            # In the forgetting pass a `cd` in a pipeline moves nothing, and one in a list a lone `&`
            # ends moves only that list (#3032 review).
            end = background[index] if forget else None
            if end is not None and end >= 0:
                resume.setdefault(end, (cwd, known))
            if not (forget and (_piped(pieces, index) or end == -1)):
                cwd, known = _cd(argv, cwd, known, assigned, chained)
            moved = True
            continue

        unwrapped = _unwrap(argv)
        verb = os.path.basename(unwrapped[0]) if unwrapped else ""

        # A COMMAND HANDED OVER AS A STRING IS A COMMAND (#1370): `eval "sed -i … <file>"` was a
        # word `eval` and a string no writer claimed. `bash -c` keeps the path scan below as well.
        inner = _command_string(unwrapped)
        if inner is not None:
            hit = _judge(inner, cwd, known, depth + 1, assigned)
            if hit:
                return hit
        # A here-string a shell reads is commands too (#2547): `bash <<<'rm install.sh'` wrote it.
        if re.fullmatch(_SHELLS, verb):
            for word in unwrapped[1:]:  # behind a descriptor too: `0<<<…`
                fed = re.match(r"(?:\d+|\{\w+\})?<<<", word)
                hit = fed and _judge(word[fed.end():], cwd, known, depth + 1, assigned)
                if hit:
                    return hit
        if verb == "eval":
            continue

        # `find <roots> -exec <writer> … {} ;` and `-delete` write to what find picks.
        if verb == "find":
            roots, execs, deletes, prints = _find_parts(unwrapped)
            picked = deletes
            for run in execs:
                for target in _write_targets(run) + _tree_targets(run):
                    if "{}" in target:
                        picked = True
                    else:
                        hit = judged(target, cwd, known)
                        if hit:
                            return hit
            for target in prints:
                hit = judged(target, cwd, known)
                if hit:
                    return hit
            if picked:
                hit = scope(roots, cwd, known, "")
                if hit:
                    return hit
            continue

        # `… | xargs <writer>` writes to the names the producer prints.
        if verb == "xargs":
            writes, arg_file = _xargs_writes_items(unwrapped)
            if writes:
                producer_argv: list[str] = []
                if producer is not None:
                    try:
                        producer_argv = _unwrap(shlex.split(producer, comments=True))
                    except ValueError:
                        producer_argv = []
                pverb = os.path.basename(producer_argv[0]) if producer_argv else ""
                if arg_file is None and pverb in {"echo", "printf"}:
                    items = [a for a in producer_argv[1:] if not a.startswith("-")]
                    for item in items[1:] if pverb == "printf" else items:
                        hit = judged(item, cwd, known)
                        if hit:
                            return hit
                    continue
                paths = None if arg_file is not None else _lister_paths(producer_argv)
                hit = scope(paths, cwd, known, "the names xargs is fed come from a list it cannot read")
                if hit:
                    return hit
            continue

        for target in _write_targets(argv):
            # A write list drawn from `$(…)` or backticks: the substitution's paths are the scope.
            if target.startswith(("$(", "`")):
                for found in re.findall(r"\$\(([^()]*)\)|`([^`]*)`", command):
                    body = found[0] or found[1]
                    try:
                        sub_argv = shlex.split(body, comments=True)
                    except ValueError:
                        sub_argv = body.split()
                    hit = scope(_lister_paths(sub_argv), cwd, known,
                                "the files come from a command substitution it cannot read")
                    if hit:
                        return hit
                continue
            hit = judged(target, cwd, known)
            if hit:
                return hit
        # A directory written under whole: a STOP path at or under it is a hit (#1370).
        hit = scope(_tree_targets(argv), cwd, known, "")
        if hit:
            return hit
    return None


# A line that may move the shell where no segment shows it (#3032): a `cd`, `pushd` or `popd` with a
# loop, a function, an `eval`, a trap, a `mapfile -C` callback or a `builtin` or `command` in front of
# it, and wherever it stands a `.` or `source`, or a command word that is an expansion. Read with
# quotes, backslashes and backslash-newlines taken out, as bash reads a reserved word.
_MOVE_WORD = re.compile(r"(?<![\w./-])(?:cd|pushd|popd)(?![\w./-])")
_MOVE_CARRIER = re.compile(r"(?<![\w./-])(?:for|while|until|select|function|eval|trap|mapfile|readarray|builtin|command"
                           r"|alias|BASH_ALIASES)(?![\w./-])|\S\s*\(\s*\)|\{")
_MOVE_ALWAYS = re.compile(r"(?<![\w./-])source(?![\w./-])|(?:^|[\s;&|(){}])\.(?=\s)"
                          r"|(?:^|[;&|(){}\n]|(?<![\w./-])(?:then|do|else|if|while|until|time|!)\s)\s*[$`]")


def _moves_unseen(text: str) -> bool:
    """Whether the line may move the shell where its segments do not show it (#3032)."""
    plain = re.sub(r"[\"'\\]", "", _joined(text))
    if _MOVE_ALWAYS.search(plain) or (_MOVE_WORD.search(plain) and _MOVE_CARRIER.search(plain)):
        return True
    # And as the discard rule reads it: any move but a `cd` that stands as the segment's own first word,
    # which this judge follows itself (`{cd,/x}`, `c${x:-}d /x`, `{ cd /x; }`, `X=1 cd /x`).
    _jt, _jd, found, segments, cmds = _parsed(_joined(text))
    env = sw.Env({}, None)
    for k in range(len(cmds)):
        end = _loop_end(segments, k)
        own = _tokens(segments[k][1])[:1] in (["cd"], ["pushd"], ["popd"])
        for j in range(k, end + 1) if end is not None else [k]:
            if any(_hides_a_move(argv, found) for argv in sw.argvs(cmds[j].words, env)) and (end is not None or not own):
                return True
    return False


def _shuts_a_paren(segment: str) -> bool:
    """Whether `segment` holds a `)` outside quotes: a subshell it closes takes its `cd` with it (#3032)."""
    quote, i = None, 0
    while i < len(segment):
        ch = segment[i]
        if quote:
            quote = None if ch == quote and (quote != '"' or segment[i - 1] != "\\") else quote
        elif ch == "\\":
            i += 1
        elif ch in "'\"`":
            quote = ch
        elif ch == ")":
            return True
        i += 1
    return False


# A write whose files the guard cannot see at all (a list read from a file, an unknown producer),
# and a judge that failed on the command.
_UNSEEN = "<files it cannot see>"
_FAILED = "<a judge that failed>"


# ── The third question: does this command RUN something the maintainer's hand owns? ──────────
#
# `private/plans/` holds the apply scripts, the measurement scripts for other boxes and the paste  # balance:allow-public
# commands — the things that exist precisely so that the MAINTAINER runs them, because they reach
# STOP paths or another machine. That rule was prose: "the assistant writes it, the maintainer
# runs it." Twice on 3 September 2026 the assistant ran them anyway, both times as a "dry"
# classification, and both times a script wrote into the working tree — once onto a paused
# branch's file, once AFTER a brake had been put into every script called `apply-*`, because the
# writer was called `patch-*`. A brake that lives in the script has to be in every script, and the
# next one is written by hand under a name nobody listed.
#
# So the brake sits on the boundary and keys on the PATH, never on a name: a command that
# executes, sources, or hands to an interpreter anything under `private/plans/` is refused.  # balance:allow-public
# Reading is not — `cat`, `sed -n`, `grep`, `ls`, `diff`, `tar`, `cp`, `rm`: the ways a file is
# inspected, copied or archived. FAIL-CLOSED: a command word this rule does not recognise, with a
# path under `private/plans/` beside it, is refused too, because both holes above were "a spelling  # balance:allow-public
# the guard did not anticipate". The cost is one refusal on an odd read; the alternative is a
# script that ran.
#
# What it cannot see, same as the rest of this file: a path held in a variable set by an EARLIER
# command, a working directory an earlier command's `cd` left behind, or a name assembled from
# pieces. A `cd` or a variable in THIS command is followed (#1370). The loop that ran the scripts is
# caught regardless — `find private/plans` names the directory in the same command as  # balance:allow-public
# `python3 "$f"`, and a runner with an unresolvable argument in such a command is refused. A copy or
# a link of a script, and `BALANCE_ROOT` aimed at this checkout, are judged below the lists
# (`_judge_plans_elsewhere`): by the file, not by its name.

_PLANS_DIR = "private/plans"  # balance:allow-public
_PLANS_TOKEN_RE = re.compile(
    rf"(?<![\w-])(?:{re.escape(_ROOT)}/|\./)?{_PLANS_DIR}(?=$|[/\s\"'`;|&<>()])"
)
# The directory at the END of a `cd` target, after whatever came first: `$CLAUDE_PROJECT_DIR/…`.
_PLANS_TAIL_RE = re.compile(r"(?:^|/)private/+(?:\./)*plans/*$")  # balance:allow-public
# A word that is an expansion as a whole: `$f`, `"$f"`, `${f}`, a backtick substitution.
_EXPANSION_WORD_RE = re.compile(r"""^["']?[$`]""")
# Anything that takes a file and RUNS it, or runs what it is handed.
_RUNNERS = {
    "python", "python2", "python3", "pypy", "pypy3", "bash", "sh", "zsh", "dash", "ksh", "ash", "hush", "mksh", "fish",
    "node", "nodejs", "npx", "uv", "uvx", "perl", "ruby", "php", "lua", "deno", "bun", "source",
    ".", "exec", "eval", "xargs", "make", "patch",
}
# Words in front of the command word that are not the command: keywords, env, wrappers.
_SKIP_WORDS = {
    "sudo", "env", "nohup", "time", "nice", "command", "builtin", "do", "then", "else", "elif",
    "while", "until", "if", "for", "!", "{", "(", "in",
}
# The ways a file is READ, copied, archived or removed without being run.
_READERS = {
    "cat", "head", "tail", "less", "more", "grep", "egrep", "fgrep", "ugrep", "rg", "ls", "wc",
    "diff", "cmp", "sha256sum", "sha1sum", "md5sum", "sort", "uniq", "cut", "tr", "tee", "echo",
    "printf", "stat", "file", "find", "du", "df", "realpath", "readlink", "basename", "dirname",
    "mkdir", "cp", "mv", "rm", "rmdir", "touch", "chmod", "chown", "tar", "gzip", "gunzip", "zip",
    "unzip", "cd", "pwd", "test", "[", "[[", "true", "false", "sed", "awk", "gawk", "git",
    "column", "nl", "od", "xxd", "strings", "jq", "date", "ln", "install", "split",
    # `gh` talks to GitHub and runs no local file; it earned its place here by refusing the
    # first commit of this very rule — the directory was in the pull request's TITLE.
    "gh",
}
_SED_EXEC_RE = re.compile(r"(?:^|[;\n])\s*[0-9,$/]*\s*e(?:\s|$)|/[a-zA-Z]*e[a-zA-Z]*$")


def _under_plans(token: str, cwd: str) -> bool:
    for candidate in _norm_candidates(token, cwd):
        if candidate == _PLANS_DIR or candidate.startswith(_PLANS_DIR + "/"):
            return True
    return False


def _spells_plans(token: str, cwd: str, assigned: dict[str, list[str]],
                  aliases: frozenset[str] | set[str] = frozenset()) -> bool:
    """Whether this word is a path into the plans directory, however it is spelled (#1370).

    Normalised, not matched: a doubled slash, a `./` segment, the rest of the path after a `cd` to
    its parent, and a variable this command assigns all reach the same directory, and the literal
    pattern saw none of them. The right-hand side of an assignment counts as well — `P=<dir>` names
    the directory as surely as `<dir>` does. So does a place this command copies or links a file of
    the directory to (`aliases`, absolute): `cp <dir>/x.py /tmp/x.py && python3 /tmp/x.py`.
    """
    word = token.strip("'\"`")
    if sw.ASSIGN_RE.match(word):
        word = word.split("=", 1)[1]
    for value in _substituted(word, assigned):
        if value == _TOO_MANY:
            return True  # more values than it reads: one may be the directory (fail-closed)
        path = _norm(value, cwd)
        if path is not None and (path == _PLANS_DIR or path.startswith(_PLANS_DIR + "/")):
            return True
        if path is not None and _could_be_plans_glob(path):
            return True
        if aliases and value and not value.startswith("-"):
            absolute = os.path.normpath(value if value.startswith("/") else os.path.join(cwd, value))
            if any(absolute == a or absolute.startswith(a + "/") for a in aliases):
                return True
    return False


# The readers that hand a file's bytes on unchanged, to a redirect or to a file they name.
_BYTE_COPIERS = {"cat", "tee", "dd", "head", "tail", "sed", "awk", "gawk"}


def _landing(argv: list[str], segment: str, cwd: str) -> list[str]:
    """Where a copy, move or link this command makes lands, absolute (#1370): the destination, or
    `<destination>/<name>` when the destination is a directory; for `cat … > <file>` and its kind,
    the file the bytes are written to. A search's output (`grep … > <file>`) is no copy."""
    argv = _unwrap(argv)
    if not argv:
        return []
    cmd = os.path.basename(argv[0])
    rest = _drop_redirects(argv[1:])
    if cmd in _BYTE_COPIERS:
        targets = [m.group(1) for m in _REDIRECT_RE.finditer(_unfolded(segment))]
        targets += _write_targets(argv) if cmd in {"tee", "dd"} else []
        return [os.path.normpath(os.path.join(cwd, t)) for t in targets]
    if cmd not in {"cp", "mv", "install", "rsync", "ln"}:
        return []
    sources, dest = _copy_parts(rest, cmd)
    out: list[str] = []
    for d in dest:
        full = os.path.normpath(os.path.join(cwd, d))
        if d.endswith("/") or os.path.isdir(full):
            out += [os.path.join(full, os.path.basename(s.rstrip("/"))) for s in sources]
        else:
            out.append(full)
    return out


def _could_be_plans_glob(path: str) -> bool:
    """Whether a path with a glob in it can expand into the plans directory (#1370 review).

    `private/pl*ns/x.py` and `private/p?ans/x.py` hold no literal path, and the shell expands them  # balance:allow-public
    after this hook has read them; a pattern that CAN reach the directory counts as naming it.
    """
    if not _UNRESOLVED_RE.search(path):
        return False
    parts = path.split("/")
    want = _PLANS_DIR.split("/")
    return len(parts) >= len(want) and all(
        fnmatch.fnmatchcase(name, part) for name, part in zip(want, parts[: len(want)], strict=True)
    )


def _could_name_plans(command: str) -> bool:
    """The cheap pre-filter: could any word of this command reach the plans directory?

    The literal word was the filter, and three spellings hold no such word in the raw text: a glob
    (`private/pl*ns`), a character class (`private/p?ans`) and split quoting (`private/"pl"ans`,  # balance:allow-public
    which the shell joins). The words after shlex are read as well, and a glob part that can match
    the directory's name counts. Anything this admits is judged in full below; it only costs time.
    """
    if "plans" in command:
        return True
    try:
        words = shlex.split(command, comments=False)
    except ValueError:
        words = command.split()
    return any(
        "plans" in word or _could_be_plans_glob(os.path.normpath(word.strip("'\"`")))
        for word in words
    )


def _moved(target: str, cwd: str, assigned: dict[str, list[str]]) -> str:
    """Where `cd <target>` leaves the shell, starting from `cwd`.

    A target this guard cannot resolve (`cd "$CLAUDE_PROJECT_DIR"`) moves nothing: the words after
    it are judged from where the shell was, as before `cd` was followed at all (#1370 review). Moved
    to `<root>/$CLAUDE_PROJECT_DIR`, the plain `private/plans` behind it stopped naming the directory.  # balance:allow-public
    """
    value = _substituted(target.strip("'\""), assigned)[0]
    if _UNRESOLVED_RE.search(value):
        return cwd
    return os.path.normpath(os.path.join(cwd, os.path.expanduser(value)))


@functools.lru_cache(maxsize=256)
def _strip_data_heredocs(command: str, keep_loose: bool = False) -> str:
    """Drop the body of every heredoc NOT fed to an interpreter.

    A paste command being WRITTEN (`cat > private/plans/X.sh <<'EOF' … python3 … EOF`) names a  # balance:allow-public
    runner and the directory in its body, and it is data, not a command — the same distinction
    `_heredocs` draws for write targets. A heredoc fed to `python3 -`/`bash <<` is code and stays
    in, so a script that runs something under the directory is still judged line by line. Each
    heredoc is judged on its own (#1370): one script in a command no longer keeps every document
    beside it in.
    """
    return _heredocs(command, keep_code=True, keep_loose=keep_loose)[0]


# ── A plans script under another name (#1370) ───────────────────────────────────────────────────────
#
# A COPY OR A LINK IS THE FILE IT COPIES. The path was the whole test, so a script copied out of the
# directory, a link to one, a program handed to `awk -f`, and a hooks path git was pointed at all
# ran past a rule that never saw the directory named. A copy or a link THIS command makes is followed
# to where it lands (`_landing`); one an earlier command made is recognised by its inode or its
# bytes (`_is_plans_copy`). And an apply script takes the tree it writes from `BALANCE_ROOT`: set to
# this checkout, a copy of one anywhere writes this checkout, while set to a work clone it is the
# rehearsal CLAUDE.md asks for.
_PLANS_ABS = os.path.join(_ROOT, _PLANS_DIR)
_COPY_LIMIT = 32 * 1024 * 1024  # bytes: a larger file is compared by its inode only


@functools.lru_cache(maxsize=4)
def _plans_files(root: str) -> tuple[tuple[str, int, int, int], ...]:
    """(path, device, inode, size) for every regular file under the plans directory; empty without it."""
    out: list[tuple[str, int, int, int]] = []
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            path = os.path.join(dirpath, name)
            try:
                st = os.stat(path)
            except OSError:
                continue
            if stat.S_ISREG(st.st_mode):
                out.append((path, st.st_dev, st.st_ino, st.st_size))
    return tuple(out)


@functools.lru_cache(maxsize=64)
def _sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_plans_copy(path: str) -> bool:
    """Whether the file at `path` is a file of the plans directory under another name: the same
    inode (a link) or the same bytes (a copy). A file git tracks here is the checkout's own."""
    try:
        st = os.stat(path)  # follows a symbolic link to the file it names
        real = os.path.realpath(path)
    except (OSError, ValueError):
        return False
    if not stat.S_ISREG(st.st_mode) or st.st_size == 0:
        return False
    if real.startswith(_ROOT + "/") and real[len(_ROOT) + 1:] in _tracked():
        return False
    for other, dev, ino, size in _plans_files(_PLANS_ABS):
        if (dev, ino) == (st.st_dev, st.st_ino):
            return True
        if size == st.st_size and size <= _COPY_LIMIT:
            try:
                if _sha256(other) == _sha256(path):
                    return True
            except OSError:
                continue
    return False


def _flag_values(rest: list[str], short: str, long: str) -> list[str]:
    """The values of one option: `-f X`, `-fX`, `--file X` and `--file=X`."""
    out: list[str] = []
    for i, a in enumerate(rest):
        if a in {short, long} and i + 1 < len(rest):
            out.append(rest[i + 1])
        elif a.startswith(long + "="):
            out.append(a.split("=", 1)[1])
        elif a.startswith(short) and not a.startswith("--") and len(a) > len(short):
            out.append(a[len(short):])
    return out


def _command_word(argv: list[str]) -> list[str]:
    """argv from its command word on: past keywords, `VAR=value` prefixes and wrappers."""
    while True:
        stepped = sw.unwrap(argv)  # not `_unwrap`: a busybox in front stays a runner this check refuses (#2555 review)
        while stepped and stepped[0] in _SKIP_WORDS:
            stepped = stepped[1:]
        if stepped == argv:
            return argv
        argv = stepped


def _run_files(argv: list[str]) -> list[str]:
    """The files a command RUNS: an interpreter's script, a program file, a sourced file, a patch
    applied, or the command word itself when it is a path."""
    if not argv:
        return []
    word, base = argv[0], os.path.basename(argv[0])
    rest = _drop_redirects(argv[1:])
    if base in {"source", "."}:
        return rest[:1]
    if base in {"awk", "gawk", "sed", "make"}:
        return _flag_values(rest, "-f", "--file")
    if base == "git":
        words = [a for a in _git_split(rest)[0] if not a.startswith("-")]
        return words[1:] if words[:1] == ["apply"] else []
    if base in _RUNNERS or _INTERPRETER_RE.match(base):
        if any(a in {"-c", "-e", "-E", "--eval", "-m", "-p"} for a in rest):
            return []
        return [a for a in rest if not a.startswith("-")][:1]
    return [word] if "/" in word else []


def _aims_here(value: str, cwd: str, assigned: dict[str, list[str]]) -> bool:
    """Whether a `BALANCE_ROOT` value names this checkout or a directory in it; one this guard cannot
    resolve might, and counts."""
    values = _substituted(value, assigned)
    if len(values) != 1 or _UNRESOLVED_RE.search(values[0]):
        return True
    if not values[0]:
        return False
    target = os.path.expanduser(values[0])
    real = os.path.realpath(target if target.startswith("/") else os.path.join(cwd, target))
    return real == _ROOT or real.startswith(_ROOT + "/")


def _judge_plans_elsewhere(command: str, keep_loose: bool = False) -> str | None:
    """Why this command runs a plans script that lies OUTSIDE the directory, or None (#1370)."""
    text = _strip_data_heredocs(command, keep_loose)
    assigned = _assigned(text)
    pieces = _split_outside_quotes(text)
    watch_files = os.path.isdir(_PLANS_ABS)
    cwd, known = _ROOT, False
    runs = False
    roots: list[tuple[str, str]] = []
    fed: list[str] = []  # the files a `cat` in front of a pipe hands on
    for index, (operator, segment) in enumerate(pieces):
        argv = _tokens(segment)
        if argv[:1] in (["cd"], ["pushd"], ["popd"]):
            chained = index + 1 < len(pieces) and pieces[index + 1][0] == "&&"
            cwd, known = _cd(argv, cwd, known, assigned, chained)
            continue
        # The variable as the shell SETS it: in front of the command word (behind `env` or `sudo`
        # too), or by `export` and its kind. `echo BALANCE_ROOT=…` sets nothing.
        word = _command_word(argv)
        set_here = argv[:len(argv) - len(word)]
        if word[:1] and word[0] in {"export", "declare", "typeset", "local", "readonly"}:
            set_here += word[1:]
        roots += [(a.split("=", 1)[1], cwd) for a in set_here if a.startswith("BALANCE_ROOT=")]
        argv = word
        if not argv:
            fed = []
            continue
        base = os.path.basename(argv[0])
        runner = base in _RUNNERS or _INTERPRETER_RE.match(base) is not None
        runs = runs or runner or "/" in argv[0]
        if watch_files:
            files = _run_files(argv)
            if runner:
                files += [m.group(1) for m in _INPUT_REDIRECT_RE.finditer(segment)]
                files += fed if operator == "|" else []
            for name in files:
                for value in _substituted(name, assigned):
                    if value == _TOO_MANY:
                        return f"`{name}` holds more values than this guard reads; one may be a file of `{_PLANS_DIR}/`"
                    if _is_plans_copy(os.path.join(cwd, os.path.expanduser(value))):
                        return f"`{name}` is a file of `{_PLANS_DIR}/` under another name (a copy or a link)"
        fed = [a for a in argv[1:] if not a.startswith("-")] if base == "cat" else []
    if runs:
        for value, where in roots:
            if _aims_here(value, where, assigned):
                return (f"`BALANCE_ROOT={value}` aims a script at this checkout — an apply script "
                        "writes the tree that variable names; aim a rehearsal at a work clone")
    return None


def _judge_execution(command: str, depth: int = 0, keep_loose: bool = False) -> str | None:
    """Why this command would RUN something under private/plans, or None when it only reads it."""  # balance:allow-public
    why = _judge_plans_elsewhere(command, keep_loose)
    if why:
        return why
    # A heredoc only the looser reading feeds to an interpreter (#2394): the command is judged with
    # its body in, where the `cd`s and assignments around it hold, and then as main judged it, with
    # the body out, where the body's `cd` or odd quote cannot change the lines after it. Either refuses.
    # Each such body is judged on its own as well, its own heredocs read; past the depth bound that
    # cannot be done, and the command is refused.
    loose: list[str] = []
    if not keep_loose and "<<" in command:
        _heredocs(command, keep_code=True, loose=loose)
    if loose:
        if depth >= _MAX_DEPTH:
            return "a heredoc fed to an interpreter nested too deep to judge (#2394)"
        why = _judge_execution(command, depth, keep_loose=True)
        if why:
            return why
        for body in loose:
            why = _judge_execution(body, depth + 1)
            if why:
                return why
    # EVERY SPELLING OF THE DIRECTORY IS JUDGED (#1370). The literal path used to be the gate, so
    # `private//plans`, `private/./plans`, `cd private && python3 plans/x.py` and a variable  # balance:allow-public
    # holding the path walked past a rule that never looked. The pre-filter is `_could_name_plans`,
    # which also admits a glob and split quoting whose raw text holds no `plans`; whether a word
    # REACHES the directory is decided on its normalised path (`_spells_plans`).
    if not _could_name_plans(command):
        return None
    text = _strip_data_heredocs(command, keep_loose)
    # Judged on the text WITHOUT its data heredocs, and this cost one refusal to find out: a
    # commit message written through `cat > … <<'EOF'` mentioned the directory in prose, and
    # `python3 scripts/check_pr_closes_line.py --body-file $SC/x.txt` beside it — a runner with an
    # unresolvable argument — was refused as if the directory had been named to it. Prose in a
    # document is not a mention the runner can act on.
    if not _could_name_plans(text):
        return None
    # A command inside `$(…)` runs as surely as one outside it (#1370): `echo $(python3 <file>)`.
    if depth < _MAX_DEPTH:
        for body in _substitutions(text):
            why = _judge_execution(body, depth + 1)
            if why:
                return why
    cwd = _ROOT
    inside = False  # a `cd` into the directory earlier in this command
    assigned = _assigned(text)
    # Split WITH the operators, because a pipe carries the previous segment's file into this one:
    # `cat private/plans/x.py | python3` names the directory only on the left of the `|`.  # balance:allow-public
    # And split OUTSIDE quotes: `echo "twee hunks; hun anker blijft"` is one command, not two —
    # the shared `_segments` splits on a quoted `;` and handed this fail-closed rule the word
    # `hun` as a command, which it did not know. One refusal of a manifest note found that.
    segments = _split_outside_quotes(text)

    # NAMED AS A PATH, not merely mentioned. `find private/plans` hands the directory to a command  # balance:allow-public
    # as a bare token; `gh pr create --title "… under private/plans …"` carries it inside prose.  # balance:allow-public
    # The rule that refuses a runner with an argument it cannot resolve needs the first kind
    # somewhere in the command — that is how the loop smuggled the path into `python3 "$f"` —
    # and must ignore the second, or the commit that introduced this rule is refused by it.
    # A path by any spelling counts (#1370), resolved from wherever the `cd`s before it moved to,
    # and so does a place this command copies, moves or links a file of the directory to.
    aliases: set[str] = set()

    def _names_path(seg: str, where: str) -> bool:
        return any(_spells_plans(t, where, assigned, aliases) for t in _tokens(seg))

    where, prev = _ROOT, False
    for operator, seg in segments:
        toks = _tokens(seg)
        named = bool(_PLANS_TOKEN_RE.search(seg)) or _names_path(seg, where) or (operator == "|" and prev)
        prev = named
        if named:
            aliases.update(_landing(toks, seg, where))
        if toks[:1] in (["cd"], ["pushd"]) and len(toks) > 1:
            where = _moved(toks[1], where, assigned)

    command_names_path = False
    where = _ROOT
    for _, seg in segments:
        # The literal path counts wherever the `cd`s went, as it did before `cd` was followed.
        command_names_path = (
            command_names_path or bool(_PLANS_TOKEN_RE.search(seg)) or _names_path(seg, where)
        )
        toks = _tokens(seg)
        if toks[:1] in (["cd"], ["pushd"]) and len(toks) > 1:
            where = _moved(toks[1], where, assigned)
    prev_named_plans = False
    for operator, segment in segments:
        if not segment.strip():
            continue
        piped_from_plans = operator.strip() == "|" and prev_named_plans
        names_here = bool(_PLANS_TOKEN_RE.search(segment)) or _names_path(segment, cwd)
        prev_named_plans = names_here
        argv = _tokens(segment)
        # A LOOP'S HEADER IS NO COMMAND (#1370 review). `for d in private/*/` names the directory
        # (a glob that reaches it), and after `for` the next word is the loop variable, which the
        # fail-closed branch below refused as an unknown reader. What the loop RUNS is judged in its
        # own segments, with the directory counted as named.
        if argv[:1] in (["for"], ["select"]):
            continue
        # A subshell's parenthesis sticks to its first word: `(cd private && …)` is a `cd`.
        if argv and argv[0].startswith("(") and len(argv[0]) > 1:
            argv = [argv[0][1:], *argv[1:]]
        # Reach the command word: past keywords, `VAR=value` prefixes and wrappers — through the
        # shared `_unwrap`, which knows each wrapper's OPTIONS (#1370). The walk that was here knew
        # the words and not their options, so `sudo -u balance python3 "$f"` stopped at `-u`,
        # `timeout -s KILL 60 …` at `-s` and `runuser -u balance -- …` at `runuser`: none of them a
        # runner, so the run was allowed. `for` and `in` are not wrappers, and are stepped over here.
        argv = _command_word(argv)
        if not argv:
            continue
        word = argv[0]
        base = os.path.basename(word.strip("'\"`"))
        seg_names_plans = names_here or piped_from_plans

        if base in {"cd", "pushd"} and len(argv) > 1:
            # `cd "$CLAUDE_PROJECT_DIR/private/plans"` holds the directory after a word this guard
            # cannot resolve; the literal tail is enough to say where the shell is going.
            if (
                _under_plans(argv[1], cwd)
                or _spells_plans(argv[1], cwd, assigned)
                or _PLANS_TAIL_RE.search(argv[1].strip("'\""))
            ):
                inside = True
            cwd = _moved(argv[1], cwd, assigned)
            continue
        if _PLANS_TOKEN_RE.search(word) or (inside and "/" in word) or (
            "/" in word and (_under_plans(word, cwd) or _spells_plans(word, cwd, assigned, aliases))
        ):
            return f"`{word}` is executed directly"
        # A COMMAND WORD THIS GUARD CANNOT RESOLVE RUNS WHATEVER IT BECOMES (#1370 review). `_unwrap`
        # takes `do uv run "$f"`, `npx "$f"` and `exec "$f"` down to a bare `$f`, which is no runner
        # by name, and a loop that fed a file from the directory into one of them was allowed. In a
        # command that names the directory, such a word is judged as the runner it stands for.
        # Only a word that IS an expansion (`$f`, `"$f"`, a backtick): `[` and `}` hold a character
        # of the glob set and are a test and a group, not an unknown (#1370 review).
        if command_names_path and _EXPANSION_WORD_RE.match(word):
            return f"`{word}` runs a word this guard cannot resolve, in a command that names `{_PLANS_DIR}/`"
        # An interpreter by any of its names: `python3.11` is python too (#1370).
        if base in _RUNNERS or _INTERPRETER_RE.match(base):
            # Redirects are not arguments: `python3 x.py > $LOG` resolves nothing it runs.
            unresolved = command_names_path and any(
                _UNRESOLVED_RE.search(a) for a in _drop_redirects(argv[1:])
            )
            if seg_names_plans or inside or unresolved:
                return (
                    f"`{base}` runs with `{_PLANS_DIR}/…` in the same command"
                    if seg_names_plans or inside
                    else f"`{base}` runs an argument this guard cannot resolve, in a command that names `{_PLANS_DIR}/`"
                )
            continue
        if not seg_names_plans and not inside:
            continue
        if base in _READERS:
            if base == "find" and any(a in {"-exec", "-execdir", "-ok", "-okdir"} for a in argv):
                return "`find -exec` runs what it finds"
            if base in {"awk", "gawk"} and any("system(" in a or "|" in a for a in argv[1:]):
                return "`awk` with a command in its program"
            if base == "sed" and any(_SED_EXEC_RE.search(a) for a in argv[1:] if not a.startswith("-") or a.startswith(("-e", "--expression"))):
                return "`sed` with an `e` command"
            if base == "git" and "apply" in argv[1:3]:
                return "`git apply` of a patch from the directory"
            # A PROGRAM FILE IS RUN, NOT READ (#1370): `awk -f <file>` and `sed -f <file>` execute it.
            if base in {"awk", "gawk", "sed"} and any(
                _spells_plans(f, cwd, assigned, aliases) or _PLANS_TOKEN_RE.search(f)
                for f in _flag_values(argv[1:], "-f", "--file")
            ):
                return f"`{base} -f` runs a program file from the directory"
            # A GIT SETTING THAT NAMES THE DIRECTORY names a program git will run from it (#1370):
            # `core.hooksPath`, an alias, an editor. `-c k=v` holds it for one command, `config` for
            # every later one.
            if base == "git":
                settings = [argv[i + 1] for i, a in enumerate(argv[:-1]) if a == "-c"]
                settings += [a[2:] for a in argv[1:] if a.startswith("-c") and "=" in a]
                words = [a for a in _git_split(argv[1:])[0] if not a.startswith("-")]
                values = [s.split("=", 1)[1] for s in settings if "=" in s]
                values += words[1:] if words[:1] == ["config"] else []
                if any(_PLANS_TOKEN_RE.search(v) or _spells_plans(v, cwd, assigned, aliases)
                       for v in values):
                    return "`git` is given a setting that points into the directory, a program it runs"
            continue
        return f"`{base}` is not a reader this guard knows, and `{_PLANS_DIR}/…` is beside it (fail-closed)"
    return None


# THE GUARD'S OWN BUDGET (#1943). The harness stops a hook at the timeout settings.json gives it, and a
# stopped hook is a non-blocking error: the command it was judging runs, write or discard. So the
# judging stops first, below that timeout, and refuses — as the commit guard and the secret scan do
# when theirs runs out. Counted from the moment the module loads; `test_hook_wiring.py` holds the
# setting above it.
BUDGET_S = 7.0
_STARTED = time.monotonic()


class _OutOfTime(BaseException):
    """The budget ran out: a BaseException, so no `except Exception` on the way swallows it."""


def _out_of_time(_signum: int, _frame: object) -> None:
    raise _OutOfTime


def _deny(reason: str) -> None:
    """Print a deny decision and exit; the budget stops first, so the answer is written whole."""
    signal.setitimer(signal.ITIMER_REAL, 0)
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }))
    sys.exit(0)


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        sys.exit(0)  # fail-open

    # Monitor runs a shell command in the same environment as Bash (#1370): judged the same way.
    if (data.get("tool_name") or "") not in {"Bash", "Monitor"}:
        sys.exit(0)
    command = (data.get("tool_input") or {}).get("command") or ""
    if not command:
        sys.exit(0)

    signal.signal(signal.SIGALRM, _out_of_time)
    signal.setitimer(signal.ITIMER_REAL, max(BUDGET_S - (time.monotonic() - _STARTED), 0.01))
    try:
        _decide(command, data.get("cwd"))
    except _OutOfTime:
        _deny(
            f"BLOCKED by project guard — the guard ran out of its {BUDGET_S:g}s budget before it could "
            "say what this command writes or discards (fail-closed: a hook the harness stops at its "
            "timeout lets the command through).\n"
            "Split it into simpler commands, or ask the maintainer. Do not work around this hook."
        )


def _start_tree(cwd: object) -> str:
    """Where the command starts, for the discard rule (#2228): the working directory the payload
    names when it lies in a git work tree — work thrown away in a clone is that clone's — and this
    checkout otherwise."""
    if not (isinstance(cwd, str) and os.path.isabs(cwd) and os.path.isdir(cwd)):
        return _ROOT
    path = os.path.normpath(cwd)
    up = path
    while True:
        if os.path.exists(os.path.join(up, ".git")):
            return path
        if os.path.dirname(up) == up:
            return _ROOT
        up = os.path.dirname(up)


def _decide(command: str, cwd: object = None) -> None:
    """Judge one command and print the refusal, if any; three questions, the plans brake first.

    Twice when the two readings of a double quote answer differently for a `<<` (#2545 review): bash's
    reading alone let through what the guard's older reading refused, and reading only such an opener
    both ways hid the lines after its body. A delimited `<<` it cannot tell from a shift, after a `((`
    that does not close on its line, is refused: whichever way it reads the body, a lone quote or a
    heredoc in it can hide the commands the other way runs (`cat `((` <<E`, #2545 review). That holds
    when the `((` and the `<<` stand on one line; a `((` or a quote left open on an earlier line is
    not carried over (#2592)."""
    try:
        for older in (False, True):
            _QUOTE_PASS.update(older=older, differ=False, unsure=False)
            for cached in (_parsed, _strip_data_heredocs, _quiet_parse):
                cached.cache_clear()
            _decide_once(command, cwd)
            if _QUOTE_PASS["unsure"] == _HEREDOC_PAREN:
                _deny(
                    f"BLOCKED by project guard — {_HEREDOC_PAREN}, nor what the lines after it run "
                    "(fail-closed).\nEnd the heredoc on a line of its own, or split the command. "
                    "Do not work around this hook."
                )
            if _QUOTE_PASS["unsure"]:
                _deny(
                    "BLOCKED by project guard — a `<<` after a `((` that does not close on its line "
                    "may open a heredoc or be a shift, and this guard cannot tell which, so it cannot "
                    "say what the lines after it run (fail-closed).\n"
                    "Close the `((` on that line, or split the command. Do not work around this hook."
                )
            if not _QUOTE_PASS["differ"]:
                break
    finally:
        _QUOTE_PASS.update(older=False, differ=False, unsure=False)
    signal.setitimer(signal.ITIMER_REAL, 0)
    sys.exit(0)


def _decide_once(command: str, cwd: object) -> None:
    """One pass of `_decide`: it returns when nothing refuses, and exits with the refusal otherwise."""
    # The third question first, and it FAILS CLOSED: if the judge itself breaks on a command
    # that names the directory, that is a refusal, not a pass. By any spelling (#1370), so the
    # word is enough here.
    # A command that defines a shell alias is judged as written and as its aliases write it out
    # (#2547): either may be what bash runs, so a refusal of either one refuses.
    readings, unread = [command], None
    try:
        readings = _with_aliases(command)
    except Exception as exc:
        unread = exc
    try:
        why = next(filter(None, map(_judge_execution, readings)), None)
    except Exception:
        closed = _could_name_plans(command) or "BALANCE_ROOT" in command
        why = "the guard could not judge this command (fail-closed)" if closed else None
    if why:
        _deny(
            f"BLOCKED by project guard — this command would RUN something under `{_PLANS_DIR}/`: "
            f"{why}.\n"
            f"That directory is the maintainer's hand: apply scripts, box measurements and paste "
            f"commands exist so that the MAINTAINER runs them. Read it (cat, sed -n, grep, the Read "
            f"tool); never run it. If it must run, hand the maintainer the command."
        )

    # An error in a judge is no answer, and it refuses (#1931 stop-2 review): the path judge's error
    # exited here before the discard judge ran, and the discard judge's was swallowed. The discard
    # judge runs even when the path judge fails, so a discard it finds is the reason shown.
    hit, failed = None, unread
    try:
        hit = next(filter(None, map(_judge, readings)), None)
    except Exception as exc:
        failed = exc

    if not hit:
        try:
            tree = _start_tree(cwd)
            loss = next(filter(None, (_judge_discard(r, tree=tree) for r in readings)), None)
        except Exception as exc:
            loss, failed = None, failed or exc
        if loss:
            kind, at_risk = loss
            what = kind if kind.startswith(("a command", "a script")) else f"a `git {kind}`"
            if _TREE_UNKNOWN in at_risk:
                _deny(
                    f"BLOCKED by project guard — {what} runs where this guard cannot tell: past a "
                    "subshell that changed directory, or a `cd` or `--git-dir` it cannot read, the "
                    "tree is unknown, so the discard is refused even if the tree is clean.\n"
                    "Run it as a command of its own, from the directory it is meant for. "
                    "Do not work around this hook."
                )
            shown = "\n".join(f"    {ln}" for ln in at_risk[:8])
            more = f"\n    … and {len(at_risk) - 8} more" if len(at_risk) > 8 else ""
            _deny(
                f"BLOCKED by project guard — {what} reaches files it does not name, "
                "and it would destroy:\n"
                f"{shown}{more}\n\n"
                "To READ a file as it exists on another ref: `git show <ref>:<path>`.\n"
                "To keep the work first: commit it, or `git stash push -- <paths>`.\n"
                "CLAUDE.md names this command class; do not work around this hook."
            )

    if failed and not hit:
        hit = (_FAILED, f"{type(failed).__name__}: {failed}")
    if hit:
        token, label = hit
        if token == _FAILED:
            reason = (
                f"BLOCKED by project guard — the guard failed while judging this command ({label}), "
                "so it cannot say what the command writes or discards (fail-closed).\n"
                "Split it into simpler commands, or ask the maintainer. Do not work around this hook."
            )
        elif token == _UNSEEN:
            reason = (
                f"BLOCKED by project guard — this Bash command writes to files it does not name: "
                f"{label}, so a STOP-list file could be among them.\n"
                "Name the files, or draw them from a directory (`grep -rl … <dir> | xargs …`, "
                "`find <dir> -exec …`) so the guard can judge what they could be. "
                "Do not work around this hook."
            )
        else:
            reason = (
                f"BLOCKED by project guard — this Bash command writes to `{token}`, "
                f"a protected {label} path.\n"
                "CLAUDE.md forbids changing this without explicit approval. Stop and ask "
                "the maintainer: describe the change and why. Do not work around this hook."
            )
        _deny(reason)


if __name__ == "__main__":
    main()
