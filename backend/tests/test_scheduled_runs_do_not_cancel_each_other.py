"""A workflow's scheduled run and a run of another trigger never cancel each other (#2157, item 1).

Nine workflows that run on a schedule and by hand keyed their `cancel-in-progress` group on the
ref alone, so on main a dispatch cancelled the night's run or the night the dispatch, and docs.yml's
Monday sweep shared its group with every push to main. The mutation workflows split their group by
`github.event_name` for that reason (#1363, #2111); every workflow that cancels in progress and runs
on a schedule does now. Read as text: the backend carries no YAML package of its own.
"""
from __future__ import annotations

import re
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"


def _scheduled_and_cancelling() -> dict[str, str]:
    """name -> concurrency group, for every workflow with a cron that cancels a run in progress."""
    found: dict[str, str] = {}
    for path in sorted(WORKFLOWS.glob("*.y*ml")):
        text = path.read_text(encoding="utf-8")
        if re.search(r"^\s+schedule:", text, re.M) and re.search(r"^\s+cancel-in-progress: true\s*$", text, re.M):
            [group] = re.findall(r"^\s+group:\s*(.+)$", text, re.M)
            found[path.name] = group
    return found


def test_the_reading_finds_the_scheduled_workflows() -> None:
    found = _scheduled_and_cancelling()
    assert {"mutmut.yml", "mutmut-envelopes.yml", "codeql.yml", "docs.yml"} <= found.keys(), found


def test_every_scheduled_workflow_that_cancels_keys_its_group_by_trigger() -> None:
    shared = sorted(name for name, group in _scheduled_and_cancelling().items() if "github.event_name" not in group)
    assert shared == [], f"a run by hand, a push or a pull request cancels the cron run of: {shared}"
