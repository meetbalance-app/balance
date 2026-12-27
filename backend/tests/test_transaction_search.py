"""The transaction search's own reading (#1389): a figure as an amount, the words, every place.

`services/transaction_search.py` is what the list, the summary and the export search with. These
pin that reading on its own; `test_transactions_search_list.py` holds the issue's cases on the list
route itself.
"""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.merchant import Merchant, MerchantAlias
from app.models.transaction import Transaction
from app.services.transaction_search import (
    amount_first_order,
    amount_starts,
    parse_amount,
    read_date,
    search_condition,
    search_params,
    search_words,
)


@pytest.mark.parametrize(
    ("typed", "amounts"),
    [
        ("12,50", (12.5,)),
        ("-12,50", (-12.5,)),
        ("€ 12,50", (12.5,)),
        ("€12,50", (12.5,)),
        ("12.50", (12.5,)),
        ("1.234,56", (1234.56,)),
        ("1,234.56", (1234.56,)),
        ("1.250.000", (1250000.0,)),
        ("\N{MINUS SIGN}6,40", (-6.4,)),
        ("12", (12.0,)),
        # The one shape the digits cannot settle. `parseMoney` asks the reader's language; the
        # server does not know it, so a search takes both readings.
        ("1.250", (1250.0, 1.25)),
    ],
)
def test_a_figure_reads_as_the_amounts_it_can_mean(typed: str, amounts: tuple[float, ...]) -> None:
    assert [float(amount) for amount in parse_amount(typed)] == pytest.approx(amounts)


@pytest.mark.parametrize("typed", ["twaalf", "5.000,0O", "12-09-2026", "-", "€", ""])
def test_what_is_not_a_figure_reads_as_no_amount(typed: str) -> None:
    # A letter makes it no figure, as in `parseMoney`: "5.000,0O" is a typo, not 5000.
    assert parse_amount(typed) == ()


@pytest.mark.parametrize(
    ("typed", "ends"),
    [
        ("4", [4, 5, 40, 50, 400, 500]),
        ("45", [45, 46, 450, 460, 4500, 4600]),
        ("-45", [45, 46, 450, 460, 4500, 4600]),
        ("45,", [45, 46]),
        ("45,6", [45.6, 45.7]),
        ("€ 45.6", [45.6, 45.7]),
        # Typed in groups, the whole units go on only by whole groups.
        ("1.234", [1234, 1235, 1234000, 1235000]),
        ("1.234,5", [1234.5, 1234.6]),
        ("0", [0, 1]),
    ],
)
def test_a_figure_being_typed_starts_the_amounts_the_list_prints(
    typed: str, ends: list[float]
) -> None:
    """#1557: "45" starts 45,xx, 450–459,xx, 4.500–4.599,xx; each range with its low end in."""
    found = [float(end) for low_high in amount_starts(typed) for end in low_high]
    assert found[: len(ends)] == pytest.approx(ends)


@pytest.mark.parametrize("typed", ["45,67", "12.50", "1.234.5", "05", "twaalf", "12-09-2026", ""])
def test_a_complete_figure_or_none_starts_nothing(typed: str) -> None:
    # "45,67" has both its decimals: it is that amount, and `parse_amount` finds it.
    assert amount_starts(typed) == ()


@pytest.mark.parametrize(
    ("typed", "when"),
    [
        ("25-09-2026", ("%Y-%m-%d", "2026-09-25")),
        ("25-9-2026", ("%Y-%m-%d", "2026-09-25")),
        ("2026-09-25", ("%Y-%m-%d", "2026-09-25")),
        ("25 september 2026", ("%Y-%m-%d", "2026-09-25")),
        ("sep 25, 2026", ("%Y-%m-%d", "2026-09-25")),
        ("25 sep", ("%m-%d", "09-25")),
        ("sep 2026", ("%Y-%m", "2026-09")),
        ("september 2026", ("%Y-%m", "2026-09")),
        ("september", ("%m", "09")),
        # A short month alone is a word like any other: "mar" starts more words than March.
        ("sep", None),
        ("mei", ("%m", "05")),
        ("mei 2026", ("%Y-%m", "2026-05")),
        ("3 mei", ("%m-%d", "05-03")),
        ("31 sep", None),
        ("25 2026", None),
    ],
)
def test_a_date_reads_as_its_day_or_month(typed: str, when: tuple[str, str] | None) -> None:
    assert read_date(typed.split()) == when


def test_the_words_are_what_whitespace_separates_less_bare_punctuation() -> None:
    assert search_words("albert  heijn") == ["albert", "heijn"]
    assert search_words("€ 12,50") == ["12,50"]
    assert search_words("€") == ["€"]
    assert search_words("   ") == []


def _row(tid: str, **over: object) -> Transaction:
    fields: dict[str, object] = {
        "id": tid,
        "account_id": "acc_find",
        "booking_date": date(2026, 6, 1),
        "amount": -9.99,
        "currency": "EUR",
        "description": "Plain row",
        "counterparty_name": "Nobody",
        "is_manual_override": False,
        "is_internal_transfer": False,
    }
    fields.update(over)
    return Transaction(**fields)


def _account() -> Account:
    return Account(
        id="acc_find",
        iban="NL22ABNA0555000777",
        name="Huishoudpot",
        balance=0.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
    )


async def _found(db: AsyncSession, search: str) -> set[str]:
    params = await search_params(db, search)
    return set((await db.execute(select(Transaction.id).where(search_condition(params)))).scalars())


@pytest.mark.asyncio
async def test_a_word_is_found_in_every_place_the_row_shows_it(db_session: AsyncSession) -> None:
    """Five places a word was not searched at all: the reader's label, the bank's original
    description, the category, the account, and the shop name the list shows."""
    db_session.add(_account())
    shop = Merchant(clean_name="Albert Heijn", category_id="cat_groceries", source="curated")
    db_session.add(shop)
    await db_session.flush()
    db_session.add(
        MerchantAlias(
            merchant_id=shop.id,
            category_id="cat_groceries",
            search_string="ah to go",
            alias_type="name",
            source="curated",
        )
    )
    db_session.add_all(
        [
            _row("t_label", counterparty_label="Mijn kapper"),
            _row("t_original", original_description="Oorspronkelijke regel"),
            _row("t_category", category_id="cat_groceries"),
            _row("t_tags", tags=["vakantie"]),
            _row("t_shop", counterparty_name="AH TO GO 5864 AMSTERDAM"),
            _row("t_plain"),
        ]
    )
    await db_session.commit()

    assert await _found(db_session, "kapper") == {"t_label"}
    assert await _found(db_session, "oorspronkelijke") == {"t_original"}
    # The category's stored name, "Boodschappen" in the test tree.
    assert await _found(db_session, "boodschappen") == {"t_category"}
    assert await _found(db_session, "vakantie") == {"t_tags"}
    # The list shows "Albert Heijn" over the bank's "AH TO GO 5864 AMSTERDAM"; that name finds it.
    assert await _found(db_session, "albert") == {"t_shop"}
    # The account's name finds every row on the account.
    assert await _found(db_session, "huishoudpot") == {
        "t_label",
        "t_original",
        "t_category",
        "t_tags",
        "t_shop",
        "t_plain",
    }


@pytest.mark.asyncio
async def test_a_figure_finds_its_amount_in_or_out_and_never_the_id(
    db_session: AsyncSession,
) -> None:
    db_session.add(_account())
    db_session.add_all(
        [
            _row("t_out", amount=-12.5),
            _row("t_in", amount=12.5),
            # A cent away is another amount: the tolerance is half a cent, not a range.
            _row("t_near", amount=-12.51),
            # "12" in the id and nowhere else.
            _row("t_12_only_here", amount=-7.0),
        ]
    )
    await db_session.commit()

    assert await _found(db_session, "12,50") == {"t_out", "t_in"}
    assert await _found(db_session, "€ -12,50") == {"t_out", "t_in"}
    # "12" is the start of 12,50 and 12,51 (#1557), and still never the id.
    assert await _found(db_session, "12") == {"t_out", "t_in", "t_near"}


@pytest.mark.asyncio
async def test_a_figure_being_typed_finds_the_amount_it_starts(db_session: AsyncSession) -> None:
    """#1557: the reader types "4", then "45", and looks for 45,67 before the cents are in. The
    row was found only when "45" stood in its text, and a counterparty's IBAN holding "45" found
    rows that had nothing else to do with it."""
    db_session.add(_account())
    db_session.add_all(
        [
            # 45,67 out, and no "45" anywhere in its text.
            _row("t_4567", amount=-45.67),
            # 4.520,10 in: the list prints it starting with "45", not with "45,".
            _row("t_4520", amount=4520.1),
            _row("t_46", amount=-46.0),
            # "45" in the counterparty's IBAN and nowhere else.
            _row("t_iban", counterparty_iban="NL45RABO0123456789"),
        ]
    )
    await db_session.commit()

    for typed in ("4", "45", "45,", "45,6", "-45", "€ 45,6"):
        assert "t_4567" in await _found(db_session, typed), typed
    assert "t_4567" not in await _found(db_session, "46")
    # Not the row whose counterparty's IBAN holds "45": a short number is not looked for there.
    assert await _found(db_session, "45") == {"t_4567", "t_4520"}
    assert await _found(db_session, "45,") == {"t_4567"}
    # A figure with both its decimals stays that amount, within half a cent.
    assert await _found(db_session, "45,67") == {"t_4567"}
    # Four digits are looked for in an IBAN: its last four still find it.
    assert await _found(db_session, "6789") == {"t_iban"}


@pytest.mark.asyncio
async def test_a_date_finds_the_rows_of_that_day_or_month(db_session: AsyncSession) -> None:
    """#1557: the booking date was not searched, and a date found a row only when the bank had
    written it into the description."""
    db_session.add(_account())
    db_session.add_all(
        [
            _row("t_day", booking_date=date(2026, 9, 25)),
            _row("t_last_year", booking_date=date(2025, 9, 25)),
            _row("t_june"),
        ]
    )
    await db_session.commit()

    for typed in ("25-09-2026", "25-9-2026", "2026-09-25", "25 sep 2026", "25 september 2026"):
        assert await _found(db_session, typed) == {"t_day"}, typed
    assert await _found(db_session, "september 2026") == {"t_day"}
    assert await _found(db_session, "sep 2026") == {"t_day"}
    # Without a year, that day or that month in any year.
    assert await _found(db_session, "25 sep") == {"t_day", "t_last_year"}
    # Beside another word: the counterparty's name, then the month.
    assert await _found(db_session, "nobody september") == {"t_day", "t_last_year"}
    assert await _found(db_session, "sep") == set()


@pytest.mark.asyncio
async def test_the_readers_own_iban_finds_the_rows_on_that_account(
    db_session: AsyncSession,
) -> None:
    """#1557: the IBAN of the reader's own account found nothing without the table's `iban:`."""
    db_session.add(_account())
    db_session.add(
        Account(
            id="acc_other",
            iban="NL33INGB0001234567",
            name="Spaarpot",
            balance=0.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
        )
    )
    db_session.add_all([_row("t_mine"), _row("t_theirs", account_id="acc_other")])
    await db_session.commit()

    # With or without its spaces: the last group, "77", is too short to look for on its own.
    for typed in ("NL22ABNA0555000777", "nl22 abna 0555 0007 77", "0555000777"):
        assert await _found(db_session, typed) == {"t_mine"}, typed
    # A word of letters names a bank or a shop in the text; through the reader's own IBAN it would
    # find every row on the account.
    for typed in ("abna", "ingb"):
        assert await _found(db_session, typed) == set(), typed
    # Four digits that stand in the reader's own IBAN are an amount far more often; through the
    # IBAN they would find every row on the account.
    for typed in ("0555", "0007", "5550"):
        assert await _found(db_session, typed) == set(), typed


@pytest.mark.asyncio
async def test_mays_name_alone_is_a_word_and_beside_a_name_the_month(
    db_session: AsyncSession,
) -> None:
    """#1557: "mei" alone is on its way to "meijer"; "nobody mei" asks for May."""
    db_session.add(_account())
    db_session.add_all(
        [
            _row("t_may", booking_date=date(2026, 5, 12)),
            _row("t_meijer", counterparty_name="Meijer"),
        ]
    )
    await db_session.commit()

    for typed in ("mei", "mai", "may"):
        assert await _found(db_session, typed) == ({"t_meijer"} if typed == "mei" else set()), typed
    assert await _found(db_session, "nobody mei") == {"t_may"}
    assert await _found(db_session, "nobody september") == set()


@pytest.mark.asyncio
async def test_short_numbers_are_not_joined_into_an_iban(db_session: AsyncSession) -> None:
    """#1557: "1 234" read as one IBAN was "1234", the short-number noise the floor keeps out."""
    db_session.add(_account())
    db_session.add(_row("t_iban", counterparty_iban="NL91RABO0001234999"))
    await db_session.commit()

    assert await _found(db_session, "1234") == {"t_iban"}, "four digits still find a counterparty"
    assert await _found(db_session, "1 234") == set()
    assert await _found(db_session, "0001 234") == {"t_iban"}, "a group of four reads as an IBAN"


@pytest.mark.asyncio
async def test_a_figure_grouped_with_spaces_is_the_start_of_an_amount(db_session: AsyncSession) -> None:
    """#1557: twelve of the languages print 1 234,56 with a space in it, and "1 234" found only
    the exact 1.234,00; each group alone is too short to reach the amount."""
    db_session.add(_account())
    db_session.add_all([_row("t_1234", amount=-1234.56), _row("t_12345", amount=12345.67)])
    await db_session.commit()

    for typed in ("1 234", "1 234,5", "1\u00a0234", "-1 234"):
        assert await _found(db_session, typed) == {"t_1234"}, typed
    assert await _found(db_session, "12 345") == {"t_12345"}
    assert await _found(db_session, "1 235") == set()


async def _in_palette_order(db: AsyncSession, search: str) -> list[str]:
    params = await search_params(db, search)
    query = select(Transaction.id).where(search_condition(params))
    return list((await db.execute(query.order_by(*amount_first_order(params)))).scalars())


@pytest.mark.asyncio
async def test_the_palettes_order_puts_a_figures_amount_first(db_session: AsyncSession) -> None:
    """#1557, her answer of 26 September 2026: in the command palette, a search that is a figure
    offers the rows of that amount, and of the amounts it starts, before the rest; each newest
    first. A figure typed in groups is read whole, as the search reads it."""
    db_session.add(_account())
    db_session.add_all(
        [
            _row("t_amount", booking_date=date(2026, 1, 5), amount=-1234.56),
            # Newer, and holding the figure in its text alone.
            _row("t_text", booking_date=date(2026, 9, 1), description="Invoice 1 234"),
        ]
    )
    await db_session.commit()

    assert await _in_palette_order(db_session, "1 234") == ["t_amount", "t_text"]
    # Words are no figure, with a figure beside them or not: the date's order.
    assert await _in_palette_order(db_session, "huishoudpot") == ["t_text", "t_amount"]
    assert await _in_palette_order(db_session, "huishoudpot 1") == ["t_text", "t_amount"]
