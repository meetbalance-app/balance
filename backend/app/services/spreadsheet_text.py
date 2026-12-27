"""Text bound for a spreadsheet cell stays text, and comes back as it left (#1961).

A cell that begins with `=`, `+`, `-` or `@`, or a tab or a carriage return before one, is a
formula to Excel, LibreOffice and Numbers. An apostrophe in front is their sign for text (one more
where apostrophes lead, so `from_text_cell` gets every value back). Amounts never pass here.

A cell can also begin inside a value. A spreadsheet whose list separator is `;` (where the decimal
mark is a comma, as in a Dutch Excel) splits a comma-separated line there, and on a tab or a line
break too, and the CSV writer quotes neither `;` nor a tab: the text after one is a cell of its
own. So the same mark goes after each of them where a formula lead follows, past any apostrophes
or quotes (a quote there opens a quoted cell).
"""

from __future__ import annotations

import re

# Where a cell starts (the start of the value, a `;`, a tab, a line break) and a lead follows it.
_UNMARKED = re.compile(r"(^|[;\t\r\n])(?=['\"]*[=+\-@\t\r])")
_MARKED = re.compile(r"(^|[;\t\r\n])'(?=['\"]*[=+\-@\t\r])")


def as_text(value: str | None) -> str:
    """`value` as a text cell; None as the empty cell a CSV writer makes of it."""
    if not value:
        return ""
    return _UNMARKED.sub(r"\1'", value)


def from_text_cell(cell: str) -> str:
    """The value `as_text` wrote as `cell`."""
    return _MARKED.sub(r"\1", cell)
