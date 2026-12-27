"""#1799 — the shipped country table, and the browser's copy of its codes.

`app/data/countries.json` (Unicode CLDR, `scripts.build_country_table`) says per country its alpha-3
code, its currency and its first day of the week; `frontend/src/lib/countries.ts` carries the same
codes for the first start, which chooses a country before it may ask the API. Both are written by
one script; this keeps them the same when one is edited by hand.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from app.core import region

REPO = Path(__file__).resolve().parents[2]
TABLE = json.loads((REPO / "backend" / "app" / "data" / "countries.json").read_text(encoding="utf-8"))
FRONTEND = (REPO / "frontend" / "src" / "lib" / "countries.ts").read_text(encoding="utf-8")


def test_the_browser_lists_exactly_the_countries_the_backend_accepts() -> None:
    codes = re.findall(r'^  "([A-Z]{2})",$', FRONTEND, re.MULTILINE)
    assert codes == sorted(TABLE["countries"])
    assert codes == region.countries()


def test_the_table_says_where_it_comes_from() -> None:
    assert TABLE["licence"] == "Unicode License v3"
    assert all(url.startswith("https://raw.githubusercontent.com/unicode-org/cldr/") for url in TABLE["urls"])
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", TABLE["retrieved"])


def test_the_facts_the_app_reads_for_known_countries() -> None:
    countries = TABLE["countries"]
    assert countries["NL"] == {"alpha3": "NLD", "currency": "EUR", "first_day": "mon"}
    assert countries["US"] == {"alpha3": "USA", "currency": "USD", "first_day": "sun"}
    assert countries["GB"] == {"alpha3": "GBR", "currency": "GBP", "first_day": "mon"}
    assert countries["CA"]["currency"] == "CAD" and countries["CA"]["first_day"] == "sun"
    # The 249 ISO 3166-1 countries and Kosovo.
    assert len(countries) == 250 and "XK" in countries
    # Every Enable Banking and SimpleFIN country is one the table knows.
    assert set(countries) >= region.ENABLE_BANKING_COUNTRIES | region.SIMPLEFIN_COUNTRIES
