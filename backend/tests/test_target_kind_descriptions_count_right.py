"""The API's descriptions of an envelope's target count the kinds the model holds (#2122, item 4).

`TARGET_TYPES` grew from six kinds to eight, two of them dated, while the descriptions of
`target_type` went on saying "the six kinds" and those of `target_date` "the other four kinds".
A count a description names is held to the tuple here: the whole list for `target_type`, the kinds
without a date for `target_date`.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

from app.main import app
from app.models.category import TARGET_TYPES

_DATED = ("byDate", "yearly")
_NUMBERS = {
    "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12,
}
_COUNT = re.compile(r"\b(" + "|".join(_NUMBERS) + r"|\d+)\s+(?:target\s+)?(?:kinds|types)\b", re.IGNORECASE)


def _descriptions(field: str) -> Iterator[tuple[str, str]]:
    for name, schema in app.openapi()["components"]["schemas"].items():
        prop = schema.get("properties", {}).get(field)
        if prop and prop.get("description"):
            yield name, prop["description"]


def _counts(text: str) -> list[int]:
    return [int(m.group(1)) if m.group(1).isdigit() else _NUMBERS[m.group(1).lower()] for m in _COUNT.finditer(text)]


def test_the_dated_kinds_are_the_model_s() -> None:
    assert set(_DATED) <= set(TARGET_TYPES)


def test_a_target_type_description_counts_every_kind() -> None:
    found = list(_descriptions("target_type"))
    assert len(found) >= 2, "the envelope board's and the category writer's target_type"
    wrong = {name: text for name, text in found if any(n != len(TARGET_TYPES) for n in _counts(text))}
    assert wrong == {}, f"a count that is not {len(TARGET_TYPES)}"


def test_a_target_date_description_counts_the_kinds_without_a_date() -> None:
    found = list(_descriptions("target_date"))
    assert len(found) >= 3, "the envelope board's and the category writers' target_date"
    undated = len(TARGET_TYPES) - len(_DATED)
    wrong = {name: text for name, text in found if any(n != undated for n in _counts(text))}
    assert wrong == {}, f"a count that is not {undated}"
