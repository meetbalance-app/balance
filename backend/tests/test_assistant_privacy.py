"""The individual-transactions switch has to hold back individual transactions.

WHAT THE APP PROMISES. With `ASSISTANT_SHARE_TRANSACTIONS` off, Settings → Copilot tells the
reader, in the popover headed with the provider's name:

    The numbers are always computed on this server. The AI provider only receives:
    your question and the conversation · your category and account names, plus a shop
    when your question is about one · the computed totals it needs to phrase the answer

    No transaction rows, and nothing about a shop you did not ask about

The line that matters is the last one, and it is a distinction rather than a list: what you ASK
about, Balance may have to name in order to answer. What you did not ask about does not go at
all. These tests are about the second half.

WHAT WENT UP ANYWAY (#469). The grounding brief is built on every turn and injected ahead of the
question, and its last line is whatever Balance noticed this month. Six of the seven insight kinds
write that as a counterparty, a cent-exact amount and an ISO date — which is an individual
transaction however it is phrased. The same detail reached the provider through the `insights`
tool and through the alert labels in the brief, neither of which was gated either.

`category_trend` is the exception and stays: it names a CATEGORY and two monthly averages, and the
screen promises category names and computed totals.

These tests encode the promise, not the implementation. If a new insight kind is added and nobody
classifies it, `test_every_insight_kind_is_classified` fails — because the default for an
unclassified kind must be to withhold it, and a test that quietly passes on a new kind would be
the same failure this whole change is about.
"""

from __future__ import annotations

from datetime import date

import pytest

from app.schemas.dashboard import Insight
from app.services.insights import (
    CATEGORY_LEVEL_KINDS,
    TRANSACTION_LEVEL_KINDS,
    without_transaction_detail,
)

_MERCHANT = "SYNTHETIC COUNTERPARTY LTD"


def _insight(kind: str, *, detail: str, merchant: str | None = None) -> Insight:
    return Insight(
        base_currency="EUR",
        id=f"{kind}:test",
        kind=kind,
        severity="notice",
        title="headline",
        detail=detail,
        merchant=merchant,
        score=1.0,
        as_of=date(2026, 3, 20),
    )


def test_transaction_level_kinds_are_withheld() -> None:
    """Every kind whose detail can name a counterparty is dropped when the switch is off."""
    items = [
        _insight(kind, detail=f"{_MERCHANT} charged EUR 13.99 on 2026-03-14", merchant=_MERCHANT)
        for kind in sorted(TRANSACTION_LEVEL_KINDS)
    ]
    assert without_transaction_detail(items) == []


def test_category_trend_survives() -> None:
    """The one kind that names a category and two monthly averages is what the screen promises."""
    kept = _insight("category_trend", detail="You're spending more on Groceries: about EUR 300/month")
    assert without_transaction_detail([kept]) == [kept]


@pytest.mark.parametrize("kind", sorted(CATEGORY_LEVEL_KINDS))
def test_category_level_kinds_survive(kind: str) -> None:
    """A category and its computed totals, or the share of income kept, is what the screen
    promises: the category trend and the Insights page's four findings."""
    kept = _insight(kind, detail="Groceries was EUR 245 above its normal of EUR 155 a month")
    assert without_transaction_detail([kept]) == [kept]


def test_no_kind_is_both() -> None:
    """A kind is classified once: on both lists its fate would be whichever list is read."""
    assert not CATEGORY_LEVEL_KINDS & TRANSACTION_LEVEL_KINDS


def test_every_insight_kind_is_classified() -> None:
    """A new kind nobody classified must be WITHHELD, not waved through.

    The classification lives in one place so the two can never drift: any kind the detector can
    emit is either named as transaction-level or as category-level. Adding a detector without
    deciding which it is fails here rather than silently sending a counterparty to a cloud
    provider.
    """
    import inspect
    import re

    from app.services import insights as insights_module

    emitted = set(re.findall(r'kind="([a-z_]+)"', inspect.getsource(insights_module)))
    assert emitted, "no insight kinds found — this test is looking in the wrong place"
    unclassified = emitted - TRANSACTION_LEVEL_KINDS - CATEGORY_LEVEL_KINDS
    assert not unclassified, (
        f"insight kind(s) {sorted(unclassified)} are neither classified as transaction-level nor "
        "as category-level. Decide, in insights.TRANSACTION_LEVEL_KINDS or CATEGORY_LEVEL_KINDS — "
        "the safe answer is the first."
    )


@pytest.mark.asyncio
async def test_brief_withholds_counterparty_when_switch_is_off(db_session, monkeypatch) -> None:
    """The always-on grounding brief carries no counterparty while the switch is off."""
    from app.services import assistant_agent

    async def _fake_detect(db, *, reference, limit):  # noqa: ANN001, ARG001
        return [
            _insight(
                "new_recurring",
                detail=f"A new recurring charge started on 2026-03-14: {_MERCHANT}, "
                "about EUR 13.99/month (EUR 168/year).",
                merchant=_MERCHANT,
            )
        ]

    monkeypatch.setattr("app.services.insights.detect_insights", _fake_detect)

    brief = await assistant_agent._recent_brief(
        db_session, date(2026, 3, 20), share_transactions=False
    )
    assert _MERCHANT not in brief
    assert "13.99" not in brief
    assert "2026-03-14" not in brief


@pytest.mark.asyncio
async def test_brief_keeps_counterparty_when_switch_is_on(db_session, monkeypatch) -> None:
    """With the switch on the reader has chosen this, and the line is worth having."""
    from app.services import assistant_agent

    async def _fake_detect(db, *, reference, limit):  # noqa: ANN001, ARG001
        return [
            _insight(
                "new_recurring",
                detail=f"A new recurring charge started on 2026-03-14: {_MERCHANT}.",
                merchant=_MERCHANT,
            )
        ]

    monkeypatch.setattr("app.services.insights.detect_insights", _fake_detect)

    brief = await assistant_agent._recent_brief(
        db_session, date(2026, 3, 20), share_transactions=True
    )
    assert _MERCHANT in brief


@pytest.mark.asyncio
async def test_insights_tool_withholds_counterparty_when_switch_is_off(
    db_session, monkeypatch
) -> None:
    """The tool is the other door to the same data, and it was ungated too."""
    from app.services import assistant_agent

    async def _fake_detect(db, *, reference, limit):  # noqa: ANN001, ARG001
        return [
            _insight("large_unusual", detail=f"EUR 900 at {_MERCHANT}", merchant=_MERCHANT),
            _insight("category_trend", detail="You're spending more on Groceries"),
        ]

    monkeypatch.setattr("app.services.insights.detect_insights", _fake_detect)

    items = await assistant_agent._insights(
        db_session, date(2026, 3, 20), {}, share_transactions=False
    )
    assert all(_MERCHANT not in str(item) for item in items)
    assert [i["kind"] for i in items] == ["category_trend"]


@pytest.mark.asyncio
async def test_explain_withholds_the_payments_behind_the_total(db_session, monkeypatch) -> None:
    """`explain` answers "why was this month expensive?" and used to answer it with names.

    Two of its keys are transaction rows wearing a summary's clothes: `one_offs` carries
    `counterparty_name or description` with an amount and a booking date, and `new_recurring`
    carries a merchant label with the date it started. Neither was gated. The registry test in
    test_egress_registries.py found this, not a person reading — which is the argument for the
    registry.

    What survives is the period, the totals and the category movers, and that is most of the
    answer. What goes is the list of individual payments behind it.
    """
    from app.services import assistant_agent

    async def _fake_explanation(db, *, date_from, to_date=None, **kwargs):  # noqa: ANN001, ARG001
        return {
            "period": {"from": "2026-03-01", "to": "2026-03-31"},
            "total": 1200.0,
            "category_movers": [{"category": "Groceries", "delta": 80.0}],
            "one_offs": [{"label": _MERCHANT, "amount": 900.0, "date": "2026-03-14"}],
            "new_recurring": [{"label": _MERCHANT, "monthly": 13.99, "since": "2026-03-14"}],
        }

    monkeypatch.setattr(
        "app.services.assistant.build_spending_explanation",
        lambda db, **kw: _fake_explanation(db, date_from=kw.get("date_from")),
    )

    off = await assistant_agent._explain(
        db_session, date(2026, 3, 20), {}, share_transactions=False
    )
    assert "one_offs" not in off
    assert "new_recurring" not in off
    assert _MERCHANT not in str(off)
    # The answer is still an answer.
    assert off["total"] == 1200.0
    assert off["category_movers"]

    on = await assistant_agent._explain(
        db_session, date(2026, 3, 20), {}, share_transactions=True
    )
    assert _MERCHANT in str(on)
