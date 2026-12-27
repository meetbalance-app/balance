"""The builder's workbook after #734 — three defects measured there, each one a cell here.

The old file's `Rows` wrote the slice; money was an allowlist of column-name substrings; a number
was formatted `#,##0.##`, one decimal above two in one column. The page's rule is the other way
round — money is the default, the exceptions are listed — and this file holds the workbook to it.
"""

from __future__ import annotations

import io

import pytest
from openpyxl import load_workbook

from app.services.report_workbook import build_builder_xlsx


def _book(widgets: list[dict[str, object]]) -> object:
    return load_workbook(
        io.BytesIO(
            build_builder_xlsx(
                base_currency="EUR",
                resolved_widgets=widgets,
                title_map={"w1": "Budget"},
                report_title="Report",
                period_label="1 – 31 August 2026",
            )
        )
    )


def test_rows_is_what_the_datasource_held_not_the_slice() -> None:
    book = _book(
        [
            {
                "widget_id": "w1",
                "widget_type": "table",
                "datasource_key": "budget_vs_actual_envelope",
                "dataset": [{"category": "Groceries", "budget": 300.0}],
                "total_rows": 540,
            }
        ]
    )
    overview = book.worksheets[0]
    # Row 4 is the contents head; row 5 the one block. Column C is `Rows`.
    assert overview.cell(row=5, column=3).value == 540


def test_money_is_the_default_and_the_exceptions_are_listed() -> None:
    book = _book(
        [
            {
                "widget_id": "w1",
                "widget_type": "table",
                "datasource_key": "budget_vs_actual_envelope",
                "dataset": [
                    {
                        "category": "Groceries",
                        "budget": 300.0,
                        "actual": 312.5,
                        "variance": -12.5,
                        "monthly_equivalent": 25.0,
                        # In points, as the planner sends it: 312.5 of 300 (#2009).
                        "utilization_pct": 104.17,
                        "transaction_count": 14,
                    }
                ],
                "total_rows": 1,
            }
        ]
    )
    sheet = book.worksheets[1]
    heads = {sheet.cell(row=3, column=c).value: c for c in range(1, 8)}
    formats = {name: sheet.cell(row=4, column=c).number_format for name, c in heads.items()}
    for money in ("Budget", "Actual", "Variance", "Monthly Equivalent"):
        assert formats[money] == "€#,##0.00", f"{money}: {formats[money]}"
    # The value stays the planner's points, so the sign is a literal: `0.0%` multiplied it again.
    utilization = sheet.cell(row=4, column=heads["Utilization Pct"])
    assert (utilization.value, utilization.number_format) == (104.17, '0.0"%"')
    assert formats["Transaction Count"] == "#,##0"
    assert "#,##0.##" not in formats.values()


def test_the_rest_is_named_under_the_slice_with_its_sum() -> None:
    """#1269 rule 46: the sheet and the attachment carry "the other N — amount"; the workbook wrote
    only the slice. The line reads the planner's WHOLE totals and subtracts what was drawn, leaves
    a statement's own total row out of the drawn side, and prints nothing for a ratio."""
    widgets = [
        {
            "widget_id": "w1",
            "widget_type": "table",
            "datasource_key": "top_counterparties",
            "dataset": [
                {"counterparty": "Albert Heijn", "amount": -312.5, "transaction_count": 12, "share_pct": 31.2},
                {"counterparty": "Jumbo", "amount": -187.5, "transaction_count": 9, "share_pct": 18.8},
                {"counterparty": "Total", "amount": -500.0, "transaction_count": 21, "kind": "total"},
            ],
            "total_rows": 21,
            "question": {"totals": {"amount": -1000.0, "transaction_count": 60, "share_pct": 100.0}},
        }
    ]
    labels = {"rest.w1": "de overige 19"}
    raw = build_builder_xlsx(
        base_currency="EUR",
        resolved_widgets=widgets, title_map={"w1": "Top"}, report_title="Report",
        period_label="August 2026", labels=labels,
    )
    book = load_workbook(io.BytesIO(raw))
    ws = book["Top"]
    # Header on row 3, three data rows on 4–6, the rest on 7.
    assert ws.cell(row=7, column=1).value == "de overige 19"
    assert ws.cell(row=7, column=2).value == pytest.approx(-1000.0 - (-312.5 - 187.5))
    assert ws.cell(row=7, column=3).value == pytest.approx(60 - 21)
    assert ws.cell(row=7, column=4).value is None, "a difference of percentages is not a percentage"
    assert ws.cell(row=7, column=2).number_format == ws.cell(row=4, column=2).number_format


def test_no_rest_line_when_nothing_was_cut_or_no_total_was_stamped() -> None:
    def sheet(widget: dict[str, object]):
        raw = build_builder_xlsx(
            base_currency="EUR",
            resolved_widgets=[widget], title_map={"w1": "T"}, report_title="R", period_label="p"
        )
        return load_workbook(io.BytesIO(raw))["T"]

    unsliced = {
        "widget_id": "w1", "widget_type": "table", "datasource_key": "x",
        "dataset": [{"a": "x", "amount": 1.0}], "total_rows": 1,
        "question": {"totals": {"amount": 1.0}},
    }
    assert sheet(unsliced).cell(row=5, column=1).value is None
    no_total = {
        "widget_id": "w1", "widget_type": "table", "datasource_key": "x",
        "dataset": [{"a": "x", "amount": 1.0}], "total_rows": 9, "question": {},
    }
    assert sheet(no_total).cell(row=5, column=1).value is None
    only_a_ratio = {
        "widget_id": "w1", "widget_type": "table", "datasource_key": "x",
        "dataset": [{"a": "x", "share_pct": 40.0}], "total_rows": 9,
        "question": {"totals": {"share_pct": 100.0}},
    }
    assert sheet(only_a_ratio).cell(row=5, column=1).value is None
