"""A generated pull-request body is exempt from the Closes line — and nothing else is.

WHY THE EXEMPTION EXISTS. On 30 August 2026 five Dependabot pull requests sat red on
`PR says what it closes`, and not one of them could ever go green: the body is generated, it
carries no closing keyword, and there is no author who could have forgotten to write one. A
required check that fails for a reason nobody can act on is worse than no check — it is how a team
learns to scroll past red, which is the same class this repo's other gates are written to avoid.

WHY THESE TESTS ARE MOSTLY NEGATIVE. The risk in silencing a warning is that the silence grows.
The positive case is one line; the four that follow it pin the SCOPE, because an exemption matched
loosely — by substring, by prefix, by "contains bot" — would be a hole in the gate rather than a
hole in the gate's scope. `EXEMPT_AUTHORS` is an exact-match frozenset and these prove it.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parents[2]
CHECK_SCRIPT = REPO_ROOT / "scripts" / "check_pr_closes_line.py"

#: A real Dependabot body, trimmed: a title line, a changelog link, and no closing keyword at all.
DEPENDABOT_BODY = """Bumps [eslint](https://github.com/eslint/eslint) from 9.39.5 to 10.9.1.

<details>
<summary>Release notes</summary>
<p>Sourced from <a href="https://github.com/eslint/eslint/releases">eslint's releases</a>.</p>
</details>

Dependabot will resolve any conflicts with this PR as long as you don't alter it yourself.
"""


def _load() -> ModuleType:
    """Import the script by path — it lives in scripts/, not on the package path."""
    spec = importlib.util.spec_from_file_location("check_pr_closes_line", CHECK_SCRIPT)
    assert spec and spec.loader, f"cannot load {CHECK_SCRIPT}"
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_pr_closes_line"] = module
    spec.loader.exec_module(module)
    return module


def _run(author: str, body: str, tmp_path: Path) -> int:
    """Run main() exactly as CI does — through argv, so the wiring is under test too."""
    module = _load()
    body_file = tmp_path / "body.md"
    body_file.write_text(body, encoding="utf-8")
    argv = sys.argv
    sys.argv = ["check_pr_closes_line.py", "--body-file", str(body_file), "--author", author]
    try:
        return module.main()
    finally:
        sys.argv = argv


def test_dependabot_passes_without_a_closes_line(tmp_path: Path) -> None:
    assert _run("dependabot[bot]", DEPENDABOT_BODY, tmp_path) == 0


def test_the_same_body_still_fails_for_a_human(tmp_path: Path) -> None:
    """The premise. Without this the exemption could be passing for some unrelated reason —
    e.g. the check having quietly stopped looking at bodies at all."""
    assert _run("mfrelink", DEPENDABOT_BODY, tmp_path) == 1


def test_an_author_whose_name_merely_contains_the_bot_is_not_exempt(tmp_path: Path) -> None:
    """A substring match would exempt anyone who put the word in their login. Exact match only."""
    assert _run("notdependabot[bot]", DEPENDABOT_BODY, tmp_path) == 1
    assert _run("dependabot", DEPENDABOT_BODY, tmp_path) == 1
    assert _run("dependabot[bot]-preview", DEPENDABOT_BODY, tmp_path) == 1


def test_an_absent_author_is_not_exempt(tmp_path: Path) -> None:
    """CI passes the login through the environment. If that ever stops arriving the check must go
    back to asking for the line, never quietly pass everything."""
    assert _run("", DEPENDABOT_BODY, tmp_path) == 1


def test_the_exemption_covers_exactly_one_login() -> None:
    """Renovate and friends are deliberately absent until one is actually installed — widening
    this list pre-emptively is how a scope grows without anyone deciding to grow it."""
    module = _load()
    assert frozenset({"dependabot[bot]"}) == module.EXEMPT_AUTHORS


def test_a_human_pr_with_a_closes_line_still_passes(tmp_path: Path) -> None:
    """The gate's ordinary happy path, so the exemption cannot be read as having replaced it."""
    assert _run("mfrelink", "Closes: #750\n\nSome description.\n", tmp_path) == 0
