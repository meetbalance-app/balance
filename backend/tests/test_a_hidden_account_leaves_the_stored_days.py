"""An account the reader hid leaves the stored net-worth days that held it (#1743, point 2).

A stored snapshot is a total, written each night (and after each sync) from the accounts the totals
count. One written before the reader hid an account holds that account; every figure since leaves
it out (#1621). So the stored day and today were two different sets of accounts, and the change
between them was the hidden account. The issue's example: 15,000 visible, 5,000 hidden, a stored
day of 20,000, and a change to today of -5,000 that nobody made.

Every period an account counts in no total is kept (`account_hide_periods`, #1974): hidden by the
reader or switched off, its first day and the day it counted again. While the account counts in
none, the history takes its balance on a stored day that counted it, outside every period, back off
the snapshot. The nightly snapshot of the day it left itself is written after that, so it never
held the account. An account out since a day nothing kept stays inside the stored days, as before.

Exact (#1849): whole euros, so the figures compare with `==`.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import local_tz, today_local
from app.models.account import HIDE_DAY_NOT_ON_FILE, Account
from app.models.account_hide_period import AccountHidePeriod
from app.models.net_worth_snapshot import NetWorthSnapshot
from app.services import net_worth_entries, net_worth_history
from app.services.net_worth import compute_net_worth_traced
from app.services.net_worth_history import LEG_ACCOUNT, History, Holding, NetWorthDay, resolve

pytestmark = pytest.mark.asyncio


def _value(day: NetWorthDay) -> float | None:
    """The day's exact figure as a number, None where it is withheld (#1849)."""
    return None if day.figure is None else float(day.figure.amount)


def _account(
    account_id: str, balance: float, *, hidden_on: date | None = None, kind: str = "savings"
) -> Account:
    today = today_local()
    return Account(
        id=account_id, iban=f"NL00HIDN{account_id[-6:]:0>10}", name=account_id, balance=balance,
        currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        manual_account_kind=kind, balance_source="provider",
        hidden_by_user=hidden_on is not None, hidden_on=hidden_on,
        created_at=datetime.combine(today - timedelta(days=40), datetime.min.time()),
    )


def _out_since(account_id: str, hidden_on: date) -> AccountHidePeriod:
    """The period the hide opened, as the flush writes it (`account_hide_period`)."""
    return AccountHidePeriod(account_id=account_id, hidden_on=hidden_on)


async def _ledger(db: AsyncSession, *, stored: float, hidden_on: date | None) -> date:
    """15,000 that counts and 5,000 the reader hid; one stored day ten days back, of `stored`."""
    today = today_local()
    db.add_all([
        _account("acc_1743_shown", 15000.0),
        _account("acc_1743_hiddn", 5000.0, hidden_on=hidden_on),
        NetWorthSnapshot(snapshot_date=today - timedelta(days=10), total_balance=stored),
    ])
    if hidden_on is not None:
        db.add(_out_since("acc_1743_hiddn", hidden_on))
    await db.commit()
    return today - timedelta(days=10)


async def test_a_stored_day_before_the_hide_leaves_the_account_out(
    db_session: AsyncSession,
) -> None:
    stored = await _ledger(db_session, stored=20000.0, hidden_on=today_local() - timedelta(days=2))
    live, _trace = await compute_net_worth_traced(db_session)
    day = await net_worth_history.net_worth_on(db_session, stored)

    assert live == 15000.0
    assert day.as_of == stored and not day.computed
    assert _value(day) == 15000.0
    assert _value(day) - live == 0.0
    assert day.less_hidden and not day.late_entry


async def test_the_series_reads_it_the_same(db_session: AsyncSession) -> None:
    stored = await _ledger(db_session, stored=20000.0, hidden_on=today_local() - timedelta(days=2))
    series = await net_worth_history.net_worth_series(
        db_session, from_date=stored, to_date=None, today=today_local()
    )
    assert [(point.day, _value(point)) for point in series] == [(stored, 15000.0)]


async def test_nothing_entered_the_window_either(db_session: AsyncSession) -> None:
    """The hidden account is in no point of the series any more, so it marks no entry: the change
    across the window is money, not a member gained."""
    stored = await _ledger(db_session, stored=20000.0, hidden_on=today_local() - timedelta(days=2))
    entries = await net_worth_entries.entries_in_window(
        db_session, from_date=stored, to_date=today_local()
    )
    assert entries == []


# WHAT CANNOT BE STATED IS NOT TAKEN OFF. A hidden account whose value on the stored day cannot be
# stated (a card whose sign was never established, a currency with no rate) withheld every stored
# day before its hide, and so blanked the line, the change and the reports over an account that
# counts nowhere. It now stays in the snapshot as measured, as one the walk does not know that day
# does, and withholds nothing.


async def test_a_hidden_card_with_no_sign_now_leaves_the_day_as_written(
    db_session: AsyncSession,
) -> None:
    """A synced card stood at -300 when the stored day of 14,700 was written. Overpaid since, it
    stands at +50, a sign never established, so its value that day cannot be stated either. Hidden
    since, it leaves the day as written, and it still marks its entry there."""
    today = today_local()
    stored = today - timedelta(days=10)
    db_session.add_all([
        _account("acc_1743_shown", 15000.0),
        _account("acc_1743_cardx", 50.0, hidden_on=today - timedelta(days=2), kind="card"),
        _out_since("acc_1743_cardx", today - timedelta(days=2)),
        NetWorthSnapshot(snapshot_date=stored, total_balance=14700.0),
    ])
    await db_session.commit()

    day = await net_worth_history.net_worth_on(db_session, stored)
    series = await net_worth_history.net_worth_series(
        db_session, from_date=stored, to_date=None, today=today
    )
    entries = await net_worth_entries.entries_in_window(
        db_session, from_date=stored, to_date=today
    )

    assert _value(day) == 14700.0 and not day.less_hidden
    assert [(point.day, _value(point)) for point in series] == [(stored, 14700.0)]
    assert [(entry.entry_date, entry.leg) for entry in entries] == [(stored, "account")]


@pytest.mark.parametrize(
    ("balance", "currency"),
    [(None, "EUR"), (-30_000, "USD")],
    ids=["no-sign", "no-rate"],
)
async def test_what_cannot_be_stated_stays_in_and_the_rest_comes_off(
    balance: int | None, currency: str
) -> None:
    """Two accounts hidden since: savings of 5,000, which comes off, and one that cannot be stated
    that day, which stays in. A stored 19,700 (15,000 shown, 5,000 saved, -300 on the other)
    reads 14,700."""
    stored = date(2026, 9, 21)
    hidden_on = date(2026, 9, 29)
    created = date(2026, 8, 1)
    gone = (
        Holding(
            leg=LEG_ACCOUNT, currency="EUR", created=created, balance=500_000,
            out=((hidden_on, None),),
        ),
        Holding(
            leg=LEG_ACCOUNT, currency=currency, created=created, balance=balance,
            out=((hidden_on, None),),
        ),
    )
    history = History(
        snapshots=((stored, 1_970_000),), holdings=(), base="EUR", quotes={}, gone=gone
    )
    day = resolve(history, stored)
    assert _value(day) == 14700.0 and day.less_hidden


async def test_the_card_says_an_account_hidden_since_was_taken_off(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The figure's panel says which figure a past day is: not the one recorded on that date when
    an account hidden since was taken off it (`net_worth_less_hidden`)."""
    stored = await _ledger(db_session, stored=20000.0, hidden_on=today_local() - timedelta(days=2))
    params = {"from_date": stored.isoformat(), "to_date": stored.isoformat()}
    summary = (await client.get("/api/v1/dashboard/summary", params=params)).json()
    assert summary["net_worth"] == 15000.0
    assert (summary["net_worth_late_entry"], summary["net_worth_less_hidden"]) == (False, True)


@pytest.mark.parametrize("days_before_the_stored_day", [0, 1])
async def test_a_stored_day_from_the_hide_on_never_held_it(
    db_session: AsyncSession, days_before_the_stored_day: int
) -> None:
    """The control: the nightly snapshot of the hide day, and every one after, was written without
    the account, so nothing comes off it."""
    hidden_on = today_local() - timedelta(days=10 + days_before_the_stored_day)
    stored = await _ledger(db_session, stored=15000.0, hidden_on=hidden_on)
    day = await net_worth_history.net_worth_on(db_session, stored)
    assert _value(day) == 15000.0
    assert not day.less_hidden


async def test_an_account_hidden_before_the_column_stays_in(db_session: AsyncSession) -> None:
    """No day on file: the stored day is read as it was written, today's behaviour. Hidden when the
    row was made, so no flush saw it leave the totals and no period opened."""
    stored = today_local() - timedelta(days=10)
    hidden = _account("acc_1743_hiddn", 5000.0)
    hidden.hidden_by_user = True
    db_session.add_all([
        _account("acc_1743_shown", 15000.0),
        hidden,
        NetWorthSnapshot(snapshot_date=stored, total_balance=20000.0),
    ])
    await db_session.commit()

    day = await net_worth_history.net_worth_on(db_session, stored)
    assert _value(day) == 20000.0


async def test_the_hide_records_its_day(client: AsyncClient, db_session: AsyncSession) -> None:
    """The hide and the delete of a synced account write the day; a restore keeps it, and a second
    delete keeps the first (`test_a_restore_and_a_second_hide_keep_the_first_day`)."""
    db_session.add_all([_account("acc_1743_route", 10.0), _account("acc_1743_deltd", 10.0)])
    await db_session.commit()

    resp = await client.patch("/api/v1/accounts/acc_1743_route", json={"hidden_by_user": True})
    assert resp.status_code == 200, resp.text
    row = await db_session.get(Account, "acc_1743_route")
    assert row is not None
    await db_session.refresh(row)
    assert row.hidden_on == today_local()

    resp = await client.delete("/api/v1/accounts/acc_1743_deltd")
    assert resp.status_code == 204, resp.text
    deleted = await db_session.get(Account, "acc_1743_deltd")
    assert deleted is not None
    await db_session.refresh(deleted)
    assert deleted.hidden_by_user is True and deleted.hidden_on == today_local()
    deleted.hidden_on = today_local() - timedelta(days=3)
    await db_session.commit()
    resp = await client.delete("/api/v1/accounts/acc_1743_deltd")
    assert resp.status_code == 204, resp.text
    await db_session.refresh(deleted)
    assert deleted.hidden_on == today_local() - timedelta(days=3)


# `accounts.hidden_on` STAYS THE FIRST HIDE DAY, through a restore and a second hide: the code
# before #1974, which a code-only rollback puts back, reads it. The history reads the periods out.


async def _hide(client: AsyncClient, account_id: str, hidden: bool) -> None:
    resp = await client.patch(f"/api/v1/accounts/{account_id}", json={"hidden_by_user": hidden})
    assert resp.status_code == 200, resp.text


async def test_a_restore_and_a_second_hide_keep_the_first_day(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    first = today_local() - timedelta(days=8)
    db_session.add(_account("acc_1743_twice", 10.0, hidden_on=first))
    await db_session.commit()
    row = await db_session.get(Account, "acc_1743_twice")
    assert row is not None

    await _hide(client, "acc_1743_twice", False)
    await db_session.refresh(row)
    assert (row.hidden_by_user, row.hidden_on) == (False, first)

    await _hide(client, "acc_1743_twice", True)
    await db_session.refresh(row)
    assert (row.hidden_by_user, row.hidden_on) == (True, first)

    await _hide(client, "acc_1743_twice", False)
    resp = await client.delete("/api/v1/accounts/acc_1743_twice")
    assert resp.status_code == 204, resp.text
    await db_session.refresh(row)
    assert (row.hidden_by_user, row.hidden_on) == (True, first)


async def test_an_account_switched_off_before_any_day_was_kept_enters_as_before(
    db_session: AsyncSession,
) -> None:
    """Restored from a hide, then switched off on a day nothing kept: no period is open, so
    nothing takes it off a stored day, and it marks its entry as any inactive account does."""
    today = today_local()
    stored = today - timedelta(days=10)
    restored = _account("acc_1743_rstrd", 5000.0)
    restored.hidden_on = today - timedelta(days=8)
    restored.is_active = False
    db_session.add_all([
        _account("acc_1743_shown", 15000.0),
        restored,
        NetWorthSnapshot(snapshot_date=stored, total_balance=20000.0),
    ])
    await db_session.commit()

    day = await net_worth_history.net_worth_on(db_session, stored)
    entries = await net_worth_entries.entries_in_window(
        db_session, from_date=stored, to_date=today
    )
    assert _value(day) == 20000.0
    assert [(entry.entry_date, entry.leg) for entry in entries] == [(stored, "account")]


# EVERY PERIOD OUT IS KEPT (#1974). Only the first hide had a day, so an account hidden, restored and
# hidden again stayed inside the stored days written while it counted again, and the change over
# such a day read as a loss nobody made. An account switched off had no day at all. Each period it
# counted in no total is now kept, whoever took it out: the reader's hide, a switch-off, the sync.


def _at_noon(day: date) -> datetime:
    return datetime.combine(day, time(12), tzinfo=local_tz())


async def _patch(client: AsyncClient, account_id: str, body: dict[str, bool]) -> None:
    resp = await client.patch(f"/api/v1/accounts/{account_id}", json=body)
    assert resp.status_code == 200, resp.text


@pytest.mark.parametrize(
    ("field", "out", "back"),
    [("hidden_by_user", True, False), ("is_active", False, True)],
    ids=["hidden", "switched-off"],
)
async def test_out_back_a_stored_day_and_out_again_is_no_loss(
    client: AsyncClient, db_session: AsyncSession, field: str, out: bool, back: bool
) -> None:
    """The issue's case. Out eight days ago, back five days ago, a stored day of 20,000 four days
    ago while it counted again, and out again today: the change over that day is no loss. The
    stored day before the first period held it too, and so did the one of the day it came back
    (written at 23:55); the one inside the period never did."""
    today = today_local()
    db_session.add_all([
        _account("acc_1974_shown", 15000.0),
        _account("acc_1974_twice", 5000.0),
        NetWorthSnapshot(snapshot_date=today - timedelta(days=10), total_balance=20000.0),
        NetWorthSnapshot(snapshot_date=today - timedelta(days=6), total_balance=15000.0),
        NetWorthSnapshot(snapshot_date=today - timedelta(days=5), total_balance=20000.0),
        NetWorthSnapshot(snapshot_date=today - timedelta(days=4), total_balance=20000.0),
    ])
    await db_session.commit()
    for days_ago, value in ((8, out), (5, back)):
        with time_machine.travel(_at_noon(today - timedelta(days=days_ago)), tick=False):
            await _patch(client, "acc_1974_twice", {field: value})
    await _patch(client, "acc_1974_twice", {field: out})
    periods = await db_session.execute(
        select(AccountHidePeriod.hidden_on, AccountHidePeriod.restored_on)
        .where(AccountHidePeriod.account_id == "acc_1974_twice")
        .order_by(AccountHidePeriod.hidden_on)
    )
    assert periods.tuples().all() == [
        (today - timedelta(days=8), today - timedelta(days=5)), (today, None)
    ]

    live, _trace = await compute_net_worth_traced(db_session)
    stored = await net_worth_history.net_worth_on(db_session, today - timedelta(days=4))
    assert live == 15000.0
    # The change over that day: none, where it read -5,000.
    assert _value(stored) == live
    assert stored.less_hidden

    days = [today - timedelta(days=back) for back in (10, 6, 5, 4)]
    values = [_value(await net_worth_history.net_worth_on(db_session, day)) for day in days]
    series = await net_worth_history.net_worth_series(
        db_session, from_date=days[0], to_date=None, today=today
    )
    assert values == [15000.0, 15000.0, 15000.0, 15000.0]
    assert [(point.day, _value(point)) for point in series] == list(zip(days, values, strict=True))
    entries = await net_worth_entries.entries_in_window(
        db_session, from_date=days[0], to_date=today
    )
    assert entries == []


async def test_an_account_the_sync_switches_off_leaves_the_stored_days(
    db_session: AsyncSession,
) -> None:
    """The sync writes `is_active` itself, past the route (a duplicate it folds into the account it
    belongs to). The day is kept on the flush, so that account leaves the stored days as well."""
    stored = await _ledger(db_session, stored=20000.0, hidden_on=None)
    counted = await db_session.get(Account, "acc_1743_hiddn")
    assert counted is not None
    counted.is_active = False
    await db_session.commit()

    day = await net_worth_history.net_worth_on(db_session, stored)
    assert _value(day) == 15000.0 and day.less_hidden


async def test_hidden_before_any_day_was_kept_comes_off_the_days_after_its_restore(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Hidden on a day nothing kept, restored five days ago and hidden again today. The stored day
    before the restore is read as written, since nothing says whether it held the account, and the
    account still marks its entry there; the one after the restore held it, and comes off."""
    today = today_local()
    hidden = _account("acc_1743_hiddn", 5000.0)
    hidden.hidden_by_user = True
    db_session.add_all([
        _account("acc_1743_shown", 15000.0),
        hidden,
        NetWorthSnapshot(snapshot_date=today - timedelta(days=6), total_balance=15000.0),
        NetWorthSnapshot(snapshot_date=today - timedelta(days=4), total_balance=20000.0),
    ])
    await db_session.commit()
    with time_machine.travel(_at_noon(today - timedelta(days=5)), tick=False):
        await _hide(client, "acc_1743_hiddn", False)
    await _hide(client, "acc_1743_hiddn", True)
    periods = await db_session.execute(
        select(AccountHidePeriod.hidden_on, AccountHidePeriod.restored_on)
        .where(AccountHidePeriod.account_id == "acc_1743_hiddn")
        .order_by(AccountHidePeriod.hidden_on)
    )
    assert periods.tuples().all() == [
        (HIDE_DAY_NOT_ON_FILE, today - timedelta(days=5)), (today, None)
    ]

    before = await net_worth_history.net_worth_on(db_session, today - timedelta(days=6))
    after = await net_worth_history.net_worth_on(db_session, today - timedelta(days=4))
    assert (_value(before), before.less_hidden) == (15000.0, False)
    assert (_value(after), after.less_hidden) == (15000.0, True)
    entries = await net_worth_entries.entries_in_window(
        db_session, from_date=today - timedelta(days=6), to_date=today
    )
    assert [(entry.entry_date, entry.leg) for entry in entries] == [
        (today - timedelta(days=6), "account")
    ]
