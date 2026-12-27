"""A category the engine names but the database no longer has (#1219).

The engine's static maps name category ids by hand. The seeded spend categories carry
`is_system = 0`, so a reader may hard-delete one the moment no transaction and no rule still
references it — and SQLite runs with `PRAGMA foreign_keys = ON`. Before this repair, filing a
transaction under a deleted id did not misfile one row: it raised `IntegrityError` and took the
whole re-run down with it, having filed nothing at all.

Each test here fails on the old code, and fails in that shape: an exception out of
`apply_categorization`, not a wrong assertion at the end.
"""

from __future__ import annotations

import logging
from datetime import date

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.categorization import apply_categorization

# "LB" and a store number is a short brand the dictionary answers from CODE, not from a database
# row (`merchant_lookup._SHORT_BRANDS`: Huis & Tuin). That is what makes it the stage to point at a
# category that is gone: a rule naming the category is cleared by the delete itself (SET NULL) and
# a merchant row naming it refuses the delete, but the short-brand map keeps naming it.
_SHORT_BRAND_HOME = "LB FIL VOORBEELDSTAD 12"


def _account(id_: str, iban: str) -> Account:
    return Account(
        id=id_,
        iban=iban,
        name=f"Rekening {id_}",
        balance=1000.0,
        currency="EUR",
        is_active=True,
    )


def _txn(
    id_: str,
    *,
    amount: float,
    description: str | None = None,
    counterparty_name: str | None = None,
) -> Transaction:
    return Transaction(
        id=id_,
        account_id="acc_missing_cat",
        booking_date=date(2026, 5, 24),
        amount=amount,
        currency="EUR",
        description=description,
        counterparty_name=counterparty_name,
    )


async def _drop_category(session: AsyncSession, category_id: str) -> None:
    """Hard-delete one category, the way the API's `?hard=true` does."""
    await session.execute(text("DELETE FROM categories WHERE id = :id"), {"id": category_id})
    await session.flush()


@pytest.mark.asyncio
async def test_a_deleted_category_does_not_take_the_run_down(db_session: AsyncSession) -> None:
    """One row pointing at a gone category; the rest of the run still lands."""
    db_session.add(_account("acc_missing_cat", "NL09TEST0000001219"))
    await db_session.flush()
    await _drop_category(db_session, "cat_home")

    gone = _txn("txn_points_at_gone", amount=-40.0, counterparty_name=_SHORT_BRAND_HOME)
    fine = _txn("txn_files_normally", amount=-5.4, description="Bakkerij De Vries")
    db_session.add_all([gone, fine])
    await db_session.flush()

    changed = await apply_categorization(db_session, [gone, fine])
    # The flush is the point: the foreign key is checked here, and on the old code this is where
    # the whole run died.
    await db_session.flush()

    assert changed == 2
    # The bakery word names Boodschappen, which exists: filed as if nothing had happened.
    assert fine.category_id == "cat_groceries"
    # The dictionary named Huis & Tuin, which is gone, and nothing behind it knows the line, so the
    # row waits in Uncategorized — a question, not a crash and not a guess.
    assert gone.category_id == "cat_uncategorized"


@pytest.mark.asyncio
async def test_the_stage_steps_aside_and_the_next_one_answers(db_session: AsyncSession) -> None:
    """A gone target does not cost the row its categorisation — only that stage's turn.

    The dictionary runs before the description stage, and on this line the two disagree on purpose:
    the short brand says Huis & Tuin, which no longer exists, so the dictionary steps aside and the
    type-of-business word behind it — "kapsalon", Persoonlijke verzorging, which does exist — files
    the row. Landing in `cat_uncategorized` here would mean the repair merely stopped the crash.
    """
    db_session.add(_account("acc_missing_cat", "NL09TEST0000001219"))
    await db_session.flush()
    await _drop_category(db_session, "cat_home")

    tx = _txn(
        "txn_two_stages",
        amount=-75.0,
        counterparty_name=_SHORT_BRAND_HOME,
        description="Kapsalon Jansen knippen",
    )
    db_session.add(tx)
    await db_session.flush()

    await apply_categorization(db_session, [tx])
    await db_session.flush()

    assert tx.category_id == "cat_personal_care"
    assert tx.categorization_source == "description"


@pytest.mark.asyncio
async def test_a_row_with_nowhere_to_go_is_left_exactly_as_it_was(
    db_session: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """When even the hard fallback is gone, the row keeps what it had and the log says so.

    `cat_uncategorized` is a system category and the API refuses to delete it, but a restored or
    hand-edited database owes us nothing — and this is the one case no fall-through can rescue,
    because the fallback IS the end of the chain. Untouched beats both a wrong category and an
    exception that abandons every other row in the run.
    """
    db_session.add(_account("acc_missing_cat", "NL09TEST0000001219"))
    await db_session.flush()
    await _drop_category(db_session, "cat_uncategorized")

    tx = _txn("txn_nowhere", amount=-9.5, description="Iets zonder enig aanknopingspunt")
    db_session.add(tx)
    await db_session.flush()
    assert tx.category_id is None

    with caplog.at_level(logging.WARNING, logger="app.services.categorization"):
        changed = await apply_categorization(db_session, [tx])
        await db_session.flush()

    assert changed == 0
    assert tx.category_id is None
    said = "\n".join(record.getMessage() for record in caplog.records)
    assert "cat_uncategorized" in said, said
