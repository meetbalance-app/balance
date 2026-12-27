"""A copy opened by hand comes back with its secrets under this server's key (#2171, item 3).

`backup_copy decrypt` is what the pre-update restore helper (and the manual restore) opens a copy
with. It moved the copy into place as it was: after a `SECRET_KEY` rotation, which wraps every copy's
server slot again, a copy made before it came back with its authenticator and notification channels
under the old key, which this server no longer holds, while the copy's own slot names that key. The
Settings restore and the recovery-key command move them onto the server's key; this does too now.

Every key and secret here is made up.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pyotp
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from app.core import security
from app.core.security import NOTIFICATION_CHANNEL_HKDF_INFO, TOTP_SECRET_HKDF_INFO, derive_fernet
from app.core.sql_functions import register_unicode_lower
from app.models.auth import AuthUser
from app.models.notification_channel import NotificationChannel
from app.services import backup_cipher, notification_channels
from scripts import backup_copy
from tests.schema_template import create_schema

KEY_A = "the key the copy was made under, a made-up one"
KEY_B = "the key a rotation put in its place, made up too"
AUTHENTICATOR = pyotp.random_base32()
CHANNEL = "gotifys://gotify.example/balance-2171"


def _ledger(database: Path, secret_key: str, *, stray_channel_key: str | None = None) -> None:
    database.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{database}")
    event.listen(engine, "connect", lambda con, _record: register_unicode_lower(con))
    create_schema(engine)
    with Session(engine) as db:
        db.add(
            AuthUser(
                username="owner",
                password_hash="not a real hash",
                totp_secret=derive_fernet(secret_key, TOTP_SECRET_HKDF_INFO).encrypt(AUTHENTICATOR.encode()).decode(),
                totp_enabled=True,
            )
        )
        for name, key in (("phone", secret_key), ("stray", stray_channel_key)):
            if key is not None:
                target = derive_fernet(key, NOTIFICATION_CHANNEL_HKDF_INFO).encrypt(CHANNEL.encode()).decode()
                db.add(NotificationChannel(name=name, target_encrypted=target, is_active=True))
        db.commit()
    engine.dispose()


def _rotated_copy(tmp_path: Path, **ledger: str | None) -> Path:
    """A copy made under key A, its server slot then wrapped to key B as `rotate_secret` does."""
    database = tmp_path / "data" / "balance.db"
    _ledger(database, KEY_A, **ledger)
    copy = tmp_path / "data" / "backups" / "pre-update" / "balance_20261001T000000Z_rev.db"
    copy.parent.mkdir(parents=True)
    backup_cipher.snapshot(database, copy, secret_key=KEY_A)
    assert backup_cipher.rewrap_server_slot(copy, KEY_A, KEY_B)
    return copy


def _secrets(database: Path) -> tuple[str, dict[str, tuple[str, int]]]:
    with sqlite3.connect(database) as con:
        totp_secret, = con.execute("SELECT totp_secret FROM auth_users").fetchone()
        channels = {name: (target, active) for name, target, active in con.execute(
            "SELECT name, target_encrypted, is_active FROM notification_channels"
        )}
    return totp_secret, channels


def _opens_under(database: Path, secret_key: str, monkeypatch: pytest.MonkeyPatch) -> bool:
    totp_secret, channels = _secrets(database)
    on_this = SimpleNamespace(SECRET_KEY=secret_key)
    with monkeypatch.context() as under:
        under.setattr(security, "get_settings", lambda: on_this)
        under.setattr(notification_channels, "get_settings", lambda: on_this)
        try:
            code_ok = security.verify_totp_step(security.decrypt_secret(totp_secret), pyotp.TOTP(AUTHENTICATOR).now())
            target = notification_channels.decrypt_channel_target(channels["phone"][0])
        except Exception:  # noqa: BLE001 — any refusal to open is the answer "no"
            return False
    return code_ok is not None and target == CHANNEL


def test_a_copy_from_before_a_rotation_opens_with_its_secrets_under_this_server_s_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    copy = _rotated_copy(tmp_path)
    opened = tmp_path / "data" / "balance.db.restoring"
    monkeypatch.setenv("SECRET_KEY", KEY_B)

    assert backup_copy.main(["decrypt", str(copy), str(opened)]) == 0

    assert _opens_under(opened, KEY_B, monkeypatch)
    assert not _opens_under(opened, KEY_A, monkeypatch)
    assert "Cleared" not in capsys.readouterr().out
    assert sorted(p.name for p in opened.parent.iterdir()) == ["backups", "balance.db", opened.name]
    assert opened.stat().st_mode & 0o777 == 0o600


def test_a_copy_made_under_this_server_s_key_comes_back_as_it_was(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "data" / "balance.db"
    _ledger(database, KEY_B)
    copy = tmp_path / "data" / "backups" / "auto" / "balance_20261006.db"
    copy.parent.mkdir(parents=True)
    backup_cipher.snapshot(database, copy, secret_key=KEY_B)
    plain = tmp_path / "plain.db"
    backup_cipher.decrypt_file(copy, plain, secret_key=KEY_B)
    opened = tmp_path / "opened.db"
    monkeypatch.setenv("SECRET_KEY", KEY_B)

    assert backup_copy.main(["decrypt", str(copy), str(opened)]) == 0

    assert opened.read_bytes() == plain.read_bytes()


def test_a_secret_that_does_not_open_under_the_copy_s_key_is_cleared_and_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    copy = _rotated_copy(tmp_path, stray_channel_key="a third key nobody holds any more")
    opened = tmp_path / "opened.db"
    monkeypatch.setenv("SECRET_KEY", KEY_B)

    assert backup_copy.main(["decrypt", str(copy), str(opened)]) == 0

    assert _opens_under(opened, KEY_B, monkeypatch)
    channels = _secrets(opened)[1]
    assert channels["stray"] == ("", 0)
    out = capsys.readouterr().out
    assert "Cleared" in out and "notification channel" in out


def test_a_copy_whose_secrets_cannot_be_moved_is_refused_and_leaves_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A copy whose tables are not the ones this code reads (an older schema, opened by newer code):
    the move cannot run, so the command refuses rather than hand over secrets nobody can open."""
    database = tmp_path / "data" / "balance.db"
    database.parent.mkdir(parents=True)
    with sqlite3.connect(database) as con:
        con.execute("CREATE TABLE auth_users (id INTEGER PRIMARY KEY, totp_secret TEXT)")
        con.execute("INSERT INTO auth_users (totp_secret) VALUES ('x')")
    copy = tmp_path / "copy.db"
    backup_cipher.snapshot(database, copy, secret_key=KEY_A)
    assert backup_cipher.rewrap_server_slot(copy, KEY_A, KEY_B)
    opened = tmp_path / "opened" / "balance.db.restoring"
    opened.parent.mkdir()
    monkeypatch.setenv("SECRET_KEY", KEY_B)

    assert backup_copy.main(["decrypt", str(copy), str(opened)]) == 3

    assert list(opened.parent.iterdir()) == []
    assert "could not be moved onto this server's key" in capsys.readouterr().err
