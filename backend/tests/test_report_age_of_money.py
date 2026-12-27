"""Age of money as a report block — the designer's decision 2 of 10 September 2026.

WHY IT IS A BLOCK AND NOT A CARD, in her words: *"Het is een trend en geen stand. Een trend die
naast standen staat wordt als stand gelezen — dan kijkt de lezer er dagelijks naar en schrikt van
beweging die niets betekent."* So the cases below are about the two things that make it a line: it
answers per month, and it says nothing at all in the months it cannot answer.

THE ARITHMETIC IS TESTED NEXT DOOR, in `test_age_of_money.py`, against the queue itself. What this
file measures is the wiring: the datasource honours the report's scope, it reads history the window
does not cover, and a month with no answer sends None rather than a confident zero onto the page.
"""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.report_planner import _dataset_for_widget
from app.services.report_scope import DATASOURCE_SCOPES
from app.services.report_templates import _ALLOWED_DATASOURCES

pytestmark = pytest.mark.asyncio

_FROM = date(2026, 6, 1)
_TO = date(2026, 6, 30)


async def _account(db: AsyncSession) -> None:
    db.add(
        Account(
            id="a_aom", iban="NL00AOM00000000001", name="Main", balance=0.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    await db.flush()


def _txn(tag: str, on: date, amount: float, **kw: object) -> Transaction:
    kw.setdefault("is_internal_transfer", False)
    kw.setdefault("account_id", "a_aom")
    kw.setdefault("currency", "EUR")
    return Transaction(
        id=f"t_aom_{tag}", booking_date=on, value_date=on,
        amount=amount, counterparty_name="Shop", **kw,
    )


async def _rows(db: AsyncSession, **over: object) -> list[dict]:
    call: dict[str, object] = {
        "db": db,
        "datasource_key": "age_of_money",
        "from_date": _FROM,
        "to_date": _TO,
        "dimensions": ["month"],
        "metrics": ["age_days"],
        "merged_filters": {},
    }
    call.update(over)
    return await _dataset_for_widget(**call)


async def test_the_block_answers_per_month_and_in_whole_days(db_session: AsyncSession) -> None:
    """A salary on 1 May spent on 1 June is thirty-one days old, and the notation for this
    figure is whole days rather than a money amount to two decimals."""
    await _account(db_session)
    db_session.add(_txn("in", date(2026, 5, 1), 1000.0))
    db_session.add_all(
        [_txn(f"out{i}", date(2026, 6, 1), -10.0) for i in range(10)]
    )
    await db_session.commit()

    rows = await _rows(db_session)

    assert rows[-1]["month"] == "2026-06"
    assert rows[-1]["age_days"] == 31
    assert isinstance(rows[-1]["age_days"], int)


async def test_it_reads_history_the_report_window_does_not_cover(
    db_session: AsyncSession,
) -> None:
    """THE ONE THAT WOULD BE WRONG IN THE MOST BELIEVABLE WAY. The money spent in June arrived in
    2024, outside a June-only window — a datasource that started reading at `from_date` would see
    only outflows and report a household living hand to mouth, on a line that never moves."""
    await _account(db_session)
    db_session.add(_txn("old_in", date(2024, 6, 1), 5000.0))
    db_session.add_all([_txn(f"o{i}", date(2026, 6, 1), -10.0) for i in range(10)])
    await db_session.commit()

    rows = await _rows(db_session)

    assert rows[-1]["age_days"] == (date(2026, 6, 1) - date(2024, 6, 1)).days


async def test_a_month_it_cannot_answer_sends_nothing_rather_than_zero(
    db_session: AsyncSession,
) -> None:
    """Fewer than ten outflows have ever happened, so there is no average yet. A zero on this line
    would say "the money we spend arrived the same day" — a strong claim about a household nobody
    has watched long enough to say anything about."""
    await _account(db_session)
    db_session.add(_txn("in", date(2026, 5, 1), 1000.0))
    db_session.add_all([_txn(f"few{i}", date(2026, 6, 1), -10.0) for i in range(3)])
    await db_session.commit()

    rows = await _rows(db_session)

    assert rows[-1]["age_days"] is None


async def test_an_internal_transfer_is_not_income_and_not_spending(
    db_session: AsyncSession,
) -> None:
    """THE SCOPE IS THE POINT OF WIRING IT THROUGH THE PLANNER AT ALL. Moving a thousand euros to
    your own savings account and back would otherwise enter the queue as fresh money and leave it as
    a purchase — a household could make its own money look a day old by shuffling it."""
    await _account(db_session)
    # THE SHUFFLE IS THE OLDER OF THE TWO, on purpose. FIFO takes the oldest euro first, so a walk
    # that counted the transfer would answer 152 days and one that does not answers 31. Written the
    # other way round both answers are 31 and the case proves nothing.
    db_session.add(_txn("shuffle_in", date(2026, 1, 1), 1000.0, is_internal_transfer=True))
    db_session.add(_txn("in", date(2026, 5, 1), 1000.0))
    db_session.add_all([_txn(f"o{i}", date(2026, 6, 1), -10.0) for i in range(10)])
    await db_session.commit()

    rows = await _rows(db_session)

    assert rows[-1]["age_days"] == 31
    assert rows[-1]["age_days"] != (date(2026, 6, 1) - date(2026, 1, 1)).days


async def test_a_category_the_reader_excluded_from_cashflow_stays_out(
    db_session: AsyncSession,
) -> None:
    """The block answers the same question as the ones around it, which is what the scope is for."""
    await _account(db_session)
    db_session.add(Category(id="cat_aom_hidden", name="Not cashflow", is_excluded_from_cashflow=True))
    await db_session.flush()
    db_session.add(_txn("in", date(2026, 5, 1), 1000.0))
    db_session.add(_txn("hidden", date(2026, 6, 1), 9000.0, category_id="cat_aom_hidden"))
    db_session.add_all([_txn(f"o{i}", date(2026, 6, 1), -10.0) for i in range(10)])
    await db_session.commit()

    rows = await _rows(db_session)

    assert rows[-1]["age_days"] == 31


async def test_a_movement_nobody_could_convert_withholds_its_month(
    db_session: AsyncSession, base_currency: str
) -> None:
    """A franc without a quote has no size in the base. Its NaN entered the average as a purchase
    zero days old (#1849); left out, the block still drew 31 days over a queue it could not know
    (#1954). The month it lands in is withheld, and the month before keeps its answer."""
    from app.models.exchange_rate import ExchangeRate

    await _account(db_session)
    db_session.add_all([
        ExchangeRate(currency="USD", rate=0.8, quote="1.25", source="ecb"),
        Account(id="a_aom_chf", iban="NL00AOM00000000002", name="Alps", balance=0.0,
                currency="CHF", is_active=True, is_manual=False, is_own_account=True),
    ])
    await db_session.flush()
    db_session.add(_txn("in", date(2026, 5, 1), 1000.0))
    db_session.add_all([_txn(f"o{i}", date(2026, 6, 1), -10.0) for i in range(10)])
    db_session.add(_txn("chf", date(2026, 7, 2), -50.0, account_id="a_aom_chf", currency="CHF"))
    await db_session.commit()

    rows = await _rows(db_session, to_date=date(2026, 7, 31))

    assert [row["age_days"] for row in rows] == [31, None]


def test_the_datasource_is_allowed_and_carries_a_scope() -> None:
    """A datasource added to the planner and to neither of these is a block a reader cannot save,
    or one whose figure is measured over rows nobody chose. `test_report_scope` pins the two key
    sets equal; this says the new key is in both."""
    assert "age_of_money" in _ALLOWED_DATASOURCES
    assert DATASOURCE_SCOPES["age_of_money"] == "cashflow"
