"""The mypy per-module ``disable_error_code`` quarantine list may only shrink, never grow.

Runs the repo's ``scripts/check_mypy_overrides.py`` ratchet through the CI pytest job so the
"never widen the override list" rule can't silently regress, and asserts the pinned module:code
pairs still match the real pyproject (so a stale pin is caught too). See
backend/pyproject.toml ``[tool.mypy]``.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CHECK_SCRIPT = REPO_ROOT / "scripts" / "check_mypy_overrides.py"


def _load_check_module():
    spec = importlib.util.spec_from_file_location("check_mypy_overrides", CHECK_SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_mypy_override_ratchet_passes() -> None:
    assert CHECK_SCRIPT.exists(), f"missing {CHECK_SCRIPT}"
    result = subprocess.run(
        [sys.executable, str(CHECK_SCRIPT)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_pinned_pairs_match_reality() -> None:
    """The pin must equal the quarantined module:code pairs — otherwise the ratchet either fails
    the build (drift caught) or has slack (drift not caught)."""
    module = _load_check_module()
    actual = module._pairs(module._quarantined_modules(module.PYPROJECT))
    assert actual == set(module.QUARANTINE), (
        f"pyproject and the pin differ by {sorted(actual ^ set(module.QUARANTINE))}; "
        f"delete the stale lines from QUARANTINE in {CHECK_SCRIPT.name}."
    )
