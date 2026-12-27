"""The key-check file beside the database and its verifier (MA-015): a key proven without a row read."""

from __future__ import annotations

import base64
import json
import logging
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.cli import key_check as cli
from app.core import key_check
from app.core.key_check import KeyCheck
from app.core.key_rotation import SIMPLEFIN_ACCESS_KEY
from app.core.security import (
    NOTIFICATION_CHANNEL_HKDF_INFO,
    TOTP_SECRET_HKDF_INFO,
    derive_fernet,
    derive_fernet_key,
    hash_password,
)
from app.models.app_setting import AppSetting
from app.models.auth import AuthUser
from app.models.notification_channel import NotificationChannel
from app.services.waitlist_key import KEY_HKDF_INFO as WAITLIST_KEY_HKDF_INFO
from app.services.waitlist_key import KEY_SETTING as WAITLIST_KEY_SETTING
from tests.schema_template import create_schema

KEY = "k3y-check-right-0123456789abcdefghijKLMNOP"
OTHER = "k3y-check-other-0123456789abcdefghijQRSTUV"
BACKEND = Path(__file__).resolve().parents[1]


async def _nothing_stored() -> None:
    """The probe of a database that holds no SECRET_KEY-derived value."""


@pytest.fixture
def check(tmp_path: Path) -> Path:
    return tmp_path / "key_check.json"


def _verify(
    path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], key: str = KEY
) -> tuple[int, str]:
    monkeypatch.setenv("SECRET_KEY", key)
    code = cli.main(["verify", str(path)])
    return code, capsys.readouterr().out


def test_the_right_key_passes(
    check: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    key_check.write(check, KEY)
    assert _verify(check, monkeypatch, capsys) == (0, "key-check: ok\n")


def test_a_wrong_key_fails(
    check: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    key_check.write(check, KEY)
    assert _verify(check, monkeypatch, capsys, OTHER) == (1, "key-check: wrong key\n")


def test_a_key_the_app_refuses_is_a_wrong_key(
    check: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    key_check.write(check, KEY)
    assert _verify(check, monkeypatch, capsys, "short") == (1, "key-check: wrong key\n")


def test_no_file_is_unproven_never_a_pass(
    check: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _verify(check, monkeypatch, capsys) == (2, "key-check: unproven (no file)\n")


@pytest.mark.parametrize(
    "content",
    [
        None,  # a directory where the file should be: it cannot be read
        b"\xff\xfe not json",
        b"{}",
        json.dumps(
            {"v": 2, "nonce": base64.b64encode(bytes(32)).decode(), "mac": "00" * 32}
        ).encode(),
        json.dumps(
            {"v": True, "nonce": base64.b64encode(bytes(32)).decode(), "mac": "00" * 32}
        ).encode(),
        json.dumps({"v": 1, "nonce": "not base64!", "mac": "00" * 32}).encode(),
        json.dumps(
            {"v": 1, "nonce": base64.b64encode(bytes(31)).decode(), "mac": "00" * 32}
        ).encode(),
        json.dumps(
            {"v": 1, "nonce": base64.b64encode(bytes(32)).decode(), "mac": "zz" * 32}
        ).encode(),
        json.dumps(
            {"v": 1, "nonce": base64.b64encode(bytes(32)).decode(), "mac": "00" * 32, "key": "x"}
        ).encode(),
    ],
)
def test_an_unreadable_file_is_unreadable(
    check: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    content: bytes | None,
) -> None:
    if content is None:
        check.mkdir()
    else:
        check.write_bytes(content)
    assert _verify(check, monkeypatch, capsys) == (3, "key-check: unreadable\n")


def test_the_cli_prints_one_line_and_nothing_else(check: Path) -> None:
    """As the drill calls it: a fresh interpreter, the key from the environment, one line on stdout."""
    key_check.write(check, KEY)
    env = {**os.environ, "SECRET_KEY": KEY, "BALANCE_ENV_FILE": str(check.parent / "no.env")}
    done = subprocess.run(
        [sys.executable, "-m", "app.cli.key_check", "verify", str(check)],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert (done.returncode, done.stdout) == (0, "key-check: ok\n")


def test_the_file_is_0600_v1_and_holds_no_key_material(check: Path) -> None:
    key_check.write(check, KEY)
    assert check.stat().st_mode & 0o777 == 0o600
    raw = check.read_bytes()
    doc = json.loads(raw)
    assert set(doc) == {"v", "nonce", "mac"} and doc["v"] == 1
    assert len(base64.b64decode(doc["nonce"])) == 32
    derived = derive_fernet_key(KEY, key_check.KEY_CHECK_INFO)
    for secret in (
        KEY.encode(),
        derived,
        derived.hex().encode(),
        base64.b64encode(derived),
        base64.urlsafe_b64encode(derived),
    ):
        assert secret not in raw
    assert not [p for p in check.parent.iterdir() if p != check]  # no temp file left behind


def test_the_mac_is_the_contract_s(check: Path) -> None:
    """HMAC-SHA256(HKDF-SHA256(key, salt None, info, 32), info + nonce): the contract a restore drill builds against."""
    import hashlib
    import hmac

    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    key_check.write(check, KEY)
    doc = json.loads(check.read_bytes())
    info = b"balance-key-check-v1"
    derived = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=info).derive(KEY.encode())
    expected = hmac.new(derived, info + base64.b64decode(doc["nonce"]), hashlib.sha256).hexdigest()
    assert doc["mac"] == expected


async def test_start_writes_a_missing_file(check: Path) -> None:
    assert await key_check.ensure_at_start(check, KEY, _nothing_stored) is KeyCheck.MISSING
    assert key_check.verify(check, KEY) is KeyCheck.OK


async def test_start_replaces_an_older_format(check: Path) -> None:
    check.write_text('{"version": 0}')
    assert await key_check.ensure_at_start(check, KEY, _nothing_stored) is KeyCheck.MALFORMED
    assert key_check.verify(check, KEY) is KeyCheck.OK


async def test_start_leaves_a_mismatching_file_as_it_is(
    check: Path, caplog: pytest.LogCaptureFixture
) -> None:
    key_check.write(check, OTHER)
    before = check.read_bytes()
    with caplog.at_level(logging.WARNING, logger="app.core.key_check"):
        assert await key_check.ensure_at_start(check, KEY, _nothing_stored) is KeyCheck.WRONG_KEY
    assert check.read_bytes() == before
    warnings = [r for r in caplog.records if r.name == "app.core.key_check"]
    assert len(warnings) == 1 and warnings[0].levelno == logging.WARNING
    text = warnings[0].getMessage()
    assert KEY not in text and OTHER not in text and str(check) not in text


async def test_start_keeps_a_matching_file(check: Path) -> None:
    key_check.write(check, KEY)
    before = check.read_bytes()
    assert await key_check.ensure_at_start(check, KEY, _nothing_stored) is KeyCheck.OK
    assert check.read_bytes() == before


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("sqlite+aiosqlite:///:memory:", None),
        ("postgresql://h/db", None),
        ("sqlite+aiosqlite:////srv/data/balance.db", Path("/srv/data/key_check.json")),
        ("sqlite+aiosqlite:////srv/data/demo.db", Path("/srv/data/demo.key_check.json")),
    ],
)
def test_the_file_sits_beside_the_database(url: str, expected: Path | None) -> None:
    assert key_check.path_for(url) == expected


@pytest.mark.skipif(os.geteuid() != 0, reason="only root can hand a file to another user")
def test_root_leaves_the_file_to_the_owner_of_the_data_folder(tmp_path: Path) -> None:
    """The installer's rotation runs as root; the service must still read the file it wrote."""
    data = tmp_path / "data"
    data.mkdir()
    os.chown(data, 65534, 65534)
    key_check.write(data / "key_check.json", KEY)
    stat = (data / "key_check.json").stat()
    assert (stat.st_uid, stat.st_gid, stat.st_mode & 0o777) == (65534, 65534, 0o600)


async def test_deeply_nested_json_is_malformed_and_start_rewrites_it(check: Path) -> None:
    check.write_bytes(b"[" * 200_000)
    assert key_check.verify(check, KEY) is KeyCheck.MALFORMED
    assert await key_check.ensure_at_start(check, KEY, _nothing_stored) is KeyCheck.MALFORMED
    assert key_check.verify(check, KEY) is KeyCheck.OK


def test_an_oversized_file_is_malformed(check: Path) -> None:
    check.write_bytes(b" " * 5000)
    assert key_check.verify(check, KEY) is KeyCheck.MALFORMED


async def test_a_fifo_is_unreadable_and_does_not_hang(
    check: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    os.mkfifo(check)
    assert await key_check.ensure_at_start(check, KEY, _nothing_stored) is KeyCheck.UNREADABLE
    assert _verify(check, monkeypatch, capsys) == (3, "key-check: unreadable\n")


def test_a_symlink_is_unreadable(
    check: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    check.symlink_to("/dev/zero")
    assert _verify(check, monkeypatch, capsys) == (3, "key-check: unreadable\n")


def test_a_usage_error_is_unreadable_never_unproven(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["verify"]) == 3
    assert capsys.readouterr().out == "key-check: unreadable\n"


def test_help_is_no_pass(capsys: pytest.CaptureFixture[str]) -> None:
    """#2708: `verify -h` exited 0, the code of `key-check: ok`. Help is a wrong call: exit 3, the
    help on stderr, stdout the one line."""
    for argv in (["verify", "-h"], ["verify", "--help"], ["-h"]):
        assert cli.main(argv) == 3
        captured = capsys.readouterr()
        assert captured.out == "key-check: unreadable\n"
        assert "usage:" in captured.err


def test_a_path_after_the_double_dash_is_a_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    key_check.write(tmp_path / "-h", KEY)
    monkeypatch.setenv("SECRET_KEY", KEY)
    assert cli.main(["verify", "--", "-h"]) == 0
    assert capsys.readouterr().out == "key-check: ok\n"


def test_a_secret_key_file_is_refused_not_ignored(
    check: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """#2708: the app reads no SECRET_KEY_FILE. A caller that sets one meant that file's key, so
    checking SECRET_KEY (or `.env`'s) instead would answer for another key: exit 3, never 0 or 1."""
    key_check.write(check, KEY)
    named = tmp_path / "secret_key"
    named.write_text(OTHER)
    monkeypatch.setenv("SECRET_KEY_FILE", str(named))
    assert _verify(check, monkeypatch, capsys) == (3, "key-check: unreadable\n")
    assert _verify(check, monkeypatch, capsys, OTHER) == (3, "key-check: unreadable\n")


# #2708: the first write is proven against the data.


def _seal(key: str, info: bytes, plaintext: bytes = b"stored") -> str:
    return derive_fernet(key, info).encrypt(plaintext).decode()


async def _database(directory: Path, *rows: object) -> str:
    """A database in `directory` holding `rows`; its URL."""
    directory.mkdir(exist_ok=True)
    url = f"sqlite+aiosqlite:///{directory / 'balance.db'}"
    engine = create_async_engine(url)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(create_schema)
        async with AsyncSession(engine) as session:
            session.add_all(list(rows))
            await session.commit()
    finally:
        await engine.dispose()
    return url


def _operator(totp_secret: str | None) -> AuthUser:
    return AuthUser(
        username="operator",
        password_hash=hash_password("pw"),
        totp_enabled=True,
        totp_secret=totp_secret,
    )


def _channel(target: str) -> NotificationChannel:
    return NotificationChannel(name="c", channel_type="webhook", target_encrypted=target)


async def _opens(url: str, key: str) -> bool | None:
    engine = create_async_engine(url)
    try:
        async with AsyncSession(engine) as session:
            return await key_check.stored_values_open(session, key)
    finally:
        await engine.dispose()


async def test_a_database_that_holds_no_value_proves_nothing_either_way(tmp_path: Path) -> None:
    assert await _opens(await _database(tmp_path, _operator(None), _channel("")), KEY) is None


@pytest.mark.parametrize(
    "rows",
    [
        lambda key: [_operator(_seal(key, TOTP_SECRET_HKDF_INFO))],
        lambda key: [_channel(_seal(key, NOTIFICATION_CHANNEL_HKDF_INFO))],
        lambda key: [
            AppSetting(key=SIMPLEFIN_ACCESS_KEY, value=_seal(key, b"balance-simplefin-access-v1"))
        ],
        # a SimpleFIN access written before #1998, under the TOTP label
        lambda key: [AppSetting(key=SIMPLEFIN_ACCESS_KEY, value=_seal(key, TOTP_SECRET_HKDF_INFO))],
        lambda key: [
            AppSetting(key=WAITLIST_KEY_SETTING, value=_seal(key, WAITLIST_KEY_HKDF_INFO))
        ],
    ],
    ids=["totp", "channel", "simplefin", "simplefin-legacy", "waitlist"],
)
async def test_each_stored_value_proves_its_key(
    tmp_path: Path, rows: Callable[[str], list[object]]
) -> None:
    url = await _database(tmp_path / "data", *rows(KEY))
    assert await _opens(url, KEY) is True
    assert await _opens(url, OTHER) is False


async def test_one_value_that_does_not_open_is_enough_to_refuse(tmp_path: Path) -> None:
    url = await _database(
        tmp_path / "data",
        _operator(_seal(KEY, TOTP_SECRET_HKDF_INFO)),
        _channel(_seal(OTHER, NOTIFICATION_CHANNEL_HKDF_INFO)),
    )
    assert await _opens(url, KEY) is False


async def test_a_value_under_another_label_does_not_open(tmp_path: Path) -> None:
    url = await _database(tmp_path / "data", _operator(_seal(KEY, NOTIFICATION_CHANNEL_HKDF_INFO)))
    assert await _opens(url, KEY) is False


async def test_start_with_the_wrong_key_writes_no_file(
    check: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A server started with a key that does not open the data must not write a file that proves it."""
    url = await _database(tmp_path / "data", _operator(_seal(OTHER, TOTP_SECRET_HKDF_INFO)))
    with caplog.at_level(logging.WARNING, logger="app.core.key_check"):
        state = await key_check.ensure_at_start(check, KEY, lambda: _opens(url, KEY))
    assert state is KeyCheck.MISSING
    assert not check.exists()
    [warning] = [r for r in caplog.records if r.name == "app.core.key_check"]
    assert KEY not in warning.getMessage() and str(check) not in warning.getMessage()


async def test_start_with_the_right_key_writes_the_file(check: Path, tmp_path: Path) -> None:
    url = await _database(tmp_path / "data", _operator(_seal(KEY, TOTP_SECRET_HKDF_INFO)))
    assert await key_check.ensure_at_start(check, KEY, lambda: _opens(url, KEY)) is KeyCheck.MISSING
    assert key_check.verify(check, KEY) is KeyCheck.OK


async def test_start_does_not_replace_an_older_format_under_an_unproven_key(check: Path) -> None:
    check.write_text('{"version": 0}')
    before = check.read_bytes()

    async def _shut() -> bool:
        return False

    assert await key_check.ensure_at_start(check, KEY, _shut) is KeyCheck.MALFORMED
    assert check.read_bytes() == before


async def test_a_probe_that_raises_writes_no_file(
    check: Path, caplog: pytest.LogCaptureFixture
) -> None:
    async def _broken() -> bool:
        raise RuntimeError(f"no such table, under {KEY}")

    with caplog.at_level(logging.WARNING, logger="app.core.key_check"):
        assert await key_check.ensure_at_start(check, KEY, _broken) is KeyCheck.MISSING
    assert not check.exists()
    [warning] = [r for r in caplog.records if r.name == "app.core.key_check"]
    assert KEY not in warning.getMessage() and "RuntimeError" in warning.getMessage()


async def test_the_probe_only_runs_when_the_file_would_be_written(check: Path) -> None:
    key_check.write(check, KEY)
    calls = 0

    async def _counted() -> bool:
        nonlocal calls
        calls += 1
        return True

    assert await key_check.ensure_at_start(check, KEY, _counted) is KeyCheck.OK
    assert await key_check.ensure_at_start(check, OTHER, _counted) is KeyCheck.WRONG_KEY
    assert calls == 0
