"""The markdownlint-cli2 pin in the preflight and the rules doc stay identical (#2657).

`release_preflight.sh` and the rules doc both claim lockstep with the docs workflow's markdownlint
action; when the action is bumped, both pins change together or this test fails.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _versions(path: str) -> set[str]:
    text = (ROOT / path).read_text(encoding="utf-8")
    return set(re.findall(r"markdownlint-cli2@(\d+\.\d+\.\d+)", text))


def test_preflight_and_rules_doc_pin_the_same_markdownlint_cli2() -> None:
    preflight = _versions("scripts/release_preflight.sh")
    assert len(preflight) == 1, preflight
    assert _versions("docs/rules/config-and-conventions.md") == preflight
