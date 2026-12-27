"""Every key in security.md's crypto inventory points at code that exists (#1757, ASVS V11.1.2).

The inventory lists each key, secret and primitive the installation holds, with its lifetime, and
names where it is made as `path::symbol`. An inventory nobody keeps up is the one ASVS asks to be
"maintained and regularly updated": a generator renamed or moved leaves the row pointing at
nothing, so each reference is read back from its file, as the limits overview's are, with shell
scripts added (the local certificate authority is made by one).
"""

from __future__ import annotations

import re

from tests.test_security_limits_table import DOC, _exists

HEADING = "### Accepted deviations from ASVS 5.0 level 2 (#1757)"
TABLE = "| Key or secret |"
_REF = re.compile(r"`([\w./-]+\.(?:py|mjs|ts|tsx|sh))::([\w.]+)`")


def _rows() -> list[str]:
    text = DOC.read_text(encoding="utf-8")
    assert HEADING in text, f"{DOC.name} has no section {HEADING!r}"
    section = text.split(HEADING, 1)[1].split("\n### ", 1)[0]
    assert TABLE in section, f"the section {HEADING!r} holds no crypto inventory"
    rows: list[str] = []
    # The rest of the header line, then the separator, then the rows up to the first other line;
    # the table sits in a list item, so its lines are indented.
    for line in section.split(TABLE, 1)[1].splitlines()[2:]:
        if not line.lstrip().startswith("|"):
            break
        rows.append(line)
    return rows


def _exists_anywhere(path: str, symbol: str) -> bool:
    if not path.endswith(".sh"):
        return _exists(path, symbol)
    file = DOC.parents[2] / path
    if not file.is_file() or "." in symbol:
        return False
    declaration = rf"^(?:function\s+)?{re.escape(symbol)}\s*\(\)\s*\{{|^{re.escape(symbol)}="
    return re.search(declaration, file.read_text(encoding="utf-8"), re.MULTILINE) is not None


def test_every_key_says_where_it_is_made() -> None:
    rows = _rows()
    assert len(rows) >= 15, f"the inventory holds {len(rows)} rows"
    bare = [row for row in rows if not _REF.search(row)]
    assert not bare, f"rows that name no `path::symbol`: {bare}"


def test_every_symbol_the_inventory_names_exists() -> None:
    refs = [ref for row in _rows() for ref in _REF.findall(row)]
    missing = [f"{path}::{symbol}" for path, symbol in refs if not _exists_anywhere(path, symbol)]
    assert not missing, f"{DOC.name} names keys whose code is not there: {missing}"


def test_the_shell_reader_finds_a_name_only_where_it_is_defined() -> None:
    """The check above cannot pass on a reader that says yes to every shell name."""
    assert _exists_anywhere("scripts/local_tls.sh", "make_ca")
    assert _exists_anywhere("scripts/local_tls.sh", "LEAF_DAYS")
    assert not _exists_anywhere("scripts/local_tls.sh", "make_c")
    assert not _exists_anywhere("scripts/local_tls.sh", "openssl")
    assert not _exists_anywhere("scripts/no_such_script.sh", "make_ca")
