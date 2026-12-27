"""`scripts/check_help_figure_review.py` knows every file that defines a figure the help explains
(#1995).

Its map was built from one spelling, `SPEC_VERSION = "…"`. Since cashflow.py holds its three
versions in a dict (`SPEC_VERSIONS`) and the category spend passes its version as an argument,
Income, Expenses, Cash flow and the category spend had no file in the map, and a change to them
passed without its pages being read. The gate runs here over the real tree and over a planted one.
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
GIT_ENV = {
    "GIT_AUTHOR_NAME": "Test",
    "GIT_AUTHOR_EMAIL": "test@example.com",
    "GIT_COMMITTER_NAME": "Test",
    "GIT_COMMITTER_EMAIL": "test@example.com",
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_SYSTEM": "/dev/null",
}


def _gate() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_help_figure_review", REPO / "scripts" / "check_help_figure_review.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True, env={**os.environ, **GIT_ENV})


def _planted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, files: dict[str, str]) -> ModuleType:
    gate = _gate()
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    monkeypatch.setattr(gate, "REPO", tmp_path)
    monkeypatch.setattr(gate, "BACKEND", tmp_path / "backend" / "app")
    monkeypatch.setattr(gate, "HELP", tmp_path / "docs" / "help")
    monkeypatch.setattr(sys, "argv", ["check_help_figure_review.py"])
    return gate


CASHFLOW = 'SPEC_VERSIONS = {"income": "income.v1", "cashflow": "cashflow.v1"}\n'
HELPERS = 'def spend(rows):\n    return trace(rows, spec_version="category_spend.v1")\n'
REGISTRY = 'TRACED = ["income.v1", "cashflow.v1", "category_spend.v1", "buffer.v1"]\n'
PAGE = "# Money\n\n<!-- fig: income.v1 -->\nIncome.\n\n<!-- fig: category_spend.v1 -->\nSpend.\n"


def test_the_real_map_holds_the_dict_and_the_argument() -> None:
    mapping = _gate().figure_files()

    assert "money-in-and-out" in mapping.get("backend/app/services/cashflow.py", set())
    assert "glossary" in mapping.get("backend/app/api/v1/endpoints/_dashboard_helpers.py", set())


def test_every_version_the_real_help_pins_has_a_file() -> None:
    gate = _gate()
    pinned = gate.pinned_versions()

    assert pinned, "the help pins no figure: the map is measuring nothing"
    assert sorted(set(pinned) - set(gate.defining_files(frozenset(pinned)))) == []


def test_a_dict_entry_and_an_argument_define_a_figure_and_the_registry_does_not(tmp_path, monkeypatch) -> None:
    gate = _planted(tmp_path, monkeypatch, {
        "backend/app/services/cashflow.py": CASHFLOW,
        "backend/app/api/v1/endpoints/_dashboard_helpers.py": HELPERS,
        "backend/app/schemas/traced_figures.py": REGISTRY,
        "docs/help/money-in-and-out.md": PAGE,
    })

    assert gate.figure_files() == {
        "backend/app/services/cashflow.py": {"money-in-and-out"},
        "backend/app/api/v1/endpoints/_dashboard_helpers.py": {"money-in-and-out"},
    }


def test_a_pinned_version_no_file_defines_is_red(tmp_path, monkeypatch, capsys) -> None:
    gate = _planted(tmp_path, monkeypatch, {
        "backend/app/services/cashflow.py": CASHFLOW,
        "backend/app/schemas/traced_figures.py": REGISTRY,
        "docs/help/money-in-and-out.md": PAGE,
    })

    assert gate.main() == 1
    assert "category_spend.v1   (money-in-and-out)" in capsys.readouterr().err


def test_a_branch_that_changes_the_cash_flow_without_its_pages_is_red(tmp_path, monkeypatch, capsys) -> None:
    gate = _planted(tmp_path, monkeypatch, {
        "backend/app/services/cashflow.py": CASHFLOW,
        "backend/app/api/v1/endpoints/_dashboard_helpers.py": HELPERS,
        "docs/help/money-in-and-out.md": PAGE,
    })
    _git(tmp_path, "init", "--quiet", "-b", "work")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "--quiet", "--no-gpg-sign", "-m", "base")
    _git(tmp_path, "update-ref", "refs/remotes/origin/main", "HEAD")
    (tmp_path / "backend/app/services/cashflow.py").write_text(CASHFLOW + "\nTHRESHOLD = 2\n", encoding="utf-8")
    _git(tmp_path, "commit", "--quiet", "--no-gpg-sign", "-am", "Count the cash flow another way")

    assert gate.main() == 1
    assert "docs/help/money-in-and-out.md   NOT READ" in capsys.readouterr().err

    _git(tmp_path, "commit", "--quiet", "--no-gpg-sign", "--allow-empty", "-m", "Read\n\nHelp-reviewed: money-in-and-out")
    assert gate.main() == 0
