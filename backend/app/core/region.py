"""The installation's country and timezone (#1799).

An installation has a COUNTRY (ISO 3166-1 alpha-2) and a TIMEZONE (IANA), two settings of the
DB-managed kind (`INSTALLATION_COUNTRY`, `INSTALLATION_TIMEZONE`; `services/settings_store.py`),
chosen at the first start and changed in Settings → Region. An installation without a row for either
reads the defaults below, the Netherlands and Europe/Amsterdam.

THE TIMEZONE is read by `core/timezone.py` (`local_tz`, and through it every `today_local()`) and
by the scheduler (`core/schedule_offset.cron_at`). THE COUNTRY decides, through this module:
the price index Insights corrects with (`services/price_index.py`), the home country a card
payment abroad is measured against (`alpha3`), the currency a new account starts in
(`default_currency`), which bank connection is offered (`bank_route`), the order a CSV's dates
such as 09/10/2026 are read in where the file does not say, and a receipt's always (`date_order`),
which regional categorisation data is loaded beside the Dutch lists (`categorisation_region`) and,
in the browser, the notation (dates, numbers, the first day of the week).

What stays Dutch or Amsterdam on purpose, and why, is one list: docs/rules/backend-architecture.md,
"What stays fixed on purpose (#1799)". `scripts/check_fixed_zone.py` keeps new zone literals out.

The table of countries ships (`app/data/countries.json`, from Unicode CLDR, built by
`scripts.build_country_table`); nothing here reaches the network.
"""
from __future__ import annotations

import json
import zoneinfo
from functools import cache
from pathlib import Path
from typing import Literal, cast

from app.core.config import Settings, get_settings

# The setting's defaults, spelled once, in `core/config.py`.
DEFAULT_COUNTRY: str = Settings.model_fields["INSTALLATION_COUNTRY"].default
DEFAULT_TIMEZONE: str = Settings.model_fields["INSTALLATION_TIMEZONE"].default

_TABLE = Path(__file__).resolve().parent.parent / "data" / "countries.json"

BankRoute = Literal["enable_banking", "simplefin", "import"]
#: The regional variant of the shipped categorisation data an installation loads beside the Dutch
#: lists every installation loads (#1798): "us", the American one.
CategorisationRegion = Literal["us"]
Weekday = Literal["mon", "sun", "sat", "fri"]
#: Which number of a date such as 09/10/2026 is the day: the first ("dmy", 9 October) or the
#: second ("mdy", 10 September).
DateOrder = Literal["dmy", "mdy"]

#: Where Enable Banking reaches (PSD2 AIS): the EEA and the United Kingdom — the country list the
#: connect dialog offers (`frontend/src/components/connect-bank-dialog.tsx`).
ENABLE_BANKING_COUNTRIES: frozenset[str] = frozenset({
    "AT", "BE", "BG", "CY", "CZ", "DE", "DK", "EE", "ES", "FI", "FR", "GR", "HR", "HU", "IE", "IT",
    "LT", "LU", "LV", "MT", "NL", "PL", "PT", "RO", "SE", "SI", "SK",  # the European Union
    "IS", "LI", "NO",  # the rest of the EEA
    "GB",
})
#: SimpleFIN Bridge (#1795): the United States and Canada.
SIMPLEFIN_COUNTRIES: frozenset[str] = frozenset({"US", "CA"})
#: Where the American categorisation data is loaded (#1798): the United States, and Canada, whose
#: ledgers share the credit cards, most national chains and the person-to-person payments.
AMERICAN_CATEGORISATION_COUNTRIES: frozenset[str] = frozenset({"US", "CA"})
#: Where a short date is written month first (#1831): CLDR's short date in the country's own
#: language, as the browser writes it (ICU 78, read 30 September 2026) — `M/d/yy` in the United
#: States and the places that write as it does. Every other country writes the day first, but for:
MONTH_FIRST_COUNTRIES: frozenset[str] = frozenset({
    "US", "AS", "GU", "MP", "PR", "UM", "VI", "ER", "MH", "PA", "PH",
})
#: where it is written year first (`y-MM-dd`, `y/MM/dd`): such a country says nothing of which of
#: two numbers is the day, so a CSV that does not say either is asked about in the import preview.
YEAR_FIRST_COUNTRIES: frozenset[str] = frozenset({
    "AF", "BT", "CA", "CN", "GL", "HU", "IR", "JP", "KP", "KR", "LK", "LS", "LT", "MG", "MN", "NA",
    "NP", "RW", "SE", "TW", "ZA", "ZW",
})


@cache
def _countries() -> dict[str, dict[str, str]]:
    table: dict[str, dict[str, str]] = json.loads(_TABLE.read_text(encoding="utf-8"))["countries"]
    return table


@cache
def _zones() -> frozenset[str]:
    # `available_timezones` also lists the tz database's own helper files; none is a place.
    return frozenset(zoneinfo.available_timezones() - {"Factory", "localtime", "posixrules"})


def countries() -> list[str]:
    """Every country an installation can have, alpha-2, sorted."""
    return sorted(_countries())


def timezones() -> list[str]:
    """Every IANA zone this box's tz database knows, sorted."""
    return sorted(_zones())


def is_country(code: str) -> bool:
    return code in _countries()


def is_timezone(name: str) -> bool:
    return name in _zones()


def installation_country() -> str:
    """The installation's country, alpha-2 (`NL` until one is chosen). Where the settings cannot be
    built at all (a script on a machine without a `.env`), the default, as `local_tz` does."""
    try:
        return get_settings().INSTALLATION_COUNTRY
    except ValueError:  # pydantic's ValidationError: settings that cannot be built
        return DEFAULT_COUNTRY


def country_chosen() -> bool:
    """Whether the country was ever stated — at the first start, in Settings or in `.env` — rather
    than read from the default. The browser writes the notation of the country only once it was:
    until then an installation from before the setting writes exactly what it wrote (the notation
    of the reader's language), which is what "an existing installation does not change" asks."""
    try:
        return "INSTALLATION_COUNTRY" in get_settings().model_fields_set
    except ValueError:  # pydantic's ValidationError: settings that cannot be built
        return False


def alpha3(country: str | None = None) -> str:
    """The country's ISO alpha-3 code — the spelling a bank writes after "Land:" on a card payment."""
    code = country or installation_country()
    return _countries().get(code, {}).get("alpha3", code)


def default_currency(country: str | None = None) -> str:
    """The currency a NEW account, asset or investment starts in when none is given: the country's
    own (CLDR's current tender). Never the base currency, never an existing row. EUR for the one
    place CLDR gives none (Antarctica)."""
    code = country or installation_country()
    return _countries().get(code, {}).get("currency", "EUR")


def bank_route(country: str | None = None) -> BankRoute:
    """Which bank connection is offered: Enable Banking in the EEA and the UK, SimpleFIN Bridge in
    the US and Canada, statement import everywhere else. THE one answer — the API serves it
    (`/region`) and every screen that offers a connection reads that."""
    code = country or installation_country()
    if code in ENABLE_BANKING_COUNTRIES:
        return "enable_banking"
    if code in SIMPLEFIN_COUNTRIES:
        return "simplefin"
    return "import"


def categorisation_region(country: str | None = None) -> CategorisationRegion | None:
    """Which regional variant of the shipped categorisation data the installation loads (#1798):
    "us" in the United States and Canada — the American categories, merchants and words beside the
    Dutch lists — and None everywhere else, where the Dutch lists alone are loaded, as before."""
    code = country or installation_country()
    return "us" if code in AMERICAN_CATEGORISATION_COUNTRIES else None


def enable_banking_country(country: str | None = None) -> str:
    """The country Enable Banking's bank list opens on: the installation's when Enable Banking
    covers it, else the Netherlands, the list's default before the country was a setting."""
    code = country or installation_country()
    return code if code in ENABLE_BANKING_COUNTRIES else DEFAULT_COUNTRY


def date_order(country: str | None = None) -> DateOrder | None:
    """Which number of a date such as 09/10/2026 the country writes first (#1831): the order a CSV
    import reads such dates in when the file itself does not say, and a receipt always (#1904). None
    for a country that writes the year first, which says nothing of it."""
    code = country or installation_country()
    if code in MONTH_FIRST_COUNTRIES:
        return "mdy"
    if code in YEAR_FIRST_COUNTRIES:
        return None
    return "dmy"


def first_weekday(country: str | None = None) -> Weekday:
    """The first day of the week in the country, CLDR's (`weekData`, the four days it uses)."""
    code = country or installation_country()
    return cast(Weekday, _countries().get(code, {}).get("first_day", "mon"))
