"""The window's label is asked of the frontend, and a frontend that cannot answer is `None`."""

from __future__ import annotations

from datetime import date

import httpx
import pytest

from app.services import report_pdf_renderer
from app.services.report_pdf_renderer import fetch_period_label, fetch_period_words

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _the_real_words_under_the_label(monkeypatch: pytest.MonkeyPatch) -> None:
    """The suite stubs `fetch_period_words` (conftest.py, #1793), and the label is built on it: this
    file puts the real one back. Its tests replace the HTTP post, so nothing leaves the process."""
    monkeypatch.setattr(report_pdf_renderer, "fetch_period_words", fetch_period_words)


async def test_the_label_comes_back_from_the_frontend(monkeypatch: pytest.MonkeyPatch) -> None:
    posted: dict[str, object] = {}

    async def _fake_post(_self: object, url: str, **kwargs: object) -> httpx.Response:
        posted["url"] = url
        posted["json"] = kwargs.get("json")
        return httpx.Response(200, json={"label": "1–31 augustus 2026"})

    monkeypatch.setattr("httpx.AsyncClient.post", _fake_post)
    label = await fetch_period_label(
        from_date=date(2026, 8, 1), to_date=date(2026, 8, 31), locale="nl"
    )
    assert label == "1–31 augustus 2026"
    assert str(posted["url"]).endswith("/render/period-label")
    # The installation's country rides along (#1799); one that never chose writes as before.
    assert posted["json"] == {
        "from": "2026-08-01", "to": "2026-08-31", "locale": "nl", "country": "NL", "countryChosen": False,
    }


async def test_a_frontend_that_cannot_answer_is_none(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _refuse(_self: object, url: str, **kwargs: object) -> httpx.Response:
        return httpx.Response(502, text="no")

    monkeypatch.setattr("httpx.AsyncClient.post", _refuse)
    assert (
        await fetch_period_label(from_date=date(2026, 8, 1), to_date=date(2026, 8, 31), locale="nl")
        is None
    )

    async def _unreachable(_self: object, url: str, **kwargs: object) -> httpx.Response:
        raise httpx.ConnectError("down")

    monkeypatch.setattr("httpx.AsyncClient.post", _unreachable)
    assert (
        await fetch_period_label(from_date=date(2026, 8, 1), to_date=date(2026, 8, 31), locale="nl")
        is None
    )
