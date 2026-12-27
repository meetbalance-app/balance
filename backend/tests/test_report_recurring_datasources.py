"""Her templates 8 and 12, and the one thing that kept them off the shelf.

`Vaste lasten` and `Abonnementen` both read `detect_recurring_expenses`, and that function scanned
the whole ledger with no scope. On a filtered report those two blocks would have been the only
blocks on the page ignoring the filter — and the failure is invisible: the block draws a plausible
list of charges, in the same ink, next to blocks that counted something else.

So the assertion that matters here is not "the datasource returns rows". It is: EXCLUDE AN ACCOUNT
AND THE CHARGES PAID FROM IT ARE GONE. Everything else in this file exists to make that one
measurable — a fixture with charges on two accounts, and a second run with one of them excluded.

THE CACHE IS PART OF THE CLAIM. The detector memoises for ten minutes; keyed only on the date and
the window, the filtered run would have answered from the unfiltered run's entry. The two runs below
happen inside that window on purpose.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.recurring_expenses import invalidate_recurring_cache
from app.services.report_planner import _dataset_for_widget
from app.services.report_scope import ReportFilter, scope_for_datasource

pytestmark = pytest.mark.asyncio

_TO = date(2026, 6, 30)
_FROM = date(2026, 6, 1)


async def _seed(db: AsyncSession) -> None:
    """Two accounts, each with one monthly standing order, fourteen months deep.

    Fourteen because the detector needs thirteen to call anything recurring; a fixture that seeds
    three months measures the detector's refusal, not its answer.

    AND THE MEMO IS CLEARED FIRST, which is not housekeeping. `_recurring_cache` is module-global
    and keyed on (reference date, window, scope) — none of which is the database. Two tests in one
    process seed different ledgers, ask the same question on the same fixed date, and the second one
    would be handed the first one's answer. Found by reading the key rather than by a red run: with
    identical fixtures the leak passes, and it would go on passing until a fixture changed.
    """
    invalidate_recurring_cache()
    db.add_all(
        [
            Account(
                id="a_home", iban="NL00HOM0000000001", name="Household", balance=0.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
            ),
            Account(
                id="a_work", iban="NL00WRK0000000001", name="Business", balance=0.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
            ),
        ]
    )
    await db.flush()
    rows: list[Transaction] = []
    for index in range(14):
        month = _TO.replace(day=1) - timedelta(days=30 * index)
        for account, name, amount in (
            ("a_home", "Woningstichting Domain", 1415.0),
            ("a_work", "Kantoorhuur Zuidas", 890.0),
        ):
            rows.append(
                Transaction(
                    id=f"t_{account}_{index}",
                    account_id=account,
                    booking_date=month,
                    value_date=month,
                    amount=-amount,
                    currency="EUR",
                    counterparty_name=name,
                    counterparty_iban=f"NL00CP{account[-4:]}00000001",
                    is_internal_transfer=False,
                )
            )
    db.add_all(rows)
    await db.commit()


async def _items(db: AsyncSession, *, report_filter: ReportFilter) -> list[str]:
    scoped = await scope_for_datasource(db, "fixed_costs", report_filter=report_filter)
    assert scoped is not None, "fixed_costs must resolve a scope"
    rows = await _dataset_for_widget(
        db=db,
        datasource_key="fixed_costs",
        from_date=_FROM,
        to_date=_TO,
        dimensions=["item"],
        metrics=["monthly_equivalent"],
        merged_filters={},
        scoped=scoped,
    )
    return [str(row.get("item") or "") for row in rows]


async def test_it_finds_the_standing_orders_on_both_accounts(db_session: AsyncSession) -> None:
    await _seed(db_session)
    items = await _items(db_session, report_filter=ReportFilter.from_config(None))
    assert len(items) == 2, f"both standing orders should be detected, got {items}"


async def test_excluding_an_account_removes_the_charges_paid_from_it(
    db_session: AsyncSession,
) -> None:
    """THE ASSERTION THIS FILE EXISTS FOR, and the reason these two templates arrived last.

    Two runs, seconds apart, inside the detector's ten-minute memo. Before the scope existed the
    second one would have answered from the first one's cache entry and returned both charges — a
    block quietly counting the business account on a report that says it excludes it.
    """
    await _seed(db_session)
    everything = await _items(db_session, report_filter=ReportFilter.from_config(None))
    assert len(everything) == 2

    filtered = await _items(
        db_session,
        report_filter=ReportFilter.from_config({"exclude_account_ids": ["a_work"]}),
    )
    assert len(filtered) == 1, f"the excluded account's charge must be gone, got {filtered}"
    assert "Kantoorhuur" not in " ".join(filtered)


async def test_the_two_families_partition_one_detection(db_session: AsyncSession) -> None:
    """A charge is a fixed cost or a subscription, never both — so the two never double-count.

    Her two templates sit on one page in some reports; a charge appearing in both would be the same
    euro presented twice, which is the failure mode a household notices last.
    """
    await _seed(db_session)
    scoped = await scope_for_datasource(db_session, "subscriptions")
    assert scoped is not None
    fixed = set(await _items(db_session, report_filter=ReportFilter.from_config(None)))
    subs = {
        str(row.get("item") or "")
        for row in await _dataset_for_widget(
            db=db_session,
            datasource_key="subscriptions",
            from_date=_FROM,
            to_date=_TO,
            dimensions=["item"],
            metrics=["monthly_equivalent"],
            merged_filters={},
            scoped=scoped,
        )
    }
    assert fixed & subs == set(), f"a charge landed in both families: {fixed & subs}"


async def test_it_reads_a_window_wider_than_the_report(db_session: AsyncSession) -> None:
    """A recurring charge cannot be seen inside one month, so the widget reads its own window.

    Without the widening this returns nothing at all on a June report — not fewer charges, NONE —
    and an empty `Vaste lasten` block on a household that pays rent is the kind of empty that reads
    as a fact about the household.
    """
    from app.services.report_planner import _stock_window

    await _seed(db_session)
    read_from, read_to = _stock_window(
        datasource_key="fixed_costs",
        dimensions=["item"],
        metrics=["monthly_equivalent"],
        from_date=_FROM,
        to_date=_TO,
    )
    assert read_to == _TO
    assert (read_to - read_from).days >= 400, "thirteen months, or an annual charge is invisible"
