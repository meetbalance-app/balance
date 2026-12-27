"""An import that lands while a re-file is running is filed all the same (#1456).

`recategorize_all` runs one at a time behind a module lock, and a caller that found the lock held
used to `return 0`, with one info line to say so. The import calls it exactly that way, over the
rows it has just written, so an import during the Settings re-file or a sync's categorisation phase
left those rows uncategorised. The running walk did not make up for it: it goes up `Transaction.id`
in batches and never comes back for a row that lands behind its position, and an import id is a
hash, so which rows landed behind it was chance.

This test builds that moment rather than simulating it. A real full re-file is held right after its
first batch, so it owns the lock and its position is the one row that was already there. Two rows
are then imported through the endpoint, the id of one sorting before that position and the other
after it, and the re-file is let go. Before the fix the row ahead of the position was filed by the
running walk and the row behind it stayed uncategorised; now the import waits its turn and files
both.
"""

from __future__ import annotations

import asyncio
from datetime import date
from decimal import Decimal
from typing import Literal

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.rule import Rule
from app.models.transaction import Transaction
from app.services import categorization
from app.services.statement_formats import import_txn_id
from tests.conftest import TestAsyncSessionLocal

ACCOUNT = "acc_refile"
BAKER = "Bakkerij Jansen"
ROWS = ((date(2026, 5, 10), -4.25, "Bread"), (date(2026, 5, 11), -6.80, "Cake"))
CSV = "booking_date,amount,counterparty_name,description\n" + "".join(
    f"{day.isoformat()},{amount:.2f},{BAKER},{description}\n" for day, amount, description in ROWS
)


class _WatchedLock(asyncio.Lock):
    """The module's lock, plus a flag for a caller that had to queue for it.

    Without the flag the test would have to guess when the import has reached the lock, and a guess
    that comes too early lets the re-file finish first: the import then runs alone and the test
    passes without having measured a wait. A fresh lock per test also keeps the module's own lock
    from being bound to this test's event loop.
    """

    def __init__(self) -> None:
        super().__init__()
        self.queued = asyncio.Event()

    async def acquire(self) -> Literal[True]:
        if self.locked():
            self.queued.set()
        return await super().acquire()


@pytest.mark.asyncio
async def test_an_import_during_a_refile_files_both_sides_of_its_position(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock = _WatchedLock()
    monkeypatch.setattr(categorization, "_recategorize_lock", lock)

    # The ids the import will write, computed the way the route computes them, so that the one row
    # already there can sit between them: once the re-file has walked it, one new row lies behind
    # the walk and one ahead of it.
    behind, ahead = sorted(
        import_txn_id(ACCOUNT, day, Decimal(repr(amount)), None, BAKER, description)
        for day, amount, description in ROWS
    )
    position = f"{behind}_position"
    assert behind < position < ahead

    db_session.add(
        Account(
            id=ACCOUNT,
            iban="NL01BANK0123456789",
            name="Import Target",
            balance=0.0,
            currency="EUR",
            is_active=True,
            is_manual=True,
            manual_account_kind="checking",
        )
    )
    db_session.add(
        Rule(pattern=BAKER, match_field="counterparty_name", category_id="cat_dining",
             priority=100, is_active=True)
    )
    db_session.add(
        Transaction(
            id=position, account_id=ACCOUNT, booking_date=date(2026, 5, 1), amount=-3.10,
            currency="EUR", counterparty_name=BAKER, description="Rolls",
            is_manual_override=False, is_locked_by_user=False, is_internal_transfer=False,
        )
    )
    await db_session.commit()

    # The re-file is held right after its first batch: it owns the lock, and the next row it asks
    # for is the first one after `position`.
    walked = asyncio.Event()
    let_go = asyncio.Event()
    real_apply = categorization.apply_categorization

    async def apply_then_hold(
        session: AsyncSession, transactions: list[Transaction], **kwargs: object
    ) -> int:
        # The re-sort passes its run's shared-IBAN cache along (#1378); the stub hands it on.
        changed = await real_apply(session, transactions, **kwargs)
        if not walked.is_set():
            walked.set()
            await let_go.wait()
        return changed

    monkeypatch.setattr(categorization, "apply_categorization", apply_then_hold)

    async with TestAsyncSessionLocal() as refile_session:
        refile = asyncio.create_task(
            categorization.recategorize_all(refile_session, refresh_subscriptions=False)
        )
        try:
            await asyncio.wait_for(walked.wait(), timeout=10)
            importing = asyncio.create_task(
                client.post(
                    "/api/v1/transactions/import",
                    data={"account_id": ACCOUNT},
                    files={"file": ("import.csv", CSV.encode("utf-8"), "text/csv")},
                )
            )
            queued = asyncio.create_task(lock.queued.wait())
            await asyncio.wait({importing, queued}, timeout=10, return_when=asyncio.FIRST_COMPLETED)
            queued.cancel()
            # Queued on the lock and still running: not finished before the re-file was let go.
            waited = lock.queued.is_set() and not importing.done()
        finally:
            let_go.set()
        response = await asyncio.wait_for(importing, timeout=30)
        await asyncio.wait_for(refile, timeout=30)

    assert response.status_code == 200, response.text
    assert response.json()["imported"] == 2

    filed = dict(
        (
            await db_session.execute(
                select(Transaction.id, Transaction.category_id).where(
                    Transaction.account_id == ACCOUNT
                )
            )
        ).all()
    )
    # The ids reasoned about above are the ids the import wrote; otherwise nothing below measures
    # the position at all.
    assert set(filed) == {position, behind, ahead}
    assert filed[position] == "cat_dining"  # the re-file's own row
    # Ahead of the position: the running walk reached this one even before the fix.
    assert filed[ahead] == "cat_dining"
    # Behind it: this is the row the skipped call left uncategorised.
    assert filed[behind] == "cat_dining", "the row behind the running re-file's position was not filed"
    assert waited, "the import finished before the running re-file let go of the lock"
