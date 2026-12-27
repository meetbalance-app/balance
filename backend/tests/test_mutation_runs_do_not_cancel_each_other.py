"""A mutation run started by hand and its cron run never cancel each other (#2111, item 7).

Both mutation workflows run on a schedule and by hand, with `cancel-in-progress: true`. A group key
that does not tell the two triggers apart lets a manual run kill the Sunday run, or the reverse;
`mutmut.yml` split its group by `github.event_name` for that reason (#1363), and
`mutmut-envelopes.yml` did not. Read as text: the backend carries no YAML package of its own.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"


@pytest.mark.parametrize("name", ["mutmut.yml", "mutmut-envelopes.yml", "mutmut-history-rollover.yml"])
def test_a_scheduled_and_manual_workflow_keys_its_group_by_trigger(name: str) -> None:
    text = (WORKFLOWS / name).read_text(encoding="utf-8")
    assert re.search(r"^\s+schedule:", text, re.M), "the workflow has a cron"
    assert re.search(r"^\s+workflow_dispatch:", text, re.M), "the workflow runs by hand"
    assert re.search(r"^\s+cancel-in-progress: true\s*$", text, re.M)
    [group] = re.findall(r"^\s+group:\s*(.+)$", text, re.M)
    assert "github.event_name == 'workflow_dispatch'" in group, group
