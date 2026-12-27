"""A person's name is not a shop, a cash machine or a trade (#2024, the owner's rules 9 and 14 of
22 September 2026).

The dictionary read "Gea de Vries" as a cash withdrawal (the bank's ATM code at the start of the
name), "M. van der Valk" as the hotel chain and "J. Flink" as the grocery service, and the lexicon
read "Kapper, R." as a hairdresser: each was filed without a question. A name written as a
person's — initials and a surname in either order, or one first name before a shop's name — is now
read only as a whole, so a chain whose whole name is a person's (Leen Bakker, Jan Linders) is still
found; the cash marker counts only in the form the bank books it ("GEA, Betaalpas"). And letters
without a decomposition (ø, ß, ł, æ) read as their ASCII spelling on both sides of the match, so
"SOSTRENE GRENE" finds the shop a list writes "Søstrene Grene".
"""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import CAT_UNCATEGORIZED
from app.models.merchant import Merchant, MerchantAlias
from app.models.transaction import Transaction
from app.services import business_lexicon, merchant_seed
from app.services.categorization import apply_categorization
from app.services.categorization_governance import latest_decisions
from app.services.merchant_lookup import alias_search_strings, lookup_merchant, normalize_name
from tests.test_american_categories import fresh_install

pytestmark = pytest.mark.asyncio


def _tx(id_: str, name: str | None, amount: float, description: str | None = None) -> Transaction:
    return Transaction(
        id=id_, account_id=None, booking_date=date(2026, 5, 1), amount=amount, currency="EUR",
        counterparty_name=name, description=description,
    )


async def _categorised(rows: list[Transaction]) -> dict[str, tuple[str | None, str | None]]:
    """``{id: (category, the stage that decided)}`` after the engine ran over the rows on a fresh
    installation with the shipped merchant list."""
    async with fresh_install() as install:
        await merchant_seed.seed_curated_merchants(install)
        await install.commit()
        install.add_all(rows)
        await install.flush()
        await apply_categorization(install, rows)
        await install.commit()
        decided = await latest_decisions(install, [tx.id for tx in rows])
        return {tx.id: (tx.category_id, decided[tx.id].stage_name) for tx in rows}


async def test_the_issues_names_wait_as_a_question() -> None:
    """The issue's acceptance, through the engine: no stage knows the party, so the row waits in
    Uncategorized for the reader, money in or out."""
    rows = [
        _tx("gea-in", "Gea de Vries", 50.0),
        _tx("gea-out", "Gea de Vries", -50.0),
        _tx("gea-caps", "GEA DE VRIES", 25.0),
        _tx("valk", "M. van der Valk", -800.0),
        _tx("flink", "J. Flink", -20.0),
        _tx("kapper", "Kapper, R.", -30.0),
        # An imported statement repeats the name as the description when it has no other text.
        _tx("kapper-twice", "Kapper, R.", -30.0, "Kapper, R."),
        _tx("kapper-forward", "R. Kapper", -30.0),
    ]
    assert await _categorised(rows) == {tx.id: (CAT_UNCATEGORIZED, "fallback") for tx in rows}


async def test_what_else_the_line_says_still_files_a_persons_row() -> None:
    """The owner's rule 9 holds the name, not the line: rent paid to M. van der Valk is rent."""
    assert await _categorised([_tx("rent", "M. van der Valk", -800.0, "Huur oktober")]) == {
        "rent": ("cat_housing", "description"),
    }


async def test_the_bank_booking_its_atm_code_is_still_a_cash_withdrawal() -> None:
    rows = [
        _tx("name", "GEA, Betaalpas", -50.0),
        _tx("bare", "GEA", -50.0),
        _tx("pipes", None, -50.0, "GEA, Betaalpas | SCHIPHOL PLAZA,PAS123 | NR:AB12CD 29.04.22/09.15"),
        _tx("mt940", None, -50.0, "GEA   NR:S1J012   01.02.20/12.34 GELDMAAT AMSTERDAM,PAS123"),
        _tx("beside-a-shop", "Bakkerij Jansen", -50.0, "GEA, Betaalpas | SCHIPHOL"),
        _tx("geldmaat", "Geldmaat Amsterdam Centraal", -50.0),
    ]
    assert await _categorised(rows) == {tx.id: ("cat_cash", "dictionary") for tx in rows}


#: Names written as a person's: none of them is the shop whose name is the surname.
_PERSONS = (
    "Gea de Vries", "GEA DE VRIES", "M. van der Valk", "M VAN DER VALK", "J. Flink", "J FLINK", "J.Flink",
    "Flink, J.", "FLINK, J", "Flink J.", "Mw. J. Flink", "Jan Zeeman", "JAN ZEEMAN", "Petra Blokker",
    "Marco van der Valk",
    # A hyphen joins the parts of one first name or one surname.
    "Anne-Marie Zeeman", "ANNE-MARIE ZEEMAN", "Jan-Willem Flink", "Petra Blokker-Jansen", "Jan Flink-de Vries",
    "Anne-Marie van der Valk",
)
#: Names a shop writes, among them chains whose whole name is a person's: each is still found.
_SHOPS = (
    ("Leen Bakker", "cat_home"),
    ("Bart Smit", "cat_shopping"),
    ("Hans Anders", "cat_health"),
    ("Jan Linders", "cat_groceries"),
    ("Dirk van den Broek", "cat_groceries"),
    ("Flink", "cat_groceries"),
    ("FLINK DELIVERY", "cat_groceries"),
    ("Zeeman 1234 Amsterdam", "cat_shopping"),
    ("ZEEMAN AMSTERDAM", "cat_shopping"),
    ("Blokker", "cat_home"),
    ("Deen Supermarkten", "cat_groceries"),
    ("Van der Valk Hotel Utrecht", "cat_travel"),
    # A brand that starts with a letter on its own is no initial: the list's name holds the letter.
    ("Q PARK", "cat_transport"),
    ("T MOBILE", "cat_telecom"),
)


async def test_a_name_written_as_a_persons_is_not_read_for_the_shop_in_its_surname() -> None:
    async with fresh_install() as install:
        await merchant_seed.seed_curated_merchants(install)
        await install.commit()
        persons = {name: await lookup_merchant(install, None, name) for name in _PERSONS}
        shops = {name: await lookup_merchant(install, None, name) for name, _cat in _SHOPS}
    assert persons == dict.fromkeys(_PERSONS)
    assert shops == dict(_SHOPS)


@pytest.mark.parametrize(("name", "description", "amount", "category"), [
    # Initials make the trade word a surname: the lexicon does not read it, in the name or where
    # the description repeats the name.
    ("Kapper, R.", None, -30.0, None),
    ("R. Kapper", "R. Kapper", -30.0, None),
    ("Mw. J. Kapper", None, -30.0, None),
    # The same word before a name is the business, and other words in the line still speak. A trade
    # behind a first name is how a small business names itself: only initials make it a surname.
    ("Kapper Jansen", None, -30.0, "cat_personal_care"),
    ("Linda Pedicure", None, -40.0, "cat_personal_care"),
    ("Kapsalon R. Kapper", None, -30.0, "cat_personal_care"),
    ("R. Kapper", "Knipbeurt kapsalon", -30.0, "cat_personal_care"),
    # The cash marker is the bank's booking, never a first name.
    ("Gea de Vries", None, -50.0, None),
    ("Gea de Vries", "Gea de Vries", -50.0, None),
    ("GEA, Betaalpas", None, -50.0, "cat_cash"),
    (None, "GEA, Betaalpas | SCHIPHOL", -50.0, "cat_cash"),
])
async def test_the_lexicon_reads_no_trade_and_no_cash_marker_in_a_persons_name(
    name: str | None, description: str | None, amount: float, category: str | None,
) -> None:
    hit = business_lexicon.lookup(name, description, amount)
    assert (hit.category_id if hit else None) == category


async def test_letters_without_a_decomposition_read_as_their_ascii_spelling() -> None:
    assert normalize_name("Søstrene Grene") == normalize_name("SØSTRENE GRENE") == "sostrene grene"
    assert normalize_name("Großmarkt Straße") == normalize_name("GROẞMARKT STRASSE") == "grossmarkt strasse"
    assert normalize_name("Łódź Kawiarnia") == "lodz kawiarnia"
    assert normalize_name("Ærø Bageri") == normalize_name("ærø bageri") == "aero bageri"
    # Both sides of the match: a shipped name is seeded under the form a statement line reads as.
    assert alias_search_strings("Søstrene Grene") == ["sostrene grene"]


async def test_an_ascii_line_finds_the_shop_a_list_writes_with_those_letters(db_session: AsyncSession) -> None:
    for name, category in (("Søstrene Grene", "cat_home"), ("Großhandel Weiß", "cat_groceries")):
        merchant = Merchant(clean_name=name, category_id=category, source="places")
        db_session.add(merchant)
        await db_session.flush()
        for form in alias_search_strings(name):
            db_session.add(MerchantAlias(
                merchant_id=merchant.id, category_id=category, search_string=form, alias_type="name",
                source="places",
            ))
    await db_session.flush()
    assert await lookup_merchant(db_session, None, "SOSTRENE GRENE 123 AMSTERDAM") == "cat_home"
    assert await lookup_merchant(db_session, None, "GROSSHANDEL WEISS") == "cat_groceries"


async def test_the_shipped_list_files_both_spellings_of_one_shop_alike() -> None:
    async with fresh_install() as install:
        await merchant_seed.seed_curated_merchants(install)
        await install.commit()
        ascii_line = await lookup_merchant(install, None, "SOSTRENE GRENE")
        own_spelling = await lookup_merchant(install, None, "Søstrene Grene")
    assert ascii_line is not None
    assert own_spelling == ascii_line
