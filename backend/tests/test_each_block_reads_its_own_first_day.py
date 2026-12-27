"""Each block of a report says where ITS data begins, inside its own scope (#2106, item 6).

The planner asks the source for its first booking once per render and keeps the answer, and it kept
one answer for every block that reads transactions, whatever the block's scope: a cash-flow block
(the linked accounts only) and a top-merchants block (hand-kept accounts too) in one report shared
the first block's first day. A hand-kept payment from January before a bank linked in March: the
merchants block said its data began in March, or the cash-flow block said January, whichever came
first in the report.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.report_planner import build_report_render_payload
from app.services.report_templates import validate_template_config

pytestmark = pytest.mark.asyncio

_FROM = date(2026, 1, 1)
_TO = date(2026, 6, 30)
#: The first booking on the hand-kept account, and the first on the linked one.
_HAND_KEPT_FIRST = date(2026, 1, 15)
_LINKED_FIRST = date(2026, 3, 10)

_CASHFLOW = {"key": "cashflow_by_category", "dimensions": ["category"], "metrics": ["expense"]}
_MERCHANTS = {"key": "top_merchants", "dimensions": ["merchant"], "metrics": ["amount"]}


def _txn(tid: str, account: str, day: date, amount: float, name: str) -> Transaction:
    return Transaction(
        id=tid, account_id=account, booking_date=day, value_date=day, amount=amount, currency="EUR",
        counterparty_name=name, is_internal_transfer=False,
    )


async def _seed(db: AsyncSession) -> None:
    db.add_all([
        Account(id="acc_bank_2106", iban="NL00BANK0000002106", name="Bank", balance=0.0, currency="EUR",
                is_active=True, is_manual=False, is_own_account=True),
        Account(id="acc_hand_2106", iban="MANUAL-CASH-2106", name="Cash", balance=0.0, currency="EUR",
                is_active=True, is_manual=True, is_own_account=True, manual_account_kind="cash"),
    ])
    await db.flush()
    db.add_all([
        _txn("t_hand_2106", "acc_hand_2106", _HAND_KEPT_FIRST, -20.0, "Market"),
        _txn("t_bank_2106", "acc_bank_2106", _LINKED_FIRST, -30.0, "Bakery"),
        _txn("t_bank2_2106", "acc_bank_2106", date(2026, 4, 2), -40.0, "Bakery"),
    ])
    await db.commit()


async def _data_from(db: AsyncSession, sources: list[dict[str, Any]]) -> dict[str, str | None]:
    """Each block's `data_from`, by its source key, from one report holding them in this order."""
    config = {
        "layout": [{"widgetId": f"w{n}", "x": 0, "y": 4 * n, "w": 12, "h": 4} for n in range(len(sources))],
        "widgets": [
            {"id": f"w{n}", "type": "table", "datasource": source} for n, source in enumerate(sources)
        ],
    }
    payload = await build_report_render_payload(
        db=db, config_json=validate_template_config(config), from_date=_FROM, to_date=_TO,
        runtime_filters={},
    )
    assert not payload["warnings"], payload["warnings"]
    return {
        widget["datasource_key"]: widget["question"]["data_from"]
        for widget in payload["resolved_widgets"]
    }


@pytest.mark.parametrize("order", ["cash flow first", "merchants first"])
async def test_each_block_names_the_first_day_of_its_own_scope(db_session: AsyncSession, order: str) -> None:
    await _seed(db_session)
    sources = [_CASHFLOW, _MERCHANTS] if order == "cash flow first" else [_MERCHANTS, _CASHFLOW]

    data_from = await _data_from(db_session, sources)

    assert data_from["cashflow_by_category"] == _LINKED_FIRST.isoformat(), "the linked accounts' first day"
    assert data_from["top_merchants"] == _HAND_KEPT_FIRST.isoformat(), "the hand-kept payment counts here"


async def test_two_blocks_of_one_scope_still_share_the_one_answer(db_session: AsyncSession) -> None:
    """The control: two blocks of the cash-flow scope name the same day, the first booking on the
    linked accounts, as each one alone does."""
    await _seed(db_session)
    trend = {"key": "income_vs_expense_trend", "dimensions": ["month"], "metrics": ["income", "expense"]}

    data_from = await _data_from(db_session, [_CASHFLOW, trend])

    assert data_from == {
        "cashflow_by_category": _LINKED_FIRST.isoformat(),
        "income_vs_expense_trend": _LINKED_FIRST.isoformat(),
    }
