"""What a month costs, and what is likely to come in — the designer's decision 1 of 10 September.

WHY IT IS A SENTENCE AND NOT A FIFTH GAUGE, which is also why both figures live on the board rather
than in the screen: the four gauges answer *how am I doing*, and this answers *what kind of month is
this*. She refused the fifth cell for that reason and refused an input field for the income, and
both refusals only hold if the two figures are computed once, on the server, from the same rows the
gauges came from.

The cases below are the ones where a second reading of the eight kinds could grow: a cost that
counts what is already assigned (it must not), a snoozed target that still costs (it must not), and
an income estimate that cannot tell "no history" from "no income".
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import budget_envelopes

pytestmark = pytest.mark.asyncio

_MONTH = "2026-06"


async def _account(db: AsyncSession) -> None:
    db.add(
        Account(
            id="acc_cost", iban="NL91SPNACOST00001", name="Payment account",
            balance=0.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    await db.flush()


async def _envelope(db: AsyncSession, cid: str, *, budgeted: float = 0.0) -> None:
    db.add(
        BudgetEnvelope(
            id=f"env_cost_{cid}",
            month_key=_MONTH,
            category_id=cid,
            opening_balance=0.0,
            budgeted_amount=budgeted,
            spent_amount=0.0,
            closing_balance=budgeted,
            status="open",
        )
    )


async def _target(db: AsyncSession, cid: str, **kw: object) -> Category:
    cat = Category(id=cid, name=f"Envelope {cid}", monthly_budget=0.0, **kw)
    db.add(cat)
    await db.flush()
    return cat


async def _board(client: AsyncClient) -> dict[str, object]:
    resp = await client.get(f"/api/v1/budgets/envelopes?month_key={_MONTH}")
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _inflow(
    db: AsyncSession, month_key: str, amount: float, *, tag: str, day: int = 5
) -> None:
    on = date(int(month_key[:4]), int(month_key[5:7]), day)
    db.add(
        Transaction(
            id=f"txn_cost_{tag}",
            account_id="acc_cost",
            booking_date=on,
            value_date=on,
            amount=amount,
            currency="EUR",
        )
    )


async def test_the_month_costs_what_the_targets_ask_before_anything_is_assigned(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """THE FIGURE IS GROSS, and that is the whole difference from the fourth gauge beside it.

    "Tot streefbedrag" is what is still missing; this is what the month asks for whether or not any
    of it has been found yet. The fixture makes the two disagree on purpose: one envelope is fully
    assigned and one is empty, so a cost that read `target_needed` unchanged would report half.
    """
    await _account(db_session)
    await _target(db_session, "cat_cost_rent", target_amount=900.0, target_type="monthly")
    await _envelope(db_session, "cat_cost_rent", budgeted=900.0)
    await _target(db_session, "cat_cost_food", target_amount=400.0, target_type="refill")
    await _envelope(db_session, "cat_cost_food", budgeted=0.0)
    await db_session.commit()

    board = await _board(client)

    assert board["month_cost"] == pytest.approx(1300.0)
    assert board["total_to_target"] == pytest.approx(400.0)


async def test_each_cadence_costs_its_own_month(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """One reading of the eight kinds, not a second one. A week is 4.35 of a month and a year is
    twelve of them, and a balance target with no deadline costs no particular month anything."""
    await _account(db_session)
    await _target(db_session, "cat_cost_week", target_amount=100.0, target_type="weekly")
    await _envelope(db_session, "cat_cost_week")
    await _target(db_session, "cat_cost_year", target_amount=600.0, target_type="yearlySetAside")
    await _envelope(db_session, "cat_cost_year")
    await _target(db_session, "cat_cost_pot", target_amount=5000.0, target_type="balance")
    await _envelope(db_session, "cat_cost_pot")
    await db_session.commit()

    board = await _board(client)

    assert board["month_cost"] == pytest.approx(round(4.35 * 100.0, 2) + 50.0)


async def test_a_snoozed_target_costs_this_month_nothing(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """It falls out for free, because the cost reads the same function the gauge does. The second
    envelope is there so the case cannot pass on a board that costs nothing at all."""
    await _account(db_session)
    await _target(
        db_session,
        "cat_cost_skipped",
        target_amount=900.0,
        target_type="monthly",
        target_snoozed_month=_MONTH,
    )
    await _envelope(db_session, "cat_cost_skipped")
    await _target(db_session, "cat_cost_kept", target_amount=120.0, target_type="monthly")
    await _envelope(db_session, "cat_cost_kept")
    await db_session.commit()

    board = await _board(client)

    assert board["month_cost"] == pytest.approx(120.0)


async def test_expected_income_averages_the_three_months_before_this_one(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Her window, and the sentence names it out loud so the figure reads as an estimate.

    3000 in each of the three months before June is 3000 a month. The fourth month back is 9000 and
    must not move the answer — a window that reached further would make the sentence untrue rather
    than merely different.
    """
    await _account(db_session)
    for delta in (1, 2, 3):
        month = budget_envelopes.shift_month_key(_MONTH, -delta)
        await _inflow(db_session, month, 3000.0, tag=f"in{delta}")
    await _inflow(db_session, budget_envelopes.shift_month_key(_MONTH, -4), 9000.0, tag="old")
    await db_session.commit()

    board = await _board(client)

    assert board["expected_income"] == pytest.approx(3000.0)


async def test_money_going_out_is_not_income(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The estimate reads the direction of the money, not a category tree — five conventions for
    "this is income" exist in this repo and they disagree with each other."""
    await _account(db_session)
    month = budget_envelopes.shift_month_key(_MONTH, -1)
    await _inflow(db_session, month, 3000.0, tag="salary")
    # On the 1st of the window's first month, so the ledger has seen all three whole (#1622).
    await _inflow(
        db_session, budget_envelopes.shift_month_key(_MONTH, -3), -1200.0, tag="rent", day=1
    )
    await db_session.commit()

    board = await _board(client)

    assert board["expected_income"] == pytest.approx(1000.0)  # 3000 over three months


async def test_no_history_is_not_the_same_as_no_income(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Null drops the second half of her sentence; 0 prints it. Three months holding nothing at all
    is a fresh install or a gap in the sync, and an estimate of zero there would be a claim about a
    household nobody has any evidence about."""
    await _account(db_session)
    await db_session.commit()

    assert (await _board(client))["expected_income"] is None

    # On the 1st of the window's first month: the ledger has seen all three months whole (#1622),
    # and none of them brought anything in.
    await _inflow(
        db_session, budget_envelopes.shift_month_key(_MONTH, -3), -80.0, tag="only_out", day=1
    )
    await db_session.commit()

    assert (await _board(client))["expected_income"] == pytest.approx(0.0)


async def test_an_inflow_in_a_currency_with_no_rate_withholds_the_estimate(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """NaN MAY NOT REACH A RESPONSE — it is not valid JSON, so it does not break this one figure,
    it breaks the whole board.

    `fx.to_eur` answers NaN for a currency it has no rate for, deliberately: a figure becomes
    unanswerable at the place its amounts are added, which is the only place that knows whether
    that currency is in it. Every other folded figure on this board passes `finite_or_none` at the
    boundary; this one is a three-month average of transactions, so it folds FX like the rest.

    Withheld rather than estimated is the owner's ruling of 14 August: a figure that is calculable
    and withheld anyway is as untrue as one that is estimated and looks certain — so the euros that
    ARE convertible do not get averaged and shipped as the household's income.

    THE SERVICE IS WHAT IS ASSERTED, not the response body, and that distinction was measured
    rather than reasoned. The first version of this case asked the endpoint and PASSED against a
    service that returned NaN: Pydantic nulls a NaN on the way out, so the body read `null` either
    way. An assertion that a framework default satisfies is an assertion that cannot fail — and it
    would leave every other caller of this function holding a NaN.
    """
    await _account(db_session)
    month = budget_envelopes.shift_month_key(_MONTH, -1)
    # On the 1st of the window's first month, so the ledger has seen all three whole (#1622) and
    # what withholds the estimate below is the currency, not the ledger's age.
    await _inflow(
        db_session, budget_envelopes.shift_month_key(_MONTH, -3), 3000.0, tag="eur", day=1
    )
    on = date(int(month[:4]), int(month[5:7]), 6)
    db_session.add(
        Transaction(
            id="txn_cost_gbp", account_id="acc_cost", booking_date=on, value_date=on,
            amount=500.0, currency="GBP",
        )
    )
    await db_session.commit()

    withheld = await budget_envelopes.expected_income(db_session, month_key=_MONTH)
    assert withheld is None, "a NaN reached the caller instead of being withheld"

    assert (await _board(client))["expected_income"] is None
