"""The shapes of a person's name the pseudonymiser codes before a line leaves the machine (#1987).

Two shapes left as written: a payment request where the bank puts the surname, its tussenvoegsel
and then the initials in front of the description, and a name with a letter outside A to Z. Each
positive case stands beside the negative cases the fix must not turn into people, and a name the
code before already coded keeps its code. A third left later (#2105): a name written in decomposed
Unicode (NFD), where a combining mark is neither a letter nor a word character.
"""
from __future__ import annotations

import time
import unicodedata

import pytest

from app.services.merchant_lookup import person_surname
from app.services.pseudonymise import (
    canonical,
    code_for,
    is_business,
    is_name_with_initials,
    person_names,
    pseudonymise,
    surnames,
)

SALT = "test-salt"


def test_a_surname_before_its_tussenvoegsel_and_initial_is_coded_with_the_description_kept() -> None:
    """The issue's own shape: SURNAME TUSSENVOEGSEL INITIAL, then what the payment was for."""
    berg = code_for("J. van den Berg", SALT)
    assert pseudonymise("Berg van den J etentje vrijdag", SALT) == (f"{berg} etentje vrijdag", 1)
    assert pseudonymise("Betaalverzoek Berg van den J etentje", SALT) == (f"Betaalverzoek {berg} etentje", 1)
    assert pseudonymise("Jansen van der J.P. pizza", SALT) == (f"{code_for('J.P. van der Jansen', SALT)} pizza", 1)
    assert pseudonymise("Dijk van K zakgeld", SALT) == (f"{code_for('K. van Dijk', SALT)} zakgeld", 1)
    assert person_names("Berg van den J etentje vrijdag") == ["Berg van den J"]


@pytest.mark.parametrize(
    ("line", "reversed_name", "forward_name"),
    [
        ("DIJK VAN J ETENTJE", "DIJK VAN J", "J ETENTJE"),
        ("Vries de J Etentje vrijdag", "Vries de J", "J Etentje"),
        ("Tikkie van J. Jansen", "Tikkie van J.", "J. Jansen"),
        ("Huur van J. Jansen", "Huur van J.", "J. Jansen"),
        ("Virement de M. Dupont", "Virement de M.", "M. Dupont"),
        ("SEPA OVERBOEKING VAN J JANSEN NL12INGB", "OVERBOEKING VAN J", "J JANSEN"),
        ("BERG VAN DEN J ETENTJE", "BERG VAN DEN J", "J ETENTJE"),
        ("Berg van den J. Etentje", "Berg van den J.", "J. Etentje"),
        ("Termijn van de C. Bakker", "Termijn van de C.", "C. Bakker"),
        ("Afschrift van der J. de Vries", "Afschrift van der J.", "J. de Vries"),
        ("TIKKIE VAN DE J JANSEN", "TIKKIE VAN DE J", "J JANSEN"),
        ("Betaling van de J. Jansen", "Betaling van de J.", "J. Jansen"),
        ("BIJDRAGE VAN DE J JANSEN", "BIJDRAGE VAN DE J", "J JANSEN"),
        ("Overboeking van de M. Bakker", "Overboeking van de M.", "M. Bakker"),
        ("Bijdrage van den A. Smit", "Bijdrage van den A.", "A. Smit"),
    ],
)
def test_a_particle_before_initials_that_start_a_name_codes_each_reading_on_its_own(
    line: str, reversed_name: str, forward_name: str
) -> None:
    """"van" and "de" are also "from": "Tikkie van J. Jansen" is J. Jansen, "DIJK VAN J ETENTJE" is
    J. van Dijk, and nothing in the shape tells the two apart. The name after the particle keeps the
    code it has on every other line; the word in front gets the code of the other reading. Neither
    surname leaves, and the word in front is no name of its own for the tester export."""
    front = reversed_name.split()[0]
    expected = line.replace(forward_name, code_for(forward_name, SALT))
    expected = expected.replace(front, code_for(reversed_name, SALT), 1)
    coded, n = pseudonymise(line, SALT)
    assert (coded, n) == (expected, 2)
    assert not set(surnames(reversed_name) + surnames(forward_name)) & set(surnames(coded))
    assert person_names(line) == [forward_name]


def test_a_person_keeps_one_code_whatever_stands_before_the_particle() -> None:
    """One row as the model reads it: the counterparty and the description name the same person."""
    jansen = pseudonymise("J. Jansen", SALT)[0]
    for line in ("Huur van J. Jansen", "Etentje van J Jansen", "SEPA OVERBOEKING VAN J JANSEN NL12INGB"):
        assert jansen in pseudonymise(line, SALT)[0], line


def test_initials_and_a_surname_on_both_sides_of_a_particle_are_two_names() -> None:
    line = "J. Berg van den M. Klap"
    assert pseudonymise(line, SALT) == (f"{code_for('J. Berg', SALT)} van den {code_for('M. Klap', SALT)}", 2)
    assert person_names(line) == ["J. Berg", "M. Klap"]


def test_a_name_with_a_letter_outside_a_to_z_is_coded() -> None:
    """The issue's comment: "J. Müller", "Ö. Yılmaz", "J. Østergaard" left as written, and a
    double name kept the part after its first letter outside A to Z."""
    for name in ("J. Müller", "Ö. Yılmaz", "J. Østergaard", "Müller J."):
        coded, n = pseudonymise(name, SALT)
        assert n == 1 and coded.startswith("PERSON-"), name
    assert pseudonymise("Müller J.", SALT)[0] == pseudonymise("J. Müller", SALT)[0]
    assert pseudonymise("Tikkie Ö. Yılmaz etentje", SALT)[0] == f"Tikkie {code_for('Ö. Yılmaz', SALT)} etentje"
    coded, n = pseudonymise("J. Jansen-Müller", SALT)
    assert n == 1 and "Müller" not in coded and "Jansen" not in coded, coded
    assert canonical("J. Müller") == canonical("MÜLLER J") == "müller|j"
    assert surnames("Ö. Yılmaz") == ["yılmaz"]


def test_a_name_in_a_to_z_keeps_the_code_it_had() -> None:
    """The letters a name is read in grew; a name in A to Z reduces exactly as it did, so the same
    person keeps the code the model saw before. The two codes were measured on the code before."""
    assert code_for("J. van den Berg", "s") == code_for("BERG VAN DEN J", "s") == "PERSON-154F7E"
    assert code_for("Streppel-Loing T.M.F.", "s") == "PERSON-01CBCD"
    assert canonical("Mw M. van der Klap") == "klap|m"


@pytest.mark.parametrize(
    "line",
    [
        "TOPGESCHENKEN NEDERLAND B.",
        "Coolblue B.V.",
        "Coolblue B.V. bestelling",
        "J. Jansen B.V.",
        "Bakkerij De Vries",
        "Bakkerij van der Berg",
        "ATTENT WONEN WELZI",
        "Hotel de L'Europe",
        "Café de Paris",
        "Müller GmbH",
        "Zürich Versicherung",
        "Dijk van J, B.V.",
    ],
)
def test_what_is_no_person_stays_readable(line: str) -> None:
    """A company, a shop or a place: no initial standing alone where a name would have one, or a
    legal form where the initials or directly behind the name stand."""
    assert pseudonymise(line, SALT) == (line, 0)
    assert person_names(line) == []


def test_each_name_in_a_line_is_coded_whichever_order_the_bank_wrote_it_in() -> None:
    coded, n = pseudonymise("M. Klap en Berg van den J etentje", SALT)
    assert n == 2
    assert coded == f"{code_for('M. Klap', SALT)} en {code_for('J. van den Berg', SALT)} etentje"
    assert person_names("M. Klap en Berg van den J etentje") == ["M. Klap", "Berg van den J"]


def test_a_long_run_of_hyphenated_capitals_is_read_in_time() -> None:
    """The payer writes the description (#24). The surname before a tussenvoegsel is tried at every
    word, and a surname that could start again after every hyphen took 13 seconds on this line.

    CPU time, so a busy box does not count, against a bound far from both sides: this reads the
    line in a few milliseconds; a surname that can start after a hyphen took 46 to 72 s (measured on
    16 October 2026)."""
    line = "A-" * 1_000

    def _run() -> float:
        start = time.process_time()
        assert pseudonymise(line, SALT) == (line, 0)
        return time.process_time() - start

    assert min(_run() for _ in range(3)) < 5.0


def test_a_line_of_many_names_is_read_in_time() -> None:
    """Each reversed name and the name after it is checked against what is already coded; asking
    every earlier name took 2.4 seconds on 5,000 of these, a mask of what is taken under 0.1.

    CPU time, so a busy box does not count, against a bound far from both sides: the line repeats
    its two names 16,000 times, which the mask reads in under a second and asking every earlier
    name made quadratic (on 16 October 2026: 18 s for 12,000 repeats, two minutes for 20,000)."""
    line = "Abc van C Ddd " * 16_000
    start = time.process_time()
    assert pseudonymise(line, SALT)[1] == 32_000
    assert time.process_time() - start < 5.0


def _nfd(text: str) -> str:
    return unicodedata.normalize("NFD", text)


@pytest.mark.parametrize("name", ["J. Müller", "Ö. Yılmaz", "Mw A. Çelik", "E. Brontë"])
def test_a_name_in_decomposed_unicode_gets_the_code_of_its_composed_form(name: str) -> None:
    """A Mac or a bank's export can write "ü" as "u" and a combining diaeresis (#2105)."""
    decomposed = f"Betaling {_nfd(name)} huur"
    assert decomposed != f"Betaling {name} huur", "the case must really be decomposed"

    assert pseudonymise(decomposed, SALT) == pseudonymise(f"Betaling {name} huur", SALT)
    assert pseudonymise(decomposed, SALT)[1] == 1
    assert person_names(decomposed) == person_names(f"Betaling {name} huur") != []


def test_the_issue_s_own_name_in_decomposed_unicode_is_coded() -> None:
    assert pseudonymise(_nfd("J. Müller"), SALT) == (code_for("J. Müller", SALT), 1)


@pytest.mark.parametrize("name", ["J. Müller", "Brontë, E.", "Mw A. Çelik"])
def test_a_name_with_initials_in_decomposed_unicode_is_one_as_its_composed_form(name: str) -> None:
    """`is_name_with_initials` read the line as written while its siblings read it in NFC (#2149):
    decomposed, "J. Müller" was no name, and the shop lookup gave its row no surname."""
    assert _nfd(name) != name, "the case must really be decomposed"

    assert is_name_with_initials(_nfd(name)) is is_name_with_initials(name) is True
    assert person_surname(_nfd(name)) == person_surname(name) is not None


def test_a_business_word_reads_the_same_in_either_form() -> None:
    """Decomposed, a combining mark before a trade word is a word boundary the composed letter is not."""
    line = "Caféshop Jansen"

    assert is_business(_nfd(line)) == is_business(line) is False
