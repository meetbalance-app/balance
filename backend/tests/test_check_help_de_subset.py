"""`scripts/check_help_de_subset.py`: seven German day-one pages, each a translation and not a copy or a stub (#496).

The gate's own `main()` runs here against a temporary help tree, never a re-implementation of its
rules: the defect class this repo keeps finding is a test that agrees with a copy of the logic.
Four cases: all seven present and German → 0; one removed → 1 naming that path; one that is a
byte-copy of its English source → 1 naming it as a copy; one that is English under a German name
→ 1 naming the density. And the token set's basis is re-measured on the real corpus, so the
margin the docstring claims cannot go stale silently.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]

GERMAN = (
    "Balance ist ein Haushaltsbuch, das deine Konten über die Bank-Anbindung liest und jede Zahlung "
    "in eine Kategorie legt. Du siehst, was im Monat reinkommt und rausgeht, und die Übersicht zeigt "
    "dir, wie viel noch frei ist. Nichts wird verkauft und nichts verlässt den Server ohne dich. "
) * 12


def _gate():
    spec = importlib.util.spec_from_file_location("check_help_de_subset", REPO / "scripts" / "check_help_de_subset.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    gate = _gate()
    help_dir = tmp_path / "docs" / "help"
    (help_dir / "de").mkdir(parents=True)
    english = ("This page explains what Balance does with your accounts and why the figures move. " * 20)
    for page in gate.DAY_ONE:
        (help_dir / f"{page}.md").write_text(english, encoding="utf-8")
        (help_dir / "de" / f"{page}.md").write_text(GERMAN, encoding="utf-8")
    monkeypatch.setattr(gate, "REPO", tmp_path)
    monkeypatch.setattr(gate, "HELP", help_dir)
    monkeypatch.setattr(gate, "HELP_DE", help_dir / "de")
    return gate, help_dir


def test_all_seven_present_and_german_is_green(tree, capsys: pytest.CaptureFixture[str]) -> None:
    gate, _ = tree
    assert gate.main([]) == 0
    assert "OK — 7 day-one pages" in capsys.readouterr().out


def test_a_removed_page_is_named(tree, capsys: pytest.CaptureFixture[str]) -> None:
    gate, help_dir = tree
    (help_dir / "de" / "importing.md").unlink()
    assert gate.main([]) == 1
    out = capsys.readouterr().out
    assert "docs/help/de/importing.md: missing" in out
    assert "banks-and-consent.md" not in out, "only the missing page is named"


def test_a_copy_of_the_english_source_is_named(tree, capsys: pytest.CaptureFixture[str]) -> None:
    gate, help_dir = tree
    (help_dir / "de" / "security.md").write_bytes((help_dir / "security.md").read_bytes())
    assert gate.main([]) == 1
    out = capsys.readouterr().out
    assert "de/security.md: byte-identical" in out
    assert "de/security.md: German function-word density" in out, "a copy fails the density floor too, and both are said"


def test_english_under_a_german_name_fails_the_density_floor(tree, capsys: pytest.CaptureFixture[str]) -> None:
    gate, help_dir = tree
    (help_dir / "de" / "errors.md").write_text(
        "When Balance shows an error it names the code and what to do next; this page lists them all. " * 20,
        encoding="utf-8",
    )
    assert gate.main([]) == 1
    assert "de/errors.md: German function-word density" in capsys.readouterr().out


def test_a_stub_fails_the_word_floor(tree, capsys: pytest.CaptureFixture[str]) -> None:
    gate, help_dir = tree
    (help_dir / "de" / "getting-started.md").write_text("Kommt noch — wird übersetzt.", encoding="utf-8")
    assert gate.main([]) == 1
    assert "de/getting-started.md: 4 words against" in capsys.readouterr().out


def test_the_token_set_never_fires_on_the_english_corpus_and_always_on_german_ui_text() -> None:
    gate = _gate()
    total = hits = 0
    for page in (REPO / "docs" / "help").glob("*.md"):
        words = gate._words(page.read_text(encoding="utf-8"))
        total += len(words)
        hits += sum(1 for w in words if w.lower() in gate.GERMAN_TOKENS)
    assert hits == 0, f"{hits} German-token hit(s) in {total} English help words — the set has an English word in it"
    import json

    de = json.loads((REPO / "frontend" / "src" / "lib" / "i18n" / "messages" / "de.json").read_text(encoding="utf-8"))

    def strings(node):
        if isinstance(node, dict):
            for value in node.values():
                yield from strings(value)
        elif isinstance(node, str):
            yield node

    densities = [gate._density(s) for s in strings(de) if len(gate._words(s)) >= 15]
    assert densities and min(densities) >= gate.MIN_DENSITY, "a real German string sits under the floor"
