"""The E2E harness keeps every place its backend writes inside its own temp tree (#1380).

`scripts/e2e_local.sh` moved the database and the report archive and left the rest: the sandbox
backend wrote its log into the live `data/logs/`, and its `.env` copy pinned the live Enable Banking
session file, which the startup bootstrap renames. `scripts/check_e2e_isolation.py` now asks for
`BALANCE_DATA_DIR`, the database and every `Path` setting under `$E2E_TMP`. A STATIC check of the
export block, and said so: it proves what the harness exports, not what a running backend writes.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import check_e2e_isolation as gate  # noqa: E402 — scripts/ is on sys.path only from the line above


@pytest.fixture
def harness(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A copy of the real harness for the gate to read, so a test can change one line of it."""
    copy = tmp_path / "e2e_local.sh"
    copy.write_text(gate.HARNESS.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(gate, "HARNESS", copy)
    return copy


def _drop_export(harness: Path, name: str) -> None:
    lines = harness.read_text(encoding="utf-8").splitlines(keepends=True)
    kept = [line for line in lines if not line.startswith(f"export {name}=")]
    assert len(kept) == len(lines) - 1, f"the harness should export {name} exactly once"
    harness.write_text("".join(kept), encoding="utf-8")


def test_the_harness_as_it_is_passes(harness: Path) -> None:
    assert gate.main() == 0


def test_the_path_settings_are_found_in_config() -> None:
    """The rule is derived from config.py, so it has to find what it is about: a pattern that
    matched nothing would pass every harness."""
    found = set(gate._PATH_SETTING.findall(gate.CONFIG.read_text(encoding="utf-8")))
    assert found >= {
        "ENABLE_BANKING_CERT_PATH",
        "ENABLE_BANKING_SESSION_FILE",
        "REPORT_ARCHIVE_DIR",
        "REPORT_SHARE_MOCK_DIR",
    }


@pytest.mark.parametrize(
    "name",
    [
        "BALANCE_DATA_DIR",
        "DATABASE_URL",
        "ENABLE_BANKING_CERT_PATH",
        "ENABLE_BANKING_SESSION_FILE",
        "REPORT_ARCHIVE_DIR",
    ],
)
def test_a_place_left_on_the_live_tree_fails(
    harness: Path, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    _drop_export(harness, name)

    assert gate.main() == 1
    assert f"  - {name}=(not exported)" in capsys.readouterr().err


def test_a_data_dir_pointed_back_at_the_live_tree_fails(
    harness: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    text = harness.read_text(encoding="utf-8")
    line = 'export BALANCE_DATA_DIR="$E2E_TMP/data"'
    assert line in text
    harness.write_text(text.replace(line, 'export BALANCE_DATA_DIR="backend/data"'), encoding="utf-8")

    assert gate.main() == 1
    assert '  - BALANCE_DATA_DIR="backend/data"' in capsys.readouterr().err
