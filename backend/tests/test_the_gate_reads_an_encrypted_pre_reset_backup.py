"""The categorisation gate reads its pinned pre-reset backup once that copy is encrypted (#2081).

The full gate measures the engine against the corrections a pre-reset backup in `backups/manual`
still carries, pinned by name and by the fingerprint of its bytes. The first start after #2081
encrypts that copy in place, and the gate opened it as SQLite and hashed the ciphertext: red on a
database error, or NOT RUN on a fingerprint that moved. It now reads the copy opened with the
installation's key, so the rows and the fingerprint are those of the bytes the copy was made of.
"""

from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path

from app.services import backup_cipher

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import measure_categorisation as gate  # noqa: E402 — the scripts directory is put on the path first


def test_an_encrypted_backup_gives_the_same_rows_and_fingerprint_as_before(tmp_path: Path) -> None:
    backup = tmp_path / "manual" / "balance.db.pre-reset-all.20260922_045414.bak"
    backup.parent.mkdir()
    with sqlite3.connect(backup) as con:
        con.execute("CREATE TABLE transactions (id TEXT, category_id TEXT, is_manual_override INTEGER)")
        con.executemany("INSERT INTO transactions VALUES (?, ?, ?)", [("t1", "cat_dining", 1), ("t2", "cat_rent", 0)])
    before = (gate.load_corrections_truth(backup), gate.fingerprint([str(backup)]))

    sealed = backup_cipher.seal_plain_copies(
        tmp_path / "manual", secret_key=os.environ["SECRET_KEY"], recovery_public=None
    )

    assert sealed == [backup] and backup_cipher.is_encrypted(backup)
    assert before[0] == {"t1": "cat_dining"}
    assert (gate.load_corrections_truth(backup), gate.fingerprint([str(backup)])) == before
    assert sorted(p.name for p in backup.parent.iterdir()) == [backup.name], "the opened copy is gone"
