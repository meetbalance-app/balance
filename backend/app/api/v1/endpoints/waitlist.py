from __future__ import annotations

import base64
import hashlib
import time
from collections import deque
from html import escape
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db
from app.core.client_ip import rate_key, resolve_client_ip
from app.core.config import get_settings
from app.services import brand_colors as bc
from app.services import waitlist


def _landing_on() -> None:
    """The waitlist is the public landing's (#2019): without it, an install takes no anonymous row."""
    if not get_settings().LANDING_PAGE:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")


router = APIRouter(dependencies=[Depends(_landing_on)])
_EMAIL_RE = waitlist.ADDRESS

# Per-client sliding-window limits, in memory; a client is its IPv4 address or its IPv6 /64 (#2080).
_SIGNUP_RATE_LIMIT = 5
_UNSUB_RATE_LIMIT = 10
_CONFIRM_RATE_LIMIT = 10
_RATE_WINDOW_S = 60
_signup_history: dict[str, deque[float]] = {}
_unsub_history: dict[str, deque[float]] = {}
#: One-click unsubscribes, each counted before it runs and given back once it removed its row (#2145).
_unsub_misses: dict[str, deque[float]] = {}
_confirm_history: dict[str, deque[float]] = {}
#: Signups an hour from all clients together (#2080): many addresses fill neither list nor quota.
_SIGNUP_HOURLY_CAP = 200
_HOUR_S = 3600
_signup_hour: deque[float] = deque()


def _client(request: Request) -> str:
    return rate_key(resolve_client_ip(request))


def _rate_ok(history: dict[str, deque[float]], client: str, limit: int) -> bool:
    now = time.monotonic()
    cutoff = now - _RATE_WINDOW_S
    # Evict stale buckets so the dict does not grow unbounded.
    for key in [key for key, hist in history.items() if not hist or hist[-1] < cutoff]:
        if key != client:
            del history[key]
    hist = history.setdefault(client, deque())
    while hist and hist[0] < cutoff:
        hist.popleft()
    if len(hist) >= limit:
        return False
    hist.append(now)
    return True


def _hour_ok() -> bool:
    now = time.monotonic()
    while _signup_hour and _signup_hour[0] < now - _HOUR_S:
        _signup_hour.popleft()
    if len(_signup_hour) >= _SIGNUP_HOURLY_CAP:
        return False
    _signup_hour.append(now)
    return True


class WaitlistSignupCreate(BaseModel):
    """Payload for registering a public waitlist signup from the landing page."""

    email: str = Field(
        min_length=3,
        max_length=254,
        description="Email address to add to the waitlist; trimmed and lowercased before storage.",
    )
    locale: str = Field(
        default="en",
        max_length=8,
        description="The language of the confirmation mail and the pages it opens: 'en', 'nl' or 'de'.",
    )
    company: str | None = Field(
        default=None,
        max_length=254,
        description=(
            "Honeypot. A human never sees this field and never fills it; a bot walking the form "
            "fills every input it finds. A request carrying a value here is discarded silently."
        ),
    )

    model_config = ConfigDict(json_schema_extra={"example": {"email": "jane.doe@example.com", "locale": "en"}})

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        email = value.strip().lower()
        if not _EMAIL_RE.match(email):
            raise ValueError("Invalid email address.")
        return email

    @field_validator("locale")
    @classmethod
    def _known_locale(cls, value: str) -> str:
        return waitlist.page_locale(value)


class WaitlistSignupAck(BaseModel):
    """Deliberately membership-blind acknowledgement of a waitlist signup.

    Returned identically whether the address is new, waiting for its click or already on the list,
    so the endpoint never reveals whether a given email is registered (no enumeration oracle).
    """

    status: str = Field(
        description="Always 'ok' — a fixed acknowledgement that carries no membership information.",
    )

    model_config = ConfigDict(json_schema_extra={"example": {"status": "ok"}})


@router.post(
    "/signups",
    response_model=WaitlistSignupAck,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Create waitlist signup",
    description=(
        "Stores a pending signup and mails it a confirmation link; the address is on the list only "
        "after the request its confirmation page sends (#2080). Returns an identical "
        "acknowledgement for a new, a pending and a confirmed address, and mails one address at "
        "most once a day. 503 when no mail server is set and 502 when the mail could not be sent; "
        "neither stores anything."
    ),
)
async def create_waitlist_signup(
    body: WaitlistSignupCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> WaitlistSignupAck:
    """Store a pending signup and send its confirmation; the answer never says which it was."""
    # Keyed on the genuine client (trusted-proxy-aware), not the reverse proxy.
    if not _rate_ok(_signup_history, _client(request), _SIGNUP_RATE_LIMIT):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many signup requests. Max {_SIGNUP_RATE_LIMIT} per {_RATE_WINDOW_S}s.",
        )
    if not _hour_ok():
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many signups right now. Please try again later.",
        )
    if not waitlist.mailer_ready():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The waitlist cannot send its confirmation mail right now.",
        )

    # HONEYPOT (#129): a field no reader sees. Discarded with the clean answer and no log line: a
    # bot that can tell rejection from acceptance learns to leave the field empty.
    if (body.company or "").strip():
        return WaitlistSignupAck(status="ok")

    try:
        await waitlist.request_confirmation(db, body.email, body.locale)
    except waitlist.MailNotSent as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The confirmation mail could not be sent. Please try again later.",
        ) from exc
    return WaitlistSignupAck(status="ok")


# THE TWO PAGES A MAIL OPENS. A GET only draws one button: mail scanners open links, some running
# script, so only the button's POST is consent (#2080, point 8). No script; the CSP allows one style.

_STYLE = (
    f"body{{font-family:system-ui,sans-serif;max-width:32rem;margin:12vh auto;padding:0 1.5rem;"
    f"color:{bc.TEXT_PRIMARY};background:{bc.BG_BASE}}}h1{{font-weight:600}}"
    f"a{{color:{bc.ACCENT_TEXT}}}button{{font:inherit;font-weight:600;padding:.7rem 1.3rem;"
    f"border:0;border-radius:999px;background:{bc.ACCENT};color:{bc.WHITE};cursor:pointer}}"
)
_STYLE_HASH = "'sha256-" + base64.b64encode(hashlib.sha256(_STYLE.encode()).digest()).decode() + "'"
_PAGE_CSP = (
    f"default-src 'none'; style-src {_STYLE_HASH}; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
)


def _page(locale: str | None, title_key: str, body_key: str, form: tuple[str, str] | None = None) -> HTMLResponse:
    """A page in the signup's language; with `form` — (action, button text key) — one button that posts."""
    loc = waitlist.page_locale(locale)
    title, body = waitlist.text(loc, title_key), waitlist.text(loc, body_key)
    sends = ""
    if form is not None:
        action, button = form
        sends = (
            f'<form method="post" action="{escape(action)}">'
            f'<button type="submit">{escape(waitlist.text(loc, button))}</button></form>'
        )
    home = waitlist.public_base()
    html = (
        f'<!doctype html><html lang="{escape(loc)}"><head><meta charset="utf-8" />'
        '<meta name="viewport" content="width=device-width, initial-scale=1" />'
        '<meta name="robots" content="noindex" />'
        f"<title>{escape(title)} — Balance</title><style>{_STYLE}</style></head>"
        f"<body><h1>{escape(title)}</h1><p>{escape(body)}</p>{sends}"
        f'<p><a href="{escape(home)}/">&larr; {escape(home.split("://", 1)[-1])}</a></p></body></html>'
    )
    return HTMLResponse(html, headers={"Content-Security-Policy": _PAGE_CSP})


def _self_post(purpose: str, token: str, locale: str | None) -> str:
    return f"/api/v1/waitlist/{purpose}?token={quote(token.strip()[:64])}&lang={waitlist.page_locale(locale)}"


def _link_rate(request: Request, history: dict[str, deque[float]], limit: int) -> None:
    if not _rate_ok(history, _client(request), limit):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many requests. Max {limit} per {_RATE_WINDOW_S}s.",
        )


_TOKEN = Query(description="The per-row token from the link in the mail.")
_LANG = Query(default="en", description="The page's language where the token names no row: en, nl or de.")


@router.get(
    "/confirm",
    response_class=HTMLResponse,
    summary="Open the confirmation link",
    description="Draws a page with one button, which sends the confirmation; opening it confirms nothing.",
)
async def confirm_page(
    request: Request, token: str = _TOKEN, lang: str = _LANG, db: AsyncSession = Depends(get_db)
) -> HTMLResponse:
    _link_rate(request, _confirm_history, _CONFIRM_RATE_LIMIT)
    row = await waitlist.peek(db, "confirm", token)
    if row is None:
        return _page(lang, "expired_title", "expired_body")
    loc = row.locale or lang
    if row.confirmed_at is not None:
        return _page(loc, "confirmed_title", "confirmed_body")
    return _page(loc, "confirm_page_title", "confirm_page_body", (_self_post("confirm", token, loc), "confirm_button"))


@router.post(
    "/confirm",
    response_class=HTMLResponse,
    summary="Confirm a waitlist signup",
    description=(
        "The request the confirmation page's button sends: the row its token names is on the list from now, "
        "and a fingerprint its address left by unsubscribing before goes."
    ),
)
async def confirm_signup(
    request: Request, token: str = _TOKEN, lang: str = _LANG, db: AsyncSession = Depends(get_db)
) -> HTMLResponse:
    _link_rate(request, _confirm_history, _CONFIRM_RATE_LIMIT)
    row = await waitlist.confirm(db, token)
    if row is None:
        return _page(lang, "expired_title", "expired_body")
    return _page(row.locale or lang, "confirmed_title", "confirmed_body")


@router.get(
    "/unsubscribe",
    response_class=HTMLResponse,
    summary="Open the unsubscribe link",
    description=(
        "Draws a page with one button, which sends the unsubscribe; opening it removes nothing, so a link scanner "
        "unsubscribes nobody. The same page for every token, valid or not."
    ),
)
async def unsubscribe_page(
    request: Request, token: str = _TOKEN, lang: str = _LANG, db: AsyncSession = Depends(get_db)
) -> HTMLResponse:
    _link_rate(request, _unsub_history, _UNSUB_RATE_LIMIT)
    row = await waitlist.peek(db, "unsubscribe", token)
    loc = (row.locale if row else None) or lang
    form = (_self_post("unsubscribe", token, loc), "unsubscribe_link")
    return _page(loc, "unsubscribe_page_title", "unsubscribe_page_body", form)


@router.post(
    "/unsubscribe",
    response_class=HTMLResponse,
    summary="Unsubscribe from the waitlist",
    description=(
        "Removes the one row its token names and keeps only a fingerprint of the address and the "
        "moment. The target of the mail's List-Unsubscribe header (RFC 8058 one-click: the token in "
        "the query, List-Unsubscribe=One-Click in the body) and of the unsubscribe page's button. "
        "Membership-blind: the same page whether or not the row existed. One-click requests come from "
        "the mail provider's servers, many readers behind one address: each counts against the client's "
        "limit while it runs, and one that removed its row is given back."
    ),
)
async def unsubscribe_waitlist(
    request: Request, token: str = _TOKEN, lang: str = _LANG, db: AsyncSession = Depends(get_db)
) -> HTMLResponse:
    client = _client(request)
    _link_rate(request, _unsub_misses, _UNSUB_RATE_LIMIT)
    locale = await waitlist.unsubscribe(db, token)
    if locale is not None and (counted := _unsub_misses.get(client)):
        counted.pop()
    return _page(locale or lang, "unsubscribed_title", "unsubscribed_body")
