"""What one hosted installation may send through the hosting side's mail server (#2334).

Every mail handed to that server is counted first in this installation's own database and refused
past SMTP_HOSTED_PER_HOUR, SMTP_HOSTED_PER_DAY or SMTP_HOSTED_RECIPIENTS_PER_DAY (the recipient
rule), with one sentence. Why, and the known gap (a restore), in docs/rules/import-and-reports.md.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.timezone import now_utc
from app.models.app_setting import AppSetting
from app.services import outbound_destination

# The past 24 hours' sends as [time, address digest]; not in DB_MANAGED_KEYS, so no route reaches it.
SENDS_KEY = "mail.hosted_sends"

_HOUR = timedelta(hours=1)
_DAY = timedelta(hours=24)

# One process per installation: two sends at once cannot both take the last place.
_lock = asyncio.Lock()


class MailLimitReached(Exception):
    """``str()`` is the sentence the user reads; ``reason`` is ``hour``, ``day`` or ``recipients``."""

    def __init__(self, sentence: str, *, reason: str) -> None:
        super().__init__(sentence)
        self.reason = reason


def _digest(address: str) -> str:
    return hashlib.sha256(address.strip().lower().encode("utf-8")).hexdigest()[:32]


def applies() -> bool:
    return outbound_destination.hosting_side_mail_server() is not None


async def _recent(db: AsyncSession, now: datetime) -> list[tuple[datetime, str]] | None:
    """The past 24 hours' sends; None when the row is not one this module wrote."""
    row = await db.get(AppSetting, SENDS_KEY)
    if row is None:
        return []
    try:
        stored = json.loads(row.value)
        sends = [(datetime.fromisoformat(at), str(digest)) for at, digest in stored]
    except (ValueError, TypeError, AttributeError):
        return None
    return [(at, digest) for at, digest in sends if now - at < _DAY]


def _full_day(now: datetime) -> list[tuple[datetime, str]]:
    """An unreadable log counts as a full day from now, never as empty (that reopens every limit)."""
    return [(now, "")] * get_settings().SMTP_HOSTED_PER_DAY


async def _write(db: AsyncSession, sends: list[tuple[datetime, str]]) -> None:
    value = json.dumps([[at.isoformat(), known] for at, known in sends])
    row = await db.get(AppSetting, SENDS_KEY)
    if row is None:
        db.add(AppSetting(key=SENDS_KEY, value=value))
    else:
        row.value = value
    await db.commit()


def _refusal(
    sends: list[tuple[datetime, str]], digest: str, now: datetime
) -> MailLimitReached | None:
    settings = get_settings()
    per_hour = settings.SMTP_HOSTED_PER_HOUR
    per_day = settings.SMTP_HOSTED_PER_DAY
    recipients = settings.SMTP_HOSTED_RECIPIENTS_PER_DAY
    if sum(1 for at, _ in sends if now - at < _HOUR) >= per_hour:
        return MailLimitReached(
            f"This installation has sent its limit of {per_hour} emails in the past hour; "
            "please try again later.",
            reason="hour",
        )
    if len(sends) >= per_day:
        return MailLimitReached(
            f"This installation has sent its limit of {per_day} emails in the past 24 hours; "
            "please try again tomorrow.",
            reason="day",
        )
    addresses = {known for _, known in sends}
    if digest not in addresses and len(addresses) >= recipients:
        return MailLimitReached(
            f"This installation has emailed its limit of {recipients} different addresses in the "
            "past 24 hours; send to an address used in that time, or try again tomorrow.",
            reason="recipients",
        )
    return None


async def check(recipient: str) -> None:
    """Raise as ``reserve`` would, counting nothing: for a caller with a render before the send."""
    if not applies():
        return
    from app.core.database import AsyncSessionLocal

    now = now_utc()
    async with _lock, AsyncSessionLocal() as db:
        sends = await _recent(db, now)
        refusal = _refusal(_full_day(now) if sends is None else sends, _digest(recipient), now)
    if refusal:
        raise refusal


async def reserve(recipient: str) -> None:
    """Count one mail to ``recipient`` in a session of its own, or raise and count nothing."""
    if not applies():
        return
    from app.core.database import AsyncSessionLocal

    now = now_utc()
    digest = _digest(recipient)
    async with _lock, AsyncSessionLocal() as db:
        sends = await _recent(db, now)
        if sends is None:
            # Written back, so the full day ages out instead of holding every mail for good.
            sends = _full_day(now)
            await _write(db, sends)
        refusal = _refusal(sends, digest, now)
        if refusal:
            raise refusal
        sends.append((now, digest))
        await _write(db, sends)
