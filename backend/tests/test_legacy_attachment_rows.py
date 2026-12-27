"""The one answer to "does a receipt row still point inside the legacy tree" (#2260).

`scripts/legacy_attachment_rows` is what the startup relocation filters by and what
`scripts/apply_update.sh` asks before it deletes `backend/storage/`. Each row is read as the app
reads it — relative to `backend/`, an absolute path as it is — and resolved, so neither a `..` nor
an absolute spelling changes the answer. The count is a clean integer or a failure: the update
deletes on a clean 0 only.
"""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import legacy_attachment_rows
from scripts.legacy_attachment_rows import count_rows, points_into

COUNTER = Path(legacy_attachment_rows.__file__).resolve()


@pytest.fixture
def backend(tmp_path: Path) -> Path:
    base = tmp_path / "backend"
    (base / "storage" / "attachments" / "7").mkdir(parents=True)
    (base / "data" / "attachments" / "7").mkdir(parents=True)
    (base / "storage" / "attachments" / "7" / "receipt.pdf").write_bytes(b"%PDF-1.4\n")
    return base


def _database(path: Path, rows: list[object] | None) -> Path:
    """A database with the attachment table holding `rows`, or without the table when None."""
    con = sqlite3.connect(path)
    try:
        if rows is not None:
            con.execute("CREATE TABLE transaction_attachments (id INTEGER PRIMARY KEY, storage_path)")
            con.executemany("INSERT INTO transaction_attachments (storage_path) VALUES (?)", [(r,) for r in rows])
        else:
            con.execute("CREATE TABLE other (id INTEGER PRIMARY KEY)")
        con.commit()
    finally:
        con.close()
    return path


def _inodes(*paths: Path) -> set[tuple[int, int]]:
    """The (device, inode) of each path, links not followed: what the update's walk prints for them."""
    return {(st.st_dev, st.st_ino) for st in (os.lstat(path) for path in paths)}


def _fixture_inodes(backend: Path) -> set[tuple[int, int]]:
    """Every entry the `backend` fixture puts under `storage/`, the root included, named one by one."""
    root = backend / "storage"
    return _inodes(root, root / "attachments", root / "attachments" / "7", root / "attachments" / "7" / "receipt.pdf")


def _lines(inodes: set[tuple[int, int]]) -> str:
    return "".join(f"{dev}:{ino}\n" for dev, ino in sorted(inodes))


def _run(database: Path, backend: Path, listed: str | None = None) -> subprocess.CompletedProcess[str]:
    """The counter as the update runs it: by its path, under `-I`, from a directory of its own, the
    tree's inode lines on stdin (by default the fixture's)."""
    return subprocess.run(
        [sys.executable, "-I", str(COUNTER), str(database), "--base-dir", str(backend),
         "--root", str(backend / "storage"), "--tree-inodes", "-"],
        input=_lines(_fixture_inodes(backend)) if listed is None else listed,
        cwd=backend.parent,
        capture_output=True,
        text=True,
        timeout=60,
    )


@pytest.mark.parametrize(
    ("stored", "inside"),
    [
        ("storage/attachments/7/receipt.pdf", True),
        ("storage/attachments/7/gone.pdf", True),  # counted whether or not the file is there
        ("data/attachments/7/receipt.pdf", False),
        ("storage/attachments/../../data/attachments/7/receipt.pdf", False),
        ("data/../storage/attachments/7/receipt.pdf", True),
        ("/elsewhere/storage/attachments/7/receipt.pdf", False),
        ("storage", False),  # the root itself is not inside it
        ("", False),
    ],
    ids=["relative", "relative-file-gone", "new-tree", "dotdot-out", "dotdot-in", "foreign-absolute", "root",
         "empty"],
)
def test_a_stored_path_is_judged_where_it_resolves(backend: Path, stored: str, inside: bool) -> None:
    assert points_into(stored, backend, backend / "storage") is inside


def test_an_absolute_path_into_the_legacy_tree_is_inside(backend: Path) -> None:
    stored = str(backend / "storage" / "attachments" / "7" / "receipt.pdf")
    assert points_into(stored, backend, backend / "storage")


def test_a_symlink_counts_where_it_lands(backend: Path) -> None:
    (backend / "data" / "attachments" / "7" / "link.pdf").symlink_to(
        backend / "storage" / "attachments" / "7" / "receipt.pdf"
    )
    assert points_into("data/attachments/7/link.pdf", backend, backend / "storage")


def test_the_count_reads_every_row_by_where_it_resolves(backend: Path, tmp_path: Path) -> None:
    db = _database(
        tmp_path / "balance.db",
        [
            "storage/attachments/7/receipt.pdf",
            str(backend / "storage" / "attachments" / "7" / "receipt.pdf"),
            "data/../storage/attachments/7/gone.pdf",
            "data/attachments/7/receipt.pdf",
            "storage/attachments/../../data/attachments/7/receipt.pdf",
        ],
    )
    assert count_rows(db, backend, backend / "storage", _fixture_inodes(backend)) == 3


def test_a_row_outside_the_tree_that_is_a_file_in_it_counts(backend: Path, tmp_path: Path) -> None:
    # A hard link (or a bind mount) gives a file under the root a path outside it: by device and
    # inode it is still the file the tree's removal takes. A gone file and an unrelated one do not count.
    outside = tmp_path / "outside"
    outside.mkdir()
    os.link(backend / "storage" / "attachments" / "7" / "receipt.pdf", outside / "receipt.pdf")
    (outside / "other.pdf").write_bytes(b"%PDF-1.4\n")
    db = _database(
        tmp_path / "balance.db",
        [str(outside / "receipt.pdf"), str(outside / "other.pdf"), str(outside / "gone.pdf")],
    )
    assert count_rows(db, backend, backend / "storage", _fixture_inodes(backend)) == 1


@pytest.mark.parametrize(
    "shape",
    [
        "name-too-long",
        pytest.param(
            "unsearchable",
            marks=pytest.mark.skipif(os.geteuid() == 0, reason="root searches a folder of mode 000"),
        ),
    ],
)
def test_a_row_outside_the_tree_whose_file_cannot_be_stat_is_no_count(
    backend: Path, tmp_path: Path, shape: str
) -> None:
    # Only a file that is gone reaches nothing; any other error to stat a row's file is doubt, not a
    # skipped row (resolving either path succeeds, so the stat is what answers).
    outside = tmp_path / "outside"
    outside.mkdir()
    if shape == "name-too-long":
        row = outside / ("r" * 300)
    else:
        row = outside / "receipt.pdf"
        row.write_bytes(b"%PDF-1.4\n")
        outside.chmod(0o000)
    try:
        done = _run(_database(tmp_path / "balance.db", [str(row)]), backend)
    finally:
        outside.chmod(0o755)

    assert done.returncode != 0
    assert done.stdout == ""
    assert "no count" in done.stderr


def test_the_command_prints_one_integer_and_succeeds(backend: Path, tmp_path: Path) -> None:
    db = _database(tmp_path / "balance.db", [str(backend / "storage" / "attachments" / "7" / "receipt.pdf")])

    done = _run(db, backend)

    assert (done.returncode, done.stdout) == (0, "1\n"), done.stderr


@pytest.mark.parametrize(
    ("bad_line", "keep_root"),
    [("", False), ("7\n", True), ("a:b\n", True), ("1:2:3\n", True), ("-1:5\n", True)],
    ids=["without-the-root", "no-colon", "not-numbers", "three-fields", "negative"],
)
def test_a_tree_list_it_cannot_trust_is_no_count(
    backend: Path, tmp_path: Path, bad_line: str, keep_root: bool
) -> None:
    # The inode list is the update's walk of the tree. One without the root's own entry (a walk cut
    # short, or none at all) or with a line that is no device:inode pair may lack the file a row
    # reaches, so it is doubt, even where every row could be judged without it.
    inodes = _fixture_inodes(backend) if keep_root else _fixture_inodes(backend) - _inodes(backend / "storage")
    db = _database(tmp_path / "balance.db", [])

    done = _run(db, backend, listed=_lines(inodes) + bad_line)

    assert done.returncode != 0
    assert done.stdout == ""
    assert "no count" in done.stderr


def test_the_tree_list_may_come_from_a_file(backend: Path, tmp_path: Path) -> None:
    listed = tmp_path / "inodes.txt"
    listed.write_text(_lines(_fixture_inodes(backend)), encoding="ascii")
    db = _database(tmp_path / "balance.db", ["storage/attachments/7/receipt.pdf"])

    done = subprocess.run(
        [sys.executable, "-I", str(COUNTER), str(db), "--base-dir", str(backend), "--root", str(backend / "storage"),
         "--tree-inodes", str(listed)],
        capture_output=True, text=True, timeout=60,
    )

    assert (done.returncode, done.stdout) == (0, "1\n"), done.stderr


def test_an_empty_table_counts_zero(backend: Path, tmp_path: Path) -> None:
    done = _run(_database(tmp_path / "balance.db", []), backend)

    assert (done.returncode, done.stdout) == (0, "0\n"), done.stderr


@pytest.mark.parametrize(
    "rows",
    [None, [b"storage/attachments/7/receipt.pdf"], [7], [None], ["storage/attachments/7/\x00.pdf"]],
    ids=["missing-table", "blob", "integer", "null", "nul-byte"],
)
def test_anything_it_cannot_judge_is_no_count(backend: Path, tmp_path: Path, rows: list[object] | None) -> None:
    done = _run(_database(tmp_path / "balance.db", rows), backend)

    assert done.returncode != 0
    assert done.stdout == ""
    assert "no count" in done.stderr


def test_a_missing_database_is_no_count_and_is_not_created(backend: Path, tmp_path: Path) -> None:
    missing = tmp_path / "missing.db"

    done = _run(missing, backend)

    assert done.returncode != 0
    assert done.stdout == ""
    assert not missing.exists(), "a read-only open must never create the file it was asked to read"


def test_the_database_is_opened_read_only(backend: Path, tmp_path: Path) -> None:
    db = _database(tmp_path / "balance.db", ["storage/attachments/7/receipt.pdf"])
    db.chmod(0o444)
    before = db.read_bytes()

    done = _run(db, backend)

    assert (done.returncode, done.stdout) == (0, "1\n"), done.stderr
    assert db.read_bytes() == before


def test_run_by_its_path_under_dash_i_it_imports_nothing_from_beside_it(backend: Path, tmp_path: Path) -> None:
    # The update runs the counter by its path under `-I`, so the directory it sits in is not on
    # `sys.path`: a `sqlite3.py` planted beside it is not imported. Without `-I` it would be,
    # which the second run shows, so this case can tell the two apart.
    beside = tmp_path / "beside"
    beside.mkdir()
    copy = beside / COUNTER.name
    copy.write_bytes(COUNTER.read_bytes())
    (beside / "sqlite3.py").write_text("raise SystemExit('planted module imported')\n", encoding="utf-8")
    db = _database(tmp_path / "balance.db", [])
    argv = [str(copy), str(db), "--base-dir", str(backend), "--root", str(backend / "storage"), "--tree-inodes", "-"]
    listed = _lines(_fixture_inodes(backend))

    isolated = subprocess.run([sys.executable, "-I", *argv], input=listed, capture_output=True, text=True, timeout=60)
    plain = subprocess.run([sys.executable, *argv], input=listed, capture_output=True, text=True, timeout=60)

    assert (isolated.returncode, isolated.stdout) == (0, "0\n"), isolated.stderr
    assert "planted module imported" in plain.stderr


def test_rows_still_in_the_write_ahead_log_are_counted(backend: Path, tmp_path: Path) -> None:
    # The app runs SQLite in WAL mode and the update counts while it runs: a row committed but not
    # yet checkpointed lives only in `-wal`, and a read-only open must still see it.
    db = _database(tmp_path / "balance.db", [])
    writer = sqlite3.connect(db)
    try:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("INSERT INTO transaction_attachments (storage_path) VALUES ('storage/attachments/7/receipt.pdf')")
        writer.commit()
        assert (tmp_path / "balance.db-wal").stat().st_size > 0

        done = _run(db, backend)
    finally:
        writer.close()

    assert (done.returncode, done.stdout) == (0, "1\n"), done.stderr


def test_a_row_spelled_through_a_linked_tree_counts(tmp_path: Path) -> None:
    # `storage/attachments` a link to another disk: the row resolves out of `backend/storage/`,
    # but deleting that tree deletes the link and the row then points at nothing — so it counts.
    base = tmp_path / "backend"
    (base / "storage").mkdir(parents=True)
    elsewhere = tmp_path / "other-disk"
    (elsewhere / "7").mkdir(parents=True)
    (elsewhere / "7" / "receipt.pdf").write_bytes(b"%PDF-1.4\n")
    (base / "storage" / "attachments").symlink_to(elsewhere)

    assert points_into("storage/attachments/7/receipt.pdf", base, base / "storage")
    assert points_into(str(base / "storage" / "attachments" / "7" / "receipt.pdf"), base, base / "storage")
    assert not points_into(str(elsewhere / "7" / "receipt.pdf"), base, base / "storage")

    db = _database(tmp_path / "balance.db", ["storage/attachments/7/receipt.pdf"])
    assert count_rows(db, base, base / "storage", _inodes(base / "storage", base / "storage" / "attachments")) == 1
