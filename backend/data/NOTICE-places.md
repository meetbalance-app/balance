# Notice — the places fixture (`merchant_fixture.jsonl.gz`)

`merchant_fixture.jsonl.gz` — one JSON record per line, gzip'd — is the merchant list Balance ships
for cold-start categorisation:
chain names (three or more locations) with a Balance category, for the 31 countries the bank
connection supports (EEA + UK). It is derived from two open datasets. Every record carries its
`country_code`; the derivation (selection, category mapping, name normalisation, deduplication
within and across the sources, the alias rule) lives outside this repository, in the
`balance-data` project that exports the file. This notice travels with every copy of the file,
and its first section says which file it describes.

## The file this notice describes

| What | Recorded |
|---|---|
| File | `merchant_fixture.jsonl.gz` |
| Version | `2026-09-22` |
| sha256 | `8509863b90df555e565316a06ead845f784cfbc4cb95ed2b3b2988909f71a3c3` |
| Records | 220,922 |
| Countries | 31 |
| Records per country | AT 4,054 · BE 6,632 · BG 392 · CY 185 · CZ 3,361 · DE 35,984 · DK 1,509 · EE 193 · ES 16,275 · FI 1,461 · FR 37,370 · GB 50,955 · GR 2,546 · HR 1,892 · HU 2,778 · IE 982 · IS 64 · IT 24,526 · LI 3 · LT 315 · LU 153 · LV 1,118 · MT 40 · NL 9,447 · NO 1,195 · PL 7,957 · PT 2,781 · RO 1,322 · SE 4,595 · SI 176 · SK 661 |
| Overture Maps Places | release `2026-08-19.0` (§1) |
| Foursquare OS Places | release `dt=2026-09-15` (§2) |
| Built | exported on 22 September 2026 at 12:31 UTC, the time its gzip header carries, by `export_fixture.py` in the `balance-data` project, from the chains that project built out of the two releases above |
| Corrected | in this repository on 6 October 2026 (#2152): Western Union's British and Polish rows under cash, the category its other three countries carry, not groceries; and (#2173) three rows of Hans Anders, an optician chain, under health, the category its other rows carry, not clothing ("Hans Anders" and "Hans Anders Opticien" in the Netherlands, "Hans Anders België - Belgique" in Belgium); nothing else changed, and the gzip header keeps the export's time |

The version is the day the file was exported; the sha256 is what pins it, a correction made here included.
`backend/tests/test_data_notices.py` reads this table beside the file it names and fails when the
two part, so a new fixture cannot ship with the old notice. The loader's own fingerprint
(`fixture_version()` in `app/services/merchant_fixture.py`) is this sha256 folded with the name
normaliser's version, so it can change while the file does not; it is not recorded here.

## 1 · Overture Maps Foundation — Places, release 2026-08-19.0

- Source: <https://overturemaps.org> — `s3://overturemaps-us-west-2/release/2026-08-19.0/theme=places/type=place/`.
- Citation, as Overture asks: **Overture Maps Foundation, overturemaps.org** (accessed 21 September 2026).
- The Places theme combines contributions under their own licences
  (<https://docs.overturemaps.org/attribution/>, read 21 September 2026):
  - **Meta**, **Microsoft**, **PinMeTo**, **DAC**, Krick, RenderSEO, BrightQuery — CDLA-Permissive-2.0
    (<https://cdla.dev/permissive-2-0/>): no attribution required; existing notices are kept and
    no endorsement by the providers is implied.
  - **Foursquare** — Apache License 2.0, "Copyright 2024 Foursquare Labs, Inc. All rights reserved.
    Foursquare data was transformed to the Overture schema." See §2.
  - **AllThePlaces** — CC0-1.0 (<https://creativecommons.org/publicdomain/zero/1.0/>).
- No record in the fixture comes from OpenStreetMap: the Places theme carries none, and the ODbL
  does not apply to this file.

## 2 · Foursquare OS Places, release dt=2026-09-15

- Source: <https://huggingface.co/datasets/foursquare/fsq-os-places>.
- Licence: **Apache License 2.0** — the licence text ships beside this file as
  `LICENSE-apache-2.0.txt`; Foursquare's NOTICE ships as `NOTICE-foursquare.txt` with its text
  intact (Apache-2.0 §4; only line endings and trailing spaces were normalised by this
  repository's whitespace hooks). The data was modified: selected per country, closed and
  uncategorised places removed, categories mapped to Balance's, names normalised, duplicates
  removed.

## 3 · What Balance does with it

The fixture is loaded by `app/services/merchant_fixture.py` as merchant aliases with
`source='places'`, for all 31 countries it carries (owner's decision, 22 September 2026), never
over a curated or a user-learned alias. Settings → Shops names the two sources. Balance itself is AGPL-3.0; that
licence covers the code, not this data, which stays under the terms above.
