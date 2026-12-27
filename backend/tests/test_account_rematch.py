"""An account change re-sorts what the matcher wrote, and a quick change joins the waiting run (#1529).

Measured on a copy of production on 25 September 2026, 26,000 rows: marking an account one's own ran
the matcher (1.1–2.2 s) and then re-sorted every row (60–127 s) to change none of them, and three
quick changes ran four full passes in a row. The tests here want a change that pairs nothing to
re-sort nothing; a change that pairs two rows to re-sort those two and no other; a row written in
the run's own first second to be read back; and three quick changes to give one run going and one
waiting, never two at once.
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services import account_rematch

pytestmark = pytest.mark.asyncio

_OWN_IBAN = "NL00RMA0000000000001"
_OTHER_IBAN = "NL00RMB0000000000002"
_SHOP_IBAN = "NL00SHP0000000000003"
_DAY = date(2026, 3, 10)
# Stated rather than left to the server default, which stamps the moment the test runs: inside the
# rematch's window, where a row reads as one the matcher has just written.
_WRITTEN_BEFORE = datetime(2026, 1, 1, 12, 0)


@pytest.fixture(autouse=True)
def _fresh_queue(monkeypatch: pytest.MonkeyPatch) -> None:
    """A lock and a count of this test's own: the module's lock is never bound to another test's
    event loop, and no count left behind makes a change look like one to fold in."""
    monkeypatch.setattr(account_rematch, "_lock", asyncio.Lock())
    monkeypatch.setattr(account_rematch, "_callers", 0)


def _row(tid: str, account_id: str, amount: float, counterparty_iban: str, counterparty_name: str) -> Transaction:
    return Transaction(
        id=tid, account_id=account_id, booking_date=_DAY, value_date=_DAY, amount=amount,
        currency="EUR", counterparty_iban=counterparty_iban, counterparty_name=counterparty_name,
        description="Omschrijving", is_internal_transfer=False, is_manual_override=False,
        created_at=_WRITTEN_BEFORE, updated_at=_WRITTEN_BEFORE,
    )


async def _ledger(db: AsyncSession, *, with_pair: bool) -> None:
    """A current account that is one's own, a savings account that is not yet, one purchase — and,
    with `with_pair`, a transfer between the two that pairs once the savings account is own."""
    db.add_all(
        [
            Account(id="rm-own", iban=_OWN_IBAN, name="Betaalrekening", balance=0.0, currency="EUR",
                    is_active=True, is_manual=False, is_own_account=True),
            Account(id="rm-other", iban=_OTHER_IBAN, name="Spaarrekening", balance=0.0, currency="EUR",
                    is_active=True, is_manual=False, is_own_account=False),
        ]
    )
    rows = [_row("rm-shop", "rm-own", -12.5, _SHOP_IBAN, "Bakker de Vries")]
    if with_pair:
        rows += [
            _row("rm-debit", "rm-own", -50.0, _OTHER_IBAN, "Spaarrekening"),
            _row("rm-credit", "rm-other", 50.0, _OWN_IBAN, "Betaalrekening"),
        ]
    db.add_all(rows)
    await db.commit()


async def test_own_account_on_and_off_with_nothing_to_pair_re_sorts_nothing(
    client: AsyncClient,
    db_session: AsyncSession,
    own_session: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The acceptance of #1529. The categoriser reads no account's ownership, so a change that pairs
    nothing leaves it nothing to re-sort; the whole-table pass that followed anyway cost 60–127 s on
    production and changed 0 rows."""
    await _ledger(db_session, with_pair=False)
    read_back: list[set[str]] = []
    real_changed_since = account_rematch.changed_since

    async def watched(session: AsyncSession, since: datetime) -> set[str]:
        written = await real_changed_since(session, since)
        read_back.append(written)
        return written

    monkeypatch.setattr(account_rematch, "changed_since", watched)
    apply = AsyncMock(return_value=0)
    with patch("app.services.categorization.apply_categorization", apply):
        for own in (True, False):
            resp = await client.patch("/api/v1/accounts/rm-other", json={"is_own_account": own})
            assert resp.status_code == 200, resp.text

    # Both runs got as far as the read-back, so the matcher ran to its end twice and wrote nothing.
    assert read_back == [set(), set()]
    assert apply.await_count == 0, "the ledger was re-sorted after a change that paired nothing"


async def test_a_change_that_pairs_two_rows_re_sorts_those_two(
    client: AsyncClient, db_session: AsyncSession, own_session: None
) -> None:
    """The pair the change makes has to leave spending, so its two rows are re-sorted; the purchase
    beside them, which the change did not touch, is not. A ledger this small is matched inside the
    second its run started, which is where a window from the start itself finds nothing."""
    await _ledger(db_session, with_pair=True)
    re_sorted: list[str] = []

    async def apply(session: AsyncSession, transactions: list[Transaction], **_: object) -> int:
        re_sorted.extend(row.id for row in transactions)
        return 0

    with patch("app.services.categorization.apply_categorization", apply):
        resp = await client.patch("/api/v1/accounts/rm-other", json={"is_own_account": True})
        assert resp.status_code == 200, resp.text

    db_session.expire_all()
    debit = await db_session.get(Transaction, "rm-debit")
    assert debit is not None
    assert debit.is_internal_transfer and debit.matched_transfer_id == "rm-credit"
    assert sorted(re_sorted) == ["rm-credit", "rm-debit"]


async def test_a_row_written_in_the_runs_first_second_is_read_back(db_session: AsyncSession) -> None:
    """SQLite stamps `updated_at` as whole-second text, and a bound datetime carries six decimals,
    so it sorts ABOVE a stamp of its own second. Read back from the start itself, a row written in
    that second is missed; from a second early it is found — and rows written long before still
    are not."""
    await _ledger(db_session, with_pair=True)
    since = account_rematch.window_start()

    row = await db_session.get(Transaction, "rm-shop")
    assert row is not None
    row.notes = "written now"

    assert await account_rematch.changed_since(db_session, since) == {"rm-shop"}


async def test_three_quick_changes_give_one_run_going_and_one_waiting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The first change runs. The second waits, because the run going may have read the accounts
    before it. The third needs no run of its own: the waiting one has not read anything yet. Each
    used to queue a full pass, one after the other."""
    let_go = asyncio.Event()
    started = 0
    at_once = 0
    most_at_once = 0

    async def held_run() -> None:
        nonlocal started, at_once, most_at_once
        started += 1
        at_once += 1
        most_at_once = max(most_at_once, at_once)
        await let_go.wait()
        at_once -= 1

    monkeypatch.setattr(account_rematch, "rematch_once", held_run)

    first = asyncio.create_task(account_rematch.request_rematch())
    await asyncio.sleep(0)
    assert started == 1, "the first change did not start its run"
    second = asyncio.create_task(account_rematch.request_rematch())
    third = asyncio.create_task(account_rematch.request_rematch())
    await asyncio.sleep(0)
    assert account_rematch._callers == 2, "one run going and one waiting"
    assert third.done() and third.result() is False, "the third change queued a run of its own"

    let_go.set()
    assert await asyncio.gather(first, second, third) == [True, True, False]
    assert started == 2
    assert most_at_once == 1, "two rematches ran at once"
