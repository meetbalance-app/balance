"""A required check must come from GitHub Actions, and the expected list matches the ruleset (#1372).

Ten of the sixteen required checks had no `integration_id`, so a commit status of that name from
any source — any token with `statuses: write` — satisfied the ruleset. And the cold-build ceiling
was required without being on `EXPECTED_REQUIRED_CHECKS`, so every sweep warned about it.
A ruleset that stops requiring signed commits fails (#1950). One required check since 6 November 2026.
"""
from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path
from types import ModuleType

import pytest

CHECK_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_ci_health.py"
ACTIONS = 15368


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_ci_health", CHECK_SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_ci_health"] = module
    spec.loader.exec_module(module)
    return module


def _run(
    monkeypatch: pytest.MonkeyPatch, checks: list[dict[str, object]], signed: bool = True
) -> ModuleType:
    module = _load()  # reads CI_HEALTH_SERVER at import
    rules: list[dict[str, object]] = [
        {"type": "required_status_checks", "parameters": {"required_status_checks": checks}}
    ]
    if signed:
        rules.append({"type": "required_signatures"})
    monkeypatch.setattr(module, "_gh", lambda args, timeout=0: (0, json.dumps(rules), ""))
    module.fails.clear()
    module.warns.clear()
    module.notes.clear()
    module._check_ruleset()
    return module


def test_every_expected_check_pinned_is_clean(monkeypatch: pytest.MonkeyPatch) -> None:
    module = _load()
    checks = [{"context": c, "integration_id": ACTIONS} for c in module.EXPECTED_REQUIRED_CHECKS]
    ran = _run(monkeypatch, checks)
    assert ran.fails == []
    assert ran.warns == []


def test_the_required_checks_are_fast_checks_jobs_under_their_own_names() -> None:
    # Since 6 November 2026 (the owner): fast.yml's two jobs, `fast check` and `secret scan`, read
    # from the workflow so a renamed job shows here instead of leaving every pull request waiting.
    fast = (CHECK_SCRIPT.parents[1] / ".github" / "workflows" / "fast.yml").read_text()
    assert re.findall(r"^    name: (.+)$", fast, re.M) == ["fast check", "secret scan"]
    expected = _load().EXPECTED_REQUIRED_CHECKS
    assert expected == frozenset({"fast check", "secret scan"})


def test_a_ruleset_without_signed_commits_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    # Back on since the commits a stop brings are signed (#2126): a ruleset that drops it fails.
    module = _load()
    checks = [{"context": c, "integration_id": ACTIONS} for c in module.EXPECTED_REQUIRED_CHECKS]
    ran = _run(monkeypatch, checks, signed=False)
    assert any("required_signatures" in f and "#2126" in f for f in ran.fails)
    signed = _run(monkeypatch, checks)
    assert signed.fails == []
    assert any("signed commits required" in n for n in signed.notes)


def _one_unpinned(module: ModuleType) -> list[dict[str, object]]:
    checks: list[dict[str, object]] = [
        {"context": c, "integration_id": ACTIONS} for c in sorted(module.EXPECTED_REQUIRED_CHECKS)
    ]
    checks[0] = {"context": checks[0]["context"], "integration_id": None}
    return checks


def test_a_check_without_a_source_fails_the_server_sweep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CI_HEALTH_SERVER", "1")
    checks = _one_unpinned(_load())
    ran = _run(monkeypatch, checks)
    assert any("no integration_id" in f and str(checks[0]["context"]) in f for f in ran.fails)


def test_a_check_without_a_source_only_warns_a_local_push(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CI_HEALTH_SERVER", raising=False)
    checks = _one_unpinned(_load())
    ran = _run(monkeypatch, checks)
    assert ran.fails == []
    assert any("no integration_id" in w for w in ran.warns)
