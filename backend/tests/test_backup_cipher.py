"""The format of an encrypted database copy (#2081): what opens it, what does not, and what it leaves.

A copy holds a random data key twice, under the server's key and under the recovery key's public
half, and the database in AES-GCM chunks numbered and closed by a last-chunk flag. These read the
module directly, with chunks of a few bytes so one small file spans many of them.
"""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

import pytest

from app.services import backup_cipher as bc

KEY = os.environ["SECRET_KEY"]  # the suite's own (conftest)
OTHER_KEY = KEY[::-1]
BODY = bytes(range(256)) * 5


@pytest.fixture(autouse=True)
def _small_chunks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bc, "CHUNK", 100)


def _copy(tmp_path: Path, *, recovery: bytes | None = None, body: bytes = BODY) -> Path:
    source = tmp_path / "source.bin"
    source.write_bytes(body)
    copy = tmp_path / "copy.db"
    bc.encrypt_file(source, copy, secret_key=KEY, recovery_public=recovery)
    return copy


def _decrypt(copy: Path, **key: str) -> bytes:
    out = copy.with_name("out.bin")
    out.unlink(missing_ok=True)
    bc.decrypt_file(copy, out, **key)
    try:
        return out.read_bytes()
    finally:
        out.unlink()


def _body_offset(copy: Path) -> int:
    raw = copy.read_bytes()
    return len(bc.MAGIC) + 4 + int.from_bytes(raw[len(bc.MAGIC) : len(bc.MAGIC) + 4], "big")


def test_a_copy_is_not_sqlite_and_the_server_key_gives_the_bytes_back(tmp_path: Path) -> None:
    copy = _copy(tmp_path)

    raw = copy.read_bytes()
    assert raw.startswith(bc.MAGIC) and not raw.startswith(bc.SQLITE_MAGIC)
    assert BODY[:64] not in raw
    assert copy.stat().st_mode & 0o777 == 0o600
    assert _decrypt(copy, secret_key=KEY) == BODY


def test_an_empty_file_is_a_copy_of_nothing(tmp_path: Path) -> None:
    assert _decrypt(_copy(tmp_path, body=b""), secret_key=KEY) == b""


def test_another_server_key_opens_nothing_and_leaves_no_file(tmp_path: Path) -> None:
    copy = _copy(tmp_path)

    with pytest.raises(bc.CopyRefused):
        bc.decrypt_file(copy, tmp_path / "out.bin", secret_key=OTHER_KEY)
    assert not (tmp_path / "out.bin").exists()


def test_the_recovery_key_opens_it_and_says_which_secret_key_it_was_made_under(tmp_path: Path) -> None:
    text, public = bc.new_recovery_key()
    copy = _copy(tmp_path, recovery=public)

    out = tmp_path / "out.bin"
    assert bc.decrypt_file(copy, out, recovery_key=text.lower().replace("-", " ")) == KEY
    assert out.read_bytes() == BODY
    other, _ = bc.new_recovery_key()
    with pytest.raises(bc.CopyRefused):
        bc.decrypt_file(copy, tmp_path / "other.bin", recovery_key=other)
    with pytest.raises(bc.CopyRefused):
        bc.decrypt_file(copy, tmp_path / "junk.bin", recovery_key="not a key")
    assert not (tmp_path / "other.bin").exists() and not (tmp_path / "junk.bin").exists()


def test_without_a_recovery_key_a_copy_has_the_server_slot_only(tmp_path: Path) -> None:
    text, _ = bc.new_recovery_key()
    copy = _copy(tmp_path)

    with pytest.raises(bc.CopyRefused, match="no recovery slot"):
        bc.decrypt_file(copy, tmp_path / "out.bin", recovery_key=text)


@pytest.mark.parametrize(
    "damage",
    ["flip-a-byte", "cut-at-a-chunk", "cut-mid-chunk", "swap-two-chunks", "drop-the-body", "add-a-chunk"],
)
def test_a_changed_or_shortened_copy_does_not_open(tmp_path: Path, damage: str) -> None:
    copy = _copy(tmp_path)
    raw = bytearray(copy.read_bytes())
    start, block = _body_offset(copy), 100 + 16
    chunks = [bytes(raw[i : i + block]) for i in range(start, len(raw), block)]
    head = bytes(raw[:start])
    if damage == "flip-a-byte":
        raw[start + 5] ^= 1
        changed = bytes(raw)
    elif damage == "cut-at-a-chunk":
        changed = head + b"".join(chunks[:-1])
    elif damage == "cut-mid-chunk":
        changed = bytes(raw[:-7])
    elif damage == "swap-two-chunks":
        changed = head + chunks[1] + chunks[0] + b"".join(chunks[2:])
    elif damage == "drop-the-body":
        changed = head
    else:
        changed = bytes(raw) + chunks[0]
    copy.write_bytes(changed)

    with pytest.raises(bc.CopyRefused):
        bc.decrypt_file(copy, tmp_path / "out.bin", secret_key=KEY)
    assert not (tmp_path / "out.bin").exists()


def test_a_rotation_wraps_the_server_slot_again_and_leaves_the_chunks(tmp_path: Path) -> None:
    text, public = bc.new_recovery_key()
    copy = _copy(tmp_path, recovery=public)
    os.utime(copy, (1_700_000_000, 1_700_000_000))
    body = copy.read_bytes()[_body_offset(copy) :]

    assert bc.rewrap_server_slot(copy, KEY, OTHER_KEY) is True

    assert copy.read_bytes()[_body_offset(copy) :] == body
    assert copy.stat().st_mtime == 1_700_000_000
    assert _decrypt(copy, secret_key=OTHER_KEY) == BODY
    with pytest.raises(bc.CopyRefused):
        bc.decrypt_file(copy, tmp_path / "out.bin", secret_key=KEY)
    assert bc.decrypt_file(copy, tmp_path / "rec.bin", recovery_key=text) == KEY
    assert bc.rewrap_server_slot(copy, KEY, OTHER_KEY) is False


@pytest.mark.parametrize("euid", [0, 1000])
def test_a_rotation_run_as_root_leaves_each_copy_to_its_owner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, euid: int
) -> None:
    """#2163, item 2: the installer and the documented command run `rotate_secret` as root, and the
    rotation rewrites every copy. Each came back root's and 0600, so the drill and the off-site copy,
    run as the service user, could open none. As root the new file takes the replaced one's owner."""
    copy = _copy(tmp_path)
    owner = copy.stat()
    chowned: list[tuple[str, int, int]] = []
    monkeypatch.setattr(bc.os, "geteuid", lambda: euid)
    monkeypatch.setattr(bc.os, "chown", lambda path, uid, gid: chowned.append((Path(path).name, uid, gid)))

    assert bc.rewrap_server_slot(copy, KEY, OTHER_KEY) is True

    if euid == 0:
        [(name, uid, gid)] = chowned
        assert name.startswith(".copy.db.") and name.endswith(".part")
        assert (uid, gid) == (owner.st_uid, owner.st_gid)
    else:
        assert chowned == []
    assert _decrypt(copy, secret_key=OTHER_KEY) == BODY


def test_a_rotation_refuses_a_copy_neither_key_opens(tmp_path: Path) -> None:
    copy = _copy(tmp_path)

    with pytest.raises(bc.CopyRefused):
        bc.rewrap_server_slot(copy, OTHER_KEY, "a third key that is long enough 0123456789")


def test_the_off_site_copy_has_the_recovery_slot_only(tmp_path: Path) -> None:
    text, public = bc.new_recovery_key()
    away = tmp_path / "away.db"

    bc.offsite_copy(_copy(tmp_path, recovery=public), away)

    with pytest.raises(bc.CopyRefused, match="no slot this server can open"):
        bc.decrypt_file(away, tmp_path / "out.bin", secret_key=KEY)
    assert bc.decrypt_file(away, tmp_path / "rec.bin", recovery_key=text) == KEY
    assert (tmp_path / "rec.bin").read_bytes() == BODY


def test_no_off_site_copy_is_made_without_a_recovery_slot(tmp_path: Path) -> None:
    plain = tmp_path / "plain.db"
    plain.write_bytes(bc.SQLITE_MAGIC + b"rest")

    for copy in (_copy(tmp_path), plain):
        with pytest.raises(bc.CopyRefused):
            bc.offsite_copy(copy, tmp_path / "away.db")
        assert not (tmp_path / "away.db").exists()


def _database(path: Path, *, wal: bool = False) -> sqlite3.Connection:
    con = sqlite3.connect(path)
    if wal:
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA wal_autocheckpoint=0")
    con.execute("CREATE TABLE ledger (state TEXT)")
    con.execute("INSERT INTO ledger VALUES ('the newest write')")
    con.commit()
    return con


def _state(path: Path) -> list[tuple[str]]:
    with sqlite3.connect(path) as con:
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        return con.execute("SELECT state FROM ledger").fetchall()


def test_a_snapshot_holds_what_is_still_in_the_log_and_leaves_no_plaintext(tmp_path: Path) -> None:
    live_path = tmp_path / "balance.db"
    live = _database(live_path, wal=True)
    folder = tmp_path / "backups"
    folder.mkdir()
    try:
        bc.snapshot(live_path, folder / "copy.db", secret_key=KEY)
    finally:
        live.close()

    assert [p.name for p in folder.iterdir()] == ["copy.db"]
    with bc.opened(folder / "copy.db", secret_key=KEY) as plain:
        assert plain.parent == folder and plain.name.startswith(".") and plain.stat().st_mode & 0o777 == 0o600
        assert _state(plain) == [("the newest write",)]
    assert [p.name for p in folder.iterdir()] == ["copy.db"]


def test_the_recovery_slot_follows_the_database_s_setting(tmp_path: Path) -> None:
    text, public = bc.new_recovery_key()
    live_path = tmp_path / "balance.db"
    _database(live_path).close()
    assert bc.recovery_public_key(live_path) is None
    with sqlite3.connect(live_path) as con:
        con.execute("CREATE TABLE app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        con.execute(
            "INSERT INTO app_settings VALUES (?, ?)",
            (bc.RECOVERY_KEY_SETTING, json.dumps({"public": bc._b64(public), "since": "2026-10-06T00:00:00+00:00"})),
        )

    assert bc.recovery_public_key(live_path) == public
    bc.snapshot(live_path, tmp_path / "copy.db", secret_key=KEY)
    assert bc.decrypt_file(tmp_path / "copy.db", tmp_path / "rec.db", recovery_key=text) == KEY
    assert _state(tmp_path / "rec.db") == [("the newest write",)]

    with sqlite3.connect(live_path) as con:
        con.execute("UPDATE app_settings SET value = 'not json'")
    assert bc.recovery_public_key(live_path) is None


def test_plain_copies_are_encrypted_in_place_with_their_name_and_date(tmp_path: Path) -> None:
    folder = tmp_path / "backups"
    (folder / "auto").mkdir(parents=True)
    copy = folder / "auto" / "balance_20261001.db"
    _database(copy).close()
    os.utime(copy, (1_700_000_000, 1_700_000_000))
    # The restore helper's safety copy after a stop that was not clean: the newest write is in the log.
    crashed = folder / "pre-restore" / "balance_20261002T000000Z.db"
    crashed.parent.mkdir()
    live_path = tmp_path / "balance.db"
    held = _database(live_path, wal=True)
    try:
        for side in ("", "-wal", "-shm"):
            Path(f"{crashed}{side}").write_bytes(Path(f"{live_path}{side}").read_bytes())
    finally:
        held.close()
    assert Path(f"{crashed}-wal").stat().st_size > 0
    ledger = folder / "manual" / "run.json"
    ledger.parent.mkdir()
    ledger.write_text("{}")

    sealed = bc.seal_plain_copies(folder, secret_key=KEY, recovery_public=None)

    assert sorted(sealed) == sorted([copy, crashed])
    assert copy.stat().st_mtime == 1_700_000_000
    for path in (copy, crashed):
        assert bc.is_encrypted(path)
        with bc.opened(path, secret_key=KEY) as plain:
            assert _state(plain) == [("the newest write",)]
    assert not Path(f"{crashed}-wal").exists() and not Path(f"{crashed}-shm").exists()
    assert ledger.read_text() == "{}"
    assert bc.seal_plain_copies(folder, secret_key=KEY, recovery_public=None) == []


def test_what_an_interrupted_copy_left_is_wiped(tmp_path: Path) -> None:
    folder = tmp_path / "backups"
    (folder / "auto").mkdir(parents=True)
    left = [
        folder / "auto" / ".balance_20261006.db.0a1b2c3d.plain",
        folder / "auto" / ".balance_20261006.db.0a1b2c3d.part",
        folder / ".balance-restore-drill-x.plain",
    ]
    left[0].write_bytes(bc.SQLITE_MAGIC)
    left[1].write_bytes(b"half")
    left[2].mkdir()
    (left[2] / "backup.db").write_bytes(bc.SQLITE_MAGIC)
    kept = [folder / "auto" / "balance_20261006.db", folder / ".offsite_last_run.json"]
    for path in kept:
        path.write_bytes(b"kept")

    assert sorted(bc.wipe_unfinished(folder)) == sorted(left)

    assert not any(path.exists() for path in left)
    assert all(path.read_bytes() == b"kept" for path in kept)


@pytest.mark.parametrize(
    ("field", "value"),
    [("chunk", 1 << 40), ("chunk", -1), ("prefix", "AAAA"), ("server", "not a slot")],
    ids=["a-huge-chunk", "a-negative-chunk", "a-short-prefix", "a-broken-slot"],
)
def test_a_header_that_lies_is_refused_before_a_byte_is_read(tmp_path: Path, field: str, value: object) -> None:
    """The header is not under the chunks' tag, so what it says is checked before it is used: a
    chunk size that would read the whole file at once, or a prefix no nonce can be made of."""
    copy = _copy(tmp_path)
    with copy.open("rb") as handle:
        header = bc._read_header(handle)
        body = handle.read()
    header[field] = value
    copy.write_bytes(bc._header_bytes(header) + body)

    with pytest.raises(bc.CopyRefused):
        bc.decrypt_file(copy, tmp_path / "out.bin", secret_key=KEY)
    assert not (tmp_path / "out.bin").exists()


# ── Part B (#2081): the recovery key added later, and the key a copy was made under ─────────────


def test_the_server_slot_names_the_key_the_copy_was_made_under_after_a_rotation(tmp_path: Path) -> None:
    """A copy holds the database as it was made, its columns under that day's key; a rotation wraps
    the slot again, and a restore after it needs that key to bring the columns onto the new one."""
    copy = _copy(tmp_path)
    assert bc.decrypt_file(copy, tmp_path / "before.bin", secret_key=KEY) == KEY

    bc.rewrap_server_slot(copy, KEY, OTHER_KEY)

    assert bc.decrypt_file(copy, tmp_path / "after.bin", secret_key=OTHER_KEY) == KEY


def test_a_recovery_slot_is_added_through_the_server_slot_and_replaced_by_a_new_key(tmp_path: Path) -> None:
    copy = _copy(tmp_path)
    os.utime(copy, (1_700_000_000, 1_700_000_000))
    body = copy.read_bytes()[_body_offset(copy) :]
    first, first_public = bc.new_recovery_key()

    assert bc.set_recovery_slot(copy, KEY, first_public) is True

    assert copy.read_bytes()[_body_offset(copy) :] == body
    assert copy.stat().st_mtime == 1_700_000_000
    assert bc.decrypt_file(copy, tmp_path / "first.bin", recovery_key=first) == KEY
    assert (tmp_path / "first.bin").read_bytes() == BODY
    assert bc.set_recovery_slot(copy, KEY, first_public) is False

    second, second_public = bc.new_recovery_key()
    assert bc.set_recovery_slot(copy, KEY, second_public) is True

    assert bc.decrypt_file(copy, tmp_path / "second.bin", recovery_key=second) == KEY
    with pytest.raises(bc.CopyRefused):
        bc.decrypt_file(copy, tmp_path / "old.bin", recovery_key=first)
    assert _decrypt(copy, secret_key=KEY) == BODY


def test_a_recovery_slot_added_after_a_rotation_carries_the_key_the_copy_was_made_under(tmp_path: Path) -> None:
    copy = _copy(tmp_path)
    bc.rewrap_server_slot(copy, KEY, OTHER_KEY)
    text, public = bc.new_recovery_key()

    bc.set_recovery_slot(copy, OTHER_KEY, public)

    assert bc.decrypt_file(copy, tmp_path / "rec.bin", recovery_key=text) == KEY


def test_no_recovery_slot_is_added_to_a_copy_the_server_cannot_open(tmp_path: Path) -> None:
    copy = _copy(tmp_path)
    before = copy.read_bytes()
    _, public = bc.new_recovery_key()

    with pytest.raises(bc.CopyRefused):
        bc.set_recovery_slot(copy, OTHER_KEY, public)

    assert copy.read_bytes() == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["copy.db", "source.bin"]
