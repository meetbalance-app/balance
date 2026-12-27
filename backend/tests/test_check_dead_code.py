"""The dead-code gate reads vulture the way its docstring says, and its allowlist carries reasons (#1560).

vulture does not run inside this suite (the preflight stage runs it through uvx); this holds the reading
around it: which findings fail, that an allowlist line needs a reason and fails once it excuses nothing,
that a STOP-path line names a guarded file, and that the preflight and CI both run the gate.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / ".claude" / "hooks"))

import check_dead_code as gate  # noqa: E402 — scripts/ goes on the path first
from guard_protected_paths import _RULES  # noqa: E402 — the hooks directory goes on the path first

REPORT = """\
app/services/x.py:10: unused function 'gone' (60% confidence)
app/services/x.py:20: unused method 'hook' (60% confidence)
app/schemas/y.py:5: unused variable 'field' (60% confidence)
app/models/z.py:7: unused attribute 'column' (60% confidence)
app/services/x.py:1: unused import 'os' (90% confidence)
app/services/x.py:30: unreachable code after 'return' (100% confidence)
"""


def _keys(findings: list[dict[str, str]]) -> set[str]:
    return {f"{f['path']}:{f['name']}" for f in findings}


def test_definitions_and_every_confident_finding_are_held_and_fields_are_not() -> None:
    findings = gate.parse_findings(REPORT)
    assert len(findings) == 6
    unexcused, stale = gate.judge(findings, {})
    assert _keys(unexcused) == {
        "app/services/x.py:gone",
        "app/services/x.py:hook",
        "app/services/x.py:os",
        "app/services/x.py:return",
    }
    assert stale == []


def test_an_allowlist_line_excuses_its_finding_and_fails_once_it_excuses_nothing() -> None:
    findings = gate.parse_findings(REPORT)
    entries = {"app/services/x.py:hook": "the framework calls it", "app/services/x.py:went": "gone since"}
    unexcused, stale = gate.judge(findings, entries)
    assert "app/services/x.py:hook" not in _keys(unexcused)
    assert stale == ["app/services/x.py:went"]


def test_a_line_without_a_reason_or_a_second_line_for_a_name_is_malformed() -> None:
    entries, malformed = gate.read_allowlist(
        "# a comment\n\napp/a.py:f  # called by b\napp/a.py:g\napp/a.py:f  # again\n"
    )
    assert entries == {"app/a.py:f": "called by b"}
    assert [line.strip() for line in malformed] == ["app/a.py:g", "app/a.py:f  # again"]


def test_the_allowlist_is_well_formed_and_names_files_that_exist() -> None:
    entries, malformed = gate.read_allowlist(gate.ALLOWLIST.read_text(encoding="utf-8"))
    assert malformed == []
    for key in entries:
        path = key.split(":", 1)[0]
        assert (REPO / "backend" / path).is_file(), key


def test_a_stop_path_line_names_a_guarded_file() -> None:
    entries, _ = gate.read_allowlist(gate.ALLOWLIST.read_text(encoding="utf-8"))
    for key, reason in entries.items():
        if reason.startswith("STOP path"):
            path = "backend/" + key.split(":", 1)[0]
            assert any(rule.search(path) for _label, rule in _RULES), key


def test_vulture_is_pinned_and_the_gate_runs_in_the_preflight_and_in_ci() -> None:
    assert re.fullmatch(r"vulture==\d+(\.\d+)+", gate.VULTURE)
    preflight = (REPO / "scripts" / "release_preflight.sh").read_text(encoding="utf-8")
    assert re.search(r'^\s*run_stage "[^"]+" python3 scripts/check_dead_code\.py$', preflight, re.MULTILINE)
    ci = (REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert re.search(r"^\s*run: python3 scripts/check_dead_code\.py$", ci, re.MULTILINE)
