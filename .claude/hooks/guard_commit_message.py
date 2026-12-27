#!/usr/bin/env python3
"""PreToolUse guard — refuse a `git commit` whose MESSAGE points into the private tree.

WHY THIS EXISTS, and it is not a new rule. `check_public_tree.py` already forbids a followable
path into the gitignored ``private/`` tree, and an internal box or mirror codename, anywhere a
public reader could reach. But it runs in the preflight — which is to say at PUSH time, after the
commit is written, so the fix is an amend or a rebase.

Five times in one programme the same author wrote a private path into a commit body, and five
times the note that says not to was read afterwards. A note that is ignored five times is not a
mechanism; this is. The refusal now lands where the mistake is made, while the message is still
a string in a shell command and costs nothing to rewrite.

ONE DEFINITION, TWO MOMENTS. The patterns are imported from ``scripts/check_public_tree.py`` —
``PRIVATE_PATH_RE`` (R1) and ``load_internal_tokens`` (R2, whose wordlist lives in the gitignored
private tree since #1571, and whose absence this hook reports) — rather than restated here. A second copy
of a rule is a rule that will disagree with itself: this file catches the message on the way in,
the preflight catches everything on the way out, and they cannot drift apart.

WHAT IT CAN SEE, stated because a guard that does not name its reach goes blind (the lesson of
2026-08-03). It reads the Bash command string, so it covers `-m "..."`, `-m '...'`, `-am`,
`--message=`, `-m"x"`, a long option by its prefix (`--mess`, `--fil`, #2177) and a heredoc body — which is how this session writes every commit — and,
since #857, it opens the file behind `-F <file>` / `--file=<file>` and behind
`cat f | git commit -F -`. It CANNOT see:
  - a message composed in `$EDITOR` (`git commit` with no message flag), because the text does not
    exist yet when this runs;
  - a `-F` file the same command writes first (`printf … > msg && git commit -F msg`): it does not
    exist yet either, so there is nothing to open;
  - a message added later by `--amend` in an editor;
  - the message of a commit handed to another shell (`bash -c '…'`, `eval '…'`): the commit is
    seen and its index is checked, but the message is inside one quoted word.
Those still reach `check_public_tree.py` at push time, which is the backstop this replaces for
nobody — it only moves the common case earlier.

Fails CLOSED on a match and OPEN on anything it cannot parse: a guard that blocks a commit it did
not understand would be worse than the note it replaces.

AND CLOSED WHEN IT RUNS OUT OF TIME (#1370). The harness kills a hook at the timeout settings.json
gives it, and a killed hook is a non-blocking error: the commit it was reading goes ahead unread.
So every git question here shares one budget (`BUDGET_S`) below that timeout, and a question
still open when the budget ends refuses the command rather than letting the harness pass it. The
reading of the command runs on the same budget (#2547).
`test_hook_wiring.py` holds the setting above this number.
"""

import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path

# The hook's one budget, counted from the moment the process started (see the docstring). Below the
# 10 s settings.json gives this hook; an ordinary commit is read in well under a second.
BUDGET_S = 6.0
_STARTED = time.monotonic()


class _OutOfTime(Exception):
    """A git question was still open when the budget ended."""


class _PastBound(Exception):
    """More than fifty-one commands handed over in one another, `eval` x 52: the reading stops (#2504)."""


class _LinkedWay(Exception):
    """A `cd` through `link/..` on a line that may make or move that link first (#2235 review)."""


class _HeredocWord(Exception):
    """A heredoc word this reading cannot match as bash does, so it cannot say where the body ends."""


class _CaseClause(Exception):
    """A `case` on the line: its pattern's `)` hides the command after it from this reading (#2235 review)."""


# A `cd`/`pushd` whose path climbs out of a named folder, and a command that may make, re-point or
# move a link: the reading resolves the link as it is NOW, before the line runs (#2235 review).
# Each path part is tried once, from where it starts, so a long line costs a linear scan.
_CD_ARGS = re.compile(r"\b(?:cd|pushd)\b[^;&|\n]*")
_CD_UP = re.compile(r"(?<![^\s/])(?!\.\.?/)[^\s/]+/+\.\.(?=[/\s;&|)]|$)")
_LINKER = re.compile(r"\b(?:ln|cp|mv|rsync|install)\b")
# A commit's quoted `-m` is its message, no `cd`: read as text when nothing in it, no quote, `$`,
# backtick or backslash, may make it more, and no quote stands before it in the command: that one
# may close where the message seems to open.
_LITERAL_MESSAGE = re.compile(
    r"((?:^|[;&|(\n])\s*git\s[^;&|\n'\"]*\bcommit\s[^;&|\n'\"]*?(?<!\S)(?:-[A-Za-z]*m\s*|--message[= ]))"
    r"(?:'[^'\"]*'|\"[^\"'$`\\]*\")(?=[\s;&|)]|$)"
)
# Every `case` ends at an `esac`, which no quoting of its subject or of the word itself hides; an
# `eval` may fill that `esac` from a variable, so a `case … in` it can see counts too.
_CASE = re.compile(r"(?<![^\s;&|(){}`])(?:esac|case\s+\S+\s+in)(?![^\s;&|()<>`])")
# Only the message of `-m`/`--message`, opened by a bare `"$(`, so a `\$(`, one in a single-quoted
# string or a `cat` the line defines anew holds no body that runs (#2235 review).
_QUOTED_CAT = re.compile(
    r"((?<!\S)(?:-[A-Za-z]*m|--message=?)\s*\")\$\(\s*cat\s*<<-?\s*(?:'(\w+)'|\"(\w+)\")[ \t]*\n(.*?)\n[ \t]*(?:\2|\3)[ \t]*\n[ \t]*\)",
    re.S)


def _no_quoted_cat(text: str) -> str:
    """`$(cat <<'EOF' … EOF)` out, unless a line of its body ends the heredoc before the one found, a
    quote, `#`, backtick, backslash, brace, parenthesis or heredoc before it may make it no
    substitution, or the line before it does more than `cd`, `pushd`, `popd`, `mkdir` and `git`, the
    last of them the commit the message is for: anything else may make `cat` another command, or
    hand the message to a shell (`eval`, `| bash`, `hash -p`, `PATH=`; #2235 review)."""
    if len(text) > 20000:
        return text

    def keep(m: re.Match[str]) -> bool:
        before = text[:m.start()]
        segments = re.split(r"[;&|\n]+", before)
        return bool(re.search(r"['#`\\(){}]|<<", before)) or not all(
            re.match(r"\s*(?:(?:cd|pushd|popd|mkdir|git)\s|$)", s) for s in segments
        ) or not re.match(r"\s*git\s.*\bcommit\s", segments[-1]) or any(
            line.lstrip("\t") == (m[2] or m[3]) for line in m[4].split("\n"))

    return _QUOTED_CAT.sub(lambda m: m[0] if keep(m) else m[1] + "x", text)


_HANDED = [0]  # how many handed-over commands `_segment_calls` is reading inside (#2504)
_READ: dict[tuple[str, str], tuple[list[tuple[Path, str, tuple[str, ...]]], list[Path]]] = {}


def _git(*args: str) -> subprocess.CompletedProcess[str]:
    """Run one git question on the hook's budget; `_OutOfTime` when the budget ends first."""
    left = _STARTED + BUDGET_S - time.monotonic()
    if left <= 0:
        raise _OutOfTime
    try:
        return subprocess.run(["git", *args], capture_output=True, text=True, timeout=left)
    except subprocess.TimeoutExpired:
        raise _OutOfTime from None
    except (OSError, ValueError):  # no git, or an argument it cannot be handed: a failed answer
        return subprocess.CompletedProcess(["git", *args], 1, "", "")


# Two roots, and they are not the same thing. The hook's own checkout is where its helpers live
# and never moves; the repo the GIT questions are asked of is whichever working tree this hook was
# started in, so the behaviour lock can point them at a throwaway repo by running the hook there.
#
# THAT USED TO BE AN ENVIRONMENT VARIABLE, and an environment variable is a door. `BALANCE_GUARD_REPO`
# pointed the index check at any directory the caller named: set it to an empty repo and every
# protected path in the real one becomes invisible, which turns the one hook standing on the commit
# into a no-op. It is gone. The working directory cannot be set from inside the command being
# checked — the hook is a child of the agent runtime, not of that shell — so the redirect the tests
# need is the one thing a command cannot reach for.
HOOK_ROOT = Path(__file__).resolve().parents[2]


def _repo_root() -> Path:
    """The working tree these git questions are about: the one this process was started in."""
    try:
        out = _git("rev-parse", "--show-toplevel")
        top = out.stdout.strip()
        if out.returncode == 0 and top:
            return Path(top)
    except Exception:  # noqa: S110 — when git cannot say, the checkout holding this hook is the answer
        pass
    return HOOK_ROOT


REPO_ROOT = _repo_root()
sys.path.insert(0, str(HOOK_ROOT / "scripts"))

def _message_rules():
    """The public-tree rules, imported at the point of use — one definition, never a copy:
    (R2 pattern or None, R1 pattern, the checker's sentence about R2).

    LAZY ON PURPOSE. This used to be a module-level import guarded by `except: sys.exit(0)`, so a
    checker that moved silently switched off the INDEX half of this hook as well: two unrelated
    responsibilities in one file, and one's failure disabled the other. Returns None when the
    rules cannot be loaded, which skips the message check and leaves the index check standing.

    R2's wordlist lives in the gitignored private tree since #1571 and is read through the
    checker's own loader. Without it R2 is None, R1 still runs, and `main` says so out loud.
    """
    try:
        from check_public_tree import PRIVATE_PATH_RE, load_internal_tokens
    except Exception:  # pragma: no cover — the checker moved
        return None
    token_re, note = load_internal_tokens()
    return token_re, PRIVATE_PATH_RE, note

# The body runs to the first line that is the word alone, after tabs only for `<<-`, as bash reads it:
# one that ended at `EOFX`, or at a tabbed `EOF` of a `<<`, read the rest of the body as commands.
# The rest of the opening line, `> /dev/null` or `| git commit -F -`, is commands (#2235 review);
# where there is one, the body is read as commands too, since the rest may hand it to a shell.
# A `<<<` or `\<<` opens none, and a word of more than letters or quoted in part is `_ODD_HEREDOC`.
# An empty body ends at the line right after the opening one, not at a later word.
_HEREDOC = re.compile(
    r"(?<![<\\])<<(?!<)(?P<dash>-)?\s*(?:(?P<q>['\"])(?P<w1>\w+)(?P=q)|\\?(?P<w2>\w+))"
    r"(?P<rest>(?=[\s;&|<>()])[^\n]*)\n(?P<body>.*?)(?:(?<=\n)|\n)(?(dash)\t*)(?:(?P=w1)|(?P=w2))(?=\n|\Z)",
    re.DOTALL,
)
_ODD_HEREDOC = re.compile(
    r"(?<![<\\])<<(?!<)-?[ \t]*(?=[^\s;&|<>()])(?!(?:\w+|'\w+'|\"\w+\"|\\\w+)(?=[\s;&|<>()]|$))"
)

# A message file is prose, not a payload; this is a sanity bound, not a security one.
_MAX_MESSAGE_FILE_BYTES = 200_000


def _read_message_file(path_text: str) -> str:
    """The contents of a `-F <file>`, or empty when it cannot be read."""
    try:
        path = Path(path_text).expanduser()
        if not path.is_file():
            return ""
        return path.read_text(encoding="utf-8", errors="replace")[:_MAX_MESSAGE_FILE_BYTES]
    except OSError:
        return ""


def _segment_messages(segment: str) -> list[str]:
    """Messages carried by one shell segment, in every option shape git accepts.

    SIX SHAPES, AND THIS READ TWO OF THEM. It was a pair of regexes — `-m "…"` and a heredoc — and
    when they came back empty the guard exited 0 under the comment "editor or -F: the push gate
    still covers it". So `-am`, `--message=`, `-m"x"` and `-F file` were all treated exactly like a
    commit with no message at all. `-am` is not exotic: the guard's own docstring names it as a
    shape it correctly detects AS A COMMIT. It detected the commit, extracted nothing, and passed.

    Tokenised rather than pattern-matched, because the shapes differ in where the value sits, not in
    how it is quoted — and shlex already knows how a shell splits words.

    SHORT OPTIONS ARE READ LEFT TO RIGHT, the way git reads them: the first letter in a cluster that
    takes a value takes the rest of the token, or the next one. That ordering is what keeps
    `-Fmsg.txt` a file rather than an `-m` whose message begins `sg.txt`.
    """
    try:
        tokens = shlex.split(segment)
    except ValueError:
        return []

    messages: list[str] = []
    files: list[str] = []
    wants_stdin = False
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        value: str | None = None
        is_file = False
        consumed = 1

        # Git takes a long option by any prefix only it starts with: `--mess`, `--fil` (#2177).
        name, eq, attached = tok.partition("=") if tok.startswith("--") else (tok, "", "")
        long_message = len(name) > 2 and "--message".startswith(name)
        long_file = len(name) > 2 and "--file".startswith(name)
        if tok == "-m" or (long_message and not eq):
            value = tokens[i + 1] if i + 1 < len(tokens) else None
            consumed = 2
        elif long_message:
            value = attached
        elif tok == "-F" or (long_file and not eq):
            value, is_file = (tokens[i + 1] if i + 1 < len(tokens) else None), True
            consumed = 2
        elif long_file:
            value, is_file = attached, True
        elif tok.startswith("-") and not tok.startswith("--") and len(tok) > 1:
            for pos, ch in enumerate(tok[1:]):
                if ch in ("m", "F"):
                    rest = tok[1 + pos + 1:]
                    is_file = ch == "F"
                    if rest:
                        value = rest
                    else:
                        value = tokens[i + 1] if i + 1 < len(tokens) else None
                        consumed = 2
                    break
                if not ch.isalpha():
                    break

        if value is not None:
            if not is_file:
                messages.append(value)
            elif value == "-":
                wants_stdin = True
            else:
                files.append(value)
        i += consumed

    for path_text in files:
        messages.append(_read_message_file(path_text))

    # `cat msg.txt | git commit -F -` names the file one command earlier in the same pipeline, so
    # the segments are NOT split on a single `|` and the path is still in reach here.
    if wants_stdin:
        for i, tok in enumerate(tokens):
            if tok in ("cat", "/bin/cat") and i + 1 < len(tokens):
                messages.append(_read_message_file(tokens[i + 1]))

    return [m for m in messages if m]


def message_text(command: str, depth: int = 0) -> str:
    """Every part of the command that is plausibly the commit message, inside `$(…)` and backticks
    too: `"$(git commit -m …)"` is one word to shlex (#2547)."""
    import _shell_words as sw

    parts: list[str] = [m["body"] for m in _HEREDOC.finditer(command)]
    # A heredoc body is prose and must never reach the tokeniser as shell words.
    without_bodies = _HEREDOC.sub(lambda m: " " + m["rest"], command)
    for segment in re.split(r"&&|\|\||;", without_bodies):
        parts.extend(_segment_messages(segment))
    for body in sw.substitutions(without_bodies):
        if depth > 50:
            raise _PastBound
        parts.append(message_text(body, depth + 1))
    return "\n".join(parts)


# ── What a commit will CARRY, read from the command (#1370) ─────────────────────────────────────
#
# The hook runs BEFORE the command, so `git diff --cached` describes the index as it is now — and
# `git add <path> && git commit -m x` stages the file *after* that look. That hole was closed by
# modelling the `git add`; three more ways in had the same shape and stayed open. `git commit -a`
# takes every tracked change with it, `git commit <path>` takes the named files whatever the index
# holds, and a `git add` behind `git -C dir`, `git -c k=v` or `cd dir` stages paths the old pattern
# — `git add` followed by paths spelled from the repo root — never matched. And every question was
# asked of the checkout the hook started in, so `cd <clone> && git add -A && git commit` was judged
# by this checkout's index.
#
# The lesson is the one the design gates keep printing: a check that inspects state the command is
# about to CREATE has to model the command, not the state.

# `gitleaks_precommit.py` imports these two to see what an add stages; this guard models the command
# with `_git_calls` below. Removed here, that import failed and the secret scan fell back to letting
# every commit through (#1370 review, found by its own test in CI).
_GIT_ADD = re.compile(r"\bgit\s+add\b([^&|;]*)")
_SWEEPS = re.compile(r"(?:^|\s)(?:-A|--all|-u|--update|\.|:/)(?:\s|$)")

# A word the shell or git expands after this hook has read it: a glob, `$f`, `$(…)`, a brace list.
_UNRESOLVED = re.compile(r"[$`*?\[\]{}]")
# A redirection the tokeniser leaves among the words (`>`, `2>`, `<`, `&>`); it is no pathspec.
_REDIRECT_TOKEN = re.compile(r"^(?:\d*[<>]|&>)")
# `git commit` options whose value is the next word, or the rest of a short cluster.
_COMMIT_SHORT_WITH_VALUE = set("mFCct")
# Short options whose value may only be ATTACHED (`-S<keyid>`, `-u<mode>`): the rest of the
# cluster is that value, never more options, so `-uall` is not `-a`.
_COMMIT_SHORT_ATTACHED = set("Su")
# The loose readings for a segment that will not tokenise (an unbalanced quote): an add there is
# taken as the whole tree and a commit with `-a` or `--all` as every tracked change, which is what
# the text-wide pattern this reading replaced assumed of it.
_LOOSE_ADD = re.compile(r"(?:^|[\s;&|])(?:[\w./-]*/)?git\b[^;&|\n]*?\badd\b")
_LOOSE_ALL = re.compile(r"\bcommit\b[^;&|\n]*?\s(?:--all\b|-[^-\s]*a)")
_COMMIT_LONG_WITH_VALUE = {
    "--message", "--file", "--reuse-message", "--reedit-message", "--author", "--date",
    "--template", "--fixup", "--squash", "--cleanup", "--trailer", "--pathspec-from-file",
}


def _command_pieces(text: str) -> list[tuple[str, str]]:
    """(the operator before it, the command) for every command in `text`, cut as `_command_segments`
    cuts them."""
    try:
        from guard_protected_paths_bash import _split_outside_quotes
    except Exception:
        return [("", segment) for segment in _SEGMENTS.split(text)]
    return _split_outside_quotes(text)


def _command_segments(text: str) -> list[str]:
    """The commands in `text`, split on `&&`, `||`, `;`, `|` and newlines OUTSIDE quotes.

    Split inside quotes too, as `_SEGMENTS` does, and the message shape this repo writes —
    `git commit -am "$(cat <<'EOF' … EOF )"`, the heredoc on its own lines — falls apart at a newline
    into a segment with an
    unbalanced quote, which the reading below then dropped along with its `-a`. The Bash guard's
    own splitter is the one used, so the two hooks cut a command the same way.
    """
    try:
        from guard_protected_paths_bash import _split_outside_quotes
    except Exception:
        return _SEGMENTS.split(text)
    return [segment for _operator, segment in _split_outside_quotes(text)]


# A heredoc whose `<<` follows a shell reads the body as its commands: `bash <<'EOF' … EOF`, and so
# does one behind a descriptor (`bash 0<<'EOF'`) or fed through a process substitution (`bash <
# <(cat <<'EOF' … )`, #3032): a shell anywhere before the `<<` on its line counts.
_SHELL_STDIN_HEAD = re.compile(
    r"(?:^|[;&|(]\s*)(?:[^;&|\n<]*?\s)?(?:\S*/)?(?:sh|bash|zsh|dash|ksh)(?:\s+-[-\w]*)*\s*<<$"
    r"|(?:^|[\s;&|(<])(?:\S*/)?(?:sh|bash|zsh|dash|ksh)(?=[\s;&|()<>]|$)"
    # `. /dev/stdin <<`, `source <(cat <<…)`, `eval`, and a command word that is an expansion (`$SHELL <<`).
    r"|(?:^|[\s;&|(<])(?:\.|source|eval)(?=\s)|(?:^|[;&|(`])\s*(?:[A-Za-z_]\w*=\S*\s+)*\$\{?[A-Za-z_]\w*\}?\s"
)


def _open_heredocs(text: str, quoted: bool = False) -> str:
    """Every heredoc body out — a message or a file is data — except one fed to a shell, whose body
    is the commands it runs and stays in, one per line (#1370 review: `bash <<'EOF'` with an add and
    a commit inside was read as `bash` alone). With `quoted`, a body whose word is unquoted leaves
    only the `$(…)` and backticks it expands, one per line: its quotes and `#`s are text, and read
    as code they swallowed the lines after it (#2235 review)."""

    def one(m: re.Match[str]) -> str:
        if not _real_heredoc(text, m):
            if "<<<" in text[text.rfind("\n", 0, m.start()) + 1:m.start()]:
                raise _HeredocWord  # inside a here-string, which a shell may read as its commands (#3032)
            return m.group(0)
        if _ends_elsewhere(m):
            raise _HeredocWord  # bash ends this body at another line than the one found (#3032)
        if "<<" in m["rest"]:
            raise _HeredocWord  # a second heredoc on the line: its body is in this one's (#2235 review)
        head = text[text.rfind("\n", 0, m.start()) + 1:m.start()] + "<<"
        # Read with its quotes and backslashes out, as bash finds the command (`"bash"`, `b\ash`, #3032).
        if _SHELL_STDIN_HEAD.search(head) or _SHELL_STDIN_HEAD.search(re.sub(r"[\"'\\]", "", head)):
            if "<<" in m["body"]:
                raise _HeredocWord  # a heredoc inside a shell's: its quotes would hide the lines after it
            return " " + m["rest"] + "\n" + m["body"] + "\n"
        if m["rest"].strip():
            return " " + m["rest"] + "\n" + _readable(m["body"]) + "\n"
        if not quoted or re.search(r"['\"\\]", m[0][:m.start("rest") - m.start()]):
            return " " + m["rest"]
        try:
            from guard_protected_paths_bash import _substitutions
        except Exception:
            return " " + m["rest"] + "\n" + re.sub(r"['\"\\#`]", " ", m["body"]) + "\n"
        return " " + m["rest"] + "".join(
            "\n$(" + _readable(sub) + ")" for sub in _substitutions(m["body"], heredoc=True)) + "\n"

    return _HEREDOC.sub(one, text)


def _ends_elsewhere(m: re.Match[str]) -> bool:
    """Whether bash may end the heredoc `_HEREDOC` found at `m` at another line than its own (#3032):
    under a word with no quote in it a body line ending in a backslash joins the next (`EO\\` and `F`
    end a `<<EOF`, the last body line joins the word's), and inside a `$(…)` bash 5.2 ends a body at
    the word with a `)` after it (`EOF)`), quoted or not. Read as the push gate reads a body."""
    word = m["w1"] or m["w2"]
    joins = not re.search(r"['\"\\]", m[0][:m.start("rest") - m.start()])
    lines = m["body"].split("\n") if m["body"] else []
    if joins and lines and re.search(r"(?<!\\)(?:\\\\)*\\$", lines[-1]):
        return True
    try:
        from guard_protected_paths_bash import _body_end, _ends_at_a_paren
    except Exception:
        return True
    return _body_end(lines, 0, word, bool(m["dash"]), joins) is not None or _ends_at_a_paren(
        lines, 0, len(lines), word, bool(m["dash"]), joins)


def _readable(command: str) -> str:
    """`command` as it stands when its words can be read, else with its quotes, escapes, backticks
    and `#`s blanked, so an unclosed one cannot swallow the lines after it."""
    try:
        shlex.split(command)
    except ValueError:
        return re.sub(r"['\"\\#`]", " ", command)
    return command


def _real_heredoc(text: str, m: re.Match[str]) -> bool:
    """Whether the `<<` `_HEREDOC` found at `m` opens a heredoc: one in a comment, in quotes or in
    arithmetic does not, and the lines after it are commands (#2177), as they are where it may not."""
    try:
        from guard_protected_paths_bash import _opens_heredoc
    except Exception:
        return True
    start, end = text.rfind("\n", 0, m.start()) + 1, text.find("\n", m.start())
    return _opens_heredoc(text[start:end if end >= 0 else len(text)], m.start() - start) is True


def _without_comments(text: str) -> str:
    """Shell comments out, the way the shell reads them: a `#` that STARTS a word, outside quotes, to
    the end of its line. An apostrophe in a comment (`# what's left`) no longer opens a quote that
    swallows the lines after it, and a `#` inside a word (`wip#2`) stays the word it is. A `$(…)` or
    backticks quote afresh, inside double quotes too: `"$(echo " #")"; git commit` is no comment
    (#2235 review). A comment that holds a quote, a backtick or a closing bracket leaves what follows
    the first of them as a command line of its own, its quotes blanked: where this reading and
    bash's part (`$'\\' #'`, `"${x:-" #"}"`, a `case` pattern's `)`), it may end the string bash was
    in, and what follows it runs; where they agree, an apostrophe in it (`# it's`) opens nothing."""
    out: list[str] = []
    stack: list[str] = []  # the open quotes and substitutions, innermost last
    i = 0
    while i < len(text):
        ch, top = text[i], stack[-1] if stack else ""
        if top == "'":
            if ch == "'":
                stack.pop()
        elif ch == "\\":
            out.append(text[i:i + 2])
            i += 2
            continue
        elif top == '"' and ch == '"' or top == "`" and ch == "`" or top in ("$(", "(") and ch == ")":
            stack.pop()
        elif ch == "$" and text[i + 1:i + 2] == "(":
            stack.append("$(")
            out.append(ch)
            ch, i = "(", i + 1
        elif ch == "`" or top != '"' and ch in "'\"(":
            stack.append(ch)
        elif top != '"' and ch == "#" and (
                i == 0 or text[i - 1] in " \t\n;&|(" and text[i - 2:i - 1] != "\\"
        ):
            end = text.find("\n", i)
            end = len(text) if end < 0 else end
            closer = re.search(r"['\"`)}\]]", text[i:end])
            if closer:
                out.append("\n" + re.sub(r"['\"`\\]", " ", text[i + closer.end():end]))
            i = end
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _substitutions(segment: str) -> list[str]:
    """The commands a segment's `$(…)`, backticks and `<(…)` run (the shell guard's reading)."""
    try:
        from guard_protected_paths_bash import _substitutions as substitutions
    except Exception:
        return []
    return substitutions(segment)


def _handed_command(tokens: list[str]) -> str | None:
    """The command line a segment hands to another shell: `bash -c`, `bash -lc`, `bash -l -c`,
    `bash -o pipefail -c` (through `_shell_string`, the reading `_invokes_git_commit` gives it), a
    `su … -c`, and whatever follows `eval`."""
    for k, tok in enumerate(tokens):
        base = tok.lstrip("($`").rsplit("/", 1)[-1]
        if base == "eval" and k + 1 < len(tokens):
            return " ".join(tokens[k + 1:])
        if base in _SHELLS:
            inner = _shell_string(tokens[k + 1:])
            if inner is not None:
                return inner
        if base == "su":
            for j in range(k + 1, len(tokens) - 1):
                if tokens[j] in ("-c", "--command"):
                    return tokens[j + 1]
    return None


def _git_calls(command: str, cwd: Path | None = None) -> tuple[list[tuple[Path, str, list[str]]], list[Path]]:
    """(directory git runs in, subcommand, the words behind it) for every git call in the command,
    and every directory a command of the line may run in (#2235 review).

    The directory starts where this hook was started and moves with each `cd` segment and each
    `git -C`, so a relative path is resolved where git will resolve it: `pushd` and `popd` too, and a
    subshell's `cd` only until its `)` (#2177). A `cd` that may not run (behind `then`, `do`, `else`,
    `&&` or `||`, or anywhere in a compound command) and a `pushd` or `popd` that turns the stack
    leave git in either place, and the call is listed for each (#2177 review). A shell's `-c` string
    is read as the commands it holds; a segment that will not tokenise keeps the loose reading.
    """
    calls: list[tuple[Path, str, list[str]]] = []
    cwds = [cwd or Path.cwd()]
    # Where a subshell's `)` returns the shell to, and the stack `pushd` keeps for `popd` (#2177).
    returns: list[list[Path]] = []
    pushed: list[list[Path]] = []
    compound = 0  # how deep in an `if`, a loop or a `case` this segment stands
    # Where a `cd` behind `&&`, or one that may fail in front of `&&`, did not move the shell from: the
    # commands `&&` chains to it run where it went, and those after the chain in either place.
    owed: list[Path] = []
    stood: list[Path] = []  # every place a command of the line may run in
    own: list[Path] = []  # every place the line's own shell may stand in
    text = _without_comments(_open_heredocs(command, quoted=True))
    pieces = _command_pieces(text)
    seen: set[str] = set()  # the `$(…)`s read where their segment stands
    for n, (op, segment) in enumerate(pieces):
        # `resolve()` and `is_dir()` for each place run outside `_git`'s budget: a long line of
        # `cd`s that may not run outlived the hook's timeout, and a killed hook lets it run (#2235 review).
        if time.monotonic() > _STARTED + BUDGET_S:
            raise _OutOfTime
        # A command in a pipeline, or in an and-or list a lone `&` ends, runs in a subshell of its
        # own: its `cd` moves nothing after it (#2177 review).
        last = n
        while last + 1 < len(pieces) and pieces[last + 1][0] in ("&&", "||"):
            last += 1
        ends = pieces[last + 1][0] if last + 1 < len(pieces) else ""
        alone = op != "|" and ends != "&" and (n + 1 == len(pieces) or pieces[n + 1][0] != "|")
        if owed and op != "&&":
            cwds, owed = list(dict.fromkeys([*owed, *cwds])), []
        stood += cwds
        own += cwds
        opened, closed = _subshell_edges(segment)
        returns += [list(cwds)] * opened
        try:
            # Comments are already out (`_without_comments`): a trailing `# see .` is no pathspec,
            # and shlex's own comment rule would also cut `wip#2 -a` short and drop the `-a`.
            tokens = shlex.split(segment, comments=False)
        except ValueError:
            if _LOOSE_ADD.search(segment):
                calls += [(c, "add", ["-A"]) for c in cwds]
            if _LOOSE_COMMIT.search(segment):
                calls += [(c, "commit", ["-a"] if _LOOSE_ALL.search(segment) else []) for c in cwds]
            tokens = []
        # A group's braces are words of their own; a subshell's parentheses stick to its first and
        # last words: `(git add -A && git commit -m wip)` is an add and a commit (#1370 review).
        tokens = [t for t in tokens if t not in ("{", "}", "(", ")")]
        if tokens and tokens[0].startswith("("):
            tokens[0] = tokens[0].lstrip("(")
        if tokens and tokens[-1].endswith(")") and "(" not in tokens[-1]:
            tokens[-1] = tokens[-1].rstrip(")")
        tokens = [t for t in tokens if t]
        # A `$(…)` or backticks run where the command stands, their own `cd`s in their own subshell:
        # `echo "$(cd clone && git commit -am x)"` commits in the clone (#2235 review).
        for inner_command in _substitutions(segment):
            seen.add(inner_command)
            for c in cwds:
                calls += _handed_calls(inner_command, c, stood)
        compound += tokens[:1] in (["if"], ["while"], ["until"], ["for"], ["select"], ["case"])
        compound -= compound > 0 and tokens[:1] in (["fi"], ["done"], ["esac"])
        maybe = op == "||" or compound > 0
        while tokens and tokens[0] in _KEYWORDS:  # `then cd x`, `do cd x` (#2177)
            maybe = maybe or tokens[0] in ("then", "do", "else", "elif")
            tokens = tokens[1:]
        mover = tokens[0] if tokens[:1] in (["cd"], ["pushd"], ["popd"]) else None
        moved = [t for t in tokens[1:] if not t.startswith(("-", "+"))][:1] if mover in ("cd", "pushd") else []
        # `pushd` alone or with `+N`/`-N`, `popd` with them, and `cd -` go to a directory on the stack
        # or one this left: any place this command stood (#2177 review).
        maybe = maybe or (mover == "pushd" and "-n" in tokens[1:])  # `-n` only adds to the stack
        turned = mover == "pushd" and not moved or mover == "popd" and len(tokens) > 1 or tokens[:2] == ["cd", "-"]
        # A `cd` to a directory that is not there fails, and what a `;`, a newline or `||` runs after
        # it runs where the shell was (#2228); one a `mkdir` or `git clone` before would make too,
        # since that command may fail (#2235). A posix shell (`sh`, `bash --posix`) reads `link/../x`
        # lexically only, so a `cd` whose lexical path is no folder may fail too (#2235 review). Behind
        # `&&` it may fail as well: what the chain runs then is skipped, but what follows the chain
        # runs where the shell was (#2235 review).
        unsure = bool(moved) and any(
            not (c / m).is_dir() or not Path(os.path.normpath(c / m)).is_dir()
            for m in [os.path.expanduser(moved[0])] for c in cwds)  # `missing/..` fails too
        if unsure and pieces[n + 1:n + 2] and pieces[n + 1][0] != "&&":
            maybe = True
        if mover and alone:
            before = list(cwds)
            if turned:
                cwds = [*cwds, *[c for stack in pushed for c in stack], *[c for back in returns for c in back]]
            elif moved:
                # bash reads a `..` in it lexically, and takes the path as the file system reads it when that
                # is no folder (or under `cd -P`, `set -P`): `cd link/../x` lands beside the link's target
                # then, and either may be the folder a `mkdir` before it makes, so both count (#2235 review).
                cwds = [t for c in cwds for m in [os.path.expanduser(moved[0])]
                        for t in (Path(os.path.normpath(c / m)), (c / m).resolve())]
            elif mover == "popd" and pushed:
                cwds = pushed.pop()
            elif mover == "cd":
                cwds = [Path(os.path.expanduser("~"))]  # `cd` alone goes home
            if mover == "pushd":
                pushed.append(before)
            if maybe:
                cwds = [*before, *cwds]
            elif op == "&&" or unsure:
                owed += before
            cwds = list(dict.fromkeys(cwds))
            if len(cwds) > 64:  # each `cd` through a link or a missing folder may double the places
                raise _OutOfTime
        elif tokens and not mover:
            for c in cwds:
                calls += _segment_calls(tokens, c, stood)
        for _ in range(min(closed, len(returns))):
            cwds = returns.pop()
    # One the cutting above split at its own `;` or newline, `x=$(cd clone; git commit -am x)`, is
    # read whole, in every place the line's shell stood: not where a `$(…)` in it went, whose `cd`s
    # stay in its own subshell, and which grew the places by a power per level (#2235 review).
    for inner_command in _substitutions(text):
        if inner_command not in seen:
            for c in dict.fromkeys([*own, *cwds]):
                calls += _handed_calls(inner_command, c, stood)
    return calls, list(dict.fromkeys([*stood, *cwds]))


# The words that stand in front of the command they govern.
_KEYWORDS = {"if", "then", "else", "elif", "do", "while", "until", "!"}


def _subshell_edges(segment: str) -> tuple[int, int]:
    """(how many subshells open in front of this command, how many close behind it), counted on the
    parentheses the shell reads as such: not those of a `$(…)`."""
    try:
        import _shell_words as sw
    except Exception:
        return 0, 0
    tokens = sw._lex(segment)[0]
    words = [k for k, t in enumerate(tokens) if t[0] == "word"]
    first, last = (words[0], words[-1]) if words else (len(tokens), -1)
    opened = sum(1 for t in tokens[:first] if t[:2] == ("paren", "("))
    closed = sum(1 for t in tokens[last + 1:] if t[:2] == ("paren", ")"))
    return opened, closed


def _handed_calls(command: str, cwd: Path, stood: list[Path]) -> list[tuple[Path, str, list[str]]]:
    """The git calls of a command line handed over from `cwd`, its own `cd`s kept in its own shell."""
    # Past fifty-one commands handed over in one another it reads no further, and refuses: each one
    # lexed the rest of the line again, and `eval` x 1500 ran past the timeout (#2504 review).
    if _HANDED[0] > 50:
        raise _PastBound
    # One command handed over from one place reads the same each time it is met: a `$(…)` in a
    # `$(…)` behind `cd a || cd b` is met twice per level, and read anew each time doubled the work
    # per level (#2235 review). The memory lasts one reading of a line.
    if not _HANDED[0]:
        _READ.clear()
    key = (command, str(cwd))
    if key not in _READ:
        _HANDED[0] += 1
        try:
            inner, places = _git_calls(command, cwd)
            _READ[key] = list(dict.fromkeys((t, s, tuple(a)) for t, s, a in inner)), places
        finally:
            _HANDED[0] -= 1
    inner_calls, places = _READ[key]
    stood += places
    return [(t, s, list(a)) for t, s, a in inner_calls]


def _segment_calls(tokens: list[str], cwd: Path, stood: list[Path]) -> list[tuple[Path, str, list[str]]]:
    """The git calls one command makes, from where it stands (`_git_calls`); `env -C` and `sudo -D`
    in front of git start it in their directory (#2177). The places a command it hands to another
    shell may run in join `stood`: a commit in a `$(…)` there runs where its `cd`s go (#2235 review)."""
    inner_command = _handed_command(tokens)
    if inner_command is not None:
        # Code that is the output of a `$(…)`, `bash -c "$(cat <<'EOF' … EOF\n)"`, may be any heredoc's
        # body in it (`$(sed '' <<W …)` too): each is handed over as well as the command.
        calls = _handed_calls(inner_command, cwd, stood)
        if inner_command.lstrip().startswith(("$(", "`")):
            for m in _HEREDOC.finditer(inner_command):
                calls += _handed_calls(m["body"], cwd, stood)
        return calls
    start = next((k for k, tok in enumerate(tokens) if tok.rsplit("/", 1)[-1] == "git"), None)
    if start is None:
        return []
    tree = cwd
    try:
        import _shell_words as sw

        moves = sw.unwrapped(tokens[:start])[2]
    except Exception:
        moves = []
    if any(isinstance(move, sw.Remapped) for move in moves):
        moves = []  # a new root or a remapped tree: the tree it stands in is judged, as before #2560
    for move in moves:
        if isinstance(move, sw.Unread):
            continue  # a tree the wrapper starts in that this reading cannot place
        tree = Path(os.path.normpath(tree / os.path.expanduser(move)))
    inline: dict[str, str] = {}  # `git -c alias.<name>=<value>`
    i = start + 1
    while i < len(tokens) and tokens[i].startswith("-"):
        if tokens[i] in _GIT_GLOBAL_WITH_VALUE and i + 1 < len(tokens):
            if tokens[i] == "-C":
                tree = Path(os.path.normpath(tree / os.path.expanduser(tokens[i + 1])))
            elif tokens[i] == "-c" and tokens[i + 1].startswith("alias."):
                name, _eq, value = tokens[i + 1][len("alias."):].partition("=")
                inline[name] = value
            i += 2
        else:
            i += 1
    sub = tokens[i] if i < len(tokens) else None
    # `… | xargs git <sub>` appends words read from a pipe this hook never sees (#1370): they
    # count as the whole tree, the way `$(…)` does. With no subcommand written, or only
    # xargs' placeholder, the subcommand itself comes from the pipe and may be a commit of
    # anything.
    runner = next((k for k in range(start) if tokens[k].rsplit("/", 1)[-1] == "xargs"), None)
    if runner is not None:
        opts = tokens[runner + 1:start]
        marks = {"{}"} | {opts[k + 1] for k in range(len(opts) - 1) if opts[k] == "-I"}
        marks |= {o[2:] for o in opts if o.startswith("-I") and len(o) > 2}
        if sub is None or sub in marks:
            return [(tree, "commit", ["-a", _XARGS])]
    if sub is None:
        return []
    args = tokens[i + 1:] + ([_XARGS] if runner is not None else [])
    return _resolved(tree, sub, args, inline)


# What `xargs` appends, as one pathspec word: pathspec magic, so `_scopes` reads it as the whole
# tree, and a name no ref or file has, so the history reading below knows it for what it is.
_XARGS = ":(xargs)"

# Git's own commands. An alias cannot shadow one (git ignores such an alias), so only a word NOT
# here is looked up as an alias; a builtin missing from this list only costs one lookup.
_BUILTINS = {
    "add", "am", "apply", "archive", "bisect", "blame", "branch", "cat-file", "check-ignore",
    "checkout", "cherry-pick", "clean", "clone", "commit", "commit-tree", "config", "describe",
    "diff", "diff-tree", "fetch", "for-each-ref", "format-patch", "gc", "grep", "help", "init",
    "log", "ls-files", "ls-remote", "ls-tree", "merge", "merge-base", "mv", "notes", "pull", "push",
    "range-diff", "read-tree", "rebase", "reflog", "remote", "reset", "restore", "rev-list",
    "rev-parse", "revert", "rm", "shortlog", "show", "show-ref", "stash", "status", "submodule",
    "switch", "symbolic-ref", "tag", "update-index", "update-ref", "version", "worktree",
    "write-tree",
}
_ALIASES: dict[tuple[str, str], str | None] = {}
_EXPANDING: set[tuple[str, str]] = set()


def _resolved(
    tree: Path, sub: str, args: list[str], inline: dict[str, str], depth: int = 0
) -> list[tuple[Path, str, list[str]]]:
    """The git calls `git <sub> <args>` makes once an alias is expanded (#1370).

    The alias is read from the command (`-c alias.ci=commit`) or from git's config for that tree,
    never run: `ci = commit -a` becomes `commit -a <args>`, and a shell alias (`!git commit`) is
    read as the command line it runs. The push gate and the shell guard's discard rule read an alias
    this way too, and also one the same command defines first (`git config alias.ci commit && git
    ci`, `GIT_CONFIG_KEY_<n>`, #1931); this reading does not see that one yet.
    """
    if sub in _BUILTINS or depth > 4:
        return [(tree, sub, args)]
    key = (str(tree), sub)
    value = inline.get(sub)
    if value is None:
        if key not in _ALIASES:
            out = _git("-C", str(tree), "config", "--get", f"alias.{sub}")
            _ALIASES[key] = out.stdout.strip() if out.returncode == 0 else None
        value = _ALIASES[key]
    if not value or key in _EXPANDING:
        return [(tree, sub, args)]
    if value.startswith("!"):
        _EXPANDING.add(key)  # `x = !git x` would expand forever
        try:
            return _git_calls(f"{value[1:]} {shlex.join(args)}", tree)[0]
        finally:
            _EXPANDING.discard(key)
    try:
        words = shlex.split(value)
    except ValueError:
        return [(tree, sub, args)]
    return _resolved(tree, words[0], words[1:] + args, inline, depth + 1) if words else []


def _toplevel(tree: Path) -> Path | None:
    """The root of the working tree that holds `tree`, or None when it is in none."""
    if not tree.is_dir():  # git cannot start there: no fork for each place a `cd` may miss (#2235 review)
        return None
    out = _git("-C", str(tree), "rev-parse", "--show-toplevel")
    top = out.stdout.strip()
    return Path(top) if out.returncode == 0 and top else None


def _scopes(tree: Path, repo: Path, words: list[str]) -> list[str]:
    """The parts of `repo` these pathspec words reach, as repo-relative prefixes ("" is all of it).

    A word expanded after this hook has read it (`*.tsx`, `'backend/**'`, `$(git diff --name-only)`)
    counts as the directory it starts in, because the guard cannot know which files it becomes;
    pathspec magic (`:/`, `:!x`) counts as the whole tree for the same reason. A git run from
    outside `repo` reaches nothing in it.
    """
    root = os.path.realpath(repo)
    base = os.path.relpath(os.path.realpath(tree), root)
    if base == ".." or base.startswith("../"):
        return []
    out: list[str] = []
    for word in words:
        if word.startswith(":"):
            out.append("")
            continue
        unresolved = _UNRESOLVED.search(word)
        if unresolved:
            word = os.path.dirname(word[: unresolved.start()]) or "."
        rel = os.path.relpath(os.path.realpath(os.path.join(tree, os.path.expanduser(word))), root)
        if rel == ".":
            out.append("")
        elif rel != ".." and not rel.startswith("../"):
            out.append(rel)
    return out


def _add_scopes(tree: Path, repo: Path, args: list[str]) -> list[str]:
    """What a `git add` with these words stages, as parts of `repo`."""
    words: list[str] = []
    for i, arg in enumerate(args):
        if arg == "--":
            words.extend(args[i + 1:])
            break
        if _REDIRECT_TOKEN.match(arg):
            continue
        # `-A`, `--all`, `-u` and `--update` stage whatever the tree holds, and a list read from a
        # file is one this hook does not open: each is the whole tree.
        if arg in ("--all", "--update") or arg.startswith("--pathspec-from-file") or (
            arg.startswith("-") and not arg.startswith("--") and ("A" in arg or "u" in arg)
        ):
            return _scopes(tree, repo, [":/"])
        if not arg.startswith("-"):
            words.append(arg)
    return _scopes(tree, repo, words)


def _commit_scopes(tree: Path, repo: Path, args: list[str]) -> tuple[bool, list[str]]:
    """(whether the commit takes every tracked change, the parts of `repo` it names).

    `-a` in any cluster (`-am`, `-qam`) or `--all` takes every tracked change; a path — with
    `--only`, `--include`, after `--`, or bare — takes that file's working copy whatever the index
    holds. Short options are read left to right, the way git reads them, so `-mall` is a message.
    """
    everything = False
    words: list[str] = []
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--":
            words.extend(args[i + 1:])
            break
        if _REDIRECT_TOKEN.match(arg):
            i += 1
            continue
        if arg.startswith("--"):
            name = arg.split("=", 1)[0]
            everything = everything or name == "--all"
            if name == "--pathspec-from-file":
                words.append("*")  # a list in a file this hook does not open: the whole tree
            i += 2 if arg in _COMMIT_LONG_WITH_VALUE else 1
            continue
        if arg.startswith("-") and len(arg) > 1:
            for pos, ch in enumerate(arg[1:], start=1):
                if ch in _COMMIT_SHORT_ATTACHED:
                    break
                everything = everything or ch == "a"
                if ch in _COMMIT_SHORT_WITH_VALUE:
                    if pos == len(arg) - 1:
                        i += 1  # the value is the next word
                    break
            i += 1
            continue
        words.append(arg)
        i += 1
    return everything, _scopes(tree, repo, words)


# ── Commits written without `git commit` (#1370) ────────────────────────────────────────────────
#
# `cherry-pick`, `revert`, `merge` and `am` each write a commit of their own, and none of them is a
# `git commit`, so a protected path reached history past this guard through any of the four. What
# each carries is read from git or from the patch, never by running it: the commits a pick or a
# merge brings that no remote-tracking branch holds (a change already on one was reviewed where it
# landed), every commit a revert names (its inverse is a new change), and the files an `am` patch
# touches.
_HISTORY_WRITERS = {"cherry-pick", "revert", "merge", "am"}
_HISTORY_WITH_VALUE = {
    "cherry-pick": {"-m", "--mainline", "-X", "--strategy-option", "--strategy", "--cleanup"},
    "revert": {"-m", "--mainline", "-X", "--strategy-option", "--strategy", "--cleanup"},
    "merge": {"-m", "--message", "-F", "--file", "-s", "--strategy", "-X", "--strategy-option",
              "--into-name", "--cleanup"},
    "am": {"-p", "-C", "--patch-format", "--directory", "--exclude", "--include", "--whitespace",
           "--empty", "--quoted-cr", "--resolvemsg"},
}
# The names a patch gives the files it changes, before `-p` strips their leading directories.
_PATCH_NAMES = re.compile(r"^(?:diff --git (\S+) (\S+)|(?:---|\+\+\+) (\S+))")


def _history_carries(
    tree: Path, repo: Path, sub: str, args: list[str]
) -> tuple[list[str], bool, str | None]:
    """(the paths a cherry-pick, revert, merge or am commits, whether it commits the index as it
    stands, why what it commits cannot be read — or None)."""
    flags: dict[str, str] = {}
    words: list[str] = []
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == _XARGS:
            return [], False, "what it applies comes from xargs, which this hook cannot read"
        if arg == "--":
            words += args[i + 1:]
            break
        if arg in ("<", "0<"):  # a patch on stdin from a file: the file is read like a named one
            words += args[i + 1:i + 2]
            i += 2
            continue
        if arg.startswith("<"):
            words.append(arg[1:])
        elif re.fullmatch(r"\d*>>?|&>>?", arg):
            i += 1  # a redirection whose target is the next word
        elif _REDIRECT_TOKEN.match(arg):
            pass
        elif arg.startswith("--"):
            name, eq, value = arg.partition("=")
            if not eq and name in _HISTORY_WITH_VALUE[sub] and i + 1 < len(args):
                value = args[i + 1]
                i += 1
            flags[name] = value
        elif arg.startswith("-") and len(arg) > 1:
            for pos, ch in enumerate(arg[1:], start=1):
                flags["-" + ch] = arg[pos + 1:]
                if ch == "S":
                    break  # `-S<keyid>`: the rest of the word is the key
                if "-" + ch in _HISTORY_WITH_VALUE[sub]:
                    if pos == len(arg) - 1 and i + 1 < len(args):
                        flags["-" + ch] = args[i + 1]
                        i += 1
                    break
        else:
            words.append(arg)
        i += 1
    if flags.keys() & {"--abort", "--quit", "--skip", "--show-current-patch"}:
        return [], False, None
    if flags.keys() & {"--continue", "--resolved"} or (sub == "am" and "-r" in flags):
        return [], True, None
    if sub in ("cherry-pick", "revert") and flags.keys() & {"-n", "--no-commit"}:
        return [], False, None  # no commit: the one after it is read as any commit is
    if sub == "merge" and ("--squash" in flags or {"--no-commit", "--no-ff"} <= flags.keys()):
        return [], False, None
    if "--stdin" in flags:
        return [], False, "it reads the commits it applies from stdin, which this hook cannot read"
    if sub == "am":
        if not words:
            return [], False, "it reads its patch from a pipe, which this hook cannot read"
        depth = flags.get("-p") or "1"
        strip = int(depth) if depth.isdigit() else 1
        prefix = flags.get("--directory", "").strip("/")
        paths: list[str] = []
        for word in words:
            patch = tree / os.path.expanduser(word)
            try:
                text = patch.read_text(encoding="utf-8", errors="replace")
            except OSError:
                return [], False, f"its patch `{word}` cannot be opened"
            for line in text.splitlines():
                m = _PATCH_NAMES.match(line)
                for name in (m.groups() if m else ()):
                    if name and name != "/dev/null":
                        rest = name.split("/")[strip:]
                        paths.append("/".join([prefix, *rest] if prefix else rest))
        return paths, False, None
    if sub == "merge":
        revs = [*(words or ["@{upstream}"]), "--not", "HEAD", "--remotes"]
        shape = ["--diff-merges=dense-combined"]
    elif not words:
        return [], False, None  # nothing named: git refuses the command itself
    else:
        revs = [*words, "--not", "--remotes"] if sub == "cherry-pick" else words
        shape = ["--no-walk", "--diff-merges=separate"]
    out = _git("-C", str(repo), "log", "--format=", "--name-only", "--no-renames", *shape, *revs,
               "--")
    # A name git cannot resolve fails the command itself; there is nothing it would commit.
    return (out.stdout.splitlines() if out.returncode == 0 else []), False, None


def _staged_protected(command: str = "") -> bool:
    """Print and refuse when a path this session may not change would go into the commit.

    Four ways in, each modelled from the command because the hook runs before it: what the index
    holds, what a `git add` in the same command stages, every tracked change under `-a`, and the
    paths a commit names — all asked of the repo the commit runs in. The check is the guard's OWN
    rule list, imported — a second copy would drift. `git add -A` is the common way in: it stages
    everything the tree happens to hold, including a file that was changed by a reviewed
    `git apply` and is deliberately waiting to be looked at. And a fifth: what a cherry-pick, a
    revert, a merge or an `am` commits (`_history_carries`).
    """
    try:
        from guard_protected_paths import (
            _RULES as RULES,
        )
    except Exception:
        return False  # fail open — the path guard is the authority and it is not importable here
    # A message or a data heredoc whose word is quoted runs nothing; nor does `$(cat <<'EOF' … EOF)`,
    # whose quoted word keeps its body from any expansion, though the quotes around it hide it from
    # `_open_heredocs`. Read raw: stripping comments first misreads a `#` inside `"$(…)"` (#2235 review).
    text = _open_heredocs(_no_quoted_cat(command), quoted=True)
    linked = text
    while (blanked := _LITERAL_MESSAGE.sub(
        lambda m: m[0] if re.search(r"['\"#]", m.string[:m.start()]) else m[1] + "x", linked
    )) != linked:
        linked = blanked
    if _LINKER.search(linked) and any(
        _CD_UP.search(re.sub(r"/(?:\./)+", "/", re.sub(r"[\"'\\]", "", m[0]))) for m in _CD_ARGS.finditer(linked)
    ):
        raise _LinkedWay
    if _CASE.search(re.sub(r"\$(?=['\"])|['\"\\]", "", linked)):
        raise _CaseClause
    if _ODD_HEREDOC.search(linked):
        raise _HeredocWord
    calls, last_cwds = _git_calls(command)
    commits = [(tree, args) for tree, sub, args in calls if sub == "commit"]
    history = [(tree, sub, args) for tree, sub, args in calls if sub in _HISTORY_WRITERS]
    hits: list[tuple[str, str]] = []
    unreadable: list[str] = []
    for tree, sub, args in history:
        top = _toplevel(tree)
        if top is None:
            continue
        paths, commits_index, why = _history_carries(tree, top, sub, args)
        if why:
            unreadable.append(f"  - git {sub}: {why}")
        if commits_index:
            commits.append((tree, []))
        hits += [(p, rule) for p in dict.fromkeys(paths) for rule, rx in RULES if rx.search(p)]
    # A commit `_invokes_git_commit` saw that this reading could not place: its index, asked of every
    # repo the command's `cd`s may stand in rather than of the checkout the hook started in. A folder
    # that is not there yet is asked of this checkout, as before, and of the repo of its nearest folder
    # that is: `mkdir X/new; cd X/new; echo $(git commit …)` commits X's work (#2235 review).
    # A commit in a `$(…)`, a `<(…)` or backticks is never placed, so those repos are asked beside the
    # commits and history writers that were, whenever the line holds one, as with `-a` when it may
    # carry it: `cd X; echo $(git commit -a); git commit` (#2235 review). Any `git` in it may, since a
    # quote or an alias hides the `-a`, and so may a `$` or a backtick, which can hide the `git`; a
    # message read from a heredoc (`-m "$(cat <<'EOF' …)"`) holds neither, nor does a git command no
    # alias can stand for that only reads (`-m "release $(git describe)"`).
    loose = re.search(r"(?:\$\(|[<>]\(|`).*", text, re.S)
    loose_all = loose and re.search(
        r"\bgit\b(?!\s+(?:describe|rev-parse|rev-list|log|show|status|diff|ls-files)\b)|[$`]",
        re.sub(r"[\"'\\]", "", loose[0][1:]),
    )
    fallback = [(t, ["-a"] if loose_all else [], False) for t in dict.fromkeys(
        t for c in last_cwds for t in ([c] if c.exists() else [c, next((p for p in c.parents if p.is_dir()), c)]))]
    unplaced = not commits and not history or loose  # an alias in it hides the word `commit` too
    asked: dict[Path, tuple[subprocess.CompletedProcess[str], subprocess.CompletedProcess[str]]] = {}
    for tree, args, placed in [(t, a, True) for t, a in commits] + (fallback if unplaced else []):
        top = _toplevel(tree)
        if top is None and placed and not tree.exists():  # not the fallback: a `cd` there may fail
            # A folder a `mkdir` before the commit makes lies in the repo of the nearest folder that is
            # there: `mkdir -p sub && cd sub && git commit -a` commits that repo's work (#2235 review).
            top = _toplevel(next((p for p in tree.parents if p.is_dir()), tree))
        # A repo that does not exist yet holds nothing to carry: `git init -q /tmp/x && git -C /tmp/x
        # commit …` was asked of this checkout's index and refused for what waits here (#1370 review).
        if top is None and placed:
            continue
        repo = top or REPO_ROOT
        # `--no-renames` (#1370): a staged rename is read as the path it removes AND the path it
        # adds. Read as a rename, only the new name was listed, and a protected path renamed away
        # left the tree in a commit this guard passed.
        # Asked once per repo: each place a `cd` may miss is asked of this checkout (#2235 review).
        if repo not in asked:
            asked[repo] = (_git("-C", str(repo), "diff", "--cached", "--name-only", "--no-renames"),
                           _git("-C", str(repo), "status", "--porcelain"))
        staged, status = asked[repo]
        # `XY path` — and a rename reads `XY old -> new`, whose NEW name is the one being staged.
        changed = [
            (line[:2], line[3:].split(" -> ")[-1].strip().strip('"'))
            for line in status.stdout.splitlines()
            if len(line) > 3
        ]
        everything, scopes = _commit_scopes(tree, repo, args)
        for add_tree, sub, add_args in calls:
            if sub == "add":
                scopes += _add_scopes(add_tree, repo, add_args)
        carried = set(staged.stdout.splitlines())
        carried.update(path for xy, path in changed if everything and xy != "??")
        carried.update(
            path
            for _xy, path in changed
            if any(s == "" or path == s or path.startswith(s + "/") for s in scopes)
        )
        hits += [(p, why) for p in sorted(carried) for why, rx in RULES if rx.search(p)]
    if unreadable and not hits:
        print(
            "Commit refused — this command writes a commit whose content this guard cannot read:\n"
            + "\n".join(unreadable)
            + "\n\nName what it applies where it can be read — the patch file (`git am <file>`) or "
            "the commits (`git cherry-pick <commit>…`) — and run it again.",
            file=sys.stderr,
        )
        return True
    if not hits:
        return False
    lines = "\n".join(f"  - {p}\n      {why}" for p, why in dict.fromkeys(hits))
    print(
        "Commit refused — this commit would carry a path this session may not change:\n"
        f"{lines}\n\n"
        "These reach the maintainer as a reviewed patch, not as a commit. `git add -A`, "
        "`git commit -a`, a commit that names a directory, and a cherry-pick, revert, merge or "
        "`am` of a change to them take them without asking, which is how this hole was found. "
        "Stage the files you meant to commit by name "
        "(`git add <path> …`) and commit without `-a`, or write the change as an apply script "
        "the maintainer runs in their own shell — the approved route, and one no hook stands in.",
        file=sys.stderr,
    )
    return True


# Git's own global options, the ones that sit BEFORE the subcommand. The value-taking ones have to
# be skipped along with their value, or `git -c core.editor=true commit` reads as a git invocation
# whose subcommand is `core.editor=true`.
_GIT_GLOBAL_WITH_VALUE = {"-c", "-C", "--git-dir", "--work-tree", "--namespace", "--exec-path",
                          "--config-env"}
# Command separators. `git commit` after any of these is still a commit.
_SEGMENTS = re.compile(r"\|\||&&|[;&|\n]")
# The fallback when a segment cannot be tokenised (an unbalanced quote, a heredoc body): still
# better than a substring, because it allows options between `git` and `commit`.
# A `$(git`, `(git` or `` `git `` counts too: `sh -c 'cd x; echo $(git commit -a)'` splits at its `;`
# into two halves that will not tokenise, and the second was no commit (#2235 review).
_LOOSE_COMMIT = re.compile(r"(?:^|[\s;&|($`])(?:[\w./-]*/)?git\b[^;&|\n]*?\bcommit\b")

# Shells that run the string after `-c` as a command line of their own.
_SHELLS = {"bash", "sh", "zsh", "dash", "ksh", "ash", "hush", "mksh"}


def _shell_string(args: list[str]) -> str | None:
    """The string a `bash -c '…'` (or `-lc`, `-o pipefail -c`, …) is handed to run, or None."""
    k = 0
    while k < len(args) and args[k].startswith("-"):
        if args[k] in ("-o", "-O"):
            k += 2  # a shell option and its name
            continue
        if not args[k].startswith("--") and "c" in args[k][1:]:
            return args[k + 1] if k + 1 < len(args) else None
        k += 1
    return None


_COMMITS_READ: dict[str, bool] = {}


def _invokes_git_commit(command: str, depth: int = 0) -> bool:
    """`_reads_git_commit`, once per text: an `eval` and a `$(…)` hand over the same text, and
    reading it twice at every level of `$(eval "$(eval …)")` doubled per level (#2547 review)."""
    if command not in _COMMITS_READ:
        _COMMITS_READ[command] = _reads_git_commit(command, depth)
    return _COMMITS_READ[command]


def _reads_git_commit(command: str, depth: int = 0) -> bool:
    """Whether this command runs `git commit`, however it is written.

    THIS WAS `"git commit" not in command`, AND THAT IS A THIRD OF THE SAME MISTAKE. A substring
    test asks what a command LOOKS like; the question is what it DOES. Every one of these commits,
    and only the first was seen:

        git commit -m x
        git -c core.editor=true commit -F msg        ← what every apply script writes
        cd frontend && git commit -m z
        git -C /opt/balance -c user.name=x commit -am y

    So: split on the separators, tokenise each segment, find a token whose basename is `git`, walk
    past git's own global options (and their values), and ask whether the next word is `commit`.

    A COMMIT HANDED TO ANOTHER SHELL IS STILL A COMMIT (#1382). `bash -c '…'` and `eval '…'` reach
    shlex as one quoted word, and `(git …)` / `$(git …)` as a word glued to its bracket, so none of
    them read as `git`. The string a shell is handed is now asked the same question, and a bracket
    is not part of a name — the reading `ask_before_push.py` gives a push, so the two hooks agree
    on what a command runs, and `gitleaks_precommit.py`, which imports this, agrees with both.

    A COMMIT UNDER ANOTHER NAME IS STILL A COMMIT, AND TEXT ABOUT ONE IS NOT (#1370). An alias
    (`git ci`, `git -c alias.ci=commit ci`) and a `… | xargs git` whose subcommand comes from the
    pipe are read through `_git_calls`. A heredoc that is data and a shell comment are taken out
    first: a note whose text said `git commit` was read as a commit and refused for what the index
    held, while it committed nothing.

    WHAT IT STILL CANNOT SEE, said out loud rather than assumed away: a commit inside a script this
    command runs (`bash apply-x.sh`), or one built by a shell variable (`$GIT commit`). The first of
    those is deliberate — a vetted apply script IS the approved route for a
    money path, and the maintainer runs it in their own shell where no hook fires at all.
    """
    if depth > 50:
        return True  # past fifty commands handed over in one another: read as a commit (#2547)
    try:
        command = _without_comments(_open_heredocs(command, quoted=True))
    except _HeredocWord:
        return "git" in command  # heredocs it cannot open: only a line naming git may commit (#2235 review)
    for segment in _SEGMENTS.split(command):
        if "git" not in segment:
            continue
        try:
            tokens = shlex.split(segment, comments=False)
        except ValueError:
            if _LOOSE_COMMIT.search(segment):
                return True
            continue
        i = 0
        while i < len(tokens):
            name = tokens[i].lstrip("($`").rsplit("/", 1)[-1]
            if name == "eval":
                # The words after `eval` are its command line, read once here: reading them again
                # read every later `eval` once per earlier one, and twenty ran past the timeout.
                # An `eval` is counted as it is named above, `$(eval` too (#2504 review).
                evals = sum(1 for t in tokens[i + 1:] if t.lstrip("($`").rsplit("/", 1)[-1] == "eval")
                if evals > 50 or _invokes_git_commit(" ".join(tokens[i + 1:]), depth + 1):
                    return True
                break
            inner = _shell_string(tokens[i + 1:]) if name in _SHELLS else None
            if inner and _invokes_git_commit(inner, depth + 1):
                return True
            if name != "git":
                i += 1
                continue
            i += 1
            while i < len(tokens) and tokens[i].startswith("-"):
                if tokens[i] in _GIT_GLOBAL_WITH_VALUE:
                    i += 2  # the option and the value it takes
                else:
                    i += 1  # `--git-dir=x`, `-p`, and the rest carry their own value
            if i < len(tokens) and tokens[i].rstrip(")`") == "commit":
                return True
    if "git" not in command:
        return False
    # `_git_calls` reads `$(…)`, backticks and `<(…)` itself, so `"$(git commit …)"` is a commit here;
    # reading each substitution again made the reading quadratic (#2547, merge review).
    return any(sub == "commit" for _t, sub, _a in _git_calls(command)[0])


def main() -> None:
    try:
        data = json.load(sys.stdin)
    except Exception:
        sys.exit(0)  # fail-open

    command = (data.get("tool_input") or {}).get("command") or ""

    if not _invokes_git_commit(command) and not (
        "git" in command
        and any(sub in _HISTORY_WRITERS for _t, sub, _a in _git_calls(command)[0])
    ):
        sys.exit(0)

    # ── A PROTECTED PATH CAN STILL BE COMMITTED, and that is a hole this hook found by falling
    # into it. `guard_protected_paths.py` refuses an Edit or a Write to a money/auth/crypto file,
    # and `guard_protected_paths_bash.py` refuses a shell command that writes to one. Neither
    # looks at `git add`. So a file this session may not TOUCH, it may still STAGE and commit —
    # which is exactly what happened: five money-guarded cards were swept into an unrelated
    # commit by `git add -A`, removing the review step the patch flow exists to preserve.
    #
    # Refused here rather than in the path guard because this is the only hook on the commit
    # itself. Import the same list, never a second copy of it.
    #
    # NOTHING NAMED IN THE COMMAND OPENS IT (#1370). A vetted apply script used to, by appearing
    # anywhere in the text — an `echo` of its path or a trailing `# comment` was enough to switch
    # this check off for a `git add -A && git commit` beside it. The session cannot run one anyway
    # (the Bash guard refuses anything under the maintainer's plans directory), and the maintainer
    # runs theirs in their own shell, where no hook fires, so the exemption only ever did that.
    if _staged_protected(command):
        sys.exit(2)

    text = message_text(command)
    if not text.strip():
        sys.exit(0)  # no message in reach (an editor, a file not written yet): the push gate covers it

    rules = _message_rules()
    if rules is None:
        sys.exit(0)
    internal_re, private_re, internal_note = rules

    checks = [("a private path", private_re)]
    if internal_re is not None:
        checks.append(("an internal name", internal_re))
    hits: list[str] = []
    for line in text.splitlines():
        for label, pattern in checks:
            for m in pattern.finditer(line):
                hits.append(f"{label}: '{m.group(0)}'  in  {line.strip()[:90]}")

    if not hits:
        if internal_re is None:
            # OUT LOUD, the owner's words for #1571: a missing wordlist is never a quiet pass.
            print(json.dumps({"systemMessage": (
                f"Commit-message guard: {internal_note} The message was checked for private "
                "paths only; no internal name was looked for."
            )}))
        sys.exit(0)

    detail = "\n".join(f"  - {h}" for h in dict.fromkeys(hits))
    print(
        "Commit message refused — it would enter PUBLIC history pointing somewhere a reader "
        "cannot follow.\n"
        f"{detail}\n\n"
        "Rewrite the reference in neutral, public terms: say WHAT it is, not where it lives on "
        "this machine. 'the patches go to the operator for review' rather than a path; 'the "
        "development box' rather than its name. Same rule as check_public_tree.py — this is the "
        "same check, moved to the moment the message is written instead of the moment it is "
        "pushed.",
        file=sys.stderr,
    )
    sys.exit(2)  # deny


_TIME_REASON = (
    f"Commit refused — this guard ran out of its {BUDGET_S:g}s budget before it could read "
    "what the commit would carry. The harness lets a command through when it kills a hook "
    "at its timeout, so the guard refuses first. Run the command again; if it keeps "
    "happening, the repository's git is slow to answer `status` or `diff --cached`, or the "
    "command is too long to read: run the commit as a command of its own."
)


def _out_of_time(_signum: int, _frame: object) -> None:
    """The budget ended while the command was still being read (`command eval` x 6000 read past the
    hook's timeout, #2547): refused here, where no `except` on the way can swallow it."""
    print(_TIME_REASON, file=sys.stderr, flush=True)
    os._exit(2)


if __name__ == "__main__":
    signal.signal(signal.SIGALRM, _out_of_time)
    signal.setitimer(signal.ITIMER_REAL, max(BUDGET_S - (time.monotonic() - _STARTED), 0.01))
    try:
        main()
    except _OutOfTime:
        print(_TIME_REASON, file=sys.stderr)
        sys.exit(2)
    except _HeredocWord:
        print(
            "Commit refused — a heredoc here is one this guard does not read as bash does (its word "
            "quoted in part or more than letters, a second one on its line, or one inside a heredoc "
            "a shell runs), so it cannot say where the body ends. Use one plain word such as 'EOF', "
            "one heredoc per line.",
            file=sys.stderr,
        )
        sys.exit(2)
    except _CaseClause:
        print(
            "Commit refused — the command holds a `case`, and this guard does not read which of its "
            "clauses runs or where a `cd` in one goes, so it cannot say which repository the commit "
            "lands in. Run the commit in a command of its own.",
            file=sys.stderr,
        )
        sys.exit(2)
    except _LinkedWay:
        print(
            "Commit refused — the command `cd`s through `name/..` and also runs `ln`, `cp`, `mv`, "
            "`rsync` or `install`, which may make or re-point that link before the `cd`; this guard "
            "reads the link as it is now, so it cannot say which repository the commit lands in. Make "
            "the link in a command of its own, or `cd` by the path without `..`.",
            file=sys.stderr,
        )
        sys.exit(2)
    except _PastBound:
        print(
            "Commit refused — the command hands more than fifty-one commands over in one another "
            "(`eval` or `$(…)` x 52), and this guard reads no further than that, so it cannot say what the "
            "commit would carry. Run the commit as a command of its own.",
            file=sys.stderr,
        )
        sys.exit(2)
    except Exception as exc:  # an error in the reading refuses: an exit of 1 lets the command run (#2235 review)
        print(f"Refused — the commit guard failed while reading the command ({type(exc).__name__}: {exc}), "
              "so it cannot say whether it commits or what a commit would carry.", file=sys.stderr)
        sys.exit(2)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)  # a timer left running kills the exit with SIGALRM
