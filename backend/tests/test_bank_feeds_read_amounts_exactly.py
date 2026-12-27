"""The bank feeds read an amount's text into a `Decimal`, and hand on the float they did (#1848,
step 4 of plan #1811).

Enable Banking's transaction amount (`sync_service._amount_of`, which reads SimpleFIN's rows too),
its balances (`sync_extractors`: the balances answer, the account details and the running balance
on a transaction) and CoinGecko's prices (`crypto_service`) were read with `float()`. Each is read
into a `Decimal` through the money core now (`decimal_from_json`; CoinGecko's answer is parsed with
`parse_float=Decimal`), and the code after it, which ADR-0003 still governs, gets one float through
`to_float_for_unconverted`.

EXACT: on amounts no float holds exactly, the reader's `Decimal` equals the text's value. PARITY:
the float handed on is the one handed on before; the tables were written by running the readers of
the tree before #1848 on each input, and they are compared by `repr`, so the same double, -0.0
included.

WHAT CHANGED ON PURPOSE, apart. A balance the bank wrote as NaN, as infinity or as a figure past
what a float holds ("1e999") was taken as that figure, a NaN or an infinite balance, where a
transaction amount of the same kind was already refused (#1776). A balance is refused the same way
now, and the next balance in the answer is taken. So is a price CoinGecko writes that way: the
rates the table holds stay. And `float()`'s own additions are refused: `True` read as 1.0, "1_000"
as a thousand, and the digits of another script.
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal

import httpx
import pytest

from app.services import crypto_service, sync_extractors, sync_service


def _outcome(read: Callable[[], object]) -> str:
    try:
        return repr(read())
    except Exception as exc:  # noqa: BLE001 — the table names the exception's class
        return type(exc).__name__


EXACT = ["0.1", "0.2", "0.30", "1.005", "2.675", "1234567.89", "-0.01", "99999999.99", "12345678901234567.89"]

# ── A transaction's amount (Enable Banking and SimpleFIN) ────────────────────────────────────────

# The figure → `_amount_of` of it nested in `transaction_amount` (USD) and flat beside `currency`
# (GBP), as the tree before #1848 read it.
AMOUNT_OF: list[tuple[object, str, str]] = [
    ("0.1", "(0.1, 'USD')", "(0.1, 'GBP')"),
    ("0.2", "(0.2, 'USD')", "(0.2, 'GBP')"),
    ("0.30", "(0.3, 'USD')", "(0.3, 'GBP')"),
    ("1.005", "(1.005, 'USD')", "(1.005, 'GBP')"),
    ("2.675", "(2.675, 'USD')", "(2.675, 'GBP')"),
    ("1234567.89", "(1234567.89, 'USD')", "(1234567.89, 'GBP')"),
    ("-0.01", "(-0.01, 'USD')", "(-0.01, 'GBP')"),
    ("99999999.99", "(99999999.99, 'USD')", "(99999999.99, 'GBP')"),
    (" 12.50 ", "(12.5, 'USD')", "(12.5, 'GBP')"),
    (".5", "(0.5, 'USD')", "(0.5, 'GBP')"),
    ("5.", "(5.0, 'USD')", "(5.0, 'GBP')"),
    ("+7", "(7.0, 'USD')", "(7.0, 'GBP')"),
    ("-0", "(-0.0, 'USD')", "(-0.0, 'GBP')"),
    ("1e5", "(100000.0, 'USD')", "(100000.0, 'GBP')"),
    ("1,234.56", "None", "None"),
    ("12.30-", "None", "None"),
    ("abc", "None", "None"),
    ("", "None", "None"),
    ("nan", "None", "None"),
    ("NaN", "None", "None"),
    ("inf", "None", "None"),
    ("-Infinity", "None", "None"),
    ("1e999", "None", "None"),
    ("9" * 400, "None", "None"),
    (12, "(12.0, 'USD')", "(12.0, 'GBP')"),
    (-7, "(-7.0, 'USD')", "(-7.0, 'GBP')"),
    (0.1, "(0.1, 'USD')", "(0.1, 'GBP')"),
    (12.5, "(12.5, 'USD')", "(12.5, 'GBP')"),
    (1e16, "(1e+16, 'USD')", "(1e+16, 'GBP')"),
    (float("nan"), "None", "None"),
    (float("inf"), "None", "None"),
    (None, "None", "None"),
    ([], "None", "None"),
    ({}, "None", "None"),
]
#: What `float()` read and the exact reader refuses: the row is one without a readable amount.
AMOUNT_OF_NARROWED: list[object] = ["1_000", "١٢", True, False]


@pytest.mark.parametrize("text", EXACT)
def test_a_transaction_amount_is_read_exactly(text: str) -> None:
    nested = sync_service._amount_of_exact({"transaction_amount": {"amount": text, "currency": "USD"}})
    flat = sync_service._amount_of_exact({"amount": text, "currency": "GBP"})

    assert nested is not None and flat is not None
    assert type(nested[0]) is Decimal and type(flat[0]) is Decimal
    assert nested == (Decimal(text), "USD")
    assert flat == (Decimal(text), "GBP")


@pytest.mark.parametrize(("figure", "nested", "flat"), AMOUNT_OF)
def test_a_transaction_amount_hands_on_the_float_it_did(figure: object, nested: str, flat: str) -> None:
    assert _outcome(lambda: sync_service._amount_of({"transaction_amount": {"amount": figure, "currency": "USD"}})) == nested
    assert _outcome(lambda: sync_service._amount_of({"amount": figure, "currency": "GBP"})) == flat


@pytest.mark.parametrize(
    ("raw", "before"),
    [
        ({}, "None"),
        ({"transaction_amount": None}, "None"),
        ({"transaction_amount": {}}, "None"),
        ({"transaction_amount": {"currency": "EUR"}}, "None"),
        ({"transaction_amount": {"amount": "1.50"}}, "(1.5, 'EUR')"),
        ({"amount": "3.25"}, "(3.25, 'EUR')"),
        ({"transaction_amount": "", "amount": "4.5"}, "(4.5, 'EUR')"),
    ],
)
def test_a_row_without_an_amount_or_a_currency_reads_as_it_did(raw: dict[str, object], before: str) -> None:
    assert _outcome(lambda: sync_service._amount_of(raw)) == before


@pytest.mark.parametrize("figure", AMOUNT_OF_NARROWED)
def test_a_transaction_amount_only_pythons_float_read_is_unreadable(figure: object) -> None:
    assert sync_service._amount_of({"transaction_amount": {"amount": figure, "currency": "USD"}}) is None
    assert sync_service._amount_of_exact({"amount": figure, "currency": "GBP"}) is None


# ── A balance (Enable Banking) ───────────────────────────────────────────────────────────────────


def _best(figure: object) -> object:
    return sync_extractors._extract_best_balance(
        [{"balance_type": "CLBD", "balance_amount": {"amount": figure, "currency": "EUR"}}]
    )


def _best_bare(figure: object) -> object:
    return sync_extractors._extract_best_balance([{"balance_type": "CLBD", "balance_amount": figure}])


def _running(figure: object) -> object:
    return sync_extractors._extract_balance_from_transactions(
        [{"booking_date": "2026-05-10", "balance_after_transaction": {"amount": figure, "currency": "EUR"}}]
    )


def _details(figure: object) -> object:
    return sync_extractors._extract_balance_from_account_payload({"balance": figure, "currency": "EUR"})


_READERS = (_best, _best_bare, _running, _details)

# The figure → the four balance readers of it, as the tree before #1848 read it. An amount object
# in the balances answer, a bare figure there, the running balance on a transaction, and the bare
# `balance` of the account details (the last two read the currency beside it).
BALANCE: list[tuple[object, str, str, str, str]] = [
    ("0.1", "(0.1, 'EUR')", "(0.1, None)", "(0.1, 'EUR')", "(0.1, 'EUR')"),
    ("0.2", "(0.2, 'EUR')", "(0.2, None)", "(0.2, 'EUR')", "(0.2, 'EUR')"),
    ("0.30", "(0.3, 'EUR')", "(0.3, None)", "(0.3, 'EUR')", "(0.3, 'EUR')"),
    ("1.005", "(1.005, 'EUR')", "(1.005, None)", "(1.005, 'EUR')", "(1.005, 'EUR')"),
    ("2.675", "(2.675, 'EUR')", "(2.675, None)", "(2.675, 'EUR')", "(2.675, 'EUR')"),
    ("1234567.89", "(1234567.89, 'EUR')", "(1234567.89, None)", "(1234567.89, 'EUR')", "(1234567.89, 'EUR')"),
    ("-0.01", "(-0.01, 'EUR')", "(-0.01, None)", "(-0.01, 'EUR')", "(-0.01, 'EUR')"),
    ("99999999.99", "(99999999.99, 'EUR')", "(99999999.99, None)", "(99999999.99, 'EUR')", "(99999999.99, 'EUR')"),
    (" 12.50 ", "(12.5, 'EUR')", "(12.5, None)", "(12.5, 'EUR')", "(12.5, 'EUR')"),
    (".5", "(0.5, 'EUR')", "(0.5, None)", "(0.5, 'EUR')", "(0.5, 'EUR')"),
    ("5.", "(5.0, 'EUR')", "(5.0, None)", "(5.0, 'EUR')", "(5.0, 'EUR')"),
    ("+7", "(7.0, 'EUR')", "(7.0, None)", "(7.0, 'EUR')", "(7.0, 'EUR')"),
    ("-0", "(-0.0, 'EUR')", "(-0.0, None)", "(-0.0, 'EUR')", "(-0.0, 'EUR')"),
    ("1e5", "(100000.0, 'EUR')", "(100000.0, None)", "(100000.0, 'EUR')", "(100000.0, 'EUR')"),
    ("1,234.56", "None", "None", "None", "None"),
    ("12.30-", "None", "None", "None", "None"),
    ("abc", "None", "None", "None", "None"),
    ("", "None", "None", "None", "None"),
    (12, "(12.0, 'EUR')", "(12.0, None)", "(12.0, 'EUR')", "(12.0, 'EUR')"),
    (-7, "(-7.0, 'EUR')", "(-7.0, None)", "(-7.0, 'EUR')", "(-7.0, 'EUR')"),
    (0.1, "(0.1, 'EUR')", "(0.1, None)", "(0.1, 'EUR')", "(0.1, 'EUR')"),
    (12.5, "(12.5, 'EUR')", "(12.5, None)", "(12.5, 'EUR')", "(12.5, 'EUR')"),
    (1e16, "(1e+16, 'EUR')", "(1e+16, None)", "(1e+16, 'EUR')", "(1e+16, 'EUR')"),
    (None, "None", "None", "None", "None"),
    ([], "None", "None", "None", "None"),
    ({}, "None", "None", "None", "None"),
]
#: Taken before as a NaN or an infinite balance (or as `float()`'s reading of it), refused now by
#: all four readers.
BALANCE_REFUSED_NOW: list[object] = [
    "nan", "NaN", "inf", "-Infinity", "1e999", "9" * 400, float("nan"), float("inf"),
    "1_000", "١٢", True,
]


@pytest.mark.parametrize("text", EXACT)
def test_a_balance_is_read_exactly(text: str) -> None:
    assert sync_extractors._balance_figure_exact({"amount": text, "currency": "EUR"}) == (Decimal(text), "EUR")
    assert sync_extractors._balance_figure_exact(text) == (Decimal(text), None)
    exact = sync_extractors._balance_figure_exact({"amount": text, "currency": "EUR"})
    assert exact is not None and type(exact[0]) is Decimal


@pytest.mark.parametrize(("figure", "in_object", "bare", "running", "details"), BALANCE)
def test_a_balance_hands_on_the_float_it_did(
    figure: object, in_object: str, bare: str, running: str, details: str
) -> None:
    for reader, was in zip(_READERS, (in_object, bare, running, details), strict=True):
        assert _outcome(lambda r=reader: r(figure)) == was, reader.__name__


@pytest.mark.parametrize("figure", BALANCE_REFUSED_NOW)
def test_a_balance_that_is_no_finite_written_number_is_no_balance(figure: object) -> None:
    for reader in _READERS:
        assert reader(figure) is None, reader.__name__


@pytest.mark.parametrize("figure", ["nan", "inf", "1e999", "abc", "1_000"])
def test_the_next_balance_in_the_answer_stands_in_for_one_that_does_not_read(figure: str) -> None:
    """The booked balance ranks first; one that does not read yields to the available one, as a
    balance that was no number at all already did."""
    parsed = sync_extractors._extract_best_balance(
        [
            {"balance_type": "CLBD", "balance_amount": {"amount": figure, "currency": "EUR"}},
            {"balance_type": "ITAV", "balance_amount": {"amount": "20.00", "currency": "EUR"}},
        ]
    )

    assert parsed == (20.0, "EUR")


def test_the_details_balance_is_read_as_a_bare_figure_as_before() -> None:
    """An object under `balance` is no figure there; the nested balances are read instead."""
    parsed = sync_extractors._extract_balance_from_account_payload(
        {
            "balance": {"amount": "5.00"},
            "balances": [{"balance_type": "CLBD", "balance_amount": {"amount": "7.25", "currency": "USD"}}],
        }
    )

    assert parsed == (7.25, "USD")


# ── CoinGecko's prices ───────────────────────────────────────────────────────────────────────────


def _coingecko_answers(monkeypatch: pytest.MonkeyPatch, body: str) -> None:
    real_client = httpx.AsyncClient

    def _answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=body, headers={"content-type": "application/json"})

    monkeypatch.setattr(
        crypto_service.httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(_answer), **kwargs),
    )


@pytest.mark.asyncio
async def test_a_price_is_read_as_the_answer_writes_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """A price is a rate: kept as the answer's own digits, with no float between the two."""
    _coingecko_answers(monkeypatch, '{"bitcoin": {"eur": 58234.123456789012345}, "ethereum": {"eur": 0.1}}')
    read: list[dict[str, Decimal]] = []
    prices = crypto_service._coingecko_prices
    monkeypatch.setattr(crypto_service, "_coingecko_prices", lambda data: read.append(prices(data)) or read[-1])

    rates = await crypto_service._fetch_coingecko_rates()

    assert read == [{"BTC": Decimal("58234.123456789012345"), "ETH": Decimal("0.1")}]
    assert all(type(price) is Decimal for price in read[0].values())
    assert rates == read[0]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("body", "before"),
    [
        ('{"bitcoin": {"eur": 58234.12}, "ethereum": {"eur": 2345.67}}', {"BTC": "58234.12", "ETH": "2345.67"}),
        ('{"bitcoin": {"eur": 58234}, "ethereum": {"eur": "0.30"}}', {"BTC": "58234.0", "ETH": "0.3"}),
        ('{"bitcoin": {"eur": 1.005}}', {"BTC": "1.005"}),
        ('{"ethereum": {"eur": 2.675}}', {"ETH": "2.675"}),
        ("{}", {}),
        ('{"bitcoin": {"usd": 1}}', {}),
        ('{"bitcoin": {"eur": "abc"}}', {}),
    ],
)
async def test_the_rates_stored_are_the_floats_they_were(
    monkeypatch: pytest.MonkeyPatch, body: str, before: dict[str, str]
) -> None:
    """The prices are handed on exactly (#1849) and stored as the floats the column held before."""
    _coingecko_answers(monkeypatch, body)

    rates = await crypto_service._fetch_coingecko_rates()

    assert all(type(price) is Decimal for price in rates.values())
    assert {code: repr(float(rate)) for code, rate in rates.items()} == before


@pytest.mark.asyncio
@pytest.mark.parametrize("price", ["NaN", "Infinity", "1e999"])
async def test_a_price_that_is_no_finite_number_keeps_the_rates_the_table_holds(
    monkeypatch: pytest.MonkeyPatch, price: str
) -> None:
    """A NaN or an infinite price was handed on and stored; the fetch answers nothing now, which
    keeps the stored rates, as any other price it cannot read does."""
    _coingecko_answers(monkeypatch, f'{{"bitcoin": {{"eur": {price}}}, "ethereum": {{"eur": 2345.67}}}}')

    assert await crypto_service._fetch_coingecko_rates() == {}
