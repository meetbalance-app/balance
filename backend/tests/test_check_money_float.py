"""`scripts/check_money_float.py` counts float on the money paths, and the count only falls (#1845).

The gate's own `count_source()`, `measure()` and `main()` run here: over small sources whose
answer is known, over planted files in a temporary tree with the baseline the test writes, and
once over the real tree, which must match the checked-in baseline.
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

SOURCE = '''\
from pydantic import BaseModel


class Row(BaseModel):
    amount: float
    share_pct: float
    rate: float | None = None
    totals: dict[str, float] = {}


def total(xs: list[float], months: int) -> float:
    return sum(xs)


def ratio(a: float) -> float:
    return a


x = float(row.amount)
y = float("nan")
q = float(row.quantity)
z = round(total, 2)
w = round(pct, 2)
v = round(total, 1)
u = abs(a - b) < MONEY_EPSILON
'''


def _gate():
    spec = importlib.util.spec_from_file_location(
        "check_money_float", REPO / "scripts" / "check_money_float.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


MODULE = "backend/app/services/planted_money.py"
SCHEMA = "backend/app/schemas/planted.py"


def git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", *args],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def commit(root: Path, message: str) -> None:
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", message)


@pytest.fixture
def tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A temporary tree with one money module and one schema, and a baseline of what they hold,
    committed as the `origin/main` a branch leaves from."""
    gate = _gate()
    monkeypatch.setattr(gate, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(gate, "MONEY_MODULES", (MODULE,))
    monkeypatch.setattr(gate, "BASELINE", tmp_path / "baseline.json")
    for path, text in ((MODULE, "def f(amount: float) -> None:\n    return None\n"), (SCHEMA, "")):
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(text, encoding="utf-8")
    gate.write_baseline(gate.BASELINE, gate.measure())
    git(tmp_path, "init", "-q", "-b", "main")
    commit(tmp_path, "base")
    git(tmp_path, "update-ref", "refs/remotes/origin/main", "HEAD")
    return gate, tmp_path


def test_each_kind_is_counted_on_a_money_name_and_not_on_a_ratio_or_a_sentinel() -> None:
    counts = _gate().count_source(SOURCE)
    # amount, rate, totals, xs, ratio's parameter `a` and `total`'s return; not share_pct, months or
    # ratio's return. An exchange rate counts: ADR-0045 keeps it as exact decimal text.
    assert counts == {"annotation": 6, "float_call": 1, "round2": 1, "epsilon": 1}


def test_a_size_in_megabytes_or_gigabytes_and_an_angle_are_not_money() -> None:
    source = (
        "class Vacuum:\n"
        "    size_before_mb: float\n"
        "    free_gb: float | None = None\n"
        "\n\n"
        "def _estimate_skew_angle(gray) -> float:\n"
        "    return float(angle)\n"
    )
    assert _gate().count_source(source) == {}


@pytest.mark.parametrize(
    ("name", "exempt"),
    [
        # One not-money word no longer clears a name that is an amount (#2986).
        ("share_price", False),
        ("cost_per_share", False),
        ("amount_per_month", False),
        ("fee_pct_balance", False),
        # A not-money word after the last money word still says what the number is.
        ("budget_used_pct", True),
        ("budget_used_pct_rollup", True),
        ("amount_share", True),
        ("total_count", True),
        # A name without a money word is judged as before.
        ("share_pct", True),
        ("runway_months", True),
        ("days_per_month", True),
        ("per_code_count", True),
        ("amount", False),
        ("per", False),
        ("", False),
    ],
)
def test_one_not_money_word_does_not_clear_a_money_name(name: str, exempt: bool) -> None:
    assert _gate().not_money(name) is exempt


def test_a_money_name_with_a_not_money_word_is_counted() -> None:
    source = (
        "class Holding:\n"
        "    share_price: float\n"
        "    cost_per_share: float | None = None\n"
        "    budget_used_pct: float\n"
    )
    assert _gate().count_source(source) == {"annotation": 2}


ALIASED = '''\
from app.schemas import money
from app.schemas.money import Ratio, Score


class Row(BaseModel):
    confidence: Ratio
    health: Score | None = None
    held: list[Quantity] = []
    value: "TraceValue"
    rate: money.RateNumber
    delta: Mixed
    amount: float
'''


def test_a_not_money_alias_is_counted_by_name_and_not_as_a_float() -> None:
    gate = _gate()
    # One use each; the import names no use. A field typed by an alias is no float annotation:
    # only `amount` is.
    assert gate.count_aliases(ALIASED) == dict.fromkeys(gate.NOT_MONEY_ALIASES, 1)
    assert gate.count_source(ALIASED) == {"annotation": 1}


def test_the_alias_uses_have_a_line_of_their_own_that_reads_zero_without_one(tree, capsys) -> None:
    gate, root = tree
    assert gate.main([]) == 0
    assert "0 use(s) of a not-money alias" in capsys.readouterr().out
    (root / SCHEMA).write_text("class A:\n    share: Ratio\n", encoding="utf-8")
    assert gate.main([]) == 0
    out = capsys.readouterr().out
    assert "1 use(s) of a not-money alias" in out and "Ratio 1" in out


def test_the_real_tree_matches_its_baseline(capsys: pytest.CaptureFixture[str]) -> None:
    assert _gate().main([]) == 0
    out = capsys.readouterr().out
    assert re.search(r"\d+ float annotation", out), out
    assert re.search(r"\d+ use\(s\) of a not-money alias", out), out


@pytest.mark.parametrize(
    ("added", "kind"),
    [
        ("\n\ndef g(balance: float) -> None:\n    return None\n", "annotation"),
        ("\n\nX = float(payload['amount'])\n", "float_call"),
        ("\n\nY = round(spent, 2)\n", "round2"),
        ("\n\nZ = abs(a - b) < MONEY_EPSILON\n", "epsilon"),
    ],
)
def test_one_more_float_on_a_money_path_is_red(tree, capsys, added: str, kind: str) -> None:
    gate, root = tree
    assert gate.main([]) == 0
    with (root / MODULE).open("a", encoding="utf-8") as fh:
        fh.write(added)
    assert gate.main([]) == 1
    out = capsys.readouterr().out
    assert MODULE in out and kind in out


def test_a_float_in_a_new_schema_file_is_red(tree, capsys) -> None:
    gate, root = tree
    (root / "backend/app/schemas/new_money.py").write_text("class A:\n    total: float\n", encoding="utf-8")
    assert gate.main([]) == 1
    assert "backend/app/schemas/new_money.py" in capsys.readouterr().out


def test_a_fall_is_green_and_says_how_to_lower_the_baseline(tree, capsys) -> None:
    gate, root = tree
    (root / MODULE).write_text("def f(amount: int) -> None:\n    return None\n", encoding="utf-8")
    assert gate.main([]) == 0
    out = capsys.readouterr().out
    assert "--lower" in out


def test_lower_writes_the_lower_count_and_never_a_higher_one(tree) -> None:
    gate, root = tree
    (root / MODULE).write_text("def f(amount: int) -> None:\n    return None\n", encoding="utf-8")
    assert gate.main(["--lower"]) == 0
    assert json.loads(gate.BASELINE.read_text(encoding="utf-8"))["files"] == {}
    (root / MODULE).write_text("def f(amount: float, fee: float) -> None:\n    return None\n", encoding="utf-8")
    assert gate.main(["--lower"]) == 1
    assert json.loads(gate.BASELINE.read_text(encoding="utf-8"))["files"] == {}


def test_a_listed_module_that_is_gone_is_red(tree, capsys) -> None:
    gate, root = tree
    (root / MODULE).unlink()
    assert gate.main([]) == 1
    assert MODULE in capsys.readouterr().out


def test_a_missing_baseline_is_red_rather_than_a_pass(tree) -> None:
    gate, _ = tree
    gate.BASELINE.unlink()
    assert gate.main([]) == 1


def test_the_preflight_and_ci_run_it() -> None:
    preflight = (REPO / "scripts" / "release_preflight.sh").read_text(encoding="utf-8")
    assert re.search(r'^\s*run_stage "[^"]+" python3 scripts/check_money_float\.py$', preflight, re.MULTILINE)
    ci = (REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert re.search(r"^\s*run: python3 scripts/check_money_float\.py$", ci, re.MULTILINE)


def _raise(gate, root: Path, message: str | None) -> None:
    """One more float on the money path, the baseline raised to match, and (with a message)
    committed on the branch."""
    (root / MODULE).write_text("def f(amount: float, fee: float) -> None:\n    return None\n", encoding="utf-8")
    gate.write_baseline(gate.BASELINE, gate.measure())
    if message is not None:
        commit(root, message)


def test_a_baseline_raised_in_the_same_commit_without_a_reason_is_red(tree, capsys) -> None:
    gate, root = tree
    _raise(gate, root, "Add a fee")
    assert gate.main([]) == 1
    out = capsys.readouterr().out
    assert f"{MODULE} · annotation: 1 → 2" in out and "Baseline-raised:" in out


def test_a_raise_not_yet_committed_is_red(tree, capsys) -> None:
    gate, root = tree
    _raise(gate, root, None)
    assert gate.main([]) == 1
    assert f"{MODULE} · annotation: 1 → 2" in capsys.readouterr().out


def test_a_raise_the_commit_gives_a_reason_for_passes(tree, capsys) -> None:
    gate, root = tree
    _raise(gate, root, f"Add a fee\n\nBaseline-raised: {MODULE} annotation: the fee arrives as a float from the bank\n")
    assert gate.main([]) == 0
    assert "the fee arrives as a float" in capsys.readouterr().out


@pytest.mark.parametrize(
    "line",
    [
        f"Baseline-raised: {MODULE} annotation:",
        f"Baseline-raised: {MODULE} annotation: because",
        f"Baseline-raised: {MODULE} float_call: the fee arrives as a float",
        "Baseline-raised: backend/app/services/other.py annotation: the fee arrives as a float",
    ],
)
def test_a_reason_that_is_empty_too_short_or_for_another_count_does_not_pass(tree, line: str) -> None:
    gate, root = tree
    _raise(gate, root, f"Add a fee\n\n{line}\n")
    assert gate.main([]) == 1


def test_a_reason_for_every_file_of_a_kind_passes(tree) -> None:
    gate, root = tree
    _raise(gate, root, "Count a new kind\n\nBaseline-raised: * annotation: a kind counted from today on\n")
    assert gate.main([]) == 0


def test_a_tree_that_cannot_name_its_base_says_not_run(tree, capsys) -> None:
    gate, root = tree
    git(root, "update-ref", "-d", "refs/remotes/origin/main")
    assert gate.main([]) == 66
    assert any(line.startswith("NOT RUN") for line in capsys.readouterr().out.splitlines())


def test_to_float_for_unconverted_counts_on_a_money_path_and_anywhere_in_the_app(tree, capsys) -> None:
    gate, root = tree
    source = "from app.core.money import to_float_for_unconverted\n\nX = to_float_for_unconverted(total)\n"
    assert gate.count_source(source) == {"unconverted": 1}
    elsewhere = "backend/app/api/v1/endpoints/rules.py"
    (root / elsewhere).parent.mkdir(parents=True, exist_ok=True)
    (root / elsewhere).write_text(source, encoding="utf-8")
    assert gate.main([]) == 1
    assert f"{elsewhere} · unconverted: 0 → 1" in capsys.readouterr().out


def test_a_tuple_return_counts_whatever_the_function_is_called() -> None:
    source = "def _finalize_amount_sign(amount: float) -> tuple[float, bool]:\n    return amount, True\n"
    assert _gate().count_source(source) == {"annotation": 2}


def test_the_wire_serializer_is_exempt_and_the_rest_of_its_file_is_not(tree, capsys) -> None:
    gate, root = tree
    serializer = root / gate.WIRE_SERIALIZER
    serializer.parent.mkdir(parents=True, exist_ok=True)
    serializer.write_text(
        "def money_number(money: Money) -> float:\n    return float(money.amount)\n", encoding="utf-8"
    )
    assert gate.main([]) == 0
    with serializer.open("a", encoding="utf-8") as fh:
        fh.write("\n\ndef fee(total: float) -> None:\n    return None\n")
    assert gate.main([]) == 1
    assert f"{gate.WIRE_SERIALIZER} · annotation: 0 → 1" in capsys.readouterr().out
