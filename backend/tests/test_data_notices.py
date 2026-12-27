"""The notices that travel with Balance's data say what is true about it (#1374).

THE PLACES FIXTURE CARRIES ITS PROVENANCE PER FILE (owner's decision, 25 September 2026). Every
record says `source='places'`, which cannot tell a reader where a row came from, so
`backend/data/NOTICE-places.md` records the file it describes: its sha256, its record counts, the
two source releases it was built from and a version. That record is worth something only while it
describes the file that ships, and nothing else notices when a new export lands beside the old
notice, so these tests read both and fail when they part. Provenance per row belongs to the
quarterly build (#1290).

NOTICE AND THIRD-PARTY-NOTICES.md SAY THE SAME ABOUT OPENSTREETMAP. They disagreed once: NOTICE
named the map tiles as the one place OpenStreetMap data reached the application, while the other
file also named the rows an install cached from Nominatim.
"""
from __future__ import annotations

import hashlib
import re
from collections import Counter
from pathlib import Path

from app.services import merchant_fixture as mf

REPO = Path(__file__).resolve().parents[2]
NOTICE_PLACES = mf.FIXTURE_JSONL.parent / "NOTICE-places.md"
TABLE_HEADING = "## The file this notice describes"
#: The rows the owner's decision asks for: the file, its fingerprint and counts, where it came from.
FIELDS = ("File", "Version", "sha256", "Records", "Countries", "Records per country",
          "Overture Maps Places", "Foursquare OS Places")
#: What both files say about OpenStreetMap, each fact as the words that carry it.
OSM_FACTS = {
    "the credit": "openstreetmap contributors",
    "the licence, ODbL 1.0": "opendatacommons.org/licenses/odbl/1-0/",
    "the map tiles CARTO serves": "carto",
    "the rows an install cached from Nominatim": "nominatim",
    "the table those rows sit in": "city_coordinates",
    "the old OSM extract, a different file from the places fixture": "merchant_fixture.json.gz",
}


def _notice() -> tuple[dict[str, str], str]:
    """The notice's provenance table as ``{label: value}``, backticks and thousands separators
    dropped, and the rest of the notice beside it."""
    head, found, tail = NOTICE_PLACES.read_text(encoding="utf-8").partition(TABLE_HEADING)
    assert found, f"{NOTICE_PLACES.name} has no '{TABLE_HEADING}' section"
    section, _, rest = tail.partition("\n## ")
    rows = re.findall(r"^\| ([^|]+?) \| ([^|]+?) \|$", section, re.MULTILINE)
    return {label: value.replace("`", "").replace(",", "") for label, value in rows}, head + rest


def test_the_notice_records_the_sha256_of_the_file_that_ships() -> None:
    recorded, _ = _notice()
    assert set(FIELDS) <= set(recorded), f"the table lacks {sorted(set(FIELDS) - set(recorded))}"
    assert recorded["File"] == mf.FIXTURE_JSONL.name
    actual = hashlib.sha256(mf.FIXTURE_JSONL.read_bytes()).hexdigest()
    assert recorded["sha256"] == actual, (
        f"{mf.FIXTURE_JSONL.name} is not the file {NOTICE_PLACES.name} describes (its sha256 is {actual}): "
        "record the new file's sha256, counts, source releases and version in the notice")


def test_the_notice_records_the_counts_of_the_file_that_ships() -> None:
    recorded, _ = _notice()
    per_country = Counter(str(r.get("country_code") or "").upper()
                          for r in mf.iter_fixture_records(mf.FIXTURE_JSONL))
    listed = {cc: int(n) for cc, n in re.findall(r"\b([A-Z]{2}) (\d+)\b", recorded["Records per country"])}
    assert int(recorded["Records"]) == sum(per_country.values())
    assert int(recorded["Countries"]) == len(per_country)
    assert listed == dict(per_country)


def test_the_recorded_releases_are_the_ones_the_licence_sections_cite() -> None:
    recorded, rest = _notice()
    third_party = (REPO / "THIRD-PARTY-NOTICES.md").read_text(encoding="utf-8")
    for source in ("Overture Maps Places", "Foursquare OS Places"):
        release = recorded[source].split()[1]   # "release 2026-08-19.0 (§1)"
        assert f"release {release}" in rest, f"{NOTICE_PLACES.name}'s licence section cites another {source} release"
        assert f"release {release}" in third_party, f"THIRD-PARTY-NOTICES.md cites another {source} release"


def test_notice_and_third_party_notices_say_the_same_about_openstreetmap() -> None:
    texts = {name: " ".join((REPO / name).read_text(encoding="utf-8").split()).lower()
             for name in ("NOTICE", "THIRD-PARTY-NOTICES.md")}
    missing = [f"{name} does not name {fact}" for fact, words in OSM_FACTS.items()
               for name, text in texts.items() if words not in text]
    assert not missing, missing
