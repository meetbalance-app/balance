"""The gate that catches a message repaired in one form and not the other (#582).

ACCEPTANCE. Given the two sentences as commit `72704d5e` left them — `accountsPanel.unlinkKeeps`
corrected, `unlinkKeeps_plural` still promising the opposite — the gate exits non-zero, names that
key and prints both sentences. Given `d002c019`, where one form of `income.otherSources` moved for
grammar and the pair went 1.00 -> 0.98, it is silent.

BOTH HALVES ARE THE TEST. A gate that fires on every asymmetric edit would satisfy the first and be
worthless: over the 108 commits that have touched the English, three changed one form only and two
of them were fine. The second case is anchored on a pair that moved the WRONG way for that reason —
an earlier draft used a commit where the pair grew MORE alike, which passes at any threshold, so
setting the threshold to zero left it green and the assertion was never about the threshold.

THE SENTENCES ARE FIXTURES, THE HISTORY IS A SEPARATE CHECK. The backend CI job checked out at
depth 1 until #705, so `git show 72704d5e~1:…` was not answerable there and a test that reached for
it failed on every run for a reason that is not a defect. What the gate does needs no repository;
only the claim that these strings are what those commits say does, and that claim is its own test,
which says out loud when it cannot be measured rather than passing quietly.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
EN = "frontend/src/lib/i18n/messages/en.json"

BROKE_THE_PAIR = "72704d5e"  # #486: singular repaired, plural left saying the opposite
LEFT_IT_ALIKE = "d002c019"  # a grammar tweak to one form; the pair moved 1.00 -> 0.98

STAYS = "Your {count} transaction stays"
OLD_PROMISE = "Balance will not fetch new ones for this account after this; adding them by hand keeps working."
NEW_TRUTH = (
    "Your {count} transaction stays, and so does the bank connection: the next sync of that bank "
    "brings this account back. Disconnect the bank to stop fetching it."
)

UNLINK = "accountsPanel.unlinkKeeps"
SOURCES = "income.otherSources"

FIXTURES = {
    BROKE_THE_PAIR: (
        {
            UNLINK: f"{STAYS}. {OLD_PROMISE}",
            f"{UNLINK}_plural": f"Your {{count}} transactions stay. {OLD_PROMISE}",
        },
        {
            UNLINK: NEW_TRUTH,
            f"{UNLINK}_plural": f"Your {{count}} transactions stay. {OLD_PROMISE}",
        },
    ),
    LEFT_IT_ALIKE: (
        {SOURCES: "+ {count} other sources", f"{SOURCES}_plural": "+ {count} other sources"},
        {SOURCES: "+ {count} other source", f"{SOURCES}_plural": "+ {count} other sources"},
    ),
}


def _gate():
    spec = importlib.util.spec_from_file_location(
        "check_i18n_variant_siblings", REPO / "scripts" / "check_i18n_variant_siblings.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _judge(module, sha: str, excused: set[str] | None = None) -> int:
    before, after = FIXTURES[sha]
    return module.report(module.diverged(before, after), excused or set(), after)


def test_it_fails_on_the_commit_that_left_a_plural_behind(capsys: pytest.CaptureFixture) -> None:
    module = _gate()
    code = _judge(module, BROKE_THE_PAIR)
    out = capsys.readouterr().out

    assert code == 1, "the pair that left `unlinkKeeps_plural` saying the opposite passed"
    assert UNLINK in out
    # The two sentences side by side are the whole message: a reader has to SEE the contradiction,
    # and an earlier draft printed the working tree here, where these keys no longer exist.
    assert "brings this account back" in out, "the repaired singular was not shown"
    assert "will not fetch new ones" in out, "the plural still carrying the old claim was not shown"


def test_it_stays_quiet_when_the_pair_stayed_alike(capsys: pytest.CaptureFixture) -> None:
    module = _gate()
    code = _judge(module, LEFT_IT_ALIKE)
    out = capsys.readouterr().out

    assert code == 0, "a grammar tweak to one form was treated as a repair that missed its sibling"
    # Silent is not the same as blind: it saw the asymmetry and judged it, and says so.
    assert SOURCES in out, "it did not even notice the pair it was meant to judge"


def test_a_decision_in_a_commit_message_excuses_the_pair(capsys: pytest.CaptureFixture) -> None:
    module = _gate()
    code = _judge(module, BROKE_THE_PAIR, excused={UNLINK})
    out = capsys.readouterr().out

    assert code == 0, "`Variant-reviewed:` did not release the gate"
    assert "reviewed in a commit message" in out, "it went quiet without saying why"


def test_the_family_is_the_one_suffix_the_runtime_resolves() -> None:
    # `context.tsx` appends `_plural` and nothing else. A wider suffix list looks more thorough and
    # is not: `_other` pulls in `categoryNames.cat_income_other`, a category called "Other Income".
    module = _gate()
    english = module.english_at(None)
    assert english is not None
    assert module.SUFFIX == "_plural"
    assert "categoryNames.cat_income_other" in english
    pairs = [k for k in english if k.endswith(module.SUFFIX)]
    assert len(pairs) > 40, "the pair list collapsed — the flattening or the suffix is wrong"
    assert all(k[: -len(module.SUFFIX)] in english for k in pairs), "a plural with no singular"


def _english_at(ref: str) -> dict[str, str] | None:
    raw = subprocess.run(  # noqa: S603, S607 — list-form, no shell; git from PATH
        ["git", "show", f"{ref}:{EN}"], capture_output=True, text=True, cwd=REPO, timeout=30
    )
    if raw.returncode != 0:
        return None
    out: dict[str, str] = {}

    def flat(tree: dict, prefix: str = "") -> None:
        for key, value in tree.items():
            path = f"{prefix}.{key}" if prefix else key
            if isinstance(value, dict):
                flat(value, path)
            elif isinstance(value, str):
                out[path] = value

    flat(json.loads(raw.stdout))
    return out


@pytest.mark.parametrize("sha", [BROKE_THE_PAIR, LEFT_IT_ALIKE])
def test_the_fixtures_are_what_those_commits_actually_say(sha: str) -> None:
    """The provenance half — the only part that needs a repository, and it says when it has none."""
    shallow = subprocess.run(  # noqa: S603, S607
        ["git", "rev-parse", "--is-shallow-repository"],
        capture_output=True, text=True, cwd=REPO, timeout=30,
    ).stdout.strip()
    before, after = _english_at(f"{sha}~1"), _english_at(sha)
    if before is None or after is None:
        if shallow == "true":
            pytest.skip(f"shallow clone — {sha} is not in this checkout, so provenance is unmeasured")
        pytest.fail(
            f"{sha} is missing from a full clone: history was rewritten. Re-anchor the fixtures on "
            "a commit with the same shape rather than deleting this test."
        )
    want_before, want_after = FIXTURES[sha]
    for key, value in want_before.items():
        assert before.get(key) == value, f"{sha}~1 no longer says this for {key}"
    for key, value in want_after.items():
        assert after.get(key) == value, f"{sha} no longer says this for {key}"
