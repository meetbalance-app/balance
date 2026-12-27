"""`scripts/check_frontend_money_guard.py` sees a sum in minor units as money arithmetic (#1850).

The screens add the API's amounts through the money core now (`sumMinor`, `sumAmounts`,
`addMinor`, `allocateMinor`, `divideMinor` in `lib/money.ts`) instead of `reduce(`. A file that
still adds money must stay a computing file, or the check calls it stale and asks for it to leave
the guard while it adds money on every line it did before. The check runs here over a planted tree.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_frontend_money_guard.py"


def _load():
    spec = importlib.util.spec_from_file_location("check_frontend_money_guard", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _plant(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    files: dict[str, str],
    guarded: list[str],
    by_hand: tuple[str, ...] = (),
):
    """A tree of `files` under components/, and a guard whose generated block names `guarded` and
    whose hand-kept part after it names `by_hand`, closed the way the real rule closes."""
    module = _load()
    for name, text in files.items():
        path = tmp_path / "frontend/src/components" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    guard = tmp_path / "guard.py"
    listed = "".join(f'        "frontend/src/components/{name}",\n' for name in guarded)
    kept = "".join(f'        "frontend/src/components/{name}",\n' for name in by_hand)
    guard.write_text(
        f"[\n        {module.BEGIN}\n{listed}        {module.END}\n{kept}     {module.RULE_END}\n"
        '    ("the next rule", ["frontend/src/components/next.ts"]),\n]\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(module, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(module, "FRONTEND_SRC", tmp_path / "frontend/src")
    monkeypatch.setattr(module, "GUARD", guard)
    return module


@pytest.mark.parametrize(
    "line",
    [
        "const spent = sumAmounts(items.map((r) => r.spent_amount), base);",
        "const total = sumMinor(rows.map((r) => minorOf(r.amount, base)), base);",
        "const ceiling = addMinor(minorOf(row.opening_balance, base), budgeted);",
        "const parts = allocateMinor(minorOf(txn.amount, code), weights);",
        "const average = divideMinor(minorOf(month.total, base), months);",
    ],
)
def test_a_sum_in_minor_units_is_money_arithmetic(tmp_path, monkeypatch, line):
    module = _plant(tmp_path, monkeypatch, {"card.tsx": f"{line}\n"}, ["card.tsx"])
    assert module.computing_files() == {"frontend/src/components/card.tsx": 1}


def test_a_render_of_a_minor_sum_is_not(tmp_path, monkeypatch):
    module = _plant(tmp_path, monkeypatch, {"card.tsx": "const label = formatEur(row.amount);\n"}, [])
    assert module.computing_files() == {}


def test_the_tally_names_the_lines_in_minor_units(tmp_path, monkeypatch, capsys):
    module = _plant(
        tmp_path,
        monkeypatch,
        {
            "card.tsx": "const spent = sumAmounts(items.map((r) => r.spent_amount), base);\n"
            "const max = rows.reduce((m, r) => Math.max(m, r.total), 0);\n"
        },
        ["card.tsx"],
    )
    assert module.main() == 0
    assert "1 frontend file(s) compute on a money field (2 line(s), 1 of them in minor units)" in (
        capsys.readouterr().out
    )


@pytest.mark.parametrize(
    "line",
    [
        "const net = sumAmounts([assetTotals?.total_assets, -assetTotals?.total_liabilities], b);",
        "const gain = sumAmounts([totals.priced_value, -totals.cost], base);",
        "const low = sumAmounts([data.buffer, -data.upcoming_bills], base);",
        "const share = sumAmounts(rows.map((r) => r.value_base), base);",
    ],
)
def test_a_summary_the_server_sent_is_read_as_money(tmp_path, monkeypatch, line):
    # The screens read the server's totals now (#1850): `GET /assets/summary`, `/investments/summary`,
    # `SafeToSpend` and each item's `value_base`. A sum over them is still money arithmetic, or the
    # check calls a file that subtracts two totals a file that no longer computes.
    module = _plant(tmp_path, monkeypatch, {"card.tsx": f"{line}\n"}, ["card.tsx"])
    assert module.computing_files() == {"frontend/src/components/card.tsx": 1}


_COUNT = re.compile(
    r"\b(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen"
    r"|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty)(?:[- ]\w+)?\s+(?:rules?|files?|lines?)\b",
    re.IGNORECASE,
)


@pytest.mark.parametrize("script", ["check_frontend_money_guard.py", "check_help_figure_review.py"])
def test_the_docstring_names_no_count_a_run_measures(script: str) -> None:
    """#1995: the money guard said "seven rules", "20 files" and "thirty-two lines" while the hook
    held twelve rules and a run measured fifteen files and thirty-one lines; the figure review said
    "eight files" and mapped seven. Each run prints its own count, which cannot go stale."""
    doc = (SCRIPT.parent / script).read_text(encoding="utf-8").split('"""')[1]
    assert _COUNT.findall(doc) == []


SUM = "const total = rows.reduce((t, r) => t + r.amount, 0);\n"


def test_a_ts_module_that_computes_is_scanned_and_its_tests_and_declarations_are_not(
    tmp_path, monkeypatch
):
    """#2986: the scan read `*.tsx` only, so a sum split into a `.ts` module left it."""
    module = _plant(
        tmp_path,
        monkeypatch,
        {"window.ts": SUM, "window.test.ts": SUM, "types.d.ts": SUM, "hooks/use-sum.ts": SUM},
        [],
    )
    assert module.computing_files() == {
        "frontend/src/components/hooks/use-sum.ts": 1,
        "frontend/src/components/window.ts": 1,
    }


def test_a_computing_ts_module_named_nowhere_fails(tmp_path, monkeypatch, capsys):
    module = _plant(tmp_path, monkeypatch, {"window.ts": SUM}, [])
    assert module.main() == 1
    assert "- frontend/src/components/window.ts  (1 line(s))" in capsys.readouterr().out


def test_a_computing_module_listed_by_hand_is_guarded(tmp_path, monkeypatch):
    """The hand-kept entries after the generated block guard a file as well as the block does."""
    module = _plant(tmp_path, monkeypatch, {"window.ts": SUM}, [], by_hand=("window.ts",))
    assert module.main() == 0


def test_a_hand_kept_file_that_no_longer_computes_is_not_stale(tmp_path, monkeypatch):
    """The hand-kept part names files the scan cannot see: only the generated block goes stale."""
    module = _plant(tmp_path, monkeypatch, {"room.ts": "export const x = 1;\n"}, [], by_hand=("room.ts",))
    assert module.main() == 0


def test_the_next_rule_does_not_guard_a_money_file(tmp_path, monkeypatch, capsys):
    """Only the frontend-money rule counts: a path in the rule after it is not guarded by it."""
    module = _plant(tmp_path, monkeypatch, {"next.ts": SUM}, [])
    assert module.main() == 1
    assert "- frontend/src/components/next.ts" in capsys.readouterr().out


def test_a_rule_that_does_not_close_after_its_block_fails_closed(tmp_path, monkeypatch):
    module = _plant(tmp_path, monkeypatch, {"window.ts": SUM}, [])
    text = module.GUARD.read_text(encoding="utf-8").replace(module.RULE_END, "]")
    module.GUARD.write_text(text, encoding="utf-8")
    with pytest.raises(SystemExit, match="does not close"):
        module.main()


def test_the_real_guard_names_every_computing_file() -> None:
    """The tree as it stands: every computing `.tsx` and `.ts` file is named by the guard's rule."""
    module = _load()
    assert set(module.computing_files()) <= set(module.listed_files())
