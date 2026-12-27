"""Every module parses without an invalid-escape warning (#1860).

An invalid escape such as `\\d` in a plain (not raw) string is a `DeprecationWarning` on Python
3.11, a `SyntaxWarning` from 3.12 on, and is announced to become an error. One sat in a docstring
of `app/schemas/rule.py`, and the float-count gate had to silence the warning to read the file.
"""

from __future__ import annotations

import ast
import warnings
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]


def test_app_and_scripts_parse_without_an_invalid_escape() -> None:
    offenders: list[str] = []
    for root in (BACKEND / "app", BACKEND / "scripts"):
        for path in sorted(root.rglob("*.py")):
            with warnings.catch_warnings():
                warnings.simplefilter("error", SyntaxWarning)
                warnings.simplefilter("error", DeprecationWarning)
                try:
                    ast.parse(path.read_text(encoding="utf-8"), str(path))
                except SyntaxError as exc:
                    offenders.append(f"{path.relative_to(BACKEND)}:{exc.lineno}: {exc.msg}")
    assert offenders == []
