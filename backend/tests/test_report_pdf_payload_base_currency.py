"""A scheduled PDF writes its money in the installation's base currency (#1928).

The render-session payload carried the zone, the country and the language, and not the base
currency, so the headless page that prints a scheduled report kept the euro a fresh browser starts
with: a dollar installation's report arrived with "€" in every money cell. The export a reader
starts in the app had the base from `/region` all along. The payload now names the base, and the
print page adopts it (`report-template-print-base-currency.test.tsx`).
"""

from __future__ import annotations

from datetime import date

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import base_currency
from app.services.report_pdf_renderer import generate_template_pdf_bytes
from tests.test_report_pdf_renderer import _TEMPLATE_CONFIG

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("fresh_installation")]


async def _payload_for(db: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    captured: dict[str, object] = {}

    def _capture_session(payload: dict[str, object], **_kwargs: object) -> str:
        captured["payload"] = payload
        return "sess_base"

    async def _fake_post(_self: object, _url: str, **_kwargs: object) -> httpx.Response:
        return httpx.Response(
            200, headers={"content-type": "application/pdf"}, content=b"%PDF-1.4 base"
        )

    monkeypatch.setattr(
        "app.services.report_render_session.create_render_session", _capture_session
    )
    monkeypatch.setattr("httpx.AsyncClient.post", _fake_post)
    await generate_template_pdf_bytes(
        db=db,
        config_json=_TEMPLATE_CONFIG,
        from_date=date(2026, 1, 1),
        to_date=date(2026, 1, 31),
        runtime_filters={},
        title="Board pack",
        description="",
        locale="en",
        generated_at="2026-02-15T00:00:00+01:00",
    )
    payload = captured["payload"]
    assert isinstance(payload, dict)
    return payload


async def test_the_payload_names_a_dollar_base(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert await base_currency.choose(db_session, "USD") == "USD"
    await db_session.commit()

    payload = await _payload_for(db_session, monkeypatch)

    assert payload["base_currency"] == "USD"


async def test_the_payload_names_a_yen_base_whose_decimals_the_page_knows(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The code alone: the page's money table (`lib/money.ts`) gives the yen no decimals."""
    assert await base_currency.choose(db_session, "JPY") == "JPY"
    await db_session.commit()

    payload = await _payload_for(db_session, monkeypatch)

    assert payload["base_currency"] == "JPY"


async def test_an_installation_that_never_chose_names_the_euro(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = await _payload_for(db_session, monkeypatch)

    assert payload["base_currency"] == "EUR"
