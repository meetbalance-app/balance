"""Every limit in security.md's overview points at a symbol that exists (#2031).

The overview of input, upload and computation limits names, for each row, where the limit lives as
`path::symbol`. A constant renamed or moved leaves the row pointing at nothing and the number in it
unchecked by anyone, so each reference is read back from its file: a Python name through the syntax
tree (a module-level assignment, function or class, or a member of a class as `Class.member`), a
JavaScript or TypeScript name from its declaration.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DOC = REPO_ROOT / "docs" / "rules" / "security.md"
HEADING = "### Input, upload and computation limits (#2031)"
_REF = re.compile(r"`([\w./-]+\.(?:py|mjs|ts|tsx))::([\w.]+)`")


def _rows() -> list[str]:
    text = DOC.read_text(encoding="utf-8")
    assert HEADING in text, f"{DOC.name} has no section {HEADING!r}"
    section = text.split(HEADING, 1)[1].split("\n#", 1)[0]
    table = [line for line in section.splitlines() if line.startswith("|")]
    separator = next(i for i, line in enumerate(table) if set(line) <= set("|-: "))
    return table[separator + 1 :]


def _defines(node: ast.stmt, name: str) -> bool:
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
        return node.name == name
    if isinstance(node, ast.Assign):
        return any(isinstance(t, ast.Name) and t.id == name for t in node.targets)
    if isinstance(node, ast.AnnAssign):
        return isinstance(node.target, ast.Name) and node.target.id == name
    return False


def _exists(path: str, symbol: str) -> bool:
    file = REPO_ROOT / path
    if not file.is_file():
        return False
    source = file.read_text(encoding="utf-8")
    if file.suffix != ".py":
        declaration = rf"^\s*(?:export\s+)?(?:async\s+)?(?:const|let|var|function\*?|class)\s+{re.escape(symbol)}\b"
        return "." not in symbol and re.search(declaration, source, re.MULTILINE) is not None
    scope: list[ast.stmt] = ast.parse(source).body
    *owners, name = symbol.split(".")
    for owner in owners:
        node = next((n for n in scope if _defines(n, owner)), None)
        if not isinstance(node, ast.ClassDef):
            return False
        scope = node.body
    return any(_defines(n, name) for n in scope)


def test_every_row_says_where_its_limit_lives() -> None:
    rows = _rows()
    assert len(rows) >= 30, f"the overview holds {len(rows)} rows"
    bare = [row for row in rows if not _REF.search(row)]
    assert not bare, f"rows that name no `path::symbol`: {bare}"


def test_every_symbol_the_overview_names_exists() -> None:
    refs = [ref for row in _rows() for ref in _REF.findall(row)]
    missing = [f"{path}::{symbol}" for path, symbol in refs if not _exists(path, symbol)]
    assert not missing, f"{DOC.name} names limits that are not there: {missing}"


def test_the_reader_finds_a_name_only_where_it_is_defined() -> None:
    """The check above cannot pass on a reader that says yes to everything."""
    assert _exists("backend/app/api/v1/endpoints/attachments.py", "_MAX_BYTES")
    assert _exists("backend/app/core/config.py", "Settings.LOGIN_MAX_FAILED_ATTEMPTS")
    assert _exists("frontend/lib/proxy-headers.mjs", "DEFAULT_BODY_LIMIT")
    assert not _exists("backend/app/api/v1/endpoints/attachments.py", "_MAX_BYTE")
    assert not _exists("backend/app/core/config.py", "Settings.NO_SUCH_SETTING")
    assert not _exists("backend/app/core/config.py", "get_settings.LOGIN_MAX_FAILED_ATTEMPTS")
    assert not _exists("frontend/lib/proxy-headers.mjs", "TOO_LARGE_BODY")
    assert not _exists("backend/app/api/v1/endpoints/no_such_file.py", "_MAX_BYTES")
    # A name only used, never defined, in the file is not found there.
    assert not _exists("backend/app/api/v1/endpoints/attachments.py", "HTTPException")
