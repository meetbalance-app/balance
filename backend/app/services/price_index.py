"""Prices of another time: the shipped price index, per country (#1665).

The designer's answer to #1662, section 6. Insights can show an amount "in prices of" a year: the
table of where the money goes (its colour always, its figures when the reader asks), and the thin
lines of earlier years in "Through the years". Nothing else is ever corrected, net worth never.

THE RULE. An amount of year Y in the prices of period P is `amount × index(P) / index(Y)`, where
the index of a year is the average of its months — for the running year, of its months so far, and
for a ledger's half first year, of its months from the first booking's (her answer of 28 September,
§1a) — and the index of a month is that month's. So the table's "prices of now" is
`amount × index(latest month) / average index of the amount's year`.

A LAGGING INDEX IS NOT EXTRAPOLATED. A month after the last one the index holds takes the last
known value, never a projection, and the page names that month (`last_month`, #1984).

THE INDEX IS THE INSTALLATION'S COUNTRY'S (#1799), and every one of them ships, built by
`scripts.build_price_index`: the Netherlands keeps CBS StatLine (`price_index_nl.json`), so a Dutch
installation reads exactly what it read before the country was a setting; the United States reads
the BLS CPI-U (`price_index_us.json`); every other country Eurostat publishes a current HICP for
reads that (`price_index_hicp.json`). A country without one gets None from every function here,
and the caller shows the amount as it was: no conversion, no colour, never a guess — and Insights
says there is no index for the country. No screen names the source (the designer's rule).

A MONTH THE PUBLISHER LEFT OUT is not filled in either: BLS published no October 2025. Such a month
has no index of its own, and its year's average is taken over the months that have one.
"""
from __future__ import annotations

import json
from datetime import date
from functools import cache
from pathlib import Path
from typing import Any

from app.core import region
from app.core.money import Money, decimal_from_json
from app.core.timezone import today_local

_DATA = Path(__file__).resolve().parent.parent / "data"
#: The two countries with an index of their own; every other one looks in the HICP file.
_OWN = {"NL": "price_index_nl.json", "US": "price_index_us.json", "GB": "price_index_gb.json",
        "CA": "price_index_ca.json"}
_HICP = "price_index_hicp.json"


def _read(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((_DATA / name).read_text(encoding="utf-8"))
    return data


@cache
def _months(country: str) -> dict[tuple[int, int], float] | None:
    if country in _OWN:
        raw = _read(_OWN[country])["months"]
    else:
        entry = _read(_HICP)["countries"].get(country)
        if entry is None:
            return None
        raw = entry["months"]
    return {(int(key[:4]), int(key[5:7])): float(index) for key, index in raw.items()}


def home_country() -> str:
    """The installation's country (ISO alpha-2), whose index is read unless one is named."""
    return region.installation_country()


def has_index(country: str | None = None) -> bool:
    """Whether an index ships for the country (the installation's when none is named)."""
    return bool(_months(country or home_country()))


def last_month(country: str | None = None) -> tuple[int, int] | None:
    """The last month the index holds, whose value every later month takes; None without one."""
    months = _months(country or home_country())
    return max(months) if months else None


def month_index(year: int, month: int, *, country: str | None = None) -> float | None:
    """The index of one month; a month after the last one held takes the last one's value. None
    for a country with no index, or a month before the index begins."""
    months = _months(country or home_country())
    if not months:
        return None
    if (year, month) in months:
        return months[(year, month)]
    last = max(months)
    if (year, month) > last:
        return months[last]
    return None


def year_index(
    year: int, *, from_month: int = 1, country: str | None = None, today: date | None = None
) -> float | None:
    """The average index of a year's months — for the running year, its months up to today's; from
    `from_month` on for a year the ledger entered part-way. None when the first of those months is
    before the index begins; a month the publisher left out inside the series is left out of the
    average (BLS, October 2025)."""
    today = today or today_local()
    if year > today.year:
        return None
    months = _months(country or home_country())
    if not months or (year, from_month) < min(months):
        return None
    through = today.month if year == today.year else 12
    values = [
        v for m in range(from_month, through + 1) if (v := month_index(year, m, country=country)) is not None
    ]
    if not values:
        return None
    return sum(values) / len(values)


def factor(
    year: int,
    *,
    to_year: int,
    to_month: int | None = None,
    from_month: int = 1,
    country: str | None = None,
    today: date | None = None,
) -> float | None:
    """What an amount spent in `year` (from its month `from_month` on) is multiplied by to be in the
    prices of `to_year` (its average) or of the month `to_year`/`to_month`: a ratio of two indices.
    None when either side has no index."""
    source = year_index(year, from_month=from_month, country=country, today=today)
    target = (
        month_index(to_year, to_month, country=country)
        if to_month is not None
        else year_index(to_year, country=country, today=today)
    )
    if source is None or target is None or source <= 0:
        return None
    return target / source


def in_prices_of(amount: Money, ratio: float | None) -> Money | None:
    """`amount` in other prices: times `ratio` (what `factor` gave), read as the shortest decimal of
    the float it is (ADR-0045, decision 7), rounded once. None without one: the caller shows
    `amount` as it was."""
    return None if ratio is None else (amount * decimal_from_json(ratio)).round()
