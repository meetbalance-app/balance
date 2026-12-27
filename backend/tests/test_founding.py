"""Founding survey endpoint tests.

The founding checkout on Mollie, its status read and its webhook are gone (#2604); what is left is
the anonymous price survey: on only where FOUNDING_SURVEY and the landing are both on, validated,
throttled per client (IPv4 address or IPv6 /64), no PII.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import founding as founding_ep
from app.core.config import get_settings
from app.models.founding_survey import FoundingSurvey
from tests.waitlist_harness import landing_on_fixture  # noqa: F401 — a fixture, asked for by name


@pytest.fixture(autouse=True)
def _reset_rate_limit() -> None:
    founding_ep._survey_history.clear()


@pytest.fixture(name="survey_on")
def survey_on_fixture(monkeypatch: pytest.MonkeyPatch, landing_on: None) -> Iterator[None]:
    """The survey answers only where FOUNDING_SURVEY is on as well as the landing (#2604)."""
    monkeypatch.setenv("FOUNDING_SURVEY", "true")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_founding_prefix_is_open_auth() -> None:
    """Owner-applied auth exemption: the founding survey is reachable without a session in
    production. A protected route stays gated."""
    from app.api.deps import _is_open_auth_path

    assert _is_open_auth_path("/api/v1/founding")
    assert _is_open_auth_path("/api/v1/founding/survey")
    assert not _is_open_auth_path("/api/v1/accounts")


# ── founding survey: anonymous willingness-to-pay, no PII, validated, throttled ──


@pytest.mark.asyncio
async def test_survey_stores_amount_and_locale(
    client: AsyncClient, survey_on: None, db_session: AsyncSession
) -> None:
    resp = await client.post("/api/v1/founding/survey", json={"amount": 60, "locale": "nl"})
    assert resp.status_code == 201
    row = (
        await db_session.execute(select(FoundingSurvey).where(FoundingSurvey.amount == 60))
    ).scalar_one()
    assert row.amount == 60
    assert row.locale == "nl"


@pytest.mark.asyncio
@pytest.mark.parametrize("amount", [-1, 100001, 999999999])
async def test_survey_amount_out_of_range_rejected(
    client: AsyncClient, survey_on: None, amount: int
) -> None:
    resp = await client.post("/api/v1/founding/survey", json={"amount": amount, "locale": "en"})
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_survey_bad_locale_coerced_to_en(
    client: AsyncClient, survey_on: None, db_session: AsyncSession
) -> None:
    resp = await client.post("/api/v1/founding/survey", json={"amount": 40, "locale": "fr"})
    assert resp.status_code == 201
    row = (
        await db_session.execute(select(FoundingSurvey).where(FoundingSurvey.amount == 40))
    ).scalar_one()
    assert row.locale == "en"


@pytest.mark.asyncio
async def test_survey_response_has_no_pii(client: AsyncClient, survey_on: None) -> None:
    # The model holds only amount/locale/created_at; the response must leak nothing.
    resp = await client.post("/api/v1/founding/survey", json={"amount": 55, "locale": "de"})
    assert resp.status_code == 201
    assert "@" not in resp.text
    assert resp.json() == {"stored": True}


@pytest.mark.asyncio
async def test_survey_is_rate_limited(client: AsyncClient, survey_on: None) -> None:
    for _ in range(founding_ep._SURVEY_RATE_LIMIT):
        ok = await client.post("/api/v1/founding/survey", json={"amount": 50, "locale": "en"})
        assert ok.status_code == 201
    blocked = await client.post("/api/v1/founding/survey", json={"amount": 50, "locale": "en"})
    assert blocked.status_code == 429


@pytest.mark.asyncio
async def test_survey_is_off_without_the_landing(client: AsyncClient, db_session: AsyncSession) -> None:
    # LANDING_PAGE off (the default) -> 404 and no row, as the waitlist (#2019): an install that
    # serves no landing carries no anonymous writer into its primary DB.
    resp = await client.post("/api/v1/founding/survey", json={"amount": 50, "locale": "en"})
    assert resp.status_code == 404
    assert (await db_session.execute(select(FoundingSurvey))).scalars().all() == []


@pytest.mark.asyncio
async def test_survey_is_off_on_a_landing_without_the_switch(
    client: AsyncClient, db_session: AsyncSession, landing_on: None
) -> None:
    # Its one form went with the checkout (#2604): the landing alone does not open the survey.
    resp = await client.post("/api/v1/founding/survey", json={"amount": 50, "locale": "en"})
    assert resp.status_code == 404
    assert (await db_session.execute(select(FoundingSurvey))).scalars().all() == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/v1/founding/config"),
        ("POST", "/api/v1/founding/checkout"),
        ("GET", "/api/v1/founding/status/tr_x"),
        ("POST", "/api/v1/founding/webhook"),
    ],
)
async def test_the_founding_checkout_is_gone(
    client: AsyncClient, survey_on: None, method: str, path: str
) -> None:
    # The Mollie checkout, its status read and its webhook were removed (#2604): even with the
    # landing on, nothing under /founding but the survey answers.
    resp = await client.request(method, path)
    assert resp.status_code in {404, 405}
