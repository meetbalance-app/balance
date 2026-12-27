"""#1362 — the backend unit runs the branch brake before it migrates, and does not ignore a refusal.

`scripts.check_live_branch` refuses to start the live service from a named branch other than main
(`test_check_live_branch.py`); this holds the other half: the unit runs it, BEFORE `init_db`, and
without the leading `-` that would let systemd log a refusal and start anyway.
"""
from __future__ import annotations

from pathlib import Path

UNIT = Path(__file__).resolve().parents[1] / "balance.service"


def test_the_unit_runs_the_brake_before_it_migrates() -> None:
    pre = [
        line.strip()
        for line in UNIT.read_text(encoding="utf-8").splitlines()
        if line.strip().startswith(("ExecStartPre=", "ExecStartPre=-"))
    ]
    brake = [i for i, line in enumerate(pre) if line.endswith("-m scripts.check_live_branch")]
    migrate = [i for i, line in enumerate(pre) if line.endswith("-m scripts.init_db")]
    assert brake and migrate, pre
    assert brake[0] < migrate[0]
    assert not pre[brake[0]].startswith("ExecStartPre=-")
