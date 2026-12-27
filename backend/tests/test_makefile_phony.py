"""Every name the Makefile's `.PHONY` line lists is a rule the Makefile defines (#1560).

`merchants-seed` and `merchants-seed-osm` stayed on the line after their recipes left, so the list
promised two commands that answer "No rule to make target".
"""

from __future__ import annotations

import re
from pathlib import Path

MAKEFILE = Path(__file__).resolve().parents[2] / "Makefile"


def _phony_without_rule(text: str) -> list[str]:
    """The `.PHONY` names no rule in `text` defines, in the order the list gives them."""
    joined = text.replace("\\\n", " ")
    lines = re.findall(r"^\.PHONY:(.*)$", joined, re.MULTILINE)
    phony = [name for line in lines for name in line.split()]
    # A rule is `name:` at the start of a line; `NAME := value` is an assignment, not a rule.
    rules = set(re.findall(r"^([A-Za-z0-9_.-]+)\s*:(?!=)", joined, re.MULTILINE))
    return [name for name in phony if name not in rules]


def test_every_phony_name_has_a_rule() -> None:
    text = MAKEFILE.read_text(encoding="utf-8")
    assert ".PHONY:" in text
    assert _phony_without_rule(text) == []


def test_the_reader_sees_a_name_without_a_rule() -> None:
    # The check above can only pass because the reader finds a gap when there is one: `gone` is
    # listed, continued onto a second line, and only assigned, never given a rule.
    text = ".PHONY: kept \\\n\tgone\n\nkept: ## still here\n\t@echo kept\ngone := not a rule\n"
    assert _phony_without_rule(text) == ["gone"]
