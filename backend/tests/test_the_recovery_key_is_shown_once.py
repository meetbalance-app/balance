"""The recovery key of the backups (#2081, acceptance 11 and 13, items 6 to 8).

Setup makes it right after the account and the authenticator, and its answer is the one place the
secret half exists: no file of the test's installation, no table and no log line holds it, in any
spelling; the database keeps the public half. A setup again after a 2FA reset keeps the key there
is. A new key under Settings → System asks the password and the current code, is shown once, and
seals the copies on the server to it: the newest opens with the new key and no longer with the old
one. Until a key exists, the dashboard asks for one.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import shutil
import sqlite3
import threading
from collections.abc import Iterator
from pathlib import Path

import pyotp
import pytest
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import auth as auth_endpoints
from app.api.v1.endpoints import system as system_endpoint
from app.main import app
from app.models.app_setting import AppSetting
from app.models.auth import LoginAudit
from app.models.base import Base
from app.services import alerts, backup_cipher, backup_health, backup_recovery_key
from tests.test_auth_flow import PASSWORD, USERNAME, _confirm_setup

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("backup_folders_in_tmp")]

KEY = os.environ["SECRET_KEY"]  # the suite's own (conftest), which the endpoints read
BODY = b"SQLite format 3\x00" + bytes(range(256)) * 4


@pytest.fixture(autouse=True)
def _reset_login_state() -> None:
    auth_endpoints._login_history.clear()
    auth_endpoints._spent_challenges.clear()
    auth_endpoints._challenge_fail_counts.clear()


@pytest.fixture
def daily_copy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """The installation's data folder with a daily copy made before there was a recovery key."""
    database = tmp_path / "data" / "balance.db"
    copy = database.parent / "backups" / "auto" / "balance_20261005.db"
    copy.parent.mkdir(parents=True)
    source = tmp_path / "source.bin"
    source.write_bytes(BODY)
    backup_cipher.encrypt_file(source, copy, secret_key=KEY, recovery_public=None)
    source.unlink()
    monkeypatch.setattr(backup_health, "database_path", lambda: database)
    monkeypatch.setattr(system_endpoint, "_db_path", lambda: database)
    yield copy


def _opens_with(copy: Path, recovery_key: str) -> bool:
    out = copy.with_name(".opened.check")
    try:
        backup_cipher.decrypt_file(copy, out, recovery_key=recovery_key)
    except backup_cipher.CopyRefused:
        return False
    try:
        return out.read_bytes() == BODY
    finally:
        out.unlink()


def _public_half(recovery_key: str) -> bytes:
    letters = recovery_key.replace("-", "")
    raw = base64.b32decode(letters + "=" * (-len(letters) % 8))
    return X25519PrivateKey.from_private_bytes(raw).public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)


def _spellings(recovery_key: str) -> list[bytes]:
    """Every way the secret half could have been written down: as shown, without its dashes, in
    lower case, and its 32 bytes raw, in hex and in base64."""
    letters = recovery_key.replace("-", "")
    raw = base64.b32decode(letters + "=" * (-len(letters) % 8))
    texts = [recovery_key, letters, letters.lower(), recovery_key.lower(), raw.hex(), base64.b64encode(raw).decode()]
    return [t.encode() for t in texts] + [raw]


async def _setup(client: AsyncClient) -> tuple[str, dict[str, object]]:
    resp = await client.post("/api/v1/auth/setup", json={"username": USERNAME, "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    secret = resp.json()["secret"]
    resp = await _confirm_setup(client, secret)
    assert resp.status_code == 200, resp.text
    return secret, resp.json()


async def _csrf(client: AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": (await client.get("/api/v1/auth/me")).json()["csrf_token"]}


async def _every_cell(db: AsyncSession) -> list[bytes]:
    cells: list[bytes] = []
    for table in Base.metadata.sorted_tables:
        for row in (await db.execute(text(f'SELECT * FROM "{table.name}"'))).all():  # noqa: S608 — the model's own names
            for value in row:
                if isinstance(value, bytes):
                    cells.append(value)
                elif value is not None:
                    cells.append(str(value).encode())
    return cells


async def test_setup_shows_the_key_once_and_keeps_only_its_public_half(
    client: AsyncClient, db_session: AsyncSession, daily_copy: Path, tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)

    _secret, body = await _setup(client)

    recovery_key = body["recovery_key"]
    assert isinstance(recovery_key, str) and len(recovery_key.split("-")) == 13
    assert body["recovery_codes"], "the codes come in the same answer, as before"
    # Item 7: the copies made before the key are sealed to it, through the server's own slot.
    assert _opens_with(daily_copy, recovery_key)

    row = await db_session.get(AppSetting, backup_cipher.RECOVERY_KEY_SETTING)
    assert row is not None
    assert base64.b64decode(json.loads(row.value)["public"]) == _public_half(recovery_key)

    # Acceptance 11: the secret half is in no table, no file of the installation, no log line.
    spellings = _spellings(recovery_key)
    cells = await _every_cell(db_session)
    assert not [s for s in spellings for cell in cells if s in cell]
    env_dir = Path(os.environ["BALANCE_ENV_FILE"]).parent
    files = [p for root in (tmp_path, env_dir) for p in root.rglob("*") if p.is_file()]
    assert daily_copy in files
    assert not [(p, s) for p in files for s in spellings if s in p.read_bytes()]
    logged = "\n".join(record.getMessage() for record in caplog.records).encode()
    assert not [s for s in spellings if s in logged]

    # Shown once: nothing reads it back.
    status_body = (await client.get("/api/v1/system/backup/recovery-key")).json()
    assert status_body["exists"] is True and "recovery_key" not in status_body


async def test_a_setup_after_a_2fa_reset_keeps_the_key_there_is(
    client: AsyncClient, db_session: AsyncSession, daily_copy: Path
) -> None:
    kept, public, _since = await backup_recovery_key.make(db_session)
    await db_session.commit()
    before = (await db_session.get(AppSetting, backup_cipher.RECOVERY_KEY_SETTING)).value  # type: ignore[union-attr]  # made just above

    _secret, body = await _setup(client)

    assert body["recovery_key"] is None
    assert (await db_session.get(AppSetting, backup_cipher.RECOVERY_KEY_SETTING)).value == before  # type: ignore[union-attr]  # still there
    assert public == _public_half(kept)


async def test_a_new_key_asks_both_factors_is_shown_once_and_the_newest_copy_follows_it(
    client: AsyncClient, db_session: AsyncSession, daily_copy: Path
) -> None:
    secret, body = await _setup(client)
    old_key = str(body["recovery_key"])
    assert _opens_with(daily_copy, old_key)
    status_before = (await client.get("/api/v1/system/backup/recovery-key")).json()
    csrf = await _csrf(client)

    for refused in (
        {},
        {"current_password": PASSWORD},
        {"current_password": PASSWORD, "totp_code": "000000"},
        {"current_password": "wrong-password-000", "totp_code": pyotp.TOTP(secret).now()},
    ):
        resp = await client.post("/api/v1/system/backup/recovery-key", data=refused, headers=csrf)
        assert resp.status_code == 403, resp.text
        assert "recovery_key" not in resp.text
    assert (await client.get("/api/v1/system/backup/recovery-key")).json() == status_before
    assert _opens_with(daily_copy, old_key)
    events = [(r.event, r.success) for r in (await db_session.execute(select(LoginAudit))).scalars()]
    assert ("recovery_key_refused", False) in events

    resp = await client.post(
        "/api/v1/system/backup/recovery-key",
        data={"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now()},
        headers=csrf,
    )

    assert resp.status_code == 200, resp.text
    new_key = resp.json()["recovery_key"]
    assert new_key and new_key != old_key
    assert resp.json()["copies"] == 1
    assert _opens_with(daily_copy, new_key)
    assert not _opens_with(daily_copy, old_key)
    status_after = (await client.get("/api/v1/system/backup/recovery-key")).json()
    assert status_after["exists"] is True and "recovery_key" not in status_after
    assert status_after["since"] >= status_before["since"]
    events = [(r.event, r.success) for r in (await db_session.execute(select(LoginAudit))).scalars()]
    assert ("recovery_key_made", True) in events


@pytest.mark.parametrize("trouble", ["pruned", "broken"])
@pytest.mark.parametrize("where", ["setup", "settings"])
async def test_trouble_in_the_seal_never_costs_the_key(
    client: AsyncClient, daily_copy: Path, monkeypatch: pytest.MonkeyPatch, where: str, trouble: str
) -> None:
    """The key is committed before the copies are sealed to it, so its one answer must go out whatever
    the seal meets: the daily job pruning the other copies meanwhile, or a copy that breaks the seal.
    Before, the walk's own read of a pruned copy escaped: 500, the key lost, the installation saying
    there is one."""
    copies = [daily_copy]
    for day in ("20261003", "20261004"):
        copies.append(daily_copy.with_name(f"balance_{day}.db"))
        shutil.copy2(daily_copy, copies[-1])
    secret = (await _setup(client))[0] if where == "settings" else ""
    real = backup_cipher.set_recovery_slot
    sealed: list[Path] = []

    def seal_one_then_trouble(copy: Path, secret_key: str, public: bytes) -> bool:
        if sealed and trouble == "broken":
            raise RuntimeError("the disk said no")
        sealed.append(copy)
        changed = real(copy, secret_key, public)
        if trouble == "pruned":
            for other in copies:
                if other != copy:
                    other.unlink(missing_ok=True)
        return changed

    monkeypatch.setattr(backup_cipher, "set_recovery_slot", seal_one_then_trouble)

    if where == "setup":
        recovery_key = (await _setup(client))[1]["recovery_key"]
    else:
        resp = await client.post(
            "/api/v1/system/backup/recovery-key",
            data={"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now()},
            headers=await _csrf(client),
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["copies"] == 3, "the copies the seal goes on to reach, counted before it (#2163)"
        recovery_key = resp.json()["recovery_key"]

    assert isinstance(recovery_key, str) and recovery_key
    [first] = sealed
    assert _opens_with(first, recovery_key)


async def _new_key(client: AsyncClient, secret: str) -> dict[str, str]:
    return {"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now()}


async def test_a_renewal_that_fails_never_costs_the_key(
    client: AsyncClient, daily_copy: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#2163, item 4: the key is committed before the step-up's token is renewed, and a renewal that
    failed ('database is locked') answered 500: the owner never saw the key the copies were sealed to.
    Now the answer still carries it, and the session keeps the token it had."""
    secret, _ = await _setup(client)

    async def fails(*_: object) -> list[tuple[bytes, bytes]]:
        raise OperationalError("INSERT INTO auth_sessions", {}, Exception("database is locked"))

    monkeypatch.setattr(system_endpoint, "_renewed_session_cookie", fails)
    before = client.cookies["balance_session"]

    resp = await client.post(
        "/api/v1/system/backup/recovery-key", data=await _new_key(client, secret), headers=await _csrf(client)
    )

    assert resp.status_code == 200, resp.text
    assert _opens_with(daily_copy, resp.json()["recovery_key"])
    assert client.cookies["balance_session"] == before
    assert (await client.get("/api/v1/auth/me")).status_code == 200


async def test_the_key_is_answered_before_the_copies_are_sealed(
    client: AsyncClient, daily_copy: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#2163, item 4: the route sealed every copy before it answered, so a client that gave up during
    a long seal never saw the key the copies were then sealed to. The answer goes out first, saying
    how many copies the seal reaches, and the seal follows it: here a seal that waits for the answer
    before it seals, which the old route made wait in vain."""
    secret, _ = await _setup(client)
    events: list[str] = []
    answered = threading.Event()
    seal = backup_recovery_key.seal_copies

    def sealing(*args: object, **kwargs: object) -> int:
        events.append("sealed after the answer" if answered.wait(2) else "sealed before the answer")
        return seal(*args, **kwargs)  # type: ignore[arg-type]  # the route's own arguments, passed on

    async def recorded(scope: dict[str, object], receive: object, send: object) -> None:
        async def sent(message: dict[str, object]) -> None:
            await send(message)  # type: ignore[operator]  # the server's own send
            if message["type"] == "http.response.body" and not message.get("more_body"):
                answered.set()

        await app(scope, receive, sent)  # type: ignore[arg-type]  # an ASGI app around the app

    monkeypatch.setattr(backup_recovery_key, "seal_copies", sealing)
    form, headers = await _new_key(client, secret), await _csrf(client)
    async with AsyncClient(
        transport=ASGITransport(app=recorded), base_url="http://test", cookies=client.cookies  # type: ignore[arg-type]  # as above
    ) as device:
        resp = await device.post("/api/v1/system/backup/recovery-key", data=form, headers=headers)

    assert resp.status_code == 200, resp.text
    assert resp.json()["copies"] == 1
    assert events == ["sealed after the answer"]
    assert _opens_with(daily_copy, resp.json()["recovery_key"])


def test_a_seal_for_a_key_a_newer_one_replaced_changes_no_copy(tmp_path: Path) -> None:
    """#2163, item 4: with the seal after the answer, a second key can be made while the first one's
    seal runs. One seal runs at a time, and one whose key the database no longer names changes no
    copy, so the copies end on the newer key whichever seal runs last."""
    database = tmp_path / "data" / "balance.db"
    copy = database.parent / "backups" / "auto" / "balance_20261005.db"
    copy.parent.mkdir(parents=True)
    source = tmp_path / "source.bin"
    source.write_bytes(BODY)
    backup_cipher.encrypt_file(source, copy, secret_key=KEY, recovery_public=None)
    replaced, replaced_public = backup_cipher.new_recovery_key()
    named, named_public = backup_cipher.new_recovery_key()
    with sqlite3.connect(database) as con:
        con.execute("CREATE TABLE app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        con.execute(
            "INSERT INTO app_settings VALUES (?, ?)",
            (backup_cipher.RECOVERY_KEY_SETTING, json.dumps({"public": base64.b64encode(named_public).decode(), "since": "2026-10-06"})),
        )

    assert backup_recovery_key.seal_copies(database.parent, KEY, replaced_public, database=database) == 0
    assert not _opens_with(copy, replaced)
    assert backup_recovery_key.seal_copies(database.parent, KEY, named_public, database=database) == 1
    assert _opens_with(copy, named)


def test_a_second_key_s_seal_waits_for_the_first_and_wins(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """#2163, item 4: the first key's seal is halfway when the second key is made and its seal starts.
    The second waits for the first to end and then seals every copy: none is left on the first key."""
    database = tmp_path / "data" / "balance.db"
    folder = database.parent / "backups" / "auto"
    folder.mkdir(parents=True)
    source = tmp_path / "source.bin"
    source.write_bytes(BODY)
    copies = [folder / f"balance_2026100{day}.db" for day in (4, 5)]
    for copy in copies:
        backup_cipher.encrypt_file(source, copy, secret_key=KEY, recovery_public=None)
    first, first_public = backup_cipher.new_recovery_key()
    second, second_public = backup_cipher.new_recovery_key()

    def name_key(public: bytes) -> None:
        with sqlite3.connect(database) as con:
            con.execute("CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            con.execute(
                "INSERT OR REPLACE INTO app_settings VALUES (?, ?)",
                (backup_cipher.RECOVERY_KEY_SETTING, json.dumps({"public": base64.b64encode(public).decode(), "since": "2026-10-06"})),
            )

    name_key(first_public)
    real = backup_cipher.set_recovery_slot
    halfway, go_on = threading.Event(), threading.Event()

    def slow_first(copy: Path, secret_key: str, public: bytes) -> bool:
        changed = real(copy, secret_key, public)
        if public == first_public:
            halfway.set()
            go_on.wait(5)
        return changed

    monkeypatch.setattr(backup_cipher, "set_recovery_slot", slow_first)
    sealing_first, sealing_second = (
        threading.Thread(target=backup_recovery_key.seal_copies, args=(database.parent, KEY, public), kwargs={"database": database})
        for public in (first_public, second_public)
    )
    sealing_first.start()
    assert halfway.wait(5)
    name_key(second_public)
    sealing_second.start()
    sealing_second.join(0.5)
    go_on.set()
    sealing_first.join(5)
    sealing_second.join(5)

    assert [_opens_with(copy, second) for copy in copies] == [True, True]
    assert [_opens_with(copy, first) for copy in copies] == [False, False]


async def test_the_dashboard_asks_for_a_key_until_there_is_one(
    db_session: AsyncSession, daily_copy: Path
) -> None:
    def asked(found: list[alerts.Alert]) -> list[alerts.Alert]:
        return [alert for alert in found if alert.kind == "backup_recovery_key_missing"]

    assert await backup_recovery_key.made_at(db_session) is None
    [alert] = asked(await alerts.detect_alerts(db_session, low_balance_threshold=0))
    assert alert.message and ".env" in alert.message and "Settings → System" in alert.message

    await backup_recovery_key.make(db_session)
    await db_session.commit()

    assert await backup_recovery_key.made_at(db_session) is not None
    assert asked(await alerts.detect_alerts(db_session, low_balance_threshold=0)) == []


def _ledger_with_key(path: Path, since: str | None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as con:
        con.execute("CREATE TABLE app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        if since is not None:
            _, public = backup_cipher.new_recovery_key()
            value = json.dumps({"public": base64.b64encode(public).decode(), "since": since})
            con.execute("INSERT INTO app_settings VALUES (?, ?)", (backup_cipher.RECOVERY_KEY_SETTING, value))


def _key_since(path: Path) -> str | None:
    with sqlite3.connect(path) as con:
        row = con.execute("SELECT value FROM app_settings WHERE key = ?", (backup_cipher.RECOVERY_KEY_SETTING,)).fetchone()
    return None if row is None else str(json.loads(row[0])["since"])


@pytest.mark.parametrize(("live_key", "kept"), [("2026-10-06", "2026-10-06"), (None, "2026-09-01")])
def test_a_restore_keeps_the_recovery_key_there_is_now(
    tmp_path: Path, live_key: str | None, kept: str
) -> None:
    """A copy from before a new key holds the old key's public half. A restore through Settings keeps
    the key the owner holds now, as it keeps the sign-in: the copies after it would otherwise be sealed
    to a key the owner may have thrown away. With none yet (a new machine before setup) the copy's
    own comes with it, the key the owner restored it with."""
    live = tmp_path / "data" / "balance.db"
    _ledger_with_key(live, live_key)
    candidate = live.with_name(".restore-upload.sqlite")
    _ledger_with_key(candidate, "2026-09-01")

    system_endpoint._apply_restore(candidate, live)

    assert _key_since(live) == kept
