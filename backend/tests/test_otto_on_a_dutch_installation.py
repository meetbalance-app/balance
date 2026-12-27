"""A Dutch installation keeps reading Otto as it should (#2131, item 2): "Otto Nederland" is the
shop the curated list names, and a payee that is a first name — "Otto" alone, or "Otto de Vries",
the person the guard of #2024 reads — is a person Balance asks about. Finland's cash-machine network
answered for both before; the German shop is Germany's alone.

And the Dutch installation's own cash names stay cash: leaving another country's cash record out
must not hand its name to the next country's shop, as Western Union showed.
"""
from __future__ import annotations

import json
import pathlib

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import CAT_UNCATEGORIZED
from app.services import merchant_fixture as mf
from app.services.merchant_lookup import lookup_merchant
from tests.test_american_categories import fresh_install
from tests.test_merchant_fixture import _lines
from tests.test_otto_is_the_german_shop import _place, _tx, filed, installed_in

pytestmark = pytest.mark.asyncio


async def test_otto_nederland_is_the_shop_and_a_first_name_is_a_person(tmp_path: pathlib.Path) -> None:
    rows = [
        _tx("shop", "Otto Nederland"),
        _tx("first-name", "Otto"),
        _tx("first-name-in", "Otto", 40.0),
        _tx("person", "Otto de Vries"),
    ]
    assert await filed("NL", rows, tmp_path) == {
        "shop": ("cat_shopping", "dictionary"),
        "first-name": (CAT_UNCATEGORIZED, "fallback"),
        "first-name-in": (CAT_UNCATEGORIZED, "fallback"),
        "person": (CAT_UNCATEGORIZED, "fallback"),
    }


#: The shape Western Union had in the shipped fixture until #2152, in its order, on a cash-machine
#: network (since #2152 the loader files no money-transfer office as cash): cash in Belgium, Germany
#: and the Netherlands, a shop in Britain and Poland; and one Belgian shop, so a load stopped after
#: Germany has a places row to show for it.
CASH_NETWORK = [
    _place("Delhaize", "cat_groceries", "BE"),
    _place("Euronet", "cat_cash", "BE"),
    _place("Euronet", "cat_cash", "DE"),
    _place("Euronet", "cat_groceries", "GB"),
    _place("Euronet", "cat_cash", "NL"),
    _place("Euronet", "cat_groceries", "PL"),
]


async def _euronet(install: AsyncSession, country: str, fixture: pathlib.Path, marker: pathlib.Path) -> str | None:
    with installed_in(country):
        await mf.adopt_places_seed(install, fixture=fixture, state=marker)
        return await lookup_merchant(install, None, "EURONET")


async def test_a_cash_machine_is_the_dutch_one_however_the_places_were_loaded(tmp_path: pathlib.Path) -> None:
    """The name a skipped foreign cash record carries is the own country's to take, never the next
    country's shop: a fresh load, an installation loaded before, and a first load stopped halfway all
    file Euronet as cash in the Netherlands, nothing in Finland, which carries none, and as
    Britain's own row in Britain."""
    fixture = _lines(tmp_path, CASH_NETWORK)
    expected = {"NL": "cat_cash", "FI": None, "GB": "cat_groceries"}
    fresh, upgraded, resumed = {}, {}, {}
    for country in expected:
        async with fresh_install() as install:
            fresh[country] = await _euronet(install, country, fixture, tmp_path / f"fresh-{country}.json")
        async with fresh_install() as install:
            await mf.seed_places_fixture(install, countries={"BE", "DE", "GB", "NL", "PL"}, records=CASH_NETWORK)
            marker = tmp_path / f"old-{country}.json"
            marker.write_text(json.dumps({"fixture_version": mf.fixture_version(fixture), "region": None,
                                          "countries": ["BE", "DE", "GB", "NL", "PL"], "all_countries": True}),
                              encoding="utf-8")
            upgraded[country] = await _euronet(install, country, fixture, marker)
        async with fresh_install() as install:
            await mf.seed_places_fixture(install, countries={"BE", "DE"}, records=CASH_NETWORK, cash_country=country)
            marker = tmp_path / f"halfway-{country}.json"
            marker.write_text(json.dumps({"fixture_version": mf.fixture_version(fixture), "region": None,
                                          "cash_country": country, "countries": ["BE", "DE"]}), encoding="utf-8")
            resumed[country] = await _euronet(install, country, fixture, marker)
    assert {"fresh": fresh, "upgraded": upgraded, "resumed": resumed} == {
        "fresh": expected, "upgraded": expected, "resumed": expected}


async def test_a_european_cash_name_holds_nothing_on_the_american_side() -> None:
    """The hold is the own side's: an American installation never loaded Belgium's records, so
    Canada's shop of that name stays its to take, as before."""
    records = [_place("Euronet", "cat_cash", "BE"), _place("Euronet", "cat_groceries", "CA")]
    entries = mf.fixture_entries(records, {"CA", "US"}, cash_country="US")
    assert [(e["category_id"], e["country_code"]) for e in entries] == [("cat_groceries", "CA")]
