"""THE APP LOCK, HELD BY THE SERVER TOO (#2270).

The app lock is a passkey prompt in front of a session that is signed in. The screen side locks in
the browser; this is the server side: a browser that locks tells the server (`POST /auth/app-lock`),
and from then on `enforce_auth` answers that session 423 on every route but the few the lock screen
needs, so no request of the locked session reads or changes the reader's data.

A session is named by its token's hash, never by its row id: SQLite may hand a deleted row's id to
the next session, and a fresh sign-in must never be born locked. The unlock (a passed passkey) issues
a new session token (#1767), so the new session is not locked and the old one is revoked; signing out
and in again gives a new session too. The locked hashes live in one setting of their own, pruned to
the live sessions at every lock, so no migration is needed.
"""

from __future__ import annotations

import json
import logging

from sqlalchemy import insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.app_setting import AppSetting
from app.models.auth import AuthSession
from app.services.auth_service import _utcnow

logger = logging.getLogger(__name__)

LOCKED_KEY = "auth.app_locked_sessions"
#: Tries of the compare-and-swap in `lock` before it gives up; the browser tries the call again.
_LOCK_TRIES = 5
_warned_unreadable = False


async def _stored(db: AsyncSession) -> str | None:
    """The setting's text as the database holds it now, past the session's identity map."""
    query = select(AppSetting.value).where(AppSetting.key == LOCKED_KEY)
    return (await db.execute(query)).scalar_one_or_none()


def _read(text: str | None) -> set[str]:
    global _warned_unreadable
    if text is None:
        return set()
    try:
        value = json.loads(text)
    except ValueError:
        value = None
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        # Only `lock` writes this. Failing closed here would lock every session out, a new sign-in
        # included, with nothing left that could open it; the next lock writes the setting anew.
        if not _warned_unreadable:
            _warned_unreadable = True
            logger.warning("The app lock's sessions do not read; no session counts as locked.")
        return set()
    return set(value)


async def is_locked(db: AsyncSession, token_hash: str) -> bool:
    """Whether the session with this token hash has been locked and not unlocked since."""
    return token_hash in _read(await _stored(db))


async def lock(db: AsyncSession, session: AuthSession) -> None:
    """Lock this session; the caller commits. Hashes of sessions that ended are dropped.

    A compare-and-swap on the setting's text, so two sessions locking at once both stay locked: the
    write that finds the text changed since its read reads again (a lost update would fail open).
    """
    now = _utcnow()
    live = set(
        (
            await db.execute(
                select(AuthSession.token_hash).where(
                    AuthSession.revoked_at.is_(None),
                    AuthSession.expires_at > now,
                )
            )
        ).scalars()
    )
    for _ in range(_LOCK_TRIES):
        before = await _stored(db)
        after = json.dumps(sorted((_read(before) & live) | {session.token_hash}))
        if before is None:
            try:
                async with db.begin_nested():
                    await db.execute(insert(AppSetting).values(key=LOCKED_KEY, value=after))
            except IntegrityError:
                continue
            return
        swapped = await db.execute(
            update(AppSetting)
            .where(AppSetting.key == LOCKED_KEY, AppSetting.value == before)
            .values(value=after)
            .execution_options(synchronize_session=False)
        )
        if swapped.rowcount == 1:  # type: ignore[attr-defined]  # CursorResult of an UPDATE
            return
    raise RuntimeError("The app lock's setting kept changing under the lock; try again.")
