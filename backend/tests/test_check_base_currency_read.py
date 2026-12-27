"""`scripts/check_base_currency_read.py` counts where the base currency is assumed, and the count
only falls (#1845).

The gate's own counters and `main()` run here: over small sources whose answer is known, over
planted files in a temporary tree with the baseline the test writes, and once over the real tree,
which must match the checked-in baseline.
"""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


def _gate():
    spec = importlib.util.spec_from_file_location(
        "check_base_currency_read", REPO / "scripts" / "check_base_currency_read.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


BACKEND = "backend/app/services/planted.py"
FRONTEND = "frontend/src/lib/planted.ts"


def git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", *args],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout


@pytest.fixture
def tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A temporary tree with one backend and one frontend file, and a baseline of what they hold,
    committed as the `origin/main` a branch leaves from."""
    gate = _gate()
    monkeypatch.setattr(gate, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(gate, "BASELINE", tmp_path / "baseline.json")
    planted: list[str] = []
    monkeypatch.setattr(gate, "_files", lambda: sorted(planted))

    def put(path: str, text: str) -> None:
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        if path not in planted:
            planted.append(path)

    put(BACKEND, 'def f(currency: str | None) -> str:\n    return currency or "EUR"\n')
    put(FRONTEND, 'export const base = (c?: string) => c ?? "EUR";\n')
    gate.BASELINE.write_text(json.dumps({"_": "", "files": gate.measure()}), encoding="utf-8")
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "base")
    git(tmp_path, "update-ref", "refs/remotes/origin/main", "HEAD")
    return gate, put


def test_the_backend_counts_the_literal_and_the_constant_but_not_prose() -> None:
    counts = _gate().count_python(
        '"""Converted to "EUR" first."""\n'
        "from app.services.fx import BASE_CURRENCY\n"
        'X = "EUR"\n'
        "Y = BASE_CURRENCY\n"
        "Z = fx.BASE_CURRENCY\n"
        'NOTE = "EUR per unit"  # "EUR" in a comment\n'
    )
    assert counts == {"eur_literal": 1, "base_currency": 2}


def test_the_backend_counts_each_euro_sign_in_a_string_but_not_in_a_docstring() -> None:
    """#1875: the Insights feed wrote "€" before every amount, and the "EUR" count could not see it."""
    counts = _gate().count_python(
        '"""Above €25 a charge is worth a look."""\n'
        "def f(x):\n"
        '    """A docstring that names €5 is prose."""\n'
        '    return f"about €{x:.2f}/month (€{x * 12:.0f}/year)"  # a € in a comment\n'
        'LABEL = "€ sign"\n'
    )
    assert counts == {"euro_sign": 3}


def test_the_frontend_counts_each_quote_and_skips_comments() -> None:
    counts = _gate().count_script(
        'export function f(currency = "EUR") {}\n'
        "const a = 'EUR';\n"
        "const b = `EUR`;\n"
        '// the "EUR" default is gone\n'
        ' * a "EUR" in a block comment\n'
        'const c = "EUROPE";\n'
    )
    assert counts == {"eur_literal": 3}


def test_the_real_tree_matches_its_baseline(capsys: pytest.CaptureFixture[str]) -> None:
    assert _gate().main([]) == 0
    assert re.search(r'\d+ "EUR" literal', capsys.readouterr().out)


@pytest.mark.parametrize(
    ("path", "added", "kind"),
    [
        (BACKEND, '\n\nDEFAULT = "EUR"\n', "eur_literal"),
        (BACKEND, "\n\nfrom app.services.fx import BASE_CURRENCY\nB = BASE_CURRENCY\n", "base_currency"),
        (FRONTEND, 'export const code = "EUR";\n', "eur_literal"),
        (BACKEND, '\n\nLINE = f"costs €{1:.2f}"\n', "euro_sign"),
    ],
)
def test_one_more_assumed_base_is_red(tree, capsys, path: str, added: str, kind: str) -> None:
    gate, put = tree
    assert gate.main([]) == 0
    put(path, (gate.REPO_ROOT / path).read_text(encoding="utf-8") + added)
    assert gate.main([]) == 1
    out = capsys.readouterr().out
    assert path in out and kind in out


def test_a_new_file_with_the_literal_is_red(tree, capsys) -> None:
    gate, put = tree
    put("frontend/src/components/new-card.tsx", 'const money = formatMoney(1, "EUR");\n')
    assert gate.main([]) == 1
    assert "frontend/src/components/new-card.tsx" in capsys.readouterr().out


def test_the_money_core_the_fixed_places_and_the_tests_are_not_counted(tree) -> None:
    gate, put = tree
    for path in (
        "backend/app/core/money.py",
        "frontend/src/lib/money.ts",
        "backend/tests/test_planted.py",
        "frontend/src/lib/planted.test.ts",
        "frontend/src/test/fixtures.ts",
    ):
        put(path, 'X = "EUR"\n')
    for path, (names, _why) in gate.FIXED.items():
        put(path, "".join(f'{name} = "EUR €"\n' for name in sorted(names)))
    assert gate.main([]) == 0


def test_a_fixed_file_counts_the_euro_outside_its_fixed_place(tree, capsys) -> None:
    """#1995: the receipt reader's fallback `return found or "EUR"` passed, because the whole file
    was fixed for its € sign."""
    gate, put = tree
    path = "backend/app/services/receipt_parser.py"
    put(path, '_CURRENCY_MARKS = (("EUR", "€"),)\n')
    assert gate.main([]) == 0
    put(path, '_CURRENCY_MARKS = (("EUR", "€"),)\n\n\ndef guess(found):\n    return found or "EUR"\n')
    assert gate.main([]) == 1
    assert f"{path} · eur_literal: 0 → 1" in capsys.readouterr().out


def test_a_baseline_raised_in_the_same_change_without_a_reason_is_red(tree, capsys) -> None:
    """#1995: a commit could add a "EUR" and write the higher count into the baseline with it."""
    gate, put = tree
    put(BACKEND, (gate.REPO_ROOT / BACKEND).read_text(encoding="utf-8") + '\n\nDEFAULT = "EUR"\n')
    gate.BASELINE.write_text(json.dumps({"_": "", "files": gate.measure()}), encoding="utf-8")
    git(gate.REPO_ROOT, "commit", "-q", "-am", "A default")
    assert gate.main([]) == 1
    assert f"{BACKEND} · eur_literal: 1 → 2" in capsys.readouterr().out
    reason = f"Why\n\nBaseline-raised: {BACKEND} eur_literal: the planted default stays euro"
    git(gate.REPO_ROOT, "commit", "-q", "--allow-empty", "-m", reason)
    assert gate.main([]) == 0


def test_a_fall_is_green_and_says_how_to_lower_the_baseline(tree, capsys) -> None:
    gate, put = tree
    put(BACKEND, "def f(currency: str) -> str:\n    return currency\n")
    assert gate.main([]) == 0
    assert "--lower" in capsys.readouterr().out


def test_every_fixed_place_says_why_and_exists() -> None:
    gate = _gate()
    for path, (names, reason) in gate.FIXED.items():
        assert reason.strip(), path
        tree = gate.money_float.parse((REPO / path).read_text(encoding="utf-8"))
        defined = set().union(*(gate.money_float._top_names(top) for top in tree.body))
        assert names and names <= defined, (path, sorted(names - defined))


def test_the_preflight_and_ci_run_it() -> None:
    preflight = (REPO / "scripts" / "release_preflight.sh").read_text(encoding="utf-8")
    assert re.search(
        r'^\s*run_stage "[^"]+" python3 scripts/check_base_currency_read\.py$', preflight, re.MULTILINE
    )
    ci = (REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert re.search(r"^\s*run: python3 scripts/check_base_currency_read\.py$", ci, re.MULTILINE)
