"""`/region`: the installation's country and timezone (#1799), and its base currency (#1851).

Two settings of the DB-managed kind (`INSTALLATION_COUNTRY`, `INSTALLATION_TIMEZONE`,
`app/core/region.py`), read by every screen at its start — the browser formats dates and numbers
by the country and counts days in the zone — and written from the first start's setup and from
Settings → Region. Under the gate the system settings sit behind (`require_api_token` on the
include in `router.py`); the demo reads them and cannot change them.

A NEW ZONE TAKES EFFECT AT ONCE: every day `today_local()` counts from the next call on, and the
running scheduler's cron jobs are moved onto the new zone before the answer goes out
(`reschedule_to_installation_zone`), so no restart is needed. A country with categorisation data
of its own (#1798, `region.categorisation_region`) gets its categories before the answer goes out
and its merchant list on the scheduler seconds later (`schedule_curated_seed`). Every new country
schedules the places loader the same way (`schedule_places_adoption`, #1871): the places follow
the side of the ocean the country is on.

THE BASE CURRENCY (#1851, `services/base_currency.py`) is read here and written here: a new country
brings its own base while the ledger is empty, which is how the first start chooses it, and a base
named outright is taken or refused with the reason (422 for a currency the ECB does not quote, 409
once the ledger has data).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.demo import block_in_demo
from app.api.deps import get_db
from app.core import region
from app.core.config import fixed_by_hosting_side, get_settings
from app.schemas.region import InstallationRegion, RegionCountry, RegionOptions, RegionWrite
from app.services import base_currency, fx, price_index, shipped_rules
from app.services.activity_log import record_and_commit
from app.services.regional_categories import ensure_regional_categories
from app.services.settings_store import set_setting_overrides

router = APIRouter()


async def _view(db: AsyncSession) -> InstallationRegion:
    settings = get_settings()
    country = settings.INSTALLATION_COUNTRY
    return InstallationRegion(
        country=country,
        timezone=settings.INSTALLATION_TIMEZONE,
        currency=region.default_currency(country),
        bank_route=region.bank_route(country),
        first_weekday=region.first_weekday(country),
        price_index=price_index.has_index(country),
        chosen=region.country_chosen(),
        base_currency=await fx.get_base_currency(db),
        base_currency_fixed=await base_currency.ledger_has_data(db),
    )


@router.get(
    "",
    response_model=InstallationRegion,
    summary="The installation's country, timezone and base currency",
    description="The country (ISO 3166-1 alpha-2) and timezone (IANA), and what the country decides: "
    "the currency of a new account, the bank connection offered, the first day of the week and "
    "whether a price index ships. An installation that never chose reads NL and Europe/Amsterdam. "
    "And the base currency every combined figure is in, with whether it is fixed (the ledger has data).",
)
async def read_region(db: AsyncSession = Depends(get_db)) -> InstallationRegion:
    return await _view(db)


@router.get(
    "/options",
    response_model=RegionOptions,
    summary="Every country and timezone an installation can have",
    description="The countries (ISO 3166-1 alpha-2, with the currency of a new account, the bank "
    "connection offered and the base currency an installation starts with there), the IANA zones this "
    "installation's tz database knows, and the currencies that can be the base: what "
    "Settings → Country and time zone chooses from.",
)
async def read_region_options() -> RegionOptions:
    return RegionOptions(
        countries=[
            RegionCountry(
                code=code,
                currency=region.default_currency(code),
                bank_route=region.bank_route(code),
                base_currency=base_currency.base_for_country(code),
            )
            for code in region.countries()
        ],
        timezones=region.timezones(),
        base_currencies=sorted(base_currency.BASE_CURRENCIES),
    )


@router.put(
    "",
    response_model=InstallationRegion,
    dependencies=[Depends(block_in_demo)],
    summary="Change the installation's country, timezone or base currency",
    description="An unknown country or zone is refused with 422. A new zone moves every scheduled "
    "job onto it at once; nothing needs a restart. A new country brings its own base currency while "
    "the ledger is empty. A base currency the ECB publishes no rate for is refused with 422, and a "
    "change of the base once the ledger has data with 409, each with the reason.",
)
async def write_region(body: RegionWrite, db: AsyncSession = Depends(get_db)) -> InstallationRegion:
    # A place the hosting side fixes (#2331) is skipped, not refused: setup writes both at once.
    fixed = fixed_by_hosting_side(get_settings())
    country = None if "INSTALLATION_COUNTRY" in fixed else body.country
    timezone = None if "INSTALLATION_TIMEZONE" in fixed else body.timezone
    updates: dict[str, str] = {}
    if country is not None:
        updates["INSTALLATION_COUNTRY"] = country
    if timezone is not None:
        updates["INSTALLATION_TIMEZONE"] = timezone
    if not updates and body.base_currency is None:
        if body.country is not None or body.timezone is not None:
            # Only places the hosting side fixes: nothing to write, and nothing refused either.
            return await _view(db)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No changes provided.")
    # THE BASE FIRST, so a refusal leaves the country and the zone as they were. A base named
    # outright wins over the one a new country brings in the same write.
    try:
        if body.base_currency is not None:
            await base_currency.choose(db, body.base_currency)
            updates["BASE_CURRENCY"] = body.base_currency
        elif country is not None:
            await base_currency.follow_country(db, country)
    except base_currency.BaseCurrencyRefused as refused:
        await db.rollback()
        raise HTTPException(refused.status, str(refused)) from refused
    was = region.categorisation_region()
    await set_setting_overrides(db, {k: v for k, v in updates.items() if k != "BASE_CURRENCY"})
    if "INSTALLATION_TIMEZONE" in updates:
        from app.main import reschedule_to_installation_zone

        reschedule_to_installation_zone()
    side = region.categorisation_region()
    if "INSTALLATION_COUNTRY" in updates and (side is not None or side != was):
        # The country brings categorisation data of its own (#1798), or leaves another's (#2152): its
        # categories are there when this answers, and the merchant list follows in seconds.
        from app.main import schedule_curated_seed

        await ensure_regional_categories(db)
        schedule_curated_seed()
    if region.categorisation_region() != was:
        # The ten shipped rules are the Dutch set (#1925): they come and go with it, re-filed as a deletion is.
        from app.api.v1.endpoints.rules import _reapply_rule_change

        withdrawn = await shipped_rules.follow_the_country(db)
        await db.commit()
        await _reapply_rule_change(db, withdrawn)
    if "INSTALLATION_COUNTRY" in updates:
        # The places follow the country both ways (#1871): to the United States the European ones
        # go, back to Europe they come again; a new country's own rows take its shared names (#2152).
        from app.main import schedule_places_adoption

        schedule_places_adoption()
    await record_and_commit(
        db,
        kind="setting",
        event="setting.changed",
        detail={"keys": ", ".join(sorted(updates)), "count": len(updates)},
    )
    return await _view(db)
