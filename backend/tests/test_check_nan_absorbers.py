"""The gate's failure path, executed.

`design-system.md`: "A gate that has never been red measures nothing… write the gate, break the
thing on purpose, watch it go red, then put the thing back." A planted fault does that once, by
hand, at the moment of writing. These run it on every commit, which matters more here than usual:
the escape hatch has already been widened once (the annotation may sit anywhere in the comment
block above, not just one line up), and a widening is precisely the kind of change that can turn a
gate green by accident.

So both halves are pinned — that it FIRES on each absorbing shape, and that the exemption reaches
the annotation without reaching the statement next door.
"""
from __future__ import annotations

import ast
import importlib.util
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "check_nan_absorbers", Path(__file__).resolve().parents[1] / "scripts" / "check_nan_absorbers.py"
)
assert _SPEC and _SPEC.loader
_MODULE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MODULE)


def _findings(source: str) -> list[tuple[int, str, str]]:
    visitor = _MODULE._Absorbers("probe.py", source)
    visitor.visit(ast.parse(source))
    return visitor.findings


@pytest.mark.parametrize(
    "source",
    [
        "x = max(0.0, value)",
        "x = min(1.0, value)",
        "x = value or 0.0",
        "x = float(part.get('amount') or 0.0)",
        # ANY float bound absorbs, not just zero: `max(1.5, nan)` is 1.5 for the same reason.
        "x = max(1.5, value)",
    ],
)
def test_the_absorbing_shapes_are_caught(source: str) -> None:
    assert _findings(source), f"the gate stayed silent on: {source}"


@pytest.mark.parametrize(
    "source",
    [
        # An INT literal is a count, not money — `max(0, days_total - days_elapsed)`.
        "x = max(0, remaining_days)",
        "x = float(total or 0)",
        # Not a zero at all.
        "x = value or None",
    ],
)
def test_counts_and_non_zero_defaults_are_left_alone(source: str) -> None:
    """The float/int distinction is the whole signal-to-noise design: keying on it dropped 26
    correct SQL coercions, and a gate that cries wolf gets ignored."""
    assert not _findings(source), f"false positive on: {source}"


def test_the_annotation_works_on_the_line() -> None:
    assert not _findings("x = max(0.0, value)  # nan-ok: days, not money")


def test_the_annotation_works_one_line_above() -> None:
    assert not _findings("# nan-ok: days, not money\nx = max(0.0, value)")


def test_the_annotation_works_anywhere_in_the_comment_block_above() -> None:
    """THE CASE THAT WAS RED AND SHOULD NOT HAVE BEEN, twice in one day — the second time inside
    a patch written to fix the first. A reason worth giving rarely fits on one line."""
    source = (
        "# nan-ok: split parts are validated to reconcile to the parent, so a part without\n"
        "# an amount is invalid data rather than a withheld amount.\n"
        "x = float(part.get('amount') or 0.0)"
    )
    assert not _findings(source)


def test_the_exemption_does_not_reach_past_a_line_of_code() -> None:
    """The walk stops at the first non-comment line, so a comment block always belongs to the
    statement directly beneath it — an annotation cannot discharge the next absorber down."""
    source = (
        "# nan-ok: this reason is about the line below it\n"
        "a = max(0.0, first)\n"
        "b = max(0.0, second)\n"
    )
    found = _findings(source)
    assert len(found) == 1, "exactly one of the two is exempt"
    assert found[0][0] == 3, "and it is the SECOND that is still reported"


def test_a_blank_line_between_comment_and_code_does_not_exempt() -> None:
    assert _findings("# nan-ok: orphaned by the blank line\n\nx = max(0.0, value)")


@pytest.mark.parametrize(
    "source",
    [
        # The conditional (#1957): `nan > eps` is False, so the else runs and NaN reads as zero.
        "x = value if value > eps else 0.0",
        # The issue's own spelling: an explicit NaN test hands back an int zero.
        "x = 0 if math.isnan(value) else value",
        "x = 0.0 if isnan(value) else value",
        # The exact-money spellings: a withheld figure (None) becomes a confident zero.
        "x = figure if figure is not None else zero",
        "x = Decimal(0) if figure is None else figure.amount",
        "x = figure or zero",
        "x = figure or Money(Decimal(0), base)",
        "x = figure or from_minor(0, base)",
        "x = max(Decimal(0), value)",
        "x = max(value, Decimal('0'))",
        "x = min(zero, figure)",
        # An int zero is a count, except beside an amount.
        "x = max(0, to_minor(figure))",
        "x = max(0, -figure.amount)",
        "x = 0 if figure is None else to_minor(figure)",
    ],
)
def test_the_conditional_and_the_exact_money_shapes_are_caught(source: str) -> None:
    assert _findings(source), f"the gate stayed silent on: {source}"


@pytest.mark.parametrize(
    "source",
    [
        # A count stays a count in a conditional too.
        "x = planned.count if planned else 0",
        "x = 0 if days is None else days",
        "x = max(1, to_minor(figure))",
        "x = figure if figure is not None else None",
        # A dict default is no coercion: a key nobody wrote is "nothing came back", not withheld.
        "x = refunds.get(cid, zero)",
    ],
)
def test_counts_and_non_zero_branches_are_left_alone(source: str) -> None:
    assert not _findings(source), f"false positive on: {source}"


@pytest.mark.parametrize(
    "source",
    [
        "x = max(0.0, value)  # nan-ok:",
        "x = value or 0.0  # nan-ok:   ",
        "# nan-ok:\nx = max(0.0, value)",
    ],
)
def test_an_annotation_without_a_reason_exempts_nothing(source: str) -> None:
    """The docstring always said a reason is required; `_escaped` only looked for the marker."""
    assert _findings(source), f"an empty `nan-ok:` exempted: {source!r}"


def test_the_four_money_modules_and_the_board_endpoint_are_guarded() -> None:
    for rel in (
        "app/services/budget_rollover.py",
        "app/services/budget_planned.py",
        "app/services/age_of_money.py",
        "app/services/reconciliation.py",
        # The refund segment of a board row read a withheld refund as zero here (#1957).
        "app/api/v1/endpoints/budgets.py",
    ):
        assert rel in _MODULE.GUARDED, f"{rel} is outside the gate"


def _run_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: str, untriaged: int | None
) -> int:
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "probe.py").write_text(source, encoding="utf-8")
    monkeypatch.setattr(_MODULE, "BACKEND", tmp_path)
    monkeypatch.setattr(_MODULE, "GUARDED", ["app/probe.py"])
    counts = {} if untriaged is None else {"app/probe.py": untriaged}
    monkeypatch.setattr(_MODULE, "UNTRIAGED", counts, raising=False)
    return int(_MODULE.main())


_TWO_EXACT = "a = first or zero\nb = second if second is not None else zero\n"


def test_an_untriaged_module_passes_at_its_recorded_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _run_gate(tmp_path, monkeypatch, _TWO_EXACT, untriaged=2) == 0


def test_a_fall_passes_and_asks_for_the_lower_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _run_gate(tmp_path, monkeypatch, _TWO_EXACT, untriaged=3) == 0
    assert "app/probe.py: 2, recorded 3" in capsys.readouterr().out


def test_an_untriaged_module_fails_when_its_count_rises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _run_gate(tmp_path, monkeypatch, _TWO_EXACT, untriaged=1) == 1
    assert "app/probe.py:2" in capsys.readouterr().err, "every finding is listed, to be read"


def test_a_triaged_module_fails_on_any_exact_shape(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _run_gate(tmp_path, monkeypatch, _TWO_EXACT, untriaged=None) == 1


def test_the_float_shapes_are_never_untriaged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The count covers only the shapes #1957 added; the two that were enforced stay enforced."""
    assert _run_gate(tmp_path, monkeypatch, "x = max(0.0, value)\n", untriaged=5) == 1


def test_every_untriaged_module_is_guarded_and_none_of_the_newly_added_is() -> None:
    untriaged = getattr(_MODULE, "UNTRIAGED", None)
    assert untriaged is not None, "the count of shapes not yet triaged is missing"
    assert set(untriaged) <= set(_MODULE.GUARDED)
    assert not set(untriaged) & {
        "app/services/budget_rollover.py",
        "app/services/budget_planned.py",
        "app/services/age_of_money.py",
        "app/services/reconciliation.py",
        "app/api/v1/endpoints/budgets.py",
    }
