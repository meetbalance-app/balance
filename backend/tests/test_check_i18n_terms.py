"""`scripts/check_i18n_terms.py`: an exception reaches no further than its reason (#1995).

A phrase exception exempted the WHOLE value it appeared in, so the landing's "Automatische
ontdubbeling … maakt nooit dubbelingen" kept a retired word beside the phrase that excused
another one. And a key exception was a bare prefix: `settings.notifMatrix.testPush` exempted every
key that starts with those letters. The gate runs here over a planted word list, messages and
landing copy, and once over the real tree.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


def _gate():
    spec = importlib.util.spec_from_file_location("check_i18n_terms", REPO_ROOT / "scripts" / "check_i18n_terms.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _plant(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, nl: dict, landing_nl: str = "", keys: list[str] | None = None):
    gate = _gate()
    terms = {"concepts": {"duplicate": {"nl": {
        "word": "dubbele transactie",
        "retired": ["dubbelingen"],
        "except": {"keys": keys or [], "phrases": ["ontdubbel"]},
    }}}}
    (tmp_path / "terms.json").write_text(json.dumps(terms), encoding="utf-8")
    (tmp_path / "messages").mkdir()
    (tmp_path / "messages" / "nl.json").write_text(json.dumps(nl), encoding="utf-8")
    (tmp_path / "messages" / "de.json").write_text("{}", encoding="utf-8")
    copy = f"const nl: Copy = {{\n{landing_nl}\n}};\nconst de: Copy = {{\n}};\nexport const COPY = {{ nl, de }};\n"
    (tmp_path / "copy.ts").write_text(copy, encoding="utf-8")
    monkeypatch.setattr(gate, "TERMS", tmp_path / "terms.json")
    monkeypatch.setattr(gate, "MESSAGES", tmp_path / "messages")
    monkeypatch.setattr(gate, "LANDING_COPY", tmp_path / "copy.ts")
    return gate


def test_a_phrase_exempts_the_word_inside_it_not_the_rest_of_the_value(tmp_path, monkeypatch, capsys) -> None:
    gate = _plant(tmp_path, monkeypatch, {"feature": "Automatische ontdubbeling maakt nooit dubbelingen."})

    assert gate.main() == 1
    assert "nl · feature" in capsys.readouterr().err


def test_a_phrase_on_a_landing_line_exempts_only_itself(tmp_path, monkeypatch, capsys) -> None:
    line = "    { name: 'Automatische ontdubbeling', body: 'twee keer syncen maakt nooit dubbelingen.' },"
    gate = _plant(tmp_path, monkeypatch, {}, landing_nl=line)

    assert gate.main() == 1
    assert "landing/src/copy.ts" in capsys.readouterr().err


def test_the_word_inside_its_phrase_stays_exempt(tmp_path, monkeypatch) -> None:
    gate = _plant(tmp_path, monkeypatch, {"feature": "Ontdubbelingen draaien elke nacht."})

    assert gate.main() == 0


def test_a_key_exception_is_that_key_and_a_dot_makes_it_a_prefix(tmp_path, monkeypatch, capsys) -> None:
    value = "Nooit dubbelingen."
    gate = _plant(tmp_path, monkeypatch, {"push": {"test": value, "testSent": value}, "flow": {"a": value}},
                  keys=["push.test", "flow."])

    assert gate.main() == 1
    err = capsys.readouterr().err
    assert "nl · push.testSent" in err
    assert "nl · push.test:" not in err and "nl · flow.a" not in err


def test_the_real_word_list_holds() -> None:
    assert _gate().main() == 0
