"""The installation's country and timezone (#1799).

An installation has a country and a timezone, two DB-managed settings. The zone is the clock of
every day and every scheduled job; the country decides the bank connection offered and the
currency a new account starts in. An installation that never chose reads NL and
Europe/Amsterdam and behaves as before.

Measured here: the days `today_local()` and `local_date_of()` count in a New York installation,
the hour every cron trigger fires at on a UTC host, the running jobs moving to a new zone without
a restart (a parked one staying parked), and the `/region` API with its 422 on an unknown value.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest
import time_machine
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import region
from app.core.config import apply_db_overrides, get_settings
from app.core.schedule_offset import cron_at
from app.core.timezone import local_date_of, local_tz, now_local, today_local
from app.models.app_setting import AppSetting

# 02:00 UTC on 1 October 2026: already the 1st in Amsterdam (04:00), still the 30th in New York
# (22:00, EDT).
_BOUNDARY = datetime(2026, 10, 1, 2, 0, tzinfo=UTC)


@pytest.fixture
def new_york() -> Iterator[None]:
    """A US installation on New York's clock, the way the settings layer loads it."""
    apply_db_overrides({"INSTALLATION_COUNTRY": "US", "INSTALLATION_TIMEZONE": "America/New_York"})
    yield
    apply_db_overrides({})


@pytest.fixture
def utc_host(monkeypatch: pytest.MonkeyPatch) -> None:
    """The host's zone is Etc/UTC; a `CronTrigger` built without a zone would read it (`tzlocal`)."""
    monkeypatch.setattr("apscheduler.triggers.cron.get_localzone", lambda: ZoneInfo("Etc/UTC"))


# ── the clock ─────────────────────────────────────────────────────────────────────────────────


def test_an_installation_that_never_chose_is_dutch_on_amsterdams_clock() -> None:
    assert get_settings().INSTALLATION_COUNTRY == "NL"
    assert str(local_tz()) == "Europe/Amsterdam"
    with time_machine.travel(_BOUNDARY, tick=False):
        assert today_local() == date(2026, 10, 1)
    assert region.bank_route() == "enable_banking"
    assert region.default_currency() == "EUR"


def test_a_new_york_installation_counts_its_days_in_new_york(new_york: None) -> None:
    with time_machine.travel(_BOUNDARY, tick=False):
        assert today_local() == date(2026, 9, 30)
        assert now_local().utcoffset() is not None
        assert (now_local().hour, now_local().minute) == (22, 0)
    # A naive stamp is UTC, and its day is New York's.
    assert local_date_of(datetime(2026, 10, 1, 2, 0)) == date(2026, 9, 30)


def test_every_cron_job_runs_on_the_installation_clock(new_york: None, utc_host: None) -> None:
    """The 08:10 report send of a New York installation on a UTC host fires at 08:10 in New York,
    not at 08:10 UTC (04:10 there)."""
    fired = cron_at(8, 10, offset=0).get_next_fire_time(None, datetime(2026, 9, 14, tzinfo=UTC))
    assert fired is not None
    local = fired.astimezone(ZoneInfo("America/New_York"))
    assert (local.date(), local.hour, local.minute) == (date(2026, 9, 14), 8, 10)


# ── a changed zone moves the running jobs ─────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_changed_zone_moves_the_running_jobs_and_a_parked_one_stays_parked(
    monkeypatch: pytest.MonkeyPatch, utc_host: None
) -> None:
    import app.main as main

    async def _nothing() -> None:
        return None

    scheduler = AsyncIOScheduler()
    scheduler.add_job(_nothing, trigger=cron_at(8, 10, offset=0), id="report")
    scheduler.add_job(_nothing, trigger=cron_at(3, 0, offset=0, day_of_week="sun"), id="weekly")
    scheduler.add_job(_nothing, trigger=cron_at(8, 0, offset=0), id="parked")
    scheduler.start(paused=False)
    scheduler.pause_job("parked")
    monkeypatch.setattr(main, "_active_scheduler", scheduler)
    try:
        apply_db_overrides({"INSTALLATION_TIMEZONE": "America/New_York"})
        assert main.reschedule_to_installation_zone() == 3

        zone = ZoneInfo("America/New_York")
        report, weekly, parked = (scheduler.get_job(i) for i in ("report", "weekly", "parked"))
        assert report is not None and weekly is not None and parked is not None
        assert {report.trigger.timezone, weekly.trigger.timezone, parked.trigger.timezone} == {zone}
        after = datetime(2026, 9, 14, tzinfo=UTC)  # a Monday
        fired = report.trigger.get_next_fire_time(None, after).astimezone(zone)
        assert (fired.hour, fired.minute) == (8, 10)
        fired = weekly.trigger.get_next_fire_time(None, after).astimezone(zone)
        assert (fired.weekday(), fired.hour, fired.minute) == (6, 3, 0)
        assert report.next_run_time is not None
        assert parked.next_run_time is None
        # Nothing to move the second time.
        assert main.reschedule_to_installation_zone() == 0
    finally:
        scheduler.shutdown(wait=False)
        apply_db_overrides({})


# ── the API ───────────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.usefixtures("fresh_installation")
async def test_the_region_reads_nl_and_amsterdam_until_one_is_chosen(client: AsyncClient) -> None:
    response = await client.get("/api/v1/region")
    assert response.status_code == 200
    assert response.json() == {
        "country": "NL",
        "timezone": "Europe/Amsterdam",
        "currency": "EUR",
        "bank_route": "enable_banking",
        "first_weekday": "mon",
        "price_index": True,
        "chosen": False,
        "base_currency": "EUR",
        "base_currency_fixed": False,
    }


@pytest.mark.asyncio
@pytest.mark.usefixtures("fresh_installation")
async def test_choosing_a_us_installation_stores_both_and_answers_what_they_decide(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    response = await client.put("/api/v1/region", json={"country": "us", "timezone": "America/New_York"})
    assert response.status_code == 200
    assert response.json() == {
        "country": "US",
        "timezone": "America/New_York",
        "currency": "USD",
        "bank_route": "simplefin",
        "first_weekday": "sun",
        "price_index": True,
        "chosen": True,
        # An empty ledger: the base follows the country (#1851).
        "base_currency": "USD",
        "base_currency_fixed": False,
    }
    stored = dict((await db_session.execute(select(AppSetting.key, AppSetting.value))).all())
    assert stored["INSTALLATION_COUNTRY"] == "US"
    assert stored["INSTALLATION_TIMEZONE"] == "America/New_York"
    assert str(local_tz()) == "America/New_York"
    assert (await client.get("/api/v1/region")).json()["country"] == "US"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body",
    [{"country": "XX"}, {"country": "NLD"}, {"timezone": "Mars/Olympus_Mons"}, {"timezone": "localtime"}],
)
async def test_an_unknown_country_or_zone_is_refused(client: AsyncClient, body: dict[str, str]) -> None:
    response = await client.put("/api/v1/region", json=body)
    assert response.status_code == 422
    assert (await client.get("/api/v1/region")).json()["country"] == "NL"


@pytest.mark.asyncio
async def test_a_write_with_nothing_in_it_is_refused(client: AsyncClient) -> None:
    assert (await client.put("/api/v1/region", json={})).status_code == 400


@pytest.mark.asyncio
async def test_the_options_list_every_country_and_zone(client: AsyncClient) -> None:
    body = (await client.get("/api/v1/region/options")).json()
    codes = [c["code"] for c in body["countries"]]
    assert codes == sorted(codes) and {"NL", "US", "GB", "DE", "CA", "JP"} <= set(codes)
    assert {"Europe/Amsterdam", "America/New_York", "Europe/London"} <= set(body["timezones"])
    assert next(c for c in body["countries"] if c["code"] == "CA") == {
        "code": "CA", "currency": "CAD", "bank_route": "simplefin", "base_currency": "CAD",
    }


# ── what the country decides ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("country", "route"),
    [
        ("NL", "enable_banking"), ("DE", "enable_banking"), ("NO", "enable_banking"),
        ("GB", "enable_banking"), ("US", "simplefin"), ("CA", "simplefin"),
        ("JP", "import"), ("AU", "import"), ("CH", "import"),
    ],
)
def test_the_bank_connection_follows_the_country(country: str, route: str) -> None:
    assert region.bank_route(country) == route


@pytest.mark.parametrize(
    ("country", "currency"),
    [("NL", "EUR"), ("DE", "EUR"), ("BG", "EUR"), ("US", "USD"), ("GB", "GBP"), ("CA", "CAD"), ("CH", "CHF")],
)
def test_a_new_account_starts_in_the_countrys_currency(country: str, currency: str) -> None:
    assert region.default_currency(country) == currency


def test_the_home_country_a_bank_writes_is_the_alpha3_of_the_setting(new_york: None) -> None:
    assert region.alpha3() == "USA"
    assert region.alpha3("NL") == "NLD"


def test_a_card_payment_at_home_is_no_trip_in_the_installations_country(new_york: None) -> None:
    """Eight payments "Land: USA" are at home for a US installation; eight in the Netherlands are a
    trip there."""
    from app.services.trips import detect_trips

    def payments(where: str) -> list[tuple[date, str | None, str | None]]:
        return [(date(2026, 6, 1 + i), f"DINER | BOSTON, Land: {where}", None) for i in range(8)]

    assert detect_trips(payments("USA")) == []
    (trip,) = detect_trips(payments("NLD"))
    assert trip["country3"] == "NLD"


@pytest.mark.asyncio
async def test_what_is_created_without_a_currency_starts_in_the_countrys(client: AsyncClient) -> None:
    """A US installation: a manual account, an asset and an investment made without a currency are
    in dollars; one that names its currency keeps it; the Dutch default stays the euro."""
    euro = await client.post("/api/v1/assets", json={"name": "Bike", "current_value": 300.0})
    assert euro.status_code == 201, euro.text
    assert euro.json()["currency"] == "EUR"

    apply_db_overrides({"INSTALLATION_COUNTRY": "US", "INSTALLATION_TIMEZONE": "America/New_York"})
    try:
        account = await client.post("/api/v1/accounts", json={"iban": "US-CHK-1", "name": "Checking", "balance": 10.0})
        assert account.status_code in (200, 201), account.text
        assert account.json()["currency"] == "USD"
        asset = await client.post("/api/v1/assets", json={"name": "Car", "current_value": 9000.0})
        assert asset.status_code == 201, asset.text
        assert asset.json()["currency"] == "USD"
        investment = await client.post("/api/v1/investments", json={"name": "Index fund", "current_value": 500.0})
        assert investment.status_code == 201, investment.text
        assert investment.json()["currency"] == "USD"
        named = await client.post("/api/v1/assets", json={"name": "Flat", "current_value": 1.0, "currency": "EUR"})
        assert named.json()["currency"] == "EUR"
    finally:
        apply_db_overrides({})
