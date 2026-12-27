"""The mypy quarantine cannot be kept by an entry that quarantines nothing (#1371), nor by a swap (#1594).

`app.services.investment_price_sync` stayed on the list after the module was gone, `ignore_errors`
was not counted at all, and a wildcard or a global `disable_error_code` went around the count. A
count also stayed put when a code was added to a module already on the list, or one module traded
for another; the gate pins every module:code pair now, and refuses the global and inline switches.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import check_mypy_overrides as gate  # noqa: E402


def _tree(tmp_path: Path, overrides: str, top: str = "") -> Path:
    (tmp_path / "app" / "services").mkdir(parents=True)
    (tmp_path / "app" / "services" / "real.py").write_text("x = 1\n", encoding="utf-8")
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(f"[tool.mypy]\n{top}\n{overrides}", encoding="utf-8")
    return pyproject


def _run(monkeypatch: pytest.MonkeyPatch, pyproject: Path, pinned: set[str]) -> int:
    monkeypatch.setattr(gate, "PYPROJECT", pyproject)
    monkeypatch.setattr(gate, "QUARANTINE", frozenset(pinned))
    return gate.main([])


REAL = '[[tool.mypy.overrides]]\nmodule = ["app.services.real"]\ndisable_error_code = ["assignment"]\n'
PIN = {"app.services.real: assignment"}


def test_a_real_module_at_the_pin_passes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _run(monkeypatch, _tree(tmp_path, REAL), PIN) == 0


def test_a_module_that_does_not_exist_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    gone = REAL + '[[tool.mypy.overrides]]\nmodule = ["app.services.gone"]\ndisable_error_code = ["arg-type"]\n'
    assert _run(monkeypatch, _tree(tmp_path, gone), PIN | {"app.services.gone: arg-type"}) == 1
    assert "app.services.gone: no such module" in capsys.readouterr().out


def test_ignore_errors_counts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ignored = REAL.replace('disable_error_code = ["assignment"]', "ignore_errors = true")
    assert gate._quarantined_modules(_tree(tmp_path, ignored)) == {"app.services.real": ["*"]}


def test_a_wildcard_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    wild = REAL.replace("app.services.real", "app.services.*")
    assert _run(monkeypatch, _tree(tmp_path, wild), {"app.services.*: assignment"}) == 1


def test_a_global_disable_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pyproject = _tree(tmp_path, REAL, top='disable_error_code = ["arg-type"]')
    assert _run(monkeypatch, pyproject, PIN) == 1


def test_a_code_added_to_a_quarantined_module_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    widened = REAL.replace('["assignment"]', '["assignment", "arg-type"]')
    assert _run(monkeypatch, _tree(tmp_path, widened), PIN) == 1
    assert "app.services.real: arg-type" in capsys.readouterr().out


def test_one_module_swapped_for_another_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pyproject = _tree(tmp_path, REAL)
    (tmp_path / "app" / "services" / "other.py").write_text("y = 2\n", encoding="utf-8")
    assert _run(monkeypatch, pyproject, {"app.services.other: assignment"}) == 1


def test_a_gain_must_be_locked_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _run(monkeypatch, _tree(tmp_path, REAL), PIN | {"app.services.real: arg-type"}) == 1
    assert "deleting those lines from QUARANTINE" in capsys.readouterr().out


@pytest.mark.parametrize("top", ["ignore_errors = true", 'exclude = ["app/services/"]'])
def test_a_global_switch_off_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, top: str) -> None:
    assert _run(monkeypatch, _tree(tmp_path, REAL, top=top), PIN) == 1


def test_an_inline_mypy_comment_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    pyproject = _tree(tmp_path, REAL)
    (tmp_path / "app" / "services" / "real.py").write_text("# mypy: ignore-errors\nx = 1\n", encoding="utf-8")
    assert _run(monkeypatch, pyproject, PIN) == 1
    assert "app/services/real.py: an inline" in capsys.readouterr().out
