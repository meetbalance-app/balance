"""#2170 item 6 — the status schema names every stage the updater writes.

`UpdateStatusResponse.stage` listed the stages a reader may meet, and left out three that
apply_update.sh writes: `env_heal` (a step of every run), and `backup` and `branch_brake` (the two
refusals before anything moves). This reads every stage from the script itself, the second
argument of each `update_step` and every `CURRENT_STAGE="…"`, so a stage added later has to be
named there too.
"""

from __future__ import annotations

import re

from app.schemas.system import UpdateStatusResponse
from tests.test_update_stops_on_a_branch import APPLY_UPDATE


def _stages_the_script_writes() -> set[str]:
    text = APPLY_UPDATE.read_text(encoding="utf-8")
    stepped = re.findall(r'^\s*update_step "[^"]*" ([a-z_]+)\s*$', text, re.M)
    assigned = re.findall(r'CURRENT_STAGE="([a-z_-]+)"', text)
    return set(stepped) | set(assigned)


def test_the_stage_description_names_every_stage_apply_update_writes() -> None:
    stages = _stages_the_script_writes()
    assert {"starting", "pull", "migrate", "env_heal", "backup", "branch_brake", "rolled-back", "done"} <= stages
    description = UpdateStatusResponse.model_fields["stage"].description or ""
    named = set(re.findall(r"[a-z_-]+", description))
    assert stages - named == set(), f"stages the description leaves out: {sorted(stages - named)}"
