"""`scripts/check_help_button_names.py`: a button the help tells you to press is in `en.json` (#1315),
and a translated page's button is in its own language's file (#1594).

The gate's own `main()` runs here against a temporary help tree and a temporary `en.json`, never a
re-implementation of its reading: the defect class this repo keeps finding is a test that agrees
with a copy of the logic. Half the cases demand SILENCE. Most bold in the help is the writer's own
emphasis, and a gate that names correct prose manufactures work its reader learns to skip.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]

LABELS = {
    "governance": {"resort": "Re-sort", "restoreAll": "Restore all {count}"},
    "selection": {"onlyThis": "Only this row"},
    "palette": {"pair": "{card} {action}"},
}


def _gate():
    spec = importlib.util.spec_from_file_location(
        "check_help_button_names", REPO / "scripts" / "check_help_button_names.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def help_page(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Run the gate over one page, beside a page whose one button exists."""
    gate = _gate()
    help_dir = tmp_path / "docs" / "help"
    help_dir.mkdir(parents=True)
    en_json = tmp_path / "en.json"
    en_json.write_text(json.dumps(LABELS), encoding="utf-8")
    (help_dir / "base.md").write_text("Press **Re-sort** to file everything again.\n", encoding="utf-8")
    monkeypatch.setattr(gate, "HELP_DIR", help_dir)
    monkeypatch.setattr(gate, "EN_JSON", en_json)

    def run(text: str) -> int:
        (help_dir / "page.md").write_text(text, encoding="utf-8")
        return gate.main([])

    return run


@pytest.mark.parametrize(
    "text",
    [
        "Press **Remember this** to keep it.",
        "When **Remember this** is ticked, the rows teach.",
        "The **Remember this** button keeps the choice.",
        "You find **Remember this** in its row menu.",
        "The rows teach once you press\n**Remember this**.",
        "The **Remember this** tile counts the months.",
    ],
    ids=["verb before", "ticked after", "button after", "row menu after", "verb on the line above", "tile after"],
)
def test_a_button_the_app_does_not_have_is_named(
    help_page, capsys: pytest.CaptureFixture[str], text: str
) -> None:
    assert help_page(text) == 1
    err = capsys.readouterr().err
    assert "docs/help/page.md:" in err
    assert "**Remember this**" in err
    assert "base.md" not in err, "only the page with the missing button is named"


def test_a_button_the_app_has_is_green(help_page, capsys: pytest.CaptureFixture[str]) -> None:
    assert help_page("Then press **Re-sort** once more.\n") == 0
    assert "2 button name(s)" in capsys.readouterr().out


@pytest.mark.parametrize(
    "text",
    [
        "**A snapshot, every day.** Balance keeps one.\n\n**The newest snapshot** is the one it restores.",
        "Press **Ctrl+K**, or press **⌘K**; press **Esc** to close it.",
        "Press **Settings → Nowhere** to see it.",
        "There used to be a *Close September* button here.",
    ],
    ids=["prose in bold", "keys", "a settings path", "a gone button in italics"],
)
def test_what_is_not_a_button_name_is_not_read(
    help_page, capsys: pytest.CaptureFixture[str], text: str
) -> None:
    assert help_page(text) == 0
    assert "1 button name(s)" in capsys.readouterr().out, "only base.md's Re-sort was read"


def test_case_quotes_a_full_stop_and_a_line_break_do_not_hide_a_label(help_page) -> None:
    assert help_page("Choose **“Only This Row.”** for one, or press **Only this\nrow** again.") == 0


def test_a_filled_in_template_is_the_label_it_came_from(help_page) -> None:
    assert help_page("The block ends in a **Restore all 3** button; press **Restore all** to do it.") == 0


def test_a_template_of_placeholders_alone_accepts_nothing(
    help_page, capsys: pytest.CaptureFixture[str]
) -> None:
    # `{card} {action}` reads as "any two words" — the trap `check_help_citations.py` fell into.
    assert help_page("Press **Sync and matching** to run it.") == 1
    assert "**Sync and matching**" in capsys.readouterr().err


@pytest.fixture
def german_page(help_page, tmp_path: Path):
    """The same run, with a German page and a `de.json` beside the English ones."""
    (tmp_path / "de.json").write_text(json.dumps({"governance": {"resort": "Neu sortieren"}}), encoding="utf-8")
    (tmp_path / "docs" / "help" / "de").mkdir()

    def run(text: str) -> int:
        (tmp_path / "docs" / "help" / "de" / "page.md").write_text(text, encoding="utf-8")
        return help_page("Nothing to press here.\n")

    return run


@pytest.mark.parametrize(
    "text",
    [
        "Drück auf **Gibtsnicht**, dann ist es erledigt.",
        "Die Schaltfläche **Gibtsnicht** ordnet alles neu.",
        "Drück auf **Re-sort**, dann ist es erledigt.",
    ],
    ids=["verb before", "noun before", "the english label on a german page"],
)
def test_a_german_page_is_held_to_de_json(german_page, capsys: pytest.CaptureFixture[str], text: str) -> None:
    # #1594: the German pages were read by nothing, and the English words for "press" never occur there.
    assert german_page(text) == 1
    assert "docs/help/de/page.md:1" in capsys.readouterr().err


def test_a_german_button_the_app_has_is_green(german_page, capsys: pytest.CaptureFixture[str]) -> None:
    assert german_page("Drück auf **Neu sortieren**, dann ist es erledigt.") == 0
    assert "(en 1, de 1)" in capsys.readouterr().out


def test_a_help_with_no_button_name_at_all_fails(
    help_page, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "docs" / "help" / "base.md").unlink()
    assert help_page("Nothing here is pressed. **Nor is this.**") == 1
    assert "no button name was read" in capsys.readouterr().err


def test_the_phone_tiles_of_safe_to_spend_are_read_and_exist() -> None:
    # #1837: the help called the runway tile "Buffer" while the app shows `safeToSpend.runwayLabel`,
    # and no gate read the sentence. Naming it as a tile puts it in reach of this one.
    gate = _gate()
    page = (REPO / "docs" / "help" / "safe-to-spend.md").read_text(encoding="utf-8")
    labels = json.loads(gate.EN_JSON.read_text(encoding="utf-8"))["safeToSpend"]
    names = [name for _, name in gate.control_names(page)]
    assert labels["runwayLabel"] in names
    assert labels["buffer"] in names
    exact, templates = gate.app_labels()
    assert all(gate.exists(name, exact, templates) for name in names)
