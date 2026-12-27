"""The moment the mail names travels as an instant, with the reader's clock beside it.

MEASURED 14 September 2026 (the second readers of the block after the status): the dispatcher
keeps `generated_at` the way every audit column does — naive UTC, `now_utc()` — and handed it to
the label route as a bare `.isoformat()`. The route parses that as the process's own clock, and
the process runs on a UTC box, so the mail said `Cijfers bijgewerkt op 1 september 04:12` for
her `06:12`: the UTC digits, without a mark, which is the one thing the owner's row 4 named.

The request carries the offset now (`+02:00` in summer, `+01:00` in winter) and the zone by
name (`local_tz()`), so the route can set the line in the reader's clock whatever the box runs.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

# By name, so the suite's stub of the module attribute (conftest) does not stand in for it.
from app.services.report_pdf_renderer import fetch_period_words


class _Captured:
    json: dict[str, Any] | None = None


async def _capture_post(
    self: httpx.AsyncClient, url: str, *, json: dict[str, Any], headers: dict[str, str] | None = None
) -> httpx.Response:
    # The render routes answer only the backend (#1351), so the call carries its bearer now.
    _Captured.json = json
    return httpx.Response(200, json={"label": "augustus 2026", "bodyLine": "x"})


@pytest.mark.parametrize(
    ("naive_utc", "expected"),
    [
        # Summer: Amsterdam is UTC+2, so 04:12Z is 06:12 — her morning hour.
        (datetime(2026, 9, 1, 4, 12), "2026-09-01T06:12:00+02:00"),
        # Winter: UTC+1, and a late evening in UTC is already the next day in Amsterdam.
        (datetime(2026, 1, 31, 23, 30), "2026-02-01T00:30:00+01:00"),
    ],
)
async def test_the_moment_carries_its_offset_and_the_zone_travels_by_name(
    monkeypatch: pytest.MonkeyPatch, naive_utc: datetime, expected: str
) -> None:
    monkeypatch.setattr(httpx.AsyncClient, "post", _capture_post)
    _Captured.json = None
    words = await fetch_period_words(
        from_date=datetime(2026, 8, 1).date(),
        to_date=datetime(2026, 8, 31).date(),
        locale="nl",
        generated_at=naive_utc,
        rhythm="previous_month",
    )
    assert words == {"label": "augustus 2026", "bodyLine": "x"}
    assert _Captured.json is not None
    assert _Captured.json["generatedAt"] == expected
    assert _Captured.json["timeZone"] == "Europe/Amsterdam"


async def test_an_aware_moment_is_taken_as_it_says(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(httpx.AsyncClient, "post", _capture_post)
    _Captured.json = None
    await fetch_period_words(
        from_date=datetime(2026, 8, 1).date(),
        to_date=datetime(2026, 8, 31).date(),
        locale="nl",
        generated_at=datetime(2026, 9, 1, 4, 12, tzinfo=UTC),
        rhythm="previous_month",
    )
    assert _Captured.json is not None
    assert _Captured.json["generatedAt"] == "2026-09-01T06:12:00+02:00"


async def test_without_a_moment_no_zone_is_sent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(httpx.AsyncClient, "post", _capture_post)
    _Captured.json = None
    await fetch_period_words(
        from_date=datetime(2026, 8, 1).date(), to_date=datetime(2026, 8, 31).date(), locale="nl"
    )
    assert _Captured.json is not None
    assert "generatedAt" not in _Captured.json and "timeZone" not in _Captured.json


async def test_the_clock_is_the_installations_own(monkeypatch: pytest.MonkeyPatch) -> None:
    """A New York installation (#1799): the mail's moment in New York's clock, the zone by its name,
    and the country that writes the date."""
    from app.core.config import apply_db_overrides

    monkeypatch.setattr(httpx.AsyncClient, "post", _capture_post)
    _Captured.json = None
    apply_db_overrides({"INSTALLATION_COUNTRY": "US", "INSTALLATION_TIMEZONE": "America/New_York"})
    try:
        await fetch_period_words(
            from_date=datetime(2026, 8, 1).date(),
            to_date=datetime(2026, 8, 31).date(),
            locale="en",
            generated_at=datetime(2026, 9, 1, 12, 12),
            rhythm="previous_month",
        )
    finally:
        apply_db_overrides({})
    assert _Captured.json is not None
    assert _Captured.json["generatedAt"] == "2026-09-01T08:12:00-04:00"
    assert _Captured.json["timeZone"] == "America/New_York"
    # And the country whose notation the line is written in.
    assert (_Captured.json["country"], _Captured.json["countryChosen"]) == ("US", True)
