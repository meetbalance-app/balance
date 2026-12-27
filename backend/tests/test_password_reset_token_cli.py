"""tests/test_password_reset_token_cli.py — the host's reset-token CLI: one line of JSON, the hash only."""
from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.security import hash_password
from app.models.auth import AuthUser, LoginAudit, PasswordResetToken
from app.services.password_reset_service import hash_token
from scripts import password_reset_token as cli
from tests.schema_template import create_schema


def _db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, account: bool) -> AsyncEngine:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'balance.db'}")

    async def _setup() -> None:
        async with engine.begin() as conn:
            await conn.run_sync(create_schema)
        if account:
            async with AsyncSession(engine) as db:
                db.add(AuthUser(username="operator", password_hash=hash_password("pw"), totp_enabled=False))
                await db.commit()

    asyncio.run(_setup())
    monkeypatch.setattr(cli, "AsyncSessionLocal", async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False))
    monkeypatch.setattr(cli, "engine", engine)
    return engine


def _rows(engine: AsyncEngine) -> tuple[list[PasswordResetToken], list[LoginAudit]]:
    async def _read() -> tuple[list[PasswordResetToken], list[LoginAudit]]:
        async with AsyncSession(engine) as db:
            tokens = list((await db.execute(select(PasswordResetToken).order_by(PasswordResetToken.id))).scalars())
            audit = list((await db.execute(select(LoginAudit))).scalars())
        # No pooled connection outlives this event loop (its worker thread would call a closed one).
        await engine.dispose()
        return tokens, audit

    return asyncio.run(_read())


def test_issue_prints_one_line_stores_the_hash_and_ends_the_older_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)  # every logger: a token in a log record is a token in journald
    engine = _db(tmp_path, monkeypatch, account=True)
    assert cli.main(["issue", "--scope", "full"]) == 0
    first = json.loads(capsys.readouterr().out)
    assert cli.main(["issue", "--scope", "password", "--ttl-minutes", "10"]) == 0
    captured = capsys.readouterr()
    assert captured.out.count("\n") == 1
    answer = json.loads(captured.out)
    assert set(answer) == {"token", "expires_at", "scope"} and answer["scope"] == "password"
    assert answer["token"] not in captured.err and first["token"] not in captured.err
    assert answer["token"] not in caplog.text and first["token"] not in caplog.text
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", answer["expires_at"])
    expires = datetime.strptime(answer["expires_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    assert timedelta(minutes=9) < expires - datetime.now(UTC) <= timedelta(minutes=10)

    tokens, audit = _rows(engine)
    assert [t.token_hash for t in tokens] == [hash_token(first["token"]), hash_token(answer["token"])]
    assert tokens[0].ended_at is not None and tokens[1].ended_at is None
    assert sorted(a.event for a in audit) == ["password_reset_issued_full", "password_reset_issued_password"]


def test_revoke_ends_every_open_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    engine = _db(tmp_path, monkeypatch, account=True)
    assert cli.main(["issue", "--scope", "password"]) == 0
    capsys.readouterr()
    assert cli.main(["revoke"]) == 0
    assert json.loads(capsys.readouterr().out) == {"revoked": 1}
    tokens, audit = _rows(engine)
    assert all(t.ended_at is not None for t in tokens)
    assert sorted(a.event for a in audit) == ["password_reset_issued_password", "password_reset_revoked"]



def test_revoke_ends_a_spent_full_links_setup_grant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A spent `full` link opens the setup it leaves for an hour (#2628); a revoke ends that too."""
    engine = _db(tmp_path, monkeypatch, account=True)
    assert cli.main(["issue", "--scope", "full"]) == 0
    capsys.readouterr()

    async def _spend() -> None:
        now = datetime.now(UTC).replace(tzinfo=None)
        async with AsyncSession(engine) as db:
            await db.execute(update(PasswordResetToken).values(ended_at=now, spent_at=now))
            await db.commit()
        await engine.dispose()

    asyncio.run(_spend())
    assert cli.main(["revoke"]) == 0
    assert json.loads(capsys.readouterr().out) == {"revoked": 0}
    tokens, _ = _rows(engine)
    assert [t.spent_at for t in tokens] == [None]

def test_no_account_exits_3_and_prints_nothing_on_stdout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    engine = _db(tmp_path, monkeypatch, account=False)
    assert cli.main(["issue", "--scope", "password"]) == cli.NO_ACCOUNT == 3
    assert capsys.readouterr().out == ""
    assert _rows(engine) == ([], [])


@pytest.mark.parametrize("argv", [
    ["issue"], ["issue", "--scope", "admin"], ["issue", "--scope", "full", "--ttl-minutes", "0"],
    ["issue", "--scope", "full", "--ttl-minutes", "61"], ["issue", "--scope", "password", "--ttl-minutes", "1441"],
])
def test_a_wrong_call_is_refused(argv: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main(argv)
    assert exc.value.code == 2 and capsys.readouterr().out == ""
