#!/usr/bin/env python3
"""The share of comment lines in `backend/app` and `frontend/src` may only fall (#1560).

WHY THIS EXISTS. The round of #1560 deleted comments that said what the code already says, told a
fix's history or carried a dated measurement. Nothing kept them from coming back, and a share has
no single line to review: it grows a paragraph at a time. So the share is a ceiling that only comes
down, the way the coverage floors only go up (ADR-0008).

WHAT COUNTS. Of the non-empty lines, those that hold a comment and no code:
  * Python (`backend/app`): a `#` line, and every line of a module, class or function docstring;
  * TypeScript (`frontend/src`, test files and `src/test/` left out): a `//` line, a line inside a
    `/* … */` block, and a JSX comment `{/* … */}`.
A line with code and a comment behind it is code. Strings, template literals and regular
expressions are read as such, so a `//` or a `/*` inside one is not a comment.

THE CEILING lives in `comment_share_ceiling.json`, per directory, in percent with one decimal, with
the history of every step. The run is red when a share is above its ceiling, and red when it sits
more than `MAX_GAP` points below it: a ceiling far above the meter stops catching the growth it
exists for. Lowering it is one edit: set `ceiling` to the value the run prints and append the same
value to `history` with its date and why. A history that goes up, or a ceiling that is not its last
value, is refused.

Stdlib only: python3 scripts/check_comment_share.py
"""

from __future__ import annotations

import ast
import io
import json
import math
import re
import sys
import tokenize
import warnings
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CEILING = Path(__file__).resolve().parent / "comment_share_ceiling.json"

#: How far under its ceiling a share may sit, in percentage points.
MAX_GAP = 0.5

_CODE_TOKENS_SKIPPED = {
    tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT,
    tokenize.ENCODING, tokenize.ENDMARKER,
}


def python_lines(source: str) -> tuple[int, int]:
    """(non-empty lines, comment lines) of one Python module."""
    lines = source.splitlines()
    code: set[int] = set()
    comment: set[int] = set()
    for tok in tokenize.generate_tokens(io.StringIO(source).readline):
        if tok.type == tokenize.COMMENT:
            comment.add(tok.start[0])
        elif tok.type not in _CODE_TOKENS_SKIPPED:
            code.update(range(tok.start[0], tok.end[0] + 1))
    with warnings.catch_warnings():
        # A `\d` in a plain string is the linter's business, not this count's.
        warnings.simplefilter("ignore", SyntaxWarning)
        tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            first = node.body[0] if node.body else None
            if (
                isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)
            ):
                span = set(range(first.lineno, (first.end_lineno or first.lineno) + 1))
                code -= span
                comment |= span
    non_empty = {n for n, line in enumerate(lines, 1) if line.strip()}
    return len(non_empty), len((comment - code) & non_empty)


# Before a `/`, these end an expression, so the slash divides; after anything else it opens a regex.
# A `!` behind a name or a bracket is TypeScript's non-null assertion, and still ends one.
_ENDS_EXPRESSION = re.compile(r"(?:[\w$)\]}]|[\w$)\]]!)$")
_KEYWORD_BEFORE_REGEX = re.compile(
    r"(?:^|[^\w$])(?:return|typeof|case|in|of|delete|void|throw|new|else|do|yield|await)$"
)


def typescript_lines(source: str) -> tuple[int, int]:
    """(non-empty lines, comment lines) of one TypeScript or TSX module."""
    code: set[int] = set()
    comment: set[int] = set()
    line = 1
    i = 0
    n = len(source)
    # Template literals nest through `${ … }`: each open template waits for its own closing brace.
    braces: list[int] = []
    depth = 0
    last = ""  # the code read so far on this statement, for telling a regex from a division

    def mark(target: set[int], start: int, end: int) -> None:
        target.update(range(start, end + 1))

    while i < n:
        c = source[i]
        if c == "\n":
            line += 1
            i += 1
            continue
        if c in " \t\r":
            i += 1
            continue
        nxt = source[i + 1] if i + 1 < n else ""
        if c == "/" and nxt == "/":
            end = source.find("\n", i)
            i = n if end == -1 else end
            comment.add(line)
            continue
        if c == "/" and nxt == "*":
            end = source.find("*/", i + 2)
            stop = n if end == -1 else end + 2
            start_line = line
            line += source.count("\n", i, stop)
            mark(comment, start_line, line)
            i = stop
            continue
        if c in "'\"":
            j = i + 1
            while j < n and source[j] != c and source[j] != "\n":
                j += 2 if source[j] == "\\" else 1
            start_line = line
            line += source.count("\n", i, min(j, n))
            mark(code, start_line, line)
            i = j + 1 if j < n and source[j] == c else j
            last = "a"
            continue
        if c == "{":
            # `{/* … */}` in JSX: the braces only carry the comment, so its lines are comment lines.
            k = i + 1
            while k < n and source[k] in " \t\r\n":
                k += 1
            end = source.find("*/", k + 2) if source.startswith("/*", k) else -1
            close = end + 2
            while end != -1 and close < n and source[close] in " \t\r\n":
                close += 1
            if end != -1 and close < n and source[close] == "}":
                start_line = line
                line += source.count("\n", i, close)
                mark(comment, start_line, line)
                i = close + 1
                continue
        if c == "`" or (c == "}" and braces and braces[-1] == depth):
            if c == "}":
                braces.pop()
                depth -= 1
            start_line = line
            j = i + 1
            while j < n and source[j] != "`":
                if source[j] == "\\":
                    j += 2
                    continue
                if source[j] == "$" and j + 1 < n and source[j + 1] == "{":
                    break
                j += 1
            line += source.count("\n", i, min(j, n))
            mark(code, start_line, line)
            if j < n and source[j] == "$":
                depth += 1
                braces.append(depth)
                i = j + 2
            else:
                i = j + 1
            last = "a"
            continue
        if c == "/" and (not _ENDS_EXPRESSION.search(last) or _KEYWORD_BEFORE_REGEX.search(last)):
            j = i + 1
            in_class = False
            while j < n and source[j] != "\n":
                if source[j] == "\\" and source[j + 1 : j + 2] != "\n":
                    j += 2
                    continue
                if source[j] == "[":
                    in_class = True
                elif source[j] == "]":
                    in_class = False
                elif source[j] == "/" and not in_class:
                    break
                j += 1
            code.add(line)
            i = j + 1 if j < n and source[j] == "/" else j
            last = "a"
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
        code.add(line)
        last = (last + c)[-12:]
        i += 1

    non_empty = {k for k, text in enumerate(source.splitlines(), 1) if text.strip()}
    return len(non_empty), len((comment - code) & non_empty)


def _is_test(path: Path, root: Path) -> bool:
    rel = path.relative_to(root).as_posix()
    return rel.startswith("test/") or ".test." in path.name


def measure(directory: str) -> tuple[int, int]:
    """(non-empty lines, comment lines) over one of the two measured directories."""
    root = REPO / directory
    total = comments = 0
    if directory == "backend/app":
        files = sorted(root.rglob("*.py"))
        reader = python_lines
    else:
        files = sorted(p for p in root.rglob("*") if p.suffix in {".ts", ".tsx"} and not _is_test(p, root))
        reader = typescript_lines
    for path in files:
        lines, commented = reader(path.read_text(encoding="utf-8"))
        total += lines
        comments += commented
    return total, comments


def share(total: int, comments: int) -> float:
    return 100.0 * comments / total if total else 0.0


def ceiling_for(measured: float) -> float:
    """The value a ceiling is set to: the share rounded up to one decimal."""
    return math.ceil(round(measured * 10, 6)) / 10


def judge(directory: str, measured: float, entry: dict) -> list[str]:
    """What is wrong with one directory's share against its entry; empty when nothing is."""
    problems: list[str] = []
    ceiling = entry.get("ceiling")
    steps = [step.get("ceiling") for step in entry.get("history", [])]
    if not steps or not all(isinstance(step, (int, float)) for step in steps + [ceiling]):
        return [f"{directory}: the ceiling and every step of its history must be a number ({ceiling}, {steps})"]
    if steps[-1] != ceiling:
        problems.append(f"{directory}: the ceiling {ceiling} is not the last value of its history {steps}")
    if any(later > earlier for earlier, later in zip(steps, steps[1:], strict=False)):
        problems.append(f"{directory}: the history goes up ({steps}); a ceiling only comes down")
    if measured > ceiling:
        problems.append(
            f"{directory}: {measured:.2f} % of the lines are comments, above the ceiling of {ceiling} %. "
            "Delete a comment that says what the code says, a fix's history or a dated measurement."
        )
    elif measured < ceiling - MAX_GAP:
        problems.append(
            f"{directory}: {measured:.2f} % of the lines are comments, more than {MAX_GAP} points under the "
            f"ceiling of {ceiling} %. Lower it to {ceiling_for(measured)} and append that to its history."
        )
    return problems


def main() -> int:
    data = json.loads(CEILING.read_text(encoding="utf-8"))
    rel = CEILING.relative_to(REPO)
    problems: list[str] = []
    for directory in ("backend/app", "frontend/src"):
        total, comments = measure(directory)
        measured = share(total, comments)
        print(f"[comment-share] {directory}: {comments} of {total} non-empty lines are comments, {measured:.2f} %")
        if directory not in data:
            problems.append(f"{directory}: no entry in {rel}")
            continue
        problems += judge(directory, measured, data[directory])
    for problem in problems:
        print(f"[comment-share] {problem}")
    if problems:
        return 1
    print(f"[comment-share] every share at or under its ceiling in {rel}, within {MAX_GAP} points")
    return 0


if __name__ == "__main__":
    sys.exit(main())
