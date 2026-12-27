"""Her `Automatisch toewijzen`, and the one rule she states about it (designer's §6/§7).

"Past alleen wat er nog te verdelen is — nooit meer." That is the whole of the specification, and
it is the thing worth asserting: an action that offers to fill every envelope and then over-draws
the pool would be the screen making a promise the month cannot keep.

THE OTHER HALF IS WHAT EACH STRATEGY MEANS. Each names a figure an envelope should BECOME, not an
amount to add, so an envelope already at last month's figure moves by nothing and one above it gives
money back. Every case below is a pair the two readings would answer differently.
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
from app.services import budget_envelopes

_MONTH = "2026-06"
_PREVIOUS = "2026-05"


async def _account(db: AsyncSession) -> None:
    db.add(
        Account(
            id="acc_auto", iban="NL91SPNAUTO000001", name="Payment account",
            balance=0.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    await db.flush()


async def _envelope(
    db: AsyncSession, month: str, category_id: str, *, budgeted: float, spent: float = 0.0
) -> None:
    db.add(
        BudgetEnvelope(
            id=f"env_{category_id}_{month}", month_key=month, category_id=category_id,
            opening_balance=0.0, budgeted_amount=budgeted, spent_amount=spent,
            closing_balance=budgeted - spent, rollover_in=0.0, rollover_out=0.0, status="open",
        )
    )


async def _all_categories(db: AsyncSession) -> list[Category]:
    """Every seeded category, so a case can clear the month down to what it is about."""
    from sqlalchemy import select

    return list((await db.execute(select(Category))).scalars().all())


async def _income(db: AsyncSession, amount: float) -> None:
    """Money in — and onto the account, because since B2 that is what the pool reads.

    IT USED TO BE THE TRANSACTION ALONE. Ready to assign was this month's income then, so a booking
    with no matching balance was a complete fixture; as a stock it is the ACCOUNTS minus the
    envelopes, and money that arrived without moving a balance is money that is not there. Both
    halves are written here so the fixture describes something that could actually have happened.
    """
    db.add(
        Transaction(
            id=f"txn_income_{amount:g}", account_id="acc_auto",
            booking_date=date(2026, 6, 1), value_date=date(2026, 6, 1),
            amount=amount, currency="EUR",
        )
    )
    account = await db.get(Account, "acc_auto")
    assert account is not None
    account.balance = round(account.balance + amount, 2)
    await db.flush()


async def _preview(client: AsyncClient) -> dict[str, dict]:
    resp = await client.get("/api/v1/budgets/envelopes/auto-assign", params={"month_key": _MONTH})
    assert resp.status_code == 200, resp.text
    return {o["strategy"]: o for o in resp.json()["options"]}


async def _run(client: AsyncClient, strategy: str, **extra) -> dict:
    resp = await client.post(
        "/api/v1/budgets/envelopes/auto-assign",
        json={"month_key": _MONTH, "strategy": strategy, **extra},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _budgeted(client: AsyncClient) -> dict[str, float]:
    board = (await client.get("/api/v1/budgets/envelopes", params={"month_key": _MONTH})).json()
    return {i["category_id"]: i["budgeted_amount"] for i in board["items"]}


@pytest.mark.asyncio
async def test_it_never_applies_more_than_there_is_to_distribute(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """HER ONE RULE. Two envelopes want 400 between them and the pool holds 100, so 100 moves --
    and `wanted` says 400, which is the only way a reader can tell it did not all fit."""
    await _account(db_session)
    # EVERY OTHER SEEDED CATEGORY IS TAKEN OUT OF THE MONTH, so the pool and the wish are both
    # exactly what this case is about. A budget of zero means no envelope at all -- the row is what
    # `monthly_budget > 0` creates -- so the two under test are seeded as rows instead.
    for cat in await _all_categories(db_session):
        cat.monthly_budget = 0.0
    for cid in ("cat_groceries", "cat_dining"):
        cat = await db_session.get(Category, cid)
        assert cat is not None
        cat.target_amount = 200.0
        cat.target_type = "monthly"
        await _envelope(db_session, _MONTH, cid, budgeted=0.0)
    await _income(db_session, 100.0)
    await db_session.commit()

    option = (await _preview(client))["toTarget"]
    assert option["wanted"] == pytest.approx(400.0)
    assert option["applies"] == pytest.approx(100.0)

    result = await _run(client, "toTarget")
    assert result["applies"] == pytest.approx(100.0)
    after = await _budgeted(client)
    assert round(sum(after.values()), 2) == pytest.approx(100.0)


@pytest.mark.asyncio
async def test_like_last_month_is_a_figure_to_become_not_an_amount_to_add(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """An envelope already at last month's figure moves by NOTHING, and one above it gives money
    back. Read as "add last month's amount", both would go up."""
    await _account(db_session)
    groceries = await db_session.get(Category, "cat_groceries")
    dining = await db_session.get(Category, "cat_dining")
    assert groceries is not None and dining is not None
    for cat in await _all_categories(db_session):
        cat.monthly_budget = 0.0
    await _envelope(db_session, _PREVIOUS, "cat_groceries", budgeted=300.0)
    await _envelope(db_session, _PREVIOUS, "cat_dining", budgeted=100.0)
    await _envelope(db_session, _MONTH, "cat_groceries", budgeted=300.0)
    await _envelope(db_session, _MONTH, "cat_dining", budgeted=250.0)
    await _income(db_session, 5000.0)
    await db_session.commit()

    await _run(client, "likeLastMonth")

    after = await _budgeted(client)
    assert after["cat_groceries"] == pytest.approx(300.0), "already there — nothing to do"
    assert after["cat_dining"] == pytest.approx(100.0), "above it — the difference goes back"


@pytest.mark.asyncio
async def test_a_month_that_never_existed_is_not_a_zero(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """An envelope with no row last month is left where it is, rather than emptied on the strength
    of a month nobody budgeted."""
    await _account(db_session)
    groceries = await db_session.get(Category, "cat_groceries")
    assert groceries is not None
    for cat in await _all_categories(db_session):
        cat.monthly_budget = 0.0
    await _envelope(db_session, _MONTH, "cat_groceries", budgeted=250.0)
    await _income(db_session, 5000.0)
    await db_session.commit()

    await _run(client, "likeLastMonth")

    assert (await _budgeted(client))["cat_groceries"] == pytest.approx(250.0)


@pytest.mark.asyncio
async def test_everything_back_empties_the_envelopes_and_needs_no_pool(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The one that hands money back rather than asking for it, so the cap never applies to it --
    and the pool is bigger afterwards by exactly what came out."""
    await _account(db_session)
    for cat in await _all_categories(db_session):
        cat.monthly_budget = 0.0
    await _envelope(db_session, _MONTH, "cat_groceries", budgeted=480.0)
    await db_session.commit()

    result = await _run(client, "allBack")

    assert result["applies"] == pytest.approx(-480.0)
    # SINCE #1257 AN EMPTIED, UNPLANNED ENVELOPE IS NO ROW: the plan says 0, nothing is assigned
    # any more, nothing is held — her rule of 20 September ("is hij leeg, dan is hij weg"). What
    # the board shows is that it is gone; what the record shows is the assignment at 0.
    assert "cat_groceries" not in await _budgeted(client)
    stored = (
        await db_session.execute(
            select(BudgetEnvelope).where(
                BudgetEnvelope.month_key == _MONTH, BudgetEnvelope.category_id == "cat_groceries"
            )
        )
    ).scalar_one()
    assert stored.budgeted_amount == pytest.approx(0.0)


@pytest.mark.asyncio
async def test_a_selection_leaves_everything_else_alone(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Her §8: the same actions, over what the reader ticked."""
    await _account(db_session)
    for cat in await _all_categories(db_session):
        cat.monthly_budget = 0.0
    for cid in ("cat_groceries", "cat_dining"):
        await _envelope(db_session, _MONTH, cid, budgeted=200.0)
    await db_session.commit()

    await _run(client, "allBack", category_ids=["cat_groceries"])

    after = await _budgeted(client)
    # The emptied envelope leaves the board (#1257, the row rule); the other one stands untouched.
    assert "cat_groceries" not in after
    assert after["cat_dining"] == pytest.approx(200.0)


@pytest.mark.asyncio
async def test_every_move_is_a_posting_like_any_other(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Not an assignment: the month's ledger has to read the same whether a figure was typed or
    chosen from a menu, and R14's undo needs something to reverse."""
    from sqlalchemy import select

    from app.models.budget_envelope_posting import BudgetEnvelopePosting

    await _account(db_session)
    groceries = await db_session.get(Category, "cat_groceries")
    assert groceries is not None
    groceries.monthly_budget = 0.0
    for cat in await _all_categories(db_session):
        cat.monthly_budget = 0.0
    await _envelope(db_session, _MONTH, "cat_groceries", budgeted=100.0)
    await db_session.commit()

    await _run(client, "allBack")

    db_session.expire_all()
    postings = (
        await db_session.execute(
            select(BudgetEnvelopePosting).where(BudgetEnvelopePosting.source_type == "manual")
        )
    ).scalars().all()
    assert any(p.amount == pytest.approx(-100.0) for p in postings)
    assert any("auto-assign" in (p.notes or "") for p in postings)


@pytest.mark.asyncio
async def test_a_strategy_nobody_offers_is_refused(client: AsyncClient) -> None:
    resp = await client.post(
        "/api/v1/budgets/envelopes/auto-assign",
        json={"month_key": _MONTH, "strategy": "whateverFeelsRight"},
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_the_pill_can_count_what_got_something_against_what_asked(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """HER V8 OF 9 SEPTEMBER, and it is what makes filling in board order defensible.

    Three envelopes want 200 each; the pool holds 250. Board order fills the first in full, gives
    the second what is left, and reaches the third with nothing. A figure on its own cannot say
    whether that third row got nothing because of the row or because of the pot -- two counts can:

        "De lezer die ziet dat drie rijen niets kregen, weet dat het niet aan de rijen lag maar aan
         de pot."
    """
    await _account(db_session)
    for cat in await _all_categories(db_session):
        cat.monthly_budget = 0.0
    for cid in ("cat_groceries", "cat_dining", "cat_transport"):
        cat = await db_session.get(Category, cid)
        assert cat is not None
        cat.target_amount = 200.0
        cat.target_type = "monthly"
        await _envelope(db_session, _MONTH, cid, budgeted=0.0)
    await _income(db_session, 250.0)
    await db_session.commit()

    result = await _run(client, "toTarget")

    assert result["eligible_count"] == 3, "all three asked"
    assert result["funded_count"] == 2, "the third was reached with an empty pot"
    assert result["applies"] == pytest.approx(250.0)


@pytest.mark.asyncio
async def test_an_envelope_that_gives_money_back_is_in_neither_count(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """It never asked, so counting it would make "2 of 5" a figure about something else."""
    await _account(db_session)
    for cat in await _all_categories(db_session):
        cat.monthly_budget = 0.0
    cat = await db_session.get(Category, "cat_groceries")
    assert cat is not None
    cat.target_amount = 100.0
    cat.target_type = "monthly"
    await _envelope(db_session, _MONTH, "cat_groceries", budgeted=300.0)
    await _income(db_session, 1000.0)
    await db_session.commit()

    # `allBack` is the one strategy that only ever hands money over -- `toTarget` measured against
    # a monthly target never asks an envelope to shrink, which is what the first version of this
    # fixture assumed and why it asserted on 0.0 instead of a give-back.
    result = await _run(client, "allBack")

    assert result["applies"] < 0, "the fixture has to be a give-back for this case to mean anything"
    assert result["eligible_count"] == 0
    assert result["funded_count"] == 0


@pytest.mark.asyncio
async def test_it_names_an_envelope_that_falls_due_this_month_and_stayed_empty(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """HER V6 OF 10 SEPTEMBER — filling by need, without reordering the board.

    Filling strictly by when money is needed would reorder the board. She keeps the reader's own board order and closes the gap
    with a sentence instead, because *"een machine die de volgorde omgooit die je net hebt gemaakt,
    neemt een besluit dat jij al genomen had"*.

    The fixture is the shape her sentence is about: an envelope further down the board has a target
    dated inside this month, the pot runs out before it, and it ends the run empty.
    """
    await _account(db_session)
    for cat in await _all_categories(db_session):
        cat.monthly_budget = 0.0

    first = await db_session.get(Category, "cat_groceries")
    assert first is not None
    first.target_amount = 400.0
    first.target_type = "monthly"
    await _envelope(db_session, _MONTH, "cat_groceries", budgeted=0.0)

    dated = await db_session.get(Category, "cat_housing")
    assert dated is not None
    dated.target_amount = 900.0
    dated.target_type = "byDate"
    dated.target_date = date(2026, 6, 28)
    await _envelope(db_session, _MONTH, "cat_housing", budgeted=0.0)

    await _income(db_session, 100.0)
    await db_session.commit()

    result = await _run(client, "toTarget")

    assert result["unfunded_dated_category_id"] == "cat_housing"
    assert result["unfunded_dated_category_name"]


@pytest.mark.asyncio
async def test_it_names_nothing_when_the_dated_envelope_was_filled(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """EMPTY IS MEASURED AFTER THE RUN, which is the half a naive version gets wrong: the same
    envelope, the same date, a pool that reaches it."""
    await _account(db_session)
    for cat in await _all_categories(db_session):
        cat.monthly_budget = 0.0

    dated = await db_session.get(Category, "cat_housing")
    assert dated is not None
    dated.target_amount = 900.0
    dated.target_type = "byDate"
    dated.target_date = date(2026, 6, 28)
    await _envelope(db_session, _MONTH, "cat_housing", budgeted=0.0)

    await _income(db_session, 2000.0)
    await db_session.commit()

    result = await _run(client, "toTarget")

    assert result["unfunded_dated_category_id"] is None


@pytest.mark.asyncio
async def test_a_target_dated_in_another_month_is_not_falling_due_now(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The clause says "deze maand". A December target left empty in June is not news."""
    await _account(db_session)
    for cat in await _all_categories(db_session):
        cat.monthly_budget = 0.0

    dated = await db_session.get(Category, "cat_housing")
    assert dated is not None
    dated.target_amount = 900.0
    dated.target_type = "byDate"
    dated.target_date = date(2026, 12, 1)
    await _envelope(db_session, _MONTH, "cat_housing", budgeted=0.0)

    await _income(db_session, 10.0)
    await db_session.commit()

    result = await _run(client, "toTarget")

    assert result["unfunded_dated_category_id"] is None


# ── the four that arrived on 10 September, and the two the study had backwards ────────────────


@pytest.mark.asyncio
async def test_average_spent_is_what_went_out_and_looks_a_year_back(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """THE STUDY HAD THIS ONE BACKWARDS, and the code is what settled it.

    It recorded that Balance had *average assigned* and lacked *average spent*. Measured: the
    strategy averaged `_sum_spending_for_month`, so it was the other way round -- what was missing
    was the average of what was PUT IN. The window moved from three months to twelve at the same
    time, because a year is what a seasonal envelope needs to be seen whole: three months of a
    seasonal envelope is a different figure rather than a shorter one.

    600 spent twelve months ago and nothing since: over twelve months that is 50 a month. Over
    three it would have been zero, which is the whole of what the window changes. It is booked on
    the 1st, so the ledger saw all twelve months whole (#1622).
    """
    await _account(db_session)
    for cat in await _all_categories(db_session):
        cat.monthly_budget = 0.0
    # A planned envelope (#1257: with the plan at 0, nothing assigned and nothing held, the row
    # would not be on the board and the menu would have nothing to offer it). The plan's figure
    # is not what the strategy reads — it averages what went out.
    for cat in await _all_categories(db_session):
        if cat.id == "cat_groceries":
            cat.monthly_budget = 50.0
    await _envelope(db_session, _MONTH, "cat_groceries", budgeted=0.0)
    long_ago = budget_envelopes.shift_month_key(_MONTH, -12)
    db_session.add(
        Transaction(
            id="txn_long_ago", account_id="acc_auto",
            booking_date=date(int(long_ago[:4]), int(long_ago[5:7]), 1),
            value_date=date(int(long_ago[:4]), int(long_ago[5:7]), 1),
            amount=-600.0, currency="EUR", category_id="cat_groceries",
        )
    )
    await _income(db_session, 1000.0)
    await db_session.commit()

    option = (await _preview(client))["averageSpent"]

    assert option["wanted"] == pytest.approx(50.0, abs=0.01)


@pytest.mark.asyncio
async def test_average_assigned_reads_what_was_put_in_not_what_went_out(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The half that was missing. Same envelope, same months: 600 assigned and nothing spent."""
    await _account(db_session)
    for cat in await _all_categories(db_session):
        cat.monthly_budget = 0.0
    await _envelope(db_session, _MONTH, "cat_groceries", budgeted=0.0)
    for delta in (1, 2):
        month = budget_envelopes.shift_month_key(_MONTH, -delta)
        await _envelope(db_session, month, "cat_groceries", budgeted=600.0)
    await _income(db_session, 1000.0)
    await db_session.commit()

    options = await _preview(client)

    # Two months carrying 600, and a month with no row is not a zero -- it is a month nobody
    # budgeted, and counting it would drag an envelope that started in March down by the nine
    # months before it existed.
    assert options["averageAssigned"]["wanted"] == pytest.approx(600.0, abs=0.01)
    assert options["averageSpent"]["wanted"] == pytest.approx(0.0, abs=0.01)


@pytest.mark.asyncio
async def test_reduce_overfunding_returns_only_what_sits_above_the_target(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The mirror of filling, and the two halves of the case are the point.

    A monthly target says "put X aside each month", so overfunding is what was ASSIGNED beyond X.
    An envelope with no target has not asked for an amount, so there is no line to be above and
    nothing is returned -- returning its balance would be a reset in the clothes of a correction.
    """
    await _account(db_session)
    for cat in await _all_categories(db_session):
        cat.monthly_budget = 0.0
    over = await db_session.get(Category, "cat_groceries")
    assert over is not None
    over.target_amount = 100.0
    over.target_type = "monthly"
    await _envelope(db_session, _MONTH, "cat_groceries", budgeted=250.0)
    await _envelope(db_session, _MONTH, "cat_dining", budgeted=400.0)
    await _income(db_session, 1000.0)
    await db_session.commit()

    await _run(client, "reduceOverfunding")

    after = await _budgeted(client)
    assert after["cat_groceries"] == pytest.approx(100.0), "back to what it asked for, not to zero"
    assert after["cat_dining"] == pytest.approx(400.0), "no target, so no line to be above"


@pytest.mark.asyncio
async def test_reset_available_empties_the_envelope_and_all_back_does_not(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """THE OTHER ONE THE STUDY HAD BACKWARDS. It recorded `allBack` as emptying the envelope.

    `allBack` sets `budgeted` to zero, which returns what was assigned THIS month and leaves
    whatever rolled in -- that resets the assignment, not the envelope. To empty the envelope the month has to
    absorb the carried balance too, and that is the strategy that was missing.

    The fixture is an envelope that opened at 80 and was assigned 120: `allBack` hands back the
    120, `resetAvailable` hands back all 200.

    THE 80 IS CARRIED IN, NOT WRITTEN IN (#1339). The opening the board shows is derived from last
    month (assigned 80, nothing spent); the stored column says 9999, a figure no reading of the
    data supports. The old fixture put 80 in the stored column with no month behind it, so it
    pinned the reset to the column the board no longer reads.
    """
    await _account(db_session)
    for cat in await _all_categories(db_session):
        cat.monthly_budget = 0.0
    db_session.add(
        BudgetEnvelope(
            id="env_reset_prev", month_key=budget_envelopes.shift_month_key(_MONTH, -1),
            category_id="cat_groceries", opening_balance=0.0, budgeted_amount=80.0, spent_amount=0.0,
            closing_balance=80.0, rollover_in=0.0, rollover_out=0.0, status="closed",
        )
    )
    db_session.add(
        BudgetEnvelope(
            id="env_reset_test", month_key=_MONTH, category_id="cat_groceries",
            opening_balance=9999.0, budgeted_amount=120.0, spent_amount=0.0,
            closing_balance=200.0, rollover_in=0.0, rollover_out=0.0, status="open",
        )
    )
    await _income(db_session, 1000.0)
    await db_session.commit()

    options = await _preview(client)

    assert options["allBack"]["wanted"] == pytest.approx(-120.0, abs=0.01)
    assert options["resetAvailable"]["wanted"] == pytest.approx(-200.0, abs=0.01)



@pytest.mark.asyncio
async def test_reset_available_lands_the_board_on_zero_when_the_column_disagrees(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#1339, the measurement in the issue: derived opening 60, budgeted 100, spent 30, available
    130. The reset read the stored opening and left the board at 60; it must land on 0."""
    await _account(db_session)
    for cat in await _all_categories(db_session):
        cat.monthly_budget = 0.0
    db_session.add(
        BudgetEnvelope(
            id="env_reset_prev_1339", month_key=budget_envelopes.shift_month_key(_MONTH, -1),
            category_id="cat_groceries", opening_balance=0.0, budgeted_amount=60.0, spent_amount=0.0,
            closing_balance=60.0, rollover_in=0.0, rollover_out=0.0, status="closed",
        )
    )
    db_session.add(
        BudgetEnvelope(
            id="env_reset_now_1339", month_key=_MONTH, category_id="cat_groceries",
            opening_balance=0.0, budgeted_amount=100.0, spent_amount=30.0,
            closing_balance=70.0, rollover_in=0.0, rollover_out=0.0, status="open",
        )
    )
    db_session.add(
        Transaction(
            id="t_reset_1339", account_id="acc_auto", amount=-30.0, currency="EUR",
            booking_date=date(2026, 6, 5), description="groceries", category_id="cat_groceries",
        )
    )
    await _income(db_session, 1000.0)
    await db_session.commit()

    before = (await client.get("/api/v1/budgets/envelopes", params={"month_key": _MONTH})).json()
    row = next(i for i in before["items"] if i["category_id"] == "cat_groceries")
    assert row["available_amount"] == pytest.approx(130.0)

    await _run(client, "resetAvailable")

    after = (await client.get("/api/v1/budgets/envelopes", params={"month_key": _MONTH})).json()
    row = next(i for i in after["items"] if i["category_id"] == "cat_groceries")
    assert row["available_amount"] == pytest.approx(0.0, abs=0.01)

# ── the three columns her 10 September answer put in the target block ─────────────────────────


@pytest.mark.asyncio
async def test_a_due_day_is_what_lets_the_pill_name_a_monthly_envelope(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """THE HALF OF HER DECISION 4 THAT MAKES THE OTHER HALF WORK (designer, 10 September 2026).

    Her sentence is *"Huur vervalt deze maand en is nog leeg"*, and rent is a `monthly` target. Up
    to now the clause could only fire for `byDate` and `yearly` — the two kinds a household uses
    least — so the second half of her V6 pill was silent for exactly the case she wrote it about.

    The fixture is that case: an envelope carrying a monthly target with a day on it, a pot that
    runs out before it, and nothing in it when the run ends.
    """
    await _account(db_session)
    for cat in await _all_categories(db_session):
        cat.monthly_budget = 0.0

    first = await db_session.get(Category, "cat_groceries")
    assert first is not None
    first.target_amount = 400.0
    first.target_type = "monthly"
    await _envelope(db_session, _MONTH, "cat_groceries", budgeted=0.0)

    rent = await db_session.get(Category, "cat_housing")
    assert rent is not None
    rent.target_amount = 900.0
    rent.target_type = "monthly"
    rent.target_due_day = 23
    await _envelope(db_session, _MONTH, "cat_housing", budgeted=0.0)

    await _income(db_session, 100.0)
    await db_session.commit()

    result = await _run(client, "toTarget")

    assert result["unfunded_dated_category_id"] == "cat_housing"


@pytest.mark.asyncio
async def test_the_same_envelope_without_a_day_stays_out_of_the_sentence(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Naming a day is the reader's own way of saying "this one is a bill". Without it a monthly
    target is a habit rather than a charge, and every empty envelope on the board would qualify —
    which is a sentence that says nothing. The only difference from the case above is the column."""
    await _account(db_session)
    for cat in await _all_categories(db_session):
        cat.monthly_budget = 0.0

    rent = await db_session.get(Category, "cat_housing")
    assert rent is not None
    rent.target_amount = 900.0
    rent.target_type = "monthly"
    rent.target_due_day = None
    await _envelope(db_session, _MONTH, "cat_housing", budgeted=0.0)

    await _income(db_session, 10.0)
    await db_session.commit()

    result = await _run(client, "toTarget")

    assert result["unfunded_dated_category_id"] is None


@pytest.mark.asyncio
async def test_a_snoozed_envelope_is_left_alone_by_filling_and_by_clawing_back(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Her ruling puts a snoozed envelope outside auto-assign ALTOGETHER, and that is two things.

    `target_needed` returning 0 keeps the filling strategies off it. The clawback is the other
    direction and needs its own answer: with the target still scoring an overfunding,
    `reduceOverfunding` would empty exactly the envelope the reader has just said to skip. A target
    that is not asking is not complaining either.
    """
    await _account(db_session)
    for cat in await _all_categories(db_session):
        cat.monthly_budget = 0.0

    snoozed = await db_session.get(Category, "cat_groceries")
    assert snoozed is not None
    snoozed.target_amount = 100.0
    snoozed.target_type = "monthly"
    snoozed.target_snoozed_month = _MONTH
    await _envelope(db_session, _MONTH, "cat_groceries", budgeted=400.0)

    await _income(db_session, 1000.0)
    await db_session.commit()

    options = await _preview(client)
    assert options["toTarget"]["wanted"] == pytest.approx(0.0, abs=0.01)
    assert options["reduceOverfunding"]["wanted"] == pytest.approx(0.0, abs=0.01)


@pytest.mark.asyncio
async def test_the_same_envelope_unsnoozed_is_both_filled_and_clawed_back(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The falsifying half: without it the case above passes on a fixture where neither strategy had
    anything to do. Same envelope, same figures, the snooze on another month."""
    await _account(db_session)
    for cat in await _all_categories(db_session):
        cat.monthly_budget = 0.0

    cat = await db_session.get(Category, "cat_groceries")
    assert cat is not None
    cat.target_amount = 100.0
    cat.target_type = "monthly"
    cat.target_snoozed_month = budget_envelopes.shift_month_key(_MONTH, 1)
    await _envelope(db_session, _MONTH, "cat_groceries", budgeted=400.0)

    await _income(db_session, 1000.0)
    await db_session.commit()

    options = await _preview(client)
    assert options["reduceOverfunding"]["wanted"] == pytest.approx(-300.0, abs=0.01)


@pytest.mark.asyncio
async def test_a_yearly_set_aside_asks_for_a_twelfth_on_both_sides_of_the_mirror(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """THE EIGHTH KIND, through the endpoint rather than the formula, and both directions at once.

    600 a year is 50 a month. `toTarget` on an empty envelope asks for the 50; `reduceOverfunding`
    on the same envelope holding 200 gives back 150 and not 0 — reading the amount as the month's
    figure was this mirror's own version of the defect the target column exists for.
    """
    await _account(db_session)
    for cat in await _all_categories(db_session):
        cat.monthly_budget = 0.0

    yearly = await db_session.get(Category, "cat_groceries")
    assert yearly is not None
    yearly.target_amount = 600.0
    yearly.target_type = "yearlySetAside"
    await _envelope(db_session, _MONTH, "cat_groceries", budgeted=0.0)

    other = await db_session.get(Category, "cat_dining")
    assert other is not None
    other.target_amount = 600.0
    other.target_type = "yearlySetAside"
    await _envelope(db_session, _MONTH, "cat_dining", budgeted=200.0)

    await _income(db_session, 1000.0)
    await db_session.commit()

    options = await _preview(client)

    assert options["toTarget"]["wanted"] == pytest.approx(50.0, abs=0.01)
    assert options["reduceOverfunding"]["wanted"] == pytest.approx(-150.0, abs=0.01)


# ── net spend (#1236): the two spend-derived strategies read the board's figure, floored ─────────


@pytest.mark.asyncio
async def test_spent_last_month_reads_last_month_s_net_figure_not_the_stored_column(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Spend is net since her ruling of 20 September 2026. Last month's stored column says 200
    (the close wrote outflows, or a refund was booked late into a closed month); the board shows
    187,50, and this strategy has to ask for what the board shows."""
    await _account(db_session)
    for cat in await _all_categories(db_session):
        cat.monthly_budget = 0.0
    await _envelope(db_session, _MONTH, "cat_groceries", budgeted=0.0)
    previous = budget_envelopes.shift_month_key(_MONTH, -1)
    await _envelope(db_session, previous, "cat_groceries", budgeted=250.0, spent=200.0)
    year, month = int(previous[:4]), int(previous[5:7])
    db_session.add_all([
        Transaction(
            id="txn_prev_out", account_id="acc_auto",
            booking_date=date(year, month, 5), value_date=date(year, month, 5),
            amount=-200.0, currency="EUR", category_id="cat_groceries",
        ),
        Transaction(
            id="txn_prev_back", account_id="acc_auto",
            booking_date=date(year, month, 9), value_date=date(year, month, 9),
            amount=12.5, currency="EUR", category_id="cat_groceries",
        ),
    ])
    await _income(db_session, 1000.0)
    await db_session.commit()

    option = (await _preview(client))["spentLastMonth"]

    assert option["wanted"] == pytest.approx(187.5, abs=0.01)


@pytest.mark.asyncio
async def test_a_refund_heavy_history_never_asks_for_a_negative_assignment(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """More back than out last month reads as a negative net spend on the board — and "spend what
    I consume" is not "take money out of the envelope". Both strategies floor at zero."""
    await _account(db_session)
    for cat in await _all_categories(db_session):
        cat.monthly_budget = 0.0
    await _envelope(db_session, _MONTH, "cat_groceries", budgeted=0.0)
    previous = budget_envelopes.shift_month_key(_MONTH, -1)
    await _envelope(db_session, previous, "cat_groceries", budgeted=0.0)
    year, month = int(previous[:4]), int(previous[5:7])
    db_session.add(
        Transaction(
            id="txn_prev_only_back", account_id="acc_auto",
            booking_date=date(year, month, 9), value_date=date(year, month, 9),
            amount=80.0, currency="EUR", category_id="cat_groceries",
        )
    )
    # One month with a spend, so averageSpent has a positive month to average at all. On its 1st,
    # so the ledger has seen both months whole (#1622).
    two_back = budget_envelopes.shift_month_key(_MONTH, -2)
    y2, m2 = int(two_back[:4]), int(two_back[5:7])
    db_session.add(
        Transaction(
            id="txn_two_back_out", account_id="acc_auto",
            booking_date=date(y2, m2, 1), value_date=date(y2, m2, 1),
            amount=-10.0, currency="EUR", category_id="cat_groceries",
        )
    )
    await _income(db_session, 1000.0)
    await db_session.commit()

    options = await _preview(client)

    assert options["spentLastMonth"]["wanted"] == pytest.approx(0.0, abs=0.01)
    # (10 - 80) / 2 is below zero; the floor says nothing to assign, never a negative amount.
    assert options["averageSpent"]["wanted"] == pytest.approx(0.0, abs=0.01)
