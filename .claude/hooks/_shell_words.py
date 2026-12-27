"""One reading of a shell command line, shared by the guards (#1943).

THE GUARDS READ A COMMAND THEIR OWN WAYS, AND BASH RUNS IT ANOTHER. The push gate cut a line with a
regular expression and read its words with shlex; the discard rule of the shell guard cut it with a
splitter of its own and read the words with shlex too; and where one agreed with bash the other did
not. A line continuation between `git -C <dir>` and `push`, `git $'push'`, a redirection before the
subcommand (`git 2>&1 push`), `true&git push`, git by its exec path, a variable, a function or a
`--config-env` alias as the subcommand: each was a command a guard read as harmless and bash ran as a
push or a discard (measured 6 October 2026). This module is the one reading they share, in bash's
own order:

* `split` cuts a line into commands at `&&`, `||`, `;`, `|`, `|&`, a newline and a lone `&`, outside
  quotes, a `$(…)` and a comment, and never at the `&` of a redirection (`2>&1`, `&>`, `>&2`);
* `simple` reads one command: a backslash-newline joins its lines, `$'…'` is decoded, quotes are
  removed, a redirection is no word, and the `NAME=value` words in front are its environment;
* `assignments` holds what the line gives a variable, and `expand`/`argvs` give a word its value
  from there. A value this reader cannot know — a variable set elsewhere, a `$(…)` that would have
  to run — is an `Unread`, which a guard treats as unknown rather than as harmless;
* `functions` takes a function's definition out of the line, for a guard to read its body where
  it is called, with the arguments of the call; `uncommented` takes its comments out, and
  `substitutions` gives the command lines its `$(…)` and backticks run;
* `unwrap` finds the command a wrapper runs (`sudo`, `env`, `timeout`, …) — `unwrapped` with the
  variables and the directory the wrappers give it, and `env -S`'s string split into words — and
  `git_call` the subcommand git runs: past its options, under its exec path (`git-push`), with the
  tree and the config its options and environment name.

It reads; it never runs anything.
"""

from __future__ import annotations

import functools
import os
import re
import shlex


class Unread(str):
    """The text of a word whose value this reader cannot know: it holds a command substitution, or a
    variable or parameter the command line does not set."""


class Remapped(Unread):
    """The tree a wrapper gives its command when it swaps the root or remaps the filesystem
    (`unshare -R`, a bind, any bwrap or firejail, a unit on another machine): no directory behind it,
    however absolute, names a tree on this host, so a guard keeps it unread to the end (#2560)."""


class Many(Unread):
    """The value of a variable grown past the readings this reader follows (`+=` over many values),
    and a word of a command with more readings than it follows: unread at a bound, not unknowable,
    so a guard that lets an unknowable word in a script by refuses this one (#2228 final review)."""


class PastCap(Exception):
    """A reading stopped at one of its bounds: what lies past it is unread (#2228 final review)."""


_EVAL_DEPTH = [0]  # how many `eval`s the reading of `_filled` is inside (#2504)


class Split(Unread):
    """A word whose splitting this reader cannot know: an unquoted expansion under an `IFS` the line
    sets, or an operation on `IFS` (`${IFS:0:1}`). It may be several words, a command among them."""


class Expanded(str):
    """A word that holds the value of a variable: read, but not written as such in the command."""


class Word:
    """One word of a command: its source text, and its parts — `(kind, value, quoted, spelled)`, where
    kind is "lit" (text), "var" (a parameter: its name or `${…}` body) or "run" (a substitution)."""

    __slots__ = ("parts", "raw")

    def __init__(self, raw: str, parts: list[tuple[str, str, bool, str]]):
        self.raw, self.parts = raw, parts

    @property
    def text(self) -> str:
        """The word with its quotes removed and each expansion written as it stands (`$x`, `$(…)`)."""
        return "".join(value if kind == "lit" else spelled for kind, value, _q, spelled in self.parts)

    @property
    def literal(self) -> bool:
        """Whether the word holds no expansion at all."""
        return all(kind == "lit" for kind, _v, _q, _s in self.parts)

    @property
    def bare(self) -> bool:
        """Whether the word is plain text with no quote: what bash reads as a reserved word."""
        return all(kind == "lit" and not quoted for kind, _v, quoted, _s in self.parts)

    def __repr__(self) -> str:
        return f"Word({self.raw!r})"


class Simple:
    """One simple command: `words` from its command word on, `prefix` the `NAME=value` words in front
    of it (name, value, whether it appends), `redirections` as `(operator, target)`, `loop` the name
    and words of a `for` header, `unterminated` when a quote or a substitution never closes, and
    `parens` how many `(` and `)` it holds outside its words."""

    __slots__ = ("loop", "parens", "prefix", "redirections", "unterminated", "words")

    def __init__(self) -> None:
        self.words: list[Word] = []
        self.prefix: list[tuple[str, Word, bool]] = []
        self.redirections: list[tuple[str, Word | None]] = []
        self.loop: tuple[str, list[Word] | None] | None = None  # None: no `in`, the arguments
        self.unterminated = False
        self.parens = (0, 0)


class Env:
    """What a word may expand to: the line's variables (name -> every value it is given) and, inside a
    function's body, the arguments of the call (`$1`, `"$@"`); None where they cannot be known."""

    __slots__ = ("params", "variables")

    def __init__(self, variables: dict[str, list[str]] | None = None, params: list[str] | None = None):
        self.variables, self.params = variables or {}, params


# ── Finding where a quote, a substitution or an expansion ends ─────────────────────────────────────

# A heredoc opened inside a `$(…)`: its body is text, and an apostrophe in it closes nothing.
_HEREDOC_IN = re.compile(r"<<(-?)[ \t]*(?:'([^'\n]*)'|\"([^\"\n]*)\"|\\?([^\s;&|<>()]+))")


def _close_backtick(text: str, i: int) -> int:
    """The index of the backtick that closes one opened before `i`, or len(text)."""
    while i < len(text):
        if text[i] == "\\":
            i += 2
            continue
        if text[i] == "`":
            return i
        i += 1
    return len(text)


def _close_double(text: str, i: int) -> int:
    """The index of the `"` that closes one opened before `i`, or len(text)."""
    while i < len(text):
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if c == '"':
            return i
        if c == "`":
            i = _close_backtick(text, i + 1) + 1
            continue
        if c == "$" and text[i + 1:i + 2] in ("(", "{"):
            i = (_close_paren if text[i + 1] == "(" else _close_brace)(text, i + 1) + 1
            continue
        i += 1
    return len(text)


def _close_brace(text: str, i: int) -> int:
    """The index of the `}` that closes the `${` whose brace is at `i`, or len(text)."""
    depth = 0
    while i < len(text):
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if c == "$" and text[i + 1:i + 2] == "'":
            i = _ansi_c(text, i + 2)[1]
            continue
        if c == "'":
            end = text.find("'", i + 1)
            i = len(text) if end < 0 else end + 1
            continue
        if c == '"':
            i = _close_double(text, i + 1) + 1
            continue
        if c == "$" and text[i + 1:i + 2] == "(":
            i = _close_paren(text, i + 1) + 1
            continue
        depth += (c == "{") - (c == "}")
        if c == "}" and depth == 0:
            return i
        i += 1
    return len(text)


def _close_paren(text: str, i: int, closes: dict[int, int] | None = None) -> int:
    """The index of the `)` that closes the `(` at `i`, or len(text): quotes, escapes, nested
    substitutions, comments and the body of a heredoc inside are stepped over as bash steps over them.
    A `$'…'` ends at an unescaped `'` (#1943 review): read as `'…'`, its `\\'` closed it and the rest of
    the line became one word no guard read. `closes`, when given, gets the same answer for each `(` met
    on the way that no heredoc waits before (#2434): from there this walk is the one it would take."""
    depth, pending, start, starts = 0, [], i, []
    while i < len(text):
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if c == "$" and text[i + 1:i + 2] == "'":
            i = _ansi_c(text, i + 2)[1]
            continue
        if c == "'":
            end = text.find("'", i + 1)
            if end < 0:
                break
            i = end + 1
            continue
        if c == '"':
            i = _close_double(text, i + 1) + 1
            continue
        if c == "`":
            i = _close_backtick(text, i + 1) + 1
            continue
        if c == "#" and (i == start + 1 or text[i - 1] in " \t\n;&|("):
            end = text.find("\n", i)
            i = len(text) if end < 0 else end
            continue
        if text.startswith("<<", i) and not text.startswith("<<<", i):
            opened = _HEREDOC_IN.match(text, i)
            if opened:
                pending.append((opened.group(1) == "-", next(g for g in opened.groups()[1:] if g is not None)))
                i = opened.end()
                continue
        if c == "\n" and pending:
            i += 1
            for strip, delimiter in pending:
                while i < len(text):
                    end = text.find("\n", i)
                    line = text[i:len(text) if end < 0 else end]
                    i = len(text) if end < 0 else end + 1
                    if (line.lstrip("\t") if strip else line) == delimiter:
                        break
            pending = []
            continue
        depth += (c == "(") - (c == ")")
        if closes is not None and c in "()":
            if c == "(":
                starts.append(None if pending else i)
            elif starts and (at := starts.pop()) is not None:
                closes[at] = i
        if c == ")" and depth == 0:
            return i
        i += 1
    if closes is not None:
        closes.update((at, len(text)) for at in starts if at is not None)
    return len(text)


# ── The words of a line ──────────────────────────────────────────────────────────────────────────

_ANSI_C = {"a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f", "n": "\n", "r": "\r", "t": "\t",
           "v": "\v", "\\": "\\", "'": "'", '"': '"', "?": "?"}
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_REDIRECTION = re.compile(r"<<<|<<-|<<|<>|<&|<|>>|>\||>&|>")


def _ansi_c(text: str, i: int) -> tuple[str, int, bool]:
    """(the text of a `$'…'` whose body starts at `i`, decoded; the index after it; whether it closed)."""
    out = []
    while i < len(text):
        c = text[i]
        if c == "'":
            return "".join(out), i + 1, True
        if c != "\\" or i + 1 >= len(text):
            out.append(c)
            i += 1
            continue
        e = text[i + 1]
        octal = re.match(r"[0-7]{1,3}", text[i + 1:])
        width = {"x": 2, "u": 4, "U": 8}.get(e)
        hexadecimal = re.match(rf"[0-9A-Fa-f]{{1,{width}}}", text[i + 2:]) if width else None
        if e in _ANSI_C:
            out.append(_ANSI_C[e])
            i += 2
        elif octal:
            out.append(chr(int(octal.group(0), 8) & 0xFF))
            i += 1 + len(octal.group(0))
        elif hexadecimal:
            out.append(chr(min(int(hexadecimal.group(0), 16), 0x10FFFF)))
            i += 2 + len(hexadecimal.group(0))
        # `\c` takes the next character as its own, but a shell finds the closing quote first, reading
        # a backslash and one character as a pair: so `$'\c'` closes at that quote, and so does `$'\c\\'`.
        elif e == "c" and text[i + 2:i + 3] == "\\":  # control-backslash, which takes a second backslash
            after = text[i + 3:i + 4]
            out.append("\x1c" + ("" if after == "\\" else after))
            i += 4
        elif e == "c" and i + 2 < len(text) and text[i + 2] != "'":
            out.append(chr(ord(text[i + 2]) & 0x1F))
            i += 3
        else:
            out.append("\\" + e)
            i += 2
    return "".join(out), len(text), False


def _dollar(text: str, i: int, quoted: bool) -> tuple[list[tuple[str, str, bool, str]], int, bool]:
    """(the parts a `$` at `i` opens, the index after them, whether they closed)."""
    nxt = text[i + 1:i + 2]
    if nxt == "'" and not quoted:
        value, end, closed = _ansi_c(text, i + 2)
        return [("lit", value, True, value)], end, closed
    if nxt == '"' and not quoted:
        return _double(text, i + 2)
    if nxt == "(":
        end = _close_paren(text, i + 1)
        body = text[i + 2:end]
        return [("run", body, quoted, text[i:end + 1])], end + 1, end < len(text)
    if nxt == "{":
        end = _close_brace(text, i + 1)
        return [("var", text[i + 2:end], quoted, text[i:end + 1])], end + 1, end < len(text)
    name = _NAME.match(text, i + 1)
    if name:
        return [("var", name.group(0), quoted, "$" + name.group(0))], name.end(), True
    if nxt and nxt in "@*#?$!-0123456789":
        return [("var", nxt, quoted, "$" + nxt)], i + 2, True
    return [("lit", "$", quoted, "$")], i + 1, True


def _double(text: str, i: int) -> tuple[list[tuple[str, str, bool, str]], int, bool]:
    """(the parts of a `"…"` whose body starts at `i`, the index after it, whether it closed)."""
    parts: list[tuple[str, str, bool, str]] = []
    buf: list[str] = []

    def flush() -> None:
        if buf:
            parts.append(("lit", "".join(buf), True, "".join(buf)))
            buf.clear()

    while i < len(text):
        c = text[i]
        if c == '"':
            flush()
            return parts or [("lit", "", True, "")], i + 1, True
        if c == "\\":
            nxt = text[i + 1:i + 2]
            if nxt == "\n":
                i += 2
                continue
            buf.append(nxt if nxt and nxt in '$`"\\' else "\\")
            i += 2 if nxt and nxt in '$`"\\' else 1
            continue
        if c == "$":
            found, i, _closed = _dollar(text, i, True)
            flush()
            parts += found
            continue
        if c == "`":
            end = _close_backtick(text, i + 1)
            flush()
            parts.append(("run", text[i + 1:end], True, text[i:end + 1]))
            i = end + 1
            continue
        buf.append(c)
        i += 1
    flush()
    return parts or [("lit", "", True, "")], len(text), False


@functools.lru_cache(maxsize=1024)
def _lex(text: str) -> tuple[tuple[tuple[str, object, int, int], ...], bool]:
    """(the tokens of `text` as `(kind, value, start, end)`, whether a quote or a substitution never
    closed). A kind is "word" (a Word), "op" (`&&`, `||`, `|`, `|&`, `;`, `;;`, `&`, a newline),
    "redir" (the operator with its descriptor: `2>&`, `>`, `<<`) or "paren". One guard cuts, reads
    and expands a line several times over, so its reading is kept; no caller changes a token."""
    tokens: list[tuple[str, object, int, int]] = []
    parts: list[tuple[str, str, bool, str]] | None = None
    start = 0
    unterminated = False

    def add(found: list[tuple[str, str, bool, str]], at: int) -> None:
        nonlocal parts, start
        if parts is None:
            parts, start = [], at
        for part in found:
            last = parts[-1] if parts else None
            if last and last[0] == part[0] == "lit" and last[2] == part[2]:
                parts[-1] = ("lit", last[1] + part[1], last[2], last[3] + part[3])
            else:
                parts.append(part)

    def end(at: int) -> None:
        nonlocal parts
        if parts is not None:
            tokens.append(("word", Word(text[start:at], parts), start, at))
            parts = None

    i = 0
    while i < len(text):
        c = text[i]
        if c == "\\":
            if text.startswith("\\\n", i):
                i += 2  # a line continuation: the two lines are one, inside a word too
                continue
            add([("lit", text[i + 1:i + 2] or "\\", True, text[i + 1:i + 2] or "\\")], i)
            i += 2
            continue
        if c in " \t":
            end(i)
            i += 1
            continue
        if c == "#" and parts is None:
            newline = text.find("\n", i)
            i = len(text) if newline < 0 else newline
            continue
        if c in "\n;&|":
            if c == "&" and text.startswith("&>", i):
                end(i)
                op = "&>>" if text.startswith("&>>", i) else "&>"
                tokens.append(("redir", op, i, i + len(op)))
                i += len(op)
                continue
            end(i)
            op = next(o for o in ("&&", "||", "|&", ";;&", ";;", ";&", c) if text.startswith(o, i))
            tokens.append(("op", op, i, i + len(op)))
            i += len(op)
            continue
        if c in "<>":
            if text[i + 1:i + 2] == "(":  # a process substitution is a word, not a redirection
                close = _close_paren(text, i + 1)
                unterminated = unterminated or close >= len(text)
                add([("run", text[i + 2:close], False, text[i:close + 1])], i)
                i = close + 1
                continue
            fd, at = "", i
            if parts is not None and all(k == "lit" and not q for k, _v, q, _s in parts) and "".join(
                    v for _k, v, _q, _s in parts).isdigit():
                fd, at, parts = "".join(v for _k, v, _q, _s in parts), start, None
            end(i)
            op = _REDIRECTION.match(text, i).group(0)
            tokens.append(("redir", fd + op, at, i + len(op)))
            i += len(op)
            continue
        if c in "()":
            if c == "(" and parts is not None and parts[-1][0] == "lit" and re.fullmatch(
                    r"[A-Za-z_][A-Za-z0-9_]*\+?=", "".join(v for _k, v, _q, _s in parts)):
                close = _close_paren(text, i)  # an array assignment, `a=(x y)`: one word
                add([("lit", text[i:close + 1], True, text[i:close + 1])], i)
                i = close + 1
                continue
            end(i)
            tokens.append(("paren", c, i, i + 1))
            i += 1
            continue
        if c == "'":
            close = text.find("'", i + 1)
            if close < 0:
                unterminated, close = True, len(text)
            add([("lit", text[i + 1:close], True, text[i + 1:close])], i)
            i = close + 1
            continue
        if c == '"':
            found, after, closed = _double(text, i + 1)
            unterminated = unterminated or not closed
            add(found, i)
            i = after
            continue
        if c == "$":
            found, after, closed = _dollar(text, i, False)
            unterminated = unterminated or not closed
            add(found, i)
            i = after
            continue
        if c == "`":
            close = _close_backtick(text, i + 1)
            unterminated = unterminated or close >= len(text)
            add([("run", text[i + 1:close], False, text[i:close + 1])], i)
            i = close + 1
            continue
        add([("lit", c, False, c)], i)
        i += 1
    end(len(text))
    return tuple(tokens), unterminated


@functools.lru_cache(maxsize=4096)
def split(text: str) -> list[tuple[str, str]]:
    """(the operator before it, its text) for every command in `text`, empty ones included.

    The cuts are bash's: `&&`, `||`, `;`, `|`, `|&`, a newline and a lone `&` — glued to a word or
    not (`true&git push`) — outside quotes, a `$(…)`, backticks and a comment. A backslash-newline
    joins two lines, and the `&` of a redirection (`2>&1`, `&>`, `>&2`) cuts nothing. A quote that
    never closes runs to the end, as bash reads it.
    """
    out, last, op = [], 0, ""
    for kind, value, start, end in _lex(text)[0]:
        if kind == "op":
            out.append((op, text[last:start]))
            op, last = "|" if value == "|&" else str(value), end
    out.append((op, text[last:]))
    return out


def body_end(lines: list[str], at: int, delimiter: str, strip: bool, joins: bool) -> tuple[int, int] | None:
    """(first, last) of the lines from `at` on that make a heredoc's delimiter line, or None when it
    never comes. Under a delimiter with no quote in it, a body line ending in a backslash joins the
    next before it is compared (`EO\\` and `F` end a `<<EOF`), as bash reads the body. The push gate's
    reading, here so the shell and commit guards end a body where it does (#3032)."""
    while at < len(lines):
        first, line = at, lines[at]
        while joins and odd_backslash(line) and at + 1 < len(lines):
            at += 1
            line = line[:-1] + lines[at]
        if (line.lstrip("\t") if strip else line) == delimiter:
            return first, at
        at += 1
    return None


def odd_backslash(text: str) -> bool:
    """Whether `text` ends in a backslash no other backslash escapes."""
    return (len(text) - len(text.rstrip("\\"))) % 2 == 1


def uncommented(text: str) -> str:
    """`text` without its comments: a `#` that starts a word, outside quotes and substitutions, to
    the end of its line. A comment is never read by bash, so nothing in one counts."""
    out, last = [], 0
    for _kind, _value, start, end in _lex(text)[0]:
        out += [text[last:start].split("#", 1)[0], text[start:end]]
        last = end
    return "".join(out) + text[last:].split("#", 1)[0]


_ARRAY = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\+?=\(")
# The start of a `${…}` whose word is expanded as it stands (`-`, `=`, `+`, `?`, with or without `:`):
# in double quotes or a heredoc a `'` in that word is text, while a pattern's (`#`, `%`, `/`) quotes,
# in bash and dash alike (#2281); after a `!` too, the name's value naming the variable.
_WORD_OPERATOR = re.compile(r"!?(?:[A-Za-z_][A-Za-z0-9_]*|[0-9]+|[@*#?$!-])(?:\[[^]]*\])?:?[-=+?]")


def substitutions(text: str, heredoc: bool = False) -> list[str]:
    """The command lines bash runs inside the substitutions of `text` — `$(…)`, backticks, `<(…)` and
    `>(…)`, in a word, in double quotes, in a `${…}` and in an array's list — each ending where the
    word reader ends it (#1943 review): a reader of its own stopped at the first `)` and the next
    backtick, so a comment, an escaped `)` or a heredoc holding one put the command after it outside
    the body and inside the word, where no guard read it. A backtick's body is unescaped as bash
    unescapes it. With `heredoc`, `text` is the body of a heredoc whose delimiter is unquoted: a quote
    there is text, and a substitution runs wherever it stands."""
    return list(_substitutions(text, bool(heredoc)))


@functools.cache
def _substitutions(text: str, heredoc: bool) -> tuple[str, ...]:
    """`substitutions`, kept once per text: a nested double-quoted `${a:-"${a:-…}"}` reads each
    operator word both ways, so read again it doubled with each level (#2281 review: 23 levels
    took 74 s in the secret scan, past its hook's timeout). Unbounded: a hook reads one command and
    exits, and a bounded cache dropped a level's words before their second reading once a level
    held more than half its size (#2281 review: 2100 per level at depth 9 took 88 s)."""
    out: list[str] = []
    i = 0
    while heredoc and i < len(text):
        c, nxt = text[i], text[i + 1:i + 2]
        if c == "\\":
            i += 2
        elif c == "$" and nxt in ("(", "{"):
            end = (_close_paren if nxt == "(" else _close_brace)(text, i + 1)
            body = text[i + 2:end]
            out += [body] if nxt == "(" else _brace_word(body, True)
            i = end + 1
        elif c == "`":
            end = _close_backtick(text, i + 1)
            out.append(re.sub(r"\\([\\`$])", r"\1", text[i + 1:end]))
            i = end + 1
        else:
            i += 1
    for kind, value, _start, _end in [] if heredoc else _lex(text)[0]:
        if kind != "word" or not isinstance(value, Word):
            continue
        array = _ARRAY.match(value.raw)
        if array:  # `a=(x $(…))`: the list is words of their own
            out += substitutions(value.raw[array.end():_close_paren(value.raw, array.end() - 1)])
        for part, body, quoted, spelled in value.parts:
            if part == "run":
                out.append(re.sub(r"\\([\\`$])", r"\1", body) if spelled.startswith("`") else body)
            elif part == "var" and spelled.startswith("${"):
                # `${x:-$(…)}`: the word in it is expanded; in double quotes (or a heredoc) a `'` in it
                # is text there, so `"${x:-'$(…)'}"` runs the `$(…)` (#2281, measured in bash and dash).
                out += _brace_word(body, quoted)
    return tuple(out)


def _brace_word(body: str, quoted: bool) -> list[str]:
    """The substitutions of a `${…}`'s text. In double quotes or a heredoc an operator's word is read
    both as text, where a `'` is text, and as words, where a `<(…)` or `>(…)` runs as it did before
    #2281: whichever bash runs, this reads (#2281 review: `"${x:-<(git push)}"` had passed)."""
    if quoted and _WORD_OPERATOR.match(body):
        return list(dict.fromkeys(substitutions(body) + substitutions(body, True)))
    return substitutions(body)


# Reserved words that stand in front of a command and run none themselves.
_LEADING = {"if", "then", "else", "elif", "do", "while", "until", "!", "{"}
_ASSIGNMENT = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)(\+?)=")


def _assignment(word: Word) -> tuple[str, Word, bool] | None:
    """(name, value, appends) when `word` is an assignment — its name and `=` written plainly."""
    kind, value, quoted, _s = word.parts[0] if word.parts else ("", "", True, "")
    found = _ASSIGNMENT.match(value) if kind == "lit" and not quoted else None
    if not found:
        return None
    rest = value[found.end():]
    parts = ([("lit", rest, False, rest)] if rest else []) + word.parts[1:]
    return found.group(1), Word(word.raw[found.end():], parts or [("lit", "", True, "")]), bool(found.group(2))


@functools.lru_cache(maxsize=4096)
def simple(segment: str) -> Simple:
    """One command of `split`, read: its words, the assignments in front, its redirections."""
    tokens, unterminated = _lex(segment)
    cmd = Simple()
    cmd.unterminated = unterminated
    words: list[Word] = []
    # A `)` that closes nothing ends a case clause's patterns (`push) git push`), and so does one that
    # closes a `(` with words after it (`(push) git push`): the command is what follows. A subshell's
    # parentheses (`(git push)`) take nothing away.
    k, depth, patterns = 0, 0, None
    while k < len(tokens):
        kind, value, _s, _e = tokens[k]
        if kind == "redir":
            target = tokens[k + 1][1] if k + 1 < len(tokens) and tokens[k + 1][0] == "word" else None
            cmd.redirections.append((str(value), target if isinstance(target, Word) else None))
            k += 2 if target is not None else 1
            continue
        if kind == "paren":
            depth += 1 if value == "(" else -1 if depth else 0
            patterns = len(words) if value == ")" and depth == 0 else patterns
            cmd.parens = (cmd.parens[0] + (value == "("), cmd.parens[1] + (value == ")"))
        elif kind == "word" and isinstance(value, Word):
            if patterns is not None:
                words, patterns = words[patterns:], None
            words.append(value)
        k += 1
    while words:
        if words[0].bare and words[0].text in _LEADING:
            words.pop(0)
            continue
        found = _assignment(words[0])
        if not found:
            break
        cmd.prefix.append(found)
        words.pop(0)
    if words and words[0].bare and words[0].text in ("for", "select"):
        if len(words) > 1:
            cmd.loop = (words[1].text, [w for w in words[3:] if not (w.bare and w.text == "do")]
                        if len(words) > 2 and words[2].text == "in" else None)
        # `for a do git …; done`: with no `in`, the body may begin on the same line (#2366).
        words = words[3:] if len(words) > 3 and words[2].bare and words[2].text == "do" else []
    cmd.words = words
    return cmd


# ── What a word becomes ──────────────────────────────────────────────────────────────────────────

# How many readings of a word, a command or a variable are followed; past this, it is unknown, never
# cut short: a value dropped at a limit would be a value no guard read.
_ALTERNATIVES = 16
# Text bash expands against the file system or into several words: a glob, a brace expansion.
_PATTERN = re.compile(r"[*?]|\[[^\]]*\]|\{[^{}]*(?:,|\.\.)[^{}]*\}")
GLOB_OR_BRACE = _PATTERN  # the guard tests a word's quote-removed text with it too (#2400 review)
_IFS = re.compile(r"[ \t\n]+")
_PARAMETER = re.compile(r"([A-Za-z_][A-Za-z0-9_]*|[@*#?$!0-9-])(?:(:?[-=+?])(.*))?", re.S)
_ARRAY_ALL = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)\[([@*])\]")
# A word that expands an array whole: in the command's place, every word of the command (#2177).
ARRAY_WORD = re.compile(r"\$\{!?[A-Za-z_][A-Za-z0-9_]*\[")
# An element given by its index (`[1]=push`), and an assignment to one (`a[1]=push`).
_SUBSCRIPTED = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)?\[[^\]]*\]\+?=")


def _elements(value: str) -> list[str] | None:
    """The elements of an array the line fills (`a=(git push)`), each word as written; one bash
    expands further (a variable, a glob, a brace, a `~`) is an `Unread`. A plain value is one element;
    a value it cannot know, or an array filled by index, is None."""
    if isinstance(value, Unread):
        return None
    if not (value.startswith("(") and value.endswith(")")):
        return [value]
    words = [w for kind, w, _s, _e in _lex(value[1:-1])[0] if kind == "word" and isinstance(w, Word)]
    if any(_SUBSCRIPTED.match(w.raw) for w in words):
        return None
    return [w.text if w.literal and not w.raw.startswith("~") and not any(
        not quoted and _PATTERN.search(v) for _k, v, quoted, _s in w.parts) else Unread(w.text) for w in words]


def _lookup(spec: str, env: Env, quoted: bool) -> list[str | list[str]] | None:
    """The values a parameter may have — a list for `"$@"` and `"${a[@]}"`, whose words stay apart —
    or None when this reader cannot know them. `IFS` the line does not set is bash's own default."""
    array = _ARRAY_ALL.fullmatch(spec)
    if array:
        readings = [_elements(v) for v in env.variables.get(array.group(1), [])]
        if not readings or any(r is None for r in readings):
            return None
        arrays: list[str | list[str]] = []
        for r in readings:
            joined = " ".join(r or [])
            arrays.append(list(r or []) if quoted and array.group(2) == "@" else
                          Unread(joined) if any(isinstance(e, Unread) for e in r or []) else joined)
        return arrays
    found = _PARAMETER.fullmatch(spec)
    if not found:
        return None  # `${#x}`, `${x%y}`, `${!x}`, …: an operation this reader does not perform
    name, op, word = found.groups()
    unset = False
    if name in ("@", "*"):
        if env.params is None:
            return None
        values: list[str | list[str]] = [list(env.params)] if quoted and name == "@" else [" ".join(env.params)]
    elif name.isdigit() or name == "#":
        if env.params is None or name == "0":
            return None
        # `$N` takes one look, at its word or none (#2349). A missing word is unset, which an operator
        # without a colon tells from an empty one: `${2+n}` with one argument is empty (#2366 review).
        at = [] if name == "#" else list(env.params[int(name) - 1:int(name)])
        unset = name != "#" and not at
        values = [str(len(env.params))] if name == "#" else [next(iter(at), "")]
    elif name in env.variables:
        values = list(env.variables[name])
    elif name == "IFS":
        values = [" \t\n"]
    else:
        return None
    if not values:
        return None  # a variable left with no value (`for a in;`) is unknown, never no words (#2236)
    if op is None or op.endswith("?"):
        return values
    if re.search(r"[$`\\'\"]", word or ""):
        return None
    colon = op.startswith(":") or unset  # unset, `${1+n}` and `${1-w}` read as `${1:+n}` and `${1:-w}`
    out: list[str | list[str]] = []
    for value in values:
        empty = value == "" or value == []
        if op.endswith("+"):
            out.append("" if empty and colon else word)
        else:
            out.append(word if empty and colon else value)
    return out


class _Field:
    """The fields one reading of a word has built so far."""

    __slots__ = ("cur", "done", "expanded", "have", "many", "split", "unread")

    def __init__(self) -> None:
        self.done: list[str] = []
        self.cur, self.have, self.unread, self.expanded, self.split = "", False, False, False, False
        self.many = False

    def copy(self) -> _Field:
        twin = _Field()
        twin.done, twin.cur, twin.have = list(self.done), self.cur, self.have
        twin.unread, twin.expanded, twin.split, twin.many = self.unread, self.expanded, self.split, self.many
        return twin

    def close(self) -> None:
        if self.have:
            self.done.append(Many(self.cur) if self.many else Split(self.cur) if self.split else Unread(self.cur)
                             if self.unread else Expanded(self.cur) if self.expanded else self.cur)
        self.cur, self.have, self.unread, self.expanded, self.split = "", False, False, False, False
        self.many = False

    def text(self, value: str, split: bool, expanded: bool = False, unread: bool = False,
             glob: bool = False) -> None:
        pieces = _IFS.split(value) if split else [value]
        for k, piece in enumerate(pieces):
            if k:
                self.close()
            if piece or not split:
                self.cur += piece
                self.have = True
                self.unread = self.unread or (unread and bool(re.search(r"[$`]", piece)))
                # An unquoted expansion is matched against the files there too (#2177 review).
                self.unread = self.unread or (glob and bool(_PATTERN.search(piece)))
                self.expanded = self.expanded or expanded


def expand(word: Word, env: Env, split: bool = True) -> list[list[str]]:
    """Every reading of `word`: the fields it becomes, as bash splits an unquoted expansion. A field
    with a part this reader cannot know is an `Unread` of its text, one that holds a variable's value
    an `Expanded`. With `split` False (an assignment's value), each reading is one string. An
    unquoted glob or brace expansion (`git pu?h`, `git {push,status}`) is unknown in a command: what
    it becomes depends on the files there."""
    readings = [_Field()]
    for kind, value, quoted, spelled in word.parts:
        cut = split and not quoted
        if kind == "lit":
            for reading in readings:
                reading.text(value, False)
                reading.unread = reading.unread or (cut and bool(_PATTERN.search(value)))
            continue
        values = _lookup(value, env, quoted) if kind == "var" else None
        # Where an unquoted expansion splits depends on IFS: one the line sets, or an operation on it
        # this reader does not perform, leaves the word's splitting unknown (#2228).
        if cut and kind != "lit" and ("IFS" in env.variables or values is None and re.match(r"!?IFS\b", value)):
            for reading in readings:
                reading.text(spelled, False, unread=True)
                reading.unread = reading.split = True
            continue
        if values is None or len(readings) * len(values) > _ALTERNATIVES:
            for reading in readings:
                reading.text(spelled, False, unread=True)
                reading.unread = True
                reading.many = reading.many or values is not None  # past the bound: a `Many`
            continue
        grown = []
        for reading in readings:
            for found in values:
                twin = reading.copy()
                if isinstance(found, list):  # "$@": each argument a field of its own
                    for k, arg in enumerate(found):
                        if k:
                            twin.close()
                        twin.text(arg, False, expanded=True, unread=isinstance(arg, Unread))
                        twin.unread = twin.unread or isinstance(arg, Unread)
                elif isinstance(found, Unread) and cut:
                    # A value it could not read splits where its words do: `$(which git)` is one.
                    if found[:1].isspace():
                        twin.close()
                    for k, (_kind, piece, _s, _e) in enumerate(t for t in _lex(found)[0] if t[0] == "word"):
                        if k:
                            twin.close()
                        twin.text(piece.text, False, expanded=True, glob=True)
                        twin.unread = twin.unread or not piece.literal
                    if found[-1:].isspace():
                        twin.close()
                else:
                    twin.text(found, cut, expanded=True, unread=isinstance(found, Unread), glob=cut)
                    twin.unread = twin.unread or (isinstance(found, Unread) and not cut)
                twin.many = twin.many or isinstance(found, Many)
                grown.append(twin)
        readings = grown
    out = []
    for reading in readings:
        reading.close()
        if split:
            out.append(reading.done)
            continue
        kind = next((k for k in (Unread, Expanded) if any(isinstance(f, k) for f in reading.done)), str)
        out.append([kind(" ".join(reading.done))])
    return out


def _distinct(found: list[list[str]]) -> list[list[str]]:
    """The readings of a word, each once, in order: a variable given the same value twice (`local
    dir="$1"` in a body its caller called with its own `$dir`) reads one way, not two (#3047). Two
    readings are the same only word for word and kind for kind, so an `Unread` stays apart from text."""
    if len(found) < 2:
        return found
    kept: dict[tuple, list[str]] = {}
    for reading in found:
        kept.setdefault(tuple((type(w), str(w)) for w in reading), reading)
    return list(kept.values())


def argvs(words: list[Word], env: Env) -> list[list[str]]:
    """The argv a command's words become, one per reading; a word that varies past the bound is a
    `Many` of its text, so no reading is dropped unseen."""
    readings: list[list[str]] = [[]]
    for word in words:
        found = _distinct(expand(word, env))
        if len(readings) * len(found) > _ALTERNATIVES:
            found = [[Many(word.text)]]
        if len(readings) == 1 and len(found) == 1:
            readings[0].extend(found[0])
        else:
            readings = [r + f for r in readings for f in found]
    return readings


_DECLARES = {"export", "local", "readonly", "declare", "typeset"}


def assignments(text: str, outer: dict[str, list[str]] | None = None, refills: bool = False,
                args: Env | None = None) -> dict[str, list[str]]:
    """name -> every value `text` gives it, in order: an assignment (in front of a command too), one
    after `export`, `local`, `declare` and their kind, and a `for … in` list. A value is expanded with
    what the line set before it; one this reader cannot know is an `Unread`. `outer` holds what an
    enclosing line set. Every value is kept (#1943 review: a list cut to one `Unread` past sixteen
    left the path judge nothing to judge); a word expanded from it is bounded where it is expanded,
    and a `+=` over more values than are followed is a `Many`. With `refills` (the command line
    itself, Besluit C of #2228), an `eval` of text it cannot read and a `source` may give every
    variable a value it cannot know, a scalar too. With `args`, a `for` or `select` with no `in`
    walks `args.params`, each argument or one this reader cannot know (#2366); without, it adds none."""
    # Variables that note the names looked up in them copy themselves, so the copy notes them too.
    fresh = getattr(outer, "fresh", None)
    out = fresh() if fresh is not None else {name: list(values) for name, values in (outer or {}).items()}
    for _op, segment in split(text):
        cmd = simple(segment)
        found = [_assignment(w) for w in cmd.words[1:]] if cmd.words and cmd.words[0].bare and (
            cmd.words[0].text in _DECLARES) else []
        for name, value, appends in cmd.prefix + [a for a in found if a]:
            if name == "IFS" and not found and _splits_only_itself(cmd):
                continue  # `IFS= read …`: the IFS of that one command, not of the line (#2228)
            values = [r[0] for r in expand(value, Env(out), split=False)]
            old = out.get(name) or [""]
            if appends and len(old) * len(values) > _ALTERNATIVES:
                values = [Many("$" + name)]
            elif appends:
                values = [(Many if Many in (type(o), type(v)) else Unread if isinstance(o, Unread) or isinstance(
                    v, Unread) else type(v))(o + v) for o in old for v in values]
            out.setdefault(name, []).extend(values)
        # `a[1]=push` changes an element, and `read`, `mapfile` and `printf -v` fill a variable from what
        # they read: what it holds is then no value this reader keeps (#2177).
        filled = _filled(cmd)
        if refills and (cmd.words[:1] and cmd.words[0].bare and cmd.words[0].text in ("source", ".")):
            filled.append("*")
        # The variables the eval or the source reads itself it expands before it runs: not refilled.
        own = {n for w in cmd.words for n in re.findall(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)", w.raw)}
        for name in filled:
            arrays = [n for n, values in out.items() if refills and n not in own or any(
                v[:1] == "(" for v in values if not isinstance(v, Unread))] if name == "*" else [name]
            for each in arrays:
                out.setdefault(each, []).append(Unread("$" + each))
        if cmd.loop:
            name, words = cmd.loop
            env = Env(out)
            if words is None:  # `for a; do`: the arguments, as `for a in "$@"; do` (#2366)
                words = [simple('"$@"').words[0]] if args is not None else []
                env.params = args.params if args is not None else None
            values = [f for w in words for r in expand(w, env) for f in r]
            out.setdefault(name, []).extend(values)
    return out


def _splits_only_itself(cmd: Simple) -> bool:
    """Whether an `IFS=` in front of `cmd` splits only what the command itself reads: `read`,
    `mapfile` and `readarray`. An eval, a `source`, a function or any other command may expand words
    under it (#2228 review: `IFS=, eval '$x …'` split `$x` on the comma)."""
    words = cmd.words
    while len(words) > 1 and words[0].bare and words[0].text in ("builtin", "command"):
        words = words[1:]
    return bool(words) and words[0].bare and words[0].text in ("read", "mapfile", "readarray")


def _filled(cmd: Simple) -> list[str]:
    """The variables a command gives a value this reader cannot follow: an element assigned on its
    own (`a[1]=x`, `declare a[1]=x`), the names `read`, `mapfile`/`readarray` and `printf -v` fill
    (every name-shaped word after `read`, an option's value too, glued or with a subscript: reading
    more is no harm), the variable a `declare -n` reference stands for, and every name an `eval`
    assigns; `*` when its text is not literal: then every array (#2177 review)."""
    words = list(cmd.words)
    while len(words) > 1 and words[0].bare and words[0].text in ("builtin", "command"):
        words = words[1:]
    if not words:
        return []
    head, rest = words[0].text, [w.text for w in words[1:]]
    element = _SUBSCRIPTED.match(words[0].raw)
    if element and element.group(1):
        return [element.group(1)]
    if not words[0].bare:
        return []
    if head == "eval":
        text = " ".join(rest)
        if not all(w.literal for w in words[1:]) or re.search(r"[$`]", text):
            return ["*"]
        # Past fifty-one `eval`s nested in one another the reader stops at a bound, whatever the chain
        # holds: each one lexed the rest of the line again, so `eval` x 1500 cost
        # seconds until the recursion broke (#2504). Fifty-one more `eval` words in front go there too.
        if _EVAL_DEPTH[0] > 50 or rest[:51] == ["eval"] * 51:
            raise PastCap
        _EVAL_DEPTH[0] += 1
        try:
            return list(assignments(text))  # what it reads in, too: `assignments` asks this of each command
        finally:
            _EVAL_DEPTH[0] -= 1
    if head in ("read", "mapfile", "readarray", "printf"):
        named = [re.sub(r"\[.*", "", w) for w in rest]
        if head == "printf":
            named = [named[k + 1] for k in range(len(named) - 1) if rest[k] == "-v"] + [
                w[2:] for w in named if w.startswith("-v")]
        else:
            named += [w[k:] for w in named if w.startswith("-") for k in range(2, len(w))]
        return [w for w in named if _NAME.fullmatch(w)]
    if head not in _DECLARES:
        return []
    out = [m.group(1) for w in rest if (m := _SUBSCRIPTED.match(w)) and m.group(1)]
    if any(w.startswith("-") and not w.startswith("--") and "n" in w for w in rest):
        out += [w.split("=", 1)[1] for w in rest if "=" in w and _NAME.fullmatch(w.split("=", 1)[1])]
    return out


def decoded(text: str) -> str:
    """`text` with its backslash escapes read as `$'…'` reads them: what `echo -e` and `printf` print."""
    return "'".join(_ansi_c(part, 0)[0] for part in text.split("'"))


# What `exported` holds when it cannot tell which names a line exports: every name it assigns.
ANY_NAME = "*"
# Syntax in which a command may not run where it stands, or may run again: there a `set -a` counts for
# the whole line and a `set +a` switches nothing off. A `$(`, `${` or `{a,b}` counts too: fail closed.
_COMPOUND = re.compile(r"(?:^|[\s;&|(){}])(?:if|then|else|elif|fi|while|until|do|done|for|case|esac|select|"
                       r"function|coproc)(?=[\s;&|(){}]|$)|[(){}]")


def _allexport(words: list[Word]) -> bool | None:
    """True when `set <words>` may switch allexport on (`-a`, `-o allexport`, in a cluster too, or
    options it cannot read), False when it switches it off (`+a`, `+o allexport`), None otherwise."""
    state, k = None, 0
    while k < len(words):
        if not words[k].literal:
            return True
        arg = words[k].text
        if arg[:1] not in ("-", "+") or arg in ("-", "--"):
            break
        on = arg[0] == "-"
        state = on if "a" in arg[1:] else state
        if "o" in arg[1:]:
            k += 1
            if k < len(words) and not words[k].literal:
                return True
            state = on if k < len(words) and words[k].text == "allexport" else state
        k += 1
    return state


def _braces(text: str) -> list[str] | None:
    """`text` with its comma lists brace-expanded (`A_{B,C}`), or None for a brace it does not expand."""
    m = re.search(r"\{([^{}]*)\}", text)
    if m is None:
        return None if "}" in text else [text]
    if "," not in m.group(1):
        return None
    out: list[str] = []
    for each in m.group(1).split(","):
        more = _braces(text[:m.start()] + each + text[m.end():])
        if more is None:
            return None
        out += more
    return out


def _operand_names(word: Word) -> set[str]:
    """The names an operand of `export` exports: brace-expanded; `ANY_NAME` for one it cannot read."""
    name = ""
    for kind, value, _quoted, _spelled in word.parts:
        if kind != "lit":
            return {ANY_NAME}
        name += value.split("=", 1)[0]
        if "=" in value:
            break
    names = _braces(name.rstrip("+"))
    return {ANY_NAME} if names is None else set(names)


@functools.lru_cache(maxsize=256)
def exported(text: str, calls: frozenset[str] = frozenset()) -> frozenset[str]:
    """The names `text` exports: after `export`, and after `declare`, `typeset`, `local` or `readonly`
    with `-x` (#2177), each operand brace-expanded; and every name assigned while allexport is on
    (`set -a`, `set -o allexport`, until `set +a`). A variable it only assigns stays in the shell; a
    command never receives it. Where bash's reading may differ, the answer holds `ANY_NAME` (#2177
    extra review): an operand it cannot read (`export $v`), a command word it cannot read, and `eval`,
    `source`, `.` or a function this line defines (`calls`), which may export any name."""
    out: set[str] = set()
    compound = bool(_COMPOUND.search(text))
    segments = split(text)
    on = False
    for k, (op, segment) in enumerate(segments):
        cmd = simple(segment)
        if on:
            out |= {name for name, _value, _appends in cmd.prefix}
        words = list(cmd.words)
        while len(words) > 1 and words[0].bare and words[0].text in ("builtin", "command"):
            words = words[1:]
        if not words:
            continue
        head = words[0].text if words[0].literal else None
        if head is None or head in ("eval", "source", ".") or head in calls:
            return frozenset({ANY_NAME})
        if head == "set":
            state = _allexport(words[1:])
            if state and compound:
                return frozenset({ANY_NAME})
            # A `set +a` counts only where it surely runs, in this shell, after what came before.
            after = segments[k + 1][0] if k + 1 < len(segments) else ""
            if state or (state is False and op in ("", ";", "\n", "&") and after not in ("|", "|&", "&")):
                on = bool(state)
            continue
        if head not in _DECLARES:
            continue
        flags = "".join(w.text[1:] for w in words[1:] if w.text.startswith("-") and not w.text.startswith("--"))
        if (head == "export" and "n" not in flags) or "x" in flags or on:
            for w in words[1:]:
                if not w.text.startswith("-"):
                    out |= _operand_names(w)
    return frozenset(out)


_ARITHMETIC_TEST = re.compile(r"\[\[(.*?)\]\]", re.S)
_ARITHMETIC_OPERATOR = re.compile(r"-(?:eq|ne|lt|le|gt|ge)\b")
_SUBSCRIPT = re.compile(r"\$\{[A-Za-z_][A-Za-z0-9_]*\[([^\]]*)\]")


_MAX_WALKED = 2_000_000  # the characters `arithmetic_bodies` walks for its `((`; past them it is unread


def _holds_a_run(_name: str, values: list[str]) -> bool:
    """Whether a variable holds a value that runs a substitution where arithmetic reads it."""
    return any(not isinstance(v, Unread) and ("$(" in v or "`" in v) for v in values)


def arithmetic_bodies(text: str, variables: dict[str, list[str]]) -> list[str]:
    """The command lines bash runs when arithmetic evaluates a variable `text` gives a value holding
    a `$(…)` or backticks (#2228): `$((x))`, `(( x ))`, `[[ $x -eq 1 ]]`, `let` and a subscript read
    a variable's value as an expression, a name in it as another, and a subscript there runs its
    substitution. A value the reader could not know ran its substitution where it was assigned."""
    scan = getattr(variables, "scan", None)  # variables that note each look: one look at these (#3047)
    holding = {name for name, _values in (scan(_holds_a_run) if scan is not None else variables.items())
               if _holds_a_run(name, _values)}
    if not holding:
        return []  # no name leads to a substitution: the walk below would follow none (#2434)
    # A `((` inside one read already adds no name (#2434): each was walked to its end from where it
    # stood, and a run of tens of thousands of `(` took a minute. One a heredoc waits before is walked
    # anew each time: past `_MAX_WALKED` characters walked so, it is unread, at a bound.
    spans, closes, reach, walked = [], {}, -1, 0
    for m in re.finditer(r"\(\(", text):
        end = closes.get(m.start())
        if end is not None and end <= reach:
            continue
        if end is None:
            end = _close_paren(text, m.start(), closes)
            walked += end - m.start()
            if walked > _MAX_WALKED:
                raise PastCap
        reach = max(reach, end)
        spans.append(text[m.end():end])
    spans += [m.group(1) for m in _ARITHMETIC_TEST.finditer(text) if _ARITHMETIC_OPERATOR.search(m.group(1))]
    spans += [m.group(1) for m in _SUBSCRIPT.finditer(text)]
    if re.search(r"\blet\b", text):
        spans += [" ".join(w.text for w in words[1:]) for words in (simple(seg).words for _op, seg in split(text))
                  if words[:1] and words[0].text == "let"]
    todo, seen, out = [n for span in spans for n in _NAME.findall(span)], set(), []
    # And wherever else such a name stands bare, outside its own assignment: an offset (`${s:x}`), a
    # subscript assigned (`a[x]=1`), `$[x]`, a `declare -i` name given it (#2228 review). Bash may
    # evaluate it there; reading it there too is the simple sure form.
    todo += [name for name in holding
             if re.search(rf"(?<![\w$])(?<!\$\{{)(?<!\$\{{!){re.escape(name)}(?![\w]|\+?=)", text)]
    # Past 64 variables followed, a name left may lead to one of them: unread, at a bound (#2228 final
    # review). Only a variable counts, and the walk ends once it has met every one that holds one.
    while todo and not holding <= seen:
        name = todo.pop()
        if name in seen or name not in variables:
            continue
        if len(seen) >= 64:
            raise PastCap
        seen.add(name)
        for value in variables.get(name, []):
            if not isinstance(value, Unread):
                out += substitutions(value)
                todo += _NAME.findall(value)
    return out


def keyword_mode(text: str) -> bool:
    """Whether `text` may switch on `set -k` (`-o keyword`, in a cluster too, or options it cannot
    read): after it, an assignment among a command's arguments is that command's environment (#2228)."""
    if not re.search(r"\bset\b", text):
        return False
    for _op, segment in split(text):
        words = simple(segment).words
        while len(words) > 1 and words[0].bare and words[0].text in ("builtin", "command"):
            words = words[1:]
        if not (words and words[0].bare and words[0].text == "set"):
            continue
        for k, w in enumerate(words[1:], 1):
            arg = w.text
            if not w.literal:
                return True
            if arg[:1] not in ("-", "+") or arg in ("-", "--"):
                break  # the positional parameters
            if arg[0] == "-" and ("k" in arg[1:] or "o" in arg[1:] and k + 1 < len(words) and words[k + 1].text == "keyword"):
                return True
    return False


def with_keywords(cmd: Simple) -> Simple:
    """`cmd` as bash runs it after `set -k`: its assignment words after the command word are its
    environment, and no arguments."""
    out = Simple()
    out.loop, out.redirections, out.unterminated = cmd.loop, cmd.redirections, cmd.unterminated
    out.parens = cmd.parens
    out.prefix = cmd.prefix + [a for w in cmd.words[1:] if (a := _assignment(w))]
    out.words = cmd.words[:1] + [w for w in cmd.words[1:] if not _assignment(w)]
    return out


def trap_command(args: list[str]) -> str | None:
    """The command line `trap <args>` sets to run when a signal comes, or None when it sets none: a
    listing (`-p`, `-l`), a reset (`trap - EXIT`, a signal alone) or an empty string (#2177)."""
    if args[:1] == ["--"]:
        args = args[1:]
    elif args[:1] and args[0].startswith("-"):
        return None
    return args[0] if len(args) >= 2 and args[0] not in ("", "-") else None


def mapfile_callback(args: list[str]) -> str | None:
    """The command line `mapfile <args>` (or `readarray`) runs for each line it reads, from `-C`, as
    a trap's is read (#2228); None when it is given none."""
    callback, k = None, 0
    while k < len(args) and args[k].startswith("-") and args[k] != "--":
        for at, letter in enumerate(args[k][1:], 2):
            if letter in "dnOsucC":  # a letter that takes a value ends the cluster
                value = args[k][at:] or (args[k + 1] if k + 1 < len(args) else "")
                k += 0 if args[k][at:] else 1
                callback = value if letter == "C" else callback
                break
        k += 1
    return callback


def environment(variables: dict[str, list[str]], cmd: Simple) -> dict[str, str]:
    """The environment a command runs with, as far as this line shows it: each variable's last value,
    the assignments in front of the command over them."""
    env = {name: values[-1] for name, values in variables.items() if values}
    env.update(prefixed(variables, cmd))
    return env


def prefixed(variables: dict[str, list[str]], cmd: Simple) -> dict[str, str]:
    """What the assignments in front of a command give it, over `variables`: `environment` without
    the line's own variables, which are many in a long script and read once per command (#2682)."""
    env: dict[str, str] = {}
    for name, value, _appends in cmd.prefix:
        readings = expand(value, Env(variables), split=False)
        env[name] = readings[0][0] if readings else Unread(value.raw)  # none read: unknown (#2236)
    return env


def functions(text: str) -> tuple[dict[str, list[str]], str]:
    """(name -> every body `text` gives that function, in order; `text` with the definitions taken
    out). A definition runs nothing; its body runs where the function is called, with the call's
    arguments. A name defined twice keeps both (#1943 review): a call before the second runs the first."""
    tokens, _unterminated = _lex(text)
    found: dict[str, list[str]] = {}
    cuts: list[tuple[int, int]] = []
    k, at_start = 0, True
    while k < len(tokens):
        kind, value, start, _end = tokens[k]
        if kind == "op":
            at_start = True
            k += 1
            continue
        defined = _definition(tokens, k) if at_start and kind == "word" else None
        if defined:
            name, opener, close = defined
            found.setdefault(name, []).append(text[tokens[opener][3]:tokens[close][2]])
            cuts.append((start, tokens[close][3]))
            k, at_start = close + 1, False
            continue
        at_start = kind == "paren" or (isinstance(value, Word) and value.bare and value.text in _LEADING)
        k += 1
    for start, end in reversed(cuts):
        text = text[:start] + text[end:]
    return found, text


def _definition(tokens: tuple[tuple[str, object, int, int], ...], k: int) -> tuple[str, int, int] | None:
    """(name, the token opening its body, the token closing it) for a definition at `k`, or None."""
    def word(j: int) -> str | None:
        value = tokens[j][1] if j < len(tokens) and tokens[j][0] == "word" else None
        return value.text if isinstance(value, Word) and value.bare else None

    def paren(j: int, c: str) -> bool:
        return j < len(tokens) and tokens[j][0] == "paren" and tokens[j][1] == c

    if word(k) == "function" and word(k + 1):
        name, j = word(k + 1), k + 2
        if paren(j, "(") and paren(j + 1, ")"):
            j += 2
    elif word(k) and paren(k + 1, "(") and paren(k + 2, ")"):
        name, j = word(k), k + 3
    else:
        return None
    while j < len(tokens) and tokens[j][:2] == ("op", "\n"):
        j += 1
    if not name or not re.fullmatch(r"[^\s$`'\"=]+", name):
        return None
    opener = word(j)
    if opener != "{" and not paren(j, "("):
        return None
    depth = 0
    for close in range(j, len(tokens)):
        if opener == "{":
            depth += (word(close) == "{") - (word(close) == "}")
        else:
            depth += paren(close, "(") - paren(close, ")")
        if depth == 0:
            return name, j, close
    return None


# ── The command a wrapper runs (#1370) ───────────────────────────────────────────────────────────
#
# The command used to be argv[0], so anything that runs a command on its behalf hid it: `sudo -u
# balance sed -i …`, `env LC_ALL=C cp …`, `timeout 60 perl -pi …`, `uv run python -c …`, and a bare
# `LC_ALL=C sed -i …`. Each wrapper is stripped with the options it takes — an option that takes a
# value takes its value with it — and the command behind it is judged as if it had been typed
# alone. `runuser … -c '<command>'` hands its command as a string, which is judged as `bash -c`.
ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=", re.S)
# What `env` and `sudo` take for a variable before the command: any word with a `=` in it, whatever its
# name (#3032: `env A.b=1 bash -c '…'`, `A%%=1`, `BASH_FUNC_f%%=…` read `A.b=1` as the command, and the
# string bash is handed was never judged). Bash itself runs such a word as a command that is not there,
# so reading on past it in front of a command, where no wrapper stands, only judges more.
_LOOSE_ASSIGN = re.compile(r"^[^=/-][^=/]*=|^=", re.S)
WRAPPER_VALUE_FLAGS: dict[str, set[str]] = {
    "sudo": {"-u", "-g", "-C", "-D", "-R", "-h", "-p", "-r", "-t", "-T", "-U", "--user", "--group",
             "--chdir", "--chroot", "--host", "--prompt", "--role", "--type", "--close-from", "--other-user"},
    "doas": {"-u", "-C"},
    "runuser": {"-u", "-g", "-G", "-s", "-w", "--user", "--group", "--supp-group", "--shell",
                "--whitelist-environment"},
    "env": {"-u", "--unset", "-C", "--chdir", "-a", "--argv0"},
    "nice": {"-n", "--adjustment"},
    "ionice": {"-c", "-n", "--class", "--classdata"},
    "timeout": {"-s", "-k", "--signal", "--kill-after"},
    "stdbuf": {"-i", "-o", "-e", "--input", "--output", "--error"},
    # Pinning, scheduling, locking and a virtual display (#1370): `taskset -c 0,1 sed -i …` walked
    # past, and that is how a pinned run is written on the box.
    "taskset": set(),
    "chrt": {"-T", "-P", "-D", "--sched-runtime", "--sched-period", "--sched-deadline"},
    "flock": {"-w", "--wait", "--timeout", "-E", "--conflict-exit-code"},
    "xvfb-run": {"-n", "--server-num", "-e", "--error-file", "-f", "--auth-file", "-p",
                 "--xauth-protocol", "-s", "--server-args", "-w", "--wait"},
    "nohup": set(), "time": {"-o", "--output", "-f", "--format"}, "command": set(), "exec": {"-a"}, "setsid": set(),
    "chronic": set(), "unbuffer": set(), "builtin": set(),
    # `watch` runs its words through `sh -c`, or itself with `-x` (#2177).
    "watch": {"-n", "--interval", "-q", "--equexit"},
    # Namespaces, sandboxes and transient units run the command behind them too (#2560, item 1).
    "unshare": {"-S", "--setuid", "-G", "--setgid", "-R", "--root", "-w", "--wd", "--propagation",
                "--setgroups", "--map-user", "--map-group", "--map-users", "--map-groups",
                "--monotonic", "--boottime", "-l", "--load-interp"},
    "firejail": set(),  # its options take a value only after a `=`
    "systemd-run": {"-u", "--unit", "-p", "--property", "-H", "--host", "-M", "--machine",
                    "--description", "--slice", "-E", "--setenv", "--uid", "--gid", "--nice",
                    "--working-directory", "--service-type", "-C", "--capsule", "--on-active",
                    "--on-boot", "--on-startup", "--on-unit-active", "--on-unit-inactive",
                    "--on-calendar", "--timer-property", "--path-property", "--socket-property",
                    "--expand-environment", "--json", "--background", "--job-mode"},
    "bwrap": {"--args", "--argv0", "--userns", "--userns2", "--pidns", "--uid", "--gid",
              "--hostname", "--chdir", "--unsetenv", "--lock-file", "--sync-fd", "--remount-ro",
              "--exec-label", "--file-label", "--proc", "--dev", "--tmpfs", "--mqueue", "--dir",
              "--seccomp", "--add-seccomp-fd", "--block-fd", "--userns-block-fd", "--info-fd",
              "--json-status-fd", "--cap-add", "--cap-drop", "--perms", "--size", "--overlay-src",
              "--tmp-overlay", "--ro-overlay", "--setenv", "--bind", "--bind-try", "--dev-bind",
              "--dev-bind-try", "--ro-bind", "--ro-bind-try", "--bind-fd", "--ro-bind-fd", "--file",
              "--bind-data", "--ro-bind-data", "--symlink", "--chmod", "--overlay"},
    # More programs that run the command behind them (#3053, the #2560 follow-up): with any of them
    # `git reset --hard` on a dirty tree passed, and `run0 cp … <STOP path>` was no write.
    "run0": {"-u", "--user", "-g", "--group", "--nice", "-D", "--chdir", "--setenv", "--unit",
             "--property", "--description", "--slice", "--machine", "-M", "--background"},
    "prlimit": {"-p", "--pid", "-o", "--output"},
    "setpriv": {"--ruid", "--euid", "--reuid", "--rgid", "--egid", "--regid", "--groups",
                "--inh-caps", "--ambient-caps", "--bounding-set", "--securebits", "--pdeathsig",
                "--selinux-label", "--apparmor-profile", "--landlock-access", "--landlock-rule",
                "--seccomp-filter", "--ptracer"},
    "nsenter": {"-t", "--target", "-S", "--setuid", "-G", "--setgid", "-N", "--net-socket", "--env"},
    "fakeroot": {"-l", "--lib", "--faked", "-s", "-i", "-b"},
    "chroot": {"--userspec", "--groups"},
}
# Wrappers that hand their command as a string behind `-c` wherever it stands among their words
# (`su root -c '…'`, `script -qc '…' log`, `su --comm='…'`): it is judged as `bash -c`. Read as getopt
# reads them (`_string_command`): a cluster's `c` takes the rest of it or the next word, a long option
# counts by any prefix only one option has, an optional argument is taken only through `=`. Each
# entry: the long options that take the command; those that take a value (the next word or `=`);
# those that take one only through `=`; the flag ones; the short letters that take a value; those
# that take one only glued; the flag letters; the options whose value is a file written; the short
# letters of those; and how many operands may stand (su's user, script's file; su's `-` aside).
_STRING_COMMAND: dict[str, tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...], tuple[str, ...],
                                 str, str, str, tuple[str, ...], str, int]] = {
    "su": (("--command", "--session-command"),
           ("--group", "--supp-group", "--whitelist-environment", "--shell"),
           (),
           ("--login", "--preserve-environment", "--fast", "--pty", "--help", "--version"),
           "gGw", "", "flmpPhV", (), "", 1),
    "script": (("--command",),
               ("--echo", "--log-in", "--log-out", "--log-io", "--log-timing", "--logging-format",
                "--output-limit"),
               ("--timing",),
               ("--append", "--flush", "--force", "--quiet", "--return", "--help", "--version"),
               "EIOBTmo", "t", "aefqhV", ("--log-in", "--log-out", "--log-io", "--log-timing", "--timing"),
               "IOBTt", 1),
}
# The values past the first some bwrap options take: `--bind SRC DEST`, `--overlay RW WORK DEST`.
_MORE_VALUES = {**dict.fromkeys(
    ("--setenv", "--bind", "--bind-try", "--dev-bind", "--dev-bind-try", "--ro-bind",
     "--ro-bind-try", "--bind-fd", "--ro-bind-fd", "--file", "--bind-data", "--ro-bind-data",
     "--symlink", "--chmod"), 1), "--overlay": 2}
# The option that starts a wrapper's command in another directory, short and long (#2560).
_CHDIR = {"env": ("-C", "--chdir"), "sudo": ("-D", "--chdir"), "unshare": ("-w", "--wd"),
          "bwrap": ("", "--chdir"), "systemd-run": ("", "--working-directory"), "run0": ("-D", "--chdir")}
# systemd-run's properties that move no file and no variable (limits, priorities, timeouts); any
# other (`BindPaths=`, `RootDirectory=`, `WorkingDirectory=`, `Environment=`, …) remaps the tree.
_INERT_PROPERTY = re.compile(
    r"(CPU|Memory|IO|Tasks|Startup)\w*=|(Nice|OOMScoreAdjust|RuntimeMaxSec|Timeout\w*Sec|Kill\w*|Description)=")
# Wrappers with one operand between their options and the command: timeout's duration, taskset's
# mask, chrt's priority, flock's lock file.
_LEADING_OPERAND = {"timeout", "taskset", "chrt", "flock", "chroot"}
# A compound command's own words, which stand in front of the command they govern.
KEYWORDS = {"do", "then", "else", "elif", "if", "while", "until", "{", "!", "(", "time"}
# `uv run` and `npx` run the command after their own options; these are the options with a value.
_RUNNER_VALUE_FLAGS: dict[str, set[str]] = {
    "uv": {"--with", "--with-requirements", "--project", "--directory", "--python", "-p",
           "--env-file", "--extra", "--group", "--package", "--index", "--index-url"},
    "npx": {"-p", "--package", "-c", "--call"},
    "pnpx": {"-p", "--package"},
    "bunx": {"-p", "--package"},
}


def unwrap(argv: list[str]) -> list[str]:
    """The command a wrapper runs, with the wrapper and its options taken off (repeatedly)."""
    return unwrapped(argv)[0]


def unwrapped(argv: list[str]) -> tuple[list[str], dict[str, str], list[str]]:
    """(the command a wrapper runs, the variables the wrappers and the assignments in front give it,
    the directories `env -C` and `sudo -D` start it in, in order). The string `env -S` is given is
    split into the words it runs (#2177)."""
    argv, env, dirs = list(argv), {}, []
    # Wrappers nest (`sudo env X=1 timeout 5 …`). Each round takes a word off at least, so as many
    # rounds as words reach the command however deep it is nested: no limit a guard stops reading at.
    rounds = len(argv) + 1
    takes = False  # right behind `env` or `sudo`, which take any word with a `=` for a variable (#3032 review)
    while rounds > 0:
        rounds -= 1
        if not argv:
            break
        head = argv[0]
        assigns = ASSIGN_RE.match(head) or not isinstance(head, Unread) and (
            _LOOSE_ASSIGN.match(head) or (takes and "=" in head))
        takes = takes and bool(assigns)
        if assigns:
            env[head.split("=", 1)[0]] = _after(head, "=")
        # `coproc [NAME]` runs the command after it (a name stands only before a group) (#2177).
        if head == "coproc":
            argv = argv[2:] if argv[2:3] in (["{"], ["("]) else argv[1:]
            continue
        # `time` is read as GNU time wherever it stands, its `-o FILE` and `-f FMT` with their value:
        # behind a wrapper it is that program, and as bash's keyword `-p` is all it takes (#2177 review).
        if (head in KEYWORDS and head != "time") or assigns:
            argv = argv[1:]
            continue
        name = os.path.basename(head)
        if name in _STRING_COMMAND:
            given = _string_command(argv, _STRING_COMMAND[name])
            if given is None:
                break  # no command among its words: an interactive shell
            return ["bash", "-c", given], env, dirs
        # `capsh … -- <args>` runs bash with the args behind `--` (`capsh -- -c '…'`).
        if name == "capsh":
            if "--" not in argv[1:]:
                break
            argv = ["bash", *argv[argv.index("--", 1) + 1:]]
            continue
        if name in WRAPPER_VALUE_FLAGS:
            takes_value = WRAPPER_VALUE_FLAGS[name]
            # A new root or a remapped tree (`unshare -R`, `sudo -R`, a systemd-run property outside the
            # few that move no file, another machine or capsule, any bwrap or firejail, whose options
            # and profiles bind and hide at will) is no tree it reads: a `Remapped` after the start
            # directory, which no absolute directory behind it clears (#2560 review).
            # A new root (`chroot`) or another process's namespaces (`nsenter`) are no tree it reads either.
            i, start, expands = 1, None, name == "systemd-run"
            remapped = name in {"bwrap", "firejail", "chroot", "nsenter"}
            while i < len(argv):
                a = argv[i]
                if a == "--":
                    i += 1
                    break
                if name in {"runuser", "flock"} and a in {"-c", "--command"} and i + 1 < len(argv):
                    return ["bash", "-c", argv[i + 1]], env, dirs
                if name == "env" and (ASSIGN_RE.match(a) or ("=" in a and a[:1] != "-" and not isinstance(a, Unread))):
                    env[a.split("=", 1)[0]] = _after(a, "=")
                    i += 1
                    continue
                split = _split_string(argv, i) if name == "env" else None
                if split is not None:
                    words, used = split
                    argv, rounds = argv[:i] + words + argv[i + used:], rounds + len(words)
                    continue
                if not a.startswith("-") or a == "-":
                    break
                chdir, long_chdir = _CHDIR.get(name, ("", ""))
                whole = a.split("=", 1)[0]
                # A short cluster's letters up to the first that takes a value, which takes the rest
                # of the cluster or the next word (`-nD <dir>`, `-nD<dir>`), as getopt reads it.
                first = None if a.startswith("--") else next(
                    (k for k, letter in enumerate(a[1:], 1) if "-" + letter in takes_value), None)
                # A slice of an `Unread` is a plain `str`; the glued value keeps the word's type.
                letter, glued = (a[first], _kept(a, a[first + 1:])) if first else ("", "")
                value = glued or (argv[i + 1] if i + 1 < len(argv) else "")
                # Only the last start directory counts, from where the wrapper stands (`-w a -w .`).
                if chdir and letter == chdir[1]:
                    start = value
                elif long_chdir and len(whole) > 2 and long_chdir.startswith(whole):
                    start = _after(a, "=") if "=" in a else argv[i + 1] if i + 1 < len(argv) else ""
                # A new root, and a transient unit's own directory (`/` or home), are no tree it reads.
                if name == "run0" and (letter == "M" or (
                        a in takes_value or _long_value(a, takes_value) or _value_ends(a, takes_value)
                        or a.startswith("--") and "=" in a) and not (
                        letter in {"u", "g", "D"} or len(whole) > 2 and any(
                            o.startswith(whole) for o in ("--user", "--group", "--nice", "--description",
                                                          "--chdir")))):
                    remapped = True  # a property, another machine, a slice, a variable: none is read
                if name in {"unshare", "sudo"} and (letter == "R" or len(whole) > 2 and (
                        "--root".startswith(whole) if name == "unshare" else "--chroot".startswith(whole))):
                    remapped = True
                if name == "systemd-run":
                    given = _after(a, "=") if "=" in a and a.startswith("--") else value
                    if letter == "p" or len(whole) > 3 and "--property".startswith(whole):
                        remapped = remapped or isinstance(given, Unread) or not _INERT_PROPERTY.match(given)
                    if letter in {"M", "H", "C"} or len(whole) > 2 and any(
                            o.startswith(whole) for o in ("--machine", "--host", "--capsule")):
                        remapped = True  # another machine, host or capsule: none of its trees is here
                    if letter == "E" or len(whole) > 3 and "--setenv".startswith(whole):
                        key = given.split("=", 1)[0] if "=" in given else ""
                        if "=" in given and not isinstance(key, Unread) and not (
                                isinstance(given, Unread) and not _NAME.fullmatch(key)):
                            env[key] = _after(given, "=")  # `-E GIT_DIR=…` reaches git
                        elif isinstance(given, Unread):
                            remapped = True  # a name it cannot read may be GIT_DIR, or an alias's count
                    # It expands `$NAME` in the command's words unless told not to (`--expand-environment=no`).
                    if len(whole) > 4 and "--expand-environment".startswith(whole):
                        expands = given.lower() not in {"no", "false", "0", "off", "n", "f"}
                # firejail takes no prefix; a bare `--private-cwd` starts in the jail's home.
                if name == "firejail" and whole == "--private-cwd":
                    start = (_after(a, "=") if "=" in a else "") or Unread(a)
                # systemd-run's `-d` starts the unit where it stands, over an earlier `--working-directory`.
                if name == "systemd-run" and (len(whole) > 2 and "--same-dir".startswith(whole)
                                              or not a.startswith("--") and "d" in a[1:first]):
                    start = "."
                i += 2 + (_MORE_VALUES.get(a, 0) if name == "bwrap" else 0) if (
                    a in takes_value or _long_value(a, takes_value) or _value_ends(a, takes_value)) else 1
            if name == "systemd-run":
                start = start or Unread(name)  # a unit's own `/` or home, or an empty `--working-directory=`
                if expands:  # `git '$A'` with `-E 'A=reset --hard'` runs what the unit's environment says
                    argv = argv[:i] + [Unread(w) if "$" in w and not isinstance(w, Unread) else w for w in argv[i:]]
            if start is not None:
                dirs.append(start)
            if remapped:
                dirs.append(Remapped(name))
            if name in _LEADING_OPERAND and i < len(argv):
                i += 1  # the duration, the mask, the priority, the lock file
                # `flock <file> -c '<command>'` hands its command as a string, after the file.
                flock_c = name == "flock" and argv[i:i + 1] in (["-c"], ["--command"])
                if flock_c and i + 1 < len(argv):
                    return ["bash", "-c", argv[i + 1]], env, dirs
            if name == "watch" and not any(a in ("-x", "--exec") for a in argv[1:i]) and i < len(argv):
                return ["sh", "-c", " ".join(argv[i:])], env, dirs
            argv, takes = argv[i:], name in ("env", "sudo")
            continue
        if name in _RUNNER_VALUE_FLAGS:
            i = 1
            if name == "uv":
                if len(argv) < 2 or argv[1] != "run":
                    break
                i = 2
            takes_value = _RUNNER_VALUE_FLAGS[name]
            while i < len(argv) and argv[i].startswith("-"):
                if argv[i] == "--":
                    i += 1
                    break
                i += 2 if argv[i] in takes_value or _long_value(argv[i], takes_value) else 1
            argv = argv[i:]
            continue
        break
    return argv, env, dirs


#: The command string handed on where a word of `su` or `script` cannot be placed: spelled as a
#: substitution, so every reader judges it as a line it cannot read and refuses what may follow.
UNPLACED = Unread("$(a word su or script hands on that this reader cannot place)")


def _string_command(argv: list[str], spec: tuple) -> str | None:
    """The command line `su` or `script` runs (see `_STRING_COMMAND`): the string behind `-c`, and for
    script the files it writes (its typescript, `typescript` unless named, and its logs) as `: > FILE`
    lines. `UNPLACED` where a word cannot be placed: an unknown or ambiguous option, an expansion, a
    value that starts with `-`, `su -s` (a shell it does not know), words handed on to su's shell (an
    operand past the user, or behind `--`). None only for su with no command and nothing past it."""
    (commands, valued, optional, flags, short_valued, short_optional, short_flags, writes, short_writes,
     operands) = spec
    name = os.path.basename(argv[0])
    command: str | None = None
    written: list[str] = []
    placed, file_given = 0, False
    i = 1
    while i < len(argv):
        a = argv[i]
        nxt = argv[i + 1] if i + 1 < len(argv) else None
        if isinstance(a, Unread):
            return UNPLACED
        if a == "--":
            if argv[i + 1:]:
                return UNPLACED  # handed to the shell as its arguments (`su root -- -c '…'`)
            break
        if a.startswith("--"):
            whole = a[2:].split("=", 1)[0]
            known = (*commands, *valued, *optional, *flags)
            hits = [o for o in known if whole and o[2:].startswith(whole)]
            hits = [o for o in hits if o[2:] == whole] or hits
            # `su --shell`: a shell it does not know runs the command.
            if len(hits) != 1 or (hits[0] in flags and "=" in a) or hits[0] == "--shell":
                return UNPLACED
            option = hits[0]
            if option in commands or option in valued:
                if "=" in a:
                    value: str = _after(a, "=")
                elif nxt is None or nxt.startswith("-") or isinstance(nxt, Unread):
                    return UNPLACED
                else:
                    value, i = nxt, i + 1
                if option in commands:
                    command = value
            else:
                value = _after(a, "=") if "=" in a else ""
            if option in writes and value:
                written.append(value)
            i += 1
            continue
        if a.startswith("-") and a != "-":
            for k, letter in enumerate(a[1:], 1):
                rest = a[k + 1:]
                if letter == "s" and name == "su":
                    return UNPLACED  # a shell it does not know runs the command
                if letter == "c" or letter in short_valued:
                    if rest:
                        value = _kept(a, rest)
                    elif nxt is None or nxt.startswith("-") or isinstance(nxt, Unread):
                        return UNPLACED
                    else:
                        value, i = nxt, i + 1
                    if letter == "c":
                        command = value
                    elif letter in short_writes:
                        written.append(value)
                    break
                if letter in short_optional:
                    if rest and letter in short_writes:
                        written.append(_kept(a, rest))
                    break
                if letter not in short_flags:
                    return UNPLACED
            i += 1
            continue
        if a == "-" and name == "su":
            i += 1  # a login shell
            continue
        placed += 1  # an operand: su's user, script's file
        if placed > operands:
            return UNPLACED  # handed on to su's shell, or a word script does not take
        if name == "script":
            written.append(a)
            file_given = True
        i += 1
    if name == "script":
        if not file_given:
            written.append("typescript")
        # The writes first, the command last: a command that ends in an open heredoc, quote or
        # backslash would swallow a line after it (#3075 review). Such a command fails closed too.
        lines = [": > " + shlex.quote(w) for w in written]
        if command is not None:
            if isinstance(command, Unread) or "<<" in command or command.rstrip().endswith("\\"):
                return UNPLACED
            try:
                shlex.split(command)
            except ValueError:  # an unclosed quote
                return UNPLACED
            lines.append(command)
        return "\n".join(lines)
    return command


def _long_value(option: str, takes_value: set[str]) -> bool:
    """Whether a long option without its `=` takes the next word: getopt_long and npm take one by
    any prefix (`--uni` for `--unit`, #2560), and a prefix two options share runs nothing."""
    return option.startswith("--") and "=" not in option and len(option) > 2 and any(
        flag.startswith(option) for flag in takes_value)


def _value_ends(option: str, takes_value: set[str]) -> bool:
    """Whether a short cluster ends in a letter that takes the next word as its value (`-iu x`,
    `-tn 1`): the first such letter takes the rest of the cluster, or the next word when none is left."""
    if option.startswith("--") or len(option) < 3:
        return False
    first = next((k for k, letter in enumerate(option[1:], 1) if "-" + letter in takes_value), None)
    return first == len(option) - 1


def _split_string(argv: list[str], i: int) -> tuple[list[str], int] | None:
    """(the words of the string `env -S` takes at `argv[i]`, how many words of argv it took), or None
    when `argv[i]` is no `-S`: whole, glued (`-S'…'`), behind env's own flags (`-vS`), or as
    `--split-string` by any prefix env takes it by."""
    a = argv[i]
    if a.startswith("--"):
        name, eq, value = a.partition("=")
        if len(name) < 3 or not "--split-string".startswith(name):
            return None
    else:
        found = re.fullmatch(r"-[i0v]*S(.*)", a, re.S)
        if not found:
            return None
        value, eq = found.group(1), "=" if found.group(1) else ""
    used = 1 if eq else 2
    if not eq:
        value = argv[i + 1] if i + 1 < len(argv) else ""
    if isinstance(a, Unread) or isinstance(value, Unread):
        # A string the line builds from what this reader cannot know: its words, each one with an
        # expansion in it unknown.
        return [Unread(w) if re.search(r"[$`]", w) else w for w in value.split()], used
    # A string env refuses runs nothing; the words after it are then read as the command, which errs
    # on the side of reading more.
    return _env_split(value) or [], used


# What env -S makes of an escape (GNU env; `\_` and `\c` are read in `_env_split`).
_ENV_ESCAPES = {"f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v", "#": "#", "$": "$", "\\": "\\",
                '"': '"', "'": "'"}


def _env_split(text: str) -> list[str] | None:
    """The words GNU env -S makes of `text`, or None when env refuses it: words split at whitespace and
    at `\\_` outside quotes, `'…'` literal but for `\\\\` and `\\'`, `"…"` and bare text with env's escapes,
    `\\c` the end, a `#` at a word's start a comment; a `${NAME}` makes its word one this reader cannot
    know (#2177 review: shlex read `git\\_push` as one word, and env runs `git push`)."""
    words: list[str] = []
    cur, started, unread, quote, i = "", False, False, None, 0
    while i < len(text):
        c, nxt = text[i], text[i + 1:i + 2]
        if quote == "'":
            quote = None if c == "'" else quote
            cur += "" if c == "'" else nxt if c == "\\" and nxt in ("\\", "'") else c
            i += 2 if c == "\\" and nxt in ("\\", "'") else 1
            continue
        if c == "\\":
            if nxt == "c" and quote is None:
                break
            if nxt == "_" and quote is None:
                words += [Unread(cur) if unread else cur] if started else []
                cur, started, unread = "", False, False
            elif nxt == "_" or nxt in _ENV_ESCAPES:
                cur, started = cur + (" " if nxt == "_" else _ENV_ESCAPES[nxt]), True
            else:
                return None
            i += 2
            continue
        if c == "$":
            braced = re.match(r"\$\{[A-Za-z_][A-Za-z0-9_]*\}", text[i:])
            if not braced:
                return None
            cur, started, unread, i = cur + braced.group(0), True, True, i + braced.end()
            continue
        if quote == '"' or c not in " \t\n\r\f\v#'\"" or (c == "#" and started):
            quote = None if quote == '"' and c == '"' else quote
            cur, started = cur + ("" if quote is None and c == '"' else c), True
            i += 1
            continue
        if c == "#":
            break
        if c in "'\"":
            quote, started = c, True
        else:
            words += [Unread(cur) if unread else cur] if started else []
            cur, started, unread = "", False, False
        i += 1
    if quote:
        return None
    return words + ([Unread(cur) if unread else cur] if started else [])


def _kept(word: str, part: str) -> str:
    """`part` of `word`, an `Unread` when the word is one."""
    return Unread(part) if isinstance(word, Unread) else part


def _after(word: str, mark: str) -> str:
    """What follows the first `mark` in `word`, an `Unread` when the word is one."""
    rest = word.split(mark, 1)[1]
    return Unread(rest) if isinstance(word, Unread) else rest


# ── The subcommand git runs ──────────────────────────────────────────────────────────────────────

# git's own options before the subcommand that take a value, as a word of their own or after `=`.
GIT_VALUE_OPTIONS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix",
                     "--config-env", "--attr-source", "--list-cmds"}
# Options that print something and end git before any subcommand runs.
_GIT_QUERIES = {"--exec-path", "--html-path", "--man-path", "--info-path"}


class GitCall:
    """What a git command line runs: `sub` (an `Unread` when this reader cannot know it, None when git
    runs none), its `args`, the `-C` directories, `--git-dir`/`--work-tree` (or `GIT_DIR` and
    `GIT_WORK_TREE` from its environment), the `-c`/`--config-env` settings, and `assumed` when the
    command word could not be read and was taken for git."""

    __slots__ = ("args", "assumed", "cdirs", "config", "git_dir", "sub", "work_tree")

    def __init__(self) -> None:
        self.sub: str | None = None
        self.args: list[str] = []
        self.cdirs: list[str] = []
        self.git_dir: str | None = None
        self.work_tree: str | None = None
        self.config: list[tuple[str, str]] = []
        self.assumed = False


def git_call(argv: list[str], env: dict[str, str] | None = None, unknown_is_git: bool = False) -> GitCall | None:
    """The git command `argv` runs — `argv[0]` the command word — or None when it is not git.

    Git by its exec path (`/usr/lib/git-core/git-push`, `"$(git --exec-path)/git-push"`) runs the
    subcommand its name ends in. A command word this reader cannot know is taken for git only when
    `unknown_is_git`. `env` is the command's environment, for `GIT_DIR`, `GIT_WORK_TREE` and the
    variable a `--config-env` names.
    """
    if not argv:
        return None
    env = env or {}
    head = argv[0]
    tail = head.rsplit("/", 1)[-1]
    call = GitCall()
    readable = not isinstance(head, Unread) or not re.search(r"[$`()]", tail)
    if readable and tail.startswith("git-") and len(tail) > 4:
        # `git-pu?h` is whichever file the glob meets in git's directory: a subcommand it cannot read.
        call.sub = Unread(tail[4:]) if isinstance(head, Unread) and _PATTERN.search(tail) else tail[4:]
        call.args = list(argv[1:])
    elif readable and tail == "git":
        pass
    elif isinstance(head, Unread) and unknown_is_git:
        call.assumed = True
    else:
        return None
    k = 1
    while call.sub is None and k < len(argv):
        a = argv[k]
        option, eq, value = a.partition("=") if a.startswith("--") else (a, "", "")
        value = Unread(value) if isinstance(a, Unread) else value  # `--git-dir=$X/.git`
        if not a.startswith("-"):
            call.sub, call.args = a, list(argv[k + 1:])
            break
        if option in _GIT_QUERIES and not eq:
            return call  # `git --exec-path` prints a directory and ends
        if a in ("--help", "-h", "--version", "-v"):
            call.sub, call.args = ("help" if "h" in a else "version"), list(argv[k + 1:])
            break
        if option in GIT_VALUE_OPTIONS and option.startswith("--") or a in ("-C", "-c"):
            if not eq:
                value = argv[k + 1] if k + 1 < len(argv) else ""
                k += 1
            if option == "-C":
                call.cdirs.append(value)
            elif option in ("-c", "--config-env"):
                key, _eq, setting = value.partition("=")
                # A key it cannot read may name any alias, so the subcommand is one it cannot read.
                key = Unread(key) if isinstance(value, Unread) and re.search(r"[$`*?\[{]", key) else key
                if option == "--config-env":
                    setting = env.get(setting, Unread("$" + setting))
                call.config.append((key, Unread(setting) if isinstance(value, Unread) else setting))
            elif option == "--git-dir":
                call.git_dir = value
            elif option == "--work-tree":
                call.work_tree = value
        k += 1
    call.git_dir = call.git_dir if call.git_dir is not None else env.get("GIT_DIR")
    call.work_tree = call.work_tree if call.work_tree is not None else env.get("GIT_WORK_TREE")
    return call
