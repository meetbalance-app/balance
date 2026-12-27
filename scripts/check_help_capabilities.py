#!/usr/bin/env python3
"""Every choice the app OFFERS a reader is named somewhere in the help.

THE CLASS THIS CATCHES, and it is the one no other help gate can see. There are seven of them and
each prints what it is blind to: `check_help_ids.py` maps error codes, `check_help_surfaces.py`
asks whether a SCREEN has a page, `check_help_citations.py` asks whether quoted words still exist,
`check_help_figures.py` pins a traced figure's definition version. A new **capability** — a ninth
target kind, a ninth way to auto-assign — is none of those. It is not an error, not a screen, not a
quotation and not a traced figure, so it can ship complete, translated and gated, and be named
nowhere a reader can find it.

The two enumerations below are exactly that shape: a closed tuple in the backend, one user-facing
label per member in `en.json`, and a reader who meets them as a menu. Between 8 and 10 September
2026 both grew — six target kinds became eight, five auto-assign strategies became eight — and the
help was updated by hand each time. This is what keeps that true when nobody remembers to.

WHAT IT CHECKS: for each member of `TARGET_TYPES` and `AUTO_ASSIGN_STRATEGIES`, the ENGLISH label
that the app shows for it appears somewhere in `docs/help/`. Existence only, exactly like
`check_help_ids.py` — that a reader who searches the help for what they see on screen finds
something, not that what they find is right.

WHITESPACE IS NORMALISED ON BOTH SIDES, and that is not a nicety — it is the defect this gate was
nearly born with. `docs/help` is prose wrapped at no fixed width, so "What went out last month"
sits in the corpus as `**What went\nout last month**`: a line break and a pair of asterisks inside
the label. A plain substring search reports it missing, which is a gate that invents work. Measured
on 10 September 2026 that single wrapped label was the only false positive in sixteen, and it was
enough to make the whole reading useless. So both sides collapse runs of whitespace and markdown
emphasis to one space before comparing.

WHAT IT CANNOT SEE, and the list is the honest half:

  * **Whether the help is RIGHT.** A label present in a sentence that describes the old behaviour
    passes. This gate says a reader can find the word, nothing more.
  * **A capability that is not enumerated.** Anything decided by a flag, a column or a branch
    rather than by a closed tuple is outside it. Adding an enumeration here is cheap; finding the
    unenumerated ones is not, and pretending otherwise would make this read as coverage it has not
    got.
  * **A label that appears only in the GLOSSARY.** That is deliberate: the glossary is part of the
    help and a term defined there is findable. A gate that demanded a prose page per capability
    would fail the day a capability is correctly explained in one line.
  * **The other 21 locales.** The help corpus is English; `i18n:check` covers the labels.

Run: python3 scripts/check_help_capabilities.py
"""

from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
HELP_DIR = REPO / "docs" / "help"
MESSAGES = REPO / "frontend" / "src" / "lib" / "i18n" / "messages" / "en.json"

#: (what to call it, module holding the tuple, the tuple's name, the en.json path to its labels).
#: The label path is a DICT whose keys are the tuple's members — so a member with no label at all
#: fails here too, which is the other half of the same question.
ENUMERATIONS: tuple[tuple[str, str, str, str], ...] = (
    (
        "target kind",
        "backend/app/models/category.py",
        "TARGET_TYPES",
        "budgets.detail.chip",
    ),
    (
        "auto-assign strategy",
        "backend/app/services/budget_envelopes.py",
        "AUTO_ASSIGN_STRATEGIES",
        "budgets.auto",
    ),
)


def flatten(text: str) -> str:
    """Collapse whitespace and markdown emphasis, so a wrapped label still matches itself."""
    return re.sub(r"[\s*_`]+", " ", text).strip().lower()


def tuple_members(source_path: Path, name: str) -> list[str]:
    """The string members of a module-level tuple, read from the AST rather than by regex.

    An `ast` read rather than a pattern because these tuples carry a trailing comment per line
    explaining the kind, and more than one of those comments contains a quoted word.
    """
    tree = ast.parse(source_path.read_text(encoding="utf-8"), filename=str(source_path))
    for node in tree.body:
        targets = (
            [node.target] if isinstance(node, ast.AnnAssign) else getattr(node, "targets", [])
        )
        for target in targets:
            if isinstance(target, ast.Name) and target.id == name:
                value = node.value
                if not isinstance(value, (ast.Tuple, ast.List)):
                    msg = f"{name} in {source_path} is not a tuple or list"
                    raise SystemExit(msg)
                return [
                    element.value
                    for element in value.elts
                    if isinstance(element, ast.Constant) and isinstance(element.value, str)
                ]
    msg = f"{name} not found in {source_path}"
    raise SystemExit(msg)


def label_group(messages: dict, dotted: str) -> dict:
    node = messages
    for part in dotted.split("."):
        node = node.get(part) if isinstance(node, dict) else None
        if node is None:
            msg = f"en.json has no {dotted}"
            raise SystemExit(msg)
    if not isinstance(node, dict):
        msg = f"en.json {dotted} is not a group of labels"
        raise SystemExit(msg)
    return node


def findings(corpus: str, what: str, members: list[str], labels: dict) -> list[str]:
    """The verdict for one enumeration, on an ALREADY-FLATTENED corpus.

    Split out from `main` so the self-test can drive it over throwaway inputs rather than over the
    real tree — a gate whose only exercise is the repository it guards is one nobody has seen fail.
    """
    out: list[str] = []
    for member in members:
        label = labels.get(member)
        if not isinstance(label, str) or not label.strip():
            out.append(f"  {what} '{member}' — no label for it")
            continue
        if flatten(label) not in corpus:
            out.append(f"  {what} '{member}' — the help never says {label!r}")
    return out


def main() -> int:
    pages = sorted(HELP_DIR.glob("*.md"))
    if not pages:
        print(f"[help-capabilities] no help pages under {HELP_DIR}")
        return 1
    corpus = flatten(" ".join(page.read_text(encoding="utf-8") for page in pages))
    messages = json.loads(MESSAGES.read_text(encoding="utf-8"))

    missing: list[str] = []
    counted = 0
    for what, module, tuple_name, dotted in ENUMERATIONS:
        members = tuple_members(REPO / module, tuple_name)
        labels = label_group(messages, dotted)
        counted += len(members)
        missing.extend(findings(corpus, what, members, labels))

    print(
        f"[help-capabilities] {counted} enumerated choice(s) across "
        f"{len(ENUMERATIONS)} enumeration(s), against {len(pages)} help page(s)"
    )
    print("[help-capabilities] existence only — it cannot see whether the help is RIGHT,")
    print("[help-capabilities] nor a capability that is not enumerated. See the docstring.")
    if missing:
        print(f"[help-capabilities] {len(missing)} not named in the help:")
        for line in missing:
            print(line)
        print(
            "\nName it in docs/help/ (the glossary counts), or, if the app no longer offers it, "
            "take it out of the enumeration."
        )
        return 1
    print("[help-capabilities] OK — every enumerated choice is named somewhere in the help.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
