"""`scripts/check_help_length.py`: a help page stays under the word ceiling, and a longer one may not grow (#1590).

The gate's own `main()` runs here against a temporary help tree, never a re-implementation of its
rules. And the list's one promise, that it only shrinks, is held against the seed it started from,
frozen below: a list that may only shrink needs a memory of where it began, and the gate's own file
cannot be that memory.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]

#: `OVER_CEILING` as it was seeded on 26 September 2026. Frozen on purpose: a page or a cap may
#: leave the gate's list, and nothing may arrive in it that is not here.
SEED: dict[str, int] = {
    "balances.md": 4930,
    "banks-and-consent.md": 3040,
    "brokers-and-investments.md": 3450,
    "budgets-and-envelopes.md": 8360,
    "categories-and-rules.md": 2920,
    "copilot.md": 4350,
    "errors.md": 4360,
    "forecast-and-subscriptions.md": 2420,
    "glossary.md": 11000,
    "how-balance-learns.md": 3540,
    "importing.md": 3150,
    "money-in-and-out.md": 5270,
    "notifications.md": 3360,
    "safe-to-spend.md": 2810,
    "security.md": 4770,
    "the-transaction-list.md": 5780,
    "what-balance-does.md": 4530,
    "what-you-are-worth.md": 2890,
}


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, REPO / "scripts" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    gate = _load("check_help_length")
    help_dir = tmp_path / "docs" / "help"
    help_dir.mkdir(parents=True)
    monkeypatch.setattr(gate, "HELP_DIR", help_dir)
    monkeypatch.setattr(gate, "OVER_CEILING", {"long.md": 2500})
    (help_dir / "short.md").write_text("word " * gate.CEILING_WORDS, encoding="utf-8")
    (help_dir / "long.md").write_text("word " * 2400, encoding="utf-8")
    return gate, help_dir


def test_a_page_at_the_ceiling_and_a_longer_page_within_its_cap_are_green(tree, capsys: pytest.CaptureFixture[str]) -> None:
    gate, _ = tree
    assert gate.main([]) == 0
    assert "OK — 1 page(s) under 2000 words; 1 longer page(s) within their cap" in capsys.readouterr().out


def test_a_new_page_one_word_past_the_ceiling_is_named(tree, capsys: pytest.CaptureFixture[str]) -> None:
    gate, help_dir = tree
    (help_dir / "new.md").write_text("word " * (gate.CEILING_WORDS + 1), encoding="utf-8")
    assert gate.main([]) == 1
    out = capsys.readouterr().out
    assert "docs/help/new.md: 2001 words, past the ceiling of 2000" in out
    assert "short.md" not in out and "long.md" not in out, "only the page past the ceiling is named"


def test_a_longer_page_may_not_grow_past_its_cap(tree, capsys: pytest.CaptureFixture[str]) -> None:
    gate, help_dir = tree
    (help_dir / "long.md").write_text("word " * 2501, encoding="utf-8")
    assert gate.main([]) == 1
    assert "docs/help/long.md: 2501 words against its cap of 2500" in capsys.readouterr().out


def test_a_longer_page_trimmed_under_the_ceiling_must_leave_the_list(tree, capsys: pytest.CaptureFixture[str]) -> None:
    gate, help_dir = tree
    (help_dir / "long.md").write_text("word " * 1900, encoding="utf-8")
    assert gate.main([]) == 1
    assert "docs/help/long.md: 1900 words, under the ceiling now. Remove its entry" in capsys.readouterr().out


def test_an_entry_for_a_page_that_is_gone_is_named(tree, capsys: pytest.CaptureFixture[str]) -> None:
    gate, help_dir = tree
    (help_dir / "long.md").unlink()
    assert gate.main([]) == 1
    assert "docs/help/long.md: in OVER_CEILING, but there is no such page" in capsys.readouterr().out


def test_the_list_only_shrinks() -> None:
    gate = _load("check_help_length")
    added = sorted(set(gate.OVER_CEILING) - set(SEED))
    assert not added, f"pages added to OVER_CEILING: {added}; write them under the ceiling instead"
    raised = {name: cap for name, cap in gate.OVER_CEILING.items() if cap > SEED[name]}
    assert not raised, f"caps raised above their seed: {raised}; trim the page instead"


def test_a_page_is_counted_as_the_figure_floor_counts_it() -> None:
    """One count for the two numbers a writer meets: the ceiling here, the drawing floor there."""
    gate = _load("check_help_length")
    standard = _load("check_help_standard")
    pages = sorted((REPO / "docs" / "help").glob("*.md"))
    assert pages
    for page in pages:
        text = page.read_text(encoding="utf-8")
        assert gate.words(text) == standard.words(text), page.name
