"""The envelope of a budgeted category is its whole branch (#1255, her ruling of 20 September 2026).

A budget sits at one level of a branch (#1037); under a budgeted category no descendant has an
envelope of its own. Read per exact category, a booking on *Supermarkt* under a budgeted
*Boodschappen* was in no envelope at all — it left the account and came out of Ready to assign.
Measured on the review ledger: half the recent bookings. So `spent` folds the subtree.

What has to hold:
  · a child's spend and a grandchild's spend land in the parent's envelope; nothing counts twice;
  · a budgeted child under an UNBUDGETED parent keeps its own envelope, unchanged; the parent's own
    bookings are in no envelope (the parent carries no budget);
  · a refund on a child comes back into the parent's envelope and shows on its "back" segment;
  · the overrun alert reads the same branch, and only for the board's rows: a budgeted child under
    a budgeted parent has no row of its own (the parent wins), so its spend fires the parent's
    alert, not two;
  · a category hung under a budgeted parent later counts from the month it is read — a
    calculation, not a stored figure.
Each claim was broken deliberately (the fold replaced by the exact category) and the test named it.
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction
from app.schemas.money import money_number
from app.services import alerts, budget_envelopes

pytestmark = pytest.mark.asyncio

PARENT = "cat_br_groceries"
CHILD = "cat_br_supermarket"
GRANDCHILD = "cat_br_supermarket_online"
UNBUDGETED_PARENT = "cat_br_home"
BUDGETED_CHILD = "cat_br_garden"


async def _seed(db: AsyncSession, month: date, *, budget: float = 300.0) -> None:
    db.add(
        Account(
            id="acc_branch", iban="NL91SPNBRANCH001", name="Payment account",
            balance=0.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db.add_all([
        Category(id=PARENT, name="Groceries", monthly_budget=budget),
        Category(id=CHILD, name="Supermarket", parent_id=PARENT, monthly_budget=0.0),
        Category(id=GRANDCHILD, name="Supermarket online", parent_id=CHILD, monthly_budget=0.0),
        Category(id=UNBUDGETED_PARENT, name="Home", monthly_budget=0.0),
        Category(id=BUDGETED_CHILD, name="Garden", parent_id=UNBUDGETED_PARENT, monthly_budget=100.0),
    ])
    await db.flush()
    key = f"{month.year:04d}-{month.month:02d}"
    for cid, amount in ((PARENT, budget), (BUDGETED_CHILD, 100.0)):
        db.add(
            BudgetEnvelope(
                id=f"env_{cid}", month_key=key, category_id=cid,
                opening_balance=0.0, budgeted_amount=amount, spent_amount=0.0,
                rollover_in=0.0, rollover_out=0.0, closing_balance=0.0, status="open",
            )
        )
    await db.commit()


def _txn(tid: str, day: date, amount: float, category: str) -> Transaction:
    return Transaction(
        id=tid, account_id="acc_branch", booking_date=day, value_date=day,
        amount=amount, currency="EUR", category_id=category,
        counterparty_name="Shop", is_internal_transfer=False,
    )


async def _rows(client: AsyncClient, month_key: str) -> dict[str, dict]:
    payload = (await client.get("/api/v1/budgets/envelopes", params={"month_key": month_key})).json()
    return {item["category_id"]: item for item in payload["items"]}


async def test_a_child_s_and_a_grandchild_s_spend_land_in_the_parent_s_envelope(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session, date(2026, 6, 1))
    db_session.add_all([
        _txn("txn_own", date(2026, 6, 2), -44.0, PARENT),
        _txn("txn_child", date(2026, 6, 5), -120.0, CHILD),
        _txn("txn_grandchild", date(2026, 6, 9), -36.0, GRANDCHILD),
    ])
    await db_session.commit()

    rows = await _rows(client, "2026-06")
    assert rows[PARENT]["spent_amount"] == pytest.approx(200.0), "44 own + 120 child + 36 grandchild"
    assert rows[PARENT]["available_amount"] == pytest.approx(100.0)
    assert CHILD not in rows and GRANDCHILD not in rows, "the children have no envelope of their own"


async def test_a_budgeted_child_under_an_unbudgeted_parent_keeps_its_own_envelope(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session, date(2026, 6, 1))
    db_session.add_all([
        _txn("txn_garden", date(2026, 6, 3), -30.0, BUDGETED_CHILD),
        _txn("txn_home_own", date(2026, 6, 4), -500.0, UNBUDGETED_PARENT),
    ])
    await db_session.commit()

    rows = await _rows(client, "2026-06")
    assert rows[BUDGETED_CHILD]["spent_amount"] == pytest.approx(30.0)
    assert UNBUDGETED_PARENT not in rows, "the parent carries no budget and no envelope"
    # The parent's own booking is in no envelope — it has none — and it does not leak into the child.
    assert rows[BUDGETED_CHILD]["available_amount"] == pytest.approx(70.0)


async def test_a_refund_on_a_child_comes_back_into_the_parent_s_envelope(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session, date(2026, 6, 1))
    db_session.add_all([
        _txn("txn_child_out", date(2026, 6, 5), -120.0, CHILD),
        _txn("txn_child_back", date(2026, 6, 8), 12.0, CHILD),
    ])
    await db_session.commit()

    rows = await _rows(client, "2026-06")
    assert rows[PARENT]["spent_amount"] == pytest.approx(108.0)
    assert rows[PARENT]["refunded_amount"] == pytest.approx(12.0), "the back segment, on the parent's row"


async def test_the_alert_reads_the_branch_and_only_the_board_s_rows(db_session: AsyncSession) -> None:
    """280 on the child of a 300 parent: the parent's alert fires; there is no alert for the child
    even when the child carries a budget of its own (the parent wins, as on the board)."""
    today = today_local()
    month = date(today.year, today.month, 1)
    await _seed(db_session, month)
    child = await db_session.get(Category, CHILD)
    assert child is not None
    child.monthly_budget = 50.0  # the legacy state: budgeted under a budgeted parent
    db_session.add(_txn("txn_child_now", month, -280.0, CHILD))
    await db_session.commit()

    fired = await alerts.detect_alerts(db_session, low_balance_threshold=0.0)
    overrun = {a.category_id: a for a in fired if a.kind == "budget_overrun"}
    assert PARENT in overrun, "the branch's 280 of 300 is the parent's overrun"
    assert money_number(overrun[PARENT].amount) == pytest.approx(280.0)
    assert CHILD not in overrun, "a budgeted child under a budgeted parent has no row and no alert"


async def test_a_category_hung_under_a_budgeted_parent_counts_from_the_month_it_is_read(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session, date(2026, 6, 1))
    db_session.add(Category(id="cat_br_bakery", name="Bakery", monthly_budget=0.0))
    await db_session.flush()
    db_session.add(_txn("txn_bakery", date(2026, 6, 6), -36.0, "cat_br_bakery"))
    await db_session.commit()
    rows = await _rows(client, "2026-06")
    assert rows[PARENT]["spent_amount"] == pytest.approx(0.0), "a root category is nobody's branch"

    bakery = await db_session.get(Category, "cat_br_bakery")
    assert bakery is not None
    bakery.parent_id = PARENT
    await db_session.commit()
    rows = await _rows(client, "2026-06")
    assert rows[PARENT]["spent_amount"] == pytest.approx(36.0), "hung under the parent, it is in the envelope"


# ── the drawer's lines and the gauge's trace (#1255) ───────────────────────────────────────────


async def test_the_drawer_adds_up_to_the_row(client: AsyncClient, db_session: AsyncSession) -> None:
    """own + every subcategory's gross − what came back = the row's net Spent, to the cent."""
    await _seed(db_session, date(2026, 6, 1))
    db_session.add_all([
        _txn("txn_own", date(2026, 6, 2), -44.0, PARENT),
        _txn("txn_child", date(2026, 6, 5), -120.0, CHILD),
        _txn("txn_grandchild", date(2026, 6, 9), -36.0, GRANDCHILD),
        _txn("txn_child_back", date(2026, 6, 11), 12.0, CHILD),
    ])
    await db_session.commit()

    row = (await _rows(client, "2026-06"))[PARENT]
    assert row["own_spent_gross"] == pytest.approx(44.0)
    lines = {line["category_id"]: line for line in row["branch_lines"]}
    assert lines[CHILD]["spent_gross"] == pytest.approx(120.0), "gross: the refund is on its own line"
    assert lines[GRANDCHILD]["spent_gross"] == pytest.approx(36.0)
    assert [line["category_id"] for line in row["branch_lines"]] == [CHILD, GRANDCHILD], "largest first"
    assert row["refunded_amount"] == pytest.approx(12.0)
    assert row["own_spent_gross"] + sum(line["spent_gross"] for line in row["branch_lines"]) - row[
        "refunded_amount"
    ] == pytest.approx(row["spent_amount"])
    assert row["spent_amount"] == pytest.approx(188.0)


async def test_a_leaf_envelope_has_no_lines(client: AsyncClient, db_session: AsyncSession) -> None:
    await _seed(db_session, date(2026, 6, 1))
    db_session.add(_txn("txn_garden_only", date(2026, 6, 3), -30.0, BUDGETED_CHILD))
    await db_session.commit()

    row = (await _rows(client, "2026-06"))[BUDGETED_CHILD]
    assert row["branch_lines"] == []
    assert row["own_spent_gross"] == pytest.approx(30.0)


async def test_the_gauge_s_trace_is_one_step_per_envelope_and_reconciles(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session, date(2026, 6, 1))
    db_session.add_all([
        _txn("txn_child", date(2026, 6, 5), -120.0, CHILD),
        _txn("txn_garden", date(2026, 6, 3), -30.0, BUDGETED_CHILD),
    ])
    await db_session.commit()

    board = (await client.get("/api/v1/budgets/envelopes", params={"month_key": "2026-06"})).json()
    trace = board["total_spent_trace"]
    assert trace["figure_id"] == "budget.total_spent"
    assert trace["spec_version"] == "budget_spent.v1"
    steps = {step["op"]: step for step in trace["steps"]}
    assert steps[f"env_{PARENT}"]["result"] == pytest.approx(120.0), "the branch, on the parent's step"
    assert steps[f"env_{BUDGETED_CHILD}"]["result"] == pytest.approx(30.0)
    assert sum(step["result"] for step in trace["steps"]) == pytest.approx(board["total_spent"])
    assert trace["result"] == pytest.approx(board["total_spent"]) == pytest.approx(150.0)


# ── nothing counts twice, as a rule of the walk (the read review of 20 September 2026) ─────────


async def test_a_parent_whose_budget_moved_down_keeps_its_row_without_the_child_s_spend(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """P budgeted, its June row made; then the plan moves down: P to 0, child C to 100. P's row
    stays (an envelope does not vanish mid-month) and is fed to the fold beside C's — C's 120 must
    be in C's row and nowhere else."""
    await _seed(db_session, date(2026, 6, 1))
    db_session.add_all([
        _txn("txn_own", date(2026, 6, 2), -44.0, PARENT),
        _txn("txn_child", date(2026, 6, 5), -120.0, CHILD),
    ])
    await db_session.commit()
    await _rows(client, "2026-06")  # read while P still carries the budget; its June row is seeded

    parent = await db_session.get(Category, PARENT)
    child = await db_session.get(Category, CHILD)
    assert parent is not None and child is not None
    parent.monthly_budget = 0.0
    child.monthly_budget = 100.0
    await db_session.commit()

    rows = await budget_envelopes.ensure_month_envelopes(db_session, "2026-06")
    stored = {row.envelope.category_id: row.envelope.spent_amount for row in rows}
    assert stored[CHILD] == pytest.approx(120.0)
    assert stored[PARENT] == pytest.approx(44.0), "P's own booking only; C's is C's"
    assert sum(stored.values()) == pytest.approx(164.0), "one euro, once, across the stored rows"


async def test_a_budgeted_grandchild_keeps_its_own_envelope_and_is_not_folded_twice(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Root P (budget) → C (none) → G (budget): a depth the API refuses and older data has. G keeps
    its row; P folds C and stops at G; the foot counts G's 80 once."""
    await _seed(db_session, date(2026, 6, 1))
    grandchild = await db_session.get(Category, GRANDCHILD)
    assert grandchild is not None
    grandchild.monthly_budget = 50.0
    db_session.add_all([
        _txn("txn_child", date(2026, 6, 5), -30.0, CHILD),
        _txn("txn_grandchild", date(2026, 6, 9), -80.0, GRANDCHILD),
    ])
    await db_session.commit()

    board = (await client.get("/api/v1/budgets/envelopes", params={"month_key": "2026-06"})).json()
    rows = {item["category_id"]: item for item in board["items"]}
    assert rows[PARENT]["spent_amount"] == pytest.approx(30.0), "C folds into P; G does not"
    assert rows[GRANDCHILD]["spent_amount"] == pytest.approx(80.0)
    assert board["total_spent"] == pytest.approx(110.0), "80 once, not in two rows"


async def test_a_parent_id_cycle_ends_the_walk_and_not_the_event_loop(db_session: AsyncSession) -> None:
    db_session.add_all([
        Category(id="cat_cycle_a", name="A", parent_id="cat_cycle_b", monthly_budget=10.0),
        Category(id="cat_cycle_b", name="B", parent_id="cat_cycle_a", monthly_budget=0.0),
        Category(id="cat_cycle_self", name="Self", parent_id="cat_cycle_self", monthly_budget=10.0),
    ])
    await db_session.commit()
    subtrees = await budget_envelopes.board_subtrees(db_session, ["cat_cycle_a", "cat_cycle_self"])
    assert subtrees == {"cat_cycle_a": ["cat_cycle_b"], "cat_cycle_self": []}
