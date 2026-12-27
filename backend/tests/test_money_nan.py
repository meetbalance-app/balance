"""A withheld amount must survive the arithmetic that surrounds it.

`fx.to_eur` yields NaN when a rate is missing, and NaN composes on its own through `sum()` — that
is the whole reason it was chosen over an exception or a second return type. But it does NOT
survive `max()`, `min()` or a comparison, and Python is silent about it:

    max(0.0, nan) == 0.0      # `nan > 0.0` is False, so max keeps its first argument
    min(1.0, nan) == 1.0      # same, one bound up
    nan > 0.005               # False, so a `... if ... else 0.0` takes the else

Each of those turns a refusal back into a measurement, and the measurement it invents is a
confident zero — the exact figure the refusal exists to prevent. These helpers are the NaN-safe
forms; `scripts/check_nan_absorbers.py` is what stops the bare ones coming back.
"""
from __future__ import annotations

import math

import pytest

from app.services.money_nan import any_unmeasured, clamp_money, floor_money, money_max


def test_bare_max_absorbs_a_withheld_amount() -> None:
    """The defect itself, pinned. If this ever fails, Python changed and the helpers can go."""
    assert max(0.0, math.nan) == 0.0
    assert min(1.0, math.nan) == 1.0
    assert (math.nan > 0.005) is False


def test_floor_money_keeps_a_withheld_amount_withheld() -> None:
    assert math.isnan(floor_money(math.nan))
    assert math.isnan(floor_money(math.nan, -100.0))


def test_floor_money_still_floors_a_real_amount() -> None:
    assert floor_money(-5.0) == 0.0
    assert floor_money(12.5) == pytest.approx(12.5)
    assert floor_money(-5.0, -10.0) == pytest.approx(-5.0)


def test_clamp_money_keeps_a_withheld_amount_withheld() -> None:
    """`_clamp01(nan)` used to return 1.0 — absorption to the MAXIMUM, which scored an
    unmeasurable income as perfect visibility and raised the forecast's confidence level."""
    assert math.isnan(clamp_money(math.nan, 0.0, 1.0))


def test_clamp_money_still_clamps_a_real_amount() -> None:
    assert clamp_money(-0.5, 0.0, 1.0) == 0.0
    assert clamp_money(1.5, 0.0, 1.0) == 1.0
    assert clamp_money(0.25, 0.0, 1.0) == pytest.approx(0.25)


def test_money_max_refuses_when_either_half_is_withheld() -> None:
    """"At least the baseline, but never less than what already came in" is only answerable when
    both halves are. The bare `max` picks whichever operand happens not to be NaN, so which side
    the withheld figure landed on decided the answer."""
    assert math.isnan(money_max(math.nan, 100.0))
    assert math.isnan(money_max(100.0, math.nan))
    assert money_max(100.0, 250.0) == pytest.approx(250.0)


def test_any_unmeasured_finds_the_one_bad_month() -> None:
    """A trimmed mean cannot rely on NaN propagating: the trim may CUT the NaN out and return a
    finite, wrong number. So a series is tested before it is ordered, not after."""
    assert any_unmeasured([1.0, 2.0, math.nan, 4.0]) is True
    assert any_unmeasured([math.inf]) is True
    assert any_unmeasured([1.0, 2.0, 3.0]) is False
    assert any_unmeasured([]) is False


def test_a_trimmed_mean_would_have_hidden_the_hole() -> None:
    """Why `any_unmeasured` exists rather than trusting propagation, shown on the real shape:
    sorting puts the NaN wherever insertion order left it, and dropping the first and last can
    drop it entirely."""
    values = [math.nan, 1.0, 2.0, 3.0, 4.0]
    ordered = sorted(values)[1:-1]
    assert not any(math.isnan(v) for v in ordered), "the NaN was trimmed away — a finite lie"
    assert any_unmeasured(values) is True, "but the series was never answerable"
