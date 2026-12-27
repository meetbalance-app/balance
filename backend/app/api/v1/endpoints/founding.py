"""The founding page's anonymous price survey, for the marketing landing.

- POST /survey -> stores one anonymous willingness-to-pay answer (amount + locale + time, no PII).

The release ships without founding payments (#2604), so the survey answers only where both
FOUNDING_SURVEY (off by default) and the landing (LANDING_PAGE, as the waitlist, #2019) are on: no
install carries an anonymous writer into its primary DB that no page calls. A client is its IPv4
address or its IPv6 /64, as on the waitlist (#2080). This never touches the app's financial ledger.
"""

from __future__ import annotations

import time
from collections import deque

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db
from app.api.v1.endpoints.waitlist import _client
from app.core.config import get_settings
from app.models.founding_survey import FoundingSurvey

router = APIRouter()

_SURVEY_MAX = 100000  # sane upper bound on an anonymous yearly-price guess (EUR)
_LOCALES = frozenset({"en", "nl", "de"})

# Per-client sliding-window rate limit; a client is its IPv4 address or its IPv6 /64.
_SURVEY_RATE_LIMIT = 5
_RATE_WINDOW_S = 60
_survey_history: dict[str, deque[float]] = {}


def _rate_ok(history: dict[str, deque[float]], client_ip: str, limit: int) -> bool:
    now = time.monotonic()
    cutoff = now - _RATE_WINDOW_S
    for ip in [ip for ip, hist in history.items() if not hist or hist[-1] < cutoff]:
        if ip != client_ip:
            del history[ip]
    hist = history.setdefault(client_ip, deque())
    while hist and hist[0] < cutoff:
        hist.popleft()
    if len(hist) >= limit:
        return False
    hist.append(now)
    return True


def _check_survey_rate_limit(client_ip: str) -> bool:
    return _rate_ok(_survey_history, client_ip, _SURVEY_RATE_LIMIT)


class SurveyRequest(BaseModel):
    """Anonymous price-benchmark answer from the founding survey (no PII)."""

    model_config = ConfigDict(json_schema_extra={"example": {"amount": 60, "locale": "en"}})

    amount: int = Field(description="Guessed fair yearly price in whole EUR (0–100000); no PII.")
    locale: str = Field(default="en", description="UI locale the survey was shown in: 'en', 'nl', or 'de'.")

    @field_validator("amount")
    @classmethod
    def _valid_amount(cls, v: int) -> int:
        if not 0 <= v <= _SURVEY_MAX:
            raise ValueError(f"amount must be between 0 and {_SURVEY_MAX}")
        return v

    @field_validator("locale")
    @classmethod
    def _valid_survey_locale(cls, v: str) -> str:
        return v if v in _LOCALES else "en"


@router.post("/survey", status_code=status.HTTP_201_CREATED)
async def founding_survey(
    payload: SurveyRequest, request: Request, db: AsyncSession = Depends(get_db)
) -> dict[str, bool]:
    """Store an anonymous willingness-to-pay data point (amount + locale + time), the
    founding survey's price benchmark. No PII, unauthenticated, rate-limited,
    value validated server-side. Answers 404 unless FOUNDING_SURVEY and LANDING_PAGE
    are both on (#2604, #2019), so no install carries an anonymous writer into its
    primary DB that no page calls."""
    settings = get_settings()
    if not (settings.LANDING_PAGE and settings.FOUNDING_SURVEY):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")
    if not _check_survey_rate_limit(_client(request)):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many survey submissions. Max {_SURVEY_RATE_LIMIT} per {_RATE_WINDOW_S}s.",
        )
    db.add(FoundingSurvey(amount=payload.amount, locale=payload.locale))
    await db.commit()
    return {"stored": True}
