"""One way to read the bytes of a statement as text (#1026).

Five places decoded an uploaded statement with `utf-8-sig` and `errors="replace"`, and nothing
else. A Windows-1252 CSV with an "é" — the export every Dutch bank's web portal makes on a Windows
machine — imported as "Caf� Z�rich" in `counterparty_name`, silently, and the source-line hash was
taken over the replaced text. Money fields are ASCII and stayed intact; only the names
were wrong, and only the preview showed it.

STRICT FIRST, THEN THE ONE FALLBACK THAT COVERS THE CASE, THEN REPLACEMENT. UTF-16's byte order
mark (Excel's "Unicode text") names its encoding (#2119); else UTF-8 with a BOM allowance, the
common case, decodes strictly; a file that is not UTF-8 is, in this app's world, Windows-1252
(Latin-1's superset for the bytes that matter): it decodes every byte but five. Only bytes that are
neither reach `errors="replace"`, the behaviour every site had before, kept as the floor.
"""

from __future__ import annotations

import codecs


def decode_statement(raw: bytes) -> str:
    """The text of an uploaded statement: UTF-16 behind its mark, else strict UTF-8 (BOM allowed),
    else Windows-1252, else UTF-8 with replacement characters, only for bytes that are neither."""
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return raw.decode("utf-16", errors="replace")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    try:
        return raw.decode("cp1252")
    except UnicodeDecodeError:
        return raw.decode("utf-8-sig", errors="replace")
