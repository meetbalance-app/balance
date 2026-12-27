"""How a bank's label becomes a name a reader recognises.

Both rules here were found on screen rather than in code: the safe-to-spend drawer listed
"spotifyab" and "leasegemak" among the bills still to come, and the transactions list called the
union CNV "Cnv". One is a canonical name that was worse than the fallback, the other is
`.title()` flattening an acronym.
"""

from __future__ import annotations

import pytest

from app.api.v1.endpoints.dashboard import (
    _clean_merchant_label_fallback,
    _is_a_normalised_key,
    _merchant_letters,
    _prefer_merchant_display_name,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        # THE ACRONYMS. `.title()` over the whole string turned each of these into a word.
        ("CNV", "CNV"),
        ("NS GROEP IZ NS REIZIGERS", "NS Groep IZ NS Reizigers"),
        ("KPN B.V.", "KPN B.V."),
        # …while ordinary all-caps labels still get their capitals back.
        ("ZILVEREN KRUIS", "Zilveren Kruis"),
        ("VITENS NV", "Vitens"),
        # A trailing legal form is dropped. camelCase is NOT split — her ruling of 12 August, and
        # these two cases are why it took a measurement to settle: on 1.976 real names the splitter
        # broke 124 of them, and it broke them in the word the reader recognises the party by —
        # "PayPal Europe" became "Pay Pal Europe", "Zalando GmbH" became "Zalando Gmb H",
        # "McDonald's" became "Mc Donald's", "FonQ" became "Fon Q". No letter boundary separates a
        # brand from two glued words, because that difference is not in the shape. "LeaseGemak"
        # left alone is ugly and true; "Mc Donald's" is wrong in the one word that identifies it.
        ("SpotifyAB", "Spotify"),
        ("LeaseGemak", "LeaseGemak"),
        ("PayPal Europe", "PayPal Europe"),
        ("McDonald's Voorbeeldstad", "McDonald's Voorbeeldstad"),
        # And the acronym floor is FOUR, not three: DWR and ABN were being turned into words.
        ("DWR NOTARISSEN", "DWR Notarissen"),
        ("ABN AMRO", "ABN AMRO"),
        ("GREEN SOLUTIONS UNLIMITED", "Green Solutions Unlimited"),
        # A label that is already a name is left exactly as it is.
        ("Zilveren Kruis", "Zilveren Kruis"),
        ("Vattenfall", "Vattenfall"),
    ],
)
def test_the_fallback_reads_a_bank_label_as_a_name(raw: str, expected: str) -> None:
    assert _clean_merchant_label_fallback(raw) == expected


def test_a_lower_case_brand_keeps_its_own_spelling() -> None:
    """burgerme and dean&david are spelled that way by the merchant, not by a normaliser."""
    assert _clean_merchant_label_fallback("burgerme") == "burgerme"
    assert _clean_merchant_label_fallback("dean&david") == "dean&david"


@pytest.mark.parametrize(
    ("canonical", "fallback", "expected"),
    [
        # THE CASE THIS EXISTS FOR: the curated list holds a normalised lookup key in the column a
        # reader sees, beside the same merchant properly spelled. The bank's own label wins.
        ("spotifyab", "SpotifyAB", "Spotify"),
        ("leasegemak", "LeaseGemak", "LeaseGemak"),
        # A canonical that is a real name still wins — that is what canonical is for.
        ("Netflix", "NETFLIX INTERNATIONAL B.V.", "Netflix"),
        ("Vitens", "VITENS NV", "Vitens"),
        # A lower-case BRAND is not a normalised key just because it is lower case. `BURGERME`
        # carries no evidence of a capital the brand uses — the one the cleaner would give it comes
        # from `.title()`, not from the bank — so the merchant's own spelling stands.
        ("burgerme", "BURGERME", "burgerme"),
        # …and a raw label that shows the seam keeps its own spelling. It used to be spaced out
        # here ("Dean David"); with the splitter gone the bank's capital still carries the
        # evidence that the merchant spells it as one word, and that is what ships.
        ("deandavid", "DeanDavid", "DeanDavid"),
        # Two different merchants are left alone: the rule only fires when the letters match.
        ("Gemeente", "Gemeente Voorbeeldstad", "Gemeente Voorbeeldstad"),
    ],
)
def test_the_better_presented_spelling_wins(canonical: str, fallback: str, expected: str) -> None:
    assert _prefer_merchant_display_name(canonical_name=canonical, fallback_name=fallback) == expected


def test_letters_ignore_case_punctuation_and_a_trailing_legal_form() -> None:
    assert _merchant_letters("SpotifyAB") == _merchant_letters("Spotify")
    assert _merchant_letters("LeaseGemak") == _merchant_letters("leasegemak")
    assert _merchant_letters("Odido Netherlands B.V.") == "odidonetherlands"
    # A suffix is only dropped when there is a name left in front of it.
    assert _merchant_letters("BV") == "bv"


def test_a_normalised_key_is_recognised_by_shape_alone() -> None:
    assert _is_a_normalised_key("spotifyab") is True
    assert _is_a_normalised_key("Spotify") is False
    assert _is_a_normalised_key("lease gemak") is False
    assert _is_a_normalised_key("") is False


def test_the_chooser_is_given_the_raw_label_and_not_a_cleaned_one() -> None:
    """The bug that survived the first fix, pinned.

    `_resolve_merchant_display_maps` pre-fills its map with cleaned labels and then asks the
    chooser to pick. Handing it that cleaned string threw away the very thing the choice rests on:
    `SpotifyAB` carries a seam and `Spotify` does not, so the same function answered "Spotify" in
    a direct call and "spotifyab" through the endpoint. Called with the cleaned string the
    canonical still wins — which is why the caller must pass the raw label.
    """
    assert (
        _prefer_merchant_display_name(canonical_name="spotifyab", fallback_name="SpotifyAB")
        == "Spotify"
    )
    # The same call with the CLEANED label, which is what the endpoint used to pass: the seam is
    # gone, so the canonical wins and a lookup key reaches the reader. It comes back "spotify"
    # rather than "spotifyab" now only because the cleaner takes a glued legal form off that key
    # too — the failure being demonstrated is unchanged, and it is why the caller passes the raw.
    assert (
        _prefer_merchant_display_name(canonical_name="spotifyab", fallback_name="Spotify")
        == "spotify"
    )
