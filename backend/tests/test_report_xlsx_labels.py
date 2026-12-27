"""The workbook speaks the reader's language, or falls back to the English it always printed.

THE DEFECT. Measured on a Dutch report, 2 September 2026: every tab name, the three column heads of
the contents sheet, every dataset column head and the empty-block sentence were English, and the
block-type column read ``Sankey`` under a heading called ``Type``. The owner's ruling the next day:
*"De XLS is Nederlands als het rapport Nederlands is. Het labels-veld en het schema mogen daarvoor."*

WHY THE WORDS TRAVEL. Every translation in this app lives in the client
(``frontend/src/lib/i18n/messages``). A second copy of twenty-two locales on the server would be a
second thing to keep in step, so the client sends the words it already has and the server prints
them. A missing key falls back rather than failing, which is what keeps an older client working —
and that fallback is asserted here too, because a feature whose absence is untested is a feature
that can only be verified by using it.
"""

from __future__ import annotations

import io
from typing import Any

from openpyxl import load_workbook

from app.services.report_workbook import build_builder_xlsx

WIDGETS: list[dict[str, Any]] = [
    {
        "widget_id": "w1",
        "widget_type": "sankey",
        "datasource_key": "money_flow",
        "dataset": [{"source": "Salary", "target": "Income", "amount": 3815.18}],
    },
    {
        "widget_id": "w2",
        "widget_type": "pie",
        "datasource_key": "top_categories_by_spend",
        "dataset": [],
        "empty_reason": "filtered_out",
    },
]
TITLES = {"w1": "Geldstroom van huishouden", "w2": "Uitgaven per categorie"}

DUTCH = {
    "overview": "Inhoud",
    "sheet": "Tabblad",
    "type": "Soort",
    "rows": "Rijen",
    "period": "1–29 augustus 2026",
    "empty_filtered_out": "Geen gegevens · uitgesloten door het rapportfilter",
    "column.source": "Bron",
    "column.target": "Bestemming",
    "column.amount": "Bedrag",
    "type.sankey": "Geldstroom",
    "type.pie": "Donut",
}


def _book(labels: dict[str, str] | None) -> Any:
    data = build_builder_xlsx(
        base_currency="EUR",
        resolved_widgets=WIDGETS,
        title_map=TITLES,
        report_title="Huishoudelijke cashflow",
        period_label="2026-08-01 – 2026-08-29",
        labels=labels,
    )
    return load_workbook(io.BytesIO(data))


def test_the_workbook_prints_the_words_it_was_given() -> None:
    book = _book(DUTCH)
    contents = book["Inhoud"]
    assert [contents.cell(row=4, column=c).value for c in (1, 2, 3)] == [
        "Tabblad",
        "Soort",
        "Rijen",
    ]
    # THE BLOCK TYPE, which is the one that read `Sankey` on a Dutch page.
    assert contents.cell(row=5, column=2).value == "Geldstroom"
    assert contents.cell(row=6, column=2).value == "Donut"

    flow = book["Geldstroom van huishouden"]
    assert [flow.cell(row=3, column=c).value for c in (1, 2, 3)] == [
        "Bron",
        "Bestemming",
        "Bedrag",
    ]

    empty = book["Uitgaven per categorie"]
    assert empty.cell(row=3, column=1).value == DUTCH["empty_filtered_out"]


def test_the_period_is_the_one_the_reader_reads() -> None:
    # The contents sheet printed two ISO dates on a report whose own head read `1-29 augustus 2026`.
    assert _book(DUTCH)["Inhoud"].cell(row=2, column=1).value == "1–29 augustus 2026"


def test_a_client_that_sends_nothing_gets_the_english_it_always_got() -> None:
    """THE INVERSION. Without this, a build that ignored `labels` entirely would pass nothing
    above and a build that REQUIRED them would break every older client silently."""
    book = _book(None)
    contents = book["Overview"]
    assert [contents.cell(row=4, column=c).value for c in (1, 2, 3)] == ["Sheet", "Type", "Rows"]
    assert contents.cell(row=2, column=1).value == "2026-08-01 – 2026-08-29"
    assert book["Geldstroom van huishouden"].cell(row=3, column=1).value == "Source"


def test_a_key_the_client_left_out_falls_back_on_its_own() -> None:
    # Half a map is the realistic case: a locale that has some of these words and not others.
    book = _book({"overview": "Inhoud", "column.source": "Bron"})
    contents = book["Inhoud"]
    assert contents.cell(row=4, column=1).value == "Sheet"
    flow = book["Geldstroom van huishouden"]
    assert flow.cell(row=3, column=1).value == "Bron"
    assert flow.cell(row=3, column=2).value == "Target"


def test_the_notes_stand_on_the_report_sheet_with_their_page_numbers() -> None:
    """Her §22, as built on 12 September 2026 (#1015), sends the notes along "mee in Excel op het
    tabblad Rapport met paginanummer"."""
    data = build_builder_xlsx(
        base_currency="EUR",
        resolved_widgets=WIDGETS,
        title_map=TITLES,
        report_title="Huishoudelijke cashflow",
        period_label="2026-08-01 – 2026-08-29",
        labels={**DUTCH, "overview": "Rapport", "notes": "Toelichtingen", "page": "Pagina",
                "note": "Toelichting"},
        notes=[
            {"page": 1, "heading": None, "text": "Juli was de maand van het dak."},
            {"page": 3, "heading": "Vakantie", "text": "Twee weken Italië, contant betaald."},
        ],
    )
    book = load_workbook(io.BytesIO(data))
    sheet = book["Rapport"]
    rows = [[c.value for c in row] for row in sheet.iter_rows(min_row=1, max_row=12, max_col=3)]
    head = next(i for i, r in enumerate(rows) if r[0] == "Toelichtingen")
    assert rows[head][1:] == ["Pagina", "Toelichting"]
    assert rows[head + 1] == [None, 1, "Juli was de maand van het dak."], "no heading: empty cell"
    assert rows[head + 2] == ["Vakantie", 3, "Twee weken Italië, contant betaald."]
    # Under the contents, not in it: the two blocks above are still the two blocks.
    contents = [r for r in rows[:head] if r[0] in TITLES.values()]
    assert len(contents) == 2


def test_the_source_and_update_lines_are_printed_when_sent_and_absent_when_not() -> None:
    """The dialog promises "titel, periode, bron en het moment van bijwerken" on this tab."""
    with_lines = _book({**DUTCH, "source": "Bron: sjabloon van Balance",
                        "updated": "Bijgewerkt op 29 augustus 2026, 14:12"})
    col = [c.value for c in with_lines.worksheets[0]["A"][:6]]
    assert col[:2] == ["Huishoudelijke cashflow", "1–29 augustus 2026"]
    assert col[2] == "Bron: sjabloon van Balance"
    assert col[3] == "Bijgewerkt op 29 augustus 2026, 14:12"
    assert col[5] == "Tabblad", "the contents head moved down under the two lines"
    without = _book(DUTCH)
    assert [c.value for c in without.worksheets[0]["A"][:4]][3] == "Tabblad", (
        "a client that sends no lines gets the layout it always had"
    )


def test_a_name_in_a_cell_is_printed_in_the_words_the_client_sent() -> None:
    """#1782. The planner writes its own names (a flow's `Income` hub, `Drawdown`) and the stored
    category names in English; the sheet prints them in the reader's language and the workbook
    printed the stored English. The client sends the spelling it prints: a category by its id
    (`category.<id>`), wherever it stands — a table's category, a flow's end, a statement's line —
    and a planner's name by its column and name (`cell.<column>.<name>`). A name it did not send
    stands as stored, and the reader's own category named like the hub is not given the hub's
    word. The id beside a name is not a column of the reader's sheet, as `category_id` is not."""
    widgets: list[dict[str, Any]] = [
        {
            "widget_id": "w1",
            "widget_type": "sankey",
            "datasource_key": "money_flow",
            "dataset": [
                {"source": "Salary", "target": "Income", "amount": 300.0,
                 "source_category_id": "cat_salary"},
                {"source": "Income", "target": "Groceries", "amount": 420.0,
                 "target_category_id": "cat_groceries"},
                {"source": "Drawdown ", "target": "Income", "amount": 120.0},
                {"source": "Income", "target": "Vioolles", "amount": 0.5,
                 "target_category_id": "c_9f2a"},
                {"source": "Income", "target": "Income", "amount": 50.0,
                 "source_category_id": "c_named_income"},
            ],
        },
        {
            "widget_id": "w2",
            "widget_type": "table",
            "datasource_key": "top_categories_by_spend",
            "dataset": [{"category": "Groceries", "category_id": "cat_groceries", "expense": 420.0}],
        },
        {
            "widget_id": "w3",
            "widget_type": "statement",
            "datasource_key": "profit_loss",
            "dataset": [
                {"group": "expense", "kind": "line", "label": "Groceries", "amount": 420.0,
                 "label_category_id": "cat_groceries"},
                {"group": "expense", "kind": "total", "label": "Total expenses", "amount": 420.0},
            ],
        },
    ]
    words = {
        **DUTCH,
        "category.cat_salary": "Salaris",
        "category.cat_groceries": "Boodschappen",
        "cell.source.Income": "Inkomsten",
        "cell.target.Income": "Inkomsten",
        "cell.source.Drawdown": "Onttrekking",
        "cell.label.Total expenses": "Totaal uitgaven",
        "column.label": "Regel",
    }

    def cells(book: Any, title: str) -> list[list[Any]]:
        sheet = book[title]
        return [[c.value for c in row] for row in sheet.iter_rows(min_row=3, max_row=sheet.max_row)]

    def book_of(labels: dict[str, str] | None) -> Any:
        data = build_builder_xlsx(
            base_currency="EUR",
            resolved_widgets=widgets,
            title_map={"w1": "Geldstroom", "w2": "Per categorie", "w3": "Winst en verlies"},
            report_title="Huishouden",
            period_label="2026-08-01 – 2026-08-29",
            labels=labels,
        )
        return load_workbook(io.BytesIO(data))

    dutch = book_of(words)
    assert cells(dutch, "Geldstroom") == [
        ["Bron", "Bestemming", "Bedrag"],
        ["Salaris", "Inkomsten", 300.0],
        ["Inkomsten", "Boodschappen", 420.0],
        ["Onttrekking", "Inkomsten", 120.0],
        ["Inkomsten", "Vioolles", 0.5],
        ["Income", "Inkomsten", 50.0],
    ], "the reader's words, the reader's own categories as stored, and no id column"
    assert cells(dutch, "Per categorie")[1][0] == "Boodschappen"
    statement = cells(dutch, "Winst en verlies")
    line = statement[0].index("Regel")
    assert [row[line] for row in statement[1:]] == ["Boodschappen", "Totaal uitgaven"]

    english = book_of(None)
    assert [row[:2] for row in cells(english, "Geldstroom")[1:]] == [
        ["Salary", "Income"],
        ["Income", "Groceries"],
        ["Drawdown ", "Income"],
        ["Income", "Vioolles"],
        ["Income", "Income"],
    ], "a client that sends no names gets the stored names it always got"


def test_a_statement_sheet_writes_the_columns_the_block_asked_for() -> None:
    """#1782, the appendix's rule on the workbook. A statement's rows carry the columns its block
    draws by — `group`, `kind`, `signed`, and `delta` beside the percentage — and the sheet wrote
    every key of every row: `Group · Kind · Label · Amount · Previous · Delta · Delta Pct · Signed`,
    with `expense · line · … · False` in the cells. It writes what the block asked for, the
    statement's `line` read off the rows' `label`; a block that carries no question keeps every
    column, as before."""
    rows = [
        {"group": "expense", "kind": "line", "label": "Groceries", "label_category_id": "cat_groceries",
         "amount": 420.0, "previous": 400.0, "delta": 20.0, "delta_pct": 5.0, "signed": False},
        {"group": "expense", "kind": "total", "label": "Total expenses",
         "amount": 420.0, "previous": 400.0, "delta": 20.0, "delta_pct": 5.0, "signed": False},
    ]
    statement: dict[str, Any] = {
        "widget_id": "s1",
        "widget_type": "statement",
        "datasource_key": "profit_loss",
        "question": {"dimensions": ["line"], "metrics": ["amount", "previous", "delta_pct"]},
        "dataset": rows,
    }
    words = {
        "column.label": "Regel", "column.amount": "Bedrag", "column.previous": "Vorige",
        "column.delta_pct": "Verschil%", "category.cat_groceries": "Boodschappen",
        "cell.label.Total expenses": "Totaal uitgaven",
    }

    def sheet(widget: dict[str, Any]) -> list[list[Any]]:
        data = build_builder_xlsx(
            base_currency="EUR",
            resolved_widgets=[widget], title_map={"s1": "Winst en verlies"},
            report_title="Huishouden", period_label="2026-08-01 – 2026-08-31", labels=words,
        )
        ws = load_workbook(io.BytesIO(data))["Winst en verlies"]
        return [[c.value for c in row] for row in ws.iter_rows(min_row=3, max_row=ws.max_row)]

    assert sheet(statement) == [
        ["Regel", "Bedrag", "Vorige", "Verschil%"],
        ["Boodschappen", 420.0, 400.0, 5.0],
        ["Totaal uitgaven", 420.0, 400.0, 5.0],
    ]
    unasked = {key: value for key, value in statement.items() if key != "question"}
    assert sheet(unasked)[0][:3] == ["Group", "Kind", "Regel"], "no question: every column, as before"
