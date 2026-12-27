"""The installer's NodeSource channel follows its floor, and it runs no NodeSource script (#1756)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import check_node_floor as gate  # noqa: E402 — scripts/ is on sys.path only from the line above

FLOOR = "NODE_FLOOR_MAJOR=24\nNODE_FLOOR_MINOR=15\n"
# The apt source the installer writes since #1756, derived from the floor.
SOURCE = "URIs: https://deb.nodesource.com/node_${NODE_FLOOR_MAJOR}.x\n"
# The form #1756 retired: NodeSource's setup script piped into bash.
PIPED = 'curl -fsSL "https://deb.nodesource.com/setup_${NODE_FLOOR_MAJOR}.x" | ${SUDO} bash -\n'


@pytest.fixture
def installer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "install.sh"
    monkeypatch.setattr(gate, "INSTALLER", path)
    return path


def test_a_channel_derived_from_the_floor_passes(installer: Path) -> None:
    installer.write_text(FLOOR + SOURCE, encoding="utf-8")
    assert gate.main() == 0


def test_a_piped_setup_script_fails(installer: Path, capsys: pytest.CaptureFixture[str]) -> None:
    installer.write_text(FLOOR + PIPED, encoding="utf-8")
    assert gate.main() == 1
    out = capsys.readouterr().out
    assert "install.sh writes no recognisable NodeSource apt source" in out
    assert "install.sh fetches NodeSource's setup script" in out


def test_a_setup_script_beside_the_source_still_fails(installer: Path, capsys: pytest.CaptureFixture[str]) -> None:
    installer.write_text(FLOOR + SOURCE + PIPED, encoding="utf-8")
    assert gate.main() == 1
    assert "install.sh fetches NodeSource's setup script" in capsys.readouterr().out


def test_a_literal_channel_off_the_floor_fails(installer: Path, capsys: pytest.CaptureFixture[str]) -> None:
    installer.write_text(FLOOR + SOURCE.replace("${NODE_FLOOR_MAJOR}", "22"), encoding="utf-8")
    assert gate.main() == 1
    assert "installs NodeSource channel(s) ['22']" in capsys.readouterr().out
