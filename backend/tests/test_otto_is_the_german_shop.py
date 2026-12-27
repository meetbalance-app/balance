"""Otto is the German mail-order shop on a German installation, and a cash machine of another
country answers for nothing at home (#2131).

A payment to "OTTO GMBH & CO KG" on a German installation was filed under Cash, without a question.
The places fixture carries "Otto", Finland's cash-machine network, and a European installation loads
the places of every European country (the owner's rule of 22 September 2026, #1871), so the one
places name that is the bare word answered for every line holding it. The curated list knew the shop
only as "otto nederland".

Now the places' cash machines are loaded for the installation's own country alone (and since #2152
a bank or an exchange office the places file under cash not at all), and an installation loaded
before drops the other countries' at its next start; and the curated list names Otto for Germany,
matched only as the whole counterparty name, since Otto is a first name too. The Otto records below
are the shipped fixture's own rows for these names.
"""
from __future__ import annotations

import json
import pathlib
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import apply_db_overrides
from app.core.constants import CAT_UNCATEGORIZED
from app.models.transaction import Transaction
from app.services import merchant_fixture as mf
from app.services import merchant_seed
from app.services.categorization import apply_categorization
from app.services.categorization_governance import latest_decisions
from app.services.merchant_lookup import lookup_merchant
from tests.test_american_categories import fresh_install
from tests.test_merchant_fixture import _lines

pytestmark = pytest.mark.asyncio


def _place(name: str, category: str, country: str) -> dict:
    return {"clean_name": name, "category_id": category, "source": "places", "aliases": [],
            "country_code": country, "website": None, "wikidata_id": None}


#: Grouped by country in the shipped fixture's order: the German shop's own places row, Finland's
#: cash-machine network as the fixture carries it, and Euronet, a cash-machine network in two countries
#: (Travelex until #2152, an exchange office, which the loader no longer files as cash).
PLACES = [
    _place("Otto-Shop", "cat_shopping", "DE"),
    _place("Otto", "cat_cash", "FI"),
    _place("Otto Automaatti", "cat_cash", "FI"),
    _place("Euronet", "cat_cash", "GB"),
    _place("Otto-Bikes Amsterdam", "cat_transport", "NL"),
    _place("Euronet", "cat_cash", "NL"),
]


@contextmanager
def installed_in(country: str) -> Iterator[None]:
    apply_db_overrides({"INSTALLATION_COUNTRY": country})
    try:
        yield
    finally:
        apply_db_overrides({})


def _tx(id_: str, name: str, amount: float = -49.99) -> Transaction:
    return Transaction(
        id=id_, account_id=None, booking_date=date(2026, 9, 14), amount=amount, currency="EUR",
        counterparty_name=name, description=None,
    )


async def filed(country: str, rows: list[Transaction], tmp_path: pathlib.Path) -> dict[str, tuple[str | None, str | None]]:
    """``{id: (category, the stage that decided)}`` after a start of an installation in ``country``
    (the curated seed, then the places loader) and the engine over the rows."""
    with installed_in(country):
        async with fresh_install() as install:
            await merchant_seed.seed_curated_merchants(install)
            await install.commit()
            await mf.adopt_places_seed(install, fixture=_lines(tmp_path, PLACES), state=tmp_path / "marker.json")
            install.add_all(rows)
            await install.flush()
            await apply_categorization(install, rows)
            await install.commit()
            decided = await latest_decisions(install, [tx.id for tx in rows])
            return {tx.id: (tx.category_id, decided[tx.id].stage_name) for tx in rows}


async def test_a_payment_to_otto_on_a_german_installation_is_shopping(tmp_path: pathlib.Path) -> None:
    rows = [
        _tx("bare", "OTTO"),
        _tx("legal", "OTTO GMBH & CO KG"),
        _tx("written", "Otto GmbH & Co. KG"),
        _tx("brackets", "OTTO (GmbH & Co KG)"),
    ]
    assert await filed("DE", rows, tmp_path) == {tx.id: ("cat_shopping", "dictionary") for tx in rows}


async def test_a_german_named_otto_is_a_person_not_the_shop(tmp_path: pathlib.Path) -> None:
    """The shop is the whole name: "Otto Schmidt" is a person, whom Balance asks about."""
    rows = [_tx("out", "Otto Schmidt"), _tx("in", "Otto Schmidt", 25.0)]
    assert await filed("DE", rows, tmp_path) == {tx.id: (CAT_UNCATEGORIZED, "fallback") for tx in rows}


def _old_marker(marker: pathlib.Path, fixture: pathlib.Path) -> None:
    """The marker a complete load wrote before #2131: it names no country for the cash machines."""
    marker.write_text(json.dumps({"fixture_version": mf.fixture_version(fixture), "region": None,
                                  "countries": ["DE", "FI", "GB", "NL"], "all_countries": True}), encoding="utf-8")


async def test_an_installation_loaded_before_drops_the_foreign_cash_machines_at_its_next_start(
    tmp_path: pathlib.Path,
) -> None:
    """Every installation already holds Finland's Otto: the next start takes it out, and gives the
    installation its own Euronet, which Britain's row held under the same name."""
    fixture = _lines(tmp_path, PLACES)
    marker = tmp_path / "marker.json"
    async with fresh_install() as install:
        await mf.seed_places_fixture(install, countries={"DE", "FI", "GB", "NL"}, records=PLACES)
        _old_marker(marker, fixture)
        assert await lookup_merchant(install, None, "Otto") == "cat_cash"

        result = await mf.adopt_places_seed(install, fixture=fixture, state=marker)
        assert result["places_retired"] > 0
        assert await lookup_merchant(install, None, "Otto") is None
        assert await lookup_merchant(install, None, "EURONET") == "cat_cash"
        assert await lookup_merchant(install, None, "Otto-Bikes Amsterdam") == "cat_transport"
        assert (await mf.adopt_places_seed(install, fixture=fixture, state=marker))["skipped"] == 1


async def _follow(install: AsyncSession, country: str, fixture: pathlib.Path, marker: pathlib.Path) -> dict[str, str | None]:
    with installed_in(country):
        await mf.adopt_places_seed(install, fixture=fixture, state=marker)
        return {name: await lookup_merchant(install, None, name) for name in ("OTTO", "EURONET")}


async def test_the_cash_machines_follow_the_installations_country(tmp_path: pathlib.Path) -> None:
    """A Finnish installation files its own network as cash; a change of country retires it and
    loads the new country's, and back again."""
    fixture = _lines(tmp_path, PLACES)
    marker = tmp_path / "marker.json"
    async with fresh_install() as install:
        assert await _follow(install, "NL", fixture, marker) == {"OTTO": None, "EURONET": "cat_cash"}
        assert await _follow(install, "FI", fixture, marker) == {"OTTO": "cat_cash", "EURONET": None}
        assert await _follow(install, "NL", fixture, marker) == {"OTTO": None, "EURONET": "cat_cash"}
