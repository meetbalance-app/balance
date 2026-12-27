"""`scripts/check_doc_paths.py` checks what its docstring says, and says what it does not check.

The docstring promised that shorthand paths (`app/…`, `src/…`) were resolved, and `main()` skipped
every one of them (#1375). Nothing had ever run the gate against a planted mistake, so nobody
noticed the promise was false. The gate's own `main()` runs here over a temporary doc with a
tracked-file list the test sets, never a re-implementation of its rules.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]

TRACKED = {
    "docs/guide.md",
    "backend/app/services/real.py",
    "backend/scripts/fix_things.py",
}


def _gate():
    spec = importlib.util.spec_from_file_location("check_doc_paths", REPO / "scripts" / "check_doc_paths.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def run_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    gate = _gate()
    monkeypatch.setattr(gate, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(gate, "_tracked", lambda: set(TRACKED))
    (tmp_path / "docs").mkdir()

    def _run(line: str) -> int:
        (tmp_path / "docs" / "guide.md").write_text(line + "\n", encoding="utf-8")
        return gate.main()

    return _run


def test_an_anchored_path_that_exists_is_green(run_on) -> None:
    assert run_on("See `backend/app/services/real.py:12-30`.") == 0


def test_an_anchored_path_that_does_not_exist_is_named(
    run_on, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run_on("See `backend/app/services/nope.py`.") == 1
    assert "docs/guide.md:1: `backend/app/services/nope.py`" in capsys.readouterr().err


def test_the_scripts_shorthand_resolves_under_a_package_script_folder(run_on) -> None:
    assert run_on("Run `scripts/fix_things.py`.") == 0


def test_a_scripts_path_that_resolves_nowhere_is_red(run_on) -> None:
    assert run_on("Run `scripts/nope.py`.") == 1


def test_a_path_relative_to_a_working_directory_is_not_a_claim(run_on) -> None:
    """The documented limit, pinned so the docstring and the gate cannot drift apart again."""
    assert run_on("See `app/services/nope.py` and `src/lib/nope.ts`.") == 0
