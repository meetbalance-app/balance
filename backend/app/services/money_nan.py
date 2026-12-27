"""NaN-safe arithmetic, so a withheld amount stays withheld.

`fx.to_eur` yields ``NaN`` when a rate is missing, and the reason that was chosen over an exception
or a second return type is that it COMPOSES: ``sum()`` of anything containing ``NaN`` is ``NaN``, so
a figure becomes unanswerable at the place its amounts are added, and every figure the currency
does not touch keeps its value.

That composition has exactly one hole, and Python is silent about it. ``NaN`` fails every
comparison, so the constructs built on comparison keep their OTHER operand:

    max(0.0, nan) == 0.0      # `nan > 0.0` is False, so `max` never replaces its running maximum
    min(1.0, nan) == 1.0      # the same, one bound up — absorption to the MAXIMUM
    nan > MONEY_EPSILON       # False, so `x if x > eps else 0.0` takes the else

Every one of those turns a refusal back into a measurement, and the measurement it invents is a
confident zero — precisely the figure the refusal exists to prevent. Measured on the read paths:
one `max(0.0, …)` in the burn baseline made an unconvertible month count as a month in which
nothing was spent, which lowered the burn and therefore reported the buffer as lasting LONGER than
it does.

These are the NaN-safe forms. `scripts/check_nan_absorbers.py` is what keeps the bare ones from
coming back into the money modules.
"""
from __future__ import annotations

import math
from collections.abc import Iterable


def floor_money(value: float, lo: float = 0.0) -> float:
    """``max(lo, value)``, except that a withheld amount stays withheld.

    The argument order of the bare form is what makes it dangerous: ``max(0.0, nan)`` is ``0.0``
    but ``max(nan, 0.0)`` is ``nan``, so the same expression means two different things depending
    on which operand was typed first. This one does not care."""
    return value if math.isnan(value) else max(lo, value)


def clamp_money(value: float, lo: float, hi: float) -> float:
    """``value`` held between ``lo`` and ``hi``, except that a withheld amount stays withheld."""
    return value if math.isnan(value) else max(lo, min(hi, value))


def money_max(left: float, right: float) -> float:
    """The larger of two amounts — unless either is withheld, in which case so is the answer.

    "At least the baseline, but never less than what has already come in" is only answerable when
    both halves are. The bare ``max`` silently picks whichever operand happens not to be ``NaN``,
    so which half a withheld figure returned decided the outcome."""
    return math.nan if math.isnan(left) or math.isnan(right) else max(left, right)


def any_unmeasured(values: Iterable[float | None]) -> bool:
    """True when any value is not a finite number, ``None`` included.

    ``None`` and ``NaN`` are the same fact reaching the caller by two routes — a figure the server
    withheld, and an amount the conversion refused — and a series containing either is equally
    unanswerable. Callers must not "clean" a series by dropping the holes: an average over the
    points that happened to survive is a confident answer to a question nobody could answer.

    NEEDED BECAUSE PROPAGATION IS NOT ENOUGH for a trimmed mean. Sorting does not order ``NaN`` —
    it lands wherever insertion order left it — so dropping the first and last entry can drop the
    ``NaN`` itself and return a finite average of the months that happened to survive. That is a
    lie with no symptom. A series is therefore tested BEFORE it is ordered, not after."""
    return any(value is None or not math.isfinite(value) for value in values)
