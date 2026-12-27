#!/usr/bin/env python3
"""PreToolUse guard — a pull request body is checked the moment it is written, not after the push.

WHY THIS EXISTS. CI's check of the body (then the job `PR says what it closes`, since 8 November
2026 a step of the required `fast check`) went red on eight of its last sixty runs — five
branches, all on 12 and 13 September 2026. Its own docstring said "not in the preflight: a pull
request does not exist yet when the local gate runs", and that is true of the BODY. But the
check reads three things, and the other two — the commit messages and the lines the diff adds —
are on the machine before the push. All three are on the machine at the one
moment that matters: `gh pr create --body-file …` and `gh pr edit --body-file …`. Every one of the
five reds would have been caught there: the number in a template example (#764, an added line),
the same number in the commit that removed it, and a stacked branch whose range still carried the
base branch's commits.

ONE DEFINITION, TWO MOMENTS. The rule is `scripts/check_pr_closes_line.py`, run here with
`--range origin/main..HEAD --live-states` — the same reading the CI job makes with `--pr N`, on
the same three inputs, with the same issue states. Nothing is copied; a second copy of a rule is a
second rule.

WHAT IT SEES: `gh pr create` and `gh pr edit` carrying `--body-file <path>` / `-F <path>` /
`--body-file=<path>` / `-F<path>` / `-dF <path>` (#2177), read as bash runs the line (#1943): behind `gh -R <repo>`, a wrapper, a
`bash -c`, an `eval` or a `$(…)` (#2547), and after a `cd`, where a relative body file is looked for and the range
is read. WHAT IT DOES NOT SEE, named rather than assumed away: a body typed inline
with `--body "…"` (the flag is read, but the check then
runs on nothing — it says so and lets the command through), `--editor`, `--fill`, and a body
posted by anything other than `gh pr`. Those reach the CI job, which is why this is one layer of
two and not the only one.

FAILS CLOSED like `guard_ai_attribution.py` and for the same reason: if the rule file cannot be
imported, its reading of a command that names `gh` and `pr` breaks, `git` cannot answer for the
range or the check does not finish in time, the command stops and the message says so. A body
the hook cannot find (no file-valued flag) is not evidence of an offence and is allowed — with the
gap printed, so the omission is a known one.
"""

import functools
import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

HOOK_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Four seams, all for the behaviour test: the rule file (so "missing" can be rehearsed), the
# range (a throwaway repository has no origin/main), a states file in place of `gh` (a test
# must not depend on GitHub answering), and the check's time limit (so "it did not answer" can be
# rehearsed in a second). Unset, every one is the real thing.
SCRIPT = Path(os.environ.get("PR_CLOSES_SCRIPT") or HOOK_ROOT / "scripts" / "check_pr_closes_line.py")
RANGE = os.environ.get("PR_CLOSES_RANGE", "origin/main..HEAD")
STATES_FILE = os.environ.get("PR_CLOSES_STATES_FILE")
# BELOW the 120 s `.claude/settings.json` gives this hook, so the check's own limit is the one that
# fires and the refusal below is what the session reads. The two were the same 120 s, and a
# timeout here was an uncaught exception: either way the hook ended as a non-blocking error and the
# body went out unchecked (#1382). `test_hook_wiring.py` holds the settings above this number. The
# override is clamped to 100 and a value that is not a number falls back to it, so it can only
# make the hook refuse sooner: a larger one would let the harness's kill, which passes the body,
# win.
try:
    CHECK_TIMEOUT_S = min(float(os.environ.get("PR_CLOSES_TIMEOUT_S") or 100), 100.0)
except ValueError:
    CHECK_TIMEOUT_S = 100.0
_BODY_FLAGS = {"--body-file", "-F"}
_PR_VERBS = {"create", "edit"}
_SHELLS = {"bash", "sh", "zsh", "dash", "ksh", "ash", "hush", "mksh"}
_DEPTH = 4  # the `eval`s, `bash -c`s and `$(…)`s inside one another this guard reads
# The reading done on one command and the most it does (#2547 review). A reading costs one, one per
# 128 characters it reads and one per 256 variables it copies in; a line may cost 256 and one per
# 16 of its characters, so it is read about eight times over at most, however it nests.
_READS = [0, 256]
# And the time it takes, well inside the 120 s the hook has and the check's 100 s after it: past it,
# it refuses, as the harness's kill at the timeout would let the command through (#2547 review).
READ_BUDGET_S = 10.0
_POSITIONAL = re.compile(r"\$(?:[@*#\d]|\{[@*#\d])")
_CAT_HEREDOC = re.compile(
    r"\$\(\s*cat[ \t]+<<(-?)[ \t]*(?:'(\w+)'|\"(\w+)\")[ \t]*\n(.*)\n\t*(\w+)[ \t]*(?:\n[ \t]*)?\)", re.S
)
_PROSE_WRITERS = {"cat", "tee", "gh", "git"}
# A name the command may define a function by (`f() {`, `function f {`): more names than bash
# defines, never fewer, in one pass where the shared reader's `functions` takes seconds on a long line.
_FUNCTION = re.compile(r"(?<![^\s;&|()<>'\"])([^\s;&|()<>'\"]+)\s*\(\s*\)|\bfunction\s+([^\s;&|()<>'\"]+)")


class Unreadable(Exception):
    """A `gh pr create|edit` may run where this guard does not read: refused whatever it holds (#2547)."""


def _in_order(text: str, *words: str) -> bool:
    """Whether the text, as written or with its quotes and backslashes taken out, holds the words
    one after the other (`gh`, then `pr`): one search after the other, so linear in the text where
    one pattern for all of them backtracks (#2547 review)."""
    for t in (text, re.sub(r"[\"'\\]", "", text)):
        at = 0
        for word in words:
            found = re.compile(rf"\b(?:{word})\b").search(t, at)
            if not found:
                break
            at = found.end()
        else:
            return True
    return False


def _text_only(word: str) -> bool:
    """Whether the word is one `$(cat <<'EOF' … EOF)` and nothing else: a body behind a quoted
    delimiter, which bash hands over as text, so a `$5` in it is no argument (#2547 review)."""
    whole = _CAT_HEREDOC.fullmatch(word)
    if not whole or whole.group(5) != (whole.group(2) or whole.group(3)):
        return False
    # bash ends a heredoc inside `$(…)` at a line that starts with the delimiter and holds a `)`
    lines = whole.group(4).split("\n")
    return not any((line.lstrip("\t") if whole.group(1) else line).startswith(whole.group(5)) for line in lines)


@functools.lru_cache(maxsize=64)  # once per segment, however many of its words ask
def _expands_positional(segment: str) -> bool:
    """Whether the segment, without the `$(cat <<'EOF' … EOF)` it holds, names a positional: one
    find per such substitution, from where the last one ended, so linear (#2547 review)."""
    import _shell_words as sw

    out, at = [], 0
    for body in sw.substitutions(segment):
        word = f"$({body})"
        if not _text_only(word):
            continue
        k = segment.find(word, at)
        if k < 0:
            break
        out.append(segment[at:k])
        at = k + len(word)
    return bool(_POSITIONAL.search("".join(out) + segment[at:]))


def _prose(segments: list[tuple[str, str]]) -> dict[int, bool]:
    """The commands of `split` that are lines of a heredoc body `cat`, `tee`, `gh` or `git` reads,
    with no `|` after it to hand the text on: text, which the rules of #2547 leave alone. Each says
    whether its `$(…)` and backticks are text too: behind a quoted delimiter only, as bash runs them
    behind a bare one. A body line the reader joined with others (an apostrophe in it), or a body
    that never ends, leaves every line a command."""
    import _shell_words as sw

    prose: dict[int, bool] = {}
    # (delimiter, `<<-`, text, `$(…)` text too) of each heredoc opened
    waiting: list[tuple[str, bool, bool, bool]] = []
    body: tuple[str, bool, bool, bool] | None = None
    for i, (op, segment) in enumerate(segments):
        if body is not None:
            if "\n" in segment:
                return {}
            if op == "\n" and (segment.lstrip("\t") if body[1] else segment) == body[0]:
                body = waiting.pop(0) if waiting else None
            elif body[2]:
                prose[i] = body[3]
            continue
        if op == "\n" and waiting:
            body = waiting.pop(0)
            if (segment.lstrip("\t") if body[1] else segment) == body[0]:
                body = waiting.pop(0) if waiting else None
            elif body[2]:
                prose[i] = body[3]
            continue
        if op == "|" and waiting:
            waiting = [(d, tabs, False, False) for d, tabs, _text, _inert in waiting]
        if "<<" not in segment:
            continue
        cmd = sw.simple(segment)
        writer = bool(cmd.words) and cmd.words[0].text.rsplit("/", 1)[-1] in _PROSE_WRITERS
        waiting += [(target.text, oper.endswith("-"), writer, writer and any(q for _k, _v, q, _s in target.parts))
                    for oper, target in cmd.redirections
                    if oper.lstrip("0123456789") in ("<<", "<<-") and target is not None]
    return prose if body is None and not waiting else {}


def _may_hold_gh(text: str, funcs: frozenset[str]) -> bool:
    """Whether text past `_DEPTH` may run a `gh … pr`: it names one or a function the command
    defines, or a variable, a `$'…'`, a backtick or a quote may spell one. A `$(…)` alone does
    not: its body is part of the text read here."""
    stripped = re.sub(r"[\"'\\]", "", text)
    return any(re.search(r"\bgh\b|\bpr\b|`|\$(?!\()", t) for t in (text, stripped)) or any(
        word in funcs for word in re.findall(r"[^\s;&|()<>]+", text)
    )


def _pr_body_files(
    command: str, here: Path, depth: int = 0, outer: dict[str, list[str]] | None = None,
    funcs: frozenset[str] = frozenset(), text: bool = False,
) -> list[tuple[str, Path | None, Path]]:
    """Every `gh pr create|edit` in the command, with the body file it names (or None) and the
    directory it runs in.

    Read by the reader the guards share (`_shell_words`, #1943), as bash runs the line: past gh's
    `-R <repo>` in front of `pr`, behind a wrapper, inside a string handed to `bash -c` or `eval` or
    a `$(…)` or backticks, and after the `cd` that moves it, where a relative body file is looked for
    and the range is read. Deeper than `_DEPTH` where a `gh … pr` may stand, and a `gh … pr create|edit` another command runs
    (`xargs`, a function's `"$@"`) or behind a word it cannot read (`eval $X gh …`), raise
    `Unreadable` (#2547).
    """
    import _shell_words as sw

    # Each `$(…)`, `eval` and `bash -c` is a reading of its own, and a variable with many values reads
    # the text it hands over once per value: past `_READS` it refuses (#2547 review).
    _READS[0] += 1 + len(command) // 128 + (len(outer or ()) + len(funcs)) // 256
    if _READS[0] > _READS[1]:
        raise Unreadable("more readings of `$(…)`, `eval` and `bash -c` text than this guard makes")
    found: list[tuple[str, Path | None, Path]] = []
    env = sw.Env(sw.assignments(command, outer))
    funcs = funcs | {a or b for a, b in _FUNCTION.findall(command)}
    segments = sw.split(command)
    prose = dict.fromkeys(range(len(segments)), True) if text else _prose(segments)  # an `eval` in prose
    for i, (_op, segment) in enumerate(segments):
        for body in sw.substitutions(segment):
            # `cat` and a quoted heredoc: text, unless an escape, a quote or a variable may spell
            # `gh … pr` in it (`bash <(cat <<'X' …)`, `eval "$(cat <<'X'\n$'\x67'h pr …")`)
            if "cat" not in funcs and _text_only(f"$({body})") and not _may_hold_gh(body, funcs):
                continue
            if depth < _DEPTH:
                found += _pr_body_files(body, here, depth + 1, env.variables, funcs, prose.get(i, False))
            elif _may_hold_gh(body, funcs):
                raise Unreadable(f"a `$(…)` nested past the {_DEPTH} levels this guard reads")
        for argv in sw.argvs(sw.simple(segment).words, env):
            runs = sw.unwrap(argv)
            defines = runs[:1] == ["function"]  # `function f { gh … }`: the body it defines (#2547 review)
            if defines:
                runs = sw.unwrap(runs[2:])
            name = runs[0].rsplit("/", 1)[-1] if runs else ""
            if name in ("cd", "pushd") and len(runs) > 1 and not defines:  # a `cd` it defines stays put
                here = Path(os.path.normpath(here / os.path.expanduser(runs[1])))
                continue
            handed = " ".join(runs[1:]) if name == "eval" else None
            k = 1
            while name in _SHELLS and k < len(runs) and runs[k][:1] in ("-", "+"):
                if runs[k][0] == "-" and not runs[k].startswith("--") and "c" in runs[k][1:]:
                    handed = runs[k + 1] if k + 1 < len(runs) else None
                    break
                k += 2 if runs[k] in ("-o", "+o", "-O", "+O") else 1
            if handed is not None:
                if i not in prose and any(isinstance(w, sw.Unread) for w in runs[1:]) and _in_order(
                    handed, "gh", "pr"
                ):  # `eval "$(echo gh pr create …)"`: what runs is a command's output
                    raise Unreadable(f"`{name}` runs a `gh … pr` built from a word this guard cannot read")
                if depth < _DEPTH:
                    found += _pr_body_files(handed, here, depth + 1, env.variables, funcs, i in prose)  # its `cd` stays there
                elif _may_hold_gh(handed, funcs):
                    raise Unreadable(f"`{name}` nested past the {_DEPTH} levels this guard reads")
                continue
            if name != "gh":
                if i in prose or not (name == "xargs" or name in funcs or runs and isinstance(runs[0], sw.Unread)):
                    continue
                # A `gh pr create|edit` that `xargs`, a function or a word it cannot read runs, also
                # through a shell it hands it to (`xargs sh -c 'gh pr create …'`).
                shell = next((j for j, w in enumerate(runs) if w.rsplit("/", 1)[-1] in _SHELLS), len(runs))
                # What `xargs -I{}`, `-i` or `--replace` puts in a word is a word it cannot read, read
                # from xargs's own options, which end at the command it runs (`xargs grep -ir x`).
                held, value = set(), False
                for w, after in zip(runs[1:], [*runs[2:], ""], strict=True) if name == "xargs" else ():
                    if value or w[:1] != "-" or w == "--":
                        if not value:
                            break
                        value = False
                    elif option := re.fullmatch(r"-\w*?I(.*)|-\w*?i(.*)|--repl\w*(?:=(.*))?", w, re.S):
                        held.add(option[1] or after if option[1] is not None else option[2] or option[3] or "{}")
                        value = option[1] == ""
                    else:
                        value = bool(re.fullmatch(r"-\w*[adELnPs]|--(?:arg-file|delimiter|max-\w+|process-slot-var)", w))
                # After a word it cannot read, from the next word on (`$SHELL -c 'gh pr create …'`),
                # with `gh` where xargs puts a word (`xargs -I{} sh -c '{} pr create …'`).
                text = " ".join(runs[1 if isinstance(runs[0], sw.Unread) else shell:])
                # Where the shell names `gh`, `pr` or a verb, the placeholder may stand for the rest
                # (`sh -c 'gh {} --body-file …'`).
                fill = " gh pr create " if re.search(r"\b(?:gh|pr|create|edit)\b", text) else " gh "
                for h in held - {""}:
                    text = text.replace(h, fill)
                if _in_order(text, "gh", "pr", "create|edit"):
                    raise Unreadable(f"`{name}` runs a `gh pr create|edit` this guard cannot read")
                gh = pr = named = False
                for before, word in zip(["", *runs], runs, strict=False):
                    # One whose last path part is plain text names that program (`$HOME/bin/tool`).
                    tail = word.rsplit("/", 1)[-1].strip("\"'")
                    unread = word[:1] != "-" and any(h in word for h in held if h) or isinstance(word, sw.Unread) and (tail in ("gh", "pr") or not re.fullmatch(r"[\w.+-]+", tail))
                    # A verb, not the value of a one-letter option gh lacks (`$PY -m pytest -k create`).
                    verb = word in _PR_VERBS and not re.fullmatch(r"-[A-QS-Za-z]", before)
                    if pr and (verb or named and unread):  # `xargs -I@ gh pr @ …`
                        raise Unreadable(f"`{name}` runs a `gh pr {word}` this guard cannot read")
                    if not unread and word not in ("gh", "pr") and word[:1] != "-" and before[:1] != "-":
                        gh = pr = named = False  # the verb follows `gh` and `pr`, the words standing in for them and options' values
                    pr = pr or gh and word == "pr" or unread
                    named = named or word.rsplit("/", 1)[-1] == "gh"
                    gh = gh or named or unread
                if name == "xargs" and not held and named:  # it adds the words it reads (`xargs gh pr`)
                    raise Unreadable("`xargs` runs a `gh` with words it reads, which this guard cannot read")
                continue
            k = 1
            while k < len(runs) and runs[k].startswith("-"):
                k += 2 if runs[k] in ("-R", "--repo") else 1
            rest = runs[k:]
            # A word it cannot read where `pr` or the verb stands: `gh $V create`, `gh $R pr create`,
            # `gh "$@"` and `gh pr "$@"` (a function's arguments), `gh pr $V --body-file …`.
            if i not in prose and (rest and isinstance(rest[0], sw.Unread) and (
                _POSITIONAL.search(rest[0]) or len(rest) > 1 and (rest[1] in _PR_VERBS or rest[1] == "pr")
            ) or len(rest) > 1 and rest[0] == "pr" and isinstance(rest[1], sw.Unread) and (
                _POSITIONAL.search(rest[1]) or any(re.match(r"--body-file|-[dwfe]*F", t) for t in rest[2:])
            )):
                raise Unreadable(f"`gh {' '.join(rest[:2])}` holds a word this guard cannot read")
            if len(rest) < 2 or rest[0] != "pr" or rest[1] not in _PR_VERBS:
                continue
            path: Path | None = None
            for j, t in enumerate(rest):
                value = None
                # `-F` glued to its value or behind the flags of gh's that take none (`-dF x`, #2177).
                cluster = re.fullmatch(r"-[dwfe]*F=?(.*)", t, re.S)
                if t in _BODY_FLAGS and j + 1 < len(rest):
                    value = rest[j + 1]
                elif "=" in t and t.split("=", 1)[0] in _BODY_FLAGS:
                    value = t.split("=", 1)[1]
                elif cluster:
                    value = cluster.group(1) or (rest[j + 1] if j + 1 < len(rest) else None)
                # A body file or the arguments from a word it cannot read: `--body-file "$F"` with
                # `F=$(…)`, `f() { gh pr create "$@"; }; f --body-file bad.md` (#2547 review).
                if i not in prose and (isinstance(value, sw.Unread) or isinstance(t, sw.Unread) and (
                    value or _POSITIONAL.search(t) and (not _text_only(t) or _expands_positional(segment))
                )):
                    raise Unreadable(f"`gh pr {rest[1]}` takes its body file from a word this guard cannot read")
                if value and value != "-":  # `-`: the body on stdin, which CI checks
                    p = Path(os.path.expanduser(value))
                    path = p if p.is_absolute() else here / p
            if path is not None and i in prose and not path.is_file():
                path = None  # text, not a command: a file it names need not be there
            found.append((f"gh pr {rest[1]}", path, here))
    return found


def _out_of_time(_signum: int, _frame: object) -> None:
    """The reading ran past `READ_BUDGET_S`: refused here, where no `except` can swallow it."""
    print(
        f"Refused — this guard could not finish reading the command in {READ_BUDGET_S:g}s, so it "
        "cannot say whether it writes a pull request body. Write the body to a file and run `gh pr "
        "create|edit --body-file <file>` as a command of its own.",
        file=sys.stderr, flush=True,
    )
    os._exit(2)


def main() -> None:
    try:
        data = json.load(sys.stdin)
    except Exception:
        sys.exit(0)  # an unreadable payload is not evidence of an offence

    command = (data.get("tool_input") or {}).get("command") or ""
    if not command.strip():
        sys.exit(0)

    cwd = data.get("cwd")
    signal.signal(signal.SIGALRM, _out_of_time)
    signal.setitimer(signal.ITIMER_REAL, READ_BUDGET_S)
    try:
        _READS[:] = [0, 256 + len(command) // 16]
        hits = _pr_body_files(command, Path(cwd) if isinstance(cwd, str) and os.path.isdir(cwd) else Path.cwd())
    except Exception as exc:  # a reading that broke is no answer (#1943)
        # Past the reader's bound it refuses whatever the line holds: `$G$H pr` or `gh $V` past
        # fifty-one nested `eval`s is a `gh … pr` no pattern sees (#2504 review). Below the bound,
        # quotes and backslashes the shell removes do not hide one, in the raw text or without them.
        if type(exc).__name__ not in ("PastCap", "Unreadable") and not _in_order(command, "gh", "pr"):
            sys.exit(0)
        print(
            f"Refused — this command may write a pull request body, and this guard failed while "
            f"reading it: {type(exc).__name__}: {exc}\n\nWrite the body to a file and run `gh pr "
            "create|edit --body-file <file>` as a command of its own. This guard fails closed on purpose.",
            file=sys.stderr,
        )
        sys.exit(2)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)  # the check below has a limit of its own
    if not hits:
        sys.exit(0)  # not a pull request being written

    if not SCRIPT.is_file():
        print(
            f"Refused — `{hits[0][0]}` writes a pull request body, and the rule it is checked "
            f"against is missing: {SCRIPT}\n\n"
            "Restore `scripts/check_pr_closes_line.py` and run the command again. This guard fails "
            "closed on purpose: the check it runs is a required status check, and a body that "
            "skips it here goes red there.",
            file=sys.stderr,
        )
        sys.exit(2)

    # One limit for every check the line asks for, and each body checked once: a line that hands the
    # same `gh pr edit -F` over a thousand times must not outlast the harness (#2547 review).
    deadline = time.monotonic() + CHECK_TIMEOUT_S
    for verb, path, where in dict.fromkeys(hits):
        if path is not None and not path.is_file():
            print(
                f"Refused — `{verb}` names a body file this guard cannot find: {path}\n\n"
                "It names no file from where the command runs, or stands behind a `cd` this guard "
                "cannot follow (`cd \"$(…)\"`, a folder that is not there), so it cannot say which "
                "body reaches `gh` or which branch it is checked against. Run the command from the "
                "checkout itself and name the body file by a path that exists. This guard fails "
                "closed on purpose (#2547 review).",
                file=sys.stderr,
            )
            sys.exit(2)
        if path is None:
            # The body is inline, in $EDITOR, or filled from the commits: nothing to open here.
            print(
                f"[pr-closes] {verb}: no --body-file to read, so the closes-line check runs in CI "
                "only — write the body to a file and pass --body-file to check it here.",
                file=sys.stderr,
            )
            continue
        states = ["--issue-states-file", STATES_FILE] if STATES_FILE else ["--live-states"]
        # The range is read where the command runs, which is where the branch is: behind its `cd`.
        try:
            proc = subprocess.run(
                [sys.executable, str(SCRIPT), "--body-file", str(path), "--range", RANGE, *states],
                capture_output=True, text=True, timeout=max(deadline - time.monotonic(), 0.01), check=False,
                cwd=str(where),
            )
        except (subprocess.TimeoutExpired, OSError) as exc:
            print(
                f"Refused — `{verb}` writes a pull request body, and its check did not answer: "
                f"{type(exc).__name__}: {exc}\n\n"
                "Run `python3 scripts/check_pr_closes_line.py --body-file <file> --range "
                f"{RANGE} --live-states` by hand to see why, then run the command again. This guard "
                "fails closed on purpose: a check that did not answer is not a check that passed.",
                file=sys.stderr,
            )
            sys.exit(2)
        if proc.returncode == 0:
            continue
        detail = (proc.stderr or proc.stdout).strip()
        print(
            f"Refused — `{verb}` would post a body that `fast check` refuses "
            f"(The body carries a Closes line):\n\n"
            f"{detail}\n\n"
            f"Fix the body in {path} and run the command again. This is the CI job's own check, "
            f"read locally on {RANGE}; what is red here is red there.",
            file=sys.stderr,
        )
        sys.exit(2)
    sys.exit(0)


if __name__ == "__main__":
    main()
