"""`scripts/check_help_citations.py`: a translated help page quotes the labels its own reader sees (#496).

The gate's own `main()` runs here over a temporary help tree (one English page and its German
translation) against the real `en.json`, `de.json` and backend. The German page is held against
`de.json`: the German label passes, the English label fails and the German file is named, and a
path starts at `Einstellungen`, the German name of the Settings screen, not at `Settings`.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]

#: Checked against the real dictionaries on 25 September 2026: `Filing` and `Link account` are in
#: en.json and in no de.json string; `Ablage` and `Konto verknüpfen` are their German strings.
ENGLISH = "# Setting up\n\nOpen **Settings → Filing**.\n\n> Link account\n"


def _gate():
    spec = importlib.util.spec_from_file_location("check_help_citations", REPO / "scripts" / "check_help_citations.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    gate = _gate()
    folder = tmp_path / "docs" / "help"
    (folder / "de").mkdir(parents=True)
    (folder / "getting-started.md").write_text(ENGLISH, encoding="utf-8")
    monkeypatch.setattr(gate, "HELP_DIR", folder)
    monkeypatch.setattr(sys, "argv", ["check_help_citations.py"])
    return gate, folder


def test_a_german_page_quoting_the_german_screen_is_green(tree, capsys: pytest.CaptureFixture[str]) -> None:
    gate, folder = tree
    (folder / "de" / "getting-started.md").write_text(
        "# Einrichten\n\nÖffne **Einstellungen → Ablage**.\n\n> Konto verknüpfen\n", encoding="utf-8"
    )
    assert gate.main() == 0
    assert "over 2 language(s) of help" in capsys.readouterr().out


def test_a_german_page_quoting_the_english_screen_is_named(tree, capsys: pytest.CaptureFixture[str]) -> None:
    gate, folder = tree
    (folder / "de" / "getting-started.md").write_text(
        "# Einrichten\n\nÖffne **Einstellungen → Filing**.\n\n> Link account\n", encoding="utf-8"
    )
    assert gate.main() == 1
    err = capsys.readouterr().err
    assert "docs/help/de/getting-started.md:3  (navigation segment)" in err
    assert "docs/help/de/getting-started.md:5  (quoted line)" in err
    assert "docs/help/getting-started.md:" not in err, "the English page quotes the English screen and passes"


def test_a_german_path_starts_at_einstellungen_not_at_settings(tree, capsys: pytest.CaptureFixture[str]) -> None:
    gate, folder = tree
    (folder / "de" / "getting-started.md").write_text(
        "# Einrichten\n\nÖffne **Settings → Ablage**.\n", encoding="utf-8"
    )
    assert gate.main() == 1
    assert "docs/help/de/getting-started.md:3  (navigation segment)" in capsys.readouterr().err
