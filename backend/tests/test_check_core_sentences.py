"""`scripts/check_core_sentences.py`: every place that says what Balance is agrees with one source (#1821).

The gate's own `main()` runs here, against the tree and against a copy of the files it reads with
one place changed — never a re-implementation of its rules. The GitHub half is driven with the
`gh` call replaced, so no test reaches the network.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


def _load():
    spec = importlib.util.spec_from_file_location("check_core_sentences", REPO / "scripts" / "check_core_sentences.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def gate():
    return _load()


@pytest.fixture
def tree(tmp_path: Path, gate) -> Path:
    """A copy of every file the gate reads, and nothing else."""
    for rel in gate.FILES:
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO / rel, target)
    return tmp_path


def _source(root: Path) -> dict[str, str]:
    return json.loads((root / "frontend/src/lib/i18n/messages/en.json").read_text(encoding="utf-8"))["about"]


def test_every_place_in_the_tree_agrees(gate, capsys) -> None:
    assert gate.main([]) == 0, capsys.readouterr().err


def test_the_source_is_the_english_dictionary(gate) -> None:
    about = _source(REPO)
    assert about["benefit"] == "See what's left before you spend it."
    assert about["whatItIs"].startswith("Balance brings your checking, savings and credit cards together")
    assert about["forWhom"]


def test_what_it_is_says_balance_asks_where_it_cannot_be_sure(gate) -> None:
    # The owner's decision of 4 October 2026 (#2003): Balance files a row on its own only where it
    # can trust the answer and asks about the rest (ADR-0026), so it does not sort "every" one.
    assert "sorts your transactions and asks about the ones it can't be sure of," in _source(REPO)["whatItIs"]


def test_the_copy_holds_every_file_the_gate_reads(gate, tree, capsys) -> None:
    assert gate.main(["--root", str(tree)]) == 0, capsys.readouterr().err


@pytest.mark.parametrize(
    ("rel", "old", "new"),
    [
        ("README.md", "### See what's left before you spend it.", "### Know where you stand."),
        ("frontend/public/manifest.webmanifest", "sorts your transactions and asks", "sorts every transaction and asks"),
        ("landing/index.html", '<meta name="description" content="Balance brings', '<meta name="description" content="Balance gathers'),
        ("landing/src/copy.ts", "before you spend it.',\n    sub: \"Balance brings your checking", "before you spend them.',\n    sub: \"Balance brings your checking"),
        ("landing/nl/index.html", "<title>Balance — Weet waar je staat", "<title>Balance — Zie waar je staat"),
        ("backend/pyproject.toml", 'description = "Balance brings', 'description = "Balance, a dashboard that brings'),
        ("docs/help/what-balance-does.md", "\nBalance brings your checking", "\nBalance gathers your checking"),
    ],
)
def test_one_changed_place_turns_the_gate_red(gate, tree, capsys, rel: str, old: str, new: str) -> None:
    path = tree / rel
    text = path.read_text(encoding="utf-8")
    assert old in text, f"{rel} no longer carries {old!r}: pick another line for this test"
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    assert gate.main(["--root", str(tree)]) == 1
    assert rel in capsys.readouterr().err


# The fourth core sentence (#1858): EN and NL as the owner chose them on 1 October 2026.
TAGLINE = {
    "en": "Private budgeting with bank sync in Europe, the UK, the US and Canada — self-hosted or in the Cloud.",
    "nl": "Privacy-first begroten met banksync in Europa, het VK, de VS en Canada — self-hosted of in de Cloud.",
}


@pytest.mark.parametrize("locale", sorted(TAGLINE))
def test_the_tagline_is_the_sentence_the_owner_chose(gate, locale: str) -> None:
    assert gate.sources(REPO)[locale]["tagline"] == TAGLINE[locale]


@pytest.mark.parametrize("rel", ["frontend/src/lib/i18n/messages/en.json", "frontend/src/lib/i18n/messages/nl.json"])
def test_a_dictionary_without_the_tagline_is_reported(gate, tree, capsys, rel: str) -> None:
    path = tree / rel
    data = json.loads(path.read_text(encoding="utf-8"))
    data["about"].pop("tagline", None)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    assert gate.main(["--root", str(tree)]) == 1
    err = capsys.readouterr().err
    assert rel in err and "about.tagline" in err


@pytest.mark.parametrize("name", ["head1", "headItalic", "sub"])
def test_a_changed_german_hero_is_reported(gate, tree, capsys, name: str) -> None:
    # The German hero is the source, so the difference surfaces where the old sentence still stands.
    path = tree / "landing/src/copy.ts"
    text = path.read_text(encoding="utf-8")
    at = text.index(f"\n    {name}: ", text.index("\n  hero: {", text.index("const de: Copy = {")))
    end = text.index("\n", at + 1)
    path.write_text(f"{text[:at]}\n    {name}: 'Etwas anderes.',{text[end:]}", encoding="utf-8")
    assert gate.main(["--root", str(tree)]) == 1
    assert "landing/de/index.html" in capsys.readouterr().err


def test_github_agrees_when_the_description_is_the_source(gate, monkeypatch) -> None:
    monkeypatch.setattr(gate, "github_description", lambda repo: _source(REPO)["whatItIs"])
    assert gate.main(["--github"]) == 0


def test_github_differs_and_the_gate_says_what_to_run(gate, monkeypatch, capsys) -> None:
    monkeypatch.setattr(gate, "github_description", lambda repo: "Balance syncs your accounts")
    assert gate.main(["--github"]) == 1
    err = capsys.readouterr().err
    assert "gh repo edit" in err and _source(REPO)["whatItIs"] in err


def test_github_unreadable_is_red_not_green(gate, monkeypatch, capsys) -> None:
    def refuse(repo: str) -> str:
        raise gate.GithubUnreadable("gh: not logged in")

    monkeypatch.setattr(gate, "github_description", refuse)
    assert gate.main(["--github"]) == 1
    assert "not logged in" in capsys.readouterr().err


# ── #1995: the app's read is code, not a mention, and no place is held to itself ─────────────────
LAYOUT = "frontend/src/app/layout.tsx"
READ = 'const WHAT_IT_IS = translate(SOURCE_LOCALE, "about.whatItIs");'


@pytest.mark.parametrize(
    "new",
    [
        pytest.param('// reads "about.whatItIs"\nconst WHAT_IT_IS = "Balance, a dashboard";', id="a comment names the key"),
        pytest.param(READ + '\nconst OTHER = "Balance, a dashboard";', id="a description that is another name"),
    ],
)
def test_the_app_reads_the_sentence_rather_than_naming_it(gate, tree, capsys, new: str) -> None:
    path = tree / LAYOUT
    text = path.read_text(encoding="utf-8")
    assert READ in text and text.count("\n  description: WHAT_IT_IS,\n") == 1
    if "OTHER" in new:
        text = text.replace("\n  description: WHAT_IT_IS,\n", "\n  description: OTHER,\n")
    path.write_text(text.replace(READ, new), encoding="utf-8")

    assert gate.main(["--root", str(tree)]) == 1
    assert LAYOUT in capsys.readouterr().err


def test_no_german_place_is_held_to_the_sentence_read_from_it(gate, capsys) -> None:
    """The German source is read from the landing's German hero;
    comparing those places with it could not fail, and was counted as coverage."""
    assert gate.main([]) == 0
    out = capsys.readouterr().out
    assert gate.COMPARED and not [c for c in gate.COMPARED if c.startswith("landing/src/copy.ts: de hero")]
    assert "No page says `forWhom` or `tagline`" in out
