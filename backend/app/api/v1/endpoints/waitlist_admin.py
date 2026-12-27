"""The owner's waitlist screen (#2080): never under the prefixes the landing forwards (point 10)."""

from __future__ import annotations

import csv
import io
import logging
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db
from app.api.v1.endpoints.waitlist import _EMAIL_RE, _landing_on
from app.core.client_ip import resolve_client_ip
from app.core.config import get_settings
from app.core.timezone import today_local
from app.services import activity_log, waitlist
from app.services.spreadsheet_text import as_text


async def _block_in_cloud() -> None:
    """The waitlist screen is the operator's: on a cloud tenant it is not there (404)."""
    if get_settings().BALANCE_DEPLOYMENT == "cloud":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found.")


router = APIRouter(dependencies=[Depends(_landing_on), Depends(_block_in_cloud)])
_security_logger = logging.getLogger("app.security")
_PAGE = 50


def _logged(request: Request, db: AsyncSession, event: str, rows: int) -> None:
    activity_log.record(db, kind="waitlist", event=f"waitlist.{event}", detail={"rows": rows})
    _security_logger.info(
        "security event kind=waitlist_%s client=%r rows=%d", event, resolve_client_ip(request), rows
    )


class WaitlistEntry(BaseModel):
    """One confirmed address on the waitlist."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {"id": 4, "email": "jane@example.com", "locale": "nl", "confirmed_at": "2026-10-05T09:12:00"}
        }
    )

    id: int = Field(description="The row's id, for an erasure.")
    email: str = Field(description="The confirmed address.")
    locale: str = Field(description="The language its mails speak: en, nl or de.")
    confirmed_at: datetime = Field(description="When the reader confirmed by their own click (UTC): the consent.")


class WaitlistOverview(BaseModel):
    """A page of confirmed addresses, and the counters beside them."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "items": [{"id": 4, "email": "jane@example.com", "locale": "nl", "confirmed_at": "2026-10-05T09:12:00"}],
                "total": 1,
                "pending": 2,
                "unsubscribed": 1,
                "launch_mailed": 0,
                "launch_waiting": 1,
            }
        }
    )

    items: list[WaitlistEntry] = Field(description="Confirmed addresses matching the search, oldest consent first.")
    total: int = Field(description="Confirmed addresses matching the search.")
    pending: int = Field(description="Signups still waiting for their confirmation click.")
    unsubscribed: int = Field(description="Fingerprints of addresses that unsubscribed.")
    launch_mailed: int = Field(description="Rows the launch mail has reached or found gone for good.")
    launch_waiting: int = Field(description="Confirmed rows the launch mail has not reached yet.")


class WaitlistMonth(BaseModel):
    """How many unsubscribed in one month."""

    model_config = ConfigDict(json_schema_extra={"example": {"month": "2026-10", "count": 2}})

    month: str = Field(description="The local month, YYYY-MM.")
    count: int = Field(description="Unsubscribes in that month.")


class WaitlistUnsubscribes(BaseModel):
    """Who unsubscribed and when, as counts: the fingerprints name nobody."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {"total": 3, "months": [{"month": "2026-10", "count": 2}, {"month": "2026-09", "count": 1}]}
        }
    )

    total: int = Field(description="Fingerprints kept.")
    months: list[WaitlistMonth] = Field(description="Unsubscribes per local month, newest first.")


class WaitlistLookup(BaseModel):
    """An address to look up among the unsubscribed; sent in the body, so it is in no URL or log."""

    model_config = ConfigDict(json_schema_extra={"example": {"email": "jane@example.com"}})

    email: str = Field(min_length=3, max_length=254, description="The address to look up.")

    @field_validator("email")
    @classmethod
    def _valid(cls, value: str) -> str:
        email = value.strip().lower()
        if not _EMAIL_RE.match(email):
            raise ValueError("Invalid email address.")
        return email


class WaitlistLookupResult(BaseModel):
    """Whether that address unsubscribed, and when."""

    model_config = ConfigDict(json_schema_extra={"example": {"unsubscribed": True, "unsubscribed_at": "2026-10-04T18:30:00"}})

    unsubscribed: bool = Field(description="True when a fingerprint of the address is kept.")
    unsubscribed_at: datetime | None = Field(description="When it unsubscribed (UTC), or null.")


class WaitlistLaunchWords(BaseModel):
    """The launch mail in one language, as the owner typed it."""

    model_config = ConfigDict(json_schema_extra={"example": {"subject": "Balance Cloud is open", "body": "It is open.\n\nCome and see."}})

    subject: str = Field(min_length=1, max_length=200, description="The subject line.")
    body: str = Field(min_length=1, max_length=20000, description="The text; a blank line starts a paragraph.")

    @field_validator("subject", "body")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value


class WaitlistLaunchRequest(BaseModel):
    """The launch mail, in each language a signup may speak."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "texts": {loc: {"subject": "Balance Cloud is open", "body": "It is open."} for loc in ("en", "nl", "de")}
            }
        }
    )

    texts: dict[Literal["en", "nl", "de"], WaitlistLaunchWords] = Field(
        description="The words per language: en, nl and de, all three."
    )

    @model_validator(mode="after")
    def _every_language(self) -> WaitlistLaunchRequest:
        missing = sorted(set(waitlist.LOCALES) - set(self.texts))
        if missing:
            raise ValueError(f"the launch mail needs every language; missing: {', '.join(missing)}")
        return self


class WaitlistLaunchResult(BaseModel):
    """What one run of the launch mail did."""

    model_config = ConfigDict(json_schema_extra={"example": {"sent": 120, "failed": 1, "deferred": 1, "remaining": 1}})

    sent: int = Field(description="Mails the mail server took in this run.")
    failed: int = Field(description="Mailboxes it refused for good; their rows are not tried again.")
    deferred: int = Field(
        description="Mails it did not take for another reason (a relay's or a policy's refusal, a "
        "full mailbox, a dropped connection); their rows wait for the next run."
    )
    remaining: int = Field(description="Confirmed rows the launch mail has not reached yet.")


@router.get(
    "",
    response_model=WaitlistOverview,
    summary="The confirmed addresses",
    description="Confirmed addresses with their language and consent, and the counters; opening and "
    "searching are each logged with how many rows came back, never an address.",
)
async def list_waitlist(
    request: Request,
    q: str | None = Query(default=None, max_length=254, description="Part of an address to search for."),
    offset: int = Query(default=0, ge=0, description="Rows to skip."),
    limit: int = Query(default=_PAGE, ge=1, le=500, description="Rows to return."),
    db: AsyncSession = Depends(get_db),
) -> WaitlistOverview:
    rows, total = await waitlist.confirmed_rows(db, q, offset, limit)
    _logged(request, db, "searched" if (q or "").strip() else "viewed", len(rows))
    await db.commit()
    return WaitlistOverview(
        items=[
            WaitlistEntry(id=r.id, email=r.email, locale=waitlist.page_locale(r.locale), confirmed_at=r.confirmed_at)
            for r in rows
            if r.confirmed_at is not None
        ],
        total=total,
        **await waitlist.counts(db),
    )


@router.get(
    "/export.csv",
    response_class=Response,
    summary="Export the confirmed addresses",
    description="Three columns — email, locale, confirmed_at — for the confirmed rows only; a value a "
    "spreadsheet would run as a formula is written as text.",
)
async def export_waitlist(request: Request, db: AsyncSession = Depends(get_db)) -> Response:
    rows, _total = await waitlist.confirmed_rows(db, None, 0, None)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["email", "locale", "confirmed_at"])
    for row in rows:
        stamp = row.confirmed_at.isoformat(timespec="seconds") if row.confirmed_at else ""
        writer.writerow([as_text(row.email), waitlist.page_locale(row.locale), stamp])
    _logged(request, db, "exported", len(rows))
    await db.commit()
    return Response(
        out.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="waitlist-{today_local().isoformat()}.csv"'},
    )


@router.delete(
    "/{signup_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Erase an address on request",
    description="The row goes and nothing of it stays: an erasure leaves no fingerprint.",
)
async def erase_signup(signup_id: int, request: Request, db: AsyncSession = Depends(get_db)) -> Response:
    if not await waitlist.erase(db, signup_id):
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found.")
    _logged(request, db, "deleted", 1)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/unsubscribes",
    response_model=WaitlistUnsubscribes,
    summary="Who unsubscribed, and when",
    description="Counts per month only: a fingerprint names nobody, so this read is not logged as a look at addresses.",
)
async def waitlist_unsubscribes(db: AsyncSession = Depends(get_db)) -> WaitlistUnsubscribes:
    months = await waitlist.unsubscribes_by_month(db)
    return WaitlistUnsubscribes(
        total=sum(count for _month, count in months),
        months=[WaitlistMonth(month=month, count=count) for month, count in months],
    )


@router.post(
    "/unsubscribes/lookup",
    response_model=WaitlistLookupResult,
    summary="Did this address unsubscribe?",
    description="Looks the address up by its fingerprint; logged as a search.",
)
async def lookup_unsubscribe(
    body: WaitlistLookup, request: Request, db: AsyncSession = Depends(get_db)
) -> WaitlistLookupResult:
    when = await waitlist.unsubscribed_on(db, body.email)
    _logged(request, db, "searched", 1 if when else 0)
    await db.commit()
    return WaitlistLookupResult(unsubscribed=when is not None, unsubscribed_at=when)


@router.post(
    "/launch-mail",
    response_model=WaitlistLaunchResult,
    summary="Send the launch mail",
    description=(
        "One mail to every confirmed address the launch mail has not reached, in its language, with "
        "its unsubscribe link and the one-click headers. Each row is stamped as it is mailed, so a "
        "second run mails nobody twice. 503 when no mail server is set, 502 when it cannot be reached."
    ),
)
async def launch_mail(
    body: WaitlistLaunchRequest, request: Request, db: AsyncSession = Depends(get_db)
) -> WaitlistLaunchResult:
    words: dict[str, tuple[str, str]] = {loc: (w.subject, w.body) for loc, w in body.texts.items()}
    try:
        result = await waitlist.send_launch_mail(db, words)
    except waitlist.MailerMissing as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail="No mail server is set.") from exc
    except waitlist.MailNotSent as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail="The mail server could not be reached.") from exc
    _logged(request, db, "launch_mailed", result.sent)
    await db.commit()
    return WaitlistLaunchResult(
        sent=result.sent, failed=result.failed, deferred=result.deferred, remaining=result.remaining
    )
