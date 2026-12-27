"""SEPA remittance parsing (#9): recover the full, clean counterparty name from the
structured, line-wrapped remittance Dutch banks pack into the description."""
from __future__ import annotations

from app.services.sepa_remittance import (
    clean_bea_merchant,
    clean_counterparty_name,
    parse_structured_remittance,
    refine_counterparty_name,
)

# Invented examples in the shape the banks send — long values wrapped across "|" lines. The
# IBANs are published example numbers and the creditor id is the EPC's documented example.
IDEAL_P2P = (
    "SEPA iDEAL/Wero | IBAN: NL44RABO0123456789 | BIC: RABONL2U | "
    "Naam: J. Jansen via Rabo Beta | alverzoek | "
    "Omschrijving: NL02ABNA0123456789 | 0000000000000001 J. Jansen.L | unch."
)
STREAMING_DD = (
    "SEPA Incasso algemeen doorlopend | Incassant: DE98ZZZ09999999999 | 0000001 | "
    "Naam: STREAMCO INTERNATIONAL B.V. | Machtiging: DD-00000000000000001 | "
    "Omschrijving: Streamco Monthly Su | bscription | IBAN: LU280019400644750000"
)


def test_reassembles_wrapped_fields_and_strips_betaalverzoek() -> None:
    fields = parse_structured_remittance(IDEAL_P2P)
    # "Beta" + "alverzoek" rejoined mid-word.
    assert fields["naam"] == "J. Jansen via Rabo Betaalverzoek"
    assert refine_counterparty_name("J. Jansen via Rabo Be", IDEAL_P2P) == "J. Jansen"


def test_recovers_fuller_name_over_truncated_creditor() -> None:
    # The bank's creditor name is truncated; the structured Naam is complete.
    assert refine_counterparty_name("STREAMCO INTERNATIONAL B.", STREAMING_DD) == "STREAMCO INTERNATIONAL B.V."
    assert parse_structured_remittance(STREAMING_DD)["omschrijving"] == "Streamco Monthly Subscription"


def test_clean_counterparty_name_strips_via_payment_rail() -> None:
    # P2P payment requests reveal the person.
    assert clean_counterparty_name("J. Jansen via Rabo Betaalverzoek") == "J. Jansen"
    assert clean_counterparty_name("Piet Pietersen via Tikkie") == "Piet Pietersen"
    # PSP / marketplace reveal the merchant.
    assert clean_counterparty_name("Voorbeeldwinkel via MultiSafepay") == "Voorbeeldwinkel"
    assert clean_counterparty_name("Marktplaats via Online Payments Stichting") == "Marktplaats"
    # No " via " rail → unchanged; a leading "Via" name is left intact.
    assert clean_counterparty_name("Albert Heijn B.V.") == "Albert Heijn B.V."
    assert clean_counterparty_name("Via Appia Pizzeria") == "Via Appia Pizzeria"
    assert clean_counterparty_name("") == ""
    assert clean_counterparty_name(None) is None


def test_refine_falls_back_when_no_structured_naam() -> None:
    assert refine_counterparty_name("Albert Heijn", "ALBERT HEIJN 1234 AMSTERDAM") == "Albert Heijn"
    assert refine_counterparty_name("Some Name", None) == "Some Name"


def test_refine_strips_via_rail_from_fallback_name() -> None:
    # No structured Naam, but the (often truncated) creditor name carries the rail tag.
    assert refine_counterparty_name("Jansen via Tikkie", "no structured fields here") == "Jansen"
    assert refine_counterparty_name("Voorbeeldhorloges B.V. via PAY.nl", None) == "Voorbeeldhorloges B.V."
    # Truncated mid-rail still resolves to the counterparty.
    assert refine_counterparty_name("J. Jansen via Rabo Be", None) == "J. Jansen"


def test_parse_accepts_remittance_information_list() -> None:
    # The raw EB remittance_information list (preferred source) parses identically.
    lines = [
        "SEPA iDEAL/Wero",
        "IBAN: DE89370400440532013000",
        "Naam: Bezorgco BV",
        "Omschrijving: 0a0a0a0a0b0b0b0b0c",
        "0c0c0c0d0d0d0 0000000000000001 B",
        "ezorgco 01-01-2026",
    ]
    fields = parse_structured_remittance(lines)
    assert fields["naam"] == "Bezorgco BV"
    # mid-word wrap "B" + "ezorgco" → "Bezorgco"
    assert "Bezorgco 01-01-2026" in fields["omschrijving"]


def test_refine_prefers_first_source_with_a_naam() -> None:
    # remittance list has no Naam, description does → falls through to the description.
    assert refine_counterparty_name("trunc", ["SEPA Overboeking"], STREAMING_DD) == "STREAMCO INTERNATIONAL B.V."


def test_clean_bea_merchant_extracts_card_terminal_merchant() -> None:
    assert clean_bea_merchant(
        "BEA, Apple Pay | Bouwmarkt Voorbeeldstad,PAS301 | NR:AB12CD, 01.01.26/10:00 | VOORBEELDSTAD"
    ) == "Bouwmarkt Voorbeeldstad"
    # Acquirer prefix stripped.
    assert clean_bea_merchant(
        "BEA, Apple Pay | BCK*Supermarkt Voorbeeldst,PAS301 | NR:CT000001, 01.01.26/18:00 | VOORBEELDSTAD"
    ) == "Supermarkt Voorbeeldst"
    assert clean_bea_merchant(
        "BEA, Apple Pay | BNG*Gemeente Voorbeeldstad,PAS301 | NR:CT000002, 01.01.26/14:00 | VOORBEELDSTAD"
    ) == "Gemeente Voorbeeldstad"
    # Not a card line (no ,PAS) → untouched, so a merchant whose name starts with "Bea" is safe.
    assert clean_bea_merchant("Beamerwinkel B.V.") is None
    assert clean_bea_merchant("SEPA Overboeking | Naam: Jan Jansen") is None
    assert clean_bea_merchant(None) is None


def test_refine_extracts_bea_merchant_as_counterparty() -> None:
    bea = "BEA, Apple Pay | Albert Heijn 1234,PAS301 | NR:BS000001, 01.01.26/18:00 | VOORBEELDSTAD"
    # counterparty_name IS the full BEA line.
    assert refine_counterparty_name(bea, bea) == "Albert Heijn 1234"
    # method-only name + merchant in the description.
    assert refine_counterparty_name("BEA, Apple Pay", bea) == "Albert Heijn 1234"


def test_rejoin_wrapped_repairs_the_whole_description_not_just_the_fields() -> None:
    """The glue this module already owns, applied to the text a rule is tested against.

    `parse_structured_remittance` returns a field map, which is what `refine_counterparty_name`
    needs. A rule needs the other shape: the same repair, over the whole line. The bank cut
    "Subscription" at a fixed column, so the reader sees "Streamco Monthly Subscription" on screen —
    the interface glues it back at render time — while `Transaction.description` holds
    "Streamco Monthly Su | bscription". Whoever copies what they read matched nothing.
    """
    from app.services.sepa_remittance import rejoin_wrapped

    rejoined = rejoin_wrapped(STREAMING_DD)
    assert "Streamco Monthly Subscription" in rejoined
    # The labelled fields are still there, and still labelled — this repairs, it does not strip.
    assert "Naam: STREAMCO INTERNATIONAL B.V." in rejoined
    assert "IBAN: LU280019400644750000" in rejoined


def test_rejoin_wrapped_leaves_text_that_was_never_wrapped_alone() -> None:
    """A description with no continuation lines comes back unchanged, so nothing new can break."""
    from app.services.sepa_remittance import rejoin_wrapped

    assert rejoin_wrapped("ALBERT HEIJN 1234 AMSTERDAM") == "ALBERT HEIJN 1234 AMSTERDAM"
    assert rejoin_wrapped("") == ""
    assert rejoin_wrapped(None) == ""


def test_rejoin_wrapped_repairs_the_name_field_too() -> None:
    """The same cut lands on any field; the P2P example wraps the name rather than the purpose."""
    from app.services.sepa_remittance import rejoin_wrapped

    assert "Naam: J. Jansen via Rabo Betaalverzoek" in rejoin_wrapped(IDEAL_P2P)
