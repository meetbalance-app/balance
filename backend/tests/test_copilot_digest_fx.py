"""#252 — the digest ranks categories on EUR, and refuses to rank on a figure it could not convert.

`_category_totals` raw-summed `Transaction.amount` per category: a foreign amount folded in 1:1,
so "your biggest category this week" could name the wrong category, and a mover's delta could be
a difference between two numbers in different currencies. It was also split-blind — a split
transaction charged its whole amount to the parent's category.

The second half is the withheld-figure discipline. `fx.to_eur` yields NaN when a rate is missing,
which composes through `sum()` — but not through the constructs built on COMPARISON. `max()`
never replaces its running maximum with NaN, and `abs(delta) >= 10` is False, so an unconvertible
category silently lost its place in the ranking and the digest read as if it had been measured.
And `json.dumps` writes a bare `NaN`, which is not valid JSON for whoever consumes the facts.
"""
from __future__ import annotations

import json
import math
from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services.copilot_digest import build_digest

pytestmark = pytest.mark.asyncio


async def _seed(db: AsyncSession, *, with_usd_rate: bool) -> None:
    rows: list[object] = [
        Account(id="d_eur", iban="NL00DEUR000000001", name="Main", balance=0.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True),
        Account(id="d_usd", iban="NL00DUSD000000001", name="Travel", balance=0.0,
                currency="USD", is_active=True, is_manual=False, is_own_account=True),
        Category(id="cat_small", name="Small"),
        Category(id="cat_big", name="Big"),
    ]
    if with_usd_rate:
        rows.append(ExchangeRate(currency="USD", rate=0.5, source="test"))  # 1 USD = 0.50 EUR
    db.add_all(rows)
    await db.flush()
    today = date.today()
    db.add_all(
        [
            # 300 EUR of real spend…
            Transaction(id="d1", account_id="d_eur", booking_date=today, value_date=today,
                        amount=-300.0, currency="EUR", category_id="cat_small",
                        counterparty_name="Shop", is_internal_transfer=False),
            # …against 400 USD, which is only 200 EUR. Raw-summed, USD wins and is named "biggest".
            Transaction(id="d2", account_id="d_usd", booking_date=today, value_date=today,
                        amount=-400.0, currency="USD", category_id="cat_big",
                        counterparty_name="Shop", is_internal_transfer=False),
        ]
    )
    await db.flush()


async def test_the_biggest_category_is_decided_in_euros(db_session: AsyncSession) -> None:
    await _seed(db_session, with_usd_rate=True)

    digest = await build_digest(db_session, period="week")

    top = digest.facts["top_category"]
    assert top is not None
    assert top["name"] == "Small", "400 USD at 0.50 is 200 EUR — less than 300 EUR"
    assert top["amount"] == pytest.approx(300.0)


async def test_an_unconvertible_category_withholds_the_ranking(db_session: AsyncSession) -> None:
    """No USD rate: the USD category's total is unmeasured, so it cannot be compared. Naming the
    EUR one 'biggest' would be a guess dressed as a measurement — `max` silently did exactly
    that, because every comparison against NaN is False."""
    await _seed(db_session, with_usd_rate=False)

    digest = await build_digest(db_session, period="week")

    assert digest.facts["top_category"] is None, "a ranking with an unmeasured member is withheld"
    assert digest.facts["amounts_unmeasured"] is True, "and the digest says so rather than hiding it"


async def test_the_facts_are_always_valid_json(db_session: AsyncSession) -> None:
    """`json.dumps` writes a bare NaN token, which no strict JSON parser accepts — so a missing
    rate turned the digest's own payload into something its consumer cannot read."""
    await _seed(db_session, with_usd_rate=False)

    digest = await build_digest(db_session, period="week")

    encoded = json.dumps(digest.facts)
    json.loads(encoded, parse_constant=_reject)
    assert not any(
        isinstance(v, float) and not math.isfinite(v) for v in digest.facts.values()
    ), digest.facts


def _reject(token: str) -> float:
    raise AssertionError(f"non-finite token {token!r} reached the digest facts")
