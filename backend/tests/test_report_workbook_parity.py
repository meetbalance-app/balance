"""The builder's workbook writes exact money in the base's own format (#1849, plan #1811 step 6).

A money cell is written as a `Decimal` on the base currency's grid, never as a float, and the
rest line under a cut slice is the planner's total minus the drawn rows, subtracted
exactly. The number format names the base currency and has its decimals, where it was a fixed
euro sign. The test opens the XLSX bytes and reads each money cell's stored text back as the
exact `Decimal`.
"""

from __future__ import annotations

import io
import re
import zipfile
from decimal import Decimal

import pytest
from openpyxl import load_workbook

from app.services.report_workbook import build_builder_xlsx

_DATASET = [
    {"counterparty": "A", "amount": -312.5, "transaction_count": 12},
    {"counterparty": "B", "amount": 0.1, "transaction_count": 9},
    {"counterparty": "C", "amount": 0.2, "transaction_count": 3},
]
_WIDGET = {
    "widget_id": "w1",
    "widget_type": "table",
    "datasource_key": "top_merchants",
    "dataset": _DATASET,
    "total_rows": 40,
    "question": {"totals": {"amount": -1000.3, "transaction_count": 60}},
}


def _xlsx(base_currency: str, widget: dict[str, object] = _WIDGET) -> bytes:
    return build_builder_xlsx(
        resolved_widgets=[widget], title_map={"w1": "Top"}, report_title="Report",
        period_label="August 2026", base_currency=base_currency,
    )


def _stored_texts(raw: bytes, column: str) -> dict[int, str]:
    """Row number → the text the sheet stores for `column` on that row, as Excel reads it."""
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        sheet = archive.read("xl/worksheets/sheet2.xml").decode("utf-8")
    cells = re.findall(rf'<c r="{column}(\d+)"[^>]*>(?:<v>([^<]*)</v>)?', sheet)
    return {int(row): text for row, text in cells if text}


@pytest.mark.parametrize("base_currency", ["EUR", "USD"])
def test_each_money_cell_reads_back_as_the_exact_decimal(base_currency: str) -> None:
    stored = _stored_texts(_xlsx(base_currency), "B")
    expected = {4: "-312.50", 5: "0.10", 6: "0.20", 7: "-688.10"}
    assert {row: Decimal(text) for row, text in stored.items()} == {
        row: Decimal(text) for row, text in expected.items()
    }


def test_a_rest_of_nothing_is_a_zero_without_a_sign() -> None:
    """0.3 minus (0.1 + 0.2) in floats is -5.6e-17, which rounded to the cent was stored as -0."""
    widget = {
        **_WIDGET,
        "dataset": [{"counterparty": "A", "amount": 0.1}, {"counterparty": "B", "amount": 0.2}],
        "question": {"totals": {"amount": 0.3}},
    }
    rest = _stored_texts(_xlsx("EUR", widget), "B")[6]
    assert Decimal(rest) == 0 and not Decimal(rest).is_signed(), rest


def test_the_rest_line_is_subtracted_exactly() -> None:
    """-1000.3 minus (-312.5 + 0.1 + 0.2) in floats is -688.1000000000001; in decimals -688.10."""
    sheet = load_workbook(io.BytesIO(_xlsx("EUR")))["Top"]
    assert Decimal(str(sheet.cell(row=7, column=2).value)) == Decimal("-688.10")
    assert sheet.cell(row=7, column=3).value == 36


@pytest.mark.parametrize(
    ("base_currency", "money_format"),
    [
        ("EUR", "€#,##0.00"),
        ("USD", "$#,##0.00"),
        ("GBP", "£#,##0.00"),
        ("JPY", "¥#,##0"),
        ("CHF", '"CHF "#,##0.00'),
    ],
)
def test_the_money_format_follows_the_base_currency(base_currency: str, money_format: str) -> None:
    sheet = load_workbook(io.BytesIO(_xlsx(base_currency)))["Top"]
    assert sheet.cell(row=4, column=2).number_format == money_format
    assert sheet.cell(row=7, column=2).number_format == money_format
    assert sheet.cell(row=4, column=3).number_format == "#,##0"


def test_a_figure_off_the_bases_grid_is_written_as_sent() -> None:
    """A yen base writes no decimals; a figure the planner sent with cents stays as it came,
    never rounded here."""
    widget = {**_WIDGET, "dataset": [{"counterparty": "A", "amount": 1234.56}], "total_rows": 1}
    assert _stored_texts(_xlsx("JPY", widget), "B") == {4: "1234.56"}
