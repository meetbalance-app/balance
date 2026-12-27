"""The journal redacts an amount beside any sign the app's currencies are written with (#1916).

WHAT THIS PINS. The filter knew an amount beside a currency only by the ECB's codes and four signs,
`€ $ £ ¥`. A figure written the way its own country writes it came through as written:
`1.234,56 kr`, `kr 1.234,56`, `12,34 zł`, `Kč 120`, `₹1,234`, `₩12000`, `₺45,00`, `₪12.00`.
Enable Banking brings Scandinavian, Polish and Czech accounts in, and the frontend writes every
currency with its narrow sign in the installation's locale.

The signs are the ones Intl (CLDR) writes for the currencies the app holds a rate for, in the
languages the app ships and in each currency's own country, plus the abbreviations their countries
still write (`TL`, `Rs`). A sign may stand before the number or after it.

Each line also carries a count, and the count must come back: the filter is targeted, the counts are
the diagnostic signal.

A number grouped with spaces or apostrophes (`1 234,56 kr`, `CHF 1'234.56`), a negative rand or leu
glued to its minus (`R-1234.56`), a capital `Kr` and the Unicode minus sign went through in part
until #2105: the last tests pin them, a key's amount (`amount −45.00`) included.
"""

from __future__ import annotations

import time

import pytest

from app.core.redaction import redact_sensitive_text

_MARK = "[AMOUNT_REDACTED]"

# The issue's own list: name -> (the line, the amount in it).
_LISTED: dict[str, tuple[str, str]] = {
    "kr-after": ("retry 2 of 3: booked 1.234,56 kr", "1.234,56"),
    "kr-before": ("retry 2 of 3: booked kr 1.234,56", "1.234,56"),
    "zł-after": ("4 rows, first 12,34 zł", "12,34"),
    "Kč-before": ("4 rows, first Kč 120", "120"),
    "₹-before": ("4 rows, first ₹1,234", "1,234"),
    "₩-before": ("4 rows, first ₩12000", "12000"),
    "₺-before": ("4 rows, first ₺45,00", "45,00"),
    "₪-before": ("4 rows, first ₪12.00", "12.00"),
}


# Parametrized by name and looked up inside, so a failure names the form and never prints a figure.
@pytest.mark.parametrize("form", list(_LISTED))
def test_each_listed_spelling_is_redacted_and_the_count_beside_it_stays(form: str) -> None:
    line, amount = _LISTED[form]
    redacted = redact_sensitive_text(line)

    only_the_amount_went = redacted == line.replace(amount, _MARK)
    assert only_the_amount_went, "the amount came back, or the count beside it went"
    assert redact_sensitive_text(redacted) == redacted, "a second pass changes nothing"


# Every other sign and abbreviation: the sign -> the currency it stands for.
_SIGNS: dict[str, str] = {
    "kr.": "DKK, ISK", "Dkr": "DKK", "Nkr": "NOK", "NKr": "NOK", "Ikr": "ISK",
    "zl": "PLN", "Ft": "HUF", "lei": "RON", "lej": "RON", "L": "RON", "лв.": "BGN",
    "щ.д.": "USD in Bulgarian", "Rp": "IDR", "RM": "MYR", "R": "ZAR", "R$": "BRL",
    "TL": "TRY", "Rs": "INR", "Rs.": "INR", "￦": "KRW, full width", "NIS": "ILS", "₱": "PHP",
    "฿": "THB", "￥": "JPY, full width", "₿": "BTC",
    "US$": "USD", "CA$": "CAD", "AU$": "AUD", "HK$": "HKD", "MX$": "MXN", "NZ$": "NZD",
    "JP¥": "JPY", "CN¥": "CNY", "UK£": "GBP",
    # The listed ones in the other position.
    "kr": "SEK, NOK, DKK, ISK", "zł": "PLN", "Kč": "CZK", "₹": "INR", "₩": "KRW", "₺": "TRY",
    "₪": "ILS",
}


@pytest.mark.parametrize("side", ["before", "after"])
@pytest.mark.parametrize("sign", list(_SIGNS))
def test_every_sign_is_read_before_and_after_the_number(sign: str, side: str) -> None:
    amount = "-1.234,56"
    money = f"{sign} {amount}" if side == "before" else f"{amount} {sign}"
    line = f"retry 2 of 3: {money} on 4 rows"
    redacted = redact_sensitive_text(line)

    only_the_amount_went = redacted == line.replace(amount, _MARK)
    assert only_the_amount_went, "the amount came back, or the count beside it went"


def test_the_shekel_after_the_number_with_its_right_to_left_mark() -> None:
    """Hebrew writes the sign after the number with a right-to-left mark before it, as Intl does."""
    line = "4 rows, first 1,234.56 \N{RIGHT-TO-LEFT MARK}₪"

    assert redact_sensitive_text(line) == f"4 rows, first {_MARK} \N{RIGHT-TO-LEFT MARK}₪"


def test_words_and_ids_beside_a_number_that_are_no_sign_stay() -> None:
    """A sign glued to a word, a word that only starts like one, and a letter glued to a digit."""
    line = (
        "uploaded 3 files to the R2 bucket, L2 cache hit 12 times, 7 kroner rows, 2 Rpm, "
        "over TLS 1.3 with RS256, rm 3 old files, 5 lines"
    )

    assert redact_sensitive_text(line) == line


# The forms #2105 found: name -> (the line, the amount in it). Each holds a count that must stay.
_GROUPED: dict[str, tuple[str, str]] = {
    "space-kr": ("retry 2 of 3: booked 1 234,56 kr", "1 234,56"),
    "apostrophe-CHF": ("retry 2 of 3: booked CHF 1'234.56", "1'234.56"),
    "right-quote-CHF": ("retry 2 of 3: booked CHF 1\N{RIGHT SINGLE QUOTATION MARK}234.56", "1\N{RIGHT SINGLE QUOTATION MARK}234.56"),
    "space-Kč": ("retry 2 of 3: booked Kč 1 234", "1 234"),
    "space-€": ("retry 2 of 3: booked 1 234,56 €", "1 234,56"),
    "space-PLN-millions": ("retry 2 of 3: booked 1 234 567,89 PLN", "1 234 567,89"),
    "negative-rand": ("retry 2 of 3: booked R-1234.56", "-1234.56"),
    "negative-leu": ("retry 2 of 3: booked L-1234,56", "-1234,56"),
    "negative-rand-unicode-minus": ("retry 2 of 3: booked R\N{MINUS SIGN}1234.56", "\N{MINUS SIGN}1234.56"),
    "capital-Kr-before": ("retry 2 of 3: booked Kr 12.34", "12.34"),
    "capital-Kr-after": ("retry 2 of 3: booked 12.34 Kr", "12.34"),
    "unicode-minus-€-before": ("retry 2 of 3: booked € \N{MINUS SIGN}12,50", "\N{MINUS SIGN}12,50"),
    "unicode-minus-kr-after": ("retry 2 of 3: booked \N{MINUS SIGN}1 234,56 kr", "\N{MINUS SIGN}1 234,56"),
    "unicode-minus-EUR-before": ("retry 2 of 3: booked EUR \N{MINUS SIGN}12.50", "\N{MINUS SIGN}12.50"),
    "unicode-minus-amount-key": ("retry 2 of 3: amount \N{MINUS SIGN}45.00", "\N{MINUS SIGN}45.00"),
    "space-balance-key": ("retry 2 of 3: balance=1 234,56", "1 234,56"),
    "space-amount-json": ('retry 2 of 3: {"amount":"1 234,56"}', "1 234,56"),
}


@pytest.mark.parametrize("form", list(_GROUPED))
def test_a_grouped_or_signed_amount_goes_whole_and_the_count_stays(form: str) -> None:
    line, amount = _GROUPED[form]
    redacted = redact_sensitive_text(line)

    only_the_amount_went = redacted == line.replace(amount, _MARK)
    assert only_the_amount_went, "part of the amount or its sign came back, or the count went"
    assert redact_sensitive_text(redacted) == redacted, "a second pass changes nothing"


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("booked 1\N{NO-BREAK SPACE}234,56\N{NO-BREAK SPACE}kr", f"booked {_MARK} kr"),
        ("booked Kč\N{NARROW NO-BREAK SPACE}1\N{NARROW NO-BREAK SPACE}234", f"booked Kč {_MARK}"),
        ("booked 1\N{NARROW NO-BREAK SPACE}234,56\N{NO-BREAK SPACE}€", f"booked {_MARK} €"),
    ],
)
def test_an_amount_grouped_with_a_no_break_space_goes_whole(line: str, expected: str) -> None:
    """Intl groups with a no-break or narrow no-break space; the line is read with plain spaces."""
    assert redact_sensitive_text(line) == expected


def test_a_count_after_a_comma_and_a_space_is_no_group() -> None:
    """A group separator stands between digits: `12, 345 rows` is an amount and then a count."""
    line = "first €12, 345 rows"

    assert redact_sensitive_text(line) == f"first €{_MARK} 345 rows"


def test_a_long_run_of_grouped_digits_is_read_in_time() -> None:
    """A group joins the number before it at most six times. Unbounded, every group of `1 234 234 …`
    began a scan to the end of the run: 5,000 groups took seconds, 20,000 took minutes.

    CPU time, so a busy box does not count, against a bound far from both sides: the bounded
    pattern reads this line in a quarter of a second at most, the unbounded one took 25 to 31 s (measured on
    16 October 2026)."""
    line = "1" + " 234" * 5_000
    start = time.process_time()
    redact_sensitive_text(line)
    assert time.process_time() - start < 5.0


# The forms #2154 found: name -> (the line, what the filter must make of it). A rand after a
# right-to-left mark, an amount after a count and its currency, and a plus or minus at either side
# of the currency each kept the amount or its direction.
_SIGNED: dict[str, tuple[str, str]] = {
    "rand-after-a-right-to-left-mark": (
        "first 12.34 \N{RIGHT-TO-LEFT MARK}R", f"first {_MARK} \N{RIGHT-TO-LEFT MARK}R"
    ),
    "count-currency-amount": ("first 3 Kč 120", f"first {_MARK} Kč {_MARK}"),
    "minus-before-the-sign": ("booked -€1,234.56", f"booked €{_MARK}"),
    "plus-after-the-sign": ("booked € +1.234,56", f"booked € {_MARK}"),
    "plus-glued-to-a-code": ("booked CHF+1'234.56", f"booked CHF{_MARK}"),
    "plus-glued-to-a-rand": ("booked R+1'234.56", f"booked R{_MARK}"),
    "plus-before-a-number-and-its-sign": ("booked +1.234,56 €", f"booked {_MARK} €"),
    "minus-before-a-lettered-sign": ("booked -US$1,234.56", f"booked US${_MARK}"),
    "unicode-minus-before-a-code": ("booked \N{MINUS SIGN}EUR 12.50", f"booked EUR {_MARK}"),
    # The other order of the count's line: reading only the currency before the number, as the
    # triage proposed, would leave this amount whole. Between two numbers both go.
    "amount-currency-count": ("booked 1.234,56 kr 3 times", f"booked {_MARK} kr {_MARK} times"),
}


@pytest.mark.parametrize("form", list(_SIGNED))
def test_a_signed_amount_or_one_beside_a_count_goes_with_its_sign(form: str) -> None:
    line, expected = _SIGNED[form]
    redacted = redact_sensitive_text(line)

    came_out_as_expected = redacted == expected
    assert came_out_as_expected, "a digit of the amount or its sign came back, or a count stayed"
    assert redact_sensitive_text(redacted) == redacted, "a second pass changes nothing"


# As Intl writes them (Node 24, ICU 77), each in a language the app ships or the currency's own
# country: a plus sign shown always, a minus before the sign, a right-to-left rand.
_INTL: dict[str, str] = {
    "de-CH CHF code, plus": "CHF+1'234.56",
    "de-CH ZAR narrow, plus": "R+1'234.56",
    "de-CH EUR, plus": "EUR+1'234.56",
    "nl EUR, plus": "€\N{NO-BREAK SPACE}+1.234,56",
    "nl DKK narrow, plus": "kr\N{NO-BREAK SPACE}+1.234,56",
    "en EUR, minus": "-€1,234.56",
    "en EUR, plus": "+€1,234.56",
    "en-GB USD, minus": "-US$1,234.56",
    "en CAD, plus": "+CA$1,234.56",
    "en-GB JPY, minus": "-JP¥1,235",
    "pt USD, minus": "-US$\N{NO-BREAK SPACE}1.234,56",
    "de EUR, plus": "+1.234,56\N{NO-BREAK SPACE}€",
    "pl PLN, plus": "+1234,56\N{NO-BREAK SPACE}zł",
    "hu HUF, plus": "+1235\N{NO-BREAK SPACE}Ft",
    "he-IL ILS, plus": (
        "\N{RIGHT-TO-LEFT MARK}\N{LEFT-TO-RIGHT MARK}+1,234.56\N{NO-BREAK SPACE}"
        "\N{RIGHT-TO-LEFT MARK}₪"
    ),
    "he-IL ZAR narrow": "\N{RIGHT-TO-LEFT MARK}1,234.56\N{NO-BREAK SPACE}\N{RIGHT-TO-LEFT MARK}R",
    "he-IL ZAR narrow, minus": (
        "\N{RIGHT-TO-LEFT MARK}\N{LEFT-TO-RIGHT MARK}-1,234.56\N{NO-BREAK SPACE}"
        "\N{RIGHT-TO-LEFT MARK}R"
    ),
}


@pytest.mark.parametrize("form", list(_INTL))
def test_an_intl_amount_leaves_no_digit_and_no_sign(form: str) -> None:
    redacted = redact_sensitive_text(f"booked {_INTL[form]}")

    marked = _MARK in redacted
    leaked = any(ch.isdigit() or ch in "+-\N{MINUS SIGN}" for ch in redacted)
    assert marked and not leaked, "a digit of the amount or its sign came back"
