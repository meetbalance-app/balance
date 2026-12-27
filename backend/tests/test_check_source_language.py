"""The English-only source gate must separate a QUOTATION from PROSE, not count quote marks.

The owner's ruling (2026-08-04) allows Dutch inside quotation marks and forbids it outside them,
with one condition attached: *"make sure the gate really draws that distinction and does not just
count quotation marks -- a Dutch sentence between quotes that is not a citation must still fail.
If that cannot be told apart reliably, say so."*

These tests are the answer to that condition, and they are deliberately written as a boundary
rather than as a proof: the gate separates a quotation-with-English-context from bare prose, and
it does NOT judge whether the quoted words were ever said. The last two tests pin exactly that
limit so nobody later mistakes the gate for a truth check.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from check_api_docs import check_source  # noqa: E402


def _scan(tmp_path: Path, body: str, name: str = "sample.tsx") -> list[str]:
    src = tmp_path / name
    src.write_text(body, encoding="utf-8")
    return check_source(src)


def test_dutch_prose_in_a_comment_fails(tmp_path: Path) -> None:
    """The case the rule exists for: reasoning an outsider cannot read."""
    errors = _scan(tmp_path, "// De kaart wordt niet getoond als er geen bedrag is.\n")
    assert len(errors) == 1
    assert "Dutch PROSE" in errors[0]


def test_dutch_quotation_with_english_context_passes(tmp_path: Path) -> None:
    """Her exact wording is evidence; paraphrasing it destroys what it proves."""
    errors = _scan(
        tmp_path,
        '// Her ruling on the empty state: "een lege kaart is ook een antwoord", so the card\n'
        "// stays mounted and says so rather than disappearing from the board.\n",
    )
    assert errors == []


def test_quoted_dutch_without_english_context_fails(tmp_path: Path) -> None:
    """A citation of nothing is prose wearing quotation marks -- the reader still cannot follow it."""
    errors = _scan(tmp_path, '// "Een lege kaart is ook een antwoord, dus hij blijft staan."\n')
    assert len(errors) == 1
    assert "QUOTATION with no context" in errors[0]


def test_dutch_in_code_fails(tmp_path: Path) -> None:
    """A Dutch UI string in a component is a missing message key, in any of 22 languages."""
    errors = _scan(tmp_path, 'const label = "Geen items in dit filter";\n')
    assert len(errors) == 1
    assert "Dutch in CODE" in errors[0]


def test_a_citation_wrapped_over_two_lines_is_one_finding_not_two(tmp_path: Path) -> None:
    """Measured: a line-wise scan turned 14 real findings into 77.

    A quoted sentence routinely wraps, so half of it has no closing quote on its own line and
    reads as prose. The gate analyses comment BLOCKS for this reason.
    """
    errors = _scan(
        tmp_path,
        "// Her wording, quoted because the decision turned on it: \n"
        '// "de kaart blijft staan en zegt dat er niets is" -- so we mount it either way.\n',
    )
    assert errors == []


def test_a_docstrings_own_quotes_do_not_pair_with_a_citation(tmp_path: Path) -> None:
    """Measured 24 September 2026: the third `"` of an opening `\"\"\"` paired with the first real
    quote, so a Dutch citation in a module docstring read as prose -- and passed or failed on the
    parity of unrelated apostrophes further up."""
    errors = _scan(
        tmp_path,
        '"""What an envelope still has coming.\n\n'
        'On a past month, in her words, "een geplande betaling in een maand die geweest is, is geen\n'
        'betaling", so the planned line is left off.\n"""\n',
        name="sample.py",
    )
    assert errors == []


def test_an_apostrophe_inside_a_word_does_not_open_a_quotation(tmp_path: Path) -> None:
    """`the inspector's` paired with the apostrophe in a quoted `Keuzemenu's` and read the citation
    inside out; the same pairing, the other way round, hid unquoted Dutch between two apostrophes."""
    cited = (
        "// The inspector's `Gegevensbron` menu could not be used; the owner reported the symptom:\n"
        '// "Keuzemenu\'s bij blokopties staan vol met opties die niet gekozen kunnen worden."\n'
    )
    assert _scan(tmp_path, cited) == []
    hidden = "// The owner's rule keeps it out of the categorie column, and it's right-aligned.\n"
    errors = _scan(tmp_path, hidden)
    assert len(errors) == 1 and "Dutch PROSE" in errors[0]


def test_dutch_data_in_a_test_file_passes(tmp_path: Path) -> None:
    """Fixtures carry Dutch DATA on purpose -- bank field names, statement rows, locale samples."""
    body = 'const row = { naam: "Geen rekening", saldo: 0 }; // an empty Dutch account row\n'
    assert _scan(tmp_path, body, name="parser.test.ts") == []


def test_a_dutch_comment_in_a_test_file_fails(tmp_path: Path) -> None:
    """A test file's DATA may be Dutch; its comments are reasoning like any other (#1560)."""
    errors = _scan(
        tmp_path,
        '// Het saldo wordt niet getoond als de rekening leeg is.\nconst row = "Geen rekening";\n',
        name="card.test.tsx",
    )
    assert len(errors) == 1
    assert "Dutch PROSE" in errors[0] and "card.test.tsx:1" in errors[0]


def test_a_trailing_dutch_comment_in_a_test_file_fails(tmp_path: Path) -> None:
    """A comment after the code on its line is still a comment, and the code before it still data."""
    errors = _scan(
        tmp_path,
        'def test_x():\n    assert run("Geen rekening") == []  # mag niet raisen\n',  # allow-dutch: sample
        name="test_sample.py",
    )
    assert len(errors) == 1
    assert "Dutch PROSE" in errors[0] and "test_sample.py:2" in errors[0]


#: Every root the gate reads comments in since #1560, with a file of a type that root holds. Each
#: file carries Dutch DATA in its code (a fixture, a bank field, the landing's Dutch copy), which
#: must pass, and one Dutch comment, which must not.
_COMMENT_SCOPES = [
    ("backend/tests", "backend/tests/test_rows.py", "#"),
    ("backend/alembic", "backend/alembic/versions/0001_rows.py", "#"),
    ("scripts", "scripts/check_rows.py", "#"),
    ("scripts", "scripts/check_rows.sh", "#"),
    ("backend/scripts", "backend/scripts/fix_rows.py", "#"),
    ("frontend/scripts", "frontend/scripts/check-rows.mjs", "//"),
    ("frontend/harness", "frontend/harness/design/rows.mjs", "//"),
    ("landing", "landing/src/copy.ts", "//"),
    ("landing", "landing/src/styles.css", "/*"),
    ("frontend/e2e", "frontend/e2e/rows.spec.ts", "//"),
    (".claude/hooks", ".claude/hooks/guard_rows.py", "#"),
]


def _write_scope_file(tmp_path: Path, rel: str, marker: str, comment: str) -> None:
    src = tmp_path / rel
    src.parent.mkdir(parents=True, exist_ok=True)
    line = f"/* {comment} */" if marker == "/*" else f"{marker} {comment}"
    data = ".x { content: 'Geen rekening'; }" if marker == "/*" else 'ROW = "Geen rekening voor deze maand"'
    src.write_text(f"{line}\n{data}\n", encoding="utf-8")


@pytest.mark.parametrize(("root", "rel", "marker"), _COMMENT_SCOPES)
def test_a_dutch_comment_fails_in_every_scope_the_gate_reads(
    tmp_path: Path, root: str, rel: str, marker: str
) -> None:
    _write_scope_file(tmp_path, rel, marker, "Het saldo wordt niet getoond.")
    errors = check_source(tmp_path / root, comments_only=True)
    assert len(errors) == 1, errors
    assert "Dutch PROSE" in errors[0] and f"{Path(rel).name}:1" in errors[0]


@pytest.mark.parametrize(("root", "rel", "marker"), _COMMENT_SCOPES)
def test_dutch_data_passes_in_every_scope_the_gate_reads(
    tmp_path: Path, root: str, rel: str, marker: str
) -> None:
    _write_scope_file(tmp_path, rel, marker, "The row a Dutch bank sends for an empty month.")
    assert check_source(tmp_path / root, comments_only=True) == []


def test_installed_packages_are_not_read(tmp_path: Path) -> None:
    """`landing/node_modules` sits under a root the gate reads; what npm put there is not ours."""
    pkg = tmp_path / "landing" / "node_modules" / "some-pkg" / "index.mjs"
    pkg.parent.mkdir(parents=True)
    pkg.write_text("// Het saldo wordt niet getoond.\n", encoding="utf-8")
    assert check_source(tmp_path / "landing", comments_only=True) == []


def test_a_link_to_nothing_is_passed_over(tmp_path: Path) -> None:
    """`landing/public/install.sh` is a link to the root installer; in a tree without its target the
    gate stopped on a traceback instead of reading the rest."""
    root = tmp_path / "landing"
    (root / "public").mkdir(parents=True)
    (root / "public" / "install.sh").symlink_to(tmp_path / "install.sh")
    (root / "copy.ts").write_text("// Het saldo wordt niet getoond.\n", encoding="utf-8")
    errors = check_source(root, comments_only=True)
    assert len(errors) == 1 and "copy.ts:1" in errors[0]


def test_a_root_that_does_not_exist_fails(tmp_path: Path) -> None:
    """A misspelt root in a runner would read nothing and pass; it has to say so instead."""
    errors = check_source(tmp_path / "frontend" / "harnes", comments_only=True)
    assert len(errors) == 1 and "does not exist" in errors[0]


_REPO = Path(__file__).resolve().parents[2]


def _gate_calls(text: str) -> list[list[str]]:
    """The argument lists of every `check_api_docs.py --source` call in a script or workflow."""
    calls = []
    for match in re.finditer(r"check_api_docs\.py((?:[ \t]+[^\s'\"|;&]+)+)", text):
        args = match.group(1).split()
        if "--source" in args:
            calls.append(args)
    return calls


@pytest.mark.parametrize("runner", ["scripts/release_preflight.sh", ".github/workflows/ci.yml"])
def test_the_preflight_and_ci_run_the_gate_over_the_whole_tree(runner: str) -> None:
    """The acceptance of #1560 names the roots; both runners must pass each one, from `backend/`.

    `backend/app` and `frontend/src` are judged in full (Dutch in their code is a missing message
    key); every other root is read for comments only.
    """
    code: set[str] = set()
    comments: set[str] = set()
    for args in _gate_calls((_REPO / runner).read_text(encoding="utf-8")):
        roots = [r for r in args[args.index("--source") + 1 :] if not r.startswith("--")]
        target = comments if "--comments-only" in args else code
        target.update((_REPO / "backend" / r).resolve().relative_to(_REPO).as_posix() for r in roots)
    assert code == {"backend/app", "frontend/src"}
    assert comments == {
        "backend/tests",
        "backend/alembic",
        "backend/scripts",
        "scripts",
        "frontend/scripts",
        "frontend/harness",
        "frontend/e2e",
        "landing",
        ".claude/hooks",
    }


@pytest.mark.parametrize(
    "body",
    [
        # Dutch prose that merely SITS between quotation marks. The gate lets this through: it
        # verifies the sentence AROUND a quotation is English, not that the words inside were
        # ever spoken. Pinned so the limit is visible rather than assumed.
        '// The reason we keep it mounted here is "de kaart blijft staan en zegt dat er niets is".\n',
    ],
)
def test_known_limit_quoted_dutch_that_is_not_a_citation_passes(tmp_path: Path, body: str) -> None:
    assert _scan(tmp_path, body) == []
