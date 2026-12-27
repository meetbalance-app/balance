"""No API description says a figure without a rate is valued 1:1 (#2122, item 5).

Since #1849 a figure that holds a currency no exact figure converts is withheld, never estimated
1:1. The neighbouring fields say so; the dashboard's and the report's `fx_estimate_currencies` still
said those currencies were "valued 1:1", the dashboard's "as if it were EUR".
"""

from __future__ import annotations

from collections.abc import Iterator

from app.main import app


def _descriptions(node: object, path: str = "") -> Iterator[tuple[str, str]]:
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "description" and isinstance(value, str):
                yield path, value
            else:
                yield from _descriptions(value, f"{path}/{key}")
    elif isinstance(node, list):
        for i, value in enumerate(node):
            yield from _descriptions(value, f"{path}[{i}]")


def test_no_description_values_a_figure_one_to_one() -> None:
    found = list(_descriptions(app.openapi()))
    assert len(found) > 100
    wrong = {path: text for path, text in found if "valued 1:1" in text or "as if it were EUR" in text}
    assert wrong == {}


def test_the_currencies_without_a_rate_are_said_to_withhold_their_figures() -> None:
    schemas = app.openapi()["components"]["schemas"]
    for name in ("DashboardSummary", "ReportRenderResponse"):
        text = schemas[name]["properties"]["fx_estimate_currencies"]["description"]
        assert "withheld" in text, (name, text)
