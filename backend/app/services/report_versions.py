# HER TWO SENTENCES, in a comment for the reason the module docstring cannot hold them: the
# English-only gate blanks quoted spans before it looks for Dutch, and a docstring hands it three
# opening quotes, so the pairing runs out of step and reports the surrounding English as prose.
#
#   Section 19, on the label:
#     "Het etiket is de ZWAARSTE wijziging van die sessie, niet de laatste. Bij gelijke zwaarte
#      de eerste."
#
#   Section 20, on a silent fallback, which is the same principle one level down:
#     "Stil terugvallen is hoe een rapport iets anders gaat zeggen dan je denkt."
"""What a saved version SAYS about itself, derived rather than stored.

Her section 16 draws the version list with four things on every line: when it closed, what happened
in it, how big the report was, and the period it stood on. Section 19 adds the rule that decides the
second one: the label is the HEAVIEST change of that session, not the last, and on equal weight the
first.

NOTHING HERE IS A NEW COLUMN. A version already stores the whole config it snapshotted, so the size
is a count and the label is a comparison with the version before it. Storing either would mean a
migration, and it would mean a stored sentence that can disagree with the config it describes — the
version list's own version of a comment that outlives its source.

WHAT CANNOT BE DERIVED, and is therefore not claimed: the PERIOD the report stood on. A period is
not part of a template config (it is chosen per render), so no version carries one and none can be
recovered. Her fourth column is owed rather than guessed.
"""

from __future__ import annotations

from typing import Any

#: Her weights, heaviest first. A session that added a table and then renamed it is labelled
#: "table added" — the rename is what happened LAST and the table is what happened.
_LABEL_ORDER = (
    "blocks_added",
    "blocks_removed",
    "pages_changed",
    "sources_changed",
    "blocks_moved",
    "filter_changed",
    "titles_changed",
)


def version_size(config: dict[str, Any] | None) -> tuple[int, int]:
    """(pages, blocks) of a stored config.

    A config that never had its pages edited carries no ``pages`` key — the arrangement then flows
    from the layout, and one page is the honest floor rather than zero. A report with no blocks
    still occupies a sheet.
    """
    if not isinstance(config, dict):
        return 1, 0
    widgets = config.get("widgets")
    blocks = len(widgets) if isinstance(widgets, list) else 0
    pages_raw = config.get("pages")
    if isinstance(pages_raw, list) and pages_raw:
        return len(pages_raw), blocks
    return 1, blocks


def _widget_map(config: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    if not isinstance(config, dict):
        return {}
    widgets = config.get("widgets")
    if not isinstance(widgets, list):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for widget in widgets:
        if isinstance(widget, dict) and isinstance(widget.get("id"), str):
            out[widget["id"]] = widget
    return out


def _order(config: dict[str, Any] | None) -> list[str]:
    if not isinstance(config, dict):
        return []
    layout = config.get("layout")
    if not isinstance(layout, list):
        return []
    return [
        str(slot.get("widgetId"))
        for slot in layout
        if isinstance(slot, dict) and slot.get("widgetId") is not None
    ]


def version_changes(
    previous: dict[str, Any] | None, current: dict[str, Any] | None
) -> dict[str, int]:
    """Every kind of change between two configs, counted.

    Counted rather than flagged so the label can carry a number where her drawing does: two blocks
    moved is a different sentence from one block moved, and both are hers.
    """
    before = _widget_map(previous)
    after = _widget_map(current)

    added = [wid for wid in after if wid not in before]
    removed = [wid for wid in before if wid not in after]

    shared = [wid for wid in after if wid in before]
    sources_changed = sum(
        1 for wid in shared if before[wid].get("datasource") != after[wid].get("datasource")
    )
    titles_changed = sum(
        1
        for wid in shared
        if (before[wid].get("style") or {}).get("title")
        != (after[wid].get("style") or {}).get("title")
    )

    before_order = [wid for wid in _order(previous) if wid in after]
    after_order = [wid for wid in _order(current) if wid in before]
    moved = 0 if before_order == after_order else sum(
        1 for a, b in zip(before_order, after_order, strict=False) if a != b
    )

    pages_before, _ = version_size(previous)
    pages_after, _ = version_size(current)

    filter_changed = 0
    if isinstance(previous, dict) and isinstance(current, dict):
        filter_changed = int(previous.get("filters") != current.get("filters"))

    return {
        "blocks_added": len(added),
        "blocks_removed": len(removed),
        "pages_changed": abs(pages_after - pages_before),
        "sources_changed": sources_changed,
        "blocks_moved": moved,
        "filter_changed": filter_changed,
        "titles_changed": titles_changed,
    }


def version_label(
    previous: dict[str, Any] | None, current: dict[str, Any] | None
) -> tuple[str, int] | None:
    """The heaviest change and how many of it, or ``None`` for the first version.

    Returns a KEY rather than a sentence. The list is read in twenty-two languages and the sentence
    belongs in `frontend/src/lib/i18n/messages/`; a label composed here would be an English string
    stored in a Dutch report.
    """
    if previous is None:
        # Nothing to compare against: this is where the report started.
        return ("created", 1)
    changes = version_changes(previous, current)
    for key in _LABEL_ORDER:
        if changes.get(key, 0) > 0:
            return (key, changes[key])
    return None
