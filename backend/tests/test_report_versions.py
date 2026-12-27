"""What a version says about itself, and what *Terugzetten* promises.

Her section 16 draws four things on a version line and section 19 gives the rule for the second of
them: the label is the HEAVIEST change of that session, not the last. A session that added a table
and then renamed it says "table added", because the rename is what happened last and the table is
what happened.

NONE OF IT IS STORED. A version holds the config it snapshotted, so the size is a count and the
label is a comparison with the version before it. Deriving both means a version's description can
never disagree with the version it describes — and it means no migration, which is what let this
ship at all.
"""
from __future__ import annotations

from app.services.report_versions import version_changes, version_label, version_size


def cfg(widgets: list[dict], layout: list[dict] | None = None, **rest: object) -> dict:
    return {
        "widgets": widgets,
        "layout": layout
        if layout is not None
        else [{"widgetId": w["id"], "x": 0, "y": 0, "w": 12, "h": 4} for w in widgets],
        **rest,
    }


def block(wid: str, *, key: str = "cashflow_by_category", title: str = "Block") -> dict:
    return {
        "id": wid,
        "type": "bar",
        "datasource": {"key": key, "dimensions": ["month"], "metrics": ["net"], "filters": {}},
        "style": {"title": title},
    }


class TestSize:
    def test_counts_the_blocks_and_the_pages_the_reader_set(self) -> None:
        config = cfg([block("a"), block("b")], pages=[["a"], ["b"]])
        assert version_size(config) == (2, 2)

    def test_one_page_is_the_floor_when_the_pages_were_never_edited(self) -> None:
        """A report with no page assignment still occupies a sheet; zero pages is not a report."""
        assert version_size(cfg([block("a")])) == (1, 1)

    def test_survives_a_config_that_is_not_one(self) -> None:
        assert version_size(None) == (1, 0)
        assert version_size({"widgets": "not a list"}) == (1, 0)


class TestLabel:
    def test_the_first_version_says_it_is_where_the_report_started(self) -> None:
        assert version_label(None, cfg([block("a")])) == ("created", 1)

    def test_the_heaviest_change_wins_over_the_last_one(self) -> None:
        """HER RULE, AND THE ONE THIS FILE EXISTS FOR.

        The session added a block and renamed two others. "Two titles changed" is true, later, and
        useless: it is the sentence a reader scrolls past looking for the version where the table
        arrived.
        """
        before = cfg([block("a", title="One"), block("b", title="Two")])
        after = cfg(
            [block("a", title="First"), block("b", title="Second"), block("c")],
        )
        assert version_label(before, after) == ("blocks_added", 1)

    def test_a_removal_outweighs_a_move(self) -> None:
        before = cfg([block("a"), block("b"), block("c")])
        after = cfg([block("b"), block("a")])
        assert version_label(before, after) == ("blocks_removed", 1)

    def test_a_source_change_outweighs_a_move(self) -> None:
        before = cfg([block("a"), block("b")])
        after = cfg(
            [block("a", key="top_merchants_by_volume"), block("b")],
            layout=[
                {"widgetId": "b", "x": 0, "y": 0, "w": 12, "h": 4},
                {"widgetId": "a", "x": 0, "y": 0, "w": 12, "h": 4},
            ],
        )
        assert version_label(before, after) == ("sources_changed", 1)

    def test_a_session_with_only_text_in_it_has_no_structural_label(self) -> None:
        """Her section 19: a version closes only after something STRUCTURAL happened.

        A title change is not nothing — it is on the list, last — so this asserts the ORDER holds
        rather than that a rename is invisible.
        """
        before = cfg([block("a", title="One")])
        after = cfg([block("a", title="Renamed")])
        assert version_label(before, after) == ("titles_changed", 1)

    def test_an_unchanged_config_says_nothing(self) -> None:
        config = cfg([block("a")])
        assert version_label(config, config) is None

    def test_the_count_travels_with_the_label(self) -> None:
        """The count travels with the label: "Twee blokken verplaatst" is a different sentence
        from "een blok verplaatst"."""
        before = cfg([block("a"), block("b"), block("c")])
        after = cfg(
            [block("a"), block("b"), block("c")],
            layout=[
                {"widgetId": "c", "x": 0, "y": 0, "w": 12, "h": 4},
                {"widgetId": "b", "x": 0, "y": 0, "w": 12, "h": 4},
                {"widgetId": "a", "x": 0, "y": 0, "w": 12, "h": 4},
            ],
        )
        key, count = version_label(before, after) or ("", 0)
        assert key == "blocks_moved"
        assert count == 2


class TestChanges:
    def test_the_filter_is_its_own_kind_of_change(self) -> None:
        """The report filter changes every figure on every page at once (her section 23).

        It is not a block edit and must not be reported as one — a reader looking for the version
        where the business account came out cannot find it under "sources changed".
        """
        before = cfg([block("a")], filters={})
        after = cfg([block("a")], filters={"exclude_account_ids": ["acc_1"]})
        assert version_changes(before, after)["filter_changed"] == 1
        assert version_label(before, after) == ("filter_changed", 1)
