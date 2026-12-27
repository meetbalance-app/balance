"""One-time password-reset tokens, and the 2FA reset the host's CLI and the full-scope link share.

A token is minted on the host (`scripts.password_reset_token`): on Balance Cloud the billing service
runs it, because billing knows the customer's address and the app does not, and mails the link
`/reset-password#token=...`. The app's public reset endpoints spend it. Only the sha256 of a token
is stored; a newer token ends every older one, and a token that took `MAX_FAILURES` wrong second
factors is dead: each attempt is taken before its code is checked (`reserve_attempt`).

Scopes: `password` sets a new password and still asks the second factor of an account with 2FA;
`full` (granted by billing only after its own identity proof and waiting period) sets a new password
and resets 2FA as `scripts.reset_2fa` does (`clear_two_factor`), so the setup wizard re-enrols it.
Where setup asks a setup token until it is finished (#2628), the spent `full` link's own token opens
the wizard for `SETUP_GRANT_MINUTES` after it was spent or after the last setup step it let through,
never past `SETUP_GRANT_CAP_MINUTES` from the spend (`opens_setup`, `renew_setup_grant`): the link already proved more than the welcome
link does, and the hosting side has no welcome link to mail after a reset. Only a spent link opens
it (`spent_at`, written by `spend` alone): a link revoked, replaced or ended by a 2FA reset, a new
password or a sign-out everywhere opens nothing, and a revoke or the host's `scripts.reset_2fa` ends
a spent link's grant too (`end_setup_grant`).
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy import CursorResult, delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.auth import (
    AuthSession,
    AuthUser,
    AuthWebAuthnCredential,
    PasswordResetToken,
    RecoveryCode,
)
from app.services.api_key_service import revoke_all_api_keys

SCOPES = ("password", "full")
DEFAULT_TTL_MINUTES = 30
# The longest a link lives, per scope. A `full` link removes 2FA without a code, so it is short
# (the owner, 26 Oct 2026: at most an hour); a `password` link still asks the code, at most a day.
MAX_TTL_MINUTES = {"password": 24 * 60, "full": 60}
MAX_FAILURES = 5
# A spent `full` link opens setup this long, counted again from each step it lets through (#2628).
SETUP_GRANT_MINUTES = MAX_TTL_MINUTES["full"]
# The cap from the spend and the clock-back slack: see `renew_setup_grant`.
SETUP_GRANT_CAP_MINUTES = 24 * 60
SETUP_GRANT_CLOCK_SLACK_MINUTES = 5
# What a link can carry: `secrets.token_urlsafe(32)` is 43 characters; a longer one is no token.
MAX_TOKEN_LENGTH = 128


def _utcnow() -> datetime:
    """Naive UTC, as every DateTime column of the auth tables."""
    return datetime.now(tz=UTC).replace(tzinfo=None)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


async def issue(
    db: AsyncSession, scope: str, ttl_minutes: int = DEFAULT_TTL_MINUTES
) -> tuple[str, datetime] | None:
    """A new token and its expiry (naive UTC), every older one ended; None when no account exists.

    The rows no longer spendable (ended or expired) are deleted first; the login audit keeps the story.
    """
    if scope not in SCOPES:
        raise ValueError(f"scope must be one of {', '.join(SCOPES)}")
    if not 1 <= ttl_minutes <= MAX_TTL_MINUTES[scope]:
        raise ValueError(f"a {scope} link lives 1 to {MAX_TTL_MINUTES[scope]} minutes")
    if (await db.execute(select(AuthUser.id).limit(1))).first() is None:
        return None
    now = _utcnow()
    # Rows that can no longer be spent go (ended or expired before this one); the one still open
    # ends below and goes with the next. The table never holds more than two rows.
    await db.execute(
        delete(PasswordResetToken)
        .where(
            or_(PasswordResetToken.ended_at.is_not(None), PasswordResetToken.expires_at <= now)
        )
        .execution_options(synchronize_session=False)
    )
    await end_all(db, now)
    token = secrets.token_urlsafe(32)
    expires_at = now + timedelta(minutes=ttl_minutes)
    db.add(
        PasswordResetToken(
            token_hash=hash_token(token), scope=scope, created_at=now, expires_at=expires_at,
            ended_at=None, spent_at=None, failures=0,
        )
    )
    await db.flush()
    return token, expires_at


async def end_all(db: AsyncSession, now: datetime | None = None) -> int:
    """End every token still open; how many."""
    result = cast(
        CursorResult[Any],
        await db.execute(
            update(PasswordResetToken)
            .where(PasswordResetToken.ended_at.is_(None))
            .values(ended_at=now or _utcnow())
            .execution_options(synchronize_session=False)
        ),
    )
    return result.rowcount or 0


@dataclass(frozen=True)
class LiveToken:
    id: int
    scope: str


async def find_live(db: AsyncSession, token: str) -> LiveToken | None:
    """The token's row while it can still be spent: not ended, not expired, not dead. Else None.

    The row is found by its hash and the hash compared again in constant time, so neither the
    lookup nor the compare tells a near miss from a far one.
    """
    if not token or len(token) > MAX_TOKEN_LENGTH:
        return None
    digest = hash_token(token)
    row = (
        await db.execute(select(PasswordResetToken).where(PasswordResetToken.token_hash == digest))
    ).scalar_one_or_none()
    if row is None or not hmac.compare_digest(row.token_hash, digest):
        return None
    if row.ended_at is not None or row.expires_at <= _utcnow() or row.failures >= MAX_FAILURES:
        return None
    return LiveToken(id=row.id, scope=row.scope)


async def reserve_attempt(db: AsyncSession, live: LiveToken) -> bool:
    """Take one of the token's `MAX_FAILURES` second-factor attempts before the code is checked.

    One conditional UPDATE: of requests at once only `MAX_FAILURES` get an attempt, whatever they
    read first. False when none is left (or the token ended meanwhile): the same refusal as a dead
    token. The caller commits it before checking the code; a right code gives it back in `spend`.
    """
    result = cast(
        CursorResult[Any],
        await db.execute(
            update(PasswordResetToken)
            .where(
                PasswordResetToken.id == live.id,
                PasswordResetToken.ended_at.is_(None),
                PasswordResetToken.expires_at > _utcnow(),
                PasswordResetToken.failures < MAX_FAILURES,
            )
            .values(failures=PasswordResetToken.failures + 1)
            .execution_options(synchronize_session=False)
        ),
    )
    return result.rowcount == 1


async def release_attempt(db: AsyncSession, live: LiveToken) -> None:
    """Give back an attempt `reserve_attempt` took and no code was checked against."""
    await db.execute(
        update(PasswordResetToken)
        .where(PasswordResetToken.id == live.id, PasswordResetToken.failures > 0)
        .values(failures=PasswordResetToken.failures - 1)
        .execution_options(synchronize_session=False)
    )


async def spend(db: AsyncSession, live: LiveToken, *, reserved: bool = False) -> bool:
    """End the token, only while it is still live, in one conditional UPDATE; then every other one.

    Of two requests carrying one token the database lets one spend it (`spend_totp_step`'s shape).
    `reserved`: this request holds an attempt (`reserve_attempt`) and its code was right, so the
    attempt is given back and the token may stand at `MAX_FAILURES` with it.
    """
    now = _utcnow()
    attempts = (
        PasswordResetToken.failures <= MAX_FAILURES
        if reserved
        else PasswordResetToken.failures < MAX_FAILURES
    )
    values: dict[str, Any] = {"ended_at": now, "spent_at": now}
    if reserved:
        values["failures"] = PasswordResetToken.failures - 1
    result = cast(
        CursorResult[Any],
        await db.execute(
            update(PasswordResetToken)
            .where(
                PasswordResetToken.id == live.id,
                PasswordResetToken.ended_at.is_(None),
                PasswordResetToken.expires_at > now,
                attempts,
            )
            .values(values)
            .execution_options(synchronize_session=False)
        ),
    )
    if result.rowcount != 1:
        return False
    await end_all(db, now)
    return True


async def opens_setup(db: AsyncSession, token: str) -> bool:
    """Whether `token` is the newest link's, a `full` one whose grant runs (`SETUP_GRANT_MINUTES`).

    The 2FA reset of a `full` link leaves an unfinished setup, which asks the setup token where one
    is demanded (#2628); its own token stands in for it, so a hosted owner who lost 2FA finishes the
    wizard with the link billing mailed. Only the newest row counts: a newer link, a finished setup
    (`drop_ended`), a revoke or the host's 2FA reset (`end_setup_grant`) ends the grant. Only a
    spent link counts (`spent_at`): one that was revoked, or ended unspent by a 2FA reset, a new
    password or a sign-out everywhere, opens nothing. The wizard still asks the account's password. One row is
    read and its hash compared in constant time.
    """
    return await _granting_row(db, token) is not None


async def _granting_row(db: AsyncSession, token: str) -> PasswordResetToken | None:
    """The newest link's row when `token` is its and the row's setup grant runs, else None."""
    if not token or len(token) > MAX_TOKEN_LENGTH:
        return None
    # Fresh (`populate_existing`): under the setup lock this reads the row again, and the session
    # still holds the copy its token check loaded before the wait, which a revoke or the host's 2FA
    # reset committed in between would leave stale (#2632).
    newest = (
        await db.execute(
            select(PasswordResetToken)
            .order_by(PasswordResetToken.id.desc())
            .limit(1)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if newest is None or not hmac.compare_digest(newest.token_hash, hash_token(token)):
        return None
    now = _utcnow()
    if (
        newest.scope == "full"
        and newest.spent_at is not None
        and newest.ended_at is not None
        and newest.spent_at > now - timedelta(minutes=SETUP_GRANT_MINUTES)
        and newest.spent_at <= now + timedelta(minutes=SETUP_GRANT_CLOCK_SLACK_MINUTES)
        and newest.ended_at > now - timedelta(minutes=SETUP_GRANT_CAP_MINUTES)
    ):
        return newest
    return None


async def renew_setup_grant(db: AsyncSession, token: str) -> None:
    """A successful setup step with a granting link's token restarts its hour from now (#2628).

    The grant counts from the last step that got through, not only from the spend: an owner who
    scanned the QR code at minute 55 can still confirm at minute 70. A token whose grant has run
    out, been ended (`end_setup_grant`) or passed to a newer link renews nothing, and the hour is
    set to start now, never later. A spend or a renewal stamped more than
    `SETUP_GRANT_CLOCK_SLACK_MINUTES` in the future (the clock was set back after it) counts as
    ended, so a clock set back can end a grant or stretch it by at most that slack, and no renewal carries a grant
    past `SETUP_GRANT_CAP_MINUTES` from the spend (`ended_at`, which a renewal leaves alone).
    The caller commits it with the step, under the setup lock.
    """
    row = await _granting_row(db, token)
    if row is None:
        return
    await db.execute(
        update(PasswordResetToken)
        .where(PasswordResetToken.id == row.id, PasswordResetToken.spent_at.is_not(None))
        .values(spent_at=_utcnow())
        .execution_options(synchronize_session=False)
    )


async def end_setup_grant(db: AsyncSession) -> None:
    """A revoke or the host's 2FA reset ends a spent `full` link's setup grant: no row is spent (#2628)."""
    await db.execute(
        update(PasswordResetToken)
        .where(PasswordResetToken.spent_at.is_not(None))
        .values(spent_at=None)
        .execution_options(synchronize_session=False)
    )


async def drop_ended(db: AsyncSession) -> None:
    """Delete every link that can no longer be spent: a finished setup ends a `full` link's grant."""
    await db.execute(
        delete(PasswordResetToken)
        .where(PasswordResetToken.ended_at.is_not(None))
        .execution_options(synchronize_session=False)
    )


@dataclass(frozen=True)
class Cleared:
    passkeys: int
    sessions: int
    api_keys: int


async def clear_two_factor(db: AsyncSession, user: AuthUser) -> Cleared:
    """The 2FA reset: back to the setup wizard. `scripts.reset_2fa` and a full-scope link both.

    totp_enabled=False flips `is_setup_complete()` so the app re-opens enrolment; the secret, its
    last step and the recovery codes go. A lock from wrong sign-ins ends (#1978). A passkey and a
    named API key each sign in without the password or a code, so every passkey goes and every API
    key is switched off (#1584), and every session ends. A reset link still open ends too: after
    the host's 2FA reset it would set a password without asking a code. Nothing is committed here.
    """
    await end_all(db)
    user.totp_enabled = False
    user.totp_secret = None
    user.last_totp_step = None
    user.failed_attempts = 0
    user.locked_until = None
    await db.execute(delete(RecoveryCode).where(RecoveryCode.user_id == user.id))
    passkeys = cast(
        CursorResult[Any],
        await db.execute(
            delete(AuthWebAuthnCredential).where(AuthWebAuthnCredential.user_id == user.id)
        ),
    )
    sessions = cast(
        CursorResult[Any],
        await db.execute(delete(AuthSession).where(AuthSession.user_id == user.id)),
    )
    n_keys = await revoke_all_api_keys(db)
    return Cleared(passkeys=passkeys.rowcount or 0, sessions=sessions.rowcount or 0, api_keys=n_keys)
