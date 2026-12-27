"""tests/test_rotate_secret_cli.py — the rotate_secret CLI: heal, idempotency, crash safety, hygiene.

Runs against a throwaway git repo + SQLite file so the CLI's file-level .env parsing, atomic
write, sidecar backups/stash, and the git-check-ignore fail-closed guard are all exercised for
real (never touching the dev box's own .env).
"""
from __future__ import annotations

import asyncio
import errno
import os
import sqlite3
import stat
import subprocess
from datetime import datetime, tzinfo
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography.fernet import InvalidToken
from dotenv import dotenv_values
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.core import key_check
from app.core.env_lines import format_env_value
from app.core.security import TOTP_SECRET_HKDF_INFO, derive_fernet, hash_password
from app.models.auth import AuthUser
from app.services import backup_cipher
from scripts import rotate_secret
from scripts.restore_drill import run_restore_drill
from tests.schema_template import create_schema

PLACEHOLDER = "change-this-to-a-secure-random-secret-key-in-production"
TOTP_PLAINTEXT = "JBSWY3DPEHPK3PXP"


def _make_db(db_file: Path, key: str) -> None:
    async def _go() -> None:
        engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}")
        async with engine.begin() as conn:
            await conn.run_sync(create_schema)
        async with AsyncSession(engine) as db:
            db.add(
                AuthUser(
                    username="operator",
                    password_hash=hash_password("pw"),
                    totp_enabled=True,
                    totp_secret=derive_fernet(key, TOTP_SECRET_HKDF_INFO)
                    .encrypt(TOTP_PLAINTEXT.encode())
                    .decode(),
                )
            )
            await db.commit()
        await engine.dispose()

    asyncio.run(_go())


def _stored_totp_ciphertext(db_file: Path) -> str:
    async def _go() -> str:
        engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}")
        async with AsyncSession(engine) as db:
            secret = (await db.execute(select(AuthUser))).scalars().one().totp_secret
        await engine.dispose()
        assert secret is not None
        return secret

    return asyncio.run(_go())


def _decrypts_to_plaintext(db_file: Path, key: str) -> bool:
    plaintext = (
        derive_fernet(key, TOTP_SECRET_HKDF_INFO)
        .decrypt(_stored_totp_ciphertext(db_file).encode())
        .decode()
    )
    return plaintext == TOTP_PLAINTEXT


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backup_folders_in_tmp: None) -> SimpleNamespace:
    """The rotation wraps every copy in `backup_folders` again (#2081), the data folder's included."""
    (tmp_path / ".gitignore").write_text("**/.env\n**/.env.*\n!**/.env*.example\n")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    env_file = tmp_path / ".env"
    db_file = tmp_path / "balance.db"
    env_file.write_text(f"SECRET_KEY={PLACEHOLDER}\nDATABASE_URL=sqlite+aiosqlite:///{db_file}\n")
    _make_db(db_file, PLACEHOLDER)
    monkeypatch.setattr(rotate_secret, "ENV_FILE", env_file)
    monkeypatch.setattr(rotate_secret, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(rotate_secret, "DEFAULT_DATABASE_URL", f"sqlite+aiosqlite:///{db_file}")
    return SimpleNamespace(root=tmp_path, env=env_file, db=db_file)


def test_auto_heals_placeholder(repo: SimpleNamespace) -> None:
    assert rotate_secret.main(["--auto"]) == 0
    new_key = rotate_secret._read_env_value(repo.env, "SECRET_KEY")
    assert new_key and new_key != PLACEHOLDER
    assert rotate_secret.secret_key_weakness(new_key) is None  # a real key now
    # DB re-encrypted under the new key; TOTP preserved.
    assert _decrypts_to_plaintext(repo.db, new_key)
    # A .env backup was kept — in the ring beside the file since #1115 — and the stash was
    # cleaned up on success.
    ring = repo.root / ".env-backups"
    assert list(ring.glob(".env.bak.*"))
    assert not list(ring.glob(".env.newkey.*"))


def test_after_the_heal_the_newest_daily_copy_restores_under_the_new_key(
    repo: SimpleNamespace, tmp_path: Path
) -> None:
    """#2081, acceptance 6 (and 2 for the rotation's own copy): the copies on the server are
    encrypted under a key derived from SECRET_KEY, so a rotation that left them under the old one
    would leave no copy that restores. It wraps their server slot again; the chunks stay."""
    daily = repo.root / "backups" / "auto" / "balance_20261005.db"
    daily.parent.mkdir(parents=True)
    backup_cipher.snapshot(repo.db, daily, secret_key=PLACEHOLDER)

    assert rotate_secret.main(["--auto"]) == 0

    new_key = rotate_secret._read_env_value(repo.env, "SECRET_KEY")
    assert new_key and new_key != PLACEHOLDER
    with backup_cipher.opened(daily, secret_key=new_key) as plain, sqlite3.connect(plain) as con:
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    report = run_restore_drill(daily, tmp_path / "drill.json", tmp_path / "work", secret_key=new_key)
    assert (report.status, report.integrity_check) == ("ok", "ok")
    with pytest.raises(backup_cipher.CopyRefused):
        backup_cipher.decrypt_file(daily, tmp_path / "old-key.db", secret_key=PLACEHOLDER)
    [pre_rotate] = (repo.root / "backups" / "pre-rotate").iterdir()
    assert not pre_rotate.read_bytes().startswith(b"SQLite format 3")
    with backup_cipher.opened(pre_rotate, secret_key=new_key) as plain, sqlite3.connect(plain) as con:
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_the_rotation_writes_the_key_check_file_under_the_new_key(repo: SimpleNamespace) -> None:
    """MA-015: the file beside the database follows the data onto the new key, after the commit."""
    check = repo.root / "key_check.json"
    key_check.write(check, PLACEHOLDER)

    assert rotate_secret.main(["--auto"]) == 0

    new_key = rotate_secret._read_env_value(repo.env, "SECRET_KEY")
    assert new_key and new_key != PLACEHOLDER
    assert key_check.verify(check, new_key) is key_check.KeyCheck.OK
    assert key_check.verify(check, PLACEHOLDER) is key_check.KeyCheck.WRONG_KEY


def test_a_rotation_aborted_before_the_commit_leaves_the_key_check_file(
    repo: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    check = repo.root / "key_check.json"
    key_check.write(check, PLACEHOLDER)
    before = check.read_bytes()

    async def _refuse(*_a: object, **_k: object) -> None:
        raise ValueError("refused before the commit")

    monkeypatch.setattr(rotate_secret, "_run_rotation", _refuse)
    assert rotate_secret.main(["--auto"]) == 1
    assert check.read_bytes() == before


def test_a_failed_rotation_leaves_no_file_that_proves_the_old_key(
    repo: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#2708: the commit lands, the key-check write fails and so does `.env`'s. The old key stays in
    `.env`, the data is under the new one, and the file is gone: the next start must not write it
    under the old key, and writes it once the new key is back in `.env`."""
    check = repo.root / "key_check.json"
    key_check.write(check, PLACEHOLDER)

    def _fail(*_a: object, **_k: object) -> None:
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as broken:
        broken.setattr(key_check, "write", _fail)
        broken.setattr(rotate_secret, "_write_env_secret_key", _fail)
        assert rotate_secret.main(["--auto"]) == 2
    assert not check.exists()
    assert rotate_secret._read_env_value(repo.env, "SECRET_KEY") == PLACEHOLDER
    [stash] = (repo.root / ".env-backups").glob(".env.newkey.*")
    new_key = stash.read_text().strip()

    async def _start(key: str) -> key_check.KeyCheck:
        engine = create_async_engine(f"sqlite+aiosqlite:///{repo.db}")

        async def _probe() -> bool | None:
            async with AsyncSession(engine) as db:
                return await key_check.stored_values_open(db, key)

        try:
            return await key_check.ensure_at_start(check, key, _probe)
        finally:
            await engine.dispose()

    assert asyncio.run(_start(PLACEHOLDER)) is key_check.KeyCheck.MISSING
    assert not check.exists()  # the old key does not open the data: no file proves it
    assert asyncio.run(_start(new_key)) is key_check.KeyCheck.MISSING
    assert key_check.verify(check, new_key) is key_check.KeyCheck.OK


def test_a_rotation_killed_after_its_commit_leaves_no_file_for_the_old_key(
    repo: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#2708: killed between the commit and the rewrite, the old key's file would still say `ok` to
    the old key in `.env` while the data opens only under the new one. It goes before the commit."""
    check = repo.root / "key_check.json"
    key_check.write(check, PLACEHOLDER)

    def _killed(*_a: object, **_k: object) -> None:
        raise RuntimeError("killed after the commit")

    monkeypatch.setattr(rotate_secret, "_rewrite_key_check", _killed)
    assert rotate_secret.main(["--auto"]) == 2
    assert rotate_secret._read_env_value(repo.env, "SECRET_KEY") == PLACEHOLDER
    assert not _decrypts_to_plaintext_quietly(repo.db, PLACEHOLDER)
    assert not check.exists()


def test_a_key_check_file_that_cannot_be_removed_stops_the_rotation_before_its_commit(
    repo: SimpleNamespace,
) -> None:
    check = repo.root / "key_check.json"
    check.mkdir()  # not a file: unlink refuses it
    assert rotate_secret.main(["--auto"]) == 1
    assert rotate_secret._read_env_value(repo.env, "SECRET_KEY") == PLACEHOLDER
    assert _decrypts_to_plaintext(repo.db, PLACEHOLDER)  # the database was not committed
    assert check.is_dir()


def test_a_wrong_old_key_keeps_the_key_check_file_as_evidence(
    repo: SimpleNamespace, tmp_path: Path
) -> None:
    """The removal comes after `rotate()` proved the old key: a database under another key is
    refused before the file is touched, and its WRONG_KEY evidence stays."""
    other = "f0e1d2c3b4a5968778695a4b3c2d1e0ff0e1d2c3b4a5968778695a4b3c2d1e0f"
    repo.db.unlink()
    _make_db(repo.db, other)
    check = repo.root / "key_check.json"
    key_check.write(check, other)
    before = check.read_bytes()
    assert rotate_secret.main(["--auto"]) == 1
    assert check.read_bytes() == before
    assert _decrypts_to_plaintext(repo.db, other)


def test_a_failure_after_the_commit_began_keeps_the_new_keys_stash(
    repo: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A commit that lands and is then followed by an error (an engine that fails to close, an
    interrupt) must not be reported as "aborted before commit": the stash is the only copy of the
    key the data now opens under."""
    real_commit = AsyncSession.commit

    async def _lands_then_fails(self: AsyncSession) -> None:
        await real_commit(self)
        raise RuntimeError("interrupted as the commit landed")

    monkeypatch.setattr(AsyncSession, "commit", _lands_then_fails)
    assert rotate_secret.main(["--auto"]) == 2
    assert rotate_secret._read_env_value(repo.env, "SECRET_KEY") == PLACEHOLDER
    [stash] = (repo.root / ".env-backups").glob(".env.newkey.*")
    assert _decrypts_to_plaintext(repo.db, stash.read_text().strip())


SECOND = "20261108T100000Z"


@pytest.fixture
def one_second(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every rotation in the test runs in the same UTC second (#2715)."""

    class _Frozen(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> datetime:  # type: ignore[override]  # a fixed clock
            return datetime(2026, 11, 8, 10, 0, 0, tzinfo=tz)

    monkeypatch.setattr(rotate_secret, "datetime", _Frozen)


def test_a_retry_in_the_same_second_keeps_the_stash_of_a_commit_that_landed(
    repo: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, one_second: None
) -> None:
    """The retry the commit's failure asks for, run in the same second: it took the first run's stash
    name, wrote its own key over the one the data opens under and removed it as unused (#2715)."""
    real_commit = AsyncSession.commit

    async def _lands_then_fails(self: AsyncSession) -> None:
        await real_commit(self)
        raise RuntimeError("interrupted as the commit landed")

    monkeypatch.setattr(AsyncSession, "commit", _lands_then_fails)
    assert rotate_secret.main(["--auto"]) == 2
    monkeypatch.setattr(AsyncSession, "commit", real_commit)
    ring = repo.root / ".env-backups"
    first = (ring / f".env.newkey.{SECOND}").read_text()

    assert rotate_secret.main(["--auto"]) == 1  # refuses the old key: the data is already rotated
    assert [p.name for p in ring.glob(".env.newkey.*")] == [f".env.newkey.{SECOND}"]
    assert (ring / f".env.newkey.{SECOND}").read_text() == first
    assert _decrypts_to_plaintext(repo.db, first.strip())


def test_two_rotations_in_one_second_each_keep_their_own_copies(repo: SimpleNamespace, one_second: None) -> None:
    """Both succeed under names of their own: the second's copy of `.env` and its snapshot do not
    replace the first's, which hold the key the older copies still open under."""
    assert rotate_secret.main(["--auto"]) == 0
    first_key = rotate_secret._read_env_value(repo.env, "SECRET_KEY")
    assert rotate_secret.main(["--yes"]) == 0
    second_key = rotate_secret._read_env_value(repo.env, "SECRET_KEY")
    assert second_key not in {first_key, PLACEHOLDER}
    assert _decrypts_to_plaintext(repo.db, second_key or "")
    ring = repo.root / ".env-backups"
    assert sorted(p.name for p in ring.glob(".env.bak.*")) == [f".env.bak.{SECOND}", f".env.bak.{SECOND}.1"]
    assert rotate_secret._read_env_value(ring / f".env.bak.{SECOND}", "SECRET_KEY") == PLACEHOLDER
    assert rotate_secret._read_env_value(ring / f".env.bak.{SECOND}.1", "SECRET_KEY") == first_key
    snapshots = sorted(p.name for p in (repo.root / "backups" / "pre-rotate").glob("*.db"))
    assert snapshots == [f"balance_{SECOND}.1.db", f"balance_{SECOND}.db"]
    assert not list(ring.glob(".env.newkey.*"))


def test_a_stash_already_there_is_never_written_over(repo: SimpleNamespace, one_second: None) -> None:
    ring = repo.root / ".env-backups"
    ring.mkdir(mode=0o700)
    held = ring / f".env.newkey.{SECOND}"
    held.write_text("an earlier run's key\n")
    assert rotate_secret.main(["--auto"]) == 0
    assert held.read_text() == "an earlier run's key\n"
    assert rotate_secret._read_env_value(ring / f".env.bak.{SECOND}.1", "SECRET_KEY") == PLACEHOLDER
    assert not (ring / f".env.bak.{SECOND}").exists()  # the stash's stamp was given up whole


def test_a_run_after_the_prune_takes_a_name_past_the_highest_in_the_second(
    repo: SimpleNamespace, one_second: None
) -> None:
    """The prune keeps the newest two by name: `<stamp>` freed by it is never taken again, or the
    run's own copy of `.env` would be the one its prune removes."""
    ring = repo.root / ".env-backups"
    ring.mkdir(mode=0o700)
    for n in (1, 2):
        (ring / f".env.bak.{SECOND}.{n}").write_text(f"SECRET_KEY=earlier{n}\n")
    assert rotate_secret.main(["--auto"]) == 0
    assert sorted(p.name for p in ring.glob(".env.bak.*")) == [f".env.bak.{SECOND}.2", f".env.bak.{SECOND}.3"]
    assert rotate_secret._read_env_value(ring / f".env.bak.{SECOND}.3", "SECRET_KEY") == PLACEHOLDER


def test_the_used_index_reads_only_this_seconds_names() -> None:
    names = [".env.bak.S", ".env.bak.S.4", ".env.bak.S.x", ".env.bak.S1.9", ".env.bak.T.7", ".env.newkey.S.8"]
    assert rotate_secret._used_index(names, ".env.bak.", "S") == 4
    assert rotate_secret._used_index([], ".env.bak.", "S") == -1
    assert rotate_secret._used_index(["db_S.db", "db_S.3.db", "db_S.3.db.tmp"], "db_", "S", ".db") == 3


def test_no_free_name_in_the_second_refuses_with_nothing_written(
    repo: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, one_second: None
) -> None:
    monkeypatch.setattr(rotate_secret, "STAMP_TRIES", 2)
    ring = repo.root / ".env-backups"
    ring.mkdir(mode=0o700)
    (ring / f".env.newkey.{SECOND}").write_text("a\n")
    (ring / f".env.bak.{SECOND}.1").write_text("b\n")
    env_before = repo.env.read_bytes()
    with pytest.raises(SystemExit, match="Refusing to rotate"):
        rotate_secret.main(["--auto"])
    assert repo.env.read_bytes() == env_before
    assert sorted(p.name for p in ring.iterdir()) == [f".env.bak.{SECOND}.1", f".env.newkey.{SECOND}"]
    assert not (repo.root / "backups" / "pre-rotate").exists()
    assert _decrypts_to_plaintext(repo.db, PLACEHOLDER)


def test_create_refuses_a_name_that_exists_and_leaves_no_partial(tmp_path: Path) -> None:
    target = tmp_path / ".env.newkey.x"
    target.write_text("kept\n")
    with pytest.raises(FileExistsError):
        rotate_secret._create_0600(target, "other\n")
    assert target.read_text() == "kept\n"
    assert [p.name for p in tmp_path.iterdir()] == [".env.newkey.x"]
    fresh = tmp_path / ".env.newkey.y"
    rotate_secret._create_0600(fresh, "new\n")
    assert fresh.read_text() == "new\n"
    assert fresh.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("number", ["\u00b2", "\u0663", "1\u00b2", "\uff11"])
def test_a_number_in_other_digits_is_refused_not_parsed(number: str) -> None:
    """`isdigit` takes a superscript, an Arabic-Indic or a full-width digit, and `int` then raised or
    read it as a number (#2719): the name is refused with a plain message instead."""
    with pytest.raises(SystemExit, match="digits 0-9"):
        rotate_secret._used_index([f".env.bak.S.{number}"], ".env.bak.", "S")
    with pytest.raises(SystemExit, match="digits 0-9"):
        rotate_secret._used_index([f"db_S.{number}.db"], "db_", "S", ".db")


@pytest.mark.parametrize("family", [".env.bak.", ".env.newkey."])
def test_a_ring_name_in_other_digits_stops_the_rotation_with_nothing_written(
    repo: SimpleNamespace, one_second: None, family: str
) -> None:
    ring = repo.root / ".env-backups"
    ring.mkdir(mode=0o700)
    odd = ring / f"{family}{SECOND}.\u00b2"
    odd.write_text("SECRET_KEY=earlier\n")
    env_before = repo.env.read_bytes()
    with pytest.raises(SystemExit, match="Refusing to rotate: .*digits 0-9"):
        rotate_secret.main(["--auto"])
    assert repo.env.read_bytes() == env_before
    assert [p.name for p in ring.iterdir()] == [odd.name]
    assert not (repo.root / "backups" / "pre-rotate").exists()
    assert _decrypts_to_plaintext(repo.db, PLACEHOLDER)


def _fail_folder_sync(monkeypatch: pytest.MonkeyPatch) -> None:
    real_fsync = os.fsync

    def _fsync(fd: int) -> None:
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            raise OSError(errno.EIO, "Input/output error")
        real_fsync(fd)

    monkeypatch.setattr(os, "fsync", _fsync)


def test_a_failed_folder_sync_removes_this_runs_stash_and_copy(
    repo: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, one_second: None
) -> None:
    """Before #2719 the unused stash and copy of `.env` stayed behind a traceback."""
    _fail_folder_sync(monkeypatch)
    env_before = repo.env.read_bytes()
    with pytest.raises(SystemExit, match="could not be synced") as refused:
        rotate_secret.main(["--auto"])
    assert f".env.newkey.{SECOND}, .env.bak.{SECOND}" in str(refused.value)
    ring = repo.root / ".env-backups"
    assert list(ring.iterdir()) == []
    assert repo.env.read_bytes() == env_before
    assert not (repo.root / "backups" / "pre-rotate").exists()
    assert _decrypts_to_plaintext(repo.db, PLACEHOLDER)


def test_a_failed_folder_sync_names_what_it_could_not_remove(
    repo: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, one_second: None
) -> None:
    _fail_folder_sync(monkeypatch)
    real_unlink = Path.unlink

    def _unlink(self: Path, missing_ok: bool = False) -> None:
        if self.name.startswith(".env.newkey."):
            raise PermissionError(errno.EACCES, "Permission denied")
        real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", _unlink)
    with pytest.raises(SystemExit, match="Remove by hand") as refused:
        rotate_secret.main(["--auto"])
    ring = repo.root / ".env-backups"
    assert str(ring / f".env.newkey.{SECOND}") in str(refused.value)
    assert str(ring / f".env.bak.{SECOND}") not in str(refused.value)
    assert [p.name for p in ring.iterdir()] == [f".env.newkey.{SECOND}"]


def _decrypts_to_plaintext_quietly(db_file: Path, key: str) -> bool:
    try:
        return _decrypts_to_plaintext(db_file, key)
    except InvalidToken:
        return False


def test_auto_is_noop_on_a_real_key(repo: SimpleNamespace) -> None:
    real = "9c1f4a7e2d5b8036f1a4c7e0b3d6598a2f5c8e1b4d7a0396c2e5f8b1d4a7c0e3f"
    repo.env.write_text(f"SECRET_KEY={real}\nDATABASE_URL=sqlite+aiosqlite:///{repo.db}\n")
    assert rotate_secret.main(["--auto"]) == 0
    assert rotate_secret._read_env_value(repo.env, "SECRET_KEY") == real
    assert not list(repo.root.glob(".env.bak.*"))
    assert not list(repo.root.glob(".env.newkey.*"))


def test_crash_after_commit_recovers_from_stash(
    repo: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Simulate a crash between the DB commit and the .env write.
    def _boom(*_a: object, **_k: object) -> None:
        raise OSError("disk full during .env write")

    monkeypatch.setattr(rotate_secret, "_write_env_secret_key", _boom)

    assert rotate_secret.main(["--auto"]) == 2
    # .env still holds the OLD key (write failed); the DB is already on the NEW key.
    assert rotate_secret._read_env_value(repo.env, "SECRET_KEY") == PLACEHOLDER
    stashes = list((repo.root / ".env-backups").glob(".env.newkey.*"))
    assert len(stashes) == 1
    new_key = stashes[0].read_text().strip()
    assert rotate_secret.secret_key_weakness(new_key) is None
    # RECOVER by applying the stashed key — never by restoring the DB.
    assert _decrypts_to_plaintext(repo.db, new_key)


def test_refuses_when_stash_not_gitignored(repo: SimpleNamespace) -> None:
    # A .gitignore that does NOT cover the sidecars must make the CLI fail closed.
    (repo.root / ".gitignore").write_text("# nothing ignored\n")
    with pytest.raises(SystemExit):
        rotate_secret.main(["--auto"])
    # Nothing was changed: .env untouched, DB still under the placeholder key.
    assert rotate_secret._read_env_value(repo.env, "SECRET_KEY") == PLACEHOLDER
    assert _decrypts_to_plaintext(repo.db, PLACEHOLDER)


# #1998 — the rotation writes `.env` as the settings route does since #1739.


def test_the_new_key_leaves_a_character_splitlines_breaks_on_inside_its_line(tmp_path: Path) -> None:
    """The rotation read `.env` with `splitlines()` and joined it with `\\n`: a U+2028 inside a value
    became a line break, and what followed it a setting of its own."""
    env = tmp_path / ".env"
    env.write_text('SMTP_FROM="Balance\u2028ADMIN_TOKEN=x"\nSECRET_KEY=old\nNOTE=a\x1cb\n', encoding="utf-8")

    rotate_secret._write_env_secret_key(env, "f" * 64)

    assert env.read_text(encoding="utf-8") == (
        'SMTP_FROM="Balance\u2028ADMIN_TOKEN=x"\nSECRET_KEY=' + "f" * 64 + "\nNOTE=a\x1cb\n"
    )


def test_the_key_is_read_from_the_line_the_reader_reads(tmp_path: Path) -> None:
    """A `SECRET_KEY=` after a U+2028 is inside another value's line: the app does not read it as the
    key, and neither may the rotation."""
    env = tmp_path / ".env"
    env.write_text('SMTP_FROM="x\u2028SECRET_KEY=fake"\nSECRET_KEY=real\n', encoding="utf-8")
    assert rotate_secret._read_env_value(env, "SECRET_KEY") == "real"


def test_a_key_on_two_lines_is_read_from_the_last_as_the_app_reads_it(tmp_path: Path) -> None:
    """#2114, item 8: the rotation took the first `SECRET_KEY=` line and the app the last, so with
    two differing lines it decrypted with a key the app does not use and aborted."""
    env = tmp_path / ".env"
    env.write_text('SECRET_KEY=a\nDATABASE_URL=sqlite:///x.db\nSECRET_KEY="b"\n', encoding="utf-8")
    assert rotate_secret._read_env_value(env, "SECRET_KEY") == "b"
    assert rotate_secret._read_env_value(env, "SECRET_KEY") == dotenv_values(env)["SECRET_KEY"]


# #2155, item 1 — the rotation reads `.env` through the parser the app reads it with.

_AWKWARD = 'p#ss "q" \\\\'


@pytest.mark.parametrize(
    ("text", "key", "expected"),
    [
        ("export DATABASE_URL=sqlite:///x.db\n", "DATABASE_URL", "sqlite:///x.db"),
        ('SECRET_KEY="a\\\\b"\n', "SECRET_KEY", "a\\b"),
        ('SECRET_KEY="a \\"b\\""\n', "SECRET_KEY", 'a "b"'),
        ("SECRET_KEY = spaced\n", "SECRET_KEY", "spaced"),
        ("SECRET_KEY=bare # a note\n", "SECRET_KEY", "bare"),
        (f"SECRET_KEY={format_env_value(_AWKWARD)}\n", "SECRET_KEY", _AWKWARD),
    ],
    ids=["export", "backslash", "quote", "spaces around =", "inline comment", "format_env_value"],
)
def test_a_value_is_read_as_the_app_reads_it(tmp_path: Path, text: str, key: str, expected: str) -> None:
    """A hand-edited `export DATABASE_URL=` was skipped and the rotation re-encrypted the default
    database instead of the app's; a quoted value kept the backslashes `format_env_value` escapes."""
    env = tmp_path / ".env"
    env.write_text(text, encoding="utf-8")
    assert rotate_secret._read_env_value(env, key) == expected
    assert dotenv_values(env, interpolate=False)[key] == expected


@pytest.mark.parametrize("second", ["export SECRET_KEY=b", "SECRET_KEY = b", "  export   SECRET_KEY=b"])
def test_the_new_key_replaces_every_line_the_app_reads_as_the_key(tmp_path: Path, second: str) -> None:
    """The reader now takes a key from the line the app takes it from, so the writer replaces that line
    too: a rotation that decrypted with `b` and wrote the new key over `a` alone left the app on `b`,
    the database on the new key."""
    env = tmp_path / ".env"
    env.write_text(f"SECRET_KEY=a\nNOTE=x\n{second}\n# SECRET_KEY=commented\n", encoding="utf-8")
    assert dotenv_values(env, interpolate=False)["SECRET_KEY"] == "b"

    rotate_secret._write_env_secret_key(env, "f" * 64)

    assert dotenv_values(env, interpolate=False)["SECRET_KEY"] == "f" * 64
    assert rotate_secret._read_env_value(env, "SECRET_KEY") == "f" * 64
    assert env.read_text(encoding="utf-8") == (
        f"SECRET_KEY={'f' * 64}\nNOTE=x\nSECRET_KEY={'f' * 64}\n# SECRET_KEY=commented\n"
    )
