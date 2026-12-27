"""The report filter (designer's `BOUWERSCHERM.md` §23) — one ledger, one exclusion, every column.

WHAT THIS FILE IS FOR, in her words: *"Het geldt ook voor de vergelijkperiode. Twee kolommen waarvan
er één iets anders telt, is de ergste soort fout: hij ziet er goed uit."* A filter applied to the
current window and not to the comparison window produces a page that is internally consistent,
carries a plausible percentage, and is wrong — with nothing on it that a reader could catch. So the
comparison column is asserted here beside the current one, on the same row of the same statement.

EVERY ROW IS FABRICATED. The review ledger cannot fail this test: it has no account whose removal
changes a figure by a known amount, and no month pair whose two columns can be compared row by row.
So the fixture manufactures two months, two accounts and two categories, with the arithmetic written
down at the top so a reader can check it without reading the assertions.

THE UNCATEGORISED ROW IS THE ONE THAT PROVES THE CATEGORY CLAUSE IS WRITTEN CORRECTLY. Excluding a
category must not also delete everything nobody has filed yet — absence of a label is not evidence
of that label — and a fixture without such a row goes green on the wrong predicate.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.report_planner import _empty_reason
from app.services.report_scope import (
    NO_FILTER,
    SCOPE_CASHFLOW,
    ReportFilter,
    ReportScope,
    build_scope,
)
from app.services.report_templates import validate_template_config

pytestmark = pytest.mark.asyncio

THIS_FROM = date(2026, 4, 1)
THIS_TO = date(2026, 4, 30)
THIS_DAY = date(2026, 4, 15)
# The FIRST day of the previous window, not the fifteenth: a comparison window that begins before
# the first datum is not opened at all (her 26.3, since 13 September), and this file's comparison
# tests are about the filter reaching both windows, not about that rule. The window is the
# previous calendar month (#2752), so April's opens on 1 March.
PREV_DAY = date(2026, 3, 1)

MAIN_IBAN = "NL90ABNA0123456741"
SIDE_IBAN = "NL90ABNA0123456742"

# Per month, per account, so the two columns can be checked against each other.
MAIN_SALARY = 4_000.00
MAIN_RENT = 1_200.00
SIDE_SALARY = 500.00
SIDE_RENT = 100.00
UNFILED_SPEND = 70.00  # on the MAIN account, no category at all

FULL_INCOME = MAIN_SALARY + SIDE_SALARY  # 4500.00
WITHOUT_SIDE_INCOME = MAIN_SALARY  # 4000.00


async def _seed(db: AsyncSession) -> None:
    """Two accounts, two categories, the same five rows in two consecutive months."""
    main = Account(
        id="acc_filter_main",
        iban=MAIN_IBAN,
        name="Main",
        balance=2_000.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
        is_own_account=True,
    )
    side = Account(
        id="acc_filter_side",
        iban=SIDE_IBAN,
        name="Side",
        balance=800.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
        is_own_account=True,
    )
    salary = Category(id="cat_filter_salary", name="Salary", is_excluded_from_cashflow=False)
    rent = Category(id="cat_filter_rent", name="Rent", is_excluded_from_cashflow=False)
    db.add_all([main, side, salary, rent])
    await db.flush()

    def _txn(
        txn_id: str,
        account_id: str,
        amount: float,
        category_id: str | None,
        day: date,
    ) -> Transaction:
        return Transaction(
            id=txn_id,
            account_id=account_id,
            booking_date=day,
            value_date=day,
            amount=amount,
            currency="EUR",
            counterparty_name="Counterparty",
            counterparty_iban=None,
            description="Row",
            category_id=category_id,
            is_internal_transfer=False,
            is_manual_override=False,
        )

    rows: list[Transaction] = []
    for tag, day in (("cur", THIS_DAY), ("prev", PREV_DAY)):
        rows += [
            _txn(f"txn_filter_{tag}_main_salary", main.id, MAIN_SALARY, salary.id, day),
            _txn(f"txn_filter_{tag}_main_rent", main.id, -MAIN_RENT, rent.id, day),
            _txn(f"txn_filter_{tag}_side_salary", side.id, SIDE_SALARY, salary.id, day),
            _txn(f"txn_filter_{tag}_side_rent", side.id, -SIDE_RENT, rent.id, day),
            # NO CATEGORY. The row that keeps the category clause honest.
            _txn(f"txn_filter_{tag}_unfiled", main.id, -UNFILED_SPEND, None, day),
        ]
    db.add_all(rows)
    await db.commit()


async def _no_setup(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)


def _preview_body(
    key: str,
    dimensions: list[str],
    metrics: list[str],
    *,
    filters: dict[str, Any] | None = None,
    widget_filters: dict[str, Any] | None = None,
    compare: bool | None = None,
) -> dict[str, Any]:
    config: dict[str, Any] = {
        "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 12, "h": 4}],
        "widgets": [
            {
                "id": "w1",
                "type": "table",
                "datasource": {
                    "key": key,
                    "dimensions": dimensions,
                    "metrics": metrics,
                    "filters": {"exclude_internal": True, **(widget_filters or {})},
                },
            }
        ],
    }
    if filters is not None:
        config["filters"] = filters
    if compare is not None:
        config["compare"] = compare
    return {
        "from_date": THIS_FROM.isoformat(),
        "to_date": THIS_TO.isoformat(),
        "locale": "en",
        "runtime_filters": {},
        "config_json": config,
    }


# ── the value object ───────────────────────────────────────────────────────────────────────────


def test_an_unreadable_filter_means_the_whole_report() -> None:
    """Fail towards the FULL report, never towards a smaller one.

    A config is data on disk: it predates the field, was hand-edited, or came back from an older
    client. Dropping rows because a filter could not be parsed is the one direction in which a
    silent failure changes every figure on every page.
    """
    for raw in (None, [], "everything", {"exclude_account_ids": "acc_1"}, {}):
        assert ReportFilter.from_config(raw) == NO_FILTER, raw
    assert NO_FILTER.is_active is False


def test_the_filter_keeps_order_and_drops_repeats_and_blanks() -> None:
    parsed = ReportFilter.from_config(
        {"exclude_account_ids": ["b", "a", "b", "", "  ", " c "], "exclude_category_ids": ["x"]}
    )
    assert parsed.exclude_account_ids == ("b", "a", "c")
    assert parsed.exclude_category_ids == ("x",)
    assert parsed.is_active is True


# ── the scope ──────────────────────────────────────────────────────────────────────────────────


async def test_excluding_an_account_shortens_the_list_the_cover_would_name(
    db_session: AsyncSession,
) -> None:
    """The filter NARROWS the account set the scope already chose, rather than annotating it.

    The cover page names the accounts a report covers. After a filter that list is shorter — if the
    exclusion were a separate clause the cover would keep naming an account no figure under it
    counted, which is the same class of untruth this whole scope module exists to end.
    """
    await _seed(db_session)

    full = await build_scope(db_session, SCOPE_CASHFLOW)
    assert full.scope.account_ids is not None
    assert "acc_filter_side" in full.scope.account_ids

    filtered = await build_scope(
        db_session,
        SCOPE_CASHFLOW,
        report_filter=ReportFilter(exclude_account_ids=("acc_filter_side",)),
    )
    assert filtered.scope.account_ids is not None
    assert "acc_filter_side" not in filtered.scope.account_ids
    assert filtered.scope.excluded_account_ids == ("acc_filter_side",)
    # AND THE NAMES TRAVEL WITH THE IDS. They are two tuples that must stay the same length.
    assert filtered.scope.account_names is not None
    assert len(filtered.scope.account_names) == len(filtered.scope.account_ids)


async def test_the_memo_does_not_hand_one_report_another_report_s_exclusions(
    db_session: AsyncSession,
) -> None:
    """One cache, two filters, two answers — the quietest possible wrong number if it were one."""
    await _seed(db_session)
    cache: dict[Any, Any] = {}

    unfiltered = await build_scope(db_session, SCOPE_CASHFLOW, cache=cache)
    filtered = await build_scope(
        db_session,
        SCOPE_CASHFLOW,
        report_filter=ReportFilter(exclude_account_ids=("acc_filter_side",)),
        cache=cache,
    )
    assert unfiltered.scope.account_ids != filtered.scope.account_ids


# ── the two columns ────────────────────────────────────────────────────────────────────────────


async def test_the_comparison_column_counts_the_same_rows_as_the_current_one(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Her §23, the sentence this file exists for.

    The fixture puts IDENTICAL rows in both months, so the two columns of a result statement must be
    equal — with a filter on and with it off. A filter that reached only the current window would
    leave `previous` at the unfiltered total, and the page would print a confident percentage
    difference between two windows that counted different accounts.
    """
    await _no_setup(monkeypatch)
    await _seed(db_session)

    async def total_income(filters: dict[str, Any] | None) -> tuple[float, float]:
        response = await client.post(
            "/api/v1/reports/preview",
            json=_preview_body(
                "profit_loss",
                ["line"],
                ["amount", "previous"],
                filters=filters,
                widget_filters={"compare_to": "previous_period"},
            ),
        )
        assert response.status_code == 200, response.text
        rows = response.json()["resolved_widgets"][0]["dataset"]
        total = next(r for r in rows if r["group"] == "income" and r["kind"] == "total")
        return float(total["amount"] or 0.0), float(total["previous"] or 0.0)

    current, previous = await total_income(None)
    assert abs(current - FULL_INCOME) < MONEY_EPSILON, (
        f"the fixture gives {current:.2f} where the ledger holds {FULL_INCOME:.2f} — "
        "fix the fixture, not the filter"
    )
    assert abs(previous - FULL_INCOME) < MONEY_EPSILON, "both months hold the same rows"

    current, previous = await total_income({"exclude_account_ids": ["acc_filter_side"]})
    assert abs(current - WITHOUT_SIDE_INCOME) < MONEY_EPSILON
    assert abs(previous - WITHOUT_SIDE_INCOME) < MONEY_EPSILON, (
        f"the comparison column says {previous:.2f} where the filtered current column says "
        f"{current:.2f}; one of the two counted an account the other did not"
    )


async def test_the_compare_switch_off_asks_for_no_previous_window(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Her §9: "Vergelijk met vorige periode" is one switch on the report.

    The fixture holds identical rows in both months, so with the switch on (or absent, which is on)
    the statement's `previous` equals the current column. With it off the planner must not open a
    comparison window at all — the block's own `compare_to: previous_period` says WHICH window, the
    switch says WHETHER — so nothing is counted for `previous`. Since 13 September the row then
    carries NO comparison keys at all (her 26.4: nobody asked), where it used to carry a zero that
    read like a measurement; what this test holds is that the switch reaches the planner and wins
    over the block.
    """
    await _no_setup(monkeypatch)
    await _seed(db_session)

    async def income_total(compare: bool | None) -> dict[str, Any]:
        response = await client.post(
            "/api/v1/reports/preview",
            json=_preview_body(
                "profit_loss",
                ["line"],
                ["amount", "previous"],
                widget_filters={"compare_to": "previous_period"},
                compare=compare,
            ),
        )
        assert response.status_code == 200, response.text
        rows = response.json()["resolved_widgets"][0]["dataset"]
        return next(r for r in rows if r["group"] == "income" and r["kind"] == "total")

    assert abs(float((await income_total(None))["previous"]) - FULL_INCOME) < MONEY_EPSILON, (
        "absent reads on"
    )
    assert abs(float((await income_total(True))["previous"]) - FULL_INCOME) < MONEY_EPSILON
    off = await income_total(False)
    assert "previous" not in off and "delta_pct" not in off, (
        "the switch is off and the row still carries a comparison"
    )


async def test_a_comparison_window_that_begins_before_the_data_is_not_compared(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Her 26.3, third clause: "over die grens heen wordt niet vergeleken" — and her 26.4 row
    "bestaat niet → geen vergelijking". Measured 13 September: a full month against half a
    month printed a confident percentage about nothing."""
    await _no_setup(monkeypatch)
    await _seed(db_session)  # the ledger's first row sits on PREV_DAY
    body = _preview_body(
        "profit_loss",
        ["line"],
        ["amount", "previous", "delta_pct"],
        widget_filters={"compare_to": "previous_period"},
    )
    # A period that starts the day after the first row: its equal-length predecessor ends ON
    # the first row and begins weeks before the data does.
    body["from_date"] = (PREV_DAY + timedelta(days=1)).isoformat()
    response = await client.post("/api/v1/reports/preview", json=body)
    assert response.status_code == 200, response.text
    rows = response.json()["resolved_widgets"][0]["dataset"]
    total = next(r for r in rows if r["group"] == "income" and r["kind"] == "total")
    assert "previous" in total, "the comparison was asked for, so the key is there"
    assert total["previous"] is None, (
        f"the previous window begins before the data and was still counted: {total['previous']}"
    )
    assert total["delta_pct"] is None


async def test_an_uncategorised_row_survives_an_exclusion_by_category(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Switching off `Rent` must not also delete everything nobody has filed yet."""
    await _no_setup(monkeypatch)
    await _seed(db_session)

    response = await client.post(
        "/api/v1/reports/preview",
        json=_preview_body(
            "profit_loss",
            ["line"],
            ["amount"],
            filters={"exclude_category_ids": ["cat_filter_rent"]},
        ),
    )
    assert response.status_code == 200, response.text
    rows = response.json()["resolved_widgets"][0]["dataset"]
    expense_total = next(r for r in rows if r["group"] == "expense" and r["kind"] == "total")
    # Rent is gone from both accounts; the unfiled row is not.
    assert abs(float(expense_total["amount"] or 0.0) - UNFILED_SPEND) < MONEY_EPSILON


# ── why a block is empty ───────────────────────────────────────────────────────────────────────


def _scope(*, restricts: bool, accounts: tuple[str, ...] | None) -> ReportScope:
    return ReportScope(
        name=SCOPE_CASHFLOW,
        excludes_internal_transfers=True,
        excludes_duplicates=True,
        excludes_own_counterparties=True,
        excludes_cashflow_excluded_categories=True,
        restricts_accounts=restricts,
        account_ids=accounts,
        account_names=accounts,
    )


def test_the_filter_wins_over_the_block_source() -> None:
    """Her §23: *"Het filter wint van de blokbron."*

    A filter that empties the account set makes BOTH conditions true at once. The reader must be
    told about the one they just did and can undo, not about the one they cannot.
    """
    both_true = _scope(restricts=True, accounts=())
    assert _empty_reason(total_rows=0, scope=both_true, filtered_out=True) == "filtered_out"
    assert _empty_reason(total_rows=0, scope=both_true, filtered_out=False) == "source_unavailable"


def test_a_block_that_drew_something_carries_no_reason() -> None:
    assert _empty_reason(total_rows=3, scope=None, filtered_out=True) is None


def test_an_empty_period_is_an_answer_not_a_refusal() -> None:
    """`no_rows` is the fallback, and it is the sentence that claims the least."""
    assert _empty_reason(total_rows=0, scope=None, filtered_out=False) == "no_rows"
    assert (
        _empty_reason(
            total_rows=0, scope=_scope(restricts=True, accounts=("acc_1",)), filtered_out=False
        )
        == "no_rows"
    )


async def test_a_block_the_filter_emptied_says_so_and_one_with_no_rows_does_not(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The acceptance sentence of block 3, and the owner's own named risk.

    Two empty blocks, two different sentences. Excluding BOTH accounts empties the report; asking
    for a window the ledger has no rows in empties it too. Before `empty_reason` the page said the
    same thing about both, and the thing it said was the wrong one for the filtered case: a reader
    told the period was empty goes and changes the window.
    """
    await _no_setup(monkeypatch)
    await _seed(db_session)

    filtered = await client.post(
        "/api/v1/reports/preview",
        json=_preview_body(
            "income_vs_expense_trend",
            ["month"],
            ["income", "expense"],
            filters={"exclude_account_ids": ["acc_filter_main", "acc_filter_side"]},
        ),
    )
    assert filtered.status_code == 200, filtered.text
    widget = filtered.json()["resolved_widgets"][0]
    assert widget["dataset"] == []
    assert widget["empty_reason"] == "filtered_out"

    empty_window = _preview_body("income_vs_expense_trend", ["month"], ["income", "expense"])
    empty_window["from_date"] = "2020-01-01"
    empty_window["to_date"] = "2020-01-31"
    quiet = await client.post("/api/v1/reports/preview", json=empty_window)
    assert quiet.status_code == 200, quiet.text
    assert quiet.json()["resolved_widgets"][0]["empty_reason"] == "no_rows"


# ── persistence ────────────────────────────────────────────────────────────────────────────────


def test_the_compare_switch_survives_normalisation_and_on_is_not_stored() -> None:
    """The normaliser returns a fresh dict, which is how `filters` was once lost on save."""
    widget = {
        "id": "w1",
        "type": "table",
        "datasource": {"key": "profit_loss", "dimensions": ["line"], "metrics": ["amount"]},
    }
    layout = [{"widgetId": "w1", "x": 0, "y": 0, "w": 12, "h": 4}]
    off = validate_template_config({"layout": layout, "widgets": [widget], "compare": False})
    assert off.get("compare") is False, "off was dropped on save"
    for on in ({"compare": True}, {}):
        kept = validate_template_config({"layout": layout, "widgets": [widget], **on})
        assert "compare" not in kept, "on is the absence of the key, not a stored true"


def test_the_filter_survives_normalisation_and_an_empty_one_is_not_stored() -> None:
    """A root key this function does not name is dropped, and that is how a saved filter vanished.

    The empty case matters as much as the full one: her neutral state IS the whole report, so a
    stored `{"exclude_account_ids": []}` would make every unfiltered report look like one somebody
    had opened the panel on — and the bar would read `0 filters` instead of `Filter`.
    """
    base: dict[str, Any] = {
        "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4}],
        "widgets": [
            {
                "id": "w1",
                "type": "table",
                "datasource": {"key": "profit_loss", "dimensions": ["line"], "metrics": ["amount"]},
            }
        ],
    }

    kept = validate_template_config(
        {**base, "filters": {"exclude_account_ids": ["a", "a", "b"], "exclude_category_ids": []}}
    )
    assert kept["filters"] == {"exclude_account_ids": ["a", "b"]}

    for empty in ({}, {"exclude_account_ids": []}, {"exclude_category_ids": [], "nonsense": 1}):
        assert "filters" not in validate_template_config({**base, "filters": empty}), empty
    assert "filters" not in validate_template_config(base)


def test_paper_and_cover_survive_normalisation_and_the_defaults_are_not_stored() -> None:
    """Paper is a property of the report (her §4, §13) and travels with it since 14 September
    2026: a root key this function does not name is dropped, which is how a chosen Letter and a
    switched-off cover vanished on save. Absent is A4 and "the flow decides", so only a choice is
    kept — and a value that is not one of hers is dropped, never stored to be guessed at later.
    """
    base: dict[str, Any] = {
        "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 12, "h": 4}],
        "widgets": [
            {
                "id": "w1",
                "type": "table",
                "datasource": {"key": "profit_loss", "dimensions": ["line"], "metrics": ["amount"]},
            }
        ],
    }
    kept = validate_template_config({**base, "paper": "letter", "cover": False})
    assert kept.get("paper") == "letter"
    assert kept.get("cover") is False
    assert validate_template_config({**base, "paper": "a4", "cover": True}) == {
        **validate_template_config(base),
        "paper": "a4",
        "cover": True,
    }
    for bad in ({"paper": "tabloid"}, {"paper": 4}, {"cover": "yes"}, {"cover": 1}):
        out = validate_template_config({**base, **bad})
        assert "paper" not in out and "cover" not in out, bad
