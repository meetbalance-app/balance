"""`docs/scripts.md` names every script, and no script that is gone (#1371).

The index had fallen 40 behind — 35 under `scripts/`, 5 under `backend/scripts/` — and still
described `backfill_investment_quantity.py`, deleted with #557, as running by itself after every
start. This reads the tracked tree, so a script added without a row fails here.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
INDEX = REPO / "docs" / "scripts.md"


def _tracked(*dirs: str) -> list[str]:
    try:
        out = subprocess.run(
            ["git", "-C", str(REPO), "ls-files", *dirs], capture_output=True, text=True, check=True
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("no git to list the tracked scripts")
    return [line for line in out.split() if line]


def _rows() -> list[str]:
    return [m.split()[0] for m in re.findall(r"^\| `([^`]+)`", INDEX.read_text(encoding="utf-8"), re.M)]


def _named(path: str, rows: list[str]) -> bool:
    return any(row == path or Path(row).name == Path(path).name for row in rows)


def test_every_script_has_a_row() -> None:
    rows = _rows()
    scripts = [
        p for p in _tracked("scripts", "backend/scripts")
        if re.search(r"\.(py|sh|mjs)$", p)
        and "/tests/" not in p
        and Path(p).name != "__init__.py"
    ]
    assert scripts, "no scripts found — the listing itself is broken"
    missing = sorted(p for p in scripts if not _named(p, rows))
    assert missing == [], f"docs/scripts.md has no row for {missing}"


def test_every_row_names_a_script_that_exists() -> None:
    names = {Path(p).name for p in _tracked("scripts", "backend/scripts", "landing/scripts", "frontend/scripts")}
    gone = sorted(row for row in _rows() if Path(row).name not in names)
    assert gone == [], f"docs/scripts.md describes scripts that do not exist: {gone}"
