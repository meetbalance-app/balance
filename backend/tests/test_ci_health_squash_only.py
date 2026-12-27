"""Merge commits and rebase merges stay off (#2111, item 5).

The ruleset check relies on squash-only merging: the commit that lands is GitHub's, and GitHub signs
it. With merge commits or rebase merges switched on, required signatures would start refusing pull
requests and no gate would say why. ``_check_repo_settings`` in ``scripts/check_ci_health.py`` now
fails when either is on, and notes it as skipped when the token cannot see the field.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

CHECK_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_ci_health.py"
REPO_API = "repos/meetbalance-app/balance"
SQUASH_ONLY = {
    "allow_auto_merge": True,
    "delete_branch_on_merge": True,
    "allow_merge_commit": False,
    "allow_rebase_merge": False,
}


def _run(monkeypatch: pytest.MonkeyPatch, repo: dict[str, object]) -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_ci_health", CHECK_SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_ci_health"] = module
    spec.loader.exec_module(module)

    def fake_gh(args: list[str], timeout: int = 0) -> tuple[int, str, str]:
        assert args == ["api", REPO_API], f"unexpected gh call: {args}"
        return (0, json.dumps(repo), "")

    monkeypatch.setattr(module, "_gh", fake_gh)
    module.fails.clear()
    module.warns.clear()
    module.notes.clear()
    module._check_repo_settings()
    return module


def test_squash_only_is_clean(monkeypatch: pytest.MonkeyPatch) -> None:
    ran = _run(monkeypatch, SQUASH_ONLY)
    assert ran.fails == []
    assert ran.warns == []


@pytest.mark.parametrize("key", ["allow_merge_commit", "allow_rebase_merge"])
def test_a_merge_commit_or_rebase_merge_switched_on_is_red(
    monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    ran = _run(monkeypatch, {**SQUASH_ONLY, key: True})
    assert [fail for fail in ran.fails if key in fail], ran.fails


@pytest.mark.parametrize("key", ["allow_merge_commit", "allow_rebase_merge"])
def test_a_field_the_token_cannot_see_is_noted_not_failed(
    monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    repo = {k: v for k, v in SQUASH_ONLY.items() if k != key}
    ran = _run(monkeypatch, repo)
    assert ran.fails == []
    assert any(key in note and "not visible" in note for note in ran.notes), ran.notes
