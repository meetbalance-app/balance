"""Validation and render skeleton helpers for A10 report templates."""
from __future__ import annotations

from typing import Any

_ALLOWED_WIDGET_TYPES = {
    # THE THIRTEENTH BLOCK, and the only one with no datasource at all (BOUWERSCHERM.md section 22).
    # It carries a sentence the reader typed. Everything below reads figures; this one does not, and
    # the validator branches on that rather than letting it borrow a datasource it never queries —
    # a note with a fake source would put a scope stamp on a sentence nobody computed.
    "note",
    "sankey",
    "bar",
    "stacked_bar",
    "line",
    "scatter",
    "radar",
    "pie",
    "area",
    "kpi",
    "custom_kpi",
    "table",
    "statement",
    # HER §30 (12 September 2026): a quarter-width block with ONE series and no axis. The
    # validator holds it to one metric because the design does — "twee lijnen vragen om een
    # legenda, een legenda vraagt om een as, en dan is het een Lijn-blok op half".
    "sparkline",
    # THE YEARS TABLE (#1668; her answer to #1662, section 8: "dit is bouwwerk"): the Insights
    # table "Where your money goes" as a block. It reads `insights_years` only, which the Insights
    # page's own service answers, so the block and the page are one source.
    "years_table",
}
_ALLOWED_DATASOURCES = {
    "cashflow_by_category",
    "cashflow_by_account",
    "top_merchants",
    "top_categories_by_spend",
    "net_worth_history",
    "top_merchants_by_volume",
    "budget_vs_actual_envelope",
    "income_vs_expense_trend",
    "transaction_volume_trend",
    "investment_value_history",
    "money_flow",
    "profit_loss",
    "cashflow_statement",
    "balance_statement",
    "formula",
    # Her templates 8 and 12. Both read the recurring detector, which is why they arrived
    # last: an unscoped detector on a filtered report is the one block on the page counting
    # something else.
    "fixed_costs",
    "subscriptions",
    # A figure this application had no answer for until 10 September 2026. It arrives here rather than on a card because the designer ruled it a TREND: a trend
    # standing among balances is read as a balance, and then the reader watches it daily and takes
    # fright at movement that means nothing.
    "age_of_money",
    # The Insights table's own source (#1668), read by the years table and nothing else.
    "insights_years",
}

#: The years table's three lenses (#1663): per year, per month of one year, as a share of income.
_YEARS_TABLE_LENSES = ("year", "income", "month")


NOTE_MAX_LENGTH = 500


def _validate_note(widget: dict[str, Any], *, idx: int, widget_id: str) -> dict[str, Any]:
    """A note block: one paragraph, no source, no dimensions, no metrics.

    REFUSES A DATASOURCE OUTRIGHT rather than ignoring one. A note that carried a source would be
    answered by the planner, stamped with a scope, and printed beside figures as though it had been
    computed — which is the one thing this block must never look like.
    """
    if widget.get("datasource") is not None:
        raise ReportTemplateValidationError(
            f"config_json.widgets[{idx}] is a note and must not carry a datasource"
        )

    style_raw = widget.get("style")
    style = style_raw if isinstance(style_raw, dict) else {}
    text = style.get("text", "")
    if not isinstance(text, str):
        raise ReportTemplateValidationError(f"config_json.widgets[{idx}].style.text must be a string")
    if len(text) > NOTE_MAX_LENGTH:
        raise ReportTemplateValidationError(
            f"config_json.widgets[{idx}].style.text is longer than {NOTE_MAX_LENGTH} characters"
        )
    # One paragraph: her section 22 is explicit that a second one does not exist.
    if "\n" in text:
        raise ReportTemplateValidationError(
            f"config_json.widgets[{idx}].style.text must be a single paragraph"
        )

    return {"id": widget_id, "type": "note", "style": {**style, "text": text}}


class ReportTemplateValidationError(ValueError):
    """Raised when a report template config_json payload is invalid."""


def _require_dict(value: Any, *, path: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ReportTemplateValidationError(f"{path} must be an object")
    return value


def _require_string(value: Any, *, path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ReportTemplateValidationError(f"{path} must be a non-empty string")
    return value


def _require_string_list(value: Any, *, path: str) -> list[str]:
    if not isinstance(value, list) or any(not isinstance(item, str) or not item.strip() for item in value):
        raise ReportTemplateValidationError(f"{path} must be a list of non-empty strings")
    return [item.strip() for item in value]


# The designer's lookback chips for the sparkline (section 30): how many periods it reads back
# from the report's end.
SPARKLINE_LOOKBACKS = (6, 12, 24)

# The designer's grain chips for the sparkline (section 30): month or week, never a category,
# because a line has an order and categories have none.
SPARKLINE_GRAINS = ("month", "week")


def _validate_sparkline(
    *, dimensions: list[str], metrics: list[str], filters: dict[str, Any], idx: int
) -> None:
    """One series along one time grain, read back a fixed number of periods (her section 30).

    The shape is held HERE rather than tolerated by the planner, because every field of it is a
    design ruling and not a default: one metric (two lines would ask for a legend, a legend for an
    axis, and then it is a line block), month or week and never a category, and a lookback from
    her three chips. A config that says something else is not a sparkline drawn differently; it is
    another block wearing the name.
    """
    path = f"config_json.widgets[{idx}]"
    if len(metrics) != 1:
        raise ReportTemplateValidationError(f"{path} is a sparkline and carries exactly one metric")
    if len(dimensions) != 1 or dimensions[0] not in SPARKLINE_GRAINS:
        raise ReportTemplateValidationError(
            f"{path} is a sparkline and is grouped by one of: {list(SPARKLINE_GRAINS)}"
        )
    lookback = filters.get("lookback", 12)
    if not isinstance(lookback, int) or isinstance(lookback, bool) or lookback not in SPARKLINE_LOOKBACKS:
        raise ReportTemplateValidationError(
            f"{path}.datasource.filters.lookback must be one of: {list(SPARKLINE_LOOKBACKS)}"
        )
    category_id = filters.get("category_id")
    if category_id is not None and (not isinstance(category_id, str) or not category_id.strip()):
        raise ReportTemplateValidationError(
            f"{path}.datasource.filters.category_id must be a non-empty string"
        )


def validate_template_config(config_json: Any) -> dict[str, Any]:
    """Validate report template config_json shape used by the render planner."""
    root = _require_dict(config_json, path="config_json")

    layout = root.get("layout")
    widgets = root.get("widgets")
    if not isinstance(layout, list):
        raise ReportTemplateValidationError("config_json.layout must be a list")
    if not isinstance(widgets, list) or not widgets:
        raise ReportTemplateValidationError("config_json.widgets must be a non-empty list")

    widget_ids: set[str] = set()
    normalized_widgets: list[dict[str, Any]] = []
    pages_raw = root.get("pages")
    for idx, widget_raw in enumerate(widgets):
        widget = _require_dict(widget_raw, path=f"config_json.widgets[{idx}]")
        widget_id = _require_string(widget.get("id"), path=f"config_json.widgets[{idx}].id")
        if widget_id in widget_ids:
            raise ReportTemplateValidationError(f"duplicate widget id '{widget_id}'")
        widget_ids.add(widget_id)

        widget_type = _require_string(widget.get("type"), path=f"config_json.widgets[{idx}].type")
        if widget_type not in _ALLOWED_WIDGET_TYPES:
            raise ReportTemplateValidationError(
                f"config_json.widgets[{idx}].type must be one of: {sorted(_ALLOWED_WIDGET_TYPES)}"
            )

        if widget_type == "note":
            normalized_widgets.append(_validate_note(widget, idx=idx, widget_id=widget_id))
            continue

        datasource = _require_dict(
            widget.get("datasource"),
            path=f"config_json.widgets[{idx}].datasource",
        )
        datasource_key = _require_string(
            datasource.get("key"),
            path=f"config_json.widgets[{idx}].datasource.key",
        )
        if datasource_key not in _ALLOWED_DATASOURCES:
            raise ReportTemplateValidationError(
                f"datasource.key '{datasource_key}' is not supported"
            )

        dimensions = _require_string_list(
            datasource.get("dimensions", []),
            path=f"config_json.widgets[{idx}].datasource.dimensions",
        )
        metrics = _require_string_list(
            datasource.get("metrics", []),
            path=f"config_json.widgets[{idx}].datasource.metrics",
        )

        filters = datasource.get("filters", {})
        if not isinstance(filters, dict):
            raise ReportTemplateValidationError(
                f"config_json.widgets[{idx}].datasource.filters must be an object"
            )

        if widget_type == "sparkline":
            _validate_sparkline(dimensions=dimensions, metrics=metrics, filters=filters, idx=idx)
        if (widget_type == "years_table") != (datasource_key == "insights_years"):
            raise ReportTemplateValidationError(
                f"config_json.widgets[{idx}]: the years table reads insights_years, and "
                "insights_years is read by the years table only"
            )
        if widget_type == "years_table" and filters.get("lens", "year") not in _YEARS_TABLE_LENSES:
            raise ReportTemplateValidationError(
                f"config_json.widgets[{idx}].datasource.filters.lens must be one of: "
                f"{list(_YEARS_TABLE_LENSES)}"
            )

        widget_entry: dict[str, Any] = {
            "id": widget_id,
            "type": widget_type,
            "datasource": {
                "key": datasource_key,
                "dimensions": dimensions,
                "metrics": metrics,
                "filters": filters,
            },
        }
        # Preserve display metadata (widget title, KPI format/aggregation/colour, …).
        # The planner ignores it, but it must survive persistence so a saved template
        # keeps its titles and styling when reopened or rendered headless.
        style = widget.get("style")
        if isinstance(style, dict):
            widget_entry["style"] = style
        normalized_widgets.append(widget_entry)

    normalized_layout: list[dict[str, int | str]] = []
    for idx, item_raw in enumerate(layout):
        item = _require_dict(item_raw, path=f"config_json.layout[{idx}]")
        widget_id = _require_string(item.get("widgetId"), path=f"config_json.layout[{idx}].widgetId")
        if widget_id not in widget_ids:
            raise ReportTemplateValidationError(
                f"config_json.layout[{idx}].widgetId references unknown widget '{widget_id}'"
            )

        coords: dict[str, int | str] = {"widgetId": widget_id}
        for key in ("x", "y", "w", "h"):
            raw = item.get(key)
            if not isinstance(raw, int):
                raise ReportTemplateValidationError(f"config_json.layout[{idx}].{key} must be an integer")
            if key in {"w", "h"} and raw <= 0:
                raise ReportTemplateValidationError(f"config_json.layout[{idx}].{key} must be > 0")
            if key in {"x", "y"} and raw < 0:
                raise ReportTemplateValidationError(f"config_json.layout[{idx}].{key} must be >= 0")
            coords[key] = raw
        normalized_layout.append(coords)

    normalized_pages: list[list[str]] | None = None
    if pages_raw is not None:
        # WHICH BLOCKS ARE ON WHICH SHEET (her section 22 for the note, section 21 for the pages).
        # Absent means the flow decides. Present means a reader has managed the pages, and then the
        # assignment is the truth — including a page with nothing on it, which a flow cannot express.
        if not isinstance(pages_raw, list):
            raise ReportTemplateValidationError("config_json.pages must be a list of pages")
        normalized_pages = []
        seen_on_a_page: set[str] = set()
        for page_index, page in enumerate(pages_raw):
            if not isinstance(page, list):
                raise ReportTemplateValidationError(
                    f"config_json.pages[{page_index}] must be a list of widget ids"
                )
            ids: list[str] = []
            for slot_index, widget_id in enumerate(page):
                value = _require_string(
                    widget_id, path=f"config_json.pages[{page_index}][{slot_index}]"
                )
                if value not in widget_ids:
                    raise ReportTemplateValidationError(
                        f"config_json.pages[{page_index}] references unknown widget '{value}'"
                    )
                if value in seen_on_a_page:
                    # A BLOCK IS ON ONE SHEET. Two would make the page count and every figure's
                    # position a matter of which loop read it first.
                    raise ReportTemplateValidationError(
                        f"widget '{value}' appears on more than one page"
                    )
                seen_on_a_page.add(value)
                ids.append(value)
            normalized_pages.append(ids)

    # THE REPORT FILTER (§23) SURVIVES NORMALISATION. This function returns a fresh dict, so a root
    # key it does not name is silently dropped — which is what happened to `filters` the first time
    # a filtered report was saved and reopened: the chips came back empty and every figure quietly
    # went back to the whole household, with nothing on the page saying so.
    #
    # NORMALISED, NOT COPIED. Ids only, de-duplicated, order kept, anything else discarded — the
    # same tolerance `ReportFilter.from_config` applies on the read side, so a config that survives
    # this function is one the planner can read back without guessing.
    normalized_filter = _normalize_report_filter(root.get("filters"))

    # HER §9 SWITCH SURVIVES TOO, and only its OFF position is written: on is the absence of the
    # key (see the planner), so a report that never touched the switch is stored exactly as before.
    return {
        "layout": normalized_layout,
        "widgets": normalized_widgets,
        **({"pages": normalized_pages} if normalized_pages is not None else {}),
        **({"filters": normalized_filter} if normalized_filter else {}),
        **({"compare": False} if root.get("compare") is False else {}),
        **({"paper": root["paper"]} if root.get("paper") in ("a4", "letter") else {}),
        **({"cover": root["cover"]} if isinstance(root.get("cover"), bool) else {}),
    }


def _normalize_report_filter(raw: Any) -> dict[str, list[str]]:
    """The two exclusion lists of §23, cleaned. Empty dict when there is nothing to keep.

    An empty filter is not stored at all: her neutral state IS the full report, and a config
    carrying `{"exclude_account_ids": [], "exclude_category_ids": []}` would make every unfiltered
    report look like one somebody had opened the panel on.
    """
    if not isinstance(raw, dict):
        return {}
    out: dict[str, list[str]] = {}
    for key in ("exclude_account_ids", "exclude_category_ids"):
        value = raw.get(key)
        if not isinstance(value, list):
            continue
        ids: list[str] = []
        for item in value:
            if isinstance(item, str) and item.strip() and item.strip() not in ids:
                ids.append(item.strip())
        if ids:
            out[key] = ids
    return out


def widget_titles(config: dict[str, Any]) -> dict[str, str]:
    """Map widget id -> its display title from a template config (used for export labels).

    Reads the ORIGINAL config (style.title is stripped by validate_template_config)."""
    titles: dict[str, str] = {}
    for widget in config.get("widgets", []) or []:
        if not isinstance(widget, dict):
            continue
        widget_id = str(widget.get("id", "")).strip()
        style = widget.get("style") or {}
        title = str(style.get("title", "")).strip() if isinstance(style, dict) else ""
        if widget_id and title:
            titles[widget_id] = title
    return titles
