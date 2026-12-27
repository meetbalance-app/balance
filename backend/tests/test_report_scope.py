"""One ledger, three scopes, three different row sets — and a figure that says which it used.

EVERY ROW HERE IS FABRICATED, AND THAT IS THE POINT. The review database cannot fail this test:
#659 measured 2 categories flagged `is_excluded_from_cashflow` with 0 transactions and EUR 0.00 in
them, and #642 measured the only hand-kept account with transactions carrying 8 money-in rows and
ZERO purchases. A test written against that data goes green whether or not either clause is applied.
So the fixture manufactures the two cases the ledger lacks, plus a third neither issue could produce.

THE ROW THAT PROVES THE SECOND CLAUSE IS NOT THE ROW THAT PROVES THE FIRST. #659's finding is that
the excluded-category clause and the internal-transfer clause overlap almost completely — and
precisely not in the case that matters: a transfer the matcher never flagged, filed by hand under a
category that says it is one. So the excluded-category row here is deliberately
`is_internal_transfer=False`; a row carrying both flags would go green on half a repair.

THE CARD ROWS CARRY NO COUNTERPARTY IBAN, and the card has neither `iban` nor `settlement_iban`.
That is #642's shape exactly (`ManualTransactionCreate` has no `counterparty_iban` field), and it is
what makes the ACCOUNT clause the only thing that can remove them: both existing scopes treat a NULL
counterparty as external on purpose, so scope `spend` keeps them.

AND ONE ORDINARY ROW IS IN EVERY ASSERTION. A datasource that returned nothing at all would satisfy
every "is not counted" line in this file and prove nothing — the guard
`test_dashboard_scope_filters.py` states in its own header.
"""
from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints._dashboard_helpers import _eb_account_ids
from app.core.constants import MONEY_EPSILON
from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.report_planner import _dataset_for_widget
from app.services.report_scope import (
    DATASOURCE_SCOPES,
    SCOPE_ACTIVITY,
    SCOPE_CASHFLOW,
    SCOPE_SPEND,
    ReportFilter,
    ReportScopeMissingError,
    _excluded_category_clause,
    _external_counterparty_clause,
    build_scope,
    for_own_transfers,
    require_scope,
)
from app.services.report_templates import _ALLOWED_DATASOURCES

pytestmark = pytest.mark.asyncio

FROM_DATE = date(2026, 3, 1)
TO_DATE = date(2026, 3, 31)
DAY = date(2026, 3, 14)
MONTH = "2026-03"

CURRENT_IBAN = "NL90ABNA0123456740"
SAVINGS_IBAN = "NL22RABO0987654321"

SALARY = 3_000.00
GROCERIES = 120.00
CARD_REPAYMENT = 2_500.00
CARD_PURCHASE = 45.00
EXCLUDED_INFLOW = 90.00
OWN_IBAN_SPEND = 310.00

# What each scope selects out of the six rows below. Written down here rather than inline so a
# reader can check the arithmetic without reading six assertions.
CASHFLOW_INCOME = SALARY                                              # 3000.00
CASHFLOW_EXPENSE = GROCERIES                                          # 120.00
SPEND_INCOME = SALARY + CARD_REPAYMENT                                # 5500.00
SPEND_EXPENSE = GROCERIES + CARD_PURCHASE                             # 165.00
ACTIVITY_INCOME = SALARY + CARD_REPAYMENT + EXCLUDED_INFLOW           # 5590.00
ACTIVITY_EXPENSE = GROCERIES + CARD_PURCHASE + OWN_IBAN_SPEND         # 475.00


async def _seed(db: AsyncSession) -> None:
    """Three accounts, three categories, six transactions — one per clause plus two that survive."""
    current = Account(
        id="acc_scope_current",
        iban=CURRENT_IBAN,
        name="Current",
        balance=1_000.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
        is_own_account=True,
    )
    # No transactions of its own. It exists so that ONE own IBAN can appear as a counterparty, which
    # is the only way to exercise the own-counterparty clause independently of the account clause.
    savings = Account(
        id="acc_scope_savings",
        iban=SAVINGS_IBAN,
        name="Savings",
        balance=5_000.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
        is_own_account=True,
    )
    # NO `settlement_iban` — deliberately. With one, the own-counterparty clause would catch the
    # repayment and this file would stop measuring the account clause, which is the whole subject.
    # It DOES carry an `iban`: the column is NOT NULL, and the account clause keys on `is_manual`,
    # so the IBAN changes nothing here. The repayment row's `counterparty_iban` stays null, which
    # is what a hand-typed transaction actually has — there is no field on the form to fill.
    card = Account(
        id="acc_scope_card",
        iban="NL11BANK0000000011",
        name="Card (hand-kept)",
        balance=-500.0,
        currency="EUR",
        is_active=True,
        is_manual=True,
        is_own_account=True,
        manual_account_kind="card",
    )
    salary_cat = Category(id="cat_scope_salary", name="Salary", is_excluded_from_cashflow=False)
    groceries = Category(id="cat_scope_groceries", name="Groceries", is_excluded_from_cashflow=False)
    excluded = Category(
        id="cat_scope_savings_transfer", name="Savings Transfer", is_excluded_from_cashflow=True
    )
    db.add_all([current, savings, card, salary_cat, groceries, excluded])
    await db.flush()

    def _txn(
        txn_id: str,
        account_id: str,
        amount: float,
        category_id: str,
        counterparty_iban: str | None = None,
    ) -> Transaction:
        return Transaction(
            id=txn_id,
            account_id=account_id,
            booking_date=DAY,
            value_date=DAY,
            amount=amount,
            currency="EUR",
            counterparty_name="Counterparty",
            counterparty_iban=counterparty_iban,
            description="Row",
            category_id=category_id,
            # EVERY ROW IS UNFLAGGED. `exclude_internal` already catches a flagged transfer, so a
            # flagged row would prove nothing about any clause under test.
            is_internal_transfer=False,
            is_manual_override=False,
        )

    db.add_all(
        [
            _txn("txn_scope_salary", current.id, SALARY, salary_cat.id),
            _txn("txn_scope_groceries", current.id, -GROCERIES, groceries.id),
            # #642: money onto the household's own card. Income on neither dashboard screen.
            _txn("txn_scope_card_repayment", card.id, CARD_REPAYMENT, salary_cat.id),
            # The row the review ledger does not have: a PURCHASE on a hand-kept account. Scope
            # `spend` exists for exactly this row, and without it that assignment is untestable.
            _txn("txn_scope_card_purchase", card.id, -CARD_PURCHASE, groceries.id),
            # #659: the reader took this category out of their cashflow by hand, and the matcher
            # never flagged the row.
            _txn("txn_scope_excluded", current.id, EXCLUDED_INFLOW, excluded.id),
            # #652 one layer down: a transfer to an account the household holds, unflagged.
            _txn("txn_scope_own_iban", current.id, -OWN_IBAN_SPEND, groceries.id, SAVINGS_IBAN),
        ]
    )
    await db.commit()


async def _no_setup(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)


async def _scoped_totals(db: AsyncSession, scope_name: str) -> tuple[int, float, float]:
    """(rows, income, expense) that one named scope selects over the fixture window."""
    scoped = await build_scope(db, scope_name)
    window = [Transaction.booking_date >= FROM_DATE, Transaction.booking_date <= TO_DATE]
    rows = (
        await db.execute(
            select(
                func.count(Transaction.id),
                func.coalesce(func.sum(func.max(Transaction.amount, 0.0)), 0.0),
                func.coalesce(func.sum(func.abs(func.min(Transaction.amount, 0.0))), 0.0),
            ).where(*window, *scoped.conditions)
        )
    ).one()
    return int(rows[0]), float(rows[1]), float(rows[2])


def _preview_body(key: str, dimensions: list[str], metrics: list[str]) -> dict[str, Any]:
    return {
        "from_date": FROM_DATE.isoformat(),
        "to_date": TO_DATE.isoformat(),
        "locale": "en",
        "runtime_filters": {},
        "config_json": {
            "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4}],
            "widgets": [
                {
                    "id": "w1",
                    "type": "table",
                    "datasource": {
                        "key": key,
                        "dimensions": dimensions,
                        "metrics": metrics,
                        "filters": {"exclude_internal": True},
                    },
                }
            ],
        },
    }


# ── the acceptance sentence of #642 ────────────────────────────────────────────────────────────

async def test_builder_income_matches_the_dashboard_and_names_its_scope(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One ledger, two screens, one number — and the figure says what it counted.

    Fails on the commit before this one by 2590.00 = 2500.00 (the card repayment, #642) + 90.00 (the
    excluded category, #659). The two defects are independent addends on purpose: half a repair
    leaves a numbered gap rather than a green run.
    """
    await _no_setup(monkeypatch)
    await _seed(db_session)

    dash = await client.get(
        "/api/v1/dashboard/cashflow",
        params={"from_date": FROM_DATE.isoformat(), "to_date": TO_DATE.isoformat()},
    )
    assert dash.status_code == 200
    dashboard_income = sum(float(point["income"] or 0.0) for point in dash.json())

    # THE FIXTURE REPRODUCES THE DEFINITION, checked first so a fixture fault is localised to the
    # fixture instead of blamed on the builder.
    assert abs(dashboard_income - CASHFLOW_INCOME) < MONEY_EPSILON, (
        f"the dashboard says {dashboard_income:.2f} where the cashflow definition gives "
        f"{CASHFLOW_INCOME:.2f} — fix the fixture, not the builder"
    )

    preview = await client.post(
        "/api/v1/reports/preview",
        json=_preview_body("income_vs_expense_trend", ["month"], ["income", "expense"]),
    )
    assert preview.status_code == 200
    resolved = preview.json()["resolved_widgets"][0]
    builder_income = sum(float(row["income"] or 0.0) for row in resolved["dataset"])
    builder_expense = sum(float(row["expense"] or 0.0) for row in resolved["dataset"])

    assert abs(builder_income - dashboard_income) < MONEY_EPSILON, (
        f"the report says {builder_income:.2f} of income where the dashboard says "
        f"{dashboard_income:.2f}; the two screens are describing one household"
    )
    assert abs(builder_expense - CASHFLOW_EXPENSE) < MONEY_EPSILON

    # AND IT SAYS SO. A figure that is right today and silent about why is how these two drifted.
    scope = resolved["question"]["scope"]
    assert scope["name"] == SCOPE_CASHFLOW
    assert scope["restricts_accounts"] is True
    assert scope["excludes_cashflow_excluded_categories"] is True
    assert scope["excludes_own_counterparties"] is True
    assert scope["excludes_internal_transfers"] is True
    assert "acc_scope_card" not in (scope["account_ids"] or [])
    assert "acc_scope_current" in (scope["account_ids"] or [])
    assert scope["account_names"] == ["Current", "Savings"]


# ── the green-both-ways guard ──────────────────────────────────────────────────────────────────

async def test_the_three_scopes_select_three_different_row_sets(db_session: AsyncSession) -> None:
    """No scope can be satisfied by accident, in EITHER direction.

    Every figure below differs across all three scopes, so a scope that silently became another one
    fails — including the one that would otherwise be invisible: `activity`, whose clause set is
    what the planner already applied, and which would go green under any assignment if the fixture
    could not tell the three apart.
    """
    await _seed(db_session)

    cashflow = await _scoped_totals(db_session, SCOPE_CASHFLOW)
    spend = await _scoped_totals(db_session, SCOPE_SPEND)
    activity = await _scoped_totals(db_session, SCOPE_ACTIVITY)

    assert cashflow == pytest.approx((2, CASHFLOW_INCOME, CASHFLOW_EXPENSE), abs=MONEY_EPSILON)
    assert spend == pytest.approx((4, SPEND_INCOME, SPEND_EXPENSE), abs=MONEY_EPSILON)
    assert activity == pytest.approx((6, ACTIVITY_INCOME, ACTIVITY_EXPENSE), abs=MONEY_EPSILON)

    # Stated as a separate assertion rather than left implicit in the three above: this fixture can
    # DISTINGUISH the scopes. If a future edit made two of them equal here, the file would keep
    # passing while measuring one thing three times.
    assert len({cashflow, spend, activity}) == 3


async def test_activity_keeps_the_two_rows_cashflow_and_spend_both_drop(
    db_session: AsyncSession,
) -> None:
    """The excluded-category row and the own-counterparty row, each proven on its own.

    Both are unflagged (`is_internal_transfer=False`), so `exclude_internal` catches neither and
    only the clause under test can remove them. Asserted in BOTH directions — present under
    `activity`, absent under `cashflow` and `spend` — so a scope that dropped every row would not
    satisfy the second half.
    """
    await _seed(db_session)
    window = [Transaction.booking_date >= FROM_DATE, Transaction.booking_date <= TO_DATE]

    async def _ids(scope_name: str) -> set[str]:
        scoped = await build_scope(db_session, scope_name)
        rows = await db_session.execute(
            select(Transaction.id).where(*window, *scoped.conditions)
        )
        return {row[0] for row in rows.all()}

    activity_ids = await _ids(SCOPE_ACTIVITY)
    cashflow_ids = await _ids(SCOPE_CASHFLOW)
    spend_ids = await _ids(SCOPE_SPEND)

    for txn_id in ("txn_scope_excluded", "txn_scope_own_iban"):
        assert txn_id in activity_ids, f"{txn_id} is activity — it happened"
        assert txn_id not in cashflow_ids
        assert txn_id not in spend_ids

    # The control row is in all three, so "not counted" above means something.
    assert {"txn_scope_salary", "txn_scope_groceries"} <= cashflow_ids & spend_ids & activity_ids


async def test_spend_keeps_a_purchase_on_a_hand_kept_account_that_cashflow_drops(
    db_session: AsyncSession,
) -> None:
    """Scope `spend`'s entire justification, on the row the review ledger does not contain.

    #642's own limitation: the only hand-kept account with transactions there carries 8 money-in
    rows and zero purchases, so the case scope B rests on does not occur in that data. Here it does.
    """
    await _seed(db_session)
    window = [Transaction.booking_date >= FROM_DATE, Transaction.booking_date <= TO_DATE]

    async def _ids(scope_name: str) -> set[str]:
        scoped = await build_scope(db_session, scope_name)
        rows = await db_session.execute(select(Transaction.id).where(*window, *scoped.conditions))
        return {row[0] for row in rows.all()}

    spend_ids = await _ids(SCOPE_SPEND)
    cashflow_ids = await _ids(SCOPE_CASHFLOW)

    assert "txn_scope_card_purchase" in spend_ids
    assert "txn_scope_card_purchase" not in cashflow_ids
    # And the repayment on the same account: scope `spend` does NOT remove it — the premise that it
    # would is false for this shape, because a hand-typed card credit carries no counterparty IBAN
    # and both scopes treat a NULL counterparty as external on purpose.
    assert "txn_scope_card_repayment" in spend_ids
    assert "txn_scope_card_repayment" not in cashflow_ids


# ── the clause no restatement holds ───────────────────────────────────────────────────────────

async def test_a_soft_merged_duplicate_is_counted_by_no_figure_and_the_stamp_says_so(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A transaction the reader merged as a duplicate contributes to no figure, in any scope.

    HELD BY ONE ASSERTION until now — `test_report_top_merchants_excludes_merged_duplicate`, over
    one datasource of fifteen — and a repo-wide grep for `duplicate_of_id` hits no `test_report*`
    file at all. The `excludes_duplicates` flag on the stamp appears in tests only as a frontend
    fixture literal, asserted nowhere.

    WHY THAT IS THIN IN A PARTICULAR WAY. Five of the datasources restate the clause themselves in
    `_grouped_transaction_dataset`, so their numbers stay right even with the clause deleted from
    `build_scope`. The ones that DON'T restate it are held by the scope alone — which is what this
    test measures, at the scope, where all three definitions meet.

    THE COST WHEN IT GOES: a salary imported twice, once from the bank feed and once from a CSV,
    shows as two lines and doubles its category, its month and the net result.
    """
    await _no_setup(monkeypatch)
    await _seed(db_session)

    # Two soft-merged duplicates of rows that already exist: one income, one expense, on the
    # account every scope keeps, so a scope that stopped excluding them cannot hide behind the
    # account clause.
    db_session.add_all(
        [
            Transaction(
                id="txn_scope_salary_dup",
                account_id="acc_scope_current",
                booking_date=DAY,
                value_date=DAY,
                amount=SALARY,
                currency="EUR",
                counterparty_name="Counterparty",
                description="Row",
                category_id="cat_scope_salary",
                is_internal_transfer=False,
                duplicate_of_id="txn_scope_salary",
            ),
            Transaction(
                id="txn_scope_groceries_dup",
                account_id="acc_scope_current",
                booking_date=DAY,
                value_date=DAY,
                amount=-GROCERIES,
                currency="EUR",
                counterparty_name="Counterparty",
                description="Row",
                category_id="cat_scope_groceries",
                is_internal_transfer=False,
                duplicate_of_id="txn_scope_groceries",
            ),
        ]
    )
    await db_session.commit()

    # ALL THREE SCOPES, because a clause that survived in one of them only would otherwise pass.
    # Every figure here is the fixture's own constant: the duplicates changed nothing.
    for scope_name, income, expense, rows in (
        (SCOPE_CASHFLOW, CASHFLOW_INCOME, CASHFLOW_EXPENSE, 2),
        (SCOPE_SPEND, SPEND_INCOME, SPEND_EXPENSE, 4),
        (SCOPE_ACTIVITY, ACTIVITY_INCOME, ACTIVITY_EXPENSE, 6),
    ):
        measured = await _scoped_totals(db_session, scope_name)
        assert measured == pytest.approx((rows, income, expense), abs=MONEY_EPSILON), (
            f"scope {scope_name} counted a soft-merged duplicate: {measured}"
        )

    # AND THE STAMP SAYS SO, which is the half nothing held. `formula` is chosen deliberately: it
    # is single-held by the scope, with no restatement of its own to fall back on.
    body = _preview_body("formula", ["line"], ["value"])
    body["config_json"]["widgets"][0]["datasource"]["filters"] = {
        "formula": "income - expense",
        "label": "Net",
    }
    resp = await client.post("/api/v1/reports/preview", json=body)
    assert resp.status_code == 200, resp.text
    resolved = resp.json()["resolved_widgets"][0]

    row = resolved["dataset"][0]
    assert float(row["income"]) == pytest.approx(CASHFLOW_INCOME, abs=MONEY_EPSILON)
    assert float(row["expense"]) == pytest.approx(CASHFLOW_EXPENSE, abs=MONEY_EPSILON)
    assert float(row["transactions"]) == pytest.approx(2.0, abs=MONEY_EPSILON)

    scope = resolved["question"]["scope"]
    assert scope["name"] == SCOPE_CASHFLOW
    assert scope["excludes_duplicates"] is True, (
        "the stamp claims the figure excludes duplicates; nothing checked that it does"
    )


# ── the datasources whose assignment moved ──────────────────────────────────────────────────────

async def test_cashflow_by_account_drops_the_hand_kept_account_entirely(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The consequence of `cashflow` on a per-account breakdown, pinned rather than discovered.

    The hand-kept account does not appear at all — no empty row, no zero column. That is deliberate
    and it is why #658's cover line must be able to name the accounts covered.
    """
    await _no_setup(monkeypatch)
    await _seed(db_session)

    preview = await client.post(
        "/api/v1/reports/preview",
        json=_preview_body("cashflow_by_account", ["account"], ["income", "expense"]),
    )
    assert preview.status_code == 200
    resolved = preview.json()["resolved_widgets"][0]
    accounts = {str(row["account"]) for row in resolved["dataset"]}

    assert accounts == {"Current"}
    assert "Card (hand-kept)" not in accounts
    total_income = sum(float(row["income"] or 0.0) for row in resolved["dataset"])
    assert abs(total_income - CASHFLOW_INCOME) < MONEY_EPSILON
    assert resolved["question"]["scope"]["name"] == SCOPE_CASHFLOW


async def test_for_own_transfers_lifts_exactly_three_clauses_and_keeps_the_rest(
    db_session: AsyncSession,
) -> None:
    """`for_own_transfers` is a subtraction, and this is the count that proves it.

    Three clauses go, because removing transfers between your own accounts IS this scope's job and
    it does it three independent ways: the `is_internal_transfer` flag, the category net that
    catches a transfer the matcher missed, and the own-counterparty clause. All three are
    recognised by compiled text, which is only safe because the module that writes them also writes
    the lift. If SQLAlchemy ever renders one differently, this fails with a count rather than
    silently returning a scope that still throws every transfer away — which is exactly how the
    money-flow Savings row measured 0,00 over a window holding two real transfers, three times
    running, once per clause.

    WHAT MUST NOT GO: the account narrowing, the duplicate rule, the own-counterparty clause, and
    the reader's own category filter. Lifting the app's net must not lift the reader's choice.
    """
    await _seed(db_session)
    scoped = await build_scope(db_session, SCOPE_CASHFLOW)
    assert scoped.scope.excludes_internal_transfers is True
    assert scoped.scope.excludes_cashflow_excluded_categories is True
    assert scoped.scope.excludes_own_counterparties is True

    lifted = for_own_transfers(scoped)
    assert len(lifted.conditions) == len(scoped.conditions) - 3, "exactly three clauses go"
    assert lifted.scope.excludes_internal_transfers is False, "and the stamp says so"
    assert lifted.scope.excludes_cashflow_excluded_categories is False
    assert lifted.scope.excludes_own_counterparties is False

    gone = {
        str(Transaction.is_internal_transfer.is_(False)),
        str(_excluded_category_clause()),
        str(_external_counterparty_clause()),
    }
    assert gone <= {str(c) for c in scoped.conditions}, "both were there to begin with"
    assert not (gone & {str(c) for c in lifted.conditions})
    assert {str(c) for c in lifted.conditions} < {str(c) for c in scoped.conditions}

    # THE READER'S OWN FILTER IS NOT THE APP'S NET. A scope built with a category exclusion of its
    # own keeps that clause through the lift; without this, switching off "Vakantie" would quietly
    # stop applying to the one row set that reads transfers.
    filtered = await build_scope(
        db_session,
        SCOPE_CASHFLOW,
        report_filter=ReportFilter(exclude_category_ids=("cat_scope_groceries",)),
    )
    lifted_filtered = for_own_transfers(filtered)
    assert len(lifted_filtered.conditions) == len(filtered.conditions) - 3
    # THE READER'S CLAUSE IS THE ONE EXTRA. Its ids are bind parameters, so the compiled text does
    # not carry them — the count is what proves it survived: the filtered scope, lifted, holds
    # exactly one clause more than the unfiltered scope, lifted.
    assert len(lifted_filtered.conditions) == len(lifted.conditions) + 1

    # LIFTING TWICE CHANGES NOTHING, so a caller cannot subtract a clause that is already gone.
    assert len(for_own_transfers(lifted).conditions) == len(lifted.conditions)


async def test_money_flow_retained_tail_follows_the_cashflow_scope(
    db_session: AsyncSession,
) -> None:
    """`_gross_by_category`, through the one caller whose identity is visible in its output.

    The Retained tail is `total_income - total_expense` over ONE row set, less any measured
    transfer. Under `cashflow` that is 3000.00 - 120.00 = 2880.00; unscoped it is
    5590.00 - 475.00 = 5115.00. `profit_loss` (Net result) and `cashflow_statement` (Net cash flow)
    read the same helper and move with it.

    IT USED TO BE THE SAVINGS TAIL, and that is the whole of what changed on 2 September: Savings
    now carries the MEASURED transfers to your own savings accounts, because the sheet draws that
    row with the transfer swatch and her footnote about transfers. What is left after spending and
    transferring is a different fact and gets a different node. This seed makes no transfer, so the
    residual is the entire surplus and the arithmetic below is unchanged.
    """
    await _seed(db_session)
    flows = await _dataset_for_widget(
        db=db_session,
        datasource_key="money_flow",
        from_date=FROM_DATE,
        to_date=TO_DATE,
        dimensions=["source", "target"],
        metrics=["amount"],
        merged_filters={},
    )
    tails = [row for row in flows if str(row["target"]).strip() == "Retained"]
    assert len(tails) == 1
    assert abs(float(tails[0]["amount"]) - (CASHFLOW_INCOME - CASHFLOW_EXPENSE)) < MONEY_EPSILON
    # AND NO SAVINGS ROW AT ALL, because nothing was transferred. A node that appeared here anyway
    # would be the old residual wearing the new name.
    assert [row for row in flows if str(row["target"]).strip() == "Savings"] == []


async def test_money_flow_savings_is_a_measured_transfer_and_the_hub_still_balances(
    db_session: AsyncSession,
) -> None:
    """Her `cijfers die kloppen` puts "Naar eigen rekeningen" beside "Uitgaven" as a DESTINATION.

    Measured on the review ledger before this was built: the Savings row was
    `total_income - total_expense` — in August 1105.06 against 435.64 of real transfers, and in a
    month that overspent the row vanished while the household had still moved money to savings. The
    footnote under it ("Overboekingen tussen eigen rekeningen tellen niet mee als uitgave")
    described a transfer the number was not.

    This seeds one real transfer of 400.00 from the current account to the savings account and
    asserts three things: Savings carries exactly that, Retained carries the rest, and the hub's
    in-sum still equals its out-sum — which is what a Sankey cannot survive without.
    """
    await _seed(db_session)
    # THE SAVINGS ACCOUNT NEEDS ITS KIND. `_seed` leaves `manual_account_kind` null on it, which is
    # correct for the clauses that file measures; the destination kind is what THIS one turns on.
    savings_account = await db_session.get(Account, "acc_scope_savings")
    assert savings_account is not None
    savings_account.manual_account_kind = "savings"

    out_leg = Transaction(
        id="tx_scope_transfer_out",
        account_id="acc_scope_current",
        booking_date=FROM_DATE,
        amount=-400.0,
        currency="EUR",
        description="To savings",
        is_internal_transfer=True,
        # IN A CATEGORY THE CASHFLOW SCOPE EXCLUDES, because that is what a real one looks like.
        # Every transfer on the review ledger is filed under `Internal Transfer`, which carries
        # `is_excluded_from_cashflow` — and with that clause still in force this query measured
        # 0,00 over a window holding two real transfers. A fixture with no category would pass
        # over the defect this test exists for.
        category_id="cat_scope_savings_transfer",
    )
    in_leg = Transaction(
        id="tx_scope_transfer_in",
        account_id="acc_scope_savings",
        booking_date=FROM_DATE,
        amount=400.0,
        currency="EUR",
        description="From current",
        is_internal_transfer=True,
    )
    db_session.add_all([out_leg, in_leg])
    await db_session.flush()
    out_leg.matched_transfer_id = in_leg.id
    in_leg.matched_transfer_id = out_leg.id
    await db_session.flush()

    flows = await _dataset_for_widget(
        db=db_session,
        datasource_key="money_flow",
        from_date=FROM_DATE,
        to_date=TO_DATE,
        dimensions=["source", "target"],
        metrics=["amount"],
        merged_filters={},
    )

    savings_rows = [row for row in flows if str(row["target"]).strip() == "Savings"]
    assert len(savings_rows) == 1, "the measured transfer is one row"
    assert abs(float(savings_rows[0]["amount"]) - 400.0) < MONEY_EPSILON

    retained_rows = [row for row in flows if str(row["target"]).strip() == "Retained"]
    assert len(retained_rows) == 1
    assert (
        abs(float(retained_rows[0]["amount"]) - (CASHFLOW_INCOME - CASHFLOW_EXPENSE - 400.0))
        < MONEY_EPSILON
    )

    # THE HUB BALANCES. Without this the two assertions above pass on a drawing that leaks: a node
    # whose inflow and outflow differ renders as a stub the reader cannot tell from a category.
    hub = next(str(row["target"]) for row in flows if str(row["target"]).strip() == "Income")
    hub_in = sum(float(r["amount"]) for r in flows if r["target"] == hub)
    hub_out = sum(float(r["amount"]) for r in flows if r["source"] == hub)
    assert abs(hub_in - hub_out) < MONEY_EPSILON


async def test_formula_variables_follow_the_cashflow_scope_and_say_what_they_do_not_cover(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A savings rate is the sharpest propagation: it looks exactly as confident as a correct one.

    `(income - expense) / income * 100` reads 96.00 under `cashflow` and 91.50 unscoped — neither
    of which announces itself as wrong. And the stamp says which three variables the scope does not
    cover, rather than letting one scope name claim all eight.
    """
    await _no_setup(monkeypatch)
    await _seed(db_session)

    body = _preview_body("formula", ["line"], ["value"])
    body["config_json"]["widgets"][0]["datasource"]["filters"] = {
        "formula": "(income - expense) / income * 100",
        "label": "Savings rate",
    }
    preview = await client.post("/api/v1/reports/preview", json=body)
    assert preview.status_code == 200
    resolved = preview.json()["resolved_widgets"][0]
    row = resolved["dataset"][0]

    assert abs(float(row["income"]) - CASHFLOW_INCOME) < MONEY_EPSILON
    assert abs(float(row["expense"]) - CASHFLOW_EXPENSE) < MONEY_EPSILON
    assert abs(float(row["transactions"]) - 2.0) < MONEY_EPSILON
    expected_rate = (CASHFLOW_INCOME - CASHFLOW_EXPENSE) / CASHFLOW_INCOME * 100.0
    assert abs(float(row["value"]) - expected_rate) < MONEY_EPSILON  # 96.00

    scope = resolved["question"]["scope"]
    assert scope["name"] == SCOPE_CASHFLOW
    assert scope["unscoped_fields"] == ["assets", "liabilities", "net_worth"]


async def test_transaction_volume_trend_is_activity_and_counts_every_account(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`activity` changes no number here today — and the test says so with a number, not a shrug.

    Six rows, not two and not four: a volume chart that dropped the hand-kept account or the
    excluded category would be measuring cashflow under an activity heading.
    """
    await _no_setup(monkeypatch)
    await _seed(db_session)

    preview = await client.post(
        "/api/v1/reports/preview",
        json=_preview_body("transaction_volume_trend", ["month"], ["transaction_count", "volume"]),
    )
    assert preview.status_code == 200
    resolved = preview.json()["resolved_widgets"][0]
    row = resolved["dataset"][0]

    assert int(row["transaction_count"]) == 6
    assert abs(float(row["volume"]) - (ACTIVITY_INCOME + ACTIVITY_EXPENSE)) < MONEY_EPSILON
    scope = resolved["question"]["scope"]
    assert scope["name"] == SCOPE_ACTIVITY
    assert scope["restricts_accounts"] is False
    assert scope["excludes_own_counterparties"] is False
    assert scope["excludes_cashflow_excluded_categories"] is False
    assert scope["account_ids"] is None


# ── the drilldown must list what the bar counted ────────────────────────────────────────────────

async def test_the_drilldown_lists_exactly_the_rows_the_widget_counted(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A chart right and the list behind it wrong is worse than both being wrong together.

    Six rows before this change, two after — and the two the chart stopped counting must be the two
    the list stops showing, named individually rather than counted.
    """
    await _no_setup(monkeypatch)
    await _seed(db_session)

    resp = await client.post(
        "/api/v1/reports/drilldown",
        json={
            "datasource_key": "income_vs_expense_trend",
            "dimensions": ["month"],
            "from_date": FROM_DATE.isoformat(),
            "to_date": TO_DATE.isoformat(),
            "runtime_filters": {},
            "datasource_filters": {"exclude_internal": True},
            "selected_row": {"month": MONTH},
            "limit": 150,
        },
    )
    assert resp.status_code == 200
    payload = resp.json()
    listed = {row["id"] for row in payload["rows"]}

    assert payload["total_rows"] == 2
    assert listed == {"txn_scope_salary", "txn_scope_groceries"}
    for dropped in (
        "txn_scope_card_repayment",
        "txn_scope_card_purchase",
        "txn_scope_excluded",
        "txn_scope_own_iban",
    ):
        assert dropped not in listed


# ── the guards that keep the map honest ────────────────────────────────────────────────────────

def test_datasource_scopes_covers_every_allowed_datasource() -> None:
    """A new datasource cannot arrive with no scope decision taken.

    `None` in the map is an ASSIGNMENT — "this reads no transaction" — and a missing key is a
    mistake. Equality, not containment, so a key removed from the allow-list also has to leave here.
    """
    assert set(DATASOURCE_SCOPES) == set(_ALLOWED_DATASOURCES)


def test_the_merchant_alias_carries_the_same_scope_as_the_key_it_normalises_to() -> None:
    """Ten of the fourteen shipped presets use the alias; the key nobody can reach is the other one.

    Keying only the normalised name would give all ten `None` while `top_merchants` got a scope.
    """
    assert DATASOURCE_SCOPES["top_merchants_by_volume"] == DATASOURCE_SCOPES["top_merchants"]


def test_require_scope_refuses_a_missing_scope_instead_of_applying_none() -> None:
    """The absence of a scope is an error, not an empty WHERE.

    An empty condition tuple is the unscoped figure this module exists to remove, and it would look
    exactly like a correct one on the page — while wearing a stamp that said it was scoped.
    """
    with pytest.raises(ReportScopeMissingError):
        require_scope(None, "income_vs_expense_trend")


async def test_the_cashflow_scope_selects_the_same_accounts_as_the_dashboard(
    db_session: AsyncSession,
) -> None:
    """The one restatement this change makes, pinned so it cannot drift.

    `report_scope._payment_account_ids` restates `_dashboard_helpers._eb_account_ids` because a
    service must not import an endpoints module. That is a second copy of one definition — the fault
    class this module exists to end — so it is asserted equal rather than trusted. Converging them
    properly means editing dashboard money paths and is a separate, approved change.
    """
    await _seed(db_session)
    scoped = await build_scope(db_session, SCOPE_CASHFLOW)
    assert scoped.scope.account_ids is not None
    assert set(scoped.scope.account_ids) == set(await _eb_account_ids(db_session))
    assert "acc_scope_card" not in set(scoped.scope.account_ids)


async def test_leaving_internal_transfers_in_is_recorded_in_the_stamp(
    db_session: AsyncSession,
) -> None:
    """The one control that can loosen a scope says so on the page.

    `exclude_internal: false` is honoured, not overruled and not silently ignored — and a cover that
    reads the stamp can then decline to summarise a report whose widgets disagree about it.
    """
    await _seed(db_session)
    strict = await build_scope(db_session, SCOPE_CASHFLOW)
    loose = await build_scope(db_session, SCOPE_CASHFLOW, include_internal_transfers=True)

    assert strict.scope.excludes_internal_transfers is True
    assert loose.scope.excludes_internal_transfers is False
    assert len(loose.conditions) == len(strict.conditions) - 1
