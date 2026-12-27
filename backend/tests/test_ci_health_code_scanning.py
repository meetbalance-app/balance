"""What CodeQL finds is read, not assumed (#1617).

The required ``Analyze (…)`` checks succeed whatever CodeQL finds; they prove the analysis ran.
``scripts/check_ci_health.py`` still called CodeQL "a fully enforced gate", and a high alert merged
through both checks with #1326. ``_check_code_scanning`` reads the open alerts instead: a high or
critical one warns on a local push and fails the daily sweep, a lower one is not its business,
and a token that cannot read the alerts is NOT RUN, never a pass.
"""

from __future__ import annotations

import importlib.util
import inspect
import json
import re
import sys
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
CHECK_SCRIPT = REPO_ROOT / "scripts" / "check_ci_health.py"
SWEEP = REPO_ROOT / ".github" / "workflows" / "ci-health.yml"
ALERTS_API = "repos/meetbalance-app/balance/code-scanning/alerts?state=open&per_page=100"
NO_READ = (1, "", "gh: Resource not accessible by integration (HTTP 403)")


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_ci_health", CHECK_SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_ci_health"] = module
    spec.loader.exec_module(module)
    return module


def _alert(level: str | None, rule: str, path: str, line: int) -> dict[str, object]:
    return {
        "rule": {"id": rule, "severity": "error", "security_severity_level": level},
        "most_recent_instance": {"location": {"path": path, "start_line": line}},
    }


HIGH = _alert("high", "py/weak-sensitive-data-hashing", "backend/app/services/example.py", 70)
CRITICAL = _alert("critical", "py/sql-injection", "backend/app/services/other.py", 12)
LOWER = (
    _alert("medium", "py/clear-text-logging", "backend/app/services/other.py", 3),
    _alert(None, "py/unused-import", "backend/app/services/other.py", 1),
)


def _answer(*alerts: dict[str, object]) -> tuple[int, str, str]:
    return (0, json.dumps(list(alerts)), "")


def _run(
    monkeypatch: pytest.MonkeyPatch, answer: tuple[int, str, str], *, server: bool
) -> ModuleType:
    if server:
        monkeypatch.setenv("CI_HEALTH_SERVER", "1")
    else:
        monkeypatch.delenv("CI_HEALTH_SERVER", raising=False)
    module = _load()  # reads CI_HEALTH_SERVER at import

    def fake_gh(args: list[str], timeout: int = 0) -> tuple[int, str, str]:
        if args == ["api", ALERTS_API]:
            return answer
        raise AssertionError(f"unexpected gh call: {args}")

    monkeypatch.setattr(module, "_gh", fake_gh)
    module.fails.clear()
    module.warns.clear()
    module.notes.clear()
    module._check_code_scanning()
    module._finish_server_mode()
    return module


def test_an_open_high_alert_warns_a_local_push(monkeypatch: pytest.MonkeyPatch) -> None:
    ran = _run(monkeypatch, _answer(HIGH, *LOWER), server=False)
    assert ran.fails == []
    assert len(ran.warns) == 1
    assert "1 open high/critical alert(s)" in ran.warns[0]
    assert "py/weak-sensitive-data-hashing at backend/app/services/example.py:70" in ran.warns[0]


def test_an_open_high_or_critical_alert_fails_the_daily_sweep(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ran = _run(monkeypatch, _answer(HIGH, CRITICAL, *LOWER), server=True)
    assert len(ran.fails) == 1
    assert "2 open high/critical alert(s)" in ran.fails[0]


def test_lower_alerts_are_not_this_check(monkeypatch: pytest.MonkeyPatch) -> None:
    ran = _run(monkeypatch, _answer(*LOWER), server=True)
    assert ran.fails == []
    assert ran.warns == []
    assert any("no open high or critical alert" in note for note in ran.notes)


def test_a_token_that_cannot_read_the_alerts_is_not_a_pass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ran = _run(monkeypatch, NO_READ, server=False)
    assert ran.fails == []
    assert any("NOT RUN" in warn for warn in ran.warns)
    assert not any("no open high" in note for note in ran.notes)


def test_the_daily_sweep_that_cannot_read_them_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    ran = _run(monkeypatch, NO_READ, server=True)
    assert any("could not complete every check" in fail for fail in ran.fails)


def test_the_sweep_runs_it() -> None:
    assert "_check_code_scanning" in inspect.getsource(_load().main)


def test_the_sweep_token_may_read_the_alerts() -> None:
    # Without it the daily run could only answer NOT RUN, which it counts as a failed sweep.
    text = SWEEP.read_text(encoding="utf-8")
    block = re.search(r"^permissions:\n((?:[ \t]+.*\n|\n)+)", text, re.M)
    assert block is not None
    assert re.search(r"^[ \t]+security-events:[ \t]*read\b", block.group(1), re.M)
