from __future__ import annotations

import asyncio
import calendar
import logging
import random
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.exc import InvalidRequestError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redaction import redact_sensitive_text
from app.core.timezone import now_local, now_utc, today_local
from app.models.account import Account
from app.models.report_template import (
    ReportSubscription,
    ReportSubscriptionDispatch,
    ReportSubscriptionRecipient,
    ReportTemplate,
)
from app.services import fx
from app.services.report_archives import archive_report_pdf
from app.services.report_mailer import send_report_email
from app.services.report_planner import build_report_render_payload
from app.services.report_scope import ReportFilter, report_filter_label
from app.services.report_templates import validate_template_config, widget_titles

logger = logging.getLogger(__name__)

_SAFE_FILE_TOKEN_RE = re.compile(r"[^a-z0-9]+")
_XLSX_MIME_SUBTYPE = "vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@dataclass(frozen=True, slots=True)
class ReportSubscriptionDispatchResult:
    archive_id: str | None
    filename: str
    provider: str
    mocked_delivery: bool
    generated_at: datetime
    #: The addresses that got the mail — a subset of the list when a mailbox refused.
    delivered_to: tuple[str, ...] = ()


class ReportDispatchFailed(RuntimeError):
    """A send that reached nobody. The dispatch row is already written when this is raised, so the
    caller must not write a second one — that is what tells it apart from a render failure."""


class ScheduleChangedWhilePrinting(RuntimeError):
    """The owner switched the schedule off, deleted it or gave it another report while its PDF was
    printing (#2322). Nothing was mailed and nothing written; the pass counts it as skipped."""


#: Why a mail the mailer only wrote to its local outbox is a failed send (#1629): nobody got it.
NO_MAIL_SERVER = (
    "No mail server is configured (SMTP_HOST is empty); the report was written to the local "
    "outbox and reached nobody"
)


async def subscription_recipients(db: AsyncSession, subscription: ReportSubscription) -> list[str]:
    """Her list (section 24), or the one column a schedule made before the list existed holds.

    Queried rather than read off the relationship: a schedule handed in straight after its own
    commit has never loaded the list, and touching it there is a lazy load in an async session."""
    addresses = list(
        (
            await db.execute(
                select(ReportSubscriptionRecipient.email)
                .where(ReportSubscriptionRecipient.subscription_id == subscription.id)
                .order_by(ReportSubscriptionRecipient.created_at, ReportSubscriptionRecipient.id)
            )
        ).scalars()
    )
    if addresses:
        return addresses
    return [subscription.recipient_email] if subscription.recipient_email else []


def next_run(subscription: ReportSubscription, today: date) -> tuple[date, date, date] | None:
    """The next day this schedule goes out and the window it will carry — her dialog's `Volgende`.

    None while the schedule is stopped. A due day that has come and whose window has not gone
    out yet -- a schedule set up or switched back on after its day, or a pass that missed it --
    goes out at the next daily pass, so that is today (#2825, TIME-5). Otherwise it walks the
    calendar month by month from today: the first due day on or after today whose window has not
    already gone out is the one. On a quarterly or yearly rhythm the due day of a month INSIDE the
    last-sent window is skipped, the same way `is_subscription_due` skips it, so the two never
    disagree about which day comes next.
    """
    if not subscription.is_active:
        return None
    if is_subscription_due(subscription, today):
        start, end = _period_window(subscription.period_strategy, _last_due_date(subscription, today))
        return today, start, end
    year, month = today.year, today.month
    for _ in range(14):
        first = date(year, month, 1)
        due = date(year, month, _due_day_for_month(subscription.day_of_month, first))
        if due >= today and subscription.last_sent_period not in {
            _period_key(due),
            period_sent_key(subscription.period_strategy, due),
        }:
            start, end = _period_window(subscription.period_strategy, due)
            return due, start, end
        month += 1
        if month == 13:
            month = 1
            year += 1
    return None


async def record_failed_dispatch(
    db: AsyncSession,
    subscription: ReportSubscription,
    *,
    run_date: date,
    error: str,
) -> None:
    """A send that never left — a render or a template failure — is a row too (section 24: the
    history says what did not arrive as well as what did)."""
    window_start, window_end = _period_window(subscription.period_strategy, run_date)
    db.add(
        ReportSubscriptionDispatch(
            id=f"rpt_disp_{uuid.uuid4().hex[:16]}",
            subscription_id=subscription.id,
            sent_at=now_utc(),
            period_from=window_start,
            period_to=window_end,
            archive_id=None,
            recipients=", ".join(await subscription_recipients(db, subscription)),
            status="failed",
            error=redact_sensitive_text(error, max_length=500),
        )
    )


def _period_key(run_date: date) -> str:
    return run_date.strftime("%Y-%m")


def period_sent_key(strategy: str, run_date: date) -> str:
    """WHICH WINDOW a run covers, as the key that says it has already gone out.

    The month the mail was SENT in is the same string for every rhythm: on a quarterly schedule it
    would make the second and third month of a quarter look like fresh periods."""
    start, end = _period_window(strategy, run_date)
    return f"{start.isoformat()}..{end.isoformat()}"


def _due_day_for_month(day_of_month: int, run_date: date) -> int:
    month_last_day = calendar.monthrange(run_date.year, run_date.month)[1]
    return min(day_of_month, month_last_day)


def _last_due_date(subscription: ReportSubscription, run_date: date) -> date:
    """The day this schedule last fell due, on or before `run_date`: this month's due day once it
    has come, last month's before that (#1629)."""
    due = run_date.replace(day=_due_day_for_month(subscription.day_of_month, run_date))
    if due <= run_date:
        return due
    last_of_previous = run_date.replace(day=1) - timedelta(days=1)
    return last_of_previous.replace(
        day=_due_day_for_month(subscription.day_of_month, last_of_previous)
    )


def is_subscription_due(
    subscription: ReportSubscription,
    run_date: date,
    data_through: date | None = None,
) -> bool:
    """Whether this schedule should go out today.

    THE THREE-DAY GRACE (section 24). Bank data for the last days of a period often lands after
    the period does. Her rule is to wait for it, but not indefinitely -- her words: wait up to
    three days, then send regardless, with the refresh moment in the report head, because a late
    delivery is recognisable and a skipped one is not.

    `data_through` is the last date the reader's transactions actually cover. It is a PARAMETER
    rather than a query in here so the rule can be read and tested on its own; `None` means the
    caller does not know, and a rule that cannot tell must not hold a delivery back — so it sends.
    """
    if not subscription.is_active:
        return False

    # THE DAY IT FELL DUE, which is not always in this month (#1629). A schedule on the last day
    # falls due on the 31st and its three days end on the 3rd of the next month; read off today's
    # month instead, the send they held was never due again.
    due = _last_due_date(subscription, run_date)
    if subscription.last_sent_period in {
        _period_key(due),
        period_sent_key(subscription.period_strategy, due),
    }:
        return False

    grace_ends = due + timedelta(days=LATE_DATA_GRACE_DAYS)
    _start, end = _period_window(subscription.period_strategy, due)
    if due < run_date.replace(day=1):
        # LAST MONTH'S DAY is looked back to for its three days only -- after them this month's
        # day has not come yet -- and never for a window that ends before the last one that went
        # out: a schedule moved from the 1st to the last day after the 1st had sent would send the
        # month before again. The key is `start..end` in ISO, so the text compares as the dates
        # do; a legacy `YYYY-MM` key has no end and holds nothing back.
        sent_through = (subscription.last_sent_period or "").partition("..")[2]
        if run_date > grace_ends or sent_through >= end.isoformat():
            return False

    if data_through is not None and data_through < end:
        # The figures are not all in. Wait -- but only up to her three days, counted from the day
        # this schedule was due rather than from the end of the period, because a schedule set to
        # the 5th has already given the data four days of its own. In calendar days (#1629).
        return run_date >= grace_ends
    return True


#: Her three rhythms (section 24), and the window each one carries. "De periode loopt mee en is
#: geen keuze: maandelijks stuurt de vorige volledige maand, per kwartaal het vorige kwartaal,
#: jaarlijks het vorige jaar. Elke andere invulling levert een zending op die twee keer hetzelfde
#: zegt."
PERIOD_STRATEGIES = ("previous_month", "previous_quarter", "previous_year")

#: Days a delivery waits for figures that have not arrived yet (section 24). "Balance wacht tot
#: drie dagen en verstuurt daarna hoe dan ook, met het moment van bijwerken in de rapportkop. Een
#: late zending is te herkennen, een overgeslagen zending niet."
LATE_DATA_GRACE_DAYS = 3


async def _period_label(start: date, end: date, locale: str) -> str:
    """The window as a reader reads it, in the schedule's language — `1–31 augustus 2026`, the
    same string the sheet's head prints, asked of the frontend (see `fetch_period_label`). The
    ISO pair stays the fallback when the frontend cannot answer: a late label must never hold a
    delivery back, and an ISO window is still the truth."""
    from app.services.report_pdf_renderer import fetch_period_label

    label = await fetch_period_label(from_date=start, to_date=end, locale=locale)
    return label or f"{start.isoformat()} – {end.isoformat()}"


def _period_window(strategy: str, run_date: date) -> tuple[date, date]:
    """Resolve the reporting window for a template-based run, relative to the dispatch date.

    THE WINDOW FOLLOWS THE RHYTHM AND IS NOT A CHOICE — her section 24. The two to-date strategies
    below are not offered any more (the schema stopped accepting them, and the dialog never shows
    them), but a row written before that still resolves rather than falling silently into the
    monthly window: a stored schedule that quietly changes what it covers is the exact failure her
    rule is about, and it would land in somebody's inbox looking correct."""
    if strategy == "month_to_date":
        return run_date.replace(day=1), run_date
    if strategy == "year_to_date":
        return date(run_date.year, 1, 1), run_date
    if strategy == "previous_year":
        return date(run_date.year - 1, 1, 1), date(run_date.year - 1, 12, 31)
    if strategy == "previous_quarter":
        quarter = (run_date.month - 1) // 3  # 0-3, the quarter this date is IN
        if quarter == 0:
            return date(run_date.year - 1, 10, 1), date(run_date.year - 1, 12, 31)
        first_month = (quarter - 1) * 3 + 1
        end_month = first_month + 2
        return (
            date(run_date.year, first_month, 1),
            date(run_date.year, end_month, calendar.monthrange(run_date.year, end_month)[1]),
        )
    # previous_month (default): the full previous calendar month.
    last_of_previous = run_date.replace(day=1) - timedelta(days=1)
    return last_of_previous.replace(day=1), last_of_previous


async def _build_template_xlsx(
    *,
    db: AsyncSession,
    subscription: ReportSubscription,
    run_date: date,
) -> tuple[bytes, str]:
    """Render the subscription's saved template to an Excel workbook for the scheduled period."""
    template = await db.scalar(
        select(ReportTemplate).where(
            ReportTemplate.id == subscription.template_id,
            or_(
                ReportTemplate.is_system.is_(True),
                ReportTemplate.user_id == subscription.user_id,
            ),
        )
    )
    if template is None:
        raise ValueError("Linked report template is no longer available")

    from_date, to_date = _period_window(subscription.period_strategy, run_date)
    normalized_config = validate_template_config(template.config_json)
    output = await build_report_render_payload(
        db=db,
        config_json=normalized_config,
        from_date=from_date,
        to_date=to_date,
        runtime_filters={},
    )

    title = (subscription.name or template.name or "Balance report").strip() or "Balance report"
    # THE SCHEDULE'S LANGUAGE (#1790). The export sends the reader's words with the request
    # (#1782); a schedule has no reader to send them, so its workbook was English on a Dutch
    # schedule. It asks the frontend for the same words, and for the block titles a preset writes
    # as English source text. Without an answer the workbook keeps its English, as it did.
    from app.services.report_pdf_renderer import fetch_workbook_words

    title_map = widget_titles(template.config_json)
    words = await fetch_workbook_words(
        widgets=output["resolved_widgets"], titles=title_map, locale=subscription.locale
    ) or {}
    # Imported here, not at the top, as in the on-demand export: openpyxl is about 5 MiB and 0.1 s
    # that every start of the backend paid for a workbook few schedules attach.
    from app.services import report_workbook

    xlsx_bytes = report_workbook.build_builder_xlsx(
        resolved_widgets=output["resolved_widgets"],
        title_map={**title_map, **words.get("titles", {})},
        report_title=title,
        labels=words.get("labels"),
        period_label=await _period_label(from_date, to_date, subscription.locale),
        # §23: "Het reist mee … in een terugkerende zending." It travels here without anything
        # being passed to the planner, because the filter lives on the CONFIG rather than in
        # `runtime_filters` — which this caller has always sent empty and always would. The label
        # is read off the same normalised config the figures were measured under.
        filter_label=await report_filter_label(
            db, ReportFilter.from_config(normalized_config.get("filters"))
        ),
        base_currency=await fx.get_base_currency(db),
        fx_estimate_currencies=output["fx_estimate_currencies"],
        fx_stale_currencies=output["fx_stale_currencies"],
    )
    token = _SAFE_FILE_TOKEN_RE.sub("-", title.lower()).strip("-")[:80] or "report"
    return xlsx_bytes, f"{token}-{to_date.isoformat()}.xlsx"


#: A HOSTED INSTALLATION'S SCHEDULED SENDS (#2250, part 2). The shared renderer prints eight at a
#: time and answers the ninth at once with 429; at 5,000 tenants whose schedules fall due at the same
#: hour that is a queue of hundreds, so a pass that has a PDF to send waits a random part of this
#: window first (the renderer measured 1-4 s a report: 5,000 over ten minutes is about eight a
#: second, its capacity) and a busy answer is tried again later.
_HOSTED_SPREAD_SECONDS = 600
#: The waits before each new attempt after a busy answer (doubling, never shorter than the
#: renderer's Retry-After, at most ten minutes, then up to a base's jitter).
_HOSTED_RETRY_BASE_SECONDS = 30
_HOSTED_RETRY_ATTEMPTS = 5
_HOSTED_RETRY_CAP_SECONDS = 600
#: THE WHOLE PASS ENDS IN TIME: the cloud wakes a sleeping tenant for its pass and gives it twenty
#: minutes. No wait and no new send starts past this many seconds from the pass's start, so the last
#: send (the renderer's answer bounded by `report_pdf_renderer._HOSTED_SEND_SECONDS`, then the mail)
#: still ends inside them. A send the pass did not reach is recorded as failed, like any other.
_HOSTED_PASS_SECONDS = 840
#: THE PRINT ENDS IN TIME TOO (#2322): a send that started just before the deadline still builds its
#: data and may wait the renderer's whole bound. Its data and its print together end at most this
#: many seconds past the deadline, or the send fails; the mail after it is never cut half-sent.
_HOSTED_PRINT_GRACE_SECONDS = 240


@dataclass(frozen=True)
class _Patience:
    """How a hosted installation's scheduled pass waits out a busy renderer (#2250)."""

    #: `time.monotonic()` past which no wait starts.
    deadline: float
    #: Run before every wait: the pass commits what it has written, so a wait holds no write lock.
    before_wait: Callable[[], Awaitable[None]]


async def _print_patiently(make: Callable[[], Awaitable[bytes]], patience: _Patience) -> bytes:
    """Run `make`, and when the hosted renderer answers busy, wait and try again (#2250).

    Only a hosted renderer's busy answer is tried again — a queue that was full, a rollout it has
    not caught up with, a moment it could not be reached — and only while the wait ends before the
    pass's deadline. Every other failure, and every failure of an installation's own browser, goes
    back to the caller at once, as before."""
    from app.services.report_pdf_renderer import HostedRendererError

    for attempt in range(_HOSTED_RETRY_ATTEMPTS + 1):
        try:
            return await make()
        except HostedRendererError as exc:
            if exc.reason != "busy" or attempt == _HOSTED_RETRY_ATTEMPTS:
                raise
            backoff = _HOSTED_RETRY_BASE_SECONDS * 2**attempt
            delay = min(_HOSTED_RETRY_CAP_SECONDS, max(exc.retry_after or 0, backoff))
            delay += random.uniform(0, _HOSTED_RETRY_BASE_SECONDS)  # noqa: S311 — jitter, not a secret
            if time.monotonic() + delay > patience.deadline:
                raise
            logger.info("Hosted renderer busy (%s); trying again in %.0f s", exc.code, delay)
            await patience.before_wait()
            await asyncio.sleep(delay)
    raise AssertionError("unreachable")  # pragma: no cover


async def _build_template_pdf(
    *,
    db: AsyncSession,
    subscription: ReportSubscription,
    run_date: date,
    patience: _Patience | None = None,
) -> tuple[bytes, str]:
    """Render the subscription's saved template to the beautiful builder PDF, headless."""
    from app.services.report_pdf_renderer import generate_template_pdf_bytes

    async def read_template() -> ReportTemplate:
        # Fresh from the database each time: an edit the owner saved during a retry's wait is the
        # report that prints (#2322), not the version the first attempt read.
        template = await db.scalar(
            select(ReportTemplate)
            .where(
                ReportTemplate.id == subscription.template_id,
                or_(
                    ReportTemplate.is_system.is_(True),
                    ReportTemplate.user_id == subscription.user_id,
                ),
            )
            .execution_options(populate_existing=True)
        )
        if template is None:
            raise ValueError("Linked report template is no longer available")
        return template

    template = await read_template()
    from_date, to_date = _period_window(subscription.period_strategy, run_date)
    title = (subscription.name or template.name or "Balance report").strip() or "Balance report"
    token = _SAFE_FILE_TOKEN_RE.sub("-", title.lower()).strip("-")[:80] or "report"
    file_name = f"{token}-{to_date.isoformat()}"
    first_attempt = True

    async def make() -> bytes:
        nonlocal template, first_attempt
        if not first_attempt:
            template = await read_template()
        first_attempt = False
        return await generate_template_pdf_bytes(
            db=db,
            config_json=template.config_json,
            from_date=from_date,
            to_date=to_date,
            runtime_filters={},
            title=title,
            description=template.description or "",
            locale=subscription.locale,
            # THE MOMENT WITH ITS OFFSET (#1800): the render page reads it in the headless browser, and
            # a naive UTC value there is read as that browser's local time and printed as it stands.
            generated_at=now_local().isoformat(),
            file_name=file_name,
        )

    if patience is None:
        return await make(), f"{file_name}.pdf"
    # The data, every attempt and every wait end by the pass's deadline plus the grace (#2322).
    try:
        async with asyncio.timeout(
            max(0.0, patience.deadline + _HOSTED_PRINT_GRACE_SECONDS - time.monotonic())
        ):
            pdf_bytes = await _print_patiently(make, patience)
    except TimeoutError:
        # The cut may land inside a query and leave the session needing a rollback; without it the
        # pass could not record this failure or send the schedules after it. The rollback expires
        # the schedule, so it is read again here, where the session may still do IO.
        await db.rollback()
        try:
            await db.refresh(subscription)
        except InvalidRequestError:
            raise ScheduleChangedWhilePrinting("The schedule was deleted while it printed") from None
        raise TimeoutError("The scheduled pass ran out of time while this report printed") from None
    return pdf_bytes, f"{file_name}.pdf"


async def dispatch_subscription_once(
    *,
    db: AsyncSession,
    subscription: ReportSubscription,
    run_date: date | None = None,
    mark_sent: bool,
    patience: _Patience | None = None,
) -> ReportSubscriptionDispatchResult:
    current_date = run_date or today_local()
    generated_at = now_utc()

    if not subscription.template_id:
        raise ValueError("This schedule has no report; the annual report was retired")

    # THE BUILDER'S PDF, HEADLESS, OR THE BUILDER'S WORKBOOK — and a render that fails FAILS (#734):
    # the workbook lacks the footnote, the scope words and the filter line. The failure reaches the
    # history as a row with its reason, and the owner as `last_error`; a late send beats a wrong one.
    if subscription.report_format == "pdf":
        attachment_bytes, attachment_name = await _build_template_pdf(
            db=db, subscription=subscription, run_date=current_date, patience=patience
        )
        mime_subtype = "pdf"
    else:
        attachment_bytes, attachment_name = await _build_template_xlsx(
            db=db, subscription=subscription, run_date=current_date
        )
        mime_subtype = _XLSX_MIME_SUBTYPE
    if patience is not None:
        # THE SCHEDULE AS IT STANDS NOW (#2322): the print and its waits ran for minutes, and the
        # owner may have switched it off, deleted it or changed its report meanwhile. Everything the
        # attachment was made from counts: the period too, or last month's figures would go out
        # under the quarter's subject and mark the quarter sent.
        def _printed_from(row: ReportSubscription) -> tuple[object, ...]:
            return (row.template_id, row.report_format, row.period_strategy, row.locale, row.name)

        printed = _printed_from(subscription)
        try:
            await db.refresh(subscription)
        except InvalidRequestError:
            raise ScheduleChangedWhilePrinting("The schedule was deleted while it printed") from None
        if not subscription.is_active or _printed_from(subscription) != printed:
            raise ScheduleChangedWhilePrinting("The schedule changed while it printed")
    report_name = (subscription.name or "Scheduled report").strip() or "Scheduled report"

    # THE WINDOW IN THE SUBJECT AND THE WAY OFF THE LIST AT THE FOOT -- her section 24. The
    # subject is `titel - periode`, because a recurring delivery puts the same report in the same
    # inbox every month and the window is the only thing that tells two of them apart before one
    # is opened. The last line is not optional: "wie op andermans lijst staat, moet er zelf af
    # kunnen", and a recipient is often not the person who set the schedule up.
    window_start, window_end = _period_window(subscription.period_strategy, current_date)
    # THE SUBJECT'S WINDOW AND THE MAIL'S ONE LINE, asked in one call: "één regel met het moment
    # van bijwerken" in the schedule's language, with the month as a name and the reader's clock —
    # not the `2026-09-01 06:12 UTC` the mailer prints when nobody hands it a line.
    from app.services.report_pdf_renderer import fetch_period_words

    words = await fetch_period_words(
        from_date=window_start,
        to_date=window_end,
        locale=subscription.locale,
        generated_at=generated_at,
        rhythm=subscription.period_strategy,
    )
    period_label = (words or {}).get("label") or (
        f"{window_start.isoformat()} – {window_end.isoformat()}"
    )
    body_line = (words or {}).get("bodyLine")
    # ONE RENDER, ONE MAIL PER ADDRESS (section 24: "de ontvangers", several). A mailbox that
    # refuses does not take the others down with it; what it costs is a line in the history that
    # names it. Nothing here logs an address — a recipient is the reader's private data.
    recipients = await subscription_recipients(db, subscription)
    delivered: list[str] = []
    refused: list[str] = []
    delivery = None
    for address in recipients:
        try:
            delivery = await send_report_email(
                recipient_email=address,
                report_name=report_name,
                generated_at=generated_at,
                custom_message=None,
                attachment_name=attachment_name,
                pdf_bytes=attachment_bytes,
                mime_subtype=mime_subtype,
                period_label=period_label,
                body_line=body_line,
                unsubscribe_note=(
                    "You receive this because a Balance report is scheduled to you. "
                    "Reply to this message to stop this delivery."
                ),
            )
            delivered.append(address)
        except Exception as exc:  # noqa: BLE001 — one refusal must not stop the next address
            refused.append(f"{address}: {redact_sensitive_text(str(exc), max_length=160)}")

    reason = "; ".join(refused) or "no recipient on the schedule"
    if delivery is not None and delivery.mocked:
        # THE LOCAL OUTBOX IS NOBODY (#1629). Without a mail server the mailer writes the mail to
        # disk and says so; stored as `sent`, the schedule showed its owner a report the list never
        # got, and moved on to the next window. It is a send nobody got, and the window stays owed.
        delivery, reason = None, NO_MAIL_SERVER
    if delivery is None:
        # Nobody got it. The row says so, and the caller learns it from the exception's type
        # rather than writing a second row.
        db.add(
            ReportSubscriptionDispatch(
                id=f"rpt_disp_{uuid.uuid4().hex[:16]}",
                subscription_id=subscription.id,
                sent_at=generated_at,
                period_from=window_start,
                period_to=window_end,
                archive_id=None,
                recipients=", ".join(recipients),
                status="failed",
                error=reason[:1000],
            )
        )
        raise ReportDispatchFailed(reason)

    # The archive vault is PDF-only; a workbook delivery is email-only.
    archive_id: str | None = None
    if mime_subtype == "pdf":
        archive = await archive_report_pdf(
            db=db,
            user_id=subscription.user_id,
            requested_file_name=report_name,
            pdf_bytes=attachment_bytes,
            # The register's columns (section 16): a scheduled print knows its window and its
            # report better than any other print does.
            period_from=window_start,
            period_to=window_end,
            template_id=subscription.template_id,
        )
        archive_id = archive.id

    # HER HISTORY LINE (section 24): one row per send, pointing at the version the recipients
    # got. The addresses are stored AS SENT — a recipient removed next month still received this
    # one — and a refused mailbox is named in `error` on a row that still counts as sent, because
    # the others did get it.
    db.add(
        ReportSubscriptionDispatch(
            id=f"rpt_disp_{uuid.uuid4().hex[:16]}",
            subscription_id=subscription.id,
            sent_at=generated_at,
            period_from=window_start,
            period_to=window_end,
            archive_id=archive_id,
            recipients=", ".join(delivered),
            status="sent",
            error="; ".join(refused)[:1000] if refused else None,
        )
    )

    subscription.last_error = "; ".join(refused)[:1000] if refused else None
    if mark_sent:
        subscription.last_sent_at = generated_at
        # THE WINDOW, not the month it was sent in -- see `period_sent_key`. A quarterly
        # schedule stamped with the calendar month would look unsent again next month.
        subscription.last_sent_period = period_sent_key(
            subscription.period_strategy, current_date
        )

    return ReportSubscriptionDispatchResult(
        archive_id=archive_id,
        filename=attachment_name,
        provider=delivery.provider,
        mocked_delivery=delivery.mocked,
        generated_at=generated_at,
        delivered_to=tuple(delivered),
    )


async def dispatch_due_report_subscriptions(
    db: AsyncSession,
    *,
    run_date: date | None = None,
) -> dict[str, int]:
    current_date = run_date or today_local()

    rows = (
        await db.execute(
            select(ReportSubscription)
            .where(ReportSubscription.is_active.is_(True))
            .order_by(ReportSubscription.id.asc())
        )
    ).scalars().all()

    # THE UPGRADE PATH FOR #734, in the loop rather than in a migration: a schedule with no template
    # cannot be sent any more, so it is switched off with its reason the first time it comes up.
    for subscription in rows:
        if not subscription.template_id:
            subscription.is_active = False
            subscription.last_error = (
                "The annual report was retired; pick a report and set the schedule up again."
            )
    rows = [subscription for subscription in rows if subscription.template_id]

    # THE DATA EDGE, measured once for the pass. `is_subscription_due` reads it as `data_through`
    # and without it takes its "cannot tell" branch, which sends — so her three days (section 24)
    # would never hold anything back. An empty ledger gives `None`, which the rule already reads
    # as "cannot tell". ONLY WHAT THE BANK BOOKED, NOT PAST TODAY (#2825, TIME-9): a bank lists a
    # standing order or a hold ahead of its day, often on the due day itself (rent on the 1st), and
    # that one row read as a ledger complete through the period, so the wait never ran. The rule
    # the sync's own window reads (`same_booking.latest_booked`): a pending, refused or scheduled
    # row says nothing about what the bank has delivered, nor does a row typed by hand or imported.
    # EACH BANK'S OWN EDGE, AND THE SLOWEST DECIDES: one maximum over every account let a quick
    # bank's last day end the wait for a slow one whose last days were still on their way. Every
    # linked account the totals count (`counts_in_totals`: not closed, not hidden, not left out)
    # gives its newest booked day; one with none yet says nothing about a bank being late. An
    # account that booked nothing since the period began is quiet, not late, so it holds nothing
    # back either (a dormant savings account would otherwise hold every send its three days);
    # with every account quiet, the newest of them is the edge, as one edge was before.
    from app.services.same_booking import latest_booked

    linked = (
        await db.execute(select(Account.id).where(Account.counts_in_totals(), Account.is_manual.is_(False)))
    ).scalars().all()
    edges = [
        edge
        for account_id in linked
        if (edge := await latest_booked(db, account_id, until=current_date)) is not None
    ]

    def data_through(subscription: ReportSubscription) -> date | None:
        start, _end = _period_window(subscription.period_strategy, _last_due_date(subscription, current_date))
        booking = [edge for edge in edges if edge >= start]
        return min(booking) if booking else max(edges, default=None)
    due_subscriptions = [
        subscription
        for subscription in rows
        if is_subscription_due(subscription, current_date, data_through(subscription))
    ]

    sent = 0
    failed = 0
    skipped = 0

    # A HOSTED INSTALLATION SPREADS ITS PASS (#2250): every tenant's schedule falls due at the same
    # hour, and the shared renderer prints eight at a time. The read ends first, so the wait holds
    # no transaction open; and the pass commits after every send, so no write lock is held while
    # the renderer is asked or waited for.
    from app.services.report_pdf_renderer import hosted_renderer_in_use

    patience: _Patience | None = None
    if hosted_renderer_in_use():
        patience = _Patience(deadline=time.monotonic() + _HOSTED_PASS_SECONDS, before_wait=db.commit)
        # Only a PDF reaches the renderer: the other formats go first, before the spread, and the
        # pass's deadline never fails one of them for time a PDF's retries used up.
        due_subscriptions = sorted(due_subscriptions, key=lambda s: s.report_format == "pdf")
    spread = patience is not None

    for subscription in due_subscriptions:
        if spread and subscription.report_format == "pdf":
            spread = False
            await db.commit()
            await asyncio.sleep(random.uniform(0, _HOSTED_SPREAD_SECONDS))  # noqa: S311 — a spread, not a secret
        if patience is not None:
            # The spread and the waits before this send ran for minutes: the owner may have
            # switched the schedule off, deleted it or changed its report since the pass read it.
            try:
                await db.refresh(subscription)
            except InvalidRequestError:
                skipped += 1
                continue
            if (
                not subscription.is_active
                or not subscription.template_id
                or not is_subscription_due(subscription, current_date, data_through(subscription))
            ):
                skipped += 1
                continue
        # THE DAY IT FELL DUE decides the window, not today: a send the three days held past the
        # month's end still carries the window of its due day (#1629).
        due = _last_due_date(subscription, current_date)
        try:
            if (
                patience is not None
                and subscription.report_format == "pdf"
                and time.monotonic() > patience.deadline
            ):
                logger.warning("Scheduled pass out of time; a send is recorded as failed")
                raise TimeoutError("The scheduled pass ran out of time before this report")
            await dispatch_subscription_once(
                db=db,
                subscription=subscription,
                run_date=due,
                mark_sent=True,
                patience=patience,
            )
            sent += 1
        except ScheduleChangedWhilePrinting:
            skipped += 1
        except ReportDispatchFailed as exc:
            # The row is already there (see the exception's docstring). Redacted before it is
            # stored (#1616).
            subscription.last_error = redact_sensitive_text(str(exc), max_length=1000)
            failed += 1
        except Exception as exc:  # noqa: BLE001 — one failed send is recorded, and the next subscription still runs
            subscription.last_error = redact_sensitive_text(str(exc), max_length=1000)
            await record_failed_dispatch(db, subscription, run_date=due, error=str(exc))
            failed += 1
        if patience is not None:
            try:
                await db.commit()
            except SQLAlchemyError as exc:
                # The owner deleted the schedule while it was printing or waiting: its row is
                # gone, and the rest of the pass still runs.
                await db.rollback()
                logger.warning("Scheduled send not recorded: %s", type(exc).__name__)

    await db.commit()

    return {
        "checked": len(rows),
        "due": len(due_subscriptions),
        "sent": sent,
        "failed": failed,
        "skipped": skipped,
    }
