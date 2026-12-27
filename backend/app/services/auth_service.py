from __future__ import annotations

"""Authentication service: user management, sessions, 2FA and lockout.

Single-user: there is at most one :class:`AuthUser`. The service encapsulates
all DB mutations around login so endpoints stay thin. Timestamps are
naive-UTC, consistent with the existing ``DateTime`` columns.
"""

import asyncio
import logging
import math
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy import CursorResult, and_, case, delete, func, null, or_, select, update
from sqlalchemy import inspect as sa_inspect
from sqlalchemy import text as sa_text
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

from app.core import security
from app.core.best_effort_commit import LOCK_WAIT_BUDGET_MS
from app.core.config import get_settings
from app.models.auth import AuthSession, AuthUser, LoginAudit, RecoveryCode

ISSUER = "Balance"
logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    """Naive-UTC timestamp (consistent with the DateTime columns)."""
    return datetime.now(tz=UTC).replace(tzinfo=None)


def _is_sqlite_locked_error(exc: OperationalError) -> bool:
    return "database is locked" in str(exc).lower()


async def _commit_session_touch_with_retry(
    db: AsyncSession,
    *,
    session_id: int,
    now: datetime,
    idle_timeout_minutes: int,
) -> None:
    """Best-effort commit for auth-session idle-window updates.

    A transient SQLite write lock should not fail the whole API request.
    We retry once with a direct UPDATE; if the lock persists, we skip the
    touch update and keep the session valid for this request.
    """
    try:
        # THE SHORT BUDGET (#403, remedy b): the touch is best-effort by design — the guard
        # below already skips it under a held lock — but the skip could only engage after the
        # full 15s busy wait, so every authenticated request froze for the length of any long
        # writer. One second is 30x the p99 of a healthy commit and still tolerant of a briefly
        # busy writer; on a miss the guard skips and the idle window slides on the next quiet
        # request. Set on the SAME pinned connection the commit will use; the pool restores 15000
        # at that connection's next checkout (`core/database.py`), so the short budget cannot
        # leak into any other statement.
        await db.execute(sa_text(f"PRAGMA busy_timeout = {LOCK_WAIT_BUDGET_MS}"))
        await db.commit()
        return
    except OperationalError as exc:
        if not _is_sqlite_locked_error(exc):
            raise
        await db.rollback()

    # Small backoff: let concurrent writers release the lock.
    await asyncio.sleep(0.05)

    try:
        # The rollback returned the pinned connection; this retry checks one out again, at the
        # 15000 every checkout starts with — so the budget must be re-applied here or the retry
        # leg alone reintroduces the 15s freeze.
        await db.execute(sa_text(f"PRAGMA busy_timeout = {LOCK_WAIT_BUDGET_MS}"))
        await db.execute(
            update(AuthSession)
            .where(AuthSession.id == session_id)
            .values(
                last_seen_at=now,
                idle_expires_at=now + timedelta(minutes=idle_timeout_minutes),
            )
        )
        await db.commit()
    except OperationalError as retry_exc:
        if not _is_sqlite_locked_error(retry_exc):
            raise
        await db.rollback()
        logger.warning(
            "Skipped auth session touch due SQLite lock (session_id=%s).",
            session_id,
        )



ONE_ACCOUNT_ID = 1  # the key of Balance's one account (#2623); see `create_user`


async def get_user(db: AsyncSession, *, fresh: bool = False) -> AuthUser | None:
    """The (only) user, or ``None`` on a fresh install; ``fresh`` reloads one the session holds."""
    query = select(AuthUser).limit(1)
    if fresh:
        query = query.execution_options(populate_existing=True)
    result = await db.execute(query)
    return result.scalar_one_or_none()


#: The one key of the setup steps' transaction-scoped advisory lock on PostgreSQL (#2625).
SETUP_ADVISORY_LOCK_KEY = 0x42414C414E434531  # "BALANCE1"

#: The longest a setup step waits for a lock on PostgreSQL, SQLite's busy timeout (#2632): a stuck
#: holder of the setup lock refuses the step (`SetupLockBusy`) instead of hanging it.
SETUP_LOCK_TIMEOUT_MS = 15_000

#: PostgreSQL's SQLSTATE `lock_not_available`, which a wait past `lock_timeout` raises.
_LOCK_NOT_AVAILABLE = "55P03"


class SetupLockUnavailable(RuntimeError):
    """The database is one the setup steps cannot serialise on, so setup is refused (#2625)."""


class SetupLockBusy(RuntimeError):
    """Another setup step held the lock past `SETUP_LOCK_TIMEOUT_MS`; this one is refused (#2632)."""


async def hold_the_write_lock(db: AsyncSession) -> None:
    """Serialise the setup steps for the rest of this session's transaction (#2623, #2625).

    THE SETUP IS CLAIMED ONCE. Two first-run requests both read "no account yet" and both went on:
    two `/setup` calls each inserted, two confirms each succeeded and the second replaced the
    recovery codes the first had just shown. Under this lock the second waits until the first has
    committed, and what it reads after it is what the first wrote, so it reads again
    (``get_user(db, fresh=True)``) and refuses.

    On SQLite the lock is the write lock, taken as ``BEGIN IMMEDIATE``; the wait is the
    connection's busy timeout. Under Python's sqlite3 a connection is in a transaction only once it
    wrote, and a write holds the lock already: then this is a no-op.

    On PostgreSQL it is ``pg_advisory_xact_lock`` on one fixed key, released by the transaction's
    commit or rollback. An advisory lock rather than ``SELECT … FOR UPDATE``, because the first
    claim has no row to lock: on an empty database FOR UPDATE locks nothing and both first runs
    would go on to the insert. Under PostgreSQL's READ COMMITTED every statement after the wait
    reads what the first request committed, so the fresh re-read sees its account (asserted by
    `test_the_setup_steps_run_under_read_committed_with_a_lock_timeout`). The wait is
    bounded: ``lock_timeout`` is set to `SETUP_LOCK_TIMEOUT_MS` for the rest of the transaction
    (``set_config(…, true)``, as ``SET LOCAL``), so no lock wait of the step, this one or a row's,
    outlasts it, and a timeout here raises `SetupLockBusy` (#2632).

    Any other database fails closed (`SetupLockUnavailable`): setup is refused, never run unlocked.
    """
    connection = await db.connection()
    dialect = connection.dialect.name
    if dialect == "postgresql":
        await connection.execute(
            select(func.set_config("lock_timeout", f"{SETUP_LOCK_TIMEOUT_MS}ms", True))
        )
        try:
            await connection.execute(select(func.pg_advisory_xact_lock(SETUP_ADVISORY_LOCK_KEY)))
        except DBAPIError as exc:
            if getattr(exc.orig, "sqlstate", None) == _LOCK_NOT_AVAILABLE:
                raise SetupLockBusy from exc
            raise
        return
    if dialect != "sqlite":
        raise SetupLockUnavailable(dialect)
    raw = await connection.get_raw_connection()
    if raw.driver_connection is not None and raw.driver_connection.in_transaction:
        return
    await connection.exec_driver_sql("BEGIN IMMEDIATE")


async def is_setup_complete(db: AsyncSession) -> bool:
    """True once there is a user with completed 2FA enrollment."""
    user = await get_user(db)
    return user is not None and user.totp_enabled


async def create_user(db: AsyncSession, username: str, password: str) -> AuthUser:
    """Create the user (only allowed if none exists yet).

    ONE ACCOUNT, BY ITS KEY (#2623). The account is always written as row `ONE_ACCOUNT_ID`, so a
    second insert collides on the primary key and fails with `IntegrityError` whatever raced it,
    without a schema change: a unique index on `auth_users` would be a contraction to the
    expand-only gate, and its upgrade floor would refuse a code-only rollback for an index no
    earlier code needs.
    """
    if await get_user(db) is not None:
        raise ValueError("A user already exists.")
    user = AuthUser(
        id=ONE_ACCOUNT_ID,
        username=username.strip(),
        password_hash=security.hash_password(password),
        totp_enabled=False,
    )
    db.add(user)
    await db.flush()
    return user


async def set_password(db: AsyncSession, user: AuthUser, password: str) -> None:
    user.password_hash = security.hash_password(password)
    await db.flush()



async def begin_totp_enrollment(db: AsyncSession, user: AuthUser) -> tuple[str, str]:
    """Generate a TOTP secret, store it encrypted and return ``(secret, uri)``.

    ``totp_enabled`` stays ``False`` until :func:`confirm_totp_enrollment` succeeds.
    """
    secret = security.generate_totp_secret()
    user.totp_secret = security.encrypt_secret(secret)
    user.totp_enabled = False
    await db.flush()
    uri = security.totp_provisioning_uri(secret, user.username, ISSUER)
    return secret, uri


async def confirm_totp_enrollment(
    db: AsyncSession, user: AuthUser, code: str
) -> list[str]:
    """Confirm enrollment with a TOTP code; return one-time recovery codes."""
    if not user.totp_secret:
        raise ValueError("No TOTP enrollment in progress.")
    secret = security.decrypt_secret(user.totp_secret)
    step = security.verify_totp_step(secret, code)
    if step is None:
        raise ValueError("Invalid verification code.")
    user.totp_enabled = True
    await db.flush()
    # The confirming code is spent, as a login spends one (#1379): its step is recorded, so the
    # same code is not accepted again by a sign-in or a step-up inside its window. Forward only and
    # not refused, like the new authenticator's confirm; on a first run the mark is empty.
    await spend_totp_step(db, user, step)
    return await _regenerate_recovery_codes(db, user)


async def _regenerate_recovery_codes(db: AsyncSession, user: AuthUser) -> list[str]:
    """Replace all recovery codes; return the raw codes once."""
    await db.execute(delete(RecoveryCode).where(RecoveryCode.user_id == user.id))
    await db.flush()
    raw_codes = security.generate_recovery_codes()
    now = _utcnow()
    for raw in raw_codes:
        db.add(
            RecoveryCode(
                user_id=user.id,
                code_hash=security.hash_recovery_code(raw),
                created_at=now,
            )
        )
    await db.flush()
    return raw_codes


async def regenerate_recovery_codes(db: AsyncSession, user: AuthUser) -> list[str]:
    """Replace the whole set and return the new codes once (#1068). The old set stops working here."""
    return await _regenerate_recovery_codes(db, user)


async def count_recovery_codes(db: AsyncSession, user: AuthUser) -> tuple[int, int]:
    """(unused, issued) for the current set — the count a reader checks on the day the phone is gone."""
    rows = (
        await db.execute(select(RecoveryCode.used_at).where(RecoveryCode.user_id == user.id))
    ).scalars().all()
    return sum(1 for used_at in rows if used_at is None), len(rows)



def is_locked(user: AuthUser) -> bool:
    return user.locked_until is not None and user.locked_until > _utcnow()


async def register_failed_attempt(db: AsyncSession, user: AuthUser) -> None:
    """Count a failure; the limit locks the account for `LOGIN_LOCKOUT_MINUTES`.

    A lock that has passed starts the count again (#1760). One UPDATE counts on the stored row
    (#2142), so failures at once each count and one loaded before a sign-in cleared it adds one.
    """
    settings = get_settings()
    now = _utcnow()
    passed = and_(AuthUser.locked_until.is_not(None), AuthUser.locked_until <= now)
    count = case((passed, 1), else_=AuthUser.failed_attempts + 1)
    lock = now + timedelta(minutes=settings.LOGIN_LOCKOUT_MINUTES)
    stored = (
        await db.execute(
            update(AuthUser)
            .where(AuthUser.id == user.id)
            .values(
                failed_attempts=count,
                locked_until=case(
                    (count >= settings.LOGIN_MAX_FAILED_ATTEMPTS, lock),
                    (passed, null()),
                    else_=AuthUser.locked_until,
                ),
            )
            .returning(AuthUser.failed_attempts, AuthUser.locked_until)
            .execution_options(synchronize_session=False)
        )
    ).one()
    set_committed_value(user, "failed_attempts", stored.failed_attempts)
    set_committed_value(user, "locked_until", stored.locked_until)


# While 2FA is unconfirmed the setup steps check the account's password; these columns count its
# wrong passwords from any address, each past the limit doubling the wait up to the lockout's
# minutes. A quiet spell of that ceiling restarts the count; a finished setup or 2FA reset clears it.
SETUP_BRAKE_FIRST_WAIT_S = 30


def setup_brake_wait(failures: int) -> timedelta:
    """The wait the setup's `failures`-th wrong password in a row puts before the next check."""
    settings = get_settings()
    over = failures - settings.LOGIN_MAX_FAILED_ATTEMPTS
    if over < 0:
        return timedelta(0)
    ceiling = settings.LOGIN_LOCKOUT_MINUTES * 60
    return timedelta(seconds=min(ceiling, SETUP_BRAKE_FIRST_WAIT_S * 2 ** min(over, 16)))


def setup_brake_seconds_left(user: AuthUser) -> int:
    """Whole seconds before the setup checks this account's password again; 0 when it does now."""
    if user.locked_until is None:
        return 0
    left = (user.locked_until - _utcnow()).total_seconds()
    # Never past the ceiling, even when the clock was set back after the wait was stored.
    return max(0, min(get_settings().LOGIN_LOCKOUT_MINUTES * 60, math.ceil(left)))


async def register_failed_setup_attempt(db: AsyncSession, user: AuthUser) -> None:
    """Count a wrong password at setup on the account; the caller holds the setup's write lock.

    Called only on a fresh read under `hold_the_write_lock`, so the count read here is the stored
    one and no other setup step writes it in between. Nothing is committed here.
    """
    now = _utcnow()
    ceiling = timedelta(minutes=get_settings().LOGIN_LOCKOUT_MINUTES)
    quiet = user.locked_until is not None and user.locked_until + ceiling <= now
    failures = 1 if quiet else (user.failed_attempts or 0) + 1
    user.failed_attempts = failures
    user.locked_until = now + setup_brake_wait(failures)


async def reset_failed_attempts(db: AsyncSession, user: AuthUser) -> None:
    """One UPDATE, as a failure counts: the loaded row left a newer count or lock (#2166)."""
    now = _utcnow()
    await db.execute(
        update(AuthUser)
        .where(AuthUser.id == user.id)
        .values(failed_attempts=0, locked_until=None, last_login_at=now)
        .execution_options(synchronize_session=False)
    )
    set_committed_value(user, "failed_attempts", 0)
    set_committed_value(user, "locked_until", None)
    set_committed_value(user, "last_login_at", now)



async def spend_totp_step(db: AsyncSession, user: AuthUser, step: int) -> bool:
    """Spend a code's 30-second step, only when it is newer than the last one spent (#1379).

    One conditional UPDATE checks and writes `last_totp_step`, and succeeds only when it moved the
    mark, so the database decides which request spends a code: a check on the loaded row let two
    requests spend one. The loaded row follows the new mark without being marked dirty, so no
    later flush writes it again.
    """
    result = cast(
        CursorResult[Any],
        await db.execute(
            update(AuthUser)
            .where(
                AuthUser.id == user.id,
                or_(AuthUser.last_totp_step.is_(None), AuthUser.last_totp_step < step),
            )
            .values(last_totp_step=step)
            .execution_options(synchronize_session=False)
        ),
    )
    if result.rowcount != 1:
        return False
    set_committed_value(user, "last_totp_step", step)
    return True



async def consume_recovery_code(db: AsyncSession, user: AuthUser, code: str) -> bool:
    """Consume an unused recovery code. True on success.

    The code is spent by one conditional UPDATE that matches the row only while it is unused
    (#1766), and only a request whose UPDATE moved it goes on: of two requests carrying the same
    code, the database lets one spend it and the other matches no row. `spend_totp_step`'s shape.
    """
    result = await db.execute(
        select(RecoveryCode).where(
            RecoveryCode.user_id == user.id, RecoveryCode.used_at.is_(None)
        )
    )
    for rc in result.scalars():
        if security.verify_recovery_code(rc.code_hash, code):
            now = _utcnow()
            spent = cast(
                CursorResult[Any],
                await db.execute(
                    update(RecoveryCode)
                    .where(RecoveryCode.id == rc.id, RecoveryCode.used_at.is_(None))
                    .values(used_at=now)
                    .execution_options(synchronize_session=False)
                ),
            )
            if spent.rowcount != 1:
                return False
            set_committed_value(rc, "used_at", now)
            return True
    return False



async def create_session(
    db: AsyncSession,
    user: AuthUser,
    ip_address: str | None,
    user_agent: str | None,
) -> tuple[str, AuthSession]:
    """Create a new session. Returns ``(raw_token, session)``."""
    settings = get_settings()
    raw_token, token_hash = security.generate_session_token()
    now = _utcnow()
    session = AuthSession(
        user_id=user.id,
        token_hash=token_hash,
        created_at=now,
        expires_at=now + timedelta(minutes=settings.SESSION_ABSOLUTE_TIMEOUT_MINUTES),
        idle_expires_at=now + timedelta(minutes=settings.SESSION_IDLE_TIMEOUT_MINUTES),
        last_seen_at=now,
        csrf_token=security.generate_session_token()[0][:43],
        ip_address=(ip_address or None),
        user_agent=(user_agent[:255] if user_agent else None),
    )
    db.add(session)
    await db.flush()
    return raw_token, session


#: The least a request moves a session's idle window by (#2696): a smaller slide is not written.
#: A tenth of the idle timeout where that is shorter, so a one-minute timeout still slides.
SESSION_TOUCH_STEP = timedelta(seconds=60)


async def get_valid_session(db: AsyncSession, raw_token: str) -> AuthSession | None:
    """Validate a session token and slide the idle window. ``None`` if invalid."""
    if not raw_token:
        return None
    token_hash = security.hash_session_token(raw_token)
    result = await db.execute(
        select(AuthSession).where(AuthSession.token_hash == token_hash)
    )
    session = result.scalar_one_or_none()
    if session is None:
        return None
    now = _utcnow()
    if session.revoked_at is not None:
        return None
    if session.expires_at <= now or session.idle_expires_at <= now:
        return None
    # Slide the idle window on activity — unless the slide would move its end by less than a step
    # (#2696). The dashboard's first load is some forty requests in two seconds, and each one wrote
    # and committed this row. Skipped, the window ends at most one step earlier than a write on
    # every request would make it, never later; a window that must move further (a request after
    # the step) or that ends later than now + idle (a shorter idle timeout than the one it was
    # written under, a clock set back) is written at once.
    settings = get_settings()
    idle = timedelta(minutes=settings.SESSION_IDLE_TIMEOUT_MINUTES)
    if timedelta(0) <= now + idle - session.idle_expires_at < min(SESSION_TOUCH_STEP, idle / 10):
        # Nothing to write, but the read still ends here, as the touch's commit ended it: the
        # connection goes back to the pool until the endpoint asks, so a burst of requests holds
        # no more connections than it did, and opens none beyond the pool's.
        await db.commit()
        return session
    session.last_seen_at = now
    session.idle_expires_at = now + idle
    # Commit immediately so the write lock is released before the endpoint
    # runs its own commit — with best-effort retry/fallback for transient locks.
    await _commit_session_touch_with_retry(
        db,
        session_id=session.id,
        now=now,
        idle_timeout_minutes=settings.SESSION_IDLE_TIMEOUT_MINUTES,
    )
    # When _commit_session_touch_with_retry had to rollback (SQLite lock),
    # SQLAlchemy expires all attributes on the session object.  Accessing
    # any attribute outside the async greenlet then raises MissingGreenlet.
    # Refresh here (still inside async context) to avoid that.
    if sa_inspect(session).expired:
        await db.refresh(session)
    return session


async def revoke_session(db: AsyncSession, session: AuthSession) -> None:
    session.revoked_at = _utcnow()
    await db.flush()


async def revoke_presented_session(db: AsyncSession, raw_token: str) -> None:
    """Revoke the session a sign-in request brought with it, if its cookie names one (#1767).

    A sign-in issues a new session; the one the browser held before it ends here, whether it was
    still valid or not.
    """
    if not raw_token:
        return
    await db.execute(
        update(AuthSession)
        .where(
            AuthSession.token_hash == security.hash_session_token(raw_token),
            AuthSession.revoked_at.is_(None),
        )
        .values(revoked_at=_utcnow())
        .execution_options(synchronize_session=False)
    )


async def reissue_session(
    db: AsyncSession,
    user: AuthUser,
    session_id: int,
    ip_address: str | None,
    user_agent: str | None,
) -> tuple[str, AuthSession] | None:
    """A new session token after a re-confirmation, and the session it ran in revoked (#1767).

    It keeps the old one's CSRF token (that guards against another site's request, not a stolen
    cookie), so an open screen goes on. None, writing nothing, once the old one has ended (#2142):
    one UPDATE revokes it only while live, so a sign-out committed meanwhile is not undone.
    """
    now = _utcnow()
    previous = await db.get(AuthSession, session_id)
    ended = cast(
        CursorResult[Any],
        await db.execute(
            update(AuthSession)
            .where(
                AuthSession.id == session_id,
                AuthSession.revoked_at.is_(None),
                AuthSession.expires_at > now,
                AuthSession.idle_expires_at > now,
            )
            .values(revoked_at=now)
            .execution_options(synchronize_session=False)
        ),
    )
    if previous is None or ended.rowcount != 1:
        return None
    set_committed_value(previous, "revoked_at", now)
    raw_token, session = await create_session(db, user, ip_address, user_agent)
    session.csrf_token = previous.csrf_token
    await db.flush()
    return raw_token, session


async def revoke_all_sessions(
    db: AsyncSession, user: AuthUser, *, except_id: int | None = None
) -> None:
    result = await db.execute(
        select(AuthSession).where(
            AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None)
        )
    )
    now = _utcnow()
    for session in result.scalars():
        if except_id is not None and session.id == except_id:
            continue
        session.revoked_at = now
    await db.flush()



async def record_audit(
    db: AsyncSession,
    *,
    username: str | None,
    event: str,
    success: bool,
    ip_address: str | None,
    user_agent: str | None,
) -> None:
    db.add(
        LoginAudit(
            username=(username[:64] if username else None),
            event=event[:40],
            success=success,
            ip_address=(ip_address or None),
            user_agent=(user_agent[:255] if user_agent else None),
            created_at=_utcnow(),
        )
    )
    await db.flush()
