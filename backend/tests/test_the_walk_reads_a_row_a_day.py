"""The full walk reads one row a day and currency, and every figure stays the one the bookings gave (#2696).

`load_holdings` read every booking of every account to walk net worth back from the balance: a
five-year ledger sent 26,000 rows through the ORM twice per first screen (the trend and the health
score). It now reads each day's bookings of a currency summed in SQL, with a None beside the sum when
one of them has no twin. The walk only ever cuts between two days, so no figure may change.

THE PROBE: a ledger with what a day sum could get wrong — three bookings on one day, a day whose
bookings cancel out, a day with a booking without its twin beside one with it, a day whose only
booking has none, a booking in another currency (which ends the walk back), a merged duplicate, a
bank-stated balance after a booking, and a hand-kept pot with the moves the transfer pass made into
it (one kept in the pot's currency, one not). Each holding is compared, on every day from before the
first booking to today, with the same holding given its bookings one row each, as the walk read them
before: every account's value on the day, the first day it is known from, the day its walk ends, and
net worth as `resolve` states it.
"""

from __future__ import annotations

import dataclasses
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services.duplicate_pairs import moved_its_balance
from app.services.net_worth_history import Holding, load_history, load_holdings, resolve

pytestmark = pytest.mark.asyncio


async def _ledger(db: AsyncSession) -> date:
    """The ledger above, its first booking 40 days back; returns that day."""
    today = today_local()
    first = today - timedelta(days=40)
    created = datetime(first.year, first.month, first.day) - timedelta(days=5)
    db.add_all(
        [
            ExchangeRate(currency="USD", rate=0.8, quote="1.25", source="ecb"),
            Account(
                id="walk_cur",
                iban="NL00WALK0000002696",
                name="Current",
                balance=1234.56,
                currency="EUR",
                is_active=True,
                is_manual=False,
                is_own_account=True,
                manual_account_kind="checking",
                balance_source="provider",
                created_at=created,
            ),
            Account(
                id="walk_usd",
                iban="US00WALK0000002696",
                name="Dollars",
                balance=500.0,
                currency="USD",
                is_active=True,
                is_manual=False,
                is_own_account=True,
                balance_source="provider",
                created_at=created,
            ),
            Account(
                id="walk_pot",
                iban="",
                name="Pot",
                balance=310.0,
                currency="EUR",
                is_active=True,
                is_manual=True,
                is_own_account=True,
                balance_as_of=first - timedelta(days=3),
                created_at=created,
            ),
        ]
    )
    await db.flush()

    def row(
        tid: str, account: str, back: int, amount: float, currency: str = "EUR", **extra: object
    ) -> Transaction:
        day = today - timedelta(days=back)
        payload: dict[str, object] = {"status": "BOOK"}
        if tid == "w_late":
            # The bank's balance after it: an anchor the walk back starts from.
            payload["balance_after_transaction"] = {"amount": "1234.56", "currency": "EUR"}
        return Transaction(
            id=tid,
            account_id=account,
            booking_date=day,
            value_date=day,
            amount=amount,
            currency=currency,
            raw_payload=payload,
            **extra,
        )

    db.add_all(
        [
            row("w_first", "walk_cur", 40, -1.00),
            # Three on one day.
            row("w_three_a", "walk_cur", 30, -12.34),
            row("w_three_b", "walk_cur", 30, -0.66),
            row("w_three_c", "walk_cur", 30, 250.00),
            # A day that cancels out.
            row("w_zero_a", "walk_cur", 25, -40.00),
            row("w_zero_b", "walk_cur", 25, 40.00),
            # A day with a booking without its twin beside one with it, and a day whose only one has none.
            row("w_half_ok", "walk_cur", 20, -5.55),
            row("w_half_gone", "walk_cur", 20, -7.77),
            row("w_alone_gone", "walk_cur", 15, -9.99),
            # In another currency: the walk back does not cross it.
            row("w_usd_on_eur", "walk_cur", 35, -10.00, "USD"),
            # A merged duplicate never moved the balance.
            row("w_dup_keep", "walk_cur", 10, -3.00),
            row("w_dup_gone", "walk_cur", 10, -3.00, duplicate_of_id="w_dup_keep"),
            row("w_late", "walk_cur", 2, -20.00),
            # The dollar account pays into the pot twice on one day and once later.
            row("w_usd_in", "walk_usd", 38, 1000.00, "USD"),
            row(
                "w_to_pot_kept",
                "walk_usd",
                12,
                -100.00,
                "USD",
                is_internal_transfer=True,
                moved_manual_account_id="walk_pot",
                moved_manual_minor_units=-8000,
            ),
            row(
                "w_to_pot_plain",
                "walk_usd",
                12,
                -50.00,
                "USD",
                is_internal_transfer=True,
                moved_manual_account_id="walk_pot",
            ),
            row(
                "w_to_pot_later",
                "walk_usd",
                5,
                -25.00,
                "USD",
                is_internal_transfer=True,
                moved_manual_account_id="walk_pot",
            ),
        ]
    )
    await db.commit()
    await db.execute(
        text(
            "UPDATE transactions SET amount_minor = NULL WHERE id IN ('w_half_gone', 'w_alone_gone')"
        )
    )
    await db.commit()
    return first


async def _one_row_each(db: AsyncSession, holding_ids: list[str], base: str) -> dict[str, tuple]:
    """Each account's bookings one row each, oldest first, as the walk read them before #2696."""
    rows = await db.execute(
        select(
            Transaction.account_id,
            Transaction.booking_date,
            Transaction.amount_minor,
            Transaction.currency,
        )
        .where(Transaction.account_id.in_(holding_ids), moved_its_balance())
        .order_by(Transaction.booking_date)
    )
    moves: dict[str, list] = {}
    for account_id, day, minor, currency in rows.all():
        moves.setdefault(account_id, []).append((day, minor, (currency or base).upper()))
    return {key: tuple(value) for key, value in moves.items()}


async def _check(db: AsyncSession, first: date) -> int:
    """Every holding and every day against the one-row-each walk; returns how many rows the day
    sums saved, so a test can say the probe reached the change."""
    accounts = (await db.execute(select(Account.id, Account.currency).order_by(Account.id))).all()
    by_currency = {
        currency: account_id for account_id, currency in accounts if account_id != "walk_pot"
    }
    history = await load_history(db)
    walked = [h for h in history.holdings if h.moves]
    assert {h.currency for h in walked} == {"EUR", "USD"}, "both linked accounts walk"
    rows = await _one_row_each(db, list(by_currency.values()), history.base)
    saved = 0
    replaced: list[Holding] = []
    for holding in history.holdings:
        account_id = by_currency.get(holding.currency) if holding.moves else None
        if account_id is None:
            replaced.append(holding)
            continue
        before = dataclasses.replace(holding, moves=rows[account_id])
        saved += len(before.moves) - len(holding.moves)
        assert before.known_from == holding.known_from, account_id
        assert before._walk_ends == holding._walk_ends, account_id
        day = first - timedelta(days=3)
        while day <= today_local():
            assert holding.exact_on(day) == before.exact_on(day), (account_id, day)
            assert holding.walked_on(day) == before.walked_on(day), (account_id, day)
            day += timedelta(days=1)
        replaced.append(before)
    old = dataclasses.replace(history, holdings=tuple(replaced))
    day = first - timedelta(days=3)
    while day <= today_local():
        assert resolve(history, day) == resolve(old, day), day
        day += timedelta(days=1)
    pot = next(h for h in history.holdings if h.moved_in)
    assert [m[0] for m in pot.moved_in] == sorted(m[0] for m in pot.moved_in), (
        "the pot's moves oldest first"
    )
    return saved


async def test_every_day_of_the_walk_is_the_one_the_bookings_gave(db_session: AsyncSession) -> None:
    first = await _ledger(db_session)
    saved = await _check(db_session, first)
    # 14 bookings on the euro account become 10 day sums and None marks, so the read changed.
    assert saved > 0


async def test_the_walk_withholds_exactly_the_days_over_a_missing_twin(
    db_session: AsyncSession,
) -> None:
    """The figure the probe exists for: a day walked over a booking without its twin is withheld,
    a day after it is not, in the day sums as in the rows."""
    await _ledger(db_session)
    today = today_local()
    holdings = await load_holdings(db_session)
    (current,) = [h for h in holdings if h.currency == "EUR" and h.moves]
    assert None in current.walked_on(today - timedelta(days=21)), (
        "walks back over both missing twins"
    )
    assert None not in current.walked_on(today - timedelta(days=14)), "after both, nothing missing"
    assert None in current.walked_on(today - timedelta(days=16)), (
        "walks back over the lone missing one"
    )


async def test_a_usd_base_reads_the_same_days(db_session: AsyncSession, base_currency) -> None:
    """With the dollar as the base too: a booking without a code is in the base, as before."""
    first = await _ledger(db_session)
    assert await _check(db_session, first) > 0
