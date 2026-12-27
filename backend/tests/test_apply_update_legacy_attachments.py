"""The update removes the old attachment tree only when the database the app runs on proves it unused (#2234, item 2).

`cleanup_legacy_write_targets` in scripts/apply_update.sh deletes `backend/storage/` once no
receipt row points into it. It counted those rows in `backend/data/balance.db` whatever
DATABASE_URL named, so with the app on another file a stale or empty default answered 0 and the
update deleted receipts the live database still pointed at. It now counts in DB_PATH, the file the
update resolved through scripts/database_path.sh for its pre-update copy, and keeps the tree when
that file is not there or cannot be read. Each case cuts the function out of the script and runs it
after the script's own DB_PATH line, over a tree with the real database_path.sh.

And it counts the rows the way the app reads them (#2260): through `scripts/legacy_attachment_rows`,
every row resolved against `backend/`, so a row naming the tree by an absolute path keeps it, where
the old `LIKE 'storage/attachments/%'` counted 0 and deleted a receipt the database pointed at.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from tests.test_update_stops_on_a_branch import _block

REPO_ROOT = Path(__file__).resolve().parents[2]
APPLY_UPDATE = REPO_ROOT / "scripts" / "apply_update.sh"
DATABASE_PATH = REPO_ROOT / "scripts" / "database_path.sh"
COUNTER = REPO_ROOT / "backend" / "scripts" / "legacy_attachment_rows.py"

RESOLVE_LINE = 'if ! DB_PATH="$(bash "$REPO_ROOT/scripts/database_path.sh")"; then'
CALL_LINE = "cleanup_legacy_write_targets"


def _lines() -> list[str]:
    return APPLY_UPDATE.read_text(encoding="utf-8").splitlines()


def _function(name: str) -> str:
    lines = _lines()
    start = lines.index(f"{name}() {{")
    return "\n".join(lines[start : lines.index("}", start + 1) + 1]) + "\n"


def _database(path: Path, rows: int | list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    stored = [f"storage/attachments/receipt-{i}.pdf" for i in range(rows)] if isinstance(rows, int) else rows
    con = sqlite3.connect(path)
    try:
        con.execute("CREATE TABLE transaction_attachments (id INTEGER PRIMARY KEY, storage_path TEXT NOT NULL)")
        con.executemany("INSERT INTO transaction_attachments (storage_path) VALUES (?)", [(p,) for p in stored])
        con.commit()
    finally:
        con.close()


def _tree(tmp: Path, env_text: str) -> Path:
    (tmp / "scripts").mkdir()
    shutil.copy(DATABASE_PATH, tmp / "scripts" / "database_path.sh")
    (tmp / "backend" / "data" / "attachments").mkdir(parents=True)
    (tmp / "backend" / "storage" / "attachments").mkdir(parents=True)
    (tmp / "backend" / "storage" / "attachments" / "receipt-0.pdf").write_bytes(b"%PDF-1.4\n")
    (tmp / "backend" / ".env").write_text(env_text, encoding="utf-8")
    # The backend's Python and the row counter, where the clean-up looks for them.
    (tmp / "backend" / "scripts").mkdir(parents=True)
    shutil.copy(COUNTER, tmp / "backend" / "scripts" / COUNTER.name)
    python = tmp / "backend" / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n', encoding="utf-8")
    python.chmod(0o755)
    return tmp


def _cleanup(tree: Path, resolve: str | None = None, under: tuple[str, ...] = (), setup: str = "") -> str:
    """Runs the clean-up after DB_PATH is set (by the script's own resolving call unless `resolve`
    replaces it), after `setup` and inside the command `under`; returns what it printed."""
    if resolve is None:
        resolve = 'DB_PATH="$(bash "$REPO_ROOT/scripts/database_path.sh")"\n'
    script = (
        "set -Eeuo pipefail\n" + setup + f'REPO_ROOT="{tree}"\n' + resolve
        + _function("env_value") + _function("used_file_inodes") + _function("shared_inodes")
        + _function("mounts_below")
        # The database owner's count runs through it (#2738).
        + _block("owner_output_via_root() {", "}")
        + _function("cleanup_legacy_write_targets")
        + "cleanup_legacy_write_targets\n"
    )
    env = {k: v for k, v in os.environ.items() if k not in ("DATABASE_URL", "BALANCE_DATA_DIR")}
    done = subprocess.run(
        [*under, "bash", "-c", script], cwd=tree, env=env, capture_output=True, text=True, timeout=60
    )
    assert done.returncode == 0, done.stderr
    return done.stdout


def _kept(tree: Path) -> bool:
    return (tree / "backend" / "storage" / "attachments" / "receipt-0.pdf").is_file()


def test_a_receipt_row_in_the_database_url_file_keeps_the_tree_when_the_default_file_is_empty(tmp_path: Path) -> None:
    tree = _tree(tmp_path, "DATABASE_URL=sqlite:///./data/elsewhere.db\n")
    _database(tree / "backend" / "data" / "elsewhere.db", rows=1)
    _database(tree / "backend" / "data" / "balance.db", rows=0)

    out = _cleanup(tree)

    assert _kept(tree), out
    assert "1 receipt(s) still point at backend/storage/" in out


def test_the_tree_goes_when_the_database_url_file_has_no_row_left_whatever_the_default_file_holds(
    tmp_path: Path,
) -> None:
    elsewhere = tmp_path / "srv" / "ledger.db"
    tree = _tree(tmp_path, f"export DATABASE_URL=sqlite+aiosqlite:///{elsewhere}\n")
    _database(elsewhere, rows=0)
    _database(tree / "backend" / "data" / "balance.db", rows=3)

    out = _cleanup(tree)

    assert not _kept(tree), out
    assert not (tree / "backend" / "storage").exists()


def test_the_default_file_still_counts_when_no_database_url_is_set(tmp_path: Path) -> None:
    tree = _tree(tmp_path, "OTHER=1\n")
    _database(tree / "backend" / "data" / "balance.db", rows=2)

    out = _cleanup(tree)

    assert _kept(tree), out
    assert "2 receipt(s)" in out


@pytest.mark.parametrize(
    ("resolve", "said"),
    [
        ("", "the update resolved no database"),
        ('DB_PATH=""\n', "the update resolved no database"),
        ('DB_PATH="$REPO_ROOT/backend/data/missing.db"\n', "no database at the resolved path"),
        ('DB_PATH="$REPO_ROOT/backend/.env"\n', "could not judge every attachment row"),
    ],
    ids=["never-resolved", "resolved-empty", "file-missing", "not-a-database"],
)
def test_the_tree_stays_when_the_resolved_file_cannot_be_counted(tmp_path: Path, resolve: str, said: str) -> None:
    # The default file proves nothing: a count there must never stand in for the resolved one.
    tree = _tree(tmp_path, "DATABASE_URL=sqlite:///./data/elsewhere.db\n")
    _database(tree / "backend" / "data" / "balance.db", rows=0)

    out = _cleanup(tree, resolve=resolve)

    assert _kept(tree), out
    assert said in out


def test_the_update_resolves_db_path_once_and_before_the_clean_up_runs() -> None:
    lines = _lines()
    resolving = [i for i, line in enumerate(lines) if "DB_PATH=" in line and not line.lstrip().startswith("#")]
    assert [lines[i] for i in resolving] == [RESOLVE_LINE]
    assert resolving[0] < lines.index(CALL_LINE)


def test_a_row_naming_the_old_tree_by_an_absolute_path_keeps_it(tmp_path: Path) -> None:
    # THE CASE OF #2260. The row names the receipt by its absolute path, a shape every reader in the
    # app accepts; a count of the stored string read 0 here and deleted the only copy.
    tree = _tree(tmp_path, "OTHER=1\n")
    receipt = tree / "backend" / "storage" / "attachments" / "receipt-0.pdf"
    _database(tree / "backend" / "data" / "balance.db", [str(receipt)])

    out = _cleanup(tree)

    assert _kept(tree), out
    assert "1 receipt(s) still point at backend/storage/" in out


def test_a_row_that_only_spells_the_old_tree_does_not_keep_it(tmp_path: Path) -> None:
    # Resolved, `storage/attachments/../../data/…` is in the new tree: nothing points at the old one.
    tree = _tree(tmp_path, "OTHER=1\n")
    _database(tree / "backend" / "data" / "balance.db", ["storage/attachments/../../data/attachments/receipt-0.pdf"])

    out = _cleanup(tree)

    assert not (tree / "backend" / "storage").exists(), out
    assert "removed backend/storage/" in out


def test_a_row_the_counter_cannot_judge_keeps_the_tree(tmp_path: Path) -> None:
    tree = _tree(tmp_path, "OTHER=1\n")
    _database(tree / "backend" / "data" / "balance.db", ["storage/attachments/\x00.pdf"])

    out = _cleanup(tree)

    assert _kept(tree), out
    assert "could not judge every attachment row" in out


def test_a_counter_answer_that_is_not_one_number_keeps_the_tree(tmp_path: Path) -> None:
    # Exit 0 with two lines is no count: it is reported as doubt, not as receipts still pointing.
    tree = _tree(tmp_path, "OTHER=1\n")
    _database(tree / "backend" / "data" / "balance.db", 0)
    python = tree / "backend" / ".venv" / "bin" / "python"
    python.write_text(
        f'#!/bin/sh\ncase "$2" in *{COUNTER.name}) printf \'0\\n0\\n\'; exit 0;; esac\nexec "{sys.executable}" "$@"\n',
        encoding="utf-8",
    )

    out = _cleanup(tree)

    assert _kept(tree), out
    assert "could not judge every attachment row" in out


@pytest.mark.parametrize("missing", ["python", "counter"])
def test_without_the_backends_python_or_the_counter_the_tree_stays(tmp_path: Path, missing: str) -> None:
    tree = _tree(tmp_path, "OTHER=1\n")
    _database(tree / "backend" / "data" / "balance.db", 0)
    if missing == "python":
        (tree / "backend" / ".venv" / "bin" / "python").unlink()
    else:
        (tree / "backend" / "scripts" / COUNTER.name).unlink()

    out = _cleanup(tree)

    assert _kept(tree), out
    assert "cannot be proven unused" in out


@pytest.mark.skipif(os.geteuid() != 0, reason="only root hands a file to a uid with no name")
def test_a_database_whose_owner_root_cannot_name_keeps_the_tree(tmp_path: Path) -> None:
    # Root runs the count as the database file's owner, so the -wal and -shm a read-only open of a
    # WAL database creates are not root's; an owner it cannot name is doubt, and doubt keeps the tree.
    tree = _tree(tmp_path, "OTHER=1\n")
    db = tree / "backend" / "data" / "balance.db"
    _database(db, 0)
    os.chown(db, 59999, 59999)

    out = _cleanup(tree)

    assert _kept(tree), out
    assert "cannot name the database file's owner" in out


@pytest.mark.skipif(os.geteuid() != 0, reason="only root switches to the database file's owner")
def test_root_counts_as_the_database_files_owner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tree = _tree(tmp_path, "OTHER=1\n")
    db = tree / "backend" / "data" / "balance.db"
    _database(db, 0)
    os.chown(db, 65534, 65534)
    # A stand-in for runuser on PATH: it notes who it was asked to be and runs the rest as is.
    stub = tmp_path / "bin" / "runuser"
    stub.parent.mkdir()
    stub.write_text(f'#!/bin/sh\necho "$2" > "{tmp_path}/as"\nshift 3\nexec "$@"\n', encoding="utf-8")
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", f"{stub.parent}:{os.environ['PATH']}")

    out = _cleanup(tree)

    assert (tmp_path / "as").read_text(encoding="utf-8").strip() == "nobody"
    assert not _kept(tree), out


@pytest.mark.parametrize(
    "resolve",
    [
        'DB_PATH="$REPO_ROOT/backend/storage/balance.db"\n',
        'BALANCE_DATA_DIR="$REPO_ROOT/backend/storage/data"\nDB_PATH="$REPO_ROOT/backend/storage/data/balance.db"\n',
    ],
)
def test_a_database_or_data_folder_inside_the_old_tree_keeps_it(tmp_path: Path, resolve: str) -> None:
    # A row count of 0 must not remove the tree the database itself, or the data folder, lives in.
    tree = _tree(tmp_path, "OTHER=1\n")
    (tree / "backend" / "storage" / "data" / "attachments").mkdir(parents=True)
    _database(tree / "backend" / "storage" / "balance.db", 0)
    _database(tree / "backend" / "storage" / "data" / "balance.db", 0)

    out = _cleanup(tree, resolve)

    assert _kept(tree), out
    assert "lives inside backend/storage/" in out


@pytest.mark.parametrize(
    "resolve",
    [
        'DB_PATH="$REPO_ROOT/backend/storage/linked/balance.db"\n',
        'BALANCE_DATA_DIR="$REPO_ROOT/backend/storage/linked"\nDB_PATH="$REPO_ROOT/backend/storage/linked/balance.db"\n',
    ],
)
def test_a_database_or_data_folder_reached_through_a_link_inside_the_old_tree_keeps_it(
    tmp_path: Path, resolve: str
) -> None:
    # Resolved, the database lives elsewhere; the service opens it through the link in the old
    # tree, and removing the tree removes that link.
    (tmp_path / "tree").mkdir()
    tree = _tree(tmp_path / "tree", "OTHER=1\n")
    elsewhere = tmp_path / "elsewhere"
    (elsewhere / "attachments").mkdir(parents=True)
    _database(elsewhere / "balance.db", 0)
    (tree / "backend" / "storage" / "linked").symlink_to(elsewhere)

    out = _cleanup(tree, resolve)

    assert _kept(tree), out
    assert (tree / "backend" / "storage" / "linked" / "balance.db").is_file(), out
    assert "lives inside backend/storage/" in out


def test_a_database_reached_from_outside_through_a_link_in_the_old_tree_keeps_it(tmp_path: Path) -> None:
    # `/x -> backend/storage/linked -> /elsewhere`: neither the resolved nor the spelled database
    # path names the old tree, yet removing it removes the link the database is opened through.
    (tmp_path / "tree").mkdir()
    tree = _tree(tmp_path / "tree", "OTHER=1\n")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    _database(elsewhere / "balance.db", 0)
    (tree / "backend" / "storage" / "linked").symlink_to(elsewhere)
    (tmp_path / "x").symlink_to(tree / "backend" / "storage" / "linked")

    out = _cleanup(tree, f'DB_PATH="{tmp_path}/x/balance.db"\n')

    assert _kept(tree), out
    assert (tmp_path / "x" / "balance.db").is_file(), out
    assert "holds a link" in out


def test_an_old_tree_that_is_itself_a_link_keeps_it(tmp_path: Path) -> None:
    # A configured path spelled through the link (`REPORT_ARCHIVE_DIR=…/backend/storage/reports`)
    # shares no inode with the tree's own walk, which does not descend a link; removing the link
    # would leave that path dangling though no row points into the tree.
    (tmp_path / "tree").mkdir()
    disk = tmp_path / "disk"
    (disk / "attachments").mkdir(parents=True)
    (disk / "reports").mkdir()
    storage = tmp_path / "tree" / "backend" / "storage"
    tree = _tree(tmp_path / "tree", f"REPORT_ARCHIVE_DIR={storage}/reports\n")
    for child in sorted(storage.rglob("*"), reverse=True):
        child.rmdir() if child.is_dir() and not child.is_symlink() else child.unlink()
    storage.rmdir()
    storage.symlink_to(disk)
    _database(tree / "backend" / "data" / "balance.db", 0)

    out = _cleanup(tree)

    assert storage.is_symlink(), out
    assert (storage / "reports").is_dir(), out
    assert "is itself a link" in out


@pytest.mark.parametrize("child", ["certs", "attachments"])
def test_a_data_folder_child_linked_into_the_old_tree_keeps_it(tmp_path: Path, child: str) -> None:
    # data/certs -> backend/storage/certs: no row points there, and `rm -rf` would take the Enable
    # Banking key (or every new receipt) with the tree.
    tree = _tree(tmp_path, "OTHER=1\n")
    _database(tree / "backend" / "data" / "balance.db", 0)
    inside = tree / "backend" / "storage" / child
    inside.mkdir(exist_ok=True)
    (inside / "kept").write_bytes(b"x")
    linked = tree / "backend" / "data" / child
    if linked.is_dir():
        linked.rmdir()
    linked.symlink_to(inside)

    out = _cleanup(tree)

    assert (linked / "kept").is_file(), out
    assert "lives inside backend/storage/" in out


def _can_mount() -> bool:
    try:
        return subprocess.run(["unshare", "-rm", "true"], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


@pytest.mark.skipif(not _can_mount(), reason="needs `unshare -rm` for a private mount namespace")
def test_a_mount_point_below_the_old_tree_keeps_it(tmp_path: Path) -> None:
    # `find -type l` does not see a bind mount, and `rm -rf` descends into what is mounted there:
    # here the folder that holds the database.
    (tmp_path / "tree").mkdir()
    tree = _tree(tmp_path / "tree", "OTHER=1\n")
    disk = tmp_path / "disk"
    _database(disk / "balance.db", 0)
    _database(tree / "backend" / "data" / "balance.db", 0)
    (tree / "backend" / "storage" / "mnt").mkdir()

    out = _cleanup(
        tree, under=("unshare", "-rm"), setup=f'mount --bind "{disk}" "{tree}/backend/storage/mnt"\n'
    )

    assert (disk / "balance.db").is_file(), out
    assert _kept(tree), out
    assert "holds a mount point" in out


@pytest.mark.skipif(os.geteuid() != 0, reason="only root switches to the database file's owner")
def test_root_counts_as_the_owner_of_the_file_a_linked_database_points_at(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tree = _tree(tmp_path, "OTHER=1\n")
    real = tmp_path / "elsewhere" / "balance.db"
    _database(real, 0)
    os.chown(real, 65534, 65534)
    (tree / "backend" / "data" / "balance.db").symlink_to(real)
    stub = tmp_path / "bin" / "runuser"
    stub.parent.mkdir()
    stub.write_text(f'#!/bin/sh\necho "$2" > "{tmp_path}/as"\nshift 3\nexec "$@"\n', encoding="utf-8")
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", f"{stub.parent}:{os.environ['PATH']}")

    out = _cleanup(tree)

    assert (tmp_path / "as").read_text(encoding="utf-8").strip() == "nobody", out
    assert not _kept(tree), out


SHARED = "also reached through backend/storage/"


@pytest.mark.parametrize(
    "shape",
    [
        "key-file-link", "backups-link", "hard-link", "key-path", "archive-path", "session-path", "share-path",
        "smtp-path", "landing-path", "tls-key-path", "tls-cert-path", "tls-relative-path",
        "tls-bundle-path",
    ],
)
def test_a_file_the_app_uses_that_lies_in_the_old_tree_keeps_it(tmp_path: Path, shape: str) -> None:
    # A path compare saw only the data folder, its certs/ and attachments/ and the database: a link
    # to one file, a link deeper in the data folder, a hard link, or a `.env` path into the old
    # tree each passed, and `rm -rf` took what the app reads. The walk compares device and inode.
    tree = _tree(tmp_path, "OTHER=1\n")
    data = tree / "backend" / "data"
    storage = tree / "backend" / "storage"
    _database(data / "balance.db", 0)
    kept = storage / "kept" / "balance.pem"
    kept.parent.mkdir()
    kept.write_bytes(b"key")
    if shape == "key-file-link":
        (data / "certs").mkdir()
        (data / "certs" / "balance.pem").symlink_to(kept)
    elif shape == "backups-link":
        (data / "backups").symlink_to(kept.parent)
    elif shape == "hard-link":
        os.link(kept, data / "balance.pem")
    elif shape == "key-path":
        (tree / "backend" / ".env").write_text(f"ENABLE_BANKING_CERT_PATH={kept}\n", encoding="utf-8")
    elif shape == "archive-path":
        (tree / "backend" / ".env").write_text("REPORT_ARCHIVE_DIR=storage/kept\n", encoding="utf-8")
    elif shape == "session-path":
        (tree / "backend" / ".env").write_text(f"ENABLE_BANKING_SESSION_FILE={kept}\n", encoding="utf-8")
    elif shape == "share-path":
        (tree / "backend" / ".env").write_text("REPORT_SHARE_MOCK_DIR=storage/kept\n", encoding="utf-8")
    elif shape == "landing-path":
        (tree / "backend" / ".env").write_text("LANDING_DIST_PATH=storage/kept\n", encoding="utf-8")
    elif shape == "tls-key-path":
        (tree / "backend" / ".env").write_text(f"TLS_KEY_FILE={kept}\n", encoding="utf-8")
    elif shape == "tls-cert-path":
        # Settings -> System reads the certificate from backend/, the backend's directory.
        (tree / "backend" / ".env").write_text("TLS_CERT_FILE=storage/kept/balance.pem\n", encoding="utf-8")
    elif shape == "tls-relative-path":
        # `node server.mjs` reads its TLS files from frontend/; only there does `certs` reach the tree.
        (tree / "frontend").mkdir()
        (tree / "frontend" / "certs").symlink_to(kept.parent)
        (tree / "backend" / ".env").write_text("TLS_CA_FILE=certs/balance.pem\n", encoding="utf-8")
    elif shape == "tls-bundle-path":
        # The service runs the bundle, whose server.mjs reads them from frontend/.next/standalone/.
        (tree / "frontend" / ".next" / "standalone").mkdir(parents=True)
        (tree / "backend" / ".env").write_text(
            "TLS_KEY_FILE=../../../backend/storage/kept/balance.pem\n", encoding="utf-8"
        )
    else:
        (tree / "backend" / ".env").write_text(f"SMTP_PASS_FILE={kept}\n", encoding="utf-8")

    out = _cleanup(tree)

    assert kept.read_bytes() == b"key", out
    assert SHARED in out


def test_a_relative_tls_path_no_reader_resolves_keeps_nothing(tmp_path: Path) -> None:
    # `../storage/kept/…` lies outside the old tree from backend/, frontend/ and the bundle folder
    # alike: the path names no file the app uses, so the tree goes.
    tree = _tree(tmp_path, "TLS_KEY_FILE=../storage/kept/balance.pem\n")
    _database(tree / "backend" / "data" / "balance.db", 0)
    (tree / "backend" / "storage" / "kept").mkdir()
    (tree / "backend" / "storage" / "kept" / "balance.pem").write_bytes(b"key")

    out = _cleanup(tree)

    assert not _kept(tree), out
    assert "removed backend/storage/" in out


def test_a_env_that_is_itself_a_file_in_the_old_tree_keeps_it(tmp_path: Path) -> None:
    # backend/.env a link to backend/storage/conf/.env: `rm -rf` would take the file with SECRET_KEY.
    tree = _tree(tmp_path, "OTHER=1\n")
    _database(tree / "backend" / "data" / "balance.db", 0)
    real = tree / "backend" / "storage" / "conf" / ".env"
    real.parent.mkdir()
    env_file = tree / "backend" / ".env"
    real.write_bytes(env_file.read_bytes())
    env_file.unlink()
    env_file.symlink_to(real)

    out = _cleanup(tree)

    assert real.is_file(), out
    assert SHARED in out


def test_a_env_the_update_cannot_read_keeps_the_tree(tmp_path: Path) -> None:
    # The .env names the paths the walk compares; read as empty, it would leave them all out.
    tree = _tree(tmp_path, "OTHER=1\n")
    _database(tree / "backend" / "data" / "balance.db", 0)
    env_file = tree / "backend" / ".env"
    env_file.unlink()
    env_file.symlink_to(tree / "nowhere")

    out = _cleanup(tree)

    assert _kept(tree), out
    assert SHARED in out


def test_a_removal_that_fails_is_reported_and_does_not_end_the_update(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Under `set -e` a failing `rm -rf` outside a condition ended the run, and the real update's
    # ERR trap then rolled back an update that had succeeded.
    tree = _tree(tmp_path, "OTHER=1\n")
    _database(tree / "backend" / "data" / "balance.db", 0)
    stub = tmp_path / "bin" / "rm"
    stub.parent.mkdir()
    stub.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", f"{stub.parent}:{os.environ['PATH']}")

    out = _cleanup(tree)

    assert _kept(tree), out
    assert "could not remove all of backend/storage/" in out


def test_a_data_folder_the_walk_cannot_finish_keeps_the_tree(tmp_path: Path) -> None:
    # A link loop ends `find -L` with an error; what it did not reach may lie in the old tree.
    tree = _tree(tmp_path, "OTHER=1\n")
    data = tree / "backend" / "data"
    _database(data / "balance.db", 0)
    (data / "loop").symlink_to(data)

    out = _cleanup(tree)

    assert _kept(tree), out
    assert SHARED in out


def test_an_unused_old_tree_still_goes_after_the_walk(tmp_path: Path) -> None:
    # The control: nothing shared and a counter that says 0, so the tree goes.
    tree = _tree(tmp_path, "OTHER=1\n")
    _database(tree / "backend" / "data" / "balance.db", 0)
    (tree / "backend" / "data" / "certs").mkdir()
    (tree / "backend" / "data" / "certs" / "balance.pem").write_bytes(b"key")

    out = _cleanup(tree)

    assert not _kept(tree), out
    assert "removed backend/storage/" in out


@pytest.mark.skipif(not _can_mount(), reason="needs `unshare -rm` for a private mount namespace")
def test_a_data_folder_bind_mounted_from_inside_the_old_tree_keeps_it(tmp_path: Path) -> None:
    # The mount table names where a bind mount is mounted, never what it shows: backend/data
    # mounted FROM backend/storage/live has no mount point below the old tree.
    (tmp_path / "tree").mkdir()
    tree = _tree(tmp_path / "tree", "OTHER=1\n")
    live = tree / "backend" / "storage" / "live"
    (live / "attachments").mkdir(parents=True)
    _database(live / "balance.db", 0)

    out = _cleanup(tree, under=("unshare", "-rm"), setup=f'mount --bind "{live}" "{tree}/backend/data"\n')

    assert (live / "balance.db").is_file(), out
    assert SHARED in out


@pytest.mark.skipif(not _can_mount(), reason="needs `unshare -rm` for a private mount namespace")
def test_a_row_reaching_the_old_tree_through_a_bind_mount_outside_it_keeps_it(tmp_path: Path) -> None:
    # An older data folder (#1736) bind-mounted FROM backend/storage/old_data: the row's absolute
    # path lies outside the tree by every spelling, yet it is a file the tree holds.
    (tmp_path / "tree").mkdir()
    tree = _tree(tmp_path / "tree", "OTHER=1\n")
    old_data = tree / "backend" / "storage" / "old_data"
    old_data.mkdir()
    (old_data / "receipt.pdf").write_bytes(b"%PDF-1.4\n")
    mounted = tmp_path / "olddata"
    mounted.mkdir()
    _database(tree / "backend" / "data" / "balance.db", [str(mounted / "receipt.pdf")])

    out = _cleanup(tree, under=("unshare", "-rm"), setup=f'mount --bind "{old_data}" "{mounted}"\n')

    assert (old_data / "receipt.pdf").is_file(), out
    assert "1 receipt(s) still point at backend/storage/" in out


def _database_outside_data(tmp: Path) -> tuple[Path, Path, Path]:
    """A tree whose DATABASE_URL names a file outside data/ and outside the tree by every spelling;
    returns the tree, the database file the tree holds, and the path the app opens it by."""
    (tmp / "tree").mkdir()
    db = tmp / "srv" / "ledger.db"
    tree = _tree(tmp / "tree", f"DATABASE_URL=sqlite:///{db}\n")
    held = tree / "backend" / "storage" / "db" / "ledger.db"
    _database(held, 0)
    _database(tree / "backend" / "data" / "balance.db", 0)
    return tree, held, db


def test_a_database_outside_data_that_is_a_hard_link_into_the_old_tree_keeps_it(tmp_path: Path) -> None:
    # The database is checked by inode as well as by path: the file the app opens is the one the
    # tree holds, so removing the tree removes the live database's other name.
    tree, held, db = _database_outside_data(tmp_path)
    db.parent.mkdir()
    db.hardlink_to(held)

    out = _cleanup(tree)

    assert held.is_file(), out
    assert SHARED in out


@pytest.mark.skipif(not _can_mount(), reason="needs `unshare -rm` for a private mount namespace")
def test_a_database_outside_data_bind_mounted_from_the_old_tree_keeps_it(tmp_path: Path) -> None:
    # /srv mounted FROM backend/storage/db: the database path lies outside the tree and no mount
    # point lies below it, yet removing the tree deletes the live database.
    tree, held, db = _database_outside_data(tmp_path)
    db.parent.mkdir()

    out = _cleanup(tree, under=("unshare", "-rm"), setup=f'mount --bind "{held.parent}" "{db.parent}"\n')

    assert held.is_file(), out
    assert SHARED in out


@pytest.mark.skipif(not _can_mount(), reason="needs `unshare -rm` for a private mount namespace")
def test_a_mount_point_whose_name_has_a_blank_before_a_digit_keeps_it(tmp_path: Path) -> None:
    # The mount table writes the blank as `\040`; read with a plain `%b`, `\0401` is one octal
    # escape, so a tree under `t 1` was never matched as the prefix of its own mount point.
    (tmp_path / "t 1").mkdir()
    tree = _tree(tmp_path / "t 1", "OTHER=1\n")
    disk = tmp_path / "disk 2"
    _database(disk / "balance.db", 0)
    _database(tree / "backend" / "data" / "balance.db", 0)
    (tree / "backend" / "storage" / "m 1").mkdir()

    out = _cleanup(
        tree, under=("unshare", "-rm"), setup=f'mount --bind "{disk}" "{tree}/backend/storage/m 1"\n'
    )

    assert (disk / "balance.db").is_file(), out
    assert "holds a mount point" in out


def _certs_tree(tmp: Path) -> Path:
    """An old certs/ beside a key under data/ that the configured path names; nothing else to do."""
    tree = _tree(tmp, "")
    shutil.rmtree(tree / "backend" / "storage")
    (tree / "backend" / ".env").write_text(
        f"ENABLE_BANKING_CERT_PATH={tree}/backend/data/certs/balance.pem\n", encoding="utf-8"
    )
    (tree / "backend" / "certs").mkdir()
    (tree / "backend" / "certs" / "balance.pem").write_bytes(b"key")
    return tree


def test_an_old_certs_folder_goes_when_the_key_lives_under_data(tmp_path: Path) -> None:
    # The control: a copy of its own under data/, the configured path agrees, so certs/ goes.
    tree = _certs_tree(tmp_path)
    (tree / "backend" / "data" / "certs").mkdir()
    (tree / "backend" / "data" / "certs" / "balance.pem").write_bytes(b"key")

    out = _cleanup(tree)

    assert not (tree / "backend" / "certs").exists(), out
    assert "removed backend/certs/" in out


@pytest.mark.parametrize("shape", ["key-link", "hard-link", "folder-link"])
def test_a_key_under_data_that_is_the_old_file_keeps_certs(tmp_path: Path, shape: str) -> None:
    # data/certs/balance.pem is the file in backend/certs/ by another name: `rm -rf` would take the
    # only copy of the key, and the bank link with it.
    tree = _certs_tree(tmp_path)
    old = tree / "backend" / "certs" / "balance.pem"
    data_certs = tree / "backend" / "data" / "certs"
    if shape == "folder-link":
        data_certs.symlink_to(tree / "backend" / "certs")
    else:
        data_certs.mkdir()
        if shape == "key-link":
            (data_certs / "balance.pem").symlink_to(old)
        else:
            os.link(old, data_certs / "balance.pem")

    out = _cleanup(tree)

    assert old.read_bytes() == b"key", out
    assert "keeping backend/certs/" in out


@pytest.mark.parametrize("shape", ["dotdot-key-path", "smtp-file", "tls-key-file"])
def test_a_configured_file_in_the_old_certs_keeps_it(tmp_path: Path, shape: str) -> None:
    # A key path that passes the data/certs/ glob but climbs back into backend/certs/, or another
    # configured file kept there: the walk follows every configured path, not data/certs/ only.
    tree = _certs_tree(tmp_path)
    (tree / "backend" / "data" / "certs").mkdir()
    (tree / "backend" / "data" / "certs" / "balance.pem").write_bytes(b"own copy")
    env_file = tree / "backend" / ".env"
    kept = tree / "backend" / "certs" / "balance.pem"
    if shape == "dotdot-key-path":
        env_file.write_text(
            f"ENABLE_BANKING_CERT_PATH={tree}/backend/data/certs/../../certs/balance.pem\n", encoding="utf-8"
        )
    else:
        key = "SMTP_PASS_FILE" if shape == "smtp-file" else "TLS_KEY_FILE"
        kept = tree / "backend" / "certs" / "other.pem"
        kept.write_bytes(b"key")
        env_file.write_text(env_file.read_text(encoding="utf-8") + f"{key}={kept}\n", encoding="utf-8")

    out = _cleanup(tree)

    assert kept.read_bytes() == b"key", out
    assert "keeping backend/certs/" in out


@pytest.mark.parametrize("shape", ["key-through-link", "dotdot-through-link", "folder-is-link", "relative-hop"])
def test_a_configured_key_path_through_a_link_in_the_old_certs_keeps_it(tmp_path: Path, shape: str) -> None:
    # The inode walk sees only the file at the end of a path: a key path that runs THROUGH a link
    # in backend/certs/ (or through backend/certs/ itself being one) shares no inode with the tree,
    # and `rm -rf` would take the link and leave the configured key path dangling.
    tree = _certs_tree(tmp_path)
    secure = tmp_path / "secure"
    secure.mkdir()
    (secure / "balance.pem").write_bytes(b"key")
    old = tree / "backend" / "certs"
    data_certs = tree / "backend" / "data" / "certs"
    data_certs.mkdir()
    configured = data_certs / "balance.pem"
    if shape == "key-through-link":
        (old / "balance.pem").unlink()
        (old / "balance.pem").symlink_to(secure / "balance.pem")
        configured.symlink_to(old / "balance.pem")
    elif shape == "dotdot-through-link":
        (old / "balance.pem").unlink()
        (old / "balance.pem").symlink_to(secure / "balance.pem")
        configured.write_bytes(b"own copy")
        configured = data_certs / ".." / ".." / "certs" / "balance.pem"
        (tree / "backend" / ".env").write_text(f"ENABLE_BANKING_CERT_PATH={configured}\n", encoding="utf-8")
    elif shape == "folder-is-link":
        shutil.rmtree(old)
        old.symlink_to(secure)
        configured.symlink_to(old / "balance.pem")
    else:
        (old / "hop.pem").symlink_to(secure / "balance.pem")
        configured.symlink_to(Path("..") / ".." / "certs" / "hop.pem")

    out = _cleanup(tree)

    assert os.path.lexists(old), out
    assert Path(configured).read_bytes() == b"key", out
    assert "keeping backend/certs/" in out
    assert "link" in out


@pytest.mark.skipif(not _can_mount(), reason="needs `unshare -rm` for a private mount namespace")
def test_a_mount_point_below_the_old_certs_keeps_it(tmp_path: Path) -> None:
    # `rm -rf` descends into what is mounted there, whether or not the app uses it.
    (tmp_path / "tree").mkdir()
    tree = _certs_tree(tmp_path / "tree")
    (tree / "backend" / "data" / "certs").mkdir()
    (tree / "backend" / "data" / "certs" / "balance.pem").write_bytes(b"key")
    disk = tmp_path / "disk"
    disk.mkdir()
    (disk / "other.pem").write_bytes(b"other")
    (tree / "backend" / "certs" / "mnt").mkdir()

    out = _cleanup(
        tree, under=("unshare", "-rm"), setup=f'mount --bind "{disk}" "{tree}/backend/certs/mnt"\n'
    )

    assert (disk / "other.pem").read_bytes() == b"other", out
    assert "backend/certs/ holds a mount point" in out


def test_a_certs_removal_that_fails_is_reported_and_does_not_end_the_update(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tree = _certs_tree(tmp_path)
    (tree / "backend" / "data" / "certs").mkdir()
    (tree / "backend" / "data" / "certs" / "balance.pem").write_bytes(b"key")
    stub = tmp_path / "bin" / "rm"
    stub.parent.mkdir()
    stub.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", f"{stub.parent}:{os.environ['PATH']}")

    out = _cleanup(tree)

    assert (tree / "backend" / "certs" / "balance.pem").is_file(), out
    assert "could not remove all of backend/certs/" in out


def _failing(tmp: Path, monkeypatch: pytest.MonkeyPatch, tool: str) -> None:
    stub = tmp / "bin" / tool
    stub.parent.mkdir()
    stub.write_text("#!/bin/sh\nexit 2\n", encoding="utf-8")
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", f"{stub.parent}:{os.environ['PATH']}")


@pytest.mark.parametrize("tool", ["sort", "comm"])
def test_a_shared_file_check_that_fails_keeps_the_old_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tool: str
) -> None:
    # A sort or comm that breaks prints nothing, which read as "nothing shared": the update then
    # removed backend/storage/ while the configured key lay in it.
    (tmp_path / "tree").mkdir()
    tree = _tree(tmp_path / "tree", "OTHER=1\n")
    _database(tree / "backend" / "data" / "balance.db", 0)
    kept = tree / "backend" / "storage" / "kept" / "balance.pem"
    kept.parent.mkdir()
    kept.write_bytes(b"key")
    (tree / "backend" / ".env").write_text(f"ENABLE_BANKING_CERT_PATH={kept}\n", encoding="utf-8")
    _failing(tmp_path, monkeypatch, tool)

    out = _cleanup(tree)

    assert kept.read_bytes() == b"key", out
    assert _kept(tree), out
    assert SHARED in out


@pytest.mark.parametrize("tool", ["sort", "comm"])
def test_a_shared_file_check_that_fails_keeps_certs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tool: str
) -> None:
    (tmp_path / "tree").mkdir()
    tree = _certs_tree(tmp_path / "tree")
    (tree / "backend" / "data" / "certs").mkdir()
    (tree / "backend" / "data" / "certs" / "balance.pem").write_bytes(b"key")
    _failing(tmp_path, monkeypatch, tool)

    out = _cleanup(tree)

    assert (tree / "backend" / "certs" / "balance.pem").read_bytes() == b"key", out
    assert "keeping backend/certs/" in out
