"""Build the shipped price indexes: CBS for the Netherlands, Eurostat HICP, BLS CPI (#1665, #1799).

Insights shows spending "in prices of" a year: an amount times the index of the latest month over
the average index of the amount's own year (the designer's answer to #1662, section 6). The index
SHIPS with Balance and is never fetched at run time; this script is how it is made, by hand, when
the owner wants a newer one. The installation's country chooses which one is read
(`app/services/price_index.py`). Three sources, three files:

  nl     `app/data/price_index_nl.json`    CBS StatLine, the Netherlands
  hicp   `app/data/price_index_hicp.json`  Eurostat HICP, every other country Eurostat publishes it for
  us     `app/data/price_index_us.json`    BLS CPI-U, the United States
  gb     `app/data/price_index_gb.json`    ONS CPI, the United Kingdom (#1833)
  ca     `app/data/price_index_ca.json`    Statistics Canada CPI, Canada (#1833)

THE DUTCH SERIES. CBS publishes the consumer price index for all spending in two tables that overlap:
86141NED (CPI 2025=100) from December 2009, and 83131NED (CPI 2015=100, discontinued after December
2025) from January 1996. Only ratios of the index are ever used, so the base year falls away; the
older months are the old series times the mean ratio of new to old over every month both publish.
Measured on 27 September 2026: that ratio is 0.74355 with a spread of 0.00016 over 193 months — a
rebase, not a revision, so chaining changes no month's ratio to another by more than rounding.

THE HICP. Eurostat's `prc_hicp_minr` (ECOICOP ver. 2, all items `TOTAL`, unit `I25`: 2025=100)
carries one unbroken series per country from January 1996 (later for a few), so nothing is chained.
A country ships when its series reaches within three months of the newest month in the dataset:
that leaves out the United Kingdom, whose series stops in November 2020, and the United States'
HICP-comparable series, which stops in December 2024 (the BLS index below is the US one). Eurostat
writes Greece `EL` and the United Kingdom `UK`; the file is keyed by ISO alpha-2 (`GR`). The
aggregates (EU, euro area, EEA) are no country and stay out.

THE CPI-U. BLS series `CUUR0000SA0`: CPI for All Urban Consumers, U.S. city average, all items,
not seasonally adjusted, 1982-84=100, from the public API (v1, no key, ten years a request). BLS did
not publish October 2025 ("data unavailable due to the 2025 lapse in appropriations"): that month
is left out of the file and named under `gaps`, never filled in.

THE UNITED KINGDOM AND CANADA (#1833). Eurostat's UK series stops in November 2020 and Canada has
none, so each country's own statistics office: ONS series D7BT (CPI index 00, all items, 2015=100,
dataset MM23), monthly from January 1988; and Statistics Canada table 18-10-0004-01, Canada, all-items
(vector v41690973, 2002=100, not seasonally adjusted), from January 1996. Both from public endpoints
without a key; Statistics Canada's web data service refuses a request without a browser-like
user agent, so the request names one.

Data: CBS StatLine and Eurostat, CC BY 4.0; BLS, a U.S. government work in the public domain; ONS,
Open Government Licence v3.0; Statistics Canada, Statistics Canada Open Licence
(THIRD-PARTY-NOTICES.md).

Usage (network, stdlib only):
    uv run python -m scripts.build_price_index            # all five
    uv run python -m scripts.build_price_index hicp us    # only these
"""
from __future__ import annotations

import json
import statistics
import sys
import urllib.parse
import urllib.request
from pathlib import Path

from app.core.timezone import today_local

DATA = Path(__file__).resolve().parent.parent / "app" / "data"
OUT = DATA / "price_index_nl.json"
NEW, OLD = "86141NED", "83131NED"
ALL_SPENDING = "T001112  "  # CBS's key for "000000 Alle bestedingen", trailing spaces included


def _monthly(table: str) -> dict[str, float]:
    query = urllib.parse.quote(f"Bestedingscategorieen eq '{ALL_SPENDING}'")
    url = (f"https://opendata.cbs.nl/ODataApi/odata/{table}/TypedDataSet"
           f"?$filter={query}&$select=Perioden,CPI_1")
    with urllib.request.urlopen(url, timeout=60) as response:  # noqa: S310 — a fixed https URL
        rows = json.loads(response.read())["value"]
    return {
        f"{r['Perioden'][:4]}-{r['Perioden'][6:]}": float(r["CPI_1"])
        for r in rows if "MM" in r["Perioden"] and r["CPI_1"] is not None
    }


def chain(new: dict[str, float], old: dict[str, float]) -> tuple[dict[str, float], float, int]:
    """(months, factor, overlap): the new series whole, the old one before it at the mean ratio."""
    overlap = sorted(set(new) & set(old))
    factor = statistics.mean(new[m] / old[m] for m in overlap)
    months = {m: round(old[m] * factor, 3) for m in sorted(old) if m < min(new)}
    months.update({m: new[m] for m in sorted(new)})
    return months, factor, len(overlap)


def build() -> tuple[dict[str, object], dict[str, float]]:
    new, old = _monthly(NEW), _monthly(OLD)
    months, factor, overlap = chain(new, old)
    return {
        "country": "NL",
        "measure": "consumer price index, all spending; only ratios are read",
        "source": (f"CBS StatLine {NEW} (CPI 2025=100) from {min(new)}; {OLD} (CPI 2015=100) before "
                   f"it, times {factor:.6f}, the mean ratio over the {overlap} months both "
                   "publish"),
        "licence": "CC BY 4.0",
        "built": today_local().isoformat(),
        "last_month": max(months),
        "months": months,
    }, months


HICP_OUT = DATA / "price_index_hicp.json"
HICP_DATASET = "prc_hicp_minr"
HICP_URL = (f"https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/{HICP_DATASET}"
            "?format=JSON&lang=EN&coicop18=TOTAL&unit=I25")
#: Eurostat's own spelling of two countries, and the regions that are no country.
EUROSTAT_TO_ISO = {"EL": "GR", "UK": "GB"}
EUROSTAT_AGGREGATES = frozenset({"EU", "EU27_2020", "EA", "EA21", "EA20", "EA19", "EEA"})
#: A series that stops more than this many months before the dataset's newest month does not ship.
HICP_MAX_LAG_MONTHS = 3

US_OUT = DATA / "price_index_us.json"
BLS_SERIES = "CUUR0000SA0"
BLS_URL = "https://api.bls.gov/publicAPI/v1/timeseries/data/"
BLS_FIRST_YEAR = 1996


def _month_number(key: str) -> int:
    return int(key[:4]) * 12 + int(key[5:7]) - 1


def hicp_by_country(payload: dict[str, object]) -> dict[str, dict[str, float]]:
    """The dataset's JSON-stat answer, one `{month: index}` per ISO country that ships."""
    dims = payload["dimension"]
    assert isinstance(dims, dict)
    geo: dict[str, int] = dims["geo"]["category"]["index"]
    time: dict[str, int] = dims["time"]["category"]["index"]
    months_of = {index: key for key, index in time.items()}
    values = payload["value"]
    assert isinstance(values, dict)
    by_geo: dict[str, dict[str, float]] = {}
    for flat, value in values.items():
        g, t = divmod(int(flat), len(time))  # geo and time are the only dimensions of size > 1
        by_geo.setdefault(next(k for k, v in geo.items() if v == g), {})[months_of[t]] = float(value)
    newest = max(_month_number(m) for series in by_geo.values() for m in series)
    return dict(sorted(
        (EUROSTAT_TO_ISO.get(code, code), dict(sorted(series.items())))
        for code, series in by_geo.items()
        if code not in EUROSTAT_AGGREGATES
        and code != "US"
        and newest - _month_number(max(series)) <= HICP_MAX_LAG_MONTHS
    ))


def build_hicp() -> dict[str, object]:
    with urllib.request.urlopen(HICP_URL, timeout=120) as response:  # noqa: S310 — a fixed https URL
        payload = json.loads(response.read())
    dims = payload["id"]
    sizes = dict(zip(dims, payload["size"], strict=True))
    assert [d for d in dims if sizes[d] > 1] == ["geo", "time"], sizes
    countries = hicp_by_country(payload)
    return {
        "measure": "harmonised index of consumer prices, all items; only ratios are read",
        "source": f"Eurostat, dataset {HICP_DATASET} (HICP, ECOICOP ver. 2), all items (coicop18 "
                  "TOTAL), monthly index 2025=100 (unit I25)",
        "series_id": f"{HICP_DATASET}: freq=M, unit=I25, coicop18=TOTAL, geo=<country>",
        "url": HICP_URL,
        "licence": "CC BY 4.0",
        "retrieved": today_local().isoformat(),
        "countries": {
            code: {"last_month": max(series), "months": series} for code, series in countries.items()
        },
    }


def _bls_rows(first: int, last: int) -> list[dict[str, object]]:
    body = json.dumps({"seriesid": [BLS_SERIES], "startyear": str(first), "endyear": str(last)}).encode()
    request = urllib.request.Request(BLS_URL, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310 — a fixed https URL
        answer = json.loads(response.read())
    if answer.get("status") != "REQUEST_SUCCEEDED":
        raise RuntimeError(f"BLS answered {answer.get('status')}: {answer.get('message')}")
    rows: list[dict[str, object]] = answer["Results"]["series"][0]["data"]
    return rows


def bls_months(rows: list[dict[str, object]]) -> tuple[dict[str, float], dict[str, str]]:
    """(months, gaps): the monthly values, and the months BLS names without one, with its reason."""
    months: dict[str, float] = {}
    gaps: dict[str, str] = {}
    for row in rows:
        period = str(row["period"])
        if not period.startswith("M") or period == "M13":  # M13 is the annual average
            continue
        key = f"{row['year']}-{period[1:]}"
        value = str(row["value"])
        try:
            months[key] = float(value)
        except ValueError:
            notes = [str(n.get("text")) for n in row.get("footnotes") or [] if isinstance(n, dict) and n.get("text")]
            gaps[key] = "; ".join(notes) or f"no value ({value})"
    return dict(sorted(months.items())), dict(sorted(gaps.items()))


def build_us() -> dict[str, object]:
    last_year = today_local().year
    rows: list[dict[str, object]] = []
    for first in range(BLS_FIRST_YEAR, last_year + 1, 10):  # v1 answers ten years a request
        rows.extend(_bls_rows(first, min(first + 9, last_year)))
    months, gaps = bls_months(rows)
    return {
        "country": "US",
        "measure": "consumer price index for all urban consumers (CPI-U), U.S. city average, all "
                   "items, not seasonally adjusted, 1982-84=100; only ratios are read",
        "source": "U.S. Bureau of Labor Statistics",
        "series_id": BLS_SERIES,
        "url": f"{BLS_URL}{BLS_SERIES}",
        "licence": "public domain (a U.S. government work)",
        "retrieved": today_local().isoformat(),
        "last_month": max(months),
        "gaps": gaps,
        "months": months,
    }


GB_OUT = DATA / "price_index_gb.json"
ONS_SERIES = "D7BT"
ONS_URL = "https://www.ons.gov.uk/economy/inflationandpriceindices/timeseries/d7bt/mm23/data"
_ONS_MONTHS = {name: n for n, name in enumerate(
    ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], start=1)}

CA_OUT = DATA / "price_index_ca.json"
STATCAN_VECTOR = 41690973
STATCAN_URL = ("https://www150.statcan.gc.ca/t1/wds/rest/getDataFromVectorByReferencePeriodRange"
               "?vectorIds=%2241690973%22&startRefPeriod=1996-01-01&endReferencePeriod=2100-12-01")
_BROWSER = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) Balance build_price_index"}


def ons_months(payload: dict[str, object]) -> dict[str, float]:
    """ONS's `months` list (`{"date": "2026 AUG", "value": "143.6"}`) as `{"2026-08": 143.6}`."""
    rows = payload["months"]
    assert isinstance(rows, list)
    out: dict[str, float] = {}
    for row in rows:
        year, name = str(row["date"]).split()
        out[f"{year}-{_ONS_MONTHS[name]:02d}"] = float(row["value"])
    return dict(sorted(out.items()))


def build_gb() -> dict[str, object]:
    request = urllib.request.Request(ONS_URL, headers=_BROWSER)
    with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310 — a fixed https URL
        months = ons_months(json.loads(response.read()))
    return {
        "country": "GB",
        "measure": "consumer prices index (CPI), index 00: all items, 2015=100; only ratios are read",
        "source": "Office for National Statistics",
        "series_id": f"{ONS_SERIES} (dataset MM23)",
        "url": ONS_URL,
        "licence": "Open Government Licence v3.0",
        "retrieved": today_local().isoformat(),
        "last_month": max(months),
        "gaps": {},
        "months": months,
    }


def statcan_months(payload: list[dict[str, object]]) -> dict[str, float]:
    """The web data service's points (`{"refPer": "2026-08-01", "value": 165.4}`) as months."""
    answer = payload[0]
    if answer.get("status") != "SUCCESS":
        raise RuntimeError(f"Statistics Canada answered {answer.get('status')}")
    obj = answer["object"]
    assert isinstance(obj, dict)
    return dict(sorted(
        (str(point["refPer"])[:7], float(point["value"]))
        for point in obj["vectorDataPoint"]
        if point.get("value") is not None
    ))


def build_ca() -> dict[str, object]:
    request = urllib.request.Request(STATCAN_URL, headers=_BROWSER)
    with urllib.request.urlopen(request, timeout=120) as response:  # noqa: S310 — a fixed https URL
        months = statcan_months(json.loads(response.read()))
    return {
        "country": "CA",
        "measure": "consumer price index, Canada, all-items, not seasonally adjusted, 2002=100; "
                   "only ratios are read",
        "source": "Statistics Canada, table 18-10-0004-01",
        "series_id": f"v{STATCAN_VECTOR}",
        "url": STATCAN_URL,
        "licence": "Statistics Canada Open Licence",
        "retrieved": today_local().isoformat(),
        "last_month": max(months),
        "gaps": {},
        "months": months,
    }


def main(argv: list[str] | None = None) -> int:
    sources = ["nl", "hicp", "us", "gb", "ca"]
    wanted = (argv if argv is not None else sys.argv[1:]) or sources
    unknown = set(wanted) - set(sources)
    if unknown:
        print(f"unknown source(s): {', '.join(sorted(unknown))} — choose from {', '.join(sources)}")
        return 2
    if "nl" in wanted:
        data, months = build()
        OUT.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"wrote {OUT} — {len(months)} months, {min(months)} to {max(months)}")
    if "hicp" in wanted:
        hicp = build_hicp()
        HICP_OUT.write_text(json.dumps(hicp, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"wrote {HICP_OUT} — countries {', '.join(dict(hicp['countries']))}")
    if "us" in wanted:
        us = build_us()
        US_OUT.write_text(json.dumps(us, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"wrote {US_OUT} — to {us['last_month']}, gaps {', '.join(dict(us['gaps'])) or 'none'}")
    for code, build_one, out in (("gb", build_gb, GB_OUT), ("ca", build_ca, CA_OUT)):
        if code in wanted:
            data_one = build_one()
            out.write_text(json.dumps(data_one, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
            print(f"wrote {out} — {data_one['last_month']} the newest month")
    return 0


if __name__ == "__main__":
    sys.exit(main())
