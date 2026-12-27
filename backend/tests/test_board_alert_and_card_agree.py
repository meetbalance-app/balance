"""The board, the overrun alert and the dashboard card say the same thing about one budget (#1020).

Owner's decision of 12 September 2026, in three sentences. The alert and the envelope board read
one window — the alert used to clamp its window to today while the board never did. The alert and
the dashboard budget card read the DERIVED opening from `budget_rollover.derived_board`, the one the
board serialises — both used to read the stored `opening_balance` column, which B2 had already
retired from the board. And a test in a RUNNING month demands the same figure from all three.

THAT WINDOW ENDS TODAY (#1578, the owner's decision of 27 September 2026). From #1020 it was the
whole calendar month, a booking dated later in the month than today included; now the board and
the alert stop at today in the running month, as the category figures do, so the card's running
month — the 1st up to today, what the dashboard asks for — gives the same total as well.

The shape is the one `test_the_board_reads_the_running_balance.py` uses: the stored opening is a
figure no reading of the data supports (9999), so a reader that still consults the column cannot
land on the right answer by luck. "Today" is pinned to 10 September 2026, and one booking sits on
the month's last day: a reader that counts the whole calendar month still has it.

Shown able to fail: over the whole calendar month the board and the alert read 360 against the
card's 280 and the alert fired critical at 120 %; before #1020 the alert and the card read the
column, a limit and an effective budget of 10 099.


SINCE #1236 (20 September 2026) THE CARD EQUALITY IS FOR MONEY OUT. The board's Spent is net of
refunds; the card's `total` sums outflows and the help names the difference. This fixture holds
no refund, so all three still say one figure; a refund month would part card and board by the
refund, on purpose.
"""

from __future__ import annotations

from datetime import date

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.schemas.money import money_number
from app.services.alerts import detect_alerts
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency

pytestmark = pytest.mark.asyncio

_CID = "cat_agree"
_PREVIOUS, _CURRENT = "2026-08", "2026-09"
_NOW = "2026-09-10 12:00:00"


async def _seed(db: AsyncSession, base: str) -> None:
    db.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db.add(
        Account(
            id="acc_agree", iban="NL91SPNAGREE0001", name="Payment account",
            balance=0.0, currency=base, is_active=True, is_manual=False, is_own_account=True,
        )
    )
    # The test database ships budgeted categories; a board holding them measures theirs too.
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db.add(Category(id=_CID, name="Agree", monthly_budget=100.0))
    await db.flush()

    # Last month: 300 assigned, 100 spent -> 200 available, which is this month's opening.
    db.add(
        BudgetEnvelope(
            id="env_agree_prev", month_key=_PREVIOUS, category_id=_CID,
            opening_balance=0.0, budgeted_amount=300.0, spent_amount=100.0,
            rollover_in=0.0, rollover_out=0.0, closing_balance=200.0, status="closed",
        )
    )
    # This month: 100 assigned. THE STORED OPENING IS A LIE (9999) so a reader on the column shows.
    # Closed on purpose: `ensure_month_envelopes` refolds open rows and would repair the poison.
    db.add(
        BudgetEnvelope(
            id="env_agree_now", month_key=_CURRENT, category_id=_CID,
            opening_balance=9999.0, budgeted_amount=100.0, spent_amount=8888.0,
            rollover_in=0.0, rollover_out=0.0, closing_balance=-1111.0, status="closed",
        )
    )
    for tid, day, amount in (
        ("txn_agree_prev", date(2026, 8, 5), -100.0),
        ("txn_agree_early", date(2026, 9, 5), -280.0),
        # Dated on the LAST day of the running month: a scheduled debit the bank pre-booked.
        ("txn_agree_late", date(2026, 9, 30), -80.0),
    ):
        db.add(
            Transaction(
                id=tid, account_id="acc_agree", booking_date=day, value_date=day,
                amount=amount, currency=base, category_id=_CID,
                counterparty_name="Winkel", is_internal_transfer=False,
            )
        )
    await db.commit()


@time_machine.travel(_NOW, tick=False)
async def test_board_alert_and_card_give_one_figure_in_a_running_month(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed(db_session, str(base_currency))

    board = (await client.get("/api/v1/budgets/envelopes", params={"month_key": _CURRENT})).json()
    row = next(item for item in board["items"] if item["category_id"] == _CID)
    assert row["opening_balance"] == pytest.approx(200.0)
    assert row["spent_amount"] == pytest.approx(280.0), "the board stops at today (#1578)"

    alerts = await detect_alerts(db_session, low_balance_threshold=0.0)
    overrun = [a for a in alerts if a.kind == "budget_overrun" and a.category_id == _CID]
    assert len(overrun) == 1, "280 of 300 is 93%: the alert fires"
    alert = overrun[0]
    assert alert.base_currency == str(base_currency)
    assert alert.severity == "warning", "360 of 300 would be critical: the last-day booking is not spent yet"
    assert money_number(alert.amount) == pytest.approx(row["spent_amount"]), "alert spend = board spend"
    assert money_number(alert.limit) == pytest.approx(row["opening_balance"] + row["budgeted_amount"]), (
        "alert limit = the board's derived opening + this month's assignment, never the column"
    )

    # No period asked is the dashboard's running month: the 1st up to today.
    card = (await client.get("/api/v1/dashboard/categories")).json()
    item = next(entry for entry in card["items"] if entry["category_id"] == _CID)
    assert item["effective_budget"] == pytest.approx(money_number(alert.limit)), "card = alert = board"
    assert item["total"] == pytest.approx(row["spent_amount"]), "one total: the card's month ends today too"
