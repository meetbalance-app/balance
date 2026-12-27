"""Envelope rules no test held, found once the mutation run stopped hanging (#2475).

Until #2475 every mutant of `budget_envelopes` whose test run reached a demo household hung in its
forked child and was reported "timeout", so a mutant no test caught counted as caught. With the
hang gone, 35 of them survived. Twenty-eight were rules nothing asserted; each test below names the
rule and was run against its mutants, which it fails:
  · the whole-row spend filter leaves out a category excluded from totals and keeps a booking
    without a category (`_cashflow_spend_filters`);
  · a put-aside envelope is hidden, not archived, holds a row, and is not under a budgeted parent
    that is still in use (`_put_aside_envelope`);
  · the branch walk passes a child with its own envelope and carries on with the next one
    (`board_subtrees`);
  · the month-by-month spend converts a coin at its price, leaves an excluded category out per
    part, keeps a split's part under an excluded parent, and ends at the last month
    (`_sum_spending_by_month_in_base`);
  · a month key that is no month is refused saying why, the board's 422 detail
    (`_well_formed_month_key`);
  · the months to record end with this one (`unrecorded_months`).

The other seven change nothing a caller can see: `[5:8]` for `[5:7]` on a key of seven characters
(`shift_month_key`, `month_bounds`), the second of the month for the first where the bounds are
taken from the month (`month_bounds`), `None` for today's month key, which is what `None` reads as
(`plans_recorded_through`, `unrecorded_months` twice), and `seen.add(None)` in `board_subtrees`,
where a category has one parent, so the only cycle a walk can enter runs through its root, which
is in `seen` from the start.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.core.timezone import today_local
from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import budget_envelopes

pytestmark = pytest.mark.asyncio

_JUNE = "2026-06"
_ROOT = "cat_hl_root"


def _account() -> Account:
    return Account(
        id="acc_hl", iban="NL91HANG0000000001", name="Payment account", balance=0.0,
        currency="EUR", is_active=True, is_manual=False, is_own_account=True,
    )


def _envelope(category_id: str) -> BudgetEnvelope:
    return BudgetEnvelope(
        id=f"env_{category_id}", month_key=_JUNE, category_id=category_id,
        opening_balance=0.0, budgeted_amount=0.0, spent_amount=0.0,
        rollover_in=0.0, rollover_out=0.0, closing_balance=0.0, status="open",
    )


def _txn(
    tid: str, day: date, amount: float, category: str | None, *, currency: str = "EUR",
    splits: list[dict] | None = None,
) -> Transaction:
    return Transaction(
        id=tid, account_id="acc_hl", booking_date=day, value_date=day, amount=amount,
        currency=currency, category_id=category, counterparty_name="Shop",
        is_internal_transfer=False, splits=splits,
    )


async def test_the_whole_row_filter_leaves_out_an_excluded_category_and_keeps_no_category(
    db_session: AsyncSession,
) -> None:
    """The filter every board sum outside the split-aware ones reads (the income average, the
    board's currencies, the first whole month): a booking under a category switched off with
    Exclude from totals is no spend, and a booking without a category is, as one under any other."""
    db_session.add_all([
        _account(),
        Category(id="cat_hl_counted", name="Counted", monthly_budget=0.0),
        Category(id="cat_hl_excluded", name="Excluded", monthly_budget=0.0, is_excluded_from_cashflow=True),
    ])
    await db_session.flush()
    db_session.add_all([
        _txn("txn_counted", date(2026, 6, 2), -10.0, "cat_hl_counted"),
        _txn("txn_excluded", date(2026, 6, 3), -20.0, "cat_hl_excluded"),
        _txn("txn_no_category", date(2026, 6, 4), -30.0, None),
    ])
    await db_session.commit()

    rows = set(
        (
            await db_session.execute(
                select(Transaction.id).where(*budget_envelopes._cashflow_spend_filters())
            )
        ).scalars().all()
    )

    assert "txn_counted" in rows
    assert "txn_no_category" in rows, "a booking without a category is spend"
    assert "txn_excluded" not in rows, "a category excluded from totals spends no envelope"


async def test_a_put_aside_envelope_is_hidden_unarchived_holds_a_row_and_has_no_budgeted_parent(
    db_session: AsyncSession,
) -> None:
    """Each descendant below misses exactly one condition of a put-aside envelope (#1955), so the
    walk folds it into the root's branch; the one that meets them all keeps its own envelope."""
    db_session.add_all([
        Category(id=_ROOT, name="Root", monthly_budget=300.0),
        Category(id="cat_hl_unbudgeted", name="Unbudgeted", parent_id=_ROOT, monthly_budget=0.0),
        # Holds a row, not hidden: no put-aside envelope.
        Category(id="cat_hl_shown", name="Shown", parent_id="cat_hl_unbudgeted", monthly_budget=0.0),
        # Hidden and holds a row, but archived.
        Category(
            id="cat_hl_archived", name="Archived", parent_id="cat_hl_unbudgeted",
            monthly_budget=0.0, is_hidden_from_budgets=True, is_archived=True,
        ),
        # Hidden, not archived, but no row.
        Category(
            id="cat_hl_no_row", name="No row", parent_id="cat_hl_unbudgeted",
            monthly_budget=0.0, is_hidden_from_budgets=True,
        ),
        # Under a parent with a budget below one: the parent wins.
        Category(id="cat_hl_small", name="Small budget", parent_id=_ROOT, monthly_budget=0.5),
        Category(
            id="cat_hl_under_small", name="Under small", parent_id="cat_hl_small",
            monthly_budget=0.0, is_hidden_from_budgets=True,
        ),
        # Under a budgeted parent that is archived: the parent no longer wins, so this one keeps
        # its own envelope and the walk stops there.
        Category(
            id="cat_hl_archived_parent", name="Archived parent", parent_id=_ROOT,
            monthly_budget=50.0, is_archived=True,
        ),
        Category(
            id="cat_hl_put_aside", name="Put aside", parent_id="cat_hl_archived_parent",
            monthly_budget=0.0, is_hidden_from_budgets=True,
        ),
    ])
    await db_session.flush()
    db_session.add_all(
        _envelope(cid)
        for cid in ("cat_hl_shown", "cat_hl_archived", "cat_hl_under_small", "cat_hl_put_aside")
    )
    await db_session.commit()

    subtrees = await budget_envelopes.board_subtrees(db_session, [_ROOT])

    assert set(subtrees[_ROOT]) == {
        "cat_hl_unbudgeted",
        "cat_hl_shown",
        "cat_hl_archived",
        "cat_hl_no_row",
        "cat_hl_small",
        "cat_hl_under_small",
        "cat_hl_archived_parent",
    }


async def test_the_walk_passes_a_child_with_its_own_envelope_and_goes_on_to_the_next(
    db_session: AsyncSession,
) -> None:
    """Stopping at a child with its own envelope ends that child's branch, not the parent's list:
    the children after it are still the parent's. Stops and the others alternate, so whatever
    order the rows come in, one of the others follows a stop."""
    db_session.add_all([
        Category(id=_ROOT, name="Root", monthly_budget=300.0),
        Category(id="cat_hl_1_stop", name="Stop 1", parent_id=_ROOT, monthly_budget=40.0),
        Category(id="cat_hl_2_walk", name="Walk 2", parent_id=_ROOT, monthly_budget=0.0),
        Category(id="cat_hl_3_stop", name="Stop 3", parent_id=_ROOT, monthly_budget=40.0),
        Category(id="cat_hl_4_walk", name="Walk 4", parent_id=_ROOT, monthly_budget=0.0),
    ])
    await db_session.commit()

    subtrees = await budget_envelopes.board_subtrees(
        db_session, [_ROOT, "cat_hl_1_stop", "cat_hl_3_stop"]
    )

    assert set(subtrees[_ROOT]) == {"cat_hl_2_walk", "cat_hl_4_walk"}


async def _seed_month_by_month(db: AsyncSession, bookings: list[Transaction]) -> None:
    db.add_all([
        _account(),
        Category(id=_ROOT, name="Root", monthly_budget=300.0),
        Category(
            id="cat_hl_child_excluded", name="Excluded child", parent_id=_ROOT,
            monthly_budget=0.0, is_excluded_from_cashflow=True,
        ),
        Category(
            id="cat_hl_other_excluded", name="Excluded elsewhere", monthly_budget=0.0,
            is_excluded_from_cashflow=True,
        ),
    ])
    await db.flush()
    db.add_all(bookings)
    await db.commit()


async def _spend_by_month(
    db: AsyncSession, first: str, last: str, coin_prices: dict[str, Decimal] | None = None
) -> dict[str, dict[str, Money | None]]:
    subtrees = await budget_envelopes.board_subtrees(db, [_ROOT])
    return await budget_envelopes._sum_spending_by_month_in_base(
        db, first, last, [_ROOT], "EUR", {"EUR": Decimal(1)}, coin_prices, subtrees=subtrees
    )


def _eur(text: str) -> Money:
    return Money(Decimal(text), "EUR")


async def test_the_month_by_month_spend_converts_a_coin_at_its_price(
    db_session: AsyncSession,
) -> None:
    await _seed_month_by_month(db_session, [
        _txn("txn_eur", date(2026, 6, 2), -10.0, _ROOT),
        _txn("txn_coin", date(2026, 6, 3), -0.5, _ROOT, currency="BTC"),
    ])

    spend = await _spend_by_month(db_session, _JUNE, _JUNE, {"BTC": Decimal(100)})

    assert spend == {_JUNE: {_ROOT: _eur("60.00")}}, "10 EUR and half a coin at 100 EUR"


async def test_the_month_by_month_spend_leaves_an_excluded_child_out(
    db_session: AsyncSession,
) -> None:
    await _seed_month_by_month(db_session, [
        _txn("txn_root", date(2026, 6, 2), -10.0, _ROOT),
        _txn("txn_excluded_child", date(2026, 6, 3), -7.0, "cat_hl_child_excluded"),
    ])

    spend = await _spend_by_month(db_session, _JUNE, _JUNE)

    assert spend == {_JUNE: {_ROOT: _eur("10.00")}}, "the excluded child's 7 spends nothing"


async def test_the_month_by_month_spend_keeps_a_split_part_under_an_excluded_parent(
    db_session: AsyncSession,
) -> None:
    """Per part (#1342): the row's own category is excluded, its part in the envelope counts."""
    await _seed_month_by_month(db_session, [
        _txn(
            "txn_split", date(2026, 6, 4), -30.0, "cat_hl_other_excluded",
            splits=[
                {"category_id": _ROOT, "amount": -20.0},
                {"category_id": "cat_hl_other_excluded", "amount": -10.0},
            ],
        ),
    ])

    spend = await _spend_by_month(db_session, _JUNE, _JUNE)

    assert spend == {_JUNE: {_ROOT: _eur("20.00")}}


async def test_the_month_by_month_spend_ends_with_the_last_month(
    db_session: AsyncSession,
) -> None:
    await _seed_month_by_month(db_session, [
        _txn("txn_june", date(2026, 6, 30), -10.0, _ROOT),
        _txn("txn_july_first", date(2026, 7, 1), -99.0, _ROOT),
    ])

    spend = await _spend_by_month(db_session, _JUNE, _JUNE)

    assert spend == {_JUNE: {_ROOT: _eur("10.00")}}, "the first of July is no part of June"


@pytest.mark.parametrize(
    ("month_key", "message"),
    [
        ("2026/06", "month_key must be in YYYY-MM format"),
        ("2026-13", "month_key month must be between 01 and 12"),
    ],
    ids=["not-yyyy-mm", "month-13"],
)
async def test_a_month_key_that_is_no_month_is_refused_saying_why(month_key: str, message: str) -> None:
    """The board answers a bad month with this text as its 422 detail."""
    with pytest.raises(ValueError) as refused:
        budget_envelopes.normalize_month_key(month_key)

    assert str(refused.value) == message


async def test_the_months_to_record_end_with_this_one(db_session: AsyncSession) -> None:
    this_month = budget_envelopes.month_key_for_date(today_local())
    await db_session.merge(
        AppSetting(
            key=budget_envelopes.PLANS_RECORDED_KEY,
            value=budget_envelopes.shift_month_key(this_month, -1),
        )
    )
    await db_session.commit()

    assert await budget_envelopes.unrecorded_months(db_session) == [this_month]
