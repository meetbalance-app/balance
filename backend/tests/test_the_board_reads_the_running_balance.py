"""The board's own figures come from the running balance, not from the columns the close writes.

THIS FILE EXISTS BECAUSE FALSIFICATION FOUND IT MISSING. B2 was written, the suite was green, and
then each new claim was deliberately broken to prove it bit. Two did not: putting
`envelope.opening_balance` and `envelope.closing_balance` back into the serializer — undoing the
central change of B2 — left every test passing. Everything around it was covered (the derivation
itself, the pool, the put-aside balance, the target suggestion) and the one wire the reader
actually looks at was not.

So the test is the one shape that cannot pass by accident: the stored columns are filled with
figures that are impossible under any reading of the data, and the board is asked for the same
answer it would give if they were absent. A serializer reading a stored column returns 9999.

`status` is `closed` on purpose. `ensure_month_envelopes` refolds spend and closing balance on OPEN
rows, which would quietly repair the poison before the assertion could see it; a closed row keeps
what it was given, and a closed month is also the case that matters most — the designer's ruling of
9 September 2026 is that a past month may be corrected and the correction works through.
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio

_PREVIOUS = "2026-05"
_MONTH = "2026-06"
_CID = "cat_running"


async def _seed(db: AsyncSession) -> None:
    """One envelope on the board, two months, with the second month's stored columns poisoned."""
    db.add(
        Account(
            id="acc_run", iban="NL91SPNRUNN00001", name="Payment account",
            balance=0.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    # The test database ships nine budgeted categories; a board holding them measures theirs too.
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db.add(Category(id=_CID, name="Running", monthly_budget=100.0))
    await db.flush()

    # May: 300 assigned, 100 really spent -> 200 available, which is June's opening.
    db.add(
        BudgetEnvelope(
            id="env_run_may", month_key=_PREVIOUS, category_id=_CID,
            opening_balance=0.0, budgeted_amount=300.0, spent_amount=100.0,
            rollover_in=0.0, rollover_out=0.0, closing_balance=200.0, status="closed",
        )
    )
    # June: 100 assigned, 40 really spent -> 200 + 100 - 40 = 260 available.
    #
    # EVERY STORED COLUMN IS A LIE, and each is a different lie so a single wrong reader cannot
    # land on the right answer by luck.
    db.add(
        BudgetEnvelope(
            id="env_run_jun", month_key=_MONTH, category_id=_CID,
            opening_balance=9999.0, budgeted_amount=100.0, spent_amount=8888.0,
            rollover_in=7777.0, rollover_out=-4444.0, closing_balance=-1111.0, status="closed",
        )
    )
    for tid, day, amount in (
        ("txn_run_may", date(2026, 5, 9), -100.0),
        ("txn_run_jun", date(2026, 6, 9), -40.0),
    ):
        db.add(
            Transaction(
                id=tid, account_id="acc_run", booking_date=day, value_date=day,
                amount=amount, currency="EUR", category_id=_CID,
                counterparty_name="Winkel", is_internal_transfer=False,
            )
        )
    await db.commit()


async def _row(client: AsyncClient) -> dict:
    payload = (
        await client.get("/api/v1/budgets/envelopes", params={"month_key": _MONTH})
    ).json()
    return next(item for item in payload["items"] if item["category_id"] == _CID)


async def test_the_opening_is_last_month_s_available_not_the_stored_column(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """THE CENTRE OF B2. May ended on 200, so June opens on 200 — and the row says 9999."""
    await _seed(db_session)

    assert (await _row(client))["opening_balance"] == pytest.approx(200.0)


async def test_the_spend_is_folded_fresh_even_on_a_month_that_was_closed(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A closed month used to keep the spend it was closed with. Her ruling of 9 September 2026 is
    that a past month may be corrected, and a correction that does not reach the figure is not a
    correction."""
    await _seed(db_session)

    assert (await _row(client))["spent_amount"] == pytest.approx(40.0)


async def test_the_available_is_the_three_terms_and_not_the_closing_balance(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """200 opened + 100 assigned - 40 spent = 260. The stored closing balance says -1111."""
    await _seed(db_session)

    assert (await _row(client))["available_amount"] == pytest.approx(260.0)


async def test_the_close_s_own_columns_are_off_the_wire(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """`rollover_in`, `rollover_out` and `closing_balance` are gone rather than derived into
    something plausible. A field that still arrives is a field a client will read, and there is no
    figure any of the three could carry that would be true under a running balance: the carry IS
    the opening balance, nothing rolls out, and the closing balance and the available were always
    the same number under two names."""
    await _seed(db_session)
    row = await _row(client)

    assert "rollover_in" not in row
    assert "rollover_out" not in row
    assert "closing_balance" not in row


async def test_a_correction_to_a_past_month_reaches_every_month_after_it(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """HER §9 IN ONE ASSERTION: *"je bladert terug, je past een bedrag aan, en dat werkt door in
    elke maand erna."* Under the old engine May was closed and refused the change outright."""
    await _seed(db_session)
    before = (await _row(client))["available_amount"]

    response = await client.post(
        "/api/v1/budgets/envelopes/allocate",
        json={"month_key": _PREVIOUS, "category_id": _CID, "amount": 50.0},
    )
    assert response.status_code == 200, response.text

    after = (await _row(client))["available_amount"]
    assert after - before == pytest.approx(50.0)
