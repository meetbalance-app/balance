"""A withheld figure's trace is stamped on the app's clock, like every other trace (#1560).

Every producer stamps ``computed_at`` with ``now_local()``; the three constructors of a withheld
trace used the host's naive ``datetime.now()``, which serialises without an offset and in whatever
zone the host runs.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest

from app.core.timezone import local_tz
from app.schemas.figure_trace import (
    FigureTrace,
    withheld_for_absent_balance,
    withheld_for_fx,
    withheld_for_unverified_card,
)

_CONSTRUCTORS: dict[str, Callable[[], FigureTrace]] = {
    "fx": lambda: withheld_for_fx("dashboard.net_worth", "net_worth.v1", ["AED"], base="EUR", count=1),
    "card": lambda: withheld_for_unverified_card("dashboard.net_worth", "net_worth.v1", base="EUR", count=1),
    "balance": lambda: withheld_for_absent_balance("dashboard.net_worth", "net_worth.v1", base="EUR", count=1),
}


@pytest.mark.parametrize("kind", sorted(_CONSTRUCTORS))
def test_a_withheld_trace_is_stamped_in_local_time(kind: str) -> None:
    trace = _CONSTRUCTORS[kind]()
    assert trace.computed_at.tzinfo == local_tz()
