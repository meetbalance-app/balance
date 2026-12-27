"""The benchmark of #1378, #1530 and #1532 measures every point both ways, on scratch files of its
own, and shows the dashboard's breakdown asking as much for twelve months as for one."""
from __future__ import annotations

from pathlib import Path

from scripts.measure_hot_paths import measure


async def test_each_point_is_measured_before_and_after(tmp_path: Path) -> None:
    report = await measure(tmp_path, rows=300, months=12, places=False)

    for point in ("iban", "answer", "resort", "walk"):
        for mode in ("before", "after"):
            assert report[point][mode]["seconds"] >= 0.0, (point, mode)
            assert report[point][mode]["statements"] > 0, (point, mode)
    # The IBAN questions: only the database with the index reads them through it.
    iban, answer = report["iban"], report["answer"]
    assert iban["after"]["lookups"] == iban["after"]["scans"] > 0
    assert answer["after"]["lookups"] >= 3
    for measured in (iban, answer):
        assert measured["after"]["lookups_on_index"] == measured["after"]["lookups"]
        assert measured["before"]["lookups_on_index"] == 0
    # The walk's spend: three statements a month the old way, three for all twelve the new way, both
    # at the one conversion read before them (ADR-0045, #1849).
    assert report["walk"]["before"]["statements"] == 3 * 12
    assert report["walk"]["after"]["statements"] == 3
    # The dashboard's breakdown asks the same number of statements for any span.
    spans = report["categories"]["after"]
    assert set(spans) == {"1 month", "3 months", "12 months"}
    assert len({span["statements"] for span in spans.values()}) == 1, spans
    assert list(tmp_path.iterdir()) == [], "a scratch copy outlived its measurement"
