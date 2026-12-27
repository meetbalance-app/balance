"""The places fixture files a money service as one, in every country that carries it, and only a
cash machine as cash (#2152).

Western Union stood under groceries in the British and Polish rows of the shipped fixture while
Belgium, Germany and the Netherlands filed it under cash, the money-transfer category they use: an
installation in Britain or Poland filed a transfer abroad as a shop.

And the fixture's cash places are not all cash machines: it files Raiffeisenbanken, Kreissparkassen,
building societies, exchange offices, money-transfer services and payday lenders there too, so on an
installation in that country a loan payment or a fee to the bank was filed as a withdrawal. The loader
keeps a cash place only when it is a cash machine, and leaves the others out altogether: none of them
holds a name another country's place would carry.
"""
from __future__ import annotations

import re
from functools import cache

import pytest

from app.services import merchant_fixture as mf
from app.services.merchant_lookup import (
    CAT_CASH,
    alias_search_strings,
    lookup_merchant,
    normalize_name,
)
from tests.test_american_categories import fresh_install
from tests.test_otto_is_the_german_shop import _place

#: The cash machines of the shipped fixture, by country, as it names them: the only cash places an
#: installation in that country loads.
CASH_MACHINES = {
    "BE": {"Bancontact Cash"},
    "CZ": {"Cash point"},
    "EE": {"LHV Sularahaautomaat"},
    "FI": {"Otto", "OttoPlus", "TalletusOtto", "Otto Automaatti", "Otto. käteisautomaatti", "Nosto Automaatti"},
    "GB": {"Tesco Cash Point", "Link Cash Machine", "Cash Machine", "Sainsburys (cashpoint)"},
    "HU": {"Takarékbank bankautomata", "Bankautomata", "Mecsekvidéke Takarékszövetkezet bankautomata"},
    "LI": {"Liechtensteinische Landesbank - Bancomat"},
    "LV": {"Citadele bankomāts"},
    "PL": {"Planet Cash", "Euronet"},
}


def test_western_union_is_filed_alike_in_every_country_that_carries_it() -> None:
    filed = {r["country_code"]: r["category_id"] for r in mf.iter_fixture_records(mf.FIXTURE_JSONL)
             if normalize_name(r["clean_name"]) == "western union"}
    assert filed == dict.fromkeys(("BE", "DE", "GB", "NL", "PL"), "cat_cash")


@cache
def _cash_loaded() -> dict[str, set[str]]:
    """The cash places an installation in each European country loads from the shipped fixture.

    Read over the records that share a name with a cash place, in the file's order: only those can
    take a cash place's name before it, and a pass over all 220,000 per country took minutes."""
    def names(record: dict) -> set[str]:
        return {ns for raw in (record["clean_name"], *(record.get("aliases") or [])) for ns in alias_search_strings(raw)}

    everything = mf.load_fixture_records(mf.FIXTURE_JSONL)
    cash = set().union(*(names(r) for r in everything if r["category_id"] == CAT_CASH))
    records = [r for r in everything if names(r) & cash]
    countries = mf.places_countries(mf.fixture_countries(everything), "NL")
    loaded = {cc: {e["clean_name"] for e in mf.fixture_entries(records, countries, cash_country=cc)
                   if e["category_id"] == CAT_CASH} for cc in sorted(countries)}
    return {cc: names for cc, names in loaded.items() if names}


def test_no_bank_or_money_transfer_service_of_the_places_is_loaded_as_cash() -> None:
    """The issue's own reading: no cash place whose name holds a bank, a Sparkasse or Western Union,
    but a bank's own cash machine ("bankautomata", "bankomāts", "Bancomat") is one."""
    banks = {(cc, name) for cc, names in _cash_loaded().items() for name in names
             if re.search(r"bank|sparkasse|western union", name.lower())
             and not re.search(r"bankautomata|bankomāts|bancomat", name.lower())}
    assert banks == set()


def test_only_the_cash_machines_are_loaded_as_cash() -> None:
    assert _cash_loaded() == CASH_MACHINES


@pytest.mark.asyncio
async def test_a_bank_filed_as_cash_is_left_out_and_holds_no_name() -> None:
    """On the bank's own country's installation it files nothing, and a garage chain another country
    files under the name of a cash place that is no machine is the garage."""
    records = [
        _place("Kreissparkasse Köln", "cat_cash", "DE"),
        _place("Euro Car Parts Limited", "cat_cash", "DE"),
        _place("Euro Car Parts", "cat_transport", "IE"),
        _place("Link Cash Machine", "cat_cash", "DE"),
    ]
    async with fresh_install() as db:
        await mf.seed_places_fixture(db, countries={"DE", "IE"}, records=records, cash_country="DE")
        assert {name: await lookup_merchant(db, None, name) for name in
                ("Kreissparkasse Köln", "EURO CAR PARTS", "LINK CASH MACHINE")} == {
            "Kreissparkasse Köln": None, "EURO CAR PARTS": "cat_transport", "LINK CASH MACHINE": "cat_cash"}
