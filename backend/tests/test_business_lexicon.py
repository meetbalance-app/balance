"""The description stage's lexicon (#1302): type-of-business words on word
boundaries, the longest word wins, bakkerij/slagerij/slijterij are Boodschappen, and a spending
word fires on money out only."""
from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.data.shipped_categories import SHIPPED_IDS
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.business_lexicon import (
    _INCOME_CATEGORIES,
    _REFUND_WORDS,
    _REGIONAL_PATHS,
    LexiconHit,
    _normalise,
    load_lexicon,
    lookup,
)
from app.services.categorization import apply_categorization
from app.services.merchant_seed import _GENERIC


@pytest.mark.parametrize(("name", "description", "amount", "expected"), [
    ("Bakkerij De Vries", "BEA", -5.0, "cat_groceries"),
    ("Banketbakkerij Y", None, -4.0, "cat_groceries"),
    ("Slagerij Jansen", None, -14.0, "cat_groceries"),
    ("Slijterij De Kroon", None, -20.0, "cat_groceries"),
    ("Kapsalon Jansen", None, -30.0, "cat_personal_care"),
    ("Onbekend", "parkeren centrum", -3.5, "cat_transport"),
    ("Cafe Bar Italia", None, -12.0, "cat_dining"),
    ("Snackbar De Hoek", None, -8.0, "cat_dining"),
    ("Q8 Tankstation 123", None, -60.0, "cat_transport"),
    ("ROC Aventus", None, -100.0, "cat_education"),
    ("Werkgever BV", "Salaris september", 2500.0, "cat_salary"),
    ("Kinderopvang De Bron", None, -800.0, "cat_childcare"),
    ("Dierenarts Noord", None, -45.0, "cat_pets"),
    ("Zorgverzekeraar X", "premie september", -140.0, "cat_insurance"),   # the owner's rule 4: a premium is Verzekeringen
    ("Athlon Car Lease", None, -450.0, "cat_transport"),                  # rule 5: lease is Vervoer
    ("Hypotheekbank", "Bouwdepot uitkering", 5000.0, "cat_construction_deposit"),    # rule 3: money IN from the lender
])
def test_a_word_says_what_kind_of_business_it_is(name: str, description: str | None, amount: float, expected: str) -> None:
    hit = lookup(name, description, amount)
    assert hit is not None and hit.category_id == expected, hit


@pytest.mark.parametrize(("name", "description", "amount"), [
    ("Jan Bakker Installatietechniek", None, -100.0),   # a surname, not a bakery
    ("La Barbecue", None, -20.0),                        # "bar" inside a word
    ("Rapide Transport", None, -10.0),                   # "pide" inside a word
    ("Werkgever BV", "Salaris september", -2500.0),      # an income word on money out
    ("Notaris Pieters", None, 5000.0),                   # a spending word on money in
    ("Onbekend", "SEPA iDEAL", -10.0),                   # nothing to say
    ("Onbekend", "parkeren", None),                      # no amount, no direction
    ("Onbekend", "parkeren", 0.0),
    ("", "", -1.0),
])
def test_it_stays_silent_where_the_words_do_not_carry(name: str, description: str | None, amount: float | None) -> None:
    assert lookup(name, description, amount) is None


def test_the_longest_word_wins() -> None:
    assert lookup("Kaashandel Banketbakkerij Van Dam", None, -3.0) == LexiconHit("cat_groceries", "banketbakkerij")
    # an accent in the line, none in the list
    assert lookup("Café Zuid", None, -3.0) == LexiconHit("cat_dining", "cafe")


def test_the_list_names_only_categories_the_tree_ships_and_no_brands() -> None:
    lexicon = load_lexicon()
    # two of the owner's own leaves under Wonen (rules 3 of 22 September 2026): a word for a
    # category an install lacks is skipped by the engine, never an error
    assert set(lexicon) <= SHIPPED_IDS | {"cat_construction_deposit", "cat_renovation"}, set(lexicon) - SHIPPED_IDS
    words = {w for ws in lexicon.values() for w in ws}
    # the words the curated seed skips as generic are exactly this layer's business
    assert {"bakkerij", "slagerij", "kapsalon", "apotheek", "tandarts", "dierenarts"} <= words
    assert _GENERIC & {"bakkerij", "slagerij", "kapsalon"} == {"bakkerij", "slagerij", "kapsalon"}
    # brands measured on the ledger live in the curated list, not here
    assert not words & {"shell", "esso", "thuisbezorgd", "geldmaat", "belastingdienst", "cjib", "rdw"}
    # the words measured ambiguous on the ledger stay out
    assert not words & {"store", "shop", "winkel", "sport", "tuin", "mobiel", "premie", "tickets", "college", "bakker", "slager"}


def test_a_refund_word_is_no_word_of_an_income_category() -> None:
    """#1965: the words for money back live in one list. "restitutie" and "teruggave" stood under
    Overige inkomsten as well, and the description stage, which answers before the refund check of
    the fallback, filed money back from a party nobody knows as income."""
    lexicons = [load_lexicon(), *(load_lexicon(path) for path in _REGIONAL_PATHS.values())]
    income_words = {
        _normalise(word).strip()
        for lexicon in lexicons
        for category_id in _INCOME_CATEGORIES
        for word in lexicon.get(category_id, [])
    }
    assert not income_words & _REFUND_WORDS, sorted(income_words & _REFUND_WORDS)


@pytest.mark.parametrize("word", sorted(_REFUND_WORDS))
async def test_money_back_from_a_party_nobody_knows_waits(db_session: AsyncSession, word: str) -> None:
    """#1965, per refund word: "Restitutie order 1" from a party no list knows is money back, and it
    waits for the reader (the owner's rule 16), never Overige inkomsten."""
    day = today_local()
    db_session.add(
        Account(
            id="acc_1965", iban="NL91TEST1965000001", name="Payment account", balance=0.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    row = Transaction(
        id="t_1965", account_id="acc_1965", booking_date=day, value_date=day, amount=24.95,
        currency="EUR", counterparty_name="Qwyx Vlorp", description=f"{word.capitalize()} order 1",
        category_id="cat_uncategorized",
    )
    db_session.add(row)
    await db_session.commit()

    await apply_categorization(db_session, [row])
    await db_session.commit()

    assert row.category_id == "cat_uncategorized"
    assert lookup(row.counterparty_name, row.description, row.amount) is None


async def test_a_fresh_installation_files_a_tax_refund_under_tax_and_asks_about_the_rest() -> None:
    """#1965 on a fresh Dutch installation (the shipped tree and the curated list, no rule): the
    Belastingdienst's teruggave and restitutie are filed by its curated name before the description
    stage runs, so they stay Belastingen; the same words from a party no list knows wait."""
    from scripts.measure_us_ledger import ASK, Ledger, Row, score_ledger

    account = {
        "id": "acc_1965", "iban": "NL91TEST1965000002", "name": "Payment account", "balance": 0.0,
        "currency": "EUR", "is_manual": False, "is_own_account": True,
    }
    lines = [
        ("Belastingdienst", "Teruggave inkomstenbelasting 2025", "cat_tax"),
        ("Belastingdienst", "Restitutie voorlopige aanslag 2026", "cat_tax"),
        *(("Qwyx Vlorp", f"{word.capitalize()} order 1", ASK) for word in sorted(_REFUND_WORDS)),
    ]
    rows = [
        Row(
            id=f"r1965-{i}", account_id="acc_1965", booking_date=today_local().isoformat(), amount=41.0 + i,
            counterparty_name=name, counterparty_iban=None, description=text, truth=truth, case="refund",
        )
        for i, (name, text, truth) in enumerate(lines)
    ]
    score = await score_ledger(Ledger(accounts=[account], rows=rows), country="NL")
    assert score.misses == []


@pytest.mark.parametrize(("name", "description", "amount"), [
    ("Kees Kapper", None, -30.0),             # the hairdresser's word as a surname (K2-18)
    ("Jan van Loon", None, 50.0),             # "loon" is pay, and the surname of a friend paying back
    ("Geldmaat Storting", None, 200.0),       # a deposit at the cash machine (K2-19)
    ("Geldmaat", "Storting contant", 200.0),
    ("GEA", None, 200.0),
    ("Geldmaat", "Kosten opname", -2.0),
])
def test_a_surname_or_a_deposit_says_no_kind_of_business(
    name: str, description: str | None, amount: float,
) -> None:
    """#2268: a word the file lists under ``_surnames`` says nothing behind a first name, and the cash
    words say cash only on money taken out of the machine."""
    assert lookup(name, description, amount) is None


@pytest.mark.parametrize(("name", "description", "amount", "expected"), [
    ("Kapper Jansen", None, -30.0, "cat_personal_care"),   # the trade written first is the shop
    ("Kapsalon Jansen", None, -30.0, "cat_personal_care"),
    ("Linda Pedicure", None, -30.0, "cat_personal_care"),  # a trade not listed as a surname
    ("Geldmaat Amsterdam", "Geldopname", -50.0, "cat_cash"),
    ("Protestantse Kerk", None, -10.0, "cat_other_fixed_costs"),  # a church, two words, not a surname
])
def test_the_trade_and_the_withdrawal_still_say_what_they_are(
    name: str, description: str | None, amount: float, expected: str,
) -> None:
    hit = lookup(name, description, amount)
    assert hit is not None and hit.category_id == expected, hit


@pytest.mark.parametrize(("name", "description", "amount", "expected"), [
    ("Zelle payment to Tom Church", None, -20.0, None),   # K2-18: a person's surname on a rail
    ("JOHN BARBER", "CHECK 1043", -20.0, None),
    ("ATM DEPOSIT", None, 500.0, None),                    # K2-19: money in at the machine
    ("ATM WITHDRAWAL", None, -60.0, "cat_cash"),
    ("ATM FEE", None, -3.0, "cat_other_fixed_costs"),
    ("First Baptist Church", None, -50.0, "cat_charity"),
    ("Joe's Barber Shop", None, -25.0, "cat_personal_care"),
])
def test_an_american_surname_or_deposit_says_no_kind_of_business(
    name: str, description: str | None, amount: float, expected: str | None,
) -> None:
    """#2268 on a US installation: "church" and "barber" are surnames behind a first name, and an
    ATM deposit is no withdrawal; the church and the barber shop still file."""
    from tests.test_american_categories import american_country

    with american_country():
        hit = lookup(name, description, amount)
    assert (hit.category_id if hit else None) == expected, hit
