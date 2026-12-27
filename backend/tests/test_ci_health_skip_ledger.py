"""The CI-health escape hatch leaves a trace.

``CI_HEALTH_SKIP=1`` lets a push through the pre-push CI-health gate. Until 2026-09-04 that skip
printed one warning and was gone: nothing on disk said it had happened, so a month later a used
escape hatch and a gate that never fired looked the same. Now every use appends one line — when,
who, branch, commit, reason — to a ledger, and ``--skips`` lists it. These tests pin that the
line is written, that it carries the reason, that a second use appends rather than overwrites,
and that the listing reads the same file.
"""

from __future__ import annotations

import importlib.util
import sys
from datetime import datetime
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
CHECK_SCRIPT = REPO_ROOT / "scripts" / "check_ci_health.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_ci_health_skip", CHECK_SCRIPT)
    assert spec and spec.loader, f"cannot load {CHECK_SCRIPT}"
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_ci_health_skip"] = module
    spec.loader.exec_module(module)
    return module


def test_skip_writes_one_ledger_line_with_the_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ledger = tmp_path / "skips.log"
    monkeypatch.setenv("CI_HEALTH_SKIP", "1")
    monkeypatch.setenv("CI_HEALTH_SKIP_LOG", str(ledger))
    monkeypatch.setenv("CI_HEALTH_SKIP_REASON", "pr-body.yml red on the old body; this push re-runs it")
    monkeypatch.setattr(sys, "argv", ["check_ci_health.py"])
    module = _load()

    assert module.main() == 0

    lines = ledger.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    when, who, branch, commit, reason = lines[0].split("\t")
    datetime.fromisoformat(when)  # an ISO timestamp, or this raises
    assert who and branch and commit, lines[0]
    assert reason == "pr-body.yml red on the old body; this push re-runs it"
    assert str(ledger) in capsys.readouterr().out  # the push output names where the trace went


def test_second_skip_appends_and_a_missing_reason_is_a_dash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ledger = tmp_path / "skips.log"
    monkeypatch.setenv("CI_HEALTH_SKIP", "1")
    monkeypatch.setenv("CI_HEALTH_SKIP_LOG", str(ledger))
    monkeypatch.delenv("CI_HEALTH_SKIP_REASON", raising=False)
    monkeypatch.setattr(sys, "argv", ["check_ci_health.py"])
    module = _load()

    assert module.main() == 0
    assert module.main() == 0

    lines = ledger.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert all(line.split("\t")[-1] == "-" for line in lines)


def test_skips_flag_lists_the_ledger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ledger = tmp_path / "skips.log"
    ledger.write_text("2026-09-04T14:50:00+00:00\troot\tlanding/x\tb23f53c1\tthe reason\n", encoding="utf-8")
    monkeypatch.delenv("CI_HEALTH_SKIP", raising=False)
    monkeypatch.setenv("CI_HEALTH_SKIP_LOG", str(ledger))
    monkeypatch.setattr(sys, "argv", ["check_ci_health.py", "--skips"])
    module = _load()

    assert module.main() == 0
    out = capsys.readouterr().out
    assert "1 recorded skip(s)" in out
    assert "b23f53c1 · the reason" in out


def test_skips_flag_without_a_ledger_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("CI_HEALTH_SKIP", raising=False)
    monkeypatch.setenv("CI_HEALTH_SKIP_LOG", str(tmp_path / "absent.log"))
    monkeypatch.setattr(sys, "argv", ["check_ci_health.py", "--skips"])
    module = _load()

    assert module.main() == 0
    assert "no recorded skips" in capsys.readouterr().out
