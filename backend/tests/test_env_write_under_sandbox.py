"""Writing `.env` on a hardened install, where the file is writable and its directory is not.

THE SHAPE PRODUCTION HAS, AND THE SUITE COULD NOT SEE. `balance.service` runs under
``ProtectSystem=strict`` with ``ReadWritePaths=/opt/balance/backend/data /opt/balance/backend/.env``.
Read from the running service's own mount namespace: `/` is `ro`, with exactly two writable binds —
`data` as a directory, and `.env` as a FILE. So the contents of `.env` may be rewritten and nothing
may be created beside it.

`_upsert_env` wrote a sibling (`.env.env.tmp`) and renamed it over the target, which cannot work
there: every settings save died with `OSError: [Errno 30] Read-only file system` and reached the
reader as a bare "Internal server error." The one existing test of this path
(`test_system_endpoints.py::_isolate_env`) points `ENV_FILE` at a writable tmp directory, so the
defect was invisible to it by construction — which is why these tests live in their own file with
their own fixture.

WHY THE FAILURE IS INJECTED RATHER THAN CHMOD'ED. The suite may run as root, and root ignores
directory permissions (CAP_DAC_OVERRIDE) — a `chmod 0500` test would pass while proving nothing.
Refusing the write itself is both uid-independent and closer to what the kernel actually does here.
"""
from __future__ import annotations

import errno
import os
from pathlib import Path

import pytest
from dotenv import dotenv_values
from fastapi import HTTPException

from app.api.v1.endpoints import system as system_endpoint

ORIGINAL = "SECRET_KEY=keep-me\nENABLE_BANKING_APP_ID=app-1\n"


@pytest.fixture
def env_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A writable `.env` and a writable `data/` beside it — the two binds, and nothing else."""
    env = tmp_path / ".env"
    env.write_text(ORIGINAL, encoding="utf-8")
    monkeypatch.setattr(system_endpoint, "ENV_FILE", env)
    monkeypatch.setattr(system_endpoint, "ENV_BACKUP_DIR", tmp_path / "data" / "env-backups")
    return env


def test_nothing_is_written_beside_the_env_file(env_file: Path, tmp_path: Path) -> None:
    """The whole defect in one assertion: only `.env` and the backup are touched.

    A temp sibling is what the sandbox forbids, so the test is not "does it work" — under a normal
    tmp directory the old code worked fine — but "which paths did it write".
    """
    system_endpoint._upsert_env({"ENABLE_BANKING_REDIRECT_URL": "https://example.test/cb"})

    written = {p.name for p in tmp_path.iterdir() if p.is_file()}
    assert written == {".env"}, "a sibling of .env cannot be created on a hardened install"
    assert "https://example.test/cb" in env_file.read_text(encoding="utf-8")
    assert "SECRET_KEY=keep-me" in env_file.read_text(encoding="utf-8")


def test_a_refused_write_becomes_a_sentence_the_reader_can_act_on(
    env_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reader was told "Internal server error." while the backend held the real reason."""
    real_open = os.open

    def refuse(path, flags, mode=0o777):  # noqa: ANN001, ANN202 - a stand-in for the kernel
        if str(path) == str(env_file):
            raise OSError(errno.EROFS, "Read-only file system", str(path))
        return real_open(path, flags, mode)

    monkeypatch.setattr(os, "open", refuse)

    with pytest.raises(HTTPException) as excinfo:
        system_endpoint._upsert_env({"SYNC_INTERVAL_HOURS": 6})

    detail = excinfo.value.detail
    assert isinstance(detail, dict), "a coded error, not a bare string"
    assert detail["code"] == "config.env_not_writable"
    assert str(env_file) in detail["message"], "the sentence names the file that refused"
    # And the file it could not write is untouched, not half-written.
    assert env_file.read_text(encoding="utf-8") == ORIGINAL


def test_the_previous_contents_are_kept_before_the_file_is_truncated(
    env_file: Path, tmp_path: Path
) -> None:
    """`.env` carries SECRET_KEY, so an interrupted write is not a formatting problem.

    Writing in place means truncating the one file that holds the key every at-rest secret is
    encrypted with. A copy in `data/` — the other writable bind — is what makes that survivable.
    """
    system_endpoint._upsert_env({"SYNC_INTERVAL_HOURS": 12})

    backups = sorted((tmp_path / "data" / "env-backups").iterdir())
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == ORIGINAL
    assert backups[0].stat().st_mode & 0o777 == 0o600


def test_the_backup_ring_does_not_grow_without_end(env_file: Path, tmp_path: Path) -> None:
    """A copy per save would fill the disk of an install nobody is watching."""
    for hours in range(system_endpoint.ENV_BACKUP_KEEP + 4):
        system_endpoint._upsert_env({"SYNC_INTERVAL_HOURS": hours + 1})

    backups = list((tmp_path / "data" / "env-backups").iterdir())
    assert len(backups) == system_endpoint.ENV_BACKUP_KEEP


@pytest.fixture
def ring_and_fallback(env_file: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """The ring beside `.env` as production has it, and the old place under `data/` it falls back to."""
    ring, fallback = tmp_path / ".env-backups", tmp_path / "data" / "env-backups"
    ring.mkdir()
    monkeypatch.setattr(system_endpoint, "ENV_BACKUP_DIR", ring)
    monkeypatch.setattr(system_endpoint, "_ENV_BACKUP_FALLBACK_DIR", fallback)
    return ring, fallback


def test_a_ring_that_exists_but_refuses_the_copy_falls_back_to_data(
    ring_and_fallback: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """An existing ring the unit may not write: `mkdir(exist_ok=True)` succeeded, the copy's own
    `open` failed, and the save went on with no copy anywhere (#2102). Refused by injection, since
    root ignores a 0500 folder."""
    ring, fallback = ring_and_fallback
    real_open = os.open

    def refuse(path, flags, mode=0o777):  # noqa: ANN001, ANN202 - a stand-in for the kernel
        if Path(path).parent == ring:
            raise OSError(errno.EROFS, "Read-only file system", str(path))
        return real_open(path, flags, mode)

    monkeypatch.setattr(os, "open", refuse)
    system_endpoint._upsert_env({"SYNC_INTERVAL_HOURS": 12})

    assert list(ring.iterdir()) == []
    copies = list(fallback.iterdir())
    assert len(copies) == 1
    assert copies[0].read_text(encoding="utf-8") == ORIGINAL
    assert copies[0].stat().st_mode & 0o777 == 0o600
    assert "ReadWritePaths" in caplog.text


def test_a_ring_that_cannot_be_made_falls_back_and_no_copy_at_all_still_saves(
    env_file: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The fallback the ring had before #2102 stays, and the copy stays best-effort: with neither
    place writable the save the reader asked for still lands."""
    (tmp_path / "blocker").write_text("", encoding="utf-8")
    fallback = tmp_path / "data" / "env-backups"
    monkeypatch.setattr(system_endpoint, "ENV_BACKUP_DIR", tmp_path / "blocker" / ".env-backups")
    monkeypatch.setattr(system_endpoint, "_ENV_BACKUP_FALLBACK_DIR", fallback)

    system_endpoint._upsert_env({"SYNC_INTERVAL_HOURS": 12})
    assert [p.read_text(encoding="utf-8") for p in fallback.iterdir()] == [ORIGINAL]

    monkeypatch.setattr(system_endpoint, "_ENV_BACKUP_FALLBACK_DIR", tmp_path / "blocker" / "env-backups")
    system_endpoint._upsert_env({"SYNC_INTERVAL_HOURS": 6})
    assert "SYNC_INTERVAL_HOURS=6" in env_file.read_text(encoding="utf-8")
    assert "Could not keep a copy of .env" in caplog.text


def test_the_ring_prunes_only_its_own_copies(ring_and_fallback: tuple[Path, Path]) -> None:
    """The rotation's and the installer's copies share the folder (`_env_sidecars.py`) and keep their
    own count; the app's prune took every `.env.*` for one of its ten and deleted them (#2102)."""
    ring, _ = ring_and_fallback
    others = [".env.newkey.20250101T000000", ".env.bak.20250101T000000", ".env.bak-20250101T000000"]
    for name in others:
        (ring / name).write_text("SECRET_KEY=other\n", encoding="utf-8")
    for i in range(system_endpoint.ENV_BACKUP_KEEP + 1):
        (ring / f".env.20250101T0000000000{i:02d}").write_text(ORIGINAL, encoding="utf-8")

    system_endpoint._upsert_env({"SYNC_INTERVAL_HOURS": 12})

    names = {p.name for p in ring.iterdir()}
    assert set(others) <= names
    assert len(names - set(others)) == system_endpoint.ENV_BACKUP_KEEP


def test_a_newline_is_refused_rather_than_written(env_file: Path) -> None:
    """`.env` is line-oriented, so a value carrying a newline silently becomes two settings."""
    with pytest.raises(HTTPException) as excinfo:
        system_endpoint._upsert_env({"SMTP_FROM": "a@b.test\nAPI_TOKEN=stolen"})

    assert excinfo.value.status_code == 422
    assert env_file.read_text(encoding="utf-8") == ORIGINAL


def test_a_value_that_is_not_utf8_is_refused_before_the_file_is_truncated(env_file: Path) -> None:
    """A path the process read from its environment holds a byte that is not UTF-8 as a lone
    surrogate, and the certificate's move writes it here. The write truncated `.env`, then failed to
    encode the new text: the key went and only the ring's copy was left (#2102)."""
    with pytest.raises(HTTPException) as excinfo:
        system_endpoint._upsert_env({"ENABLE_BANKING_CERT_PATH": "/srv/caf" + chr(0xDCE9) + "/balance.pem"})

    assert excinfo.value.status_code == 422
    assert env_file.read_bytes() == ORIGINAL.encode()


# `str.splitlines()` breaks on these eight as well as on `\n` and `\r` (#1739).
_OTHER_LINE_BREAKS = {
    "U+2028": "\u2028",
    "U+2029": "\u2029",
    "U+0085": "\u0085",
    "U+000B": "\x0b",
    "U+000C": "\x0c",
    "U+001C": "\x1c",
    "U+001D": "\x1d",
    "U+001E": "\x1e",
}


@pytest.mark.parametrize("brk", _OTHER_LINE_BREAKS.values(), ids=_OTHER_LINE_BREAKS.keys())
def test_every_other_line_break_is_refused_as_the_newline_is(env_file: Path, brk: str) -> None:
    """The newline check alone let these through, and the file was read back with `splitlines()`:
    the value came out of the next save as two lines, the second one a setting of its own."""
    with pytest.raises(HTTPException) as excinfo:
        system_endpoint._upsert_env({"SMTP_FROM": f"a@b.test{brk}API_TOKEN=planted"})

    assert excinfo.value.status_code == 422
    assert env_file.read_text(encoding="utf-8") == ORIGINAL
    system_endpoint._upsert_env({"SYNC_INTERVAL_HOURS": 6})
    assert "API_TOKEN" not in dotenv_values(env_file, interpolate=False)


def test_a_line_break_already_in_the_file_stays_inside_its_line(env_file: Path) -> None:
    """A file written before the check keeps such a character where it is: the reader splits on
    `\\n` alone, and the next save must not split anywhere else."""
    env_file.write_text("SMTP_FROM=a@b.test\u2028API_TOKEN=planted\n" + ORIGINAL, encoding="utf-8")

    system_endpoint._upsert_env({"SYNC_INTERVAL_HOURS": 6})

    values = dotenv_values(env_file, interpolate=False)
    assert "API_TOKEN" not in values
    assert values["SECRET_KEY"] == "keep-me"
    assert values["SYNC_INTERVAL_HOURS"] == "6"


def test_a_key_on_two_lines_takes_the_save_on_both(env_file: Path) -> None:
    """#2114, item 7: the save rewrote the first of two lines with one key, and the reader takes the
    last, so the old value stayed in force while the save said it had landed."""
    env_file.write_text(
        "SYNC_INTERVAL_HOURS=1\n" + ORIGINAL + "SYNC_INTERVAL_HOURS=3\n", encoding="utf-8"
    )

    system_endpoint._upsert_env({"SYNC_INTERVAL_HOURS": 2})

    lines = env_file.read_text(encoding="utf-8").splitlines()
    assert [line for line in lines if line.startswith("SYNC_INTERVAL_HOURS=")] == [
        "SYNC_INTERVAL_HOURS=2",
        "SYNC_INTERVAL_HOURS=2",
    ]
    values = dotenv_values(env_file, interpolate=False)
    assert values["SYNC_INTERVAL_HOURS"] == "2"
    assert values["SECRET_KEY"] == "keep-me"


@pytest.mark.parametrize(
    "value", ["pass word\\", "a b\\nc", 'a "quote" and \\ slash', "tab\there"]
)
def test_a_quoted_value_reads_back_as_it_was_written(env_file: Path, value: str) -> None:
    """Inside double quotes the reader un-escapes `\\\\`, `\\"` and `\\n`: an unescaped backslash
    either changed the value or, at its end, ran the value into the lines after it."""
    system_endpoint._upsert_env({"SMTP_PASS": value})
    system_endpoint._upsert_env({"SYNC_INTERVAL_HOURS": 6})

    values = dotenv_values(env_file, interpolate=False)
    assert values["SMTP_PASS"] == value
    assert values["SECRET_KEY"] == "keep-me"
    assert values["SYNC_INTERVAL_HOURS"] == "6"


async def test_a_refused_env_write_does_not_take_the_database_half_with_it(
    client, db_session, env_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A mixed save keeps what the sandbox allowed instead of losing both halves.

    There is no transaction spanning a file and a table, so one of the two goes first. `.env` went
    first, which meant a refused write also threw away the 19 `DB_MANAGED_KEYS` — settings that
    never touch the filesystem and could not have failed.
    """
    from sqlalchemy import select

    from app.models.app_setting import AppSetting

    real_open = os.open

    def refuse(path, flags, mode=0o777):  # noqa: ANN001, ANN202 - a stand-in for the kernel
        if str(path) == str(env_file):
            raise OSError(errno.EROFS, "Read-only file system", str(path))
        return real_open(path, flags, mode)

    monkeypatch.setattr(os, "open", refuse)

    response = await client.put(
        "/api/v1/system/config",
        # `low_balance_threshold` is DB-managed; the redirect URL lives in `.env`.
        json={
            "low_balance_threshold": 250.0,
            "enable_banking_redirect_url": "https://example.test/api/v1/sync/callback",
        },
    )

    assert response.status_code == 500
    assert response.json()["detail"]["code"] == "config.env_not_writable"
    stored = (
        await db_session.execute(
            select(AppSetting.value).where(AppSetting.key == "LOW_BALANCE_THRESHOLD")
        )
    ).scalar_one_or_none()
    assert stored == "250.0", "the half that could be saved, was"


async def test_the_copilot_sets_the_low_balance_alert_where_it_is_read_from(
    db_session, env_file: Path
) -> None:
    """The action reported success and changed nothing, on every install — sandboxed or not.

    `LOW_BALANCE_THRESHOLD` is DB-managed, and the DB layer is applied on top of `.env`. So writing
    it to `.env` was shadowed the moment the reader had ever saved that threshold in Settings, and
    on a hardened install the write could not happen at all.
    """
    from sqlalchemy import select

    from app.models.app_setting import AppSetting
    from app.services import assistant_agent

    ok, message = await assistant_agent.execute_action(
        db_session, "set_low_balance_threshold", {"amount": 500}
    )

    assert ok is True
    assert "500" in message
    stored = (
        await db_session.execute(
            select(AppSetting.value).where(AppSetting.key == "LOW_BALANCE_THRESHOLD")
        )
    ).scalar_one_or_none()
    assert stored == "500.0"
    # And the file it used to reach for is untouched.
    assert env_file.read_text(encoding="utf-8") == ORIGINAL


def _full_disk_in(monkeypatch: pytest.MonkeyPatch, *folders: Path) -> None:
    """A copy opened in one of `folders` writes half of `.env`, then the disk is full (#2155)."""
    real_open, real_fdopen = os.open, os.fdopen
    copies: set[int] = set()

    def opened(path, flags, mode=0o777):  # noqa: ANN001, ANN202 - a stand-in for the kernel
        fd = real_open(path, flags, mode)
        if Path(path).parent in folders:
            copies.add(fd)
        return fd

    def fdopened(fd, *args, **kwargs):  # noqa: ANN001, ANN002, ANN003, ANN202 - a stand-in for the kernel
        handle = real_fdopen(fd, *args, **kwargs)
        if fd in copies:
            copies.discard(fd)  # the number is free again once the copy closes
            real_write = handle.write

            def half_then_full(text: str) -> int:
                real_write(text[: len(text) // 2])
                handle.flush()
                raise OSError(errno.ENOSPC, "No space left on device")

            handle.write = half_then_full
        return handle

    monkeypatch.setattr(os, "open", opened)
    monkeypatch.setattr(os, "fdopen", fdopened)


def test_a_copy_the_disk_cut_off_does_not_stay_as_the_newest(
    ring_and_fallback: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """#2155, item 4: the copy was opened, half written and left: the ring's newest copy, the one a
    lost SECRET_KEY is taken back from, was a truncated `.env`. Nothing half-written stays."""
    ring, fallback = ring_and_fallback
    _full_disk_in(monkeypatch, ring, fallback)

    system_endpoint._upsert_env({"SYNC_INTERVAL_HOURS": 12})

    assert list(ring.iterdir()) == []
    assert not fallback.exists() or list(fallback.iterdir()) == []
    assert "Could not keep a copy of .env" in caplog.text
    assert "SYNC_INTERVAL_HOURS=12" in system_endpoint.ENV_FILE.read_text(encoding="utf-8")


def test_a_ring_the_disk_cut_off_leaves_the_whole_copy_to_the_fallback(
    ring_and_fallback: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    ring, fallback = ring_and_fallback
    _full_disk_in(monkeypatch, ring)

    system_endpoint._upsert_env({"SYNC_INTERVAL_HOURS": 12})

    assert list(ring.iterdir()) == []
    assert [p.read_text(encoding="utf-8") for p in fallback.iterdir()] == [ORIGINAL]
