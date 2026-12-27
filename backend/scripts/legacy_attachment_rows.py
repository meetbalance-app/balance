"""Does any receipt row still point inside the legacy attachment tree? One answer, two askers (#2260).

The startup relocation (`services/local_files.relocate_attachments`) copies every receipt whose row
points inside `backend/storage/attachments/` into `backend/data/`; `scripts/apply_update.sh`
deletes `backend/storage/` on a later update once no row points inside it any more. Both ask the
same question, so both ask it here: every row, its stored path taken as the app takes it (relative
to `backend/`, an absolute one as it is), resolved, and inside the root or not. The update counted
`storage_path LIKE 'storage/attachments/%'` instead, which reads the stored string, so a row naming
the tree by an absolute path counted 0 and the update deleted a file the database still pointed at.
A row whose path lies outside the root still counts when its file is one the root holds, by device
and inode (a hard link, or a bind mount whose source is in the tree). The tree's devices and inodes
are the update's own walk of it (one `%D:%i` line per entry, links not followed), handed in on
`--tree-inodes`: this file lists no directory, so the startup relocation that imports
`points_into` reaches no tree walk.

STANDARD LIBRARY ONLY, AND RUN BY ITS PATH. The update runs this file as
`python -I <backend>/scripts/legacy_attachment_rows.py`, which puts neither its own directory nor
the working directory on `sys.path`: nothing of the app is imported, so neither the settings nor a `.env` can change the
answer, and no other tree's app can stand in for this one.

THE ANSWER IS A CLEAN COUNT OR NOTHING. On stdout one integer and exit 0, only when every row was
read and judged. A database it cannot open read-only, a missing table, a row that is not a path:
a line on stderr and exit 1, and the update keeps the tree. A row whose path lies inside the root
counts whether or not its file still exists (a row outside it counts only through a file it still
reaches), because the only cost of counting it is a directory left on disk: the relocation
never rewrites a row whose file is gone, so that row keeps the tree until it is deleted.

    python -I scripts/legacy_attachment_rows.py <database> --base-dir <backend> --root <dir> \
        --tree-inodes <file, or - for stdin>
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from collections.abc import Collection, Iterable, Sequence
from pathlib import Path


def points_into(storage_path: str, base_dir: Path, root: Path) -> bool:
    """Whether a stored path, resolved as the app resolves it, lies strictly inside `root`.

    `base_dir / storage_path` is the app's reading of a row: relative to `backend/`, while an
    absolute path replaces the base. Resolved on both sides, so `..` and symbolic links count where
    they land, not where the string says. A path that cannot be resolved raises (a NUL byte is a
    `ValueError`): the caller decides what doubt means.

    A row whose spelling runs through `root` counts too, wherever it lands: with
    `storage/attachments` a link to another disk, the row resolves out of `backend/storage/`, yet
    deleting that tree deletes the link and leaves the row pointing at nothing.
    """
    joined = base_dir / storage_path
    if root.resolve() in joined.resolve().parents:
        return True
    return Path(os.path.abspath(root)) in Path(os.path.abspath(joined)).parents


def read_tree_inodes(lines: Iterable[str], root: Path) -> set[tuple[int, int]]:
    """The (device, inode) pairs of the `%D:%i` lines a walk of `root` printed, one per line.

    A line that is no such pair raises. So does a list without the root's own pair while the root
    exists: a list cut short may lack the very file a row reaches.
    """
    seen: set[tuple[int, int]] = set()
    for line in lines:
        line = line.strip()
        if not line:
            continue
        dev, sep, ino = line.partition(":")
        if not sep or not dev.isdigit() or not ino.isdigit():
            raise ValueError("a tree inode line is not device:inode")
        seen.add((int(dev), int(ino)))
    if os.path.lexists(root):
        top = os.lstat(root)
        if (top.st_dev, top.st_ino) not in seen:
            raise ValueError("the tree inode list does not hold the root itself")
    return seen


def count_rows(database: Path, base_dir: Path, root: Path, tree_inodes: Collection[tuple[int, int]]) -> int:
    """How many receipt rows point inside `root`. Raises on anything it cannot judge.

    Opened read-only through a URI (`mode=ro`), so the count writes nothing — a missing file is
    an error here, never a new empty database.

    A row whose path lies outside `root` by every spelling still counts when its file IS a file
    under `root`: a directory bind-mounted from the tree (an older data folder, #1736) gives the
    same file another path, and no string or `resolve()` sees a mount. So each such row's file is
    compared by device and inode against `tree_inodes`, the tree's own; a file that is gone reaches
    nothing, any other error to stat it raises.
    """
    con = sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True)
    try:
        rows = con.execute("SELECT storage_path FROM transaction_attachments").fetchall()
    finally:
        con.close()
    count = 0
    for (storage_path,) in rows:
        if not isinstance(storage_path, str):
            raise ValueError(f"a receipt row holds a {type(storage_path).__name__}, not a path")
        if points_into(storage_path, base_dir, root):
            count += 1
            continue
        try:
            st = os.stat(base_dir / storage_path)
        except (FileNotFoundError, NotADirectoryError):
            continue
        if (st.st_dev, st.st_ino) in tree_inodes:
            count += 1
    return count


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Count the receipt rows that point inside a directory.")
    parser.add_argument("database", type=Path, help="the SQLite file the app runs on")
    parser.add_argument("--base-dir", type=Path, required=True, help="the backend directory rows are relative to")
    parser.add_argument("--root", type=Path, required=True, help="the directory a row may not point inside")
    parser.add_argument("--tree-inodes", required=True,
                        help="the file holding the root's `%%D:%%i` lines, one per entry, or - for stdin")
    args = parser.parse_args(argv)
    try:
        if args.tree_inodes == "-":
            inodes = read_tree_inodes(sys.stdin, args.root)
        else:
            with open(args.tree_inodes, encoding="ascii") as listed:
                inodes = read_tree_inodes(listed, args.root)
        count = count_rows(args.database, args.base_dir, args.root, inodes)
    except Exception as exc:  # noqa: BLE001 — every doubt is the same answer: no count
        # SQLite's own words say which table or file; anything else may quote a stored path, which
        # is the user's, so only its kind is named.
        said = f": {exc}" if isinstance(exc, sqlite3.Error) else ""
        print(f"legacy_attachment_rows: no count ({type(exc).__name__}{said})", file=sys.stderr)
        return 1
    print(count)
    return 0


if __name__ == "__main__":
    sys.exit(main())
