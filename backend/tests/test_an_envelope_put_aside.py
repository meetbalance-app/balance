"""Putting an envelope aside, and what that does and does not reach (designer's V5).

THE WHOLE DESIGN IS IN WHAT IT DOES NOT DO, so that is what these ask. Hiding must take an envelope
out of every figure on ONE screen and out of nothing else: the category stays choosable, the
balance stays where it was, and archiving stays a separate fact.

Her case is the one that decides it -- a wedding envelope is over, its balance is not empty, and a
late invoice can still land on it. If hiding reached the picker, that invoice could not be filed.
"""

from __future__ import annotations

from datetime import date

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction

# June is the month we are in where a figure counts its plan: a recorded past month without its row
# reads 0 assigned (#2260), and there would be no 300 to take out.
_IN_JUNE = "2026-06-20 12:00:00"


async def _seed(db: AsyncSession) -> None:
    db.add(
        Account(
            id="acc_hide", iban="NL91SPNHIDE000001", name="Payment account",
            balance=0.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db.add(
        Category(id="cat_wedding", name="Wedding", monthly_budget=300.0, is_archived=False)
    )
    db.add(
        BudgetEnvelope(
            id="env_wedding_may", month_key="2026-05", category_id="cat_wedding",
            opening_balance=0.0, budgeted_amount=300.0, spent_amount=88.0,
            closing_balance=212.0, rollover_in=0.0, rollover_out=0.0, status="open",
        )
    )
    # THE SPEND HAS TO BE REAL SINCE B2. What a put-aside envelope kept is derived from the
    # transactions now, not read off `closing_balance`, so a hand-written 88 on the row is simply
    # not seen and the balance comes back as the full 300. Same trap `test_envelope_targets` names
    # for `ensure_month_envelopes`; it reaches this screen too now.
    db.add(
        Transaction(
            id="txn_wedding_may", account_id="acc_hide",
            booking_date=date(2026, 5, 14), value_date=date(2026, 5, 14),
            amount=-88.0, currency="EUR", category_id="cat_wedding",
            counterparty_name="Bloemist", is_internal_transfer=False,
        )
    )
    await db.commit()


async def _hide(client: AsyncClient, hidden: bool = True) -> None:
    resp = await client.patch(
        "/api/v1/categories/cat_wedding", json={"is_hidden_from_budgets": hidden}
    )
    assert resp.status_code == 200, resp.text


@pytest.mark.asyncio
@time_machine.travel(_IN_JUNE, tick=False)
async def test_a_hidden_envelope_is_in_none_of_the_month_s_figures(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """No row for the month means outside budgeted, spent, available and every filter -- not
    "shown greyed out", which would still be inside the sums."""
    await _seed(db_session)
    before = (await client.get("/api/v1/budgets/envelopes", params={"month_key": "2026-06"})).json()
    assert any(i["category_id"] == "cat_wedding" for i in before["items"])
    budgeted_before = before["total_budgeted"]

    await _hide(client)

    after = (await client.get("/api/v1/budgets/envelopes", params={"month_key": "2026-06"})).json()
    assert not any(i["category_id"] == "cat_wedding" for i in after["items"])
    assert after["total_budgeted"] == pytest.approx(budgeted_before - 300.0)


@pytest.mark.asyncio
async def test_it_is_listed_apart_with_the_balance_it_kept(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)
    await _hide(client)

    board = (await client.get("/api/v1/budgets/envelopes", params={"month_key": "2026-06"})).json()
    hidden = {row["category_id"]: row for row in board["hidden"]}

    assert "cat_wedding" in hidden
    # 300 budgeted minus 88 spent, from the last row it has -- hiding writes nothing.
    assert hidden["cat_wedding"]["balance"] == pytest.approx(212.0)


@pytest.mark.asyncio
async def test_the_category_stays_choosable_everywhere_else(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """HER CASE. A late invoice can still land on a wedding that is over, so hiding may not reach
    the picker. `is_archived` is the flag that does, and it stays where it was."""
    await _seed(db_session)
    await _hide(client)

    categories = (await client.get("/api/v1/categories")).json()
    rows = categories if isinstance(categories, list) else categories["items"]
    wedding = next(c for c in rows if c["id"] == "cat_wedding")
    assert wedding["is_archived"] is False

    db_session.add(
        Transaction(
            id="txn_late_invoice", account_id="acc_hide", booking_date=date(2026, 6, 3),
            value_date=date(2026, 6, 3), amount=-120.0, currency="EUR",
            category_id="cat_wedding",
        )
    )
    await db_session.commit()
    filed = (
        await client.get("/api/v1/transactions", params={"category_id": "cat_wedding"})
    ).json()
    assert any(t["id"] == "txn_late_invoice" for t in filed["items"])


@pytest.mark.asyncio
async def test_bringing_it_back_puts_it_where_it_was(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)
    before = (await client.get("/api/v1/budgets/envelopes", params={"month_key": "2026-06"})).json()

    await _hide(client)
    await _hide(client, hidden=False)

    after = (await client.get("/api/v1/budgets/envelopes", params={"month_key": "2026-06"})).json()
    assert after["total_budgeted"] == pytest.approx(before["total_budgeted"])
    assert after["hidden"] == []
    assert any(i["category_id"] == "cat_wedding" for i in after["items"])


@pytest.mark.asyncio
async def test_an_archived_category_is_not_on_this_line_at_all(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The designer's rule of 8 September 2026 (#949): "een gearchiveerde categorie staat hier
    helemaal niet, ook niet onder deze regel"."""
    await _seed(db_session)
    await _hide(client)
    archived = await client.patch(
        "/api/v1/categories/cat_wedding", json={"is_archived": True}
    )
    assert archived.status_code == 200, archived.text

    board = (await client.get("/api/v1/budgets/envelopes", params={"month_key": "2026-06"})).json()

    assert board["hidden"] == []
    assert not any(i["category_id"] == "cat_wedding" for i in board["items"])
