"""`scripts/check_fixed_zone.py` refuses a new fixed timezone in code (#1799).

The gate's own `findings()` and `main()` run here over planted files in a temporary tree, with the
file list the test sets, never a re-implementation of its rules; and once over the real tree, which
must be clean.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


def _gate():
    spec = importlib.util.spec_from_file_location("check_fixed_zone", REPO / "scripts" / "check_fixed_zone.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def plant(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    gate = _gate()
    monkeypatch.setattr(gate, "REPO_ROOT", tmp_path)
    planted: list[str] = []
    monkeypatch.setattr(gate, "_files", lambda: sorted(p for p in planted if not gate._is_test(p)))

    def _plant(path: str, text: str) -> None:
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        planted.append(path)

    return gate, _plant


def test_the_real_tree_is_clean() -> None:
    assert _gate().main([]) == 0


def test_a_new_amsterdam_literal_in_the_backend_is_refused(plant) -> None:
    gate, put = plant
    put("backend/app/services/new.py", 'ZONE = "Europe/Amsterdam"\n')
    refused, _ = gate.findings()
    assert refused == ['backend/app/services/new.py:1: ZONE = "Europe/Amsterdam"']
    assert gate.main([]) == 1


def test_a_zone_built_from_any_literal_in_the_backend_is_refused(plant) -> None:
    gate, put = plant
    put("backend/app/core/clock.py", 'from zoneinfo import ZoneInfo\nTZ = ZoneInfo("Europe/Berlin")\n')
    refused, _ = gate.findings()
    assert refused == ['backend/app/core/clock.py:2: TZ = ZoneInfo("Europe/Berlin")']


def test_a_literal_in_the_frontend_is_refused_in_any_quote(plant) -> None:
    gate, put = plant
    put("frontend/src/lib/clock.ts", "const zone = 'Europe/Amsterdam';\nconst b = `Europe/Amsterdam`;\n")
    refused, _ = gate.findings()
    assert len(refused) == 2


def test_the_listed_places_the_tests_and_prose_pass(plant) -> None:
    gate, put = plant
    put("backend/app/core/config.py", 'INSTALLATION_TIMEZONE: str = "Europe/Amsterdam"\n')
    put("frontend/src/lib/installation-region.ts", 'timeZone: "Europe/Amsterdam",\n')
    put("backend/tests/test_clock.py", 'ZONE = "Europe/Amsterdam"\n')
    put("frontend/src/lib/clock.test.ts", 'const zone = "Europe/Amsterdam";\n')
    put("backend/app/services/prose.py", "# a sync at 00:30 in Europe/Amsterdam is the day before in UTC\n")
    refused, allowed = gate.findings()
    assert refused == []
    assert [line.split(":", 1)[0] for line in allowed] == [
        "backend/app/core/config.py",
        "frontend/src/lib/installation-region.ts",
    ]
    assert gate.main([]) == 0
