"""The owner's test of #2081 (acceptance 10): a copy restored on a new machine, with only the file
and the recovery key.

Instance A, with SECRET_KEY a, makes a daily copy. Then A's `.env` and data folder are wiped. A
fresh instance B, with another SECRET_KEY, restores the copy with nothing but the file and the
recovery key. Then the database passes `PRAGMA integrity_check`, every table holds as many rows as
on A, a code from A's authenticator is accepted on B, and A's notification channel reads on B.
With a wrong recovery key, or none, B refuses and nothing changes. Measured twice: through the
command in `backend/scripts/` and through the restore under Settings → System (acceptance 9).
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import secrets
import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pyotp
import pytest
from httpx import AsyncClient, Response
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from app import main
from app.api.v1.endpoints import system as system_endpoint
from app.core import security
from app.core.config import Settings
from app.core.security import NOTIFICATION_CHANNEL_HKDF_INFO, TOTP_SECRET_HKDF_INFO, derive_fernet
from app.core.sql_functions import register_unicode_lower
from app.models.app_setting import AppSetting
from app.models.auth import AuthUser
from app.models.notification_channel import NotificationChannel
from app.services import backup_cipher, backup_health, notification_channels
from scripts import restore_with_recovery_key as restore_cli
from tests.schema_template import create_schema
from tests.test_engine import _account, _txn

pytestmark = pytest.mark.usefixtures("backup_folders_in_tmp")

AUTHENTICATOR = pyotp.random_base32()
CHANNEL = "gotifys://gotify.example/balance-of-a"


def _instance(root: Path, secret_key: str) -> Path:
    """A fresh installation: an `.env` with its own SECRET_KEY, a database at this code's schema."""
    (root / "data").mkdir(parents=True)
    env = root / ".env"
    env.write_text(f"SECRET_KEY={secret_key}\n")
    env.chmod(0o600)
    database = root / "data" / "balance.db"
    engine = create_engine(f"sqlite:///{database}")
    event.listen(engine, "connect", lambda con, _record: register_unicode_lower(con))
    create_schema(engine)
    with engine.begin() as con:
        con.exec_driver_sql("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        con.exec_driver_sql("INSERT INTO alembic_version VALUES (?)", (restore_cli._revisions()[1],))
    engine.dispose()
    return database


def _ledger_of_a(database: Path, secret_key: str) -> str:
    """A's ledger: an account, three transactions, the owner with an authenticator, a notification
    channel and the recovery key setup made; returns the recovery key as the owner wrote it down."""
    recovery_key, public = backup_cipher.new_recovery_key()
    engine = create_engine(f"sqlite:///{database}")
    event.listen(engine, "connect", lambda con, _record: register_unicode_lower(con))
    with Session(engine) as db:
        db.add(_account("acc-a", "NL00TEST0000000001"))
        db.flush()
        for n in range(3):
            db.add(_txn(f"t{n}", "acc-a", amount=-10.0 * (n + 1), booking_date=date(2026, 9, 1 + n)))
        db.add(
            AuthUser(
                username="owner",
                password_hash=security.hash_password("the owner's own pass 123"),
                totp_secret=derive_fernet(secret_key, TOTP_SECRET_HKDF_INFO).encrypt(AUTHENTICATOR.encode()).decode(),
                totp_enabled=True,
            )
        )
        db.add(
            NotificationChannel(
                name="phone",
                target_encrypted=derive_fernet(secret_key, NOTIFICATION_CHANNEL_HKDF_INFO).encrypt(CHANNEL.encode()).decode(),
            )
        )
        db.add(
            AppSetting(
                key=backup_cipher.RECOVERY_KEY_SETTING,
                value=json.dumps({"public": base64.b64encode(public).decode(), "since": "2026-10-01T08:00:00+00:00"}),
            )
        )
        db.commit()
    engine.dispose()
    return recovery_key


def _counts(database: Path) -> dict[str, int]:
    with sqlite3.connect(database) as con:
        tables = [row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        return {table: con.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0] for table in tables}  # noqa: S608 — names from sqlite_master


def _state(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def _daily_copy_of_a(root: Path, monkeypatch: pytest.MonkeyPatch, secret_key: str) -> tuple[Path, str, dict[str, int]]:
    """A makes its daily copy (the job run to its end in a thread, whether or not this test runs in
    a loop); the copy is carried off, and A's `.env` and data folder are wiped."""
    database = _instance(root / "a", secret_key)
    recovery_key = _ledger_of_a(database, secret_key)
    settings_a = Settings(DATABASE_URL=f"sqlite+aiosqlite:///{database}", SECRET_KEY=secret_key, AUTO_BACKUP_ENABLED=True)
    with monkeypatch.context() as on_a:
        on_a.setattr("app.core.config.get_settings", lambda: settings_a)
        on_a.setattr(backup_health, "database_path", lambda: database)
        with ThreadPoolExecutor(1) as thread:
            thread.submit(asyncio.run, main._scheduled_auto_backup()).result()
    [made] = (database.parent / "backups" / "auto").iterdir()
    assert not made.read_bytes().startswith(b"SQLite format 3")
    carried = root / "carried" / made.name
    carried.parent.mkdir()
    shutil.copy2(made, carried)
    counts = _counts(database)
    assert counts["transactions"] == 3 and counts["auth_users"] == 1 and counts["notification_channels"] == 1
    shutil.rmtree(root / "a")
    return carried, recovery_key, counts


def _a_on_b(database: Path, secret_key: str, counts_of_a: dict[str, int], monkeypatch: pytest.MonkeyPatch) -> None:
    """What the owner asked of B after the restore."""
    with sqlite3.connect(database) as con:
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        totp_secret, = con.execute("SELECT totp_secret FROM auth_users").fetchone()
        target, = con.execute("SELECT target_encrypted FROM notification_channels").fetchone()
    assert _counts(database) == counts_of_a
    on_b = SimpleNamespace(SECRET_KEY=secret_key)
    monkeypatch.setattr(security, "get_settings", lambda: on_b)
    monkeypatch.setattr(notification_channels, "get_settings", lambda: on_b)
    assert security.verify_totp_step(security.decrypt_secret(totp_secret), pyotp.TOTP(AUTHENTICATOR).now()) is not None
    assert notification_channels.decrypt_channel_target(target) == CHANNEL


# ── Through the command in backend/scripts/ ───────────────────────────────────────────────────


def _run_command(copy: Path, typed: str, monkeypatch: pytest.MonkeyPatch) -> int:
    monkeypatch.setattr("sys.stdin", io.StringIO(typed))
    return restore_cli.main([str(copy)])


def test_a_copy_of_a_restores_on_b_with_only_the_file_and_the_recovery_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key_a, key_b = secrets.token_hex(32), secrets.token_hex(32)
    copy, recovery_key, counts_of_a = _daily_copy_of_a(tmp_path, monkeypatch, key_a)
    assert not (tmp_path / "a").exists()
    database_b = _instance(tmp_path / "b", key_b)
    monkeypatch.setenv("SECRET_KEY", key_b)
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{database_b}")
    monkeypatch.setattr(restore_cli, "_backend_running", lambda: False)
    before = _state(tmp_path / "b")

    wrong, _ = backup_cipher.new_recovery_key()
    assert _run_command(copy, wrong + "\n", monkeypatch) == 3
    assert _state(tmp_path / "b") == before
    assert _run_command(copy, "", monkeypatch) == 3
    assert _state(tmp_path / "b") == before

    assert _run_command(copy, recovery_key + "\n", monkeypatch) == 0

    _a_on_b(database_b, key_b, counts_of_a, monkeypatch)
    [kept] = [p for p in (database_b.parent / "backups").iterdir() if p.name.startswith("pre-restore-")]
    with backup_cipher.opened(kept, secret_key=key_b) as plain:
        assert _counts(plain)["transactions"] == 0, "B's own database before the restore, kept"
    assert not list(database_b.parent.rglob(".*")), "no opened copy left behind"


def _resealed_to_a_new_key(copy: Path, secret_key_of_a: str) -> str:
    """A made a new key after this copy (the old one may have leaked): Settings seals the copy's header
    to it, and the database inside still names the old key."""
    new_key, public = backup_cipher.new_recovery_key()
    assert backup_cipher.set_recovery_slot(copy, secret_key_of_a, public)
    return new_key


def _next_copy_opens_with(database: Path, secret_key: str, recovery_key: str) -> bool:
    """Whether the next copy this installation makes, the off-site one's source, opens with the key."""
    following = database.parent / "backups" / "auto" / "balance_20261007.db"
    following.parent.mkdir(parents=True, exist_ok=True)
    backup_cipher.snapshot(database, following, secret_key=secret_key)
    opened = following.with_name("opened.check")
    try:
        backup_cipher.decrypt_file(following, opened, recovery_key=recovery_key)
    except backup_cipher.CopyRefused:
        return False
    finally:
        following.unlink()
    opened.unlink()
    return True


def test_after_the_command_the_next_copy_follows_the_key_typed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Restored with the new key, the installation names it, not the old one the copy's database held."""
    key_a, key_b = secrets.token_hex(32), secrets.token_hex(32)
    copy, old_key, _counts_of_a = _daily_copy_of_a(tmp_path, monkeypatch, key_a)
    new_key = _resealed_to_a_new_key(copy, key_a)
    database_b = _instance(tmp_path / "b", key_b)
    monkeypatch.setenv("SECRET_KEY", key_b)
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{database_b}")
    monkeypatch.setattr(restore_cli, "_backend_running", lambda: False)

    assert _run_command(copy, new_key + "\n", monkeypatch) == 0

    assert _next_copy_opens_with(database_b, key_b, new_key)
    assert not _next_copy_opens_with(database_b, key_b, old_key)


def test_the_key_is_never_an_argument() -> None:
    """On the command line it would stay in the shell's history and show in the process list."""
    with pytest.raises(SystemExit):
        restore_cli.main(["copy.db", "--recovery-key", "ABCD-EFGH"])
    with pytest.raises(SystemExit):
        restore_cli.main(["copy.db", "ABCD-EFGH"])


def test_a_running_backend_or_a_copy_of_a_newer_version_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    key = secrets.token_hex(32)
    database = _instance(tmp_path / "b", key)
    recovery_key, public = backup_cipher.new_recovery_key()
    newer = tmp_path / "newer.db"
    shutil.copy2(database, newer)
    with sqlite3.connect(newer) as con:
        con.execute("UPDATE alembic_version SET version_num = 'ffffffffffff'")
    copy = tmp_path / "balance_20261006.db"
    backup_cipher.encrypt_file(newer, copy, secret_key=key, recovery_public=public)
    monkeypatch.setenv("SECRET_KEY", key)
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{database}")
    before = _state(tmp_path / "b")

    monkeypatch.setattr(restore_cli, "_backend_running", lambda: True)
    assert _run_command(copy, recovery_key + "\n", monkeypatch) == 3
    assert "stop it first" in capsys.readouterr().err

    monkeypatch.setattr(restore_cli, "_backend_running", lambda: False)
    assert _run_command(copy, recovery_key + "\n", monkeypatch) == 3
    assert "newer version" in capsys.readouterr().err
    assert _state(tmp_path / "b") == before


#: What a crafted copy changes in the shipped schema (#2163, item 5): every copy's header carries
#: the recovery key's public half, so anyone holding one can seal a crafted database to the key.
_CRAFTED = {
    "a trigger of its own": (
        "CREATE TRIGGER planted AFTER INSERT ON auth_users "
        "BEGIN UPDATE auth_users SET password_hash = 'planted-hash'; END"
    ),
    "a shipped trigger dropped": "DROP TRIGGER money_minor_transactions_amount_ins",
    "a view of its own": "CREATE VIEW planted_view AS SELECT password_hash FROM auth_users",
    "a table every ledger holds renamed": "ALTER TABLE categories RENAME TO categories_gone",
}


@pytest.mark.parametrize("crafted", _CRAFTED.values(), ids=_CRAFTED.keys())
def test_a_copy_with_triggers_views_or_tables_unlike_the_install_s_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], crafted: str
) -> None:
    """The command checked a copy's integrity and version only, while the restore under Settings also
    refuses a trigger or view the installation does not hold, by name and text, one it holds that the
    copy lacks, and a copy without the tables every ledger holds. Opening with the recovery key proves
    nothing about where a copy came from. The command now runs the same checks: exit 3, nothing changed."""
    key = secrets.token_hex(32)
    database = _instance(tmp_path / "b", key)
    recovery_key, public = backup_cipher.new_recovery_key()
    plain = tmp_path / "crafted.db"
    shutil.copy2(database, plain)
    with sqlite3.connect(plain) as con:
        con.execute(crafted)
    copy = tmp_path / "balance_20261006.db"
    backup_cipher.encrypt_file(plain, copy, secret_key=key, recovery_public=public)
    monkeypatch.setenv("SECRET_KEY", key)
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{database}")
    monkeypatch.setattr(restore_cli, "_backend_running", lambda: False)
    before = _state(tmp_path / "b")

    assert _run_command(copy, recovery_key + "\n", monkeypatch) == 3

    refusal = capsys.readouterr().err
    assert "Refused, nothing changed: The copy" in refusal
    assert any(word in refusal for word in ("planted", "money_minor_transactions_amount_ins", "categories")), refusal
    assert _state(tmp_path / "b") == before


def test_without_a_database_to_check_against_the_command_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The checks hold a copy against the database it replaces; before install.sh made one, there is
    nothing to hold it against, and the command refuses rather than skip them."""
    key = secrets.token_hex(32)
    database = _instance(tmp_path / "b", key)
    recovery_key, public = backup_cipher.new_recovery_key()
    copy = tmp_path / "balance_20261006.db"
    backup_cipher.encrypt_file(database, copy, secret_key=key, recovery_public=public)
    database.unlink()
    monkeypatch.setenv("SECRET_KEY", key)
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{database}")
    monkeypatch.setattr(restore_cli, "_backend_running", lambda: False)

    assert _run_command(copy, recovery_key + "\n", monkeypatch) == 3

    assert "run install.sh first" in capsys.readouterr().err
    assert not database.exists()
    assert not list(database.parent.rglob("*")), "nothing written beside it"


def _copy_of_a_with_a_stray_channel(root: Path, secret_key: str) -> tuple[Path, str, int]:
    """A's ledger with a second channel under a third key, as a copy sealed to A's recovery key;
    returns the copy, the recovery key and the stray channel's id."""
    database = _instance(root / "a", secret_key)
    recovery_key = _ledger_of_a(database, secret_key)
    third = secrets.token_hex(32)
    target = derive_fernet(third, NOTIFICATION_CHANNEL_HKDF_INFO).encrypt(b"gotifys://gotify.example/old").decode()
    with sqlite3.connect(database) as con:
        stray = con.execute(
            "INSERT INTO notification_channels (name, channel_type, target_encrypted, triggers, is_active, "
            "created_at, updated_at) VALUES ('old phone', 'apprise', ?, 'sync_error', 1, '2026-09-01', '2026-09-01')",
            (target,),
        ).lastrowid
    copy = root / "carried" / "balance_20261006.db"
    copy.parent.mkdir(parents=True)
    backup_cipher.snapshot(database, copy, secret_key=secret_key)
    assert stray is not None
    return copy, recovery_key, stray


def _channels(database: Path) -> dict[str, tuple[str, int]]:
    with sqlite3.connect(database) as con:
        return {name: (target, active) for name, target, active in con.execute(
            "SELECT name, target_encrypted, is_active FROM notification_channels"
        )}


def test_a_secret_under_another_key_is_cleared_and_named_not_the_ledger_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """#2163, item 6: one channel left under an older key made the rotation step raise on it, and the
    command refused the whole ledger ("The copy's secrets do not open under the key its recovery slot
    names"): no way to recover it on a new machine at all. Now that channel's target is cleared and the
    channel switched off, the command names it, and everything else comes back under B's key."""
    key_a, key_b = secrets.token_hex(32), secrets.token_hex(32)
    copy, recovery_key, stray = _copy_of_a_with_a_stray_channel(tmp_path, key_a)
    database_b = _instance(tmp_path / "b", key_b)
    monkeypatch.setenv("SECRET_KEY", key_b)
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{database_b}")
    monkeypatch.setattr(restore_cli, "_backend_running", lambda: False)

    assert _run_command(copy, recovery_key + "\n", monkeypatch) == 0, capsys.readouterr().err

    assert f"the target of notification channel {stray}" in capsys.readouterr().out
    channels = _channels(database_b)
    assert channels["old phone"] == ("", 0)
    on_b = SimpleNamespace(SECRET_KEY=key_b)
    monkeypatch.setattr(notification_channels, "get_settings", lambda: on_b)
    assert notification_channels.decrypt_channel_target(channels["phone"][0]) == CHANNEL
    with sqlite3.connect(database_b) as con:
        totp_secret, = con.execute("SELECT totp_secret FROM auth_users").fetchone()
    monkeypatch.setattr(security, "get_settings", lambda: on_b)
    assert security.verify_totp_step(security.decrypt_secret(totp_secret), pyotp.TOTP(AUTHENTICATOR).now()) is not None


# ── Through the restore under Settings → System ───────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_copy_of_a_restores_under_settings_on_b_with_the_recovery_key(
    client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key_b = os.environ["SECRET_KEY"]  # the suite's, which the endpoint reads
    copy, recovery_key, counts_of_a = _daily_copy_of_a(tmp_path, monkeypatch, secrets.token_hex(32))
    database_b = _instance(tmp_path / "b", key_b)
    monkeypatch.setattr(system_endpoint, "_db_path", lambda: database_b)
    monkeypatch.setattr(system_endpoint.shutil, "which", lambda _: None)
    before = _state(tmp_path / "b")

    async def restore(**form: str) -> Response:
        return await client.post(
            "/api/v1/system/restore",
            files={"file": (copy.name, copy.read_bytes(), "application/octet-stream")},
            data=form,
        )

    wrong, _ = backup_cipher.new_recovery_key()
    for form in ({}, {"recovery_key": wrong}):
        resp = await restore(**form)
        assert resp.status_code == 422, resp.text
        assert resp.json()["detail"]["code"] == "backup.copy_refused"
        assert _state(tmp_path / "b") == before

    resp = await restore(recovery_key=recovery_key.lower().replace("-", " "))

    assert resp.status_code == 202, resp.text
    _a_on_b(database_b, key_b, counts_of_a, monkeypatch)


@pytest.mark.asyncio
async def test_after_a_restore_under_settings_with_no_key_yet_the_next_copy_follows_the_key_typed(
    client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """B has no recovery key yet, so the copy's comes along: the one typed, not the one its database named."""
    key_a, key_b = secrets.token_hex(32), os.environ["SECRET_KEY"]
    copy, old_key, _counts_of_a = _daily_copy_of_a(tmp_path, monkeypatch, key_a)
    new_key = _resealed_to_a_new_key(copy, key_a)
    database_b = _instance(tmp_path / "b", key_b)
    monkeypatch.setattr(system_endpoint, "_db_path", lambda: database_b)
    monkeypatch.setattr(system_endpoint.shutil, "which", lambda _: None)

    resp = await client.post(
        "/api/v1/system/restore",
        files={"file": (copy.name, copy.read_bytes(), "application/octet-stream")},
        data={"recovery_key": new_key},
    )

    assert resp.status_code == 202, resp.text
    assert _next_copy_opens_with(database_b, key_b, new_key)
    assert not _next_copy_opens_with(database_b, key_b, old_key)


@pytest.mark.asyncio
async def test_under_settings_a_secret_under_another_key_is_cleared_and_named(
    client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#2163, item 6, the same copy restored under Settings: 422 `backup.copy_refused` before, now 202,
    and the answer the screen shows names what was cleared."""
    key_b = os.environ["SECRET_KEY"]
    copy, recovery_key, stray = _copy_of_a_with_a_stray_channel(tmp_path, secrets.token_hex(32))
    database_b = _instance(tmp_path / "b", key_b)
    monkeypatch.setattr(system_endpoint, "_db_path", lambda: database_b)
    monkeypatch.setattr(system_endpoint.shutil, "which", lambda _: None)

    resp = await client.post(
        "/api/v1/system/restore",
        files={"file": (copy.name, copy.read_bytes(), "application/octet-stream")},
        data={"recovery_key": recovery_key},
    )

    assert resp.status_code == 202, resp.text
    assert f"the target of notification channel {stray}" in resp.json()["detail"]
    assert _channels(database_b)["old phone"] == ("", 0)
