"""Build the shipped country table from Unicode CLDR (#1799).

An installation has a country (ISO 3166-1 alpha-2). The table says, per country, what the app
derives from it without asking the network: the ISO alpha-3 code (the spelling a bank writes in a
card payment's "Land: ESP"), the currency in use (the default of a new account) and the first day
of the week (the calendar's first column, where the browser cannot say). It SHIPS with Balance and
is never fetched at run time; this script is how it is made, by hand, when CLDR changes. It also
writes the list of codes for the browser (`frontend/src/lib/countries.ts`).

THE SOURCE. CLDR's `common/validity/region.xml` lists the regular region codes; a code counts when
CLDR's `supplementalData.xml` also gives it a numeric and an alpha-3 code: the 249 of ISO 3166-1,
and XK (Kosovo, user-assigned, the code Eurostat and the banks write), without CLDR's reserved
regions (AC, CP, DG, TA) and its non-ISO groupings (EA, IC). The currency is the region's first current tender in
`currencyData` (no `to` date, not `tender="false"`); the first day comes from `weekData`.

Data: Unicode CLDR, Unicode License v3 (THIRD-PARTY-NOTICES.md).

Usage (network, stdlib only):
    uv run python -m scripts.build_country_table
"""
from __future__ import annotations

import json
import sys
import urllib.request
import xml.etree.ElementTree as ET  # noqa: S405 — parses CLDR's own published files, fetched over https
from pathlib import Path

from app.core.timezone import today_local

OUT = Path(__file__).resolve().parent.parent / "app" / "data" / "countries.json"
#: The same codes for the browser: the first start chooses a country before it may ask the API.
FRONTEND_OUT = Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "countries.ts"
BASE = "https://raw.githubusercontent.com/unicode-org/cldr/main/common"
SUPPLEMENTAL = f"{BASE}/supplemental/supplementalData.xml"
VALIDITY = f"{BASE}/validity/region.xml"


def _fetch(url: str) -> ET.Element:
    with urllib.request.urlopen(url, timeout=60) as response:  # noqa: S310 — a fixed https URL
        return ET.fromstring(response.read())  # noqa: S314 — CLDR's own file, not user input


def _regular_regions(validity: ET.Element) -> set[str]:
    codes: set[str] = set()
    for node in validity.iter("id"):
        if node.get("type") != "region" or node.get("idStatus") != "regular":
            continue
        for token in (node.text or "").split():
            if "~" in token:  # "AA~D" is AA, AB, AC, AD
                start, end = token.split("~")
                codes.update(start[:-1] + chr(c) for c in range(ord(start[-1]), ord(end) + 1))
            else:
                codes.add(token)
    return {code for code in codes if len(code) == 2 and code.isalpha()}


def build(supplemental: ET.Element, validity: ET.Element) -> dict[str, dict[str, str]]:
    alpha3 = {
        node.get("type"): node.get("alpha3")
        for node in supplemental.iter("territoryCodes")
        if node.get("alpha3") and node.get("numeric")
    }
    currency: dict[str, str] = {}
    for region in supplemental.iter("region"):
        current = [
            node.get("iso4217")
            for node in region.findall("currency")
            if node.get("to") is None and node.get("tender") != "false"
        ]
        if current and region.get("iso3166"):
            currency[region.get("iso3166") or ""] = current[0] or ""
    first_day: dict[str, str] = {}
    for node in supplemental.iter("firstDay"):
        if node.get("alt") is None:
            for code in (node.get("territories") or "").split():
                first_day[code] = node.get("day") or ""
    default_day = first_day.get("001", "mon")
    table: dict[str, dict[str, str]] = {}
    for code in sorted(_regular_regions(validity)):
        if code not in alpha3:
            continue
        row = {"alpha3": alpha3[code] or "", "first_day": first_day.get(code, default_day)}
        if code in currency:
            row["currency"] = currency[code]
        table[code] = row
    return table


def main() -> int:
    table = build(_fetch(SUPPLEMENTAL), _fetch(VALIDITY))
    data = {
        "source": "Unicode CLDR: common/validity/region.xml (regular regions with a numeric and an alpha-3 code), "
                  "common/supplemental/supplementalData.xml (codeMappings, currencyData, weekData)",
        "urls": [VALIDITY, SUPPLEMENTAL],
        "licence": "Unicode License v3",
        "retrieved": today_local().isoformat(),
        "countries": table,
    }
    OUT.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    FRONTEND_OUT.write_text(frontend_module(table), encoding="utf-8")
    print(f"wrote {OUT} and {FRONTEND_OUT} — {len(table)} countries")
    return 0


def frontend_module(table: dict[str, dict[str, str]]) -> str:
    """`frontend/src/lib/countries.ts`: the codes, in the shape prettier writes them."""
    lines = [
        "/**",
        " * Every country an installation can have (ISO 3166-1 alpha-2), for the first start, which",
        " * chooses one before it may ask the API. GENERATED by",
        " * `backend/scripts/build_country_table.py` beside `backend/app/data/countries.json` — do",
        " * not edit; `backend/tests/test_country_table.py` keeps the two the same.",
        " */",
        "export const COUNTRY_CODES = [",
        *(f'  "{code}",' for code in table),
        "] as const;",
        "",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(main())
