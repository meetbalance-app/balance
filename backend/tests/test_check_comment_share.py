"""The comment-share gate counts what its docstring says, and its ceiling only comes down (#1560).

The gate measures the whole of `backend/app` and `frontend/src`; this holds the counting on small
sources where the answer is known — a comment inside a string, a template literal or a regular
expression is code, a JSX comment is a comment, a docstring is one — and the ceiling's rules: red
above it, red far under it, and a history that only goes down. It also holds that the preflight
and CI both run it.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))

import check_comment_share as gate  # noqa: E402 — scripts/ goes on the path first

PYTHON = '''\
"""A module docstring
over two lines."""

# a whole-line comment
import os  # a comment behind code is code


def f() -> str:
    """One line of docstring."""
    text = """not a docstring:
    # a hash inside a string"""
    return text
'''

TYPESCRIPT = """\
/** A block comment
 *  over two lines. */
// a line comment
const url = "https://example.org/*not-a-comment";
const re = /\\/\\*[/]/g;
export function bar(total: number | null, max: number) {
  const style = { height: `${(total! / max) * 100}%` }; // a comment behind code is code
  return style;
}
// after a template that divides by a non-null value
const css = `
  /* inside a template: text, not a comment */
  width: ${max / 2}px;
`;
export function Card() {
  return (
    <div>
      {/* a JSX comment
          over two lines */}
      {items.map((x) => `${x}`)}
    </div>
  );
}
"""


def _history(*steps: float) -> dict:
    return {"ceiling": steps[-1], "history": [{"on": "2026-09-30", "ceiling": s, "why": "x"} for s in steps]}


def test_python_counts_whole_line_comments_and_docstrings_only() -> None:
    lines, comments = gate.python_lines(PYTHON)
    assert lines == 9
    # The two docstring lines of the module, the `#` line and the function's docstring.
    assert comments == 4


def test_typescript_reads_strings_templates_and_regexes_as_code() -> None:
    lines, comments = gate.typescript_lines(TYPESCRIPT)
    assert lines == 23
    # The two-line block, the two `//` lines and the two-line JSX comment: nothing inside a string,
    # the template or the regex, and not the line with code in front of its comment. `total! /`
    # divides: read as a regex, it would swallow the template's end and the comment after it.
    assert comments == 6


def test_a_share_above_its_ceiling_is_red_and_one_just_under_it_is_green() -> None:
    assert gate.judge("frontend/src", 25.2, _history(25.1))
    assert gate.judge("frontend/src", 25.1, _history(25.1)) == []
    assert gate.judge("frontend/src", 24.7, _history(25.1)) == []


def test_a_ceiling_far_above_the_share_is_red_and_names_the_value_to_lower_it_to() -> None:
    (problem,) = gate.judge("backend/app", 21.34, _history(21.9))
    assert "Lower it to 21.4" in problem


def test_the_history_only_goes_down_and_ends_at_the_ceiling() -> None:
    assert gate.judge("backend/app", 21.8, _history(21.5, 21.9))
    stale = {"ceiling": 21.9, "history": [{"on": "2026-09-30", "ceiling": 22.3, "why": "x"}]}
    assert gate.judge("backend/app", 21.8, stale)
    assert gate.judge("backend/app", 21.8, {"ceiling": 21.9, "history": []})


def test_the_ceiling_file_holds_both_directories() -> None:
    import json

    data = json.loads(gate.CEILING.read_text(encoding="utf-8"))
    for directory in ("backend/app", "frontend/src"):
        entry = data[directory]
        assert entry["ceiling"] == entry["history"][-1]["ceiling"]
        assert all(step["why"] and step["on"] for step in entry["history"])


def test_the_preflight_and_ci_run_it() -> None:
    preflight = (REPO / "scripts" / "release_preflight.sh").read_text(encoding="utf-8")
    assert re.search(r'^\s*run_stage "[^"]+" python3 scripts/check_comment_share\.py$', preflight, re.MULTILINE)
    ci = (REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert re.search(r"^\s*run: python3 scripts/check_comment_share\.py$", ci, re.MULTILINE)
