"""tests/test_reset_2fa.py — the host-only 2FA reset CLI drops to the setup wizard, password kept."""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.security import TOTP_SECRET_HKDF_INFO, derive_fernet, hash_password, verify_password
from app.models.api_key import ApiKey
from app.models.auth import AuthSession, AuthUser, AuthWebAuthnCredential, RecoveryCode
from scripts import reset_2fa
from tests.schema_template import create_schema

KEY = "9c1f4a7e2d5b8036f1a4c7e0b3d6598a2f5c8e1b4d7a0396"


@pytest.fixture
def seeded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "balance.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}")

    async def _setup() -> None:
        async with engine.begin() as conn:
            await conn.run_sync(create_schema)
        async with AsyncSession(engine) as db:
            user = AuthUser(
                username="operator",
                password_hash=hash_password("pw"),
                totp_enabled=True,
                totp_secret=derive_fernet(KEY, TOTP_SECRET_HKDF_INFO).encrypt(b"JBSWY3DPEHPK3PXP").decode(),
            )
            db.add(user)
            await db.flush()
            db.add(RecoveryCode(user_id=user.id, code_hash="hashed-code", created_at=datetime.now(UTC)))
            db.add(
                AuthWebAuthnCredential(
                    user_id=user.id, credential_id="cred-1",
                    credential_public_key=b"pk", sign_count=0,
                )
            )
            db.add(
                ApiKey(
                    name="home-assistant", key_prefix="aaaaaaaaaaaa", key_hash="h" * 64,
                    scopes=["read"], is_active=True,
                )
            )
            # A live session: one already expired left a reset that deleted only dead ones unseen
            # (#2013).
            now = datetime.now(UTC)
            db.add(
                AuthSession(
                    user_id=user.id, token_hash="a" * 64, created_at=now,
                    expires_at=now + timedelta(days=1), idle_expires_at=now + timedelta(hours=1),
                    last_seen_at=now, csrf_token="c" * 64,
                )
            )
            await db.commit()

    asyncio.run(_setup())
    maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr(reset_2fa, "AsyncSessionLocal", maker)
    monkeypatch.setattr(reset_2fa, "engine", engine)
    return engine


def test_reset_clears_totp_and_recovery_codes_keeps_password(seeded) -> None:
    assert reset_2fa.main(["--yes"]) == 0

    async def _check() -> tuple[bool, object, object, int, bool]:
        async with AsyncSession(seeded) as db:
            user = (await db.execute(select(AuthUser))).scalars().one()
            codes = (await db.execute(select(RecoveryCode))).scalars().all()
            return (
                user.totp_enabled,
                user.totp_secret,
                user.last_totp_step,
                len(codes),
                verify_password(user.password_hash, "pw"),
            )

    enabled, secret, step, ncodes, password_ok = asyncio.run(_check())
    assert enabled is False  # is_setup_complete() -> False -> setup wizard re-opens
    assert secret is None
    assert step is None
    assert ncodes == 0  # old recovery codes cleared
    assert password_ok is True  # password unchanged


def test_reset_revokes_passkeys_and_sessions(seeded) -> None:
    """A 2FA reset must also wipe passkeys and sessions — otherwise a lost/stolen passkey still
    logs in passwordlessly after the reset. Regression for 'reset_2fa leaves passkeys valid'."""
    assert reset_2fa.main(["--yes"]) == 0

    async def _counts() -> tuple[int, int]:
        async with AsyncSession(seeded) as db:
            creds = (await db.execute(select(AuthWebAuthnCredential))).scalars().all()
            sessions = (await db.execute(select(AuthSession))).scalars().all()
            return len(creds), len(sessions)

    n_creds, n_sessions = asyncio.run(_counts())
    assert n_creds == 0
    assert n_sessions == 0


def test_reset_switches_every_api_key_off(seeded) -> None:
    """A named API key signs in without the password or a code, like a passkey, so a reset that left
    it working would leave a way in standing (#1584). Switched off, not deleted: the owner sees in
    Settings which scripts need a new key."""
    assert reset_2fa.main(["--yes"]) == 0

    async def _states() -> list[bool]:
        async with AsyncSession(seeded) as db:
            return [key.is_active for key in (await db.execute(select(ApiKey))).scalars().all()]

    assert asyncio.run(_states()) == [False]


def test_new_password_is_asked_twice_and_set_on_the_host(
    seeded, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The wizard takes only the account's own password after a reset (#1614), so a lost one is set
    here: asked for twice, never an argument that would land in the shell history."""
    answers = iter(["a-brand-new-pass-1", "a-brand-new-pass-1"])
    monkeypatch.setattr(reset_2fa.getpass, "getpass", lambda _prompt="": next(answers))

    assert reset_2fa.main(["--yes", "--new-password"]) == 0

    async def _check() -> tuple[bool, bool, bool]:
        async with AsyncSession(seeded) as db:
            user = (await db.execute(select(AuthUser))).scalars().one()
            return (
                user.totp_enabled,
                verify_password(user.password_hash, "a-brand-new-pass-1"),
                verify_password(user.password_hash, "pw"),
            )

    assert asyncio.run(_check()) == (False, True, False)


@pytest.mark.parametrize(
    "answers",
    [
        ["a-brand-new-pass-1", "a-brand-new-pass-2"],
        ["too-short", "too-short"],
        # What the app refuses as a new password the host refuses too (#2103): the list, the
        # username give or take digits and punctuation, the word "balance", and a password longer
        # than the sign-in form takes, which could never sign in.
        ["password1234", "password1234"],
        ["Operator-2026!", "Operator-2026!"],
        ["Balance2026!", "Balance2026!"],
        ["q7Vf-Lm2x!Rb9sKe" * 17, "q7Vf-Lm2x!Rb9sKe" * 17],
    ],
    ids=[
        "the two differ",
        "shorter than the floor",
        "on the list of common passwords",
        "the username",
        "the word balance",
        "longer than the sign-in takes",
    ],
)
def test_a_refused_new_password_changes_nothing(
    seeded, monkeypatch: pytest.MonkeyPatch, answers: list[str]
) -> None:
    replies = iter(answers)
    monkeypatch.setattr(reset_2fa.getpass, "getpass", lambda _prompt="": next(replies))

    assert reset_2fa.main(["--yes", "--new-password"]) == 1

    async def _check() -> tuple[bool, bool]:
        async with AsyncSession(seeded) as db:
            user = (await db.execute(select(AuthUser))).scalars().one()
            return user.totp_enabled, verify_password(user.password_hash, "pw")

    assert asyncio.run(_check()) == (True, True)  # nothing ran: not the reset, not the password


def test_reset_no_user_is_a_noop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_file = tmp_path / "empty.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}")

    async def _schema() -> None:
        async with engine.begin() as conn:
            await conn.run_sync(create_schema)

    asyncio.run(_schema())
    maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr(reset_2fa, "AsyncSessionLocal", maker)
    monkeypatch.setattr(reset_2fa, "engine", engine)

    assert reset_2fa.main(["--yes"]) == 0
