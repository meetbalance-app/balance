"""A setting in `.env` is one line, spelled one way (#1739, #1998).

Every writer of `.env` goes through this: the settings route (`system._upsert_env`), the heal
(`scripts/heal_env_defaults.py`) and the rotation (`scripts/rotate_secret.py`). `install.sh`, which
runs as root and may not import from a tree the service user owns, carries the same rule in its
`env_write`, and `tests/test_env_writers_keep_one_line.py` holds the two together. Standard library
only: the heal runs before the app can be imported.
"""
from __future__ import annotations

import re

# EVERY LINE BREAK, NOT ONLY `\n` AND `\r`. `str.splitlines()` also breaks on U+2028, U+2029,
# U+0085, \v, \f and \x1c-\x1e, and those passed the newline check. The other control characters go
# with them — none belongs in a setting. A tab stays allowed; it is quoted.
_NOT_IN_A_VALUE = re.compile(r"[\x00-\x08\x0a-\x1f\x7f-\x9f\u2028\u2029]")


def env_lines(text: str) -> list[str]:
    """The lines of `.env` as its reader splits them: at `\\r\\n`, `\\r` and `\\n`, nowhere else, and
    no empty line after the last line end."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if lines[-1] == "":
        lines.pop()
    return lines


def format_env_value(value: str | int) -> str:
    """`value` as it is written after `KEY=`; `ValueError` for a value that is not one line."""
    s = str(value)
    # A NEWLINE IS NOT A QUOTING PROBLEM, IT IS A SECOND SETTING. `.env` is read line by line, so a
    # value carrying one does not arrive escaped — it arrives as another key. Quoting it would make
    # that depend on whichever parser reads the file next; refusing it does not.
    if _NOT_IN_A_VALUE.search(s):
        raise ValueError("A configuration value may not contain a line break or another control character.")
    # Before a writer truncates `.env` and fails to encode it (#2102): a non-UTF-8 byte from the environment.
    try:
        s.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("A configuration value must be UTF-8 text.") from None
    if s == "" or any(ch in s for ch in [" ", "#", "\t", '"', "'"]):
        # The reader un-escapes `\\`, `\"` and `\n` inside double quotes, so the backslash is
        # escaped first: unescaped, `a b\` ended on `\"` and ran into the lines after it.
        return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return s
