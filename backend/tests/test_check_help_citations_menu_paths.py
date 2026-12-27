"""`scripts/check_help_citations.py` reads a Settings path step by step against the menu (#1905).

The gate held each segment of a bold `**Settings → X**` to "a string somewhere in the app", so a
path naming a menu item that is not there passed whenever the same words stood anywhere else, and a
path outside bold was not read at all. Now every `Settings → …` path in the help, bold or not, is
read against the menu its reader sees, in the page's own language: the settings register
(`frontend/src/components/settings/registry.ts`, a group then one of its topics, or a topic) on a
larger screen, and the phone's own settings tree (`mobile-settings.tsx`) in a section or paragraph
about a phone. The steps after the menu item are the page's own labels, which the string check
still reads.

The help as it stood was red on two paths: `Settings → Sync`, a menu item renamed since, and
`Settings → Filing, on both` in a phone section, where the phone named that screen otherwise.

ONE NAME PER PAGE (the owner's decision of 2 October 2026): a phone row that opens a topic of the
register now carries that topic's title, so the phone's tree is read with the register's names for
those rows, and a path that names an old phone label ("Categorization engine" for Filing) is no
item of either menu. The rows with no topic (Bank connections, Manual accounts, Envelopes) keep
their names, and remain the only phone items the register lacks.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


def _gate():
    spec = importlib.util.spec_from_file_location(
        "check_help_citations_menu", REPO / "scripts" / "check_help_citations.py"
    )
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
    monkeypatch.setattr(gate, "HELP_DIR", folder)
    monkeypatch.setattr(sys, "argv", ["check_help_citations.py"])
    return gate, folder


def _page(folder: Path, text: str, name: str = "page.md") -> None:
    (folder / name).write_text(text, encoding="utf-8")


def test_the_help_names_only_menu_items_that_exist(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The real help, in every language it has, against the real menus."""
    gate = _gate()
    monkeypatch.setattr(sys, "argv", ["check_help_citations.py"])
    code = gate.main()
    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert "menu path(s)" in captured.out


@pytest.mark.parametrize(
    "line",
    [
        "Open **Settings → Filing**.",
        "Under Settings → Reverse proxy you see the list.",
        "Open **Settings → How Balance reads my spending → Shops**.",
        "Open **Settings → System → Exchange rates**.",
    ],
)
def test_a_path_through_the_register_is_green(tree, line: str) -> None:
    gate, folder = tree
    _page(folder, f"# Page\n\n{line}\n")
    assert gate.main() == 0


@pytest.mark.parametrize(
    ("line", "named"),
    [
        # Renamed since: the topic is Sync & matching. Outside bold, which was never read.
        ("The button stood under Settings → Sync until September.", "Sync until September"),
        # A phone's label on a larger screen: the register has no such topic.
        ("Open **Settings → Manual accounts**.", "Manual accounts"),
        # A topic under a group it is not in.
        ("Open **Settings → Who can get in → Shops**.", "Who can get in → Shops"),
    ],
)
def test_a_path_the_register_does_not_have_is_named(
    tree, capsys: pytest.CaptureFixture[str], line: str, named: str
) -> None:
    gate, folder = tree
    _page(folder, f"# Page\n\n{line}\n")
    assert gate.main() == 1
    err = capsys.readouterr().err
    assert "docs/help/page.md:3  (menu path)" in err
    assert named in err


def test_a_phone_section_reads_the_phones_own_tree(tree, capsys: pytest.CaptureFixture[str]) -> None:
    gate, folder = tree
    _page(
        folder,
        "# Page\n\n## On a phone\n\n**Settings → Manual accounts** lists them.\n\n"
        "**Re-sort** lives under **Settings → Filing**, on both.\n\n"
        "## Elsewhere\n\nA phone has no pill: **Settings → Categorization engine** carries it.\n",
    )
    assert gate.main() == 1
    err = capsys.readouterr().err
    # Filing is the page's one name on both screens (#1905); Categorization engine was the phone's
    # second name for it, and no menu has it now.
    assert "docs/help/page.md:11  (menu path)" in err
    assert "page.md:5  (menu path)" not in err
    assert "page.md:7  (menu path)" not in err


@pytest.mark.parametrize(
    ("line", "named"),
    [
        ("On a phone it sits under **Settings → Categorization engine**.", "Categorization engine"),
        ("On a phone the names are under **Settings → Shops & services**.", "Shops & services"),
        ("On a phone it shows under **Settings → AI memory**.", "AI memory"),
        ("On a phone the channels are under **Settings → Notifications**.", "Notifications"),
    ],
)
def test_a_phone_path_that_names_an_old_phone_label_is_named(
    tree, capsys: pytest.CaptureFixture[str], line: str, named: str
) -> None:
    gate, folder = tree
    _page(folder, f"# Page\n\n{line}\n")
    assert gate.main() == 1
    err = capsys.readouterr().err
    assert "docs/help/page.md:3  (menu path)" in err
    assert f"{named} — no item of the phone's settings" in err


@pytest.mark.parametrize(
    "line",
    [
        "On a phone, **Settings → Filing** carries a **Categorize** button.",
        "On a phone, **Settings → Shops** lists the names.",
        "On a phone, **Settings → Assistant** shows what it keeps.",
        "On a phone, **Settings → Notification channels** is the channels alone.",
        "On a phone, **Settings → Bank connections** lists one row per connection.",
    ],
)
def test_a_phone_path_by_the_registers_name_is_green(tree, line: str) -> None:
    gate, folder = tree
    _page(folder, f"# Page\n\n{line}\n")
    assert gate.main() == 0


@pytest.mark.parametrize("locale", ["en", "nl", "de"])
def test_a_page_has_one_name_on_both_menus(locale: str) -> None:
    """The phone's items the register lacks are exactly its three rows with no topic, by name."""
    gate = _gate()
    messages = gate.EN_JSON.parent / f"{locale}.json"
    phone, larger = gate.phone_menu(messages), gate.register_menu(messages)
    own = {
        gate._label(f"mobile.set.{row}", json.loads(messages.read_text(encoding="utf-8")), {})
        for row in ("banks", "manual", "env")
    }
    assert phone.items - larger.items == own


def test_a_german_page_reads_the_german_menus(tree, capsys: pytest.CaptureFixture[str]) -> None:
    gate, folder = tree
    _page(
        folder / "de",
        "# Seite\n\nÖffne **Einstellungen → Ablage**.\n\nÖffne **Einstellungen → Filing**.\n\n"
        "## Auf dem Handy\n\n**Einstellungen → Umschläge** zeigt sie.\n\n"
        "## Anderswo\n\n**Einstellungen → Umschläge** zeigt sie.\n",
    )
    assert gate.main() == 1
    err = capsys.readouterr().err
    assert "docs/help/de/page.md:5  (menu path)" in err
    assert "docs/help/de/page.md:13  (menu path)" in err
    assert "de/page.md:3  (menu path)" not in err
    assert "de/page.md:9  (menu path)" not in err


def test_a_german_phone_section_reads_the_registers_names(tree, capsys: pytest.CaptureFixture[str]) -> None:
    gate, folder = tree
    _page(
        folder / "de",
        "# Seite\n\n## Auf dem Handy\n\n**Einstellungen → Ablage** trägt den Knopf.\n\n"
        "**Einstellungen → Kategorisierungs-Engine** trägt den Knopf.\n\n"
        "**Einstellungen → Läden & Dienste** listet die Namen.\n",
    )
    assert gate.main() == 1
    err = capsys.readouterr().err
    assert "docs/help/de/page.md:7  (menu path)" in err
    assert "docs/help/de/page.md:9  (menu path)" in err
    assert "de/page.md:5  (menu path)" not in err


def test_an_empty_menu_is_refused_rather_than_read(tree, monkeypatch: pytest.MonkeyPatch) -> None:
    """THE INSTRUMENT FIRST: a register the reader no longer parses would pass every path."""
    gate, folder = tree
    _page(folder, "# Page\n\nOpen **Settings → Filing**.\n")
    monkeypatch.setattr(gate, "REGISTRY", folder / "missing.ts")
    with pytest.raises(SystemExit):
        gate.main()


def test_a_phone_tree_without_its_topics_is_refused_rather_than_read(
    tree, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A row the reader cannot tie to its topic would be held to a key that is gone (#1905)."""
    gate, folder = tree
    _page(folder, "# Page\n\nOn a phone, **Settings → Filing**.\n")
    screen = folder / "mobile-settings.tsx"
    screen.write_text(
        gate.PHONE_SETTINGS.read_text(encoding="utf-8").replace("const VIEW_TOPIC", "const VIEW_TOPICS"),
        encoding="utf-8",
    )
    monkeypatch.setattr(gate, "PHONE_SETTINGS", screen)
    with pytest.raises(SystemExit, match="VIEW_TOPIC"):
        gate.main()
