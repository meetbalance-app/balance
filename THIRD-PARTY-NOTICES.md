# Third-party notices

Balance is licensed under the GNU Affero General Public License v3 — see `LICENSE`. This file
carries the notices that third-party components require us to pass on when we distribute the work,
and the attributions that data sources ask for.

It is checked by `scripts/check_dependency_licenses.py`, which fails the build when a dependency's
licence cannot be redistributed under AGPL-3.0 and when a component listed as requiring a notice is
missing from this file. That gate exists because nothing checked this before: `react-leaflet` and
`@react-leaflet/core` (Hippocratic Licence 2.1, which restricts what the software may be used for)
and `gsap` (GreenSock's proprietary "standard no charge" licence, shipping no licence text at all)
had both entered the tree unnoticed. Both were removed on 2026-08-16.

What this file does **not** try to be is a full bill of materials. Every dependency and its version
is in the SBOM attached to each release; what is written out here is only what carries an
obligation.

---

## Data

### The places fixture — Overture Maps Places and Foursquare OS Places

This is the data Balance actually **ships**: `backend/data/merchant_fixture.jsonl.gz`, the merchant
list that lets a fresh install categorise before it has learned anything. Its full terms travel
with the file itself in `backend/data/NOTICE-places.md`; the short form:

- **Overture Maps Foundation — Places, release 2026-08-19.0.** Cited as Overture asks:
  *Overture Maps Foundation, overturemaps.org*. The Places theme combines contributions under
  several licences — Meta, Microsoft, PinMeTo, DAC, Krick, RenderSEO and BrightQuery under
  CDLA-Permissive-2.0; AllThePlaces under CC0-1.0; Foursquare under Apache-2.0.
  **No record in it comes from OpenStreetMap**, so the ODbL below does not reach this file.
- **Foursquare OS Places, release dt=2026-09-15 — Apache License 2.0.** The licence text ships as
  `backend/data/LICENSE-apache-2.0.txt` and Foursquare's own NOTICE as
  `backend/data/NOTICE-foursquare.txt`, with its text intact per §4(d). The data was modified:
  selected per country, closed and uncategorised places removed, categories mapped to Balance's,
  names normalised, duplicates removed.

Balance itself is AGPL-3.0; that licence covers the code, not this data, which stays under the
terms above.

### The Dutch price index — CBS StatLine

`backend/app/data/price_index_nl.json`, the consumer price index for all spending that Insights
reads to show an amount in the prices of another year (#1665). Built by
`backend/scripts/build_price_index.py` from two StatLine tables, 86141NED (CPI 2025=100) and
83131NED (CPI 2015=100), the second chained onto the first at their mean ratio.

> Source: CBS StatLine, <https://opendata.cbs.nl/>, licensed CC BY 4.0
> (<https://creativecommons.org/licenses/by/4.0/>). The two series were chained into one; the
> figures are otherwise as published.

### The European price indexes — Eurostat HICP

`backend/app/data/price_index_hicp.json`, the harmonised index of consumer prices, all items, of
every country Eurostat publishes a current series for (#1799), which Insights reads for an
installation in one of them. Built by `backend/scripts/build_price_index.py` from the dataset
`prc_hicp_minr` (ECOICOP ver. 2, `TOTAL`, unit `I25`: 2025=100).

> Source: Eurostat, <https://ec.europa.eu/eurostat/web/hicp>, dataset `prc_hicp_minr`, licensed
> CC BY 4.0 (<https://creativecommons.org/licenses/by/4.0/>). Eurostat's country codes EL and UK
> are written GR and GB; the figures are otherwise as published.

### The United States price index — BLS CPI-U

`backend/app/data/price_index_us.json`, the consumer price index for all urban consumers, U.S.
city average, all items, not seasonally adjusted (series CUUR0000SA0, 1982-84=100), which Insights
reads for an installation in the United States (#1799). Built by
`backend/scripts/build_price_index.py` from the BLS public API.

> Source: U.S. Bureau of Labor Statistics, <https://www.bls.gov/cpi/>. A work of the United States
> government, in the public domain. BLS did not publish October 2025; that month is absent.

### The United Kingdom price index — ONS CPI

`backend/app/data/price_index_gb.json`, the consumer prices index, all items (series D7BT, dataset
MM23, 2015=100), which Insights reads for an installation in the United Kingdom (#1833). Built by
`backend/scripts/build_price_index.py` from the ONS website.

> Source: Office for National Statistics, <https://www.ons.gov.uk/economy/inflationandpriceindices>,
> licensed under the Open Government Licence v3.0
> (<https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/>).

### The Canada price index — Statistics Canada CPI

`backend/app/data/price_index_ca.json`, the consumer price index, Canada, all-items, not
seasonally adjusted (table 18-10-0004-01, vector v41690973, 2002=100), which Insights reads for an
installation in Canada (#1833). Built by `backend/scripts/build_price_index.py` from the
Statistics Canada web data service.

> Source: Statistics Canada, Table 18-10-0004-01 Consumer Price Index, monthly, not seasonally
> adjusted, <https://www150.statcan.gc.ca/t1/tbl1/en/tv.action?pid=1810000401>, reproduced and
> distributed on an "as is" basis with the permission of Statistics Canada, under the Statistics
> Canada Open Licence (<https://www.statcan.gc.ca/en/reference/licence>).

### The country table — Unicode CLDR

`backend/app/data/countries.json` and `frontend/src/lib/countries.ts`, per country its ISO codes,
its currency and its first day of the week (#1799), built by
`backend/scripts/build_country_table.py` from CLDR's `supplementalData.xml` and
`validity/region.xml`.

> Source: Unicode CLDR, <https://cldr.unicode.org/>. Copyright © 1991-2026 Unicode, Inc.,
> licensed under the Unicode License v3 (<https://www.unicode.org/license.txt>).

### The common-password list — SecLists

`backend/app/data/common_passwords.txt.gz`, the common and leaked passwords a new password may not
be (#2027): the passwords of 12 characters or more among the one million most common of SecLists'
`xato-net-10-million-passwords-1000000.txt`, lower-cased and without duplicates. Its source commit,
its sha256 and the licence text travel with it in `backend/app/data/NOTICE-common-passwords.md`.

> Source: SecLists, <https://github.com/danielmiessler/SecLists>. Copyright (c) 2018 Daniel
> Miessler, licensed under the MIT License. Filtered and lower-cased; the passwords are otherwise as
> published.

### OpenStreetMap — Open Database License (ODbL) 1.0

Balance ships no OpenStreetMap data since 21 September 2026 — the merchant extract it used to
ship as `backend/data/merchant_fixture.json.gz` (pulled through the Overpass API) was replaced by
the places fixture, now `backend/data/merchant_fixture.jsonl.gz`, which is derived from Overture Maps Foundation Places
and Foursquare OS Places; their own terms are in `backend/data/NOTICE-places.md` and
`backend/data/NOTICE-foursquare.txt`.

What remains is the map: Balance draws map tiles served by CARTO from OpenStreetMap data. The
coordinates behind the pin come from Balance's own table; the Nominatim lookup that used to fill it
left on 22 September 2026 (#1312), and nothing outside is asked any more. Rows an install cached
from that lookup before then stay in its own database, as the `city_coordinates` rows whose source
is `nominatim`, and they are OpenStreetMap data too.

> © OpenStreetMap contributors. The data is available under the Open Database License:
> <https://opendatacommons.org/licenses/odbl/1-0/>. Any rights in individual contents of the
> database are licensed under the Database Contents License:
> <https://opendatacommons.org/licenses/dbcl/1-0/>.

Nothing derived from this database is shipped in this repository any more — the notice covers the
tiles and those cached rows, not a file. The map credit is shown in the application beside the
map itself (`frontend/src/components/dashboard/transaction-map-popover.tsx`).

### CARTO basemaps

Map tiles are served by CARTO under their basemap terms — <https://carto.com/attributions>. The
credit is shown beside the map.

---

## Fonts

All bundled typefaces are under the SIL Open Font License 1.1. The licence text travels with the
fonts:

| Family | Where | Licence text |
|---|---|---|
| Instrument Sans | `frontend/public/fonts/`, served by the app (`frontend/src/app/fonts.css`) | `frontend/public/fonts/OFL-instrument-sans.txt` |
| Newsreader | `frontend/public/fonts/`, served by the app (`frontend/src/app/fonts.css`); also `landing/public/fonts/` | `frontend/public/fonts/OFL-newsreader.txt`, `landing/public/fonts/OFL-newsreader.txt` |
| Lora | `frontend/public/fonts/`, served by the app (`frontend/src/app/fonts.css`); also `landing/public/fonts/` | `frontend/public/fonts/OFL-lora.txt`, `landing/public/fonts/OFL.txt` |
| JetBrains Mono | `frontend/public/fonts/`, served by the app (`frontend/src/app/fonts.css`) | `frontend/public/fonts/OFL-jetbrains-mono.txt` |
| Hanken Grotesk | `landing/public/fonts/` | `landing/public/fonts/OFL.txt` |
| Instrument Serif | `landing/public/fonts/` | `landing/public/fonts/OFL.txt` |

The app's four families are vendored under `frontend/public/fonts/` (the files named after the
family and its Google Fonts version, such as `newsreader-v26-latin.woff2`) and served from our own
origin through `frontend/src/app/fonts.css` (#1961); nothing fetches them at build or at run time.
Their licence text sits beside them, so it is reachable from the deployment. Three more files there
(`instrument-sans-latin-wght-normal`, `newsreader-latin-opsz-wght-normal`, `lora-latin-600-normal`)
are the sources of the PDF subsets below, and a file under `public/` is served as it is. The landing vendors its own files
under `landing/public/fonts/`, with their licence text beside them.

PDF-embedded subsets of Instrument Sans, Newsreader and Lora are inlined in
`frontend/src/lib/report-font.ts`; OFL 1.1 permits embedding in documents.

`scripts/check_font_stacks.py` fails the build when a family `fonts.css` serves or a vendored `.woff2` has
no row in this table, or when its row does not name where the face is served or points to no
licence file there that carries the family's copyright line.

---

## Apache License 2.0 — required notices (§4(d))

These dependencies ship a `NOTICE` file, and Apache-2.0 §4(d) requires that its contents travel
with any redistribution of the work.

### Playwright

`playwright`, `playwright-core` — a **runtime** dependency: report PDF rendering
dynamic-imports it (`frontend/src/lib/report-pdf-finish.ts`), and `scripts/install_pdf_renderer_deps.sh`
installs its browser on the machine.

> Playwright
> Copyright (c) Microsoft Corporation
>
> This software contains code derived from the Puppeteer project
> (<https://github.com/puppeteer/puppeteer>), available under the Apache 2.0 license
> (<https://github.com/puppeteer/puppeteer/blob/master/LICENSE>).

### Requests

> Requests
> Copyright 2019 Kenneth Reitz

### Prometheus client

> Prometheus instrumentation library for Python applications
> Copyright 2015 The Prometheus Authors
>
> This product bundles decorator 4.0.10 which is available under a "2-clause BSD" license. For
> details, see `prometheus_client/decorator.py`.

### yarl and propcache

> Copyright 2016-2021, Andrew Svetlov and aio-libs team
>
> Licensed under the Apache License, Version 2.0. You may obtain a copy of the License at
> <http://www.apache.org/licenses/LICENSE-2.0>.

---

## LGPL-3.0-or-later

**libvips**, via `@img/sharp-libvips-*` (image processing behind Next.js image optimisation). The
binaries are installed on the machine by `npm ci` and are not redistributed by this repository.
Should Balance ever be distributed as a bundle that contains them, LGPL-3.0 requires that the
licence text is included and that a recipient can replace or relink the libvips build. libvips is
© the libvips contributors; the licence is at <https://www.gnu.org/licenses/lgpl-3.0.html>.

---

## CC BY 4.0

**caniuse-lite** (browser support data, reached as a build-time dependency of Next.js) is licensed
under Creative Commons Attribution 4.0, which requires attribution.

> caniuse-lite — © Alexis Deveria and contributors, <https://caniuse.com/>, licensed CC BY 4.0
> (<https://creativecommons.org/licenses/by/4.0/>).

---

## System packages

`backend/system-requirements.txt` names two programs Balance calls as separate processes rather
than links against:

- **poppler-utils** (`pdftoppm`) — GPL-2.0-or-later. Invoked as a subprocess through `pdf2image`,
  so it is a separate work; no AGPL conflict arises. A container image that bundled it would have
  to satisfy the GPL for that copy.
- **tesseract-ocr** — Apache-2.0.
