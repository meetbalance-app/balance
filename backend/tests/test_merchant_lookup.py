"""
Tests for the DB-backed merchant lookup (replaces merchant_dictionary).

Each test seeds a minimal set of aliases into the in-memory test database and
checks the behaviour of ``lookup_merchant`` and ``learn_merchant_alias``.
"""
from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.merchant import Merchant, MerchantAlias
from app.services.merchant_lookup import (
    learn_merchant_alias,
    lookup_merchant,
    lookup_merchant_match,
    normalize_name,
    strip_payment_metadata,
)

# ---------------------------------------------------------------------------
# Helper: seed an alias straight into the test database
# ---------------------------------------------------------------------------


async def _seed(
    session: AsyncSession,
    search_string: str,
    category_id: str,
    alias_type: str = "name",
) -> None:
    m = Merchant(clean_name=search_string.title(), category_id=category_id, source="test")
    session.add(m)
    await session.flush()
    a = MerchantAlias(
        merchant_id=m.id,
        category_id=category_id,
        search_string=search_string,
        alias_type=alias_type,
        source="test",
    )
    session.add(a)
    await session.flush()


# ---------------------------------------------------------------------------
# normalize_name
# ---------------------------------------------------------------------------


def test_normalize_strips_boilerplate() -> None:
    # "BEA, Apple Pay | McDonald's Voorbeeldstad,PAS301" → everything before | is metadata;
    # the segment after | holds the merchant. The apostrophe is dropped.
    raw = "BEA, Apple Pay | McDonald's Voorbeeldstad,PAS301"
    result = normalize_name(raw)
    assert "mcdonalds" in result
    assert "voorbeeldstad" in result


def test_normalize_unicode_decomposition() -> None:
    assert normalize_name("Café René") == "cafe rene"


def test_normalize_strips_legal_suffix() -> None:
    assert normalize_name("Spotify AB") == "spotify"
    assert normalize_name("KPN B.V.") == "kpn"


def test_normalize_keeps_place_name_tokens() -> None:
    assert normalize_name("Gemeente Voorbeeldstad") == "gemeente voorbeeldstad"


def test_normalize_keeps_brand_tokens_with_location() -> None:
    assert normalize_name("Voorbeeld Klinieken Voorbeeldstad B.V.") == "voorbeeld klinieken voorbeeldstad"


def test_normalize_empty() -> None:
    assert normalize_name(None) == ""
    assert normalize_name("") == ""


def test_normalize_only_numbers() -> None:
    result = normalize_name("123")
    assert result == "123"


# ---------------------------------------------------------------------------
# strip_payment_metadata
# ---------------------------------------------------------------------------


def test_strip_bea_prefix() -> None:
    v = "BEA, Betaalpas | Etos Utrecht,PAS123"
    result = strip_payment_metadata(v)
    assert "etos" in result.lower()
    assert "BEA" not in result


def test_strip_ccv() -> None:
    # CCV*<BRAND> → <BRAND> (the part after the * is the brand name)
    v = "CCV*VOORBEELD WONEN"
    result = strip_payment_metadata(v)
    assert result == "VOORBEELD WONEN"


def test_strip_pipe_segments() -> None:
    v = "BEA | Shell Nederland | PAS001"
    result = strip_payment_metadata(v)
    # Shell Nederland is the first non-BEA segment
    assert "Shell" in result or "shell" in result.lower()


def test_strip_trailing_hash_token() -> None:
    v = "Gemeente Voorbeeldstad TRX 8AF91D4B"
    result = strip_payment_metadata(v)
    assert result == "Gemeente Voorbeeldstad"


# ---------------------------------------------------------------------------
# lookup_merchant — IBAN exacte overeenkomst
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_iban_exact_match(db_session: AsyncSession) -> None:
    await _seed(db_session, "NL69INGB0123456789", "cat_fixed_costs", alias_type="iban")
    result = await lookup_merchant(db_session, "NL69INGB0123456789", "Onbekend Bedrijf")
    assert result == "cat_fixed_costs"


@pytest.mark.asyncio
async def test_iban_normalization_spaces_lowercase(db_session: AsyncSession) -> None:
    await _seed(db_session, "NL20INGB0001234567", "cat_salary", alias_type="iban")
    result = await lookup_merchant(db_session, "nl20 ingb 0001 2345 67", None)
    assert result == "cat_salary"


@pytest.mark.asyncio
async def test_name_wins_over_iban_match(db_session: AsyncSession) -> None:
    # The name wins over the IBAN: a branded counterparty must not be overruled
    # by an alias on a shared payment-processor collection IBAN (the bug where one
    # Adyen IBAN dragged 50 shops into one category).
    await _seed(db_session, "NL20INGB0001234567", "cat_salary", alias_type="iban")
    await _seed(db_session, "albert heijn", "cat_groceries")
    result = await lookup_merchant(db_session, "NL20INGB0001234567", "Albert Heijn")
    assert result == "cat_groceries"


@pytest.mark.asyncio
async def test_iban_used_when_name_has_no_match(db_session: AsyncSession) -> None:
    # IBAN remains the fallback when the name matches nothing (e.g. a salary payer).
    await _seed(db_session, "NL20INGB0001234567", "cat_salary", alias_type="iban")
    await _seed(db_session, "albert heijn", "cat_groceries")
    result = await lookup_merchant(db_session, "NL20INGB0001234567", "Unknown Employer BV")
    assert result == "cat_salary"


@pytest.mark.asyncio
async def test_shared_acquirer_iban_not_used_in_lookup(db_session: AsyncSession) -> None:
    # A known acquirer/PSP collection IBAN (Adyen NL..ADYB..) is never trusted as a
    # category source, even when no name matched. Check digits 00: nobody's account.
    await _seed(db_session, "NL00ADYB0123456789", "cat_dining", alias_type="iban")
    result = await lookup_merchant(db_session, "NL00ADYB0123456789", None)
    assert result is None


@pytest.mark.asyncio
async def test_learn_skips_acquirer_iban(db_session: AsyncSession) -> None:
    # Learning a correction on an Adyen IBAN stores the name alias but NOT an IBAN
    # alias, so the collection IBAN can't be poisoned for the other shops behind it.
    await learn_merchant_alias(db_session, "Some Shop", "NL00ADYB0123456789", "cat_dining")
    await db_session.flush()
    assert await lookup_merchant(db_session, None, "Some Shop") == "cat_dining"
    rows = (
        await db_session.execute(
            select(MerchantAlias).where(
                MerchantAlias.alias_type == "iban",
                MerchantAlias.search_string == "NL00ADYB0123456789",
            )
        )
    ).scalars().all()
    assert rows == []


# ---------------------------------------------------------------------------
# lookup_merchant — name-based matching
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_exact_name_match(db_session: AsyncSession) -> None:
    await _seed(db_session, "netflix", "cat_entertainment")
    result = await lookup_merchant(db_session, None, "Netflix.com")
    assert result == "cat_entertainment"


@pytest.mark.asyncio
async def test_multi_word_alias_match(db_session: AsyncSession) -> None:
    await _seed(db_session, "albert heijn", "cat_groceries")
    result = await lookup_merchant(db_session, None, "Albert Heijn 1234 Amsterdam")
    assert result == "cat_groceries"


@pytest.mark.asyncio
async def test_sliding_window_finds_partial_brand(db_session: AsyncSession) -> None:
    # Alias is 2 woorden, input bevat meer woorden
    await _seed(db_session, "ns groep", "cat_transport")
    result = await lookup_merchant(db_session, None, "NS Groep N.V. Reizigersservice")
    assert result == "cat_transport"


@pytest.mark.asyncio
async def test_longer_match_wins_over_shorter(db_session: AsyncSession) -> None:
    # "zilveren kruis" (2 words) must win from "kruis" (1 word)
    await _seed(db_session, "kruis", "cat_health")
    await _seed(db_session, "zilveren kruis", "cat_health")
    result = await lookup_merchant(db_session, None, "Zilveren Kruis Achmea")
    assert result == "cat_health"


@pytest.mark.asyncio
@pytest.mark.parametrize(("name", "category"), [
    ("DIRK", "cat_groceries"),
    ("DIRK 1234 AMSTERDAM", "cat_groceries"),
    ("DIRK3330AMSTERDAM", "cat_groceries"),
    ("Dirk van den Broek", "cat_groceries"),
    ("DIRK VDBROEK FIL1234", "cat_groceries"),
    ("Dirk v.d. Broek Utrecht", "cat_groceries"),
    ("Dirk Smith", None),
    ("Zelle payment to Dirk Smith", None),
    ("D. Jansen en Dirk Jansen", None),
    ("Dirkzwager Advocaten", None),
])
async def test_a_brand_that_is_a_first_name_is_the_shop_only_as_the_shop_writes_itself(
    db_session: AsyncSession, name: str, category: str | None,
) -> None:
    """#1925: "Dirk" is the supermarket alone, before a store number or as Dirk van den Broek; a
    person in "Dirk Smith", the party a Zelle line names."""
    await _seed(db_session, "dirk", "cat_groceries")
    assert await lookup_merchant(db_session, None, name) == category


@pytest.mark.asyncio
async def test_returns_none_for_unknown_merchant(db_session: AsyncSession) -> None:
    result = await lookup_merchant(db_session, None, "Volstrekt Onbekende BV XYZ")
    assert result is None


@pytest.mark.asyncio
async def test_returns_none_for_empty_input(db_session: AsyncSession) -> None:
    result = await lookup_merchant(db_session, None, None)
    assert result is None
    result = await lookup_merchant(db_session, None, "")
    assert result is None


@pytest.mark.asyncio
async def test_no_description_fallback_when_name_present(db_session: AsyncSession) -> None:
    """When a name is present but gives no hit → no description fallback."""
    await _seed(db_session, "netflix", "cat_entertainment")
    result = await lookup_merchant(
        db_session,
        "NL44RABO0123456789",
        "J. Jansen",
        "Aflossing belastingdienst restitutie",
    )
    assert result is None


@pytest.mark.asyncio
async def test_description_fallback_when_no_name(db_session: AsyncSession) -> None:
    """When counterparty_name is empty, fall back to the description."""
    await _seed(db_session, "netflix", "cat_entertainment")
    result = await lookup_merchant(
        db_session,
        None,
        None,
        "Betaling aan Netflix Streaming",
    )
    assert result == "cat_entertainment"


@pytest.mark.asyncio
async def test_word_boundary_iens_in_dienst(db_session: AsyncSession) -> None:
    """'iens' (a restaurant app) must not match inside 'belastingdienst'."""
    await _seed(db_session, "iens", "cat_dining")
    result = await lookup_merchant(db_session, None, None, "Betaling belastingdienst")
    assert result != "cat_dining"


@pytest.mark.asyncio
async def test_case_insensitive_matching(db_session: AsyncSession) -> None:
    await _seed(db_session, "mcdonalds", "cat_dining")
    result = await lookup_merchant(db_session, None, "MCDONALDS EINDHOVEN")
    assert result == "cat_dining"


@pytest.mark.asyncio
async def test_bea_boilerplate_stripped_before_match(db_session: AsyncSession) -> None:
    await _seed(db_session, "albert heijn", "cat_groceries")
    raw = "BEA, Apple Pay | Albert Heijn Utrecht,PAS301"
    result = await lookup_merchant(db_session, None, raw)
    assert result == "cat_groceries"


@pytest.mark.asyncio
async def test_lookup_matches_a_municipality_with_hash_suffix(
    db_session: AsyncSession,
) -> None:
    await _seed(db_session, "gemeente voorbeeldstad", "cat_fixed_costs")
    result = await lookup_merchant(
        db_session,
        None,
        "Gemeente Voorbeeldstad TRX 8AF91D4B",
    )
    assert result == "cat_fixed_costs"


@pytest.mark.asyncio
async def test_lookup_matches_a_clinic_chain_variant(db_session: AsyncSession) -> None:
    await _seed(db_session, "voorbeeld klinieken", "cat_health")
    result = await lookup_merchant(
        db_session,
        None,
        "Voorbeeld Klinieken Voorbeeldstad B.V. REF 9F13A2B4",
    )
    assert result == "cat_health"


# ---------------------------------------------------------------------------
# learn_merchant_alias
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_learn_creates_new_alias(db_session: AsyncSession) -> None:
    await learn_merchant_alias(db_session, "Bakkerij De Zon", None, "cat_groceries")
    result = await lookup_merchant(db_session, None, "Bakkerij De Zon Utrecht")
    assert result == "cat_groceries"


@pytest.mark.asyncio
async def test_learn_skips_internal_category(db_session: AsyncSession) -> None:
    await learn_merchant_alias(db_session, "Overboeking eigen rekening", None, "cat_internal")
    # Nothing learned → the lookup must give None
    result = await lookup_merchant(db_session, None, "Overboeking eigen rekening")
    assert result is None


@pytest.mark.asyncio
async def test_learn_skips_uncategorized(db_session: AsyncSession) -> None:
    await learn_merchant_alias(db_session, "Onbekende partij", None, "cat_uncategorized")
    result = await lookup_merchant(db_session, None, "Onbekende partij")
    assert result is None


@pytest.mark.asyncio
async def test_learn_updates_category_on_correction(db_session: AsyncSession) -> None:
    # First learning call
    await learn_merchant_alias(db_session, "Sportschool FitPlus", None, "cat_entertainment")
    # Second call: the user corrects it to personal_care
    await learn_merchant_alias(db_session, "Sportschool FitPlus", None, "cat_personal_care")
    result = await lookup_merchant(db_session, None, "Sportschool FitPlus")
    assert result == "cat_personal_care"


@pytest.mark.asyncio
async def test_learn_iban_alias(db_session: AsyncSession) -> None:
    await learn_merchant_alias(
        db_session, None, "NL12TEST0123456789", "cat_fixed_costs"
    )
    result = await lookup_merchant(db_session, "NL12TEST0123456789", None)
    assert result == "cat_fixed_costs"


@pytest.mark.asyncio
async def test_learn_too_short_name_ignored(db_session: AsyncSession) -> None:
    # A name shorter than 3 characters → not stored
    await learn_merchant_alias(db_session, "AH", None, "cat_groceries")
    result = await lookup_merchant(db_session, None, "AH")
    assert result is None


@pytest.mark.asyncio
async def test_learn_idempotent(db_session: AsyncSession) -> None:
    # Calling twice with the same data → no duplicates, no errors
    await learn_merchant_alias(db_session, "Jumbo Supermarkt", None, "cat_groceries")
    await learn_merchant_alias(db_session, "Jumbo Supermarkt", None, "cat_groceries")
    result = await lookup_merchant(db_session, None, "Jumbo Supermarkt Tilburg")
    assert result == "cat_groceries"


@pytest.mark.asyncio
async def test_learn_adds_stable_name_variant(db_session: AsyncSession) -> None:
    # Learn on a variant with an extra location/legal form; a lookup on another variant
    # must still match thanks to the more compact variant learning.
    await learn_merchant_alias(
        db_session,
        "Netflix.com Amsterdam B.V.",
        None,
        "cat_entertainment",
    )
    result = await lookup_merchant(db_session, None, "Netflix.com Rotterdam")
    assert result == "cat_entertainment"


# ---------------------------------------------------------------------------
# lookup_merchant_match — source + specificity (confidence inputs, PR1)
# ---------------------------------------------------------------------------


async def _seed_src(
    session: AsyncSession,
    search_string: str,
    category_id: str,
    source: str,
    alias_type: str = "name",
) -> None:
    m = Merchant(clean_name=search_string.title(), category_id=category_id, source=source)
    session.add(m)
    await session.flush()
    session.add(
        MerchantAlias(
            merchant_id=m.id,
            category_id=category_id,
            search_string=search_string,
            alias_type=alias_type,
            source=source,
        )
    )
    await session.flush()


@pytest.mark.asyncio
async def test_match_reports_source_and_token_count(db_session: AsyncSession) -> None:
    await _seed_src(db_session, "albert heijn", "cat_groceries", "curated")
    match = await lookup_merchant_match(db_session, None, "Albert Heijn 1234 Amsterdam")
    assert match is not None
    assert match.category_id == "cat_groceries"
    assert match.source == "curated"
    assert match.alias_type == "name"
    assert match.token_count == 2  # "albert heijn"


@pytest.mark.asyncio
async def test_single_token_confidence_below_multiword(db_session: AsyncSession) -> None:
    # A single-token brand match (after ambiguous words are pruned from the data) is trusted but
    # slightly less specific than a multi-word phrase — so it sits above the review threshold but
    # below a specific match.
    from app.services.categorization import _dictionary_confidence

    await _seed_src(db_session, "swapfiets", "cat_transport", "curated")
    match = await lookup_merchant_match(db_session, None, "Swapfiets")
    assert match is not None and match.token_count == 1
    assert _dictionary_confidence(match) == pytest.approx(0.80)


@pytest.mark.asyncio
async def test_multiword_and_user_alias_are_specific(db_session: AsyncSession) -> None:
    from app.services.categorization import _dictionary_confidence

    await _seed_src(db_session, "albert heijn", "cat_groceries", "curated")
    await _seed_src(db_session, "buurtsuper", "cat_groceries", "user")
    multiword = await lookup_merchant_match(db_session, None, "Albert Heijn")
    user_single = await lookup_merchant_match(db_session, None, "Buurtsuper")
    assert multiword is not None and _dictionary_confidence(multiword) == pytest.approx(0.90)
    assert user_single is not None and _dictionary_confidence(user_single) == pytest.approx(0.97)


@pytest.mark.asyncio
async def test_source_trust_breaks_length_tie(db_session: AsyncSession) -> None:
    # Two equal-length single-token windows of "kroon vlees" match: a user correction
    # ("vlees" → groceries) must beat a curated seed ("kroon" → shopping).
    await _seed_src(db_session, "kroon", "cat_shopping", "curated")
    await _seed_src(db_session, "vlees", "cat_groceries", "user")
    match = await lookup_merchant_match(db_session, None, "Kroon Vlees")
    assert match is not None
    assert match.category_id == "cat_groceries"
    assert match.source == "user"


# ---------------------------------------------------------------------------
# "Vervoer" (transport) over-match regression (PR2)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_delivery_food_beats_ride_brand(db_session: AsyncSession) -> None:
    # "Bolt Food" (dining) must beat the single-token "bolt" (transport) via longest-wins,
    # so a food-delivery charge isn't mislabelled `vervoer`.
    await _seed_src(db_session, "bolt", "cat_transport", "curated")
    await _seed_src(db_session, "bolt food", "cat_dining", "curated")
    assert await lookup_merchant(db_session, None, "Bolt Food Amsterdam") == "cat_dining"
    assert await lookup_merchant(db_session, None, "Bolt") == "cat_transport"


def test_curated_transport_has_no_ambiguous_common_words() -> None:
    # The "total" class of bug: an ordinary word seeded as a bare transport token hijacks any
    # merchant containing it. Guard the curated data so these never sneak back in.
    from app.services.merchant_seed import load_curated

    transport = {normalize_name(n) for n in load_curated()["cat_transport"]}
    denylist = {"total"}
    offenders = transport & denylist
    assert not offenders, f"ambiguous bare transport tokens: {offenders}"


def test_curated_dining_has_delivery_disambiguators() -> None:
    # Food-delivery brands that share a name with a ride/mobility brand must be listed under
    # dining so longest-match wins over the transport single token.
    from app.services.merchant_seed import load_curated

    dining = {normalize_name(n) for n in load_curated()["cat_dining"]}
    assert "uber eats" in dining
    assert "bolt food" in dining


# ---------------------------------------------------------------------------
# #2268: a person's name is no shop, a correction stays with its person, cash is money taken out
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(("brand", "category", "name", "expected"), [
    ("ben", "cat_fixed_costs", "Ben", "cat_fixed_costs"),
    ("ben", "cat_fixed_costs", "BEN.NL", "cat_fixed_costs"),
    ("ben", "cat_fixed_costs", "Ben Nederland", "cat_fixed_costs"),
    ("ben", "cat_fixed_costs", "Ben Jansen", None),
    ("ben", "cat_fixed_costs", "Ben de Vries", None),
    ("max", "cat_entertainment", "Max 4321", "cat_entertainment"),
    ("max", "cat_entertainment", "MAX.COM", "cat_entertainment"),
    ("max", "cat_entertainment", "Max de Boer", None),
    ("max", "cat_entertainment", "Max Jansen", None),
    ("zara", "cat_shopping", "Zara Home", "cat_shopping"),
    ("zara", "cat_shopping", "ZARA 1234 AMSTERDAM", "cat_shopping"),
    ("zara", "cat_shopping", "Zara Visser", None),
    ("gap", "cat_shopping", "GAP", "cat_shopping"),
    ("gap", "cat_shopping", "GAP 1234", "cat_shopping"),
    ("gap", "cat_shopping", "GAP OUTLET", "cat_shopping"),
    ("gap", "cat_shopping", "GAP INSURANCE PREMIUM", None),
])
async def test_a_brand_that_is_a_first_name_or_a_word_is_read_in_the_brands_own_shape(
    db_session: AsyncSession, brand: str, category: str, name: str, expected: str | None,
) -> None:
    """#2268 (K2-14, K2-17): Ben, Max and Zara are the shop alone, behind a store number or as the
    brand writes itself, never before a surname; "GAP INSURANCE" is cover, not the clothing chain.
    The aliases are seeded by hand, so the curated loader is no oracle here (K2-26)."""
    await _seed_src(db_session, brand, category, "curated")
    assert await lookup_merchant(db_session, None, name) == expected


@pytest.mark.asyncio
async def test_a_place_in_the_surname_is_no_hit_beside_a_first_name_brand(db_session: AsyncSession) -> None:
    """#2268 (K2-14): with "Ben" refused before a surname, the places alias "De Vries" is the only
    hit left on "Ben de Vries", and it lies in the surname, so the row is not filed."""
    await _seed_src(db_session, "ben", "cat_fixed_costs", "curated")
    await _seed_src(db_session, "de vries", "cat_groceries", "places")
    assert await lookup_merchant_match(db_session, None, "Ben de Vries") is None
    assert await lookup_merchant(db_session, None, "De Vries") == "cat_groceries"


@pytest.mark.asyncio
async def test_a_place_found_in_a_persons_name_is_asked_not_filed(db_session: AsyncSession) -> None:
    """#2268 (K2-14): the places list knows no first names, so a hit in a name written as a
    person's carries the person mark; a chain the curated list holds, written first, does not."""
    await _seed_src(db_session, "albert", "cat_groceries", "places")
    await _seed_src(db_session, "shell", "cat_transport", "curated")
    match = await lookup_merchant_match(db_session, None, "Albert Jansen")
    assert match is not None
    assert match.person is True
    match = await lookup_merchant_match(db_session, None, "Shell Amsterdam")
    assert match is not None
    assert match.category_id == "cat_transport"
    assert match.person is False


@pytest.mark.asyncio
async def test_a_curated_hit_on_the_party_of_an_american_rail_is_asked(db_session: AsyncSession) -> None:
    """#2268 (K2-16): money sent over Zelle goes to a person, so a chain's name there is a question."""
    from tests.test_american_categories import american_country

    await _seed_src(db_session, "ann taylor", "cat_shopping", "curated")
    with american_country():
        match = await lookup_merchant_match(db_session, None, "Zelle payment to Ann Taylor")
        assert match is not None
        assert match.person is True
        match = await lookup_merchant_match(db_session, None, "Ann Taylor 0123")
        assert match is not None
        assert match.person is False


@pytest.mark.asyncio
@pytest.mark.parametrize("taught", ["P. van den Berg", "P van der Berg", "Jan de Groot"])
async def test_a_correction_does_not_widen_to_a_name_stub(db_session: AsyncSession, taught: str) -> None:
    """#2268 (K2-15): teaching "P. van den Berg" teaches that person, never "p van", which would file
    every "P. van Dijk"; the whole name keeps its correction."""
    await learn_merchant_alias(db_session, taught, None, "cat_home")
    learned = set(
        (await db_session.execute(select(MerchantAlias.search_string).where(MerchantAlias.source == "user")))
        .scalars()
        .all()
    )
    assert learned, "the whole name is still learned"
    assert not {s for s in learned if len(s.split()) >= 2 and all(w in {"van", "de", "der", "den"} for w in s.split()[1:])}
    assert await lookup_merchant(db_session, None, taught) == "cat_home"
    for other in ("P. van Dijk", "P van Dijk", "Jan de Boer", "J. de Vries"):
        assert await lookup_merchant(db_session, None, other) is None, other


@pytest.mark.asyncio
async def test_a_name_stub_learned_before_is_no_answer_of_the_readers(db_session: AsyncSession) -> None:
    """#2268 (K2-15): a stub an older install learned files nothing of the reader's own on another
    person: it carries the person mark, so the row is asked. On the whole line it is the reader's."""
    await _seed_src(db_session, "p van", "cat_home", "user")
    match = await lookup_merchant_match(db_session, None, "P. van Dijk")
    assert match is not None
    assert match.source == "user"
    assert match.person is True
    match = await lookup_merchant_match(db_session, None, "P van")
    assert match is not None
    assert match.person is False


@pytest.mark.asyncio
async def test_a_correction_still_widens_to_the_brand(db_session: AsyncSession) -> None:
    """#2268: the stub rule leaves the shorter brand variant alone ("Netflix.com Amsterdam B.V.")."""
    await learn_merchant_alias(db_session, "Netflix.com Amsterdam B.V.", None, "cat_entertainment")
    assert await lookup_merchant(db_session, None, "Netflix.com Rotterdam") == "cat_entertainment"


@pytest.mark.parametrize(("name", "description", "amount", "taken_out"), [
    ("Geldmaat Amsterdam", None, -50.0, True),
    ("ATM WITHDRAWAL", None, -60.0, True),
    ("Geldmaat", None, None, True),
    ("Geldmaat Storting", None, 200.0, False),
    ("Geldmaat Storting", None, -200.0, False),
    ("Geldmaat", "Storting contant", 200.0, False),
    ("GEA", None, 200.0, False),
    ("ATM DEPOSIT", None, 500.0, False),
    ("ATM FEE", None, -3.0, False),
    ("ATM SURCHARGE", None, -2.5, False),
    ("Geldmaat", "Kosten opname buitenland", -2.0, False),
])
def test_cash_is_money_taken_out(
    name: str, description: str | None, amount: float | None, taken_out: bool,
) -> None:
    """#2268 (K2-19): the cash marker names the machine; a deposit at it, or its fee, is no
    withdrawal. An unknown amount keeps the reading."""
    from app.services.merchant_lookup import cash_taken_out

    assert cash_taken_out(name, description, amount) is taken_out
