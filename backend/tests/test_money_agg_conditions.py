"""The per-category and the grouped totals, condition by condition — issue #1745.

`test_money_agg.py` holds what the helpers are for: converted per currency and split-aware. The
nightly mutation run of 28 September 2026 left fifteen mutants of them alive. Behind the category
totals: an uncategorised row beside an excluded category, a split whose first part is excluded, the
months of `category_totals_in_base_by_month` kept apart and in magnitudes when asked, and the order
the totals come back in. In `grouped_in_base`: two payees kept apart when their names are merged by
case.
Each gets the rows that need it here, and runs with EUR and with USD as the base (#1849).

THE EXACT FUNCTIONS OF #1849, from its own mutation run (30 September 2026, 542 mutants of the
module): the coin prices and the left-out categories they pass on, their defaults and an empty
answer, a row without a currency code, and the refusal of a column without a whole-minor-unit twin.

Five of the fifteen change nothing the functions return, so no test here reads them:
  * `kv[0] or "XXXX"` for `kv[0] or ""` in the category sort key: the second term only ranks the
    keys the first term ties, and the one key it rewrites, uncategorised, is the only key whose
    first term is True;
  * the sum's column label in `grouped_in_base` as `None`, `"XXsXX"` or
    `"S"`: its rows are read by position, never by name;
  * `"XX XX"` for `" "` joining a label's words into its merge key: every spelling of one name is
    split and joined the same way, so the same spellings share a key.
One more is left alive on purpose: `>=` for `>` where two spellings of one payee tie. Which of the
two is named then follows the order the grouped rows arrive in, which no `ORDER BY` states; a test
would pin the engine's order, not a rule.
"""
from __future__ import annotations

import math
from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from typing import TypeVar

import pytest
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.models.account import Account
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services import fx, money_agg
from tests.conftest import USD_RATE, BaseCurrency

pytestmark = pytest.mark.asyncio

_K = TypeVar("_K")


def _ns(figures: Mapping[_K, Money | None]) -> dict[_K, float]:
    """Exact figures as numbers to hold to `pytest.approx`; NaN where one is withheld."""
    return {key: math.nan if figure is None else float(figure.amount) for key, figure in figures.items()}


def _nss(by_month: Mapping[str, Mapping[_K, Money | None]]) -> dict[str, dict[_K, float]]:
    return {month: _ns(figures) for month, figures in by_month.items()}


def _txn(
    tid: str,
    amount: float,
    category_id: str | None,
    *,
    day: date = date(2026, 6, 5),
    splits: list[dict] | None = None,
    name: str = "Shop",
    currency: str = "EUR",
) -> Transaction:
    row = Transaction(
        id=tid, account_id=None, booking_date=day, value_date=day, amount=amount,
        currency=currency, category_id=category_id, counterparty_name=name,
        is_internal_transfer=False,
    )
    # Only a split sets the column: `splits=None` stores a JSON null, which `splits IS NULL` does
    # not match, and every row would take the split path instead of the grouped one.
    if splits is not None:
        row.splits = splits
    return row


async def _categories(db: AsyncSession, *ids: str) -> None:
    db.add_all(Category(id=cid, name=cid) for cid in ids)
    await db.flush()


async def test_an_uncategorised_row_still_counts_beside_an_excluded_category(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """A category left out leaves out its own rows: `NOT IN` is not true of a row without a
    category, so the clause asks for those by name."""
    await _categories(db_session, "c_food", "c_out")
    db_session.add_all([
        _txn("u1", -40.0, None),
        _txn("o1", -10.0, "c_out"),
        _txn("f1", -20.0, "c_food"),
    ])
    await db_session.commit()

    totals = _ns(await money_agg.category_totals_in_base(
        db_session, [], *base_currency.conversion, excluded_category_ids={"c_out"}
    ))

    assert totals == {
        "c_food": pytest.approx(base_currency.of(-20.0)),
        None: pytest.approx(base_currency.of(-40.0)),
    }


async def test_an_excluded_part_leaves_out_only_itself(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """A split's part in an excluded category counts nowhere; the parts after it still count."""
    await _categories(db_session, "c_food", "c_out")
    db_session.add(
        _txn(
            "s1", -100.0, "c_food",
            splits=[
                {"category_id": "c_out", "amount": -30.0},
                {"category_id": "c_food", "amount": -70.0},
            ],
        )
    )
    await db_session.commit()

    totals = _ns(await money_agg.category_totals_in_base(
        db_session, [], *base_currency.conversion, excluded_category_ids={"c_out"}
    ))

    assert totals == {"c_food": pytest.approx(base_currency.of(-70.0))}


async def test_each_month_keeps_its_own_total(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _categories(db_session, "c_food")
    db_session.add_all([
        _txn("m5", -10.0, "c_food", day=date(2026, 5, 12)),
        _txn("m6", -20.0, "c_food", day=date(2026, 6, 3)),
        _txn("m6b", -5.0, "c_food", day=date(2026, 6, 28)),
    ])
    await db_session.commit()

    by_month = _nss(await money_agg.category_totals_in_base_by_month(db_session, [], *base_currency.conversion))

    assert by_month == {
        "2026-05": {"c_food": pytest.approx(base_currency.of(-10.0))},
        "2026-06": {"c_food": pytest.approx(base_currency.of(-25.0))},
    }


async def test_the_totals_come_back_by_category_id_with_uncategorised_last(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """The order is stated, not the engine's (#514): the grouped rows arrive first, uncategorised
    among them, and a category that only a split part names arrives after them. Its id sorts
    first, and uncategorised goes last."""
    await _categories(db_session, "c_aa", "c_zz")
    db_session.add_all([
        _txn("z1", -5.0, "c_zz"),
        _txn("n1", -3.0, None),
        _txn("s1", -7.0, "c_zz", splits=[{"category_id": "c_aa", "amount": -7.0}]),
    ])
    await db_session.commit()

    totals = _ns(await money_agg.category_totals_in_base(db_session, [], *base_currency.conversion))

    assert list(totals) == ["c_aa", "c_zz", None]
    assert totals == {
        "c_aa": pytest.approx(base_currency.of(-7.0)),
        "c_zz": pytest.approx(base_currency.of(-5.0)),
        None: pytest.approx(base_currency.of(-3.0)),
    }


async def test_the_months_can_be_asked_in_magnitudes(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _categories(db_session, "c_food")
    db_session.add_all([
        _txn("a5", -10.0, "c_food", day=date(2026, 5, 12)),
        _txn("a5r", 4.0, "c_food", day=date(2026, 5, 14)),
    ])
    await db_session.commit()

    by_month = _nss(await money_agg.category_totals_in_base_by_month(
        db_session, [], *base_currency.conversion, absolute=True
    ))

    assert by_month == {"2026-05": {"c_food": pytest.approx(base_currency.of(14.0))}}


async def test_two_payees_stay_two_when_their_spellings_are_merged(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """Merging by case and spacing joins the spellings of one payee, and only those: the larger
    spelling names it."""
    db_session.add_all([
        _txn("p1", -30.0, None, name="Albert Heijn"),
        _txn("p2", -5.0, None, name="ALBERT  HEIJN"),
        _txn("p3", -8.0, None, name="Bakker Zuid"),
    ])
    await db_session.commit()

    grouped = _ns(await money_agg.grouped_in_base(
        db_session, Transaction.counterparty_name, func.abs(Transaction.amount), [],
        *base_currency.conversion, normalize_label=True,
    ))

    assert grouped == {
        "Albert Heijn": pytest.approx(base_currency.of(35.0)),
        "Bakker Zuid": pytest.approx(base_currency.of(8.0)),
    }


# ── The exact functions (#1849) ─────────────────────────────────────────────────
async def test_the_exact_functions_pass_coin_prices_and_left_out_categories_on(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """A coin converts at its price in euros (`fx.load_coin_prices`), half a coin at 50,000 being
    25,000; a left-out category counts nowhere; the month form is signed unless asked otherwise;
    and a selection without rows is an empty answer."""
    await _categories(db_session, "c_food", "c_out")
    db_session.add_all([
        ExchangeRate(currency="USD", rate=USD_RATE, source="ecb"),
        ExchangeRate(currency="BTC", rate=50000.0, source="coingecko"),
        Account(id="a_btc", iban="NL00COIN0000000001", name="Coins", balance=0.25,
                currency="BTC", is_active=True, is_manual=True, is_own_account=True),
        _txn("b1", -0.5, "c_food", currency="BTC", name="Exchange"),
        _txn("o1", -10.0, "c_out"),
    ])
    await db_session.commit()
    base = await fx.get_base_currency(db_session)
    quotes = await fx.load_quotes(db_session)
    prices = await fx.load_coin_prices(db_session)

    def money(eur: float) -> Money:
        return Money(Decimal(repr(base_currency.of(eur))), base_currency.code)

    assert await money_agg.sum_amount_in_base(db_session, [], base, quotes, prices) == money(
        -25010.0
    )
    balances = await money_agg.sum_by_currency_in_base(
        db_session, Account.balance, Account.currency, [], base, quotes, prices
    )
    assert balances == money(12500.0)
    grouped = await money_agg.grouped_in_base(
        db_session, Transaction.counterparty_name, Transaction.amount, [], base, quotes, prices
    )
    assert grouped == {"Exchange": money(-25000.0), "Shop": money(-10.0)}
    totals = await money_agg.category_totals_in_base(
        db_session, [], base, quotes, prices, excluded_category_ids={"c_out"}
    )
    assert totals == {"c_food": money(-25000.0)}
    by_month = await money_agg.category_totals_in_base_by_month(
        db_session, [], base, quotes, prices, excluded_category_ids={"c_out"}
    )
    assert by_month == {"2026-06": {"c_food": money(-25000.0)}}
    nothing = [Transaction.amount > 10**9]
    assert await money_agg.category_totals_in_base(db_session, nothing, base, quotes) == {}


async def test_a_row_without_a_currency_code_is_in_the_base(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """An empty currency code is read as the base, as the float fold read it as the euro it took
    for the base and as the triggers write its twin: never refused, never converted."""
    await _categories(db_session, "c_food")
    db_session.add_all([
        _txn("n1", -12.5, "c_food", currency=""),
        _txn("n2", -7.5, "c_food", currency="", splits=[{"category_id": "c_food", "amount": -7.5}]),
    ])
    await db_session.commit()
    base = await fx.get_base_currency(db_session)
    quotes = await fx.load_quotes(db_session)
    in_base = Money(Decimal("-20"), base_currency.code)

    assert await money_agg.sum_amount_in_base(db_session, [], base, quotes) == in_base
    grouped = await money_agg.grouped_in_base(
        db_session, Transaction.counterparty_name, Transaction.amount, [], base, quotes
    )
    assert grouped == {"Shop": in_base}
    totals = await money_agg.category_totals_in_base(db_session, [], base, quotes)
    assert totals == {"c_food": in_base}


async def test_a_sum_over_a_column_without_a_twin_is_refused(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    with pytest.raises(
        TypeError, match=r"^a money sum reads a column that has a whole-minor-unit twin$"
    ):
        await money_agg.sum_by_currency_in_base(
            db_session, Transaction.booking_date, Transaction.currency, [], "EUR", {}
        )
