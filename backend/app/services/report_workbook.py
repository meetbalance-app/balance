"""The report builder's Excel workbook — one sheet per block, the Report tab in front.

What is left of `services/reports.py` after #734. `Rows` is `total_rows`, what the datasource held;
money is the DEFAULT and the exceptions are the printed page's two lists (`_INTEGER_METRICS`, `_pct`
for a ratio); money has two decimals, a ratio a percentage format (the designer's section 12).

EXACT SINCE #1849 (plan #1811, step 6): a money cell is a `Decimal` on the base currency's grid,
the rest line is subtracted in decimals, and the money format carries the base's sign and decimals.

Pure: the function returns bytes and reads nothing but its arguments.
"""

from __future__ import annotations

import io
from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

from app.core.currency_sign import sign_of
from app.core.money import Money, decimal_from_json, minor_exponent
from app.services.report_planner import _INTEGER_METRICS
from app.services.spreadsheet_text import as_text

_THIN = Side(style="thin", color="E2E8F0")
_BORD = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)
_AL_C = Alignment(horizontal="center", vertical="center")
_AL_R = Alignment(horizontal="right", vertical="center")
_AL_L = Alignment(horizontal="left", vertical="center")

# Money: the base's sign (`sign_of`, and the yen's) and decimals (section 12). A count: whole. A
# ratio: the planner's points (50 is 50 %), so a literal sign; `0.0%` multiplied again (#2009).
_SIGNS = {"JPY": "\u00a5"}
_COUNT = "#,##0"
_PCT = '0.0"%"'


def _xc(ws: Any, row: int, col: int, value: Any,
        font: Any = None, fill: Any = None,
        align: Any = None, fmt: str | None = None,
        border: Any = None) -> Any:
    cell = ws.cell(row=row, column=col, value=value)
    # Text, flagged as typed after an apostrophe; openpyxl made "=…" a formula (#1961).
    if isinstance(value, str) and as_text(value) != value:
        cell.data_type, cell.quotePrefix = "s", True
    if font:
        cell.font = font
    if fill:
        cell.fill = fill
    if align:
        cell.alignment = align
    if fmt:
        cell.number_format = fmt
    if border:
        cell.border = border
    return cell



# Linnen-toned styling, matching the builder's PDF identity.

_FI_LN_INK = PatternFill("solid", fgColor="33302A")
_FI_LN_ALT = PatternFill("solid", fgColor="F4F1EA")
_FN_LN_TITLE = Font(name="Calibri", bold=True, size=15, color="33302A")
_FN_LN_SUB = Font(name="Calibri", bold=False, size=10, color="8A8275")
_FN_LN_HDR = Font(name="Calibri", bold=True, size=10, color="F4F1EA")
_FN_LN_BODY = Font(name="Calibri", size=10, color="33302A")

def _builder_humanize(key: str) -> str:
    """Turn a dataset column key (e.g. monthly_equivalent) into a header label."""
    return key.replace("_", " ").strip().title()


def _money_format(base_currency: str) -> str:
    """The base's sign, or its code where it has no sign of its own here, and its decimals."""
    exponent = minor_exponent(base_currency)
    written = sign_of(base_currency)
    sign = _SIGNS.get(base_currency, f'"{written}"' if written.endswith(" ") else written)
    return f"{sign}#,##0" + ("." + "0" * exponent if exponent else "")


def _money_cell(value: Any, base_currency: str) -> Any:
    """A number as the `Decimal` it was sent as, on the base's grid where it lies on it."""
    if not isinstance(value, int | float | Decimal) or isinstance(value, bool):
        return value
    exact = decimal_from_json(value)
    try:
        return Money(exact, base_currency).amount
    except ValueError:
        return exact


def _number_format(column: str, money: str) -> str:
    """Money (`money`) unless the column is a count or a ratio — the printed page's rule, read off
    the same two lists (`_INTEGER_METRICS`; `_pct`, `percent`, `ratio`, `_share` for a ratio)."""
    lowered = column.lower()
    if lowered in _INTEGER_METRICS or lowered.endswith("_count"):
        return _COUNT
    if (
        lowered.endswith("_pct")
        or "percent" in lowered
        or "ratio" in lowered
        or lowered.endswith("_share")
    ):
        return _PCT
    return money


def _is_ratio_column(column: str) -> bool:
    return _number_format(column, "") == _PCT


def _asked_columns(
    widget: Mapping[str, Any], dataset: Sequence[Any], columns: Sequence[str]
) -> list[str]:
    """The columns the block asked for (#1782) — the data appendix's rule (`summarizeColumns`).

    Its dimensions, a statement's `line` read off the rows' `label`, then the metrics it got back;
    none of the columns a row carries for its drawing (a statement's `group`, `kind`, `signed`).
    A block none of whose dimensions its rows carry — or one with no question on it — keeps every
    column it had.
    """
    raw_question = widget.get("question")
    question: Mapping[str, Any] = raw_question if isinstance(raw_question, Mapping) else {}
    rows = [row for row in dataset if isinstance(row, Mapping)]
    dimensions = [
        key
        for key in ("label" if name == "line" else str(name) for name in question.get("dimensions") or [])
        if key in columns and any(row.get(key) is not None for row in rows)
    ]
    if not dimensions:
        return list(columns)

    def measured(key: str) -> bool:
        return any(
            isinstance(row.get(key), (int, float)) and not isinstance(row.get(key), bool) for row in rows
        )

    asked_metrics = [str(name) for name in question.get("metrics") or []]
    metrics = [key for key in (asked_metrics or columns) if key not in dimensions and measured(key)]
    return list(dict.fromkeys([*dimensions, *metrics]))


def _rest_row(
    widget: Mapping[str, Any], dataset: Sequence[Any], columns: Sequence[str]
) -> tuple[int, dict[str, Decimal]] | None:
    """How many rows the slice left out, and per metric what they were worth — or None.

    None when nothing was cut, or when the planner stamped no total for any metric column: the
    honest answer is then no line at all rather than a remainder of zero.
    """
    total_rows = widget.get("total_rows")
    if not isinstance(total_rows, int) or total_rows <= len(dataset):
        return None
    raw_question = widget.get("question")
    question: Mapping[str, Any] = raw_question if isinstance(raw_question, Mapping) else {}
    raw_totals = question.get("totals")
    totals: Mapping[str, Any] = raw_totals if isinstance(raw_totals, Mapping) else {}
    remainders: dict[str, Decimal] = {}
    for column in columns:
        whole = totals.get(column)
        if not isinstance(whole, (int, float)) or isinstance(whole, bool) or _is_ratio_column(column):
            continue
        shown = Decimal(0)
        for row in dataset:
            if not isinstance(row, Mapping) or row.get("kind") == "total":
                continue
            value = row.get(column)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                shown += decimal_from_json(value)
        remainders[column] = decimal_from_json(whole) - shown
    if not remainders:
        return None
    return total_rows - len(dataset), remainders


def _builder_sheet_title(raw: str, used: set[str]) -> str:
    """Excel sheet titles: <= 31 chars, no []:*?/\\ , and unique within a book."""
    cleaned = raw or "Sheet"
    for forbidden in "[]:*?/\\":
        cleaned = cleaned.replace(forbidden, " ")
    cleaned = " ".join(cleaned.split()) or "Sheet"
    candidate = cleaned[:31]
    counter = 2
    while candidate.lower() in used:
        suffix = f" ({counter})"
        candidate = f"{cleaned[: 31 - len(suffix)]}{suffix}"
        counter += 1
    used.add(candidate.lower())
    return candidate


#: What an empty sheet says, per reason the planner gave — the FALLBACK, for a client that sends no
#: labels. The reader's own words arrive on the request (see `labels`), because every translation in
#: this app lives in the client and a second copy here would be a second thing to keep in step.
_BUILDER_EMPTY = {
    "no_rows": "No data for this period.",
    "source_unavailable": "No data — this account is not connected.",
    "filtered_out": "No data — excluded by the report filter.",
    "source_deleted": "No data — this account no longer exists.",
}


def build_builder_xlsx(
    *,
    resolved_widgets: list[dict[str, Any]],
    title_map: dict[str, str],
    report_title: str,
    period_label: str,
    filter_label: str | None = None,
    labels: Mapping[str, str] | None = None,
    notes: Sequence[Mapping[str, Any]] | None = None,
    base_currency: str,
    fx_estimate_currencies: Sequence[str] = (),
    fx_stale_currencies: Sequence[str] = (),
) -> bytes:
    """Build a clean multi-sheet workbook from resolved report-builder widgets.

    A ``Report`` sheet lists the report title, period, source and update moment, a table of
    contents, and the annotation blocks with the page each stands on (the designer's section
    22: a note reaches the workbook on the Report tab, with its page number); each widget then gets its own
    sheet with its dataset laid out as a table (dimension columns first, then metric columns, in
    first-appearance order). Money columns are formatted in `base_currency`. Pure function:
    returns the file bytes.
    """
    money = _money_format(base_currency)
    # THE READER'S OWN WORDS, OR THE ENGLISH THIS WORKBOOK HAS ALWAYS PRINTED. The words live in the
    # client, which sends them; a missing key falls back rather than failing an older client.
    words = dict(labels or {})

    def word(key: str, fallback: str) -> str:
        value = words.get(key, "").strip()
        return value or fallback

    def shown(row: Any, column: str) -> Any:
        # A NAME IN THE READER'S LANGUAGE (#1782). The planner's own names (a flow's `Income`,
        # `Drawdown`, a statement's `Total income`) and the stored category names are English; the
        # client sends the spelling its sheet prints (`workbookNameWords`): a category by the id
        # its row carries beside the name (`category_id`, `<column>_category_id`), so the reader's
        # own category called "Income" never takes the hub's word, and a planner's name by its
        # column and name. Anything it did not send stands as stored.
        value = row.get(column) if isinstance(row, dict) else None
        if not isinstance(value, str):
            return value
        category_id = row.get("category_id" if column == "category" else f"{column}_category_id")
        if isinstance(category_id, str) and category_id:
            return word(f"category.{category_id}", value)
        return word(f"cell.{column}.{value.strip()}", value)

    wb = Workbook()
    overview = wb.active
    overview.title = word("overview", "Overview")[:31]
    overview.sheet_view.showGridLines = False
    overview.column_dimensions["A"].width = 38
    overview.column_dimensions["B"].width = 20
    overview.column_dimensions["C"].width = 10

    _xc(overview, 1, 1, report_title or "Balance report", font=_FN_LN_TITLE, align=_AL_L)
    # THE PERIOD AS THE READER READS IT, as the report's own head prints it, never two ISO dates:
    # decided HERE and not at the endpoint, so one place knows what this cell says.
    _xc(overview, 2, 1, word("period", period_label), font=_FN_LN_SUB, align=_AL_L)

    # THE REPORT FILTER TRAVELS ONTO THE TAB (designer's section 23: "Het reist mee in de PDF, de
    # deellink, het Excel-tabblad Rapport en een terugkerende zending"). A workbook of numbers that
    # counted less than the whole household, with nothing in it saying so, is the same defect as a
    # printed page without the line — and a spreadsheet outlives the screen it came from.
    # ONLY WHEN THERE IS ONE, so an unfiltered workbook keeps the layout it has always had.
    # THE LINES THE READER WAS PROMISED: the Excel dialog says this tab carries "titel, periode,
    # bron en het moment van bijwerken", and the client sends the sentences its sheet prints.
    head_row = 4
    for key in ("source", "updated"):
        line = words.get(key, "").strip()
        if line:
            _xc(overview, head_row - 1, 1, line, font=_FN_LN_SUB, align=_AL_L)
            head_row += 1
    if filter_label:
        _xc(overview, head_row - 1, 1, filter_label, font=_FN_LN_SUB, align=_AL_L)
        head_row += 1
    # AND THE RATES THE FIGURES STAND ON, as the PDF's footer names them (#2008).
    for key, fallback, codes in (
        ("fx_estimate", "No exchange rate available", fx_estimate_currencies),
        ("fx_stale", "Exchange rate out of date", fx_stale_currencies),
    ):
        if codes:
            _xc(overview, head_row - 1, 1, f"{word(key, fallback)}: {', '.join(codes)}",
                font=_FN_LN_SUB, align=_AL_L)
            head_row += 1
    headings = (word("sheet", "Sheet"), word("type", "Type"), word("rows", "Rows"))
    for col_idx, heading in enumerate(headings, start=1):
        _xc(overview, head_row, col_idx, heading, font=_FN_LN_HDR, fill=_FI_LN_INK,
            align=_AL_L if col_idx == 1 else _AL_C, border=_BORD)

    used: set[str] = {overview.title.lower()}
    ov_row = head_row + 1
    for widget in resolved_widgets:
        widget_id = str(widget.get("widget_id", ""))
        widget_type = str(widget.get("widget_type", ""))
        dataset = widget.get("dataset") or []
        raw_title = (
            title_map.get(widget_id)
            or _builder_humanize(str(widget.get("datasource_key", "")) or widget_type or "Widget")
        )
        sheet_title = _builder_sheet_title(raw_title, used)
        ws = wb.create_sheet(sheet_title)
        ws.sheet_view.showGridLines = False

        _xc(overview, ov_row, 1, sheet_title, font=_FN_LN_BODY, align=_AL_L, border=_BORD)
        _xc(overview, ov_row, 2, word(f"type.{widget_type}", _builder_humanize(widget_type)),
            font=_FN_LN_BODY, align=_AL_L, border=_BORD)
        # WHAT THE DATASOURCE HELD, not what the slice shows (#734: `2` where the planner had 540).
        total_rows = widget.get("total_rows")
        _xc(overview, ov_row, 3, int(total_rows) if isinstance(total_rows, int) else len(dataset),
            font=_FN_LN_BODY, align=_AL_C, border=_BORD)
        ov_row += 1

        _xc(ws, 1, 1, raw_title, font=_FN_LN_TITLE, align=_AL_L)
        if not dataset:
            # THE SAME THREE REASONS AS THE PAGE (sections 5 and 23), because a reader who exports
            # an empty block is asking the same question they would ask on paper. Saying "no data
            # for this period" about a block the filter emptied sends them to change the window.
            reason = str(widget.get("empty_reason") or "no_rows")
            _xc(ws, 3, 1, word(f"empty_{reason}", _BUILDER_EMPTY[reason]),
                font=_FN_LN_SUB, align=_AL_L)
            ws.column_dimensions["A"].width = 36
            continue

        columns: list[str] = []
        seen: set[str] = set()
        for row in dataset:
            if isinstance(row, dict):
                for key in row:
                    # The category's id rides beside its name so the sheet can translate the
                    # name (`_with_category_id`; a flow's category end as `<end>_category_id`,
                    # #1782); a reader's spreadsheet has no use for it.
                    named = "category" if key == "category_id" else key.removesuffix("_category_id")
                    if named != key and named in row:
                        continue
                    # A row's marks for the page (flags, legs not known yet) fit no cell (#2008).
                    if isinstance(row[key], list | dict):
                        continue
                    if key not in seen:
                        seen.add(key)
                        columns.append(key)

        columns = _asked_columns(widget, dataset, columns)
        header_row = 3
        heads = {column: word(f"column.{column}", _builder_humanize(column)) for column in columns}
        for col_idx, column in enumerate(columns, start=1):
            _xc(ws, header_row, col_idx, heads[column], font=_FN_LN_HDR,
                fill=_FI_LN_INK, align=_AL_L if col_idx == 1 else _AL_C, border=_BORD)

        for offset, row in enumerate(dataset):
            excel_row = header_row + 1 + offset
            zebra = _FI_LN_ALT if offset % 2 else None
            for col_idx, column in enumerate(columns, start=1):
                value = shown(row, column)
                numeric = isinstance(value, (int, float)) and not isinstance(value, bool)
                fmt = _number_format(column, money) if numeric else None
                if fmt == money:
                    value = _money_cell(value, base_currency)
                _xc(ws, excel_row, col_idx, value, font=_FN_LN_BODY, fill=zebra,
                    align=_AL_L if col_idx == 1 else _AL_R, fmt=fmt, border=_BORD)

        # THE REST, NAMED (#1269 rule 46; her §5: "19 overige tegenpartijen — € 30.017,82"), by the
        # paper's rule: only when the datasource held more rows than the slice, only for a metric
        # the planner totalled over the WHOLE, never for a ratio (a difference of percentages is
        # not a percentage of anything), and the drawn side leaves a statement's own total rows
        # out, as `_metric_totals` does. The word in column A is the reader's ("the other N"),
        # sent per widget as `rest.<widget_id>`; the count alone is the fallback.
        rest_row = _rest_row(widget, dataset, columns)
        if rest_row is not None:
            excel_row = header_row + 1 + len(dataset)
            omitted, remainders = rest_row
            for col_idx, column in enumerate(columns, start=1):
                rest_cell: Any = (
                    word(f"rest.{widget_id}", f"the other {omitted}") if col_idx == 1 else remainders.get(column)
                )
                rest_fmt = _number_format(column, money) if col_idx > 1 and rest_cell is not None else None
                if rest_fmt == money:
                    rest_cell = _money_cell(rest_cell, base_currency)
                _xc(ws, excel_row, col_idx, rest_cell, font=_FN_LN_SUB, fill=_FI_LN_ALT,
                    align=_AL_L if col_idx == 1 else _AL_R, fmt=rest_fmt, border=_BORD)

        ws.freeze_panes = f"A{header_row + 1}"
        for col_idx, column in enumerate(columns, start=1):
            letter = ws.cell(row=header_row, column=col_idx).column_letter
            value_width = max(
                (len(str(shown(row, column) or "")) for row in dataset if isinstance(row, dict)),
                default=0,
            )
            ws.column_dimensions[letter].width = max(
                12, min(42, max(len(heads[column]) + 2, value_width + 2))
            )

    # HER §22: the notes, under the contents, each with the page it stands on. A note is the one
    # block that reads nothing, so it has no sheet of its own; on paper it stands where the reader
    # put it, and here the page number is what keeps that place.
    if notes:
        note_head = ov_row + 1
        _xc(overview, note_head, 1, word("notes", "Notes"), font=_FN_LN_HDR, fill=_FI_LN_INK,
            align=_AL_L, border=_BORD)
        _xc(overview, note_head, 2, word("page", "Page"), font=_FN_LN_HDR, fill=_FI_LN_INK,
            align=_AL_C, border=_BORD)
        _xc(overview, note_head, 3, word("note", "Note"), font=_FN_LN_HDR, fill=_FI_LN_INK,
            align=_AL_L, border=_BORD)
        for offset, note in enumerate(notes, start=1):
            row = note_head + offset
            heading = str(note.get("heading") or "").strip()
            _xc(overview, row, 1, heading, font=_FN_LN_BODY, align=_AL_L, border=_BORD)
            _xc(overview, row, 2, int(note.get("page") or 1), font=_FN_LN_BODY, align=_AL_C,
                border=_BORD)
            _xc(overview, row, 3, str(note.get("text") or ""), font=_FN_LN_BODY, align=_AL_L,
                border=_BORD)
        overview.column_dimensions["C"].width = 72

    overview.freeze_panes = f"A{head_row + 1}"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
