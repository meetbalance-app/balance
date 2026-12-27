"""A `skipped` CI run may only be excused where a workflow declares it is correct behaviour.

`scripts/check_ci_health.py` warns on any non-success conclusion, because a skipped run is
otherwise indistinguishable from a guard that silently no-opped — the exact bug that script
exists to catch. A workflow may declare `expected_skipped` when its run concludes `skipped` by
design (the Dependabot auto-merge did until 15 October 2026; none does now), and the cases below
use a policy of that shape.

These tests pin the exemption's SCOPE, not just its existence. The risk in silencing a warning is
that it quietly grows to cover real breaks, so the negative cases below matter more than the
positive one.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
CHECK_SCRIPT = REPO_ROOT / "scripts" / "check_ci_health.py"


def _load() -> ModuleType:
    """Import the script by path — it lives in scripts/, not on the package path."""
    spec = importlib.util.spec_from_file_location("check_ci_health", CHECK_SCRIPT)
    assert spec and spec.loader, f"cannot load {CHECK_SCRIPT}"
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_ci_health"] = module
    spec.loader.exec_module(module)
    return module


# The shape of an exempt workflow's policy: pull_request-only, never on main, skipped by design.
EXEMPT = "exempt.yml"
EXEMPT_POLICY: dict[str, Any] = {
    "stale_days": None, "no_branch": True, "ancestor_warn": False, "expected_red": None,
    "expected_skipped": "job is gated on one actor, so every other PR skips it",
}


def _classify(module: ModuleType, workflow: str, conclusion: str | None) -> str:
    """Run one classification in isolation and return which bucket it landed in."""
    module.warns.clear()
    module.notes.clear()
    module.fails.clear()
    run: dict[str, Any] = {"conclusion": conclusion, "url": "https://example/run", "headSha": "a" * 40}
    policy = EXEMPT_POLICY if workflow == EXEMPT else module.POLICY[workflow]
    module._classify(workflow, run, policy)
    if module.fails:
        return "fail"
    if module.warns:
        return "warn"
    if module.notes:
        return "note"
    return "silent"


def test_an_expected_skip_is_a_note_not_a_warning() -> None:
    """A PR skips the actor-gated job; that is the workflow working correctly."""
    module = _load()
    assert _classify(module, EXEMPT, "skipped") == "note"
    assert "skipped as expected" in module.notes[0]


def test_skip_exemption_does_not_leak_to_other_workflows() -> None:
    """Only workflows that declare `expected_skipped` may be excused."""
    module = _load()
    assert _classify(module, "docs.yml", "skipped") == "warn"


def test_other_odd_conclusions_still_warn_on_the_exempt_workflow() -> None:
    """The exemption covers `skipped` alone — a genuinely broken run must stay loud."""
    module = _load()
    for conclusion in ("neutral", "action_required", "stale", None):
        assert _classify(module, EXEMPT, conclusion) == "warn", conclusion


def test_exempt_workflow_still_passes_cleanly_on_success() -> None:
    module = _load()
    assert _classify(module, EXEMPT, "success") == "silent"


def test_a_red_release_run_does_not_refuse_the_push_that_repairs_it() -> None:
    """A red tag run on a commit this push builds on is a warning locally, so the repair can leave
    the box; the server-side check, which the push never sees, still fails on it."""
    module = _load()
    module._is_ancestor = lambda sha: True
    module._SERVER = False
    assert _classify(module, "release.yml", "failure") == "warn"
    module._SERVER = True
    assert _classify(module, "release.yml", "failure") == "fail"
    module._SERVER = False
    module._is_ancestor = lambda sha: False
    assert _classify(module, "release.yml", "failure") == "fail"
