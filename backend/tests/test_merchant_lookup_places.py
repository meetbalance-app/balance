"""Three matcher rules from the ledger measurement of 21 September 2026: a glued store number
splits, a payment channel is no merchant, and a two-letter brand with a store number files.
"""
from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category
from app.services.merchant_lookup import (
    bulk_upsert_aliases,
    is_payment_channel,
    lookup_merchant,
    lookup_merchant_match,
    normalize_name,
    short_brand_category,
)


async def _seed(db: AsyncSession, *ids: str) -> None:
    """The session fixture already carries the system tree; add only what it lacks."""
    present = set((await db.execute(select(Category.id))).scalars().all())
    for cid in ids:
        if cid not in present:
            db.add(Category(id=cid, name=cid, monthly_budget=0.0, is_system=True))
    await db.flush()


def test_a_glued_store_number_and_town_split_into_tokens() -> None:
    assert normalize_name("BLOKKER123VOORBEELDSTAD") == "blokker 123 voorbeeldstad"
    assert normalize_name("JUMBO4000 DORP") == "jumbo 4000 dorp"
    # what already normalised stays as it was
    assert normalize_name("Voorbeeld Klinieken Voorbeeldstad B.V.") == "voorbeeld klinieken voorbeeldstad"
    assert normalize_name("Gemeente Voorbeeldstad") == "gemeente voorbeeldstad"


@pytest.mark.asyncio
async def test_the_chain_behind_a_glued_line_is_found(db_session: AsyncSession) -> None:
    await _seed(db_session, "cat_home")
    await bulk_upsert_aliases(db_session, [("Blokker", "cat_home", "blokker", "name")], source="places")
    await db_session.flush()
    assert (await lookup_merchant(db_session, None, "BLOKKER123VOORBEELDSTAD")) == "cat_home"


@pytest.mark.parametrize("name", [
    "STG MOLLIE PAYMENTS", "Mollie", "MultiSafepay", "Adyen", "AAB RETAIL INZ TIKKIE", "Tikkie",
    "AAB INZ TIKKIE", "ING BANK NV BETAALVERZOEK", "PayPal (Europe) S.a.r.l. et Cie", "PPRO Financial Ltd inzake",
    "Stichting Pay.nl", "Klarna Bank AB", "Online Payments Foundation", "ECOM APPLE PAY", "Worldpay", "Alipay",
])
def test_a_payment_channel_is_recognised(name: str) -> None:
    assert is_payment_channel(name)


@pytest.mark.parametrize("name", ["Albert Heijn 1234", "Payless Shoes", "Tikkie Bakery", "Klarna Kapsalon", ""])
def test_a_shop_is_not_a_payment_channel(name: str) -> None:
    assert not is_payment_channel(name)


@pytest.mark.asyncio
async def test_a_payment_channel_name_leaves_the_description_to_decide(db_session: AsyncSession) -> None:
    await _seed(db_session, "cat_dining", "cat_shopping")
    await bulk_upsert_aliases(db_session, [("Tikkie", "cat_dining", "tikkie", "name"),
                                           ("Thuisbezorgd", "cat_dining", "thuisbezorgd", "name")], source="places")
    await db_session.flush()
    # the alias on the channel's own name is never used …
    assert (await lookup_merchant(db_session, None, "AAB RETAIL INZ TIKKIE", "Boodschappen Jan")) is None
    # … while the description still matches a real merchant
    assert (await lookup_merchant(db_session, None, "STG MOLLIE PAYMENTS", "Thuisbezorgd.nl bestelling 4412")) == "cat_dining"


def test_a_two_letter_brand_files_only_with_a_store_number() -> None:
    assert short_brand_category("ah 1234") == "cat_groceries"
    assert short_brand_category("ns voorbeeldstad 201 voorbeeldstad") == "cat_transport"
    assert short_brand_category("gg 1234") == "cat_groceries"
    assert short_brand_category("lb fil voorbeeldstad 12") == "cat_home"
    assert short_brand_category("ah") is None            # no store number: not the shape
    assert short_brand_category("ah to go") is None
    assert short_brand_category("wahoo 1234") is None    # the brand is the first token, whole


@pytest.mark.asyncio
async def test_the_short_brand_rule_answers_before_the_alias_search(db_session: AsyncSession) -> None:
    await _seed(db_session, "cat_groceries")
    assert (await lookup_merchant(db_session, None, "AH 1234")) == "cat_groceries"
    assert (await lookup_merchant(db_session, None, "NS VOORBEELDSTAD 201 VOORBEELDSTAD")) == "cat_transport"
    assert (await lookup_merchant(db_session, None, "AH")) is None


@pytest.mark.asyncio
@pytest.mark.parametrize(("alias", "name"), [
    ("Albert", "Albert Jansen"),          # a Czech chain's place entry, a Dutch first name (K2-14)
    ("Jan de Vries", "Jan de Vries"),     # a British shop that is a person's whole name
])
async def test_a_places_hit_on_a_persons_name_carries_the_person_mark(
    db_session: AsyncSession, alias: str, name: str,
) -> None:
    """#2268: the places list knows no first names; a hit on a name written as a person's is asked."""
    await _seed(db_session, "cat_groceries")
    await bulk_upsert_aliases(db_session, [(alias, "cat_groceries", normalize_name(alias), "name")], source="places")
    await db_session.flush()
    match = await lookup_merchant_match(db_session, None, name)
    assert match is not None
    assert match.person is True


@pytest.mark.asyncio
async def test_a_places_hit_on_a_shop_name_files(db_session: AsyncSession) -> None:
    await _seed(db_session, "cat_groceries", "cat_health")
    await bulk_upsert_aliases(db_session, [("Albert Heijn", "cat_groceries", "albert heijn", "name"),
                                           ("Kruidvat", "cat_health", "kruidvat", "name")], source="places")
    await db_session.flush()
    for name in ("Albert Heijn 1234 Amsterdam", "Kruidvat"):
        match = await lookup_merchant_match(db_session, None, name)
        assert match is not None
        assert match.person is False, name


def test_the_american_list_holds_no_bare_issuer_words_and_names_the_subway() -> None:
    """#2268 (K2-17), read from the file itself rather than the loader (K2-26): "Card Services" is
    every issuer's line, and the MTA's subway fare is transport, not the sandwich chain."""
    import json
    from pathlib import Path

    from app.services import merchant_seed

    path = Path(merchant_seed.__file__).resolve().parent.parent / "data" / "curated_merchants_us.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    names = {cat: {n.lower() for n in entries} for cat, entries in data.items() if isinstance(entries, list)}
    assert not any("card services" in entries for entries in names.values())
    assert "mta subway" in names["cat_transport"]


@pytest.mark.asyncio
@pytest.mark.parametrize(("name", "expected"), [
    ("MTA SUBWAY FARE", "cat_transport"),
    ("CARD SERVICES", None),
    ("GAP INSURANCE PREMIUM", None),
    ("GAP", "cat_clothing"),
    ("GAP 1234", "cat_clothing"),
    ("Kroger", "cat_groceries"),
    ("Chase Card Services", "cat_card_payment"),
])
async def test_an_american_install_reads_the_common_word_chains_in_their_own_shape(
    name: str, expected: str | None,
) -> None:
    """#2268 (K2-17) on a fresh American installation, against answers written here."""
    from app.services import merchant_seed
    from tests.test_american_categories import american_country, fresh_install

    with american_country():
        async with fresh_install() as install:
            await merchant_seed.seed_curated_merchants(install)
            await install.flush()
            assert await lookup_merchant(install, None, name) == expected
