"""The public waitlist (#2080). THE ONE WRITER: `request_confirmation` adds a pending row, `confirm`
(the own click) sets the consent; with no outbox fallback, a signup that cannot be mailed is refused.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import smtplib
import ssl
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formatdate, make_msgid, parseaddr
from html import escape
from pathlib import Path
from urllib.parse import quote

from sqlalchemy import ColumnElement, Select, delete, func, or_, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.timezone import local_date_of, now_utc
from app.models.app_setting import AppSetting
from app.models.waitlist_signup import WaitlistSignup, WaitlistUnsubscribe
from app.services import brand_colors as bc
from app.services import outbound_destination, waitlist_key
from app.services.outbound_destination import check_address

logger = logging.getLogger(__name__)

LOCALES = ("en", "nl", "de")
#: ASCII, as smtplib sends it: a name, comment or <> form would reach a mailbox no limit counted.
ADDRESS = re.compile(
    r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*"
    r"@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+\Z"
)
#: One confirmation mail per address a day (point 7); the owner's terms below (point 15).
_RESEND_AFTER = timedelta(hours=24)
PENDING_KEPT = timedelta(days=7)
CONFIRMED_KEPT = timedelta(days=730)
AFTER_LAUNCH_KEPT = timedelta(days=30)
UNSUBSCRIBED_KEPT = timedelta(days=730)
#: The newest launch run: the rows and fingerprints go 30 days after it.
LAUNCH_SETTING = "waitlist.launch_mailed_at"
FIRST_MAILS_PER_RUN = 200
_BATCH = 50
_REFUSED_BATCHES = 3
_ADDRESS_GONE = frozenset({"5.1.1", "5.1.2", "5.1.3", "5.1.6", "5.1.10"})
_ENHANCED_CODE = re.compile(r"(?<![\w.])[245]\.\d{1,3}\.\d{1,3}(?![\w.])")
_NOT_THERE = re.compile(  # without an enhanced code, a reply that says the mailbox is not there (#2165)
    r"\b(?:user|mailbox|recipient|address|account)\b[^.;\n]{0,40}?\b(?:unknown|not found|does ?n[o']t exist|not local)\b"
    r"|\b(?:unknown|no such|invalid) (?:user|mailbox|recipient|address)\b|\bunrou?teable address\b",
    re.IGNORECASE,
)

_TEXTS: dict[str, dict[str, str]] = json.loads(
    (Path(__file__).resolve().parents[1] / "data" / "waitlist_texts.json").read_text(encoding="utf-8")
)


class MailerMissing(Exception):
    """No mail server is set (`SMTP_HOST`)."""


class MailNotSent(Exception):
    """The mail server could not be reached, refused the destination rule, or refused the mail."""


class MailRefused(MailNotSent):
    """The mailbox is gone for good (or the address could never be sent): no retry changes that."""


def text(locale: str | None, key: str) -> str:
    return _TEXTS[locale if locale in LOCALES else "en"][key]


def page_locale(locale: str | None) -> str:
    return locale if locale in LOCALES else "en"


def mailer_ready() -> bool:
    return bool(get_settings().SMTP_HOST.strip())


def public_base() -> str:
    return get_settings().FOUNDING_REDIRECT_BASE.rstrip("/")


def link(purpose: str, token: str, locale: str | None) -> str:
    return f"{public_base()}/api/v1/waitlist/{purpose}?token={quote(token)}&lang={page_locale(locale)}"


@dataclass(frozen=True)
class Outgoing:
    to: str
    subject: str
    before: tuple[str, ...]
    #: (label, url): the confirmation link, a button in the HTML part.
    action: tuple[str, str] | None
    after: tuple[str, ...]
    unsubscribe_url: str
    locale: str


def _html(mail: Outgoing) -> str:
    def paragraphs(texts: tuple[str, ...]) -> str:
        return "".join(
            f'<p style="margin:0 0 14px;font-size:15px;line-height:1.55;color:{bc.TEXT_PRIMARY};">'
            f"{escape(p).replace(chr(10), '<br />')}</p>"
            for p in texts
        )

    action = ""
    if mail.action:
        label, url = mail.action
        action = (
            f'<p style="margin:4px 0 18px;"><a href="{escape(url)}" style="display:inline-block;'
            f"background:{bc.ACCENT};color:{bc.WHITE};padding:12px 20px;border-radius:999px;"
            f'text-decoration:none;font-weight:600;">{escape(label)}</a></p>'
        )
    footer = (
        f'<p style="margin:18px 0 0;font-size:12px;color:{bc.TEXT_MUTED};">'
        f'{escape(text(mail.locale, "footer_unsubscribe"))} '
        f'<a href="{escape(mail.unsubscribe_url)}" style="color:{bc.TEXT_MUTED};">'
        f'{escape(text(mail.locale, "unsubscribe_link"))}</a></p>'
    )
    return (
        f'<html lang="{mail.locale}"><body style="margin:0;padding:24px 12px;background:{bc.BG_BASE};'
        'font-family:Segoe UI,Arial,sans-serif;"><div style="max-width:560px;margin:0 auto;'
        f'background:{bc.WHITE};border:1px solid {bc.BORDER};border-radius:14px;padding:24px;">'
        f"{paragraphs(mail.before)}{action}{paragraphs(mail.after)}{footer}</div></body></html>"
    )


def _plain(mail: Outgoing) -> str:
    parts = [*mail.before, *([mail.action[1]] if mail.action else []), *mail.after]
    parts.append(f"{text(mail.locale, 'footer_unsubscribe')}\n{mail.unsubscribe_url}")
    return "\n\n".join(parts)


def _message(mail: Outgoing, sender: str) -> MIMEMultipart:
    message = MIMEMultipart("alternative")
    # One line, whatever the owner typed: a CR or LF in a header is a second header.
    message["Subject"] = " ".join(mail.subject.split())
    message["From"] = sender
    message["To"] = mail.to
    message["Date"] = formatdate(localtime=False)
    # The sender's domain, never this machine's name, which `make_msgid` would put there.
    message["Message-ID"] = make_msgid(domain=parseaddr(sender)[1].rpartition("@")[2] or "localhost")
    # RFC 8058: the mail program's own unsubscribe button posts here, one click, no page.
    message["List-Unsubscribe"] = f"<{mail.unsubscribe_url}>"
    message["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    message.attach(MIMEText(_plain(mail), "plain", "utf-8"))
    message.attach(MIMEText(_html(mail), "html", "utf-8"))
    return message


def _gone_for_good(code: int, reply: bytes) -> bool:
    """The mailbox's own refusal (RFC 3463), never a relay's, a policy's or the sender's (#2143)."""
    text = reply.decode("ascii", "replace")
    if statuses := set(_ENHANCED_CODE.findall(text)):
        return code >= 500 and statuses <= _ADDRESS_GONE
    return (
        code in (550, 551, 553)
        and _NOT_THERE.search(text) is not None
        and not re.search("relay|sender", text, re.IGNORECASE)
    )


def _send_blocking(batch: Sequence[Outgoing]) -> list[bool | None]:
    """Per mail: True; False for a mailbox gone for good at RCPT or an address not `ADDRESS` (never
    sent); None for another refusal or a break once a mail went, which stays sent. None sent: raises."""
    settings = get_settings()
    sender = settings.SMTP_FROM or settings.SMTP_USER or "balance@localhost"
    check_address(settings.SMTP_HOST, settings.SMTP_PORT)
    taken: list[bool | None] = []
    try:
        with outbound_destination.judged_send(), smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=20) as smtp:
            smtp.ehlo()
            # Verifying: the certificate must name SMTP_HOST before the login sends the password.
            smtp.starttls(context=ssl.create_default_context())
            smtp.ehlo()
            if settings.SMTP_USER and settings.SMTP_PASS:
                smtp.login(settings.SMTP_USER, settings.SMTP_PASS)
            for mail in batch:
                if not ADDRESS.match(mail.to):
                    taken.append(False)
                    continue
                try:
                    smtp.sendmail(sender, [mail.to], _message(mail, sender).as_string())
                    taken.append(True)
                except smtplib.SMTPRecipientsRefused as refused:
                    final = all(_gone_for_good(code, reply) for code, reply in refused.recipients.values())
                    taken.append(False if final else None)
                except smtplib.SMTPDataError:
                    taken.append(None)
    except (OSError, smtplib.SMTPException, ValueError):
        if not taken:
            raise
    return taken + [None] * (len(batch) - len(taken))


async def send(batch: Sequence[Outgoing]) -> list[bool | None]:
    if not mailer_ready():
        raise MailerMissing
    try:
        return await asyncio.to_thread(_send_blocking, batch)
    except (OSError, smtplib.SMTPException, ValueError) as exc:
        logger.warning("Waitlist mail not sent: %s", type(exc).__name__)
        raise MailNotSent from exc


def confirmation_mail(key: bytes, row: WaitlistSignup) -> Outgoing:
    loc = page_locale(row.locale)
    return Outgoing(
        to=row.email,
        subject=text(loc, "confirm_subject"),
        before=(text(loc, "confirm_intro"), text(loc, "confirm_action")),
        action=(
            text(loc, "confirm_button"),
            link("confirm", waitlist_key.token(key, "confirm", row.id, row.email), loc),
        ),
        after=(text(loc, "confirm_ignore"),),
        unsubscribe_url=link("unsubscribe", waitlist_key.token(key, "unsubscribe", row.id, row.email), loc),
        locale=loc,
    )


async def _by_email(db: AsyncSession, email: str) -> WaitlistSignup | None:
    return (await db.execute(select(WaitlistSignup).where(WaitlistSignup.email == email))).scalar_one_or_none()


async def _claim(db: AsyncSession, signup_id: int, now: datetime, locale: str | None = None) -> bool:
    """Stamp a waiting row's mail unless one went within a day: one statement, so one mail goes."""
    values: dict[str, object] = {"confirmation_sent_at": now}
    if locale is not None:
        values["locale"] = locale
    claimed = (
        await db.execute(
            update(WaitlistSignup)
            .where(
                WaitlistSignup.id == signup_id,
                WaitlistSignup.confirmed_at.is_(None),
                or_(
                    WaitlistSignup.confirmation_sent_at.is_(None),
                    WaitlistSignup.confirmation_sent_at <= now - _RESEND_AFTER,
                ),
            )
            .values(**values)
            .returning(WaitlistSignup.id)
            .execution_options(synchronize_session=False)
        )
    ).scalar_one_or_none()
    await db.commit()
    return claimed is not None


async def request_confirmation(db: AsyncSession, email: str, locale: str) -> None:
    """A pending row and one mail; `MailNotSent` (`MailRefused` for good) only after taking back what it stored."""
    if not mailer_ready():
        raise MailerMissing
    key = await waitlist_key.ensure_key(db)
    now = now_utc()
    created = False
    row = await _by_email(db, email)
    if row is None:
        db.add(WaitlistSignup(email=email, locale=page_locale(locale)))
        try:
            await db.commit()
            created = True
        except IntegrityError:
            await db.rollback()  # made a moment ago by a request that mails it
            return
        row = await _by_email(db, email)
        assert row is not None
    signup_id, previous = row.id, row.confirmation_sent_at
    if not await _claim(db, signup_id, now, page_locale(locale)):
        return
    await db.refresh(row)
    try:
        taken = (await send([confirmation_mail(key, row)]))[0]
    except MailNotSent:
        taken = None
    if taken is True:
        return
    if created:
        await db.execute(delete(WaitlistSignup).where(WaitlistSignup.id == signup_id))
    else:
        await db.execute(
            update(WaitlistSignup).where(WaitlistSignup.id == signup_id).values(confirmation_sent_at=previous)
        )
    await db.commit()
    raise MailRefused if taken is False else MailNotSent


async def _row_for(db: AsyncSession, purpose: str, raw: str) -> tuple[bytes, WaitlistSignup] | None:
    signup_id = waitlist_key.token_id(raw)
    if signup_id is None:
        return None
    key = await waitlist_key.load_key(db)
    row = await db.get(WaitlistSignup, signup_id) if key is not None else None
    if key is None or row is None or not waitlist_key.token_matches(key, purpose, raw, row.id, row.email):
        return None
    return key, row


async def peek(db: AsyncSession, purpose: str, raw: str) -> WaitlistSignup | None:
    found = await _row_for(db, purpose, raw)
    return found[1] if found else None


async def confirm(db: AsyncSession, raw: str) -> WaitlistSignup | None:
    """The own click: the row is on the list, and the address's fingerprint goes (owner, 5 October)."""
    found = await _row_for(db, "confirm", raw)
    if found is None:
        return None
    key, row = found
    if row.confirmed_at is None:
        row.confirmed_at = now_utc()
    await db.execute(
        delete(WaitlistUnsubscribe).where(WaitlistUnsubscribe.fingerprint == waitlist_key.fingerprint(key, row.email))
    )
    await db.commit()
    return row


async def unsubscribe(db: AsyncSession, raw: str) -> str | None:
    """The row goes, leaving its fingerprint and the moment; returns its language, None when no row went."""
    found = await _row_for(db, "unsubscribe", raw)
    if found is None:
        return None
    key, row = found
    locale, now = page_locale(row.locale), now_utc()
    await db.execute(
        insert(WaitlistUnsubscribe)
        .values(fingerprint=waitlist_key.fingerprint(key, row.email), unsubscribed_at=now)
        .on_conflict_do_update(index_elements=["fingerprint"], set_={"unsubscribed_at": now})
    )
    await db.execute(delete(WaitlistSignup).where(WaitlistSignup.id == row.id))
    await db.commit()
    return locale



def _confirmed(q: str | None = None) -> ColumnElement[bool]:
    found = WaitlistSignup.confirmed_at.is_not(None)
    term = (q or "").strip().lower()
    return found & WaitlistSignup.email.contains(term, autoescape=True) if term else found


async def confirmed_rows(
    db: AsyncSession, q: str | None, offset: int, limit: int | None
) -> tuple[list[WaitlistSignup], int]:
    total = int((await db.execute(select(func.count(WaitlistSignup.id)).where(_confirmed(q)))).scalar_one())
    query = select(WaitlistSignup).where(_confirmed(q)).order_by(WaitlistSignup.confirmed_at, WaitlistSignup.id)
    if limit is not None:
        query = query.offset(offset).limit(limit)
    return list((await db.execute(query)).scalars()), total


async def counts(db: AsyncSession) -> dict[str, int]:
    def n(*where: ColumnElement[bool]) -> Select[tuple[int]]:
        return select(func.count(WaitlistSignup.id)).where(*where)

    pending = (await db.execute(n(WaitlistSignup.confirmed_at.is_(None)))).scalar_one()
    unsubscribed = (await db.execute(select(func.count(WaitlistUnsubscribe.id)))).scalar_one()
    mailed = (await db.execute(n(WaitlistSignup.launch_mailed_at.is_not(None)))).scalar_one()
    waiting = (
        await db.execute(n(WaitlistSignup.confirmed_at.is_not(None), WaitlistSignup.launch_mailed_at.is_(None)))
    ).scalar_one()
    return {"pending": pending, "unsubscribed": unsubscribed, "launch_mailed": mailed, "launch_waiting": waiting}


async def unsubscribes_by_month(db: AsyncSession) -> list[tuple[str, int]]:
    months: dict[str, int] = {}
    for (stamp,) in (await db.execute(select(WaitlistUnsubscribe.unsubscribed_at))).all():
        month = local_date_of(stamp).strftime("%Y-%m")
        months[month] = months.get(month, 0) + 1
    return sorted(months.items(), reverse=True)


async def unsubscribed_on(db: AsyncSession, email: str) -> datetime | None:
    key = await waitlist_key.load_key(db)
    if key is None:
        return None
    return (
        await db.execute(
            select(WaitlistUnsubscribe.unsubscribed_at).where(
                WaitlistUnsubscribe.fingerprint == waitlist_key.fingerprint(key, email.strip().lower())
            )
        )
    ).scalar_one_or_none()


async def erase(db: AsyncSession, signup_id: int) -> bool:
    """An erasure on request: no fingerprint stays either."""
    gone = (
        await db.execute(delete(WaitlistSignup).where(WaitlistSignup.id == signup_id).returning(WaitlistSignup.id))
    ).scalar_one_or_none()
    return gone is not None


@dataclass(frozen=True)
class LaunchResult:
    sent: int
    failed: int
    deferred: int
    remaining: int


async def send_launch_mail(db: AsyncSession, words: dict[str, tuple[str, str]]) -> LaunchResult:
    """Stamped before each mail goes, so no run mails twice; a refusal but a mailbox gone for good gives the row back.
    `_REFUSED_BATCHES` in a row the server took no mail from and gave rows back from end the run (#2225)."""
    if not mailer_ready():
        raise MailerMissing
    key = await waitlist_key.ensure_key(db)
    sent = failed = deferred = after = refused_in_a_row = 0
    while refused_in_a_row < _REFUSED_BATCHES:
        now = now_utc()
        # Past the last batch's ids: a row given back in this run waits for the next one (#2174).
        waiting = select(WaitlistSignup.id).where(
            WaitlistSignup.confirmed_at.is_not(None), WaitlistSignup.launch_mailed_at.is_(None),
            WaitlistSignup.id > after,
        ).order_by(WaitlistSignup.id).limit(_BATCH)
        ids = [i for (i,) in (await db.execute(waiting)).all()]
        if not ids:
            break
        after = ids[-1]
        claimed = set(
            (
                await db.execute(
                    update(WaitlistSignup)
                    .where(WaitlistSignup.id.in_(ids), WaitlistSignup.launch_mailed_at.is_(None))
                    .values(launch_mailed_at=now)
                    .returning(WaitlistSignup.id)
                    .execution_options(synchronize_session=False)
                )
            ).scalars()
        )
        await db.commit()
        rows = list(
            (await db.execute(select(WaitlistSignup).where(WaitlistSignup.id.in_(claimed)).order_by(WaitlistSignup.id)))
            .scalars()
        )
        if not rows:
            continue
        mails = [_launch_mail(key, row, words) for row in rows]
        try:
            taken = await send(mails)
        except MailNotSent:
            await _give_back(db, [row.id for row in rows])
            raise
        back = [row.id for row, ok in zip(rows, taken, strict=True) if ok is None]
        sent += taken.count(True)
        failed += taken.count(False)
        deferred += len(back)
        refused_in_a_row = refused_in_a_row + 1 if back and True not in taken else 0
        if True in taken:
            await _stamp_launch(db, now)
            await db.commit()
        if back:
            await _give_back(db, back)
    remaining = (await counts(db))["launch_waiting"]
    return LaunchResult(sent=sent, failed=failed, deferred=deferred, remaining=remaining)


def _launch_mail(key: bytes, row: WaitlistSignup, words: dict[str, tuple[str, str]]) -> Outgoing:
    loc = page_locale(row.locale)
    subject, body = words[loc]
    return Outgoing(
        to=row.email,
        subject=subject,
        before=tuple(p.strip() for p in body.replace("\r\n", "\n").split("\n\n") if p.strip()),
        action=None,
        after=(),
        unsubscribe_url=link("unsubscribe", waitlist_key.token(key, "unsubscribe", row.id, row.email), loc),
        locale=loc,
    )


async def _give_back(db: AsyncSession, ids: list[int]) -> None:
    await db.execute(update(WaitlistSignup).where(WaitlistSignup.id.in_(ids)).values(launch_mailed_at=None))
    await db.commit()


async def _stamp_launch(db: AsyncSession, now: datetime) -> None:
    await db.execute(
        insert(AppSetting)
        .values(key=LAUNCH_SETTING, value=now.isoformat())
        .on_conflict_do_update(index_elements=["key"], set_={"value": now.isoformat()})
    )



async def apply_terms(db: AsyncSession, now: datetime | None = None) -> dict[str, int]:
    """The owner's terms of point 15, as `docs/rules/security.md` lists them."""
    now = now or now_utc()
    rows = [
        (WaitlistSignup.confirmed_at.is_(None)) & (WaitlistSignup.confirmation_sent_at <= now - PENDING_KEPT),
        (WaitlistSignup.confirmed_at.is_(None))
        & WaitlistSignup.confirmation_sent_at.is_(None)
        & (WaitlistSignup.created_at <= now - CONFIRMED_KEPT),
        WaitlistSignup.confirmed_at <= now - CONFIRMED_KEPT,
        WaitlistSignup.launch_mailed_at <= now - AFTER_LAUNCH_KEPT,
    ]
    fingerprints = [WaitlistUnsubscribe.unsubscribed_at <= now - UNSUBSCRIBED_KEPT]
    stamp = await db.get(AppSetting, LAUNCH_SETTING)
    if stamp is not None:
        ends = datetime.fromisoformat(stamp.value) + AFTER_LAUNCH_KEPT
        if ends <= now:
            rows.append(WaitlistSignup.created_at < ends)
            fingerprints.append(WaitlistUnsubscribe.unsubscribed_at < ends)
    gone_rows = list(
        (await db.execute(delete(WaitlistSignup).where(or_(*rows)).returning(WaitlistSignup.id))).scalars()
    )
    gone_prints = list(
        (await db.execute(delete(WaitlistUnsubscribe).where(or_(*fingerprints)).returning(WaitlistUnsubscribe.id)))
        .scalars()
    )
    await db.commit()
    return {"rows": len(gone_rows), "fingerprints": len(gone_prints)}


async def mail_the_unconfirmed(db: AsyncSession) -> int:
    """Answer 2a: one confirmation mail per row from before #2080; a mailbox refused for good goes.
    Ends as the launch mail does after `_REFUSED_BATCHES` batches in a row the server took nothing from."""
    if not mailer_ready():
        return 0
    key = await waitlist_key.ensure_key(db)
    now = now_utc()
    ids = [
        i
        for (i,) in (
            await db.execute(
                select(WaitlistSignup.id)
                .where(WaitlistSignup.confirmed_at.is_(None), WaitlistSignup.confirmation_sent_at.is_(None))
                .order_by(WaitlistSignup.id)
                .limit(FIRST_MAILS_PER_RUN)
            )
        ).all()
    ]
    claimed = [i for i in ids if await _claim(db, i, now)]
    rows = list(
        (await db.execute(select(WaitlistSignup).where(WaitlistSignup.id.in_(claimed)).order_by(WaitlistSignup.id)))
        .scalars()
    )
    sent = refused_in_a_row = 0
    for start in range(0, len(rows), _BATCH):
        chunk = rows[start : start + _BATCH]
        try:
            if refused_in_a_row == _REFUSED_BATCHES:
                raise MailNotSent
            taken = await send([confirmation_mail(key, row) for row in chunk])
        except MailNotSent:  # no server, or one refusing all (#2243): this chunk and the rest wait
            await db.execute(
                update(WaitlistSignup)
                .where(WaitlistSignup.id.in_([row.id for row in rows[start:]]))
                .values(confirmation_sent_at=None)
            )
            await db.commit()
            break
        sent += taken.count(True)
        refused = [row.id for row, ok in zip(chunk, taken, strict=True) if ok is False]
        await db.execute(delete(WaitlistSignup).where(WaitlistSignup.id.in_(refused)))
        untried = [row.id for row, ok in zip(chunk, taken, strict=True) if ok is None]
        refused_in_a_row = refused_in_a_row + 1 if untried and True not in taken else 0
        await db.execute(update(WaitlistSignup).where(WaitlistSignup.id.in_(untried)).values(confirmation_sent_at=None))
        await db.commit()
    return sent
