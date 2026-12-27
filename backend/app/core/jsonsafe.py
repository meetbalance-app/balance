"""One definition of "this structure is safe to serialise as JSON".

``fx.to_eur`` yields ``NaN`` for a currency with no exchange rate, and that ``NaN`` travels
through every sum it lands in — deliberately, so a figure becomes unanswerable exactly where its
amounts are added. ``NaN`` is not valid JSON: Python's encoder emits the bare token and a
JavaScript parser throws on it, so anything that serialises a figure has to decide what to do at
that boundary. It lives here rather than in either caller because two copies of one rule drift.

Two callers, one rule:
  * :class:`app.main.FiniteJSONResponse` — the HTTP boundary, the net under the API's own refusals.
  * :mod:`app.services.assistant_agent` — the LLM boundary, where a bare ``NaN`` would otherwise be
    read back by the model as if it were a number and written into a sentence.
"""
from __future__ import annotations

import math
from typing import Any


def finite(value: Any) -> Any:
    """Replace every non-finite float in a JSON-able structure with ``None``."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {k: finite(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [finite(v) for v in value]
    return value
