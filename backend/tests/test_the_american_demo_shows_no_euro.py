"""The American demo household shows no euro anywhere (#1851): the backend half of the E2E walk.

An installation with country US computes in dollars (`test_base_currency_per_installation.py`
holds the rule); this walks what the screens read from the American demo — the dashboard, the
budgets board, Insights and the report builder — over HTTP, the way the demo frontend asks, and
looks in every answer for the euro: a currency field that says EUR, and an EUR or a € inside any
text. The frontend half, the same household in a browser, is `frontend/e2e/us-demo-no-euro.spec.ts`.

WHAT IT CANNOT SEE: a figure computed in euros and labelled with no currency at all (a bare number
the screen formats in the base). Whether each number is in dollars is what `money_parity.py`
measures on the same household; this test reads the labels.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator, Iterator
from datetime import timedelta
from typing import Any

import pytest
import time_machine
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.api.deps import get_db, get_overlay_db
from app.core.config import apply_db_overrides
from app.core.sql_functions import register_unicode_lower
from app.core.timezone import today_local
from app.main import app
from app.models.auth import AuthUser
from app.services import demo_data
from app.services.settings_store import load_settings_overrides
from tests.schema_template import create_schema

#: What the dashboard, the budgets board and Insights read on load (`frontend/src/hooks`).
_READS = (
    "/api/v1/region",
    "/api/v1/system/fx/rates",
    "/api/v1/accounts",
    "/api/v1/dashboard/summary",
    "/api/v1/dashboard/financial-health",
    "/api/v1/dashboard/networth",
    "/api/v1/dashboard/daily-spend",
    "/api/v1/dashboard/cashflow",
    "/api/v1/dashboard/categories",
    "/api/v1/dashboard/recurring-income",
    "/api/v1/dashboard/recurring",
    "/api/v1/dashboard/alerts",
    "/api/v1/dashboard/forecast",
    "/api/v1/dashboard/safe-to-spend",
    "/api/v1/dashboard/currency-exposure",
    "/api/v1/dashboard/annual?year={year}",
    "/api/v1/dashboard/savings-goals",
    "/api/v1/dashboard/income-sources",
    "/api/v1/dashboard/net-worth-history",
    "/api/v1/dashboard/net-worth-entries?from_date={year_ago}",
    "/api/v1/dashboard/insights",
    "/api/v1/budgets/envelopes",
    "/api/v1/budgets/envelopes/trend?month_key={month}&category_id=cat_groceries",
    "/api/v1/insights/month",
    "/api/v1/insights/years",
    "/api/v1/insights/slope",
    "/api/v1/reports/templates",
)

_EURO_TEXT = re.compile(r"€|\bEUR\b")

#: WHAT THE AMERICAN DEMO STILL SAYS IN EUROS, by endpoint and place (an array's index left out),
#: each owned by the issue that converts it, measured on 1 October 2026. The list may only shrink:
#: a place that is not on it fails the walk. One that left it is taken off by hand; the walk does
#: not insist, because #1849 converts these endpoints beside this change.
_LEFT: dict[str, frozenset[str]] = {}


def euro_in(body: Any, path: str = "$") -> list[tuple[str, str]]:
    """Every place in `body` that names the euro, with what it says: a `currency`/`*_currency`/
    `base` field that is EUR, or a text with an EUR or a € in it (a trace's `unit` included). A
    place is its path with an array's index left out (`$.rows[].currency`), so the same field of
    every row is one place. Field NAMES are not read: `amount_eur` and its kin are renamed by
    #1850, and a name is no amount."""
    found: list[tuple[str, str]] = []
    if isinstance(body, dict):
        for key, value in body.items():
            where = f"{path}.{key}"
            if isinstance(value, str) and (key == "base" or key.endswith("currency")) and value.upper() == "EUR":
                found.append((where, value))
            else:
                found.extend(euro_in(value, where))
    elif isinstance(body, list):
        for item in body:
            found.extend(euro_in(item, f"{path}[]"))
    elif isinstance(body, str) and _EURO_TEXT.search(body):
        found.append((path, body[:80]))
    return found


def test_the_walk_finds_the_euro_where_it_is() -> None:
    """The finder itself: each shape it must catch, and the two it must leave."""
    assert euro_in({"currency": "EUR"}) == [("$.currency", "EUR")]
    assert euro_in({"rows": [{"base_currency": "eur"}]}) == [("$.rows[].base_currency", "eur")]
    assert euro_in({"base": "EUR"}) == [("$.base", "EUR")]
    assert euro_in({"text": "You spent € 12 more"}) == [("$.text", "You spent € 12 more")]
    assert euro_in({"steps": [{"unit": "EUR"}]}) == [("$.steps[].unit", "EUR")]
    assert euro_in({"amount_eur": 12.5, "name": "Europe trip", "currency": "USD"}) == []


@pytest.fixture
def _the_settings_go_with_the_test() -> Iterator[None]:
    yield
    apply_db_overrides({})


#: Three days of the year, as `test_the_american_demo_household.py` reads the household: a text
#: that names an amount depends on the month it falls in.
_DAYS = ("2026-01-20", "2026-03-01", "2026-10-01")


@pytest.fixture(params=_DAYS)
async def american_demo(
    request: pytest.FixtureRequest, _the_settings_go_with_the_test: None
) -> AsyncIterator[AsyncClient]:
    """The American household in a database of its own, served as its demo backend serves it: its
    settings loaded as the start loads them (`main.py`, `load_settings_overrides`). Seeded and read
    with the clock held at noon of one of `_DAYS`."""
    from app.api.v1.endpoints import auth as auth_endpoints
    from app.api.v1.endpoints.transactions import _invalidate_duplicate_cache

    engine = create_async_engine(
        "sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    # The demo's engine folds a non-ASCII capital as the app's does (`demo_data`, #1969).
    event.listen(engine.sync_engine, "connect", register_unicode_lower)
    clock = time_machine.travel(f"{request.param} 12:00:00", tick=False)
    clock.start()
    try:
        async with engine.begin() as conn:
            await conn.run_sync(create_schema)
        maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
        async with maker() as session:
            session.add(AuthUser(username="demo", password_hash="unusable"))  # noqa: S106 — never authenticates
            await session.flush()
            await session.run_sync(demo_data.build_household, "us")
            await session.commit()
            await load_settings_overrides(session)

        async def demo_db() -> AsyncIterator[AsyncSession]:
            async with maker() as session:
                yield session

        _invalidate_duplicate_cache()
        auth_endpoints._login_history.clear()
        app.dependency_overrides[get_db] = demo_db
        app.dependency_overrides[get_overlay_db] = demo_db
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()
        clock.stop()


@pytest.mark.asyncio
async def test_the_american_demo_names_no_euro_on_any_screen(american_demo: AsyncClient) -> None:
    region = (await american_demo.get("/api/v1/region")).json()
    assert (region["country"], region["base_currency"]) == ("US", "USD"), region

    today = today_local()
    year_ago = (today - timedelta(days=365)).isoformat()
    found: dict[str, list[tuple[str, str]]] = {}
    for path in (read.format(year=today.year, year_ago=year_ago, month=today.strftime("%Y-%m")) for read in _READS):
        response = await american_demo.get(path)
        assert response.status_code == 200, f"{path}: {response.status_code} {response.text[:300]}"
        found[path] = euro_in(response.json())

    # The report builder: every template the demo seeds, previewed over the last twelve months.
    for template in (await american_demo.get("/api/v1/reports/templates")).json():
        body = {
            "from_date": year_ago,
            "to_date": today.isoformat(),
            "locale": "en",
            "runtime_filters": {},
            "config_json": template["config_json"],
        }
        response = await american_demo.post("/api/v1/reports/preview", json=body)
        assert response.status_code == 200, f"preview {template['name']}: {response.text[:300]}"
        found[f"/api/v1/reports/preview ({template['name']})"] = euro_in(response.json())

    new = {
        path: [f"{place} = {value!r}" for place, value in places if place not in _LEFT.get(path, frozenset())]
        for path, places in found.items()
    }
    new = {path: places for path, places in new.items() if places}
    assert not new, "the American demo names the euro:\n" + "\n".join(
        f"{path}: {', '.join(places[:6])}{' …' if len(places) > 6 else ''}" for path, places in new.items()
    )
