"""`scripts/check_help_links.py`: a translated help page carries exactly its English page's anchors (#496).

A link into the help names an anchor and not a language, and a German reader is shown the German
page, so a German heading that lost its English id sends that link to the top of the page. The
gate's own `check()` runs here over the real corpus with a German overlay written beside a copy of
it, never over a re-implementation of the rule. Three cases: the same ids → 0 and the page counted;
an English id missing → 1 naming the file and the id; a heading left on its German slug → 1 naming
that id.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


def _gate():
    spec = importlib.util.spec_from_file_location("check_help_links", REPO / "scripts" / "check_help_links.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def german(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """(the gate, the English `errors` page's headings, a writer for a German `errors`)."""
    gate = _gate()
    shutil.copy(gate.CONTENT, tmp_path / "content.json")
    monkeypatch.setattr(gate, "CONTENT", tmp_path / "content.json")
    pages = json.loads(gate.CONTENT.read_text(encoding="utf-8"))["pages"]
    headings = next(page for page in pages if page["id"] == "errors")["headings"]

    def write(german_headings: list[dict[str, object]]) -> None:
        page = {
            "id": "errors",
            "title": "Fehler",
            "summary": "",
            "keywords": "",
            "headings": german_headings,
            "blocks": [],
            "plain": "fehler",
        }
        overlay = {"generatedBy": "frontend/scripts/gen-help.mjs", "locale": "de", "pages": [page]}
        (tmp_path / "content.de.json").write_text(json.dumps(overlay), encoding="utf-8")

    return gate, headings, write


def test_a_translation_with_every_english_anchor_is_green(german, capsys: pytest.CaptureFixture[str]) -> None:
    gate, headings, write = german
    write(headings)
    assert gate.check() == 0
    assert "1 translated page(s) carry every anchor of their English page" in capsys.readouterr().out


def test_an_english_anchor_missing_from_the_translation_is_named(german, capsys: pytest.CaptureFixture[str]) -> None:
    gate, headings, write = german
    dropped = next(heading for heading in headings if str(heading["id"]).startswith("sync-"))
    write([heading for heading in headings if heading is not dropped])
    assert gate.check() == 1
    assert f"docs/help/de/errors.md  lacks #{dropped['id']}" in capsys.readouterr().out


def test_a_heading_left_on_its_german_slug_is_named(german, capsys: pytest.CaptureFixture[str]) -> None:
    gate, headings, write = german
    write([*headings, {"id": "was-tun", "text": "Was tun", "level": 2}])
    assert gate.check() == 1
    assert "docs/help/de/errors.md  has #was-tun" in capsys.readouterr().out
