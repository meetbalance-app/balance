"""Dependabot alerts and secret-scanning push protection stay on (#1379).

Both are repository settings, so no workflow run shows one switched off. The owner turned both on
on 24 September 2026, and ``_check_security_settings`` in ``scripts/check_ci_health.py`` keeps them
on. Reading them takes admin rights, which the daily cron's token never has: a token that cannot
see the settings must come out NOT RUN, never as a pass, and must not read the 404 that
``vulnerability-alerts`` gives it as "off", because that 404 means "off" and "not yours to see"
alike.
"""
from __future__ import annotations

import importlib.util
import inspect
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

CHECK_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_ci_health.py"
REPO_API = "repos/meetbalance-app/balance"
ALERTS_ON = (0, "", "")  # 204 No Content
ALERTS_OFF = (
    1,
    '{"message":"Vulnerability alerts are disabled."}',
    "gh: Vulnerability alerts are disabled. (HTTP 404)",
)


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_ci_health", CHECK_SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_ci_health"] = module
    spec.loader.exec_module(module)
    return module


def _repo(push: str | None) -> dict[str, object]:
    if push is None:
        return {"full_name": "meetbalance-app/balance"}  # what a token without admin read is shown
    return {"security_and_analysis": {"secret_scanning_push_protection": {"status": push}}}


def _run(
    monkeypatch: pytest.MonkeyPatch, repo: dict[str, object], alerts: tuple[int, str, str] | None
) -> ModuleType:
    module = _load()  # reads CI_HEALTH_SERVER at import

    def fake_gh(args: list[str], timeout: int = 0) -> tuple[int, str, str]:
        if args == ["api", REPO_API]:
            return (0, json.dumps(repo), "")
        if args == ["api", f"{REPO_API}/vulnerability-alerts"] and alerts is not None:
            return alerts
        raise AssertionError(f"unexpected gh call: {args}")

    monkeypatch.setattr(module, "_gh", fake_gh)
    module.fails.clear()
    module.warns.clear()
    module.notes.clear()
    module._check_security_settings()
    return module


def test_both_on_is_clean(monkeypatch: pytest.MonkeyPatch) -> None:
    ran = _run(monkeypatch, _repo("enabled"), ALERTS_ON)
    assert ran.fails == []
    assert ran.warns == []
    assert any("both ON" in note for note in ran.notes)


def test_push_protection_off_is_red(monkeypatch: pytest.MonkeyPatch) -> None:
    ran = _run(monkeypatch, _repo("disabled"), ALERTS_ON)
    assert any("push protection is disabled" in fail for fail in ran.fails)


def test_dependabot_alerts_off_is_red(monkeypatch: pytest.MonkeyPatch) -> None:
    ran = _run(monkeypatch, _repo("enabled"), ALERTS_OFF)
    assert any("Dependabot alerts are OFF" in fail for fail in ran.fails)


def test_a_token_that_cannot_see_them_is_not_a_pass(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CI_HEALTH_SERVER", raising=False)
    # alerts=None: the endpoint whose 404 is ambiguous must not even be asked.
    ran = _run(monkeypatch, _repo(None), alerts=None)
    assert ran.fails == []
    assert any("NOT RUN" in warn for warn in ran.warns)
    assert not any("both ON" in note for note in ran.notes)


def test_the_daily_sweep_notes_it_and_stays_green(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CI_HEALTH_SERVER", "1")
    ran = _run(monkeypatch, _repo(None), alerts=None)
    ran._finish_server_mode()
    assert ran.fails == []
    assert any("NOT RUN" in note for note in ran.notes)


def test_the_sweep_runs_it() -> None:
    assert "_check_security_settings" in inspect.getsource(_load().main)
