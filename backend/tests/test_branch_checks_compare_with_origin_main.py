"""Two branch checks compare with `origin/main`, and say NOT RUN when they cannot (#1592).

`check_i18n_variant_siblings.py` and `check_help_figure_review.py` judge what a branch changed, and
both looked for a local `main`. A CI checkout is a detached merge commit without one, so both
printed "skipped" and passed on every run there — a green step that had compared nothing. The
clone here is shaped like that checkout: its branch is not `main`, and `origin/main` is a remote
ref, or absent.
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

REPO = Path(__file__).resolve().parents[2]
GATES = ["check_i18n_variant_siblings", "check_help_figure_review"]
GIT_ENV = {
    "GIT_AUTHOR_NAME": "Test",
    "GIT_AUTHOR_EMAIL": "test@example.com",
    "GIT_COMMITTER_NAME": "Test",
    "GIT_COMMITTER_EMAIL": "test@example.com",
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_SYSTEM": "/dev/null",
}


def _gate(name: str, repo: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, REPO / "scripts" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "REPO", repo)
    # The figure map reads this tree's backend against REPO; it is not what is under test here.
    if hasattr(module, "figure_files"):
        monkeypatch.setattr(module, "figure_files", dict)
    return module


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True, text=True, check=True, env={**os.environ, **GIT_ENV},
    )
    return done.stdout.strip()


def _clone(tmp_path: Path, *, origin_main: bool) -> tuple[Path, str]:
    """A repository on a branch that is not `main`, one commit past its base: (repo, base)."""
    repo = tmp_path / "clone"
    repo.mkdir()
    _git(repo, "init", "--quiet", "-b", "work")
    _git(repo, "commit", "--quiet", "--no-gpg-sign", "--allow-empty", "-m", "base")
    base = _git(repo, "rev-parse", "HEAD")
    if origin_main:
        _git(repo, "update-ref", "refs/remotes/origin/main", base)
    _git(repo, "commit", "--quiet", "--no-gpg-sign", "--allow-empty", "-m", "the branch")
    return repo, base


@pytest.mark.parametrize("name", GATES)
def test_the_branch_is_measured_from_origin_main(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, base = _clone(tmp_path, origin_main=True)
    assert _gate(name, repo, monkeypatch).branch_range() == f"{base}..HEAD"


@pytest.mark.parametrize("name", GATES)
def test_without_origin_main_it_is_not_run_rather_than_passed(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, _ = _clone(tmp_path, origin_main=False)
    gate = _gate(name, repo, monkeypatch)
    monkeypatch.setattr(sys, "argv", [f"{name}.py"])
    assert gate.main() == 66
    assert capsys.readouterr().out.startswith("NOT RUN — ")
