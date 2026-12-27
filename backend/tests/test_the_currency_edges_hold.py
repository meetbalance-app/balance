"""#1999 — four currency edges: a rate refresh, an amount without its twin, what fixes the base, and
an account re-created by force.

* The recurring bills were cached for ten minutes on a key without the rates, so after "Refresh
  rates" a bill in another currency kept its old price.
* An amount whose whole-minor-unit twin is missing was summed from its float in the account's
  flows and its reconcile, and dropped by the recurring detector, where the report withholds it:
  it is withheld everywhere now (chunk 5 F6).
* `ledger_has_data` counted accounts, bookings, assets, holdings and wallets, so a ledger emptied
  of them could change its base and relabel the net-worth history and the budgets it kept
  (money lens F5). A snapshot, an envelope, a manual posting or a category's budget or target that
  holds money fix the base now. A fresh installation's categories carry no budget (migration
  b3f6d21c8a47), and the night's snapshot of its empty ledger is zero, so neither does.
* A forced re-create took the old balance from the new one across two currencies, and a re-create
  that named no currency moved the account to the country's (money lens F6).
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.account_balance_adjustment import AccountBalanceAdjustment
from app.models.budget_envelope import BudgetEnvelope
from app.models.budget_envelope_posting import BudgetEnvelopePosting
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.net_worth_snapshot import NetWorthSnapshot
from app.models.transaction import Transaction
from app.services import base_currency, fx
from app.services.recurring_expenses import detect_recurring_expenses, invalidate_recurring_cache
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency

pytestmark = pytest.mark.asyncio


def _other(base: str) -> str:
    return "USD" if base == "EUR" else "EUR"


# ── a rate refresh ───────────────────────────────────────────────────────────────────────────


class _Feed:
    """`httpx.AsyncClient` stand-in that serves one ECB daily feed for every address."""

    def __init__(self, usd: str) -> None:
        self.body = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<gesmes:Envelope xmlns:gesmes="http://www.gesmes.org/xml/2002-08-01"'
            ' xmlns="http://www.ecb.int/vocabulary/2002-08-01/eurofxref">'
            f'<Cube><Cube time="{today_local().isoformat()}"><Cube currency="USD" rate="{usd}"/>'
            "</Cube></Cube></gesmes:Envelope>"
        )

    def __call__(self, **_kwargs: object) -> _Feed:
        return self

    async def __aenter__(self) -> _Feed:
        return self

    async def __aexit__(self, *_exc: object) -> bool:
        return False

    async def get(self, _url: object) -> _Feed:
        return self

    @property
    def text(self) -> str:
        return self.body

    def raise_for_status(self) -> None:
        return None


async def _streaming(db: AsyncSession, currency: str) -> None:
    """A charge of 10.00 on the 5th of each of the last four months."""
    db.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db.add(Account(id="acc_edge", iban="NL00EDGE0000000001", name="Current", balance=500.0,
                   currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    await db.flush()
    first = today_local().replace(day=5)
    for n in range(1, 5):
        day = (first - timedelta(days=31 * n)).replace(day=5)
        db.add(Transaction(
            id=f"txn_edge_stream_{n}", account_id="acc_edge", booking_date=day, value_date=day,
            amount=-10.0, currency=currency, counterparty_name="Streaming Co",
            counterparty_iban="NL00STRM0000000001", is_internal_transfer=False,
        ))
    await db.commit()
    invalidate_recurring_cache()


async def test_a_rate_refresh_reprices_the_recurring_bills(
    db_session: AsyncSession, base_currency: BaseCurrency, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _streaming(db_session, _other(base_currency.code))
    before = await detect_recurring_expenses(db_session)
    assert len(before) == 1 and before[0].figures is not None
    assert str(before[0].figures.last.amount) == {"EUR": "8.00", "USD": "12.50"}[base_currency.code]

    monkeypatch.setattr(fx.httpx, "AsyncClient", _Feed("2.0"))
    await fx.refresh_rates(db_session)

    after = await detect_recurring_expenses(db_session)
    assert after[0].figures is not None
    assert str(after[0].figures.last.amount) == {"EUR": "5.00", "USD": "20.00"}[base_currency.code]


# ── an amount without its twin ───────────────────────────────────────────────────────────────


async def _without_a_twin(db: AsyncSession, transaction_id: str) -> None:
    await db.execute(text("UPDATE transactions SET amount_minor = NULL WHERE id = :id"), {"id": transaction_id})
    await db.commit()


async def test_the_account_flows_withhold_a_row_without_its_twin(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(Account(id="acc_edge_fl", iban="NL00EDGE0000000002", name="Current", balance=0.0,
                           currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    await db_session.flush()
    first = today_local().replace(day=1)
    db_session.add_all([
        Transaction(id="txn_edge_in", account_id="acc_edge_fl", booking_date=first, amount=100.0,
                    currency="EUR", is_internal_transfer=False),
        Transaction(id="txn_edge_out", account_id="acc_edge_fl", booking_date=first, amount=-40.0,
                    currency="EUR", is_internal_transfer=False),
    ])
    await db_session.commit()
    await _without_a_twin(db_session, "txn_edge_out")

    body = (await client.get("/api/v1/accounts/acc_edge_fl/flows")).json()

    assert body["income"] == 100.0
    assert (body["expenses"], body["net"]) == (None, None)


async def test_the_reconcile_refuses_a_row_without_its_twin(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(Account(id="acc_edge_rc", iban="NL00EDGE0000000003", name="Current", balance=60.0,
                           currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    await db_session.flush()
    db_session.add(Transaction(id="txn_edge_rc", account_id="acc_edge_rc", booking_date=date(2026, 9, 1),
                               amount=60.0, currency="EUR", is_internal_transfer=False))
    await db_session.commit()
    await _without_a_twin(db_session, "txn_edge_rc")

    compared = await client.get("/api/v1/accounts/acc_edge_rc/reconcile")
    written = await client.post("/api/v1/accounts/acc_edge_rc/reconcile")

    assert compared.status_code == written.status_code == 409, (compared.text, written.text)
    assert "exact" in compared.json()["detail"]


async def test_the_recurring_set_withholds_a_charge_without_its_twin(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _streaming(db_session, base_currency.code)
    await _without_a_twin(db_session, "txn_edge_stream_1")
    invalidate_recurring_cache()

    groups = await detect_recurring_expenses(db_session)

    assert len(groups) == 1 and groups[0].figures is None


# ── what fixes the base ──────────────────────────────────────────────────────────────────────


def _snapshot(total: float) -> NetWorthSnapshot:
    return NetWorthSnapshot(snapshot_date=date(2026, 9, 1), total_balance=total)


def _envelope(spent: float, budgeted: float = 0.0) -> BudgetEnvelope:
    return BudgetEnvelope(id="env_edge", month_key="2026-08", category_id="cat_groceries",
                          budgeted_amount=budgeted, spent_amount=spent, status="closed")


def _assigned() -> list[object]:
    return [
        _envelope(0.0),
        BudgetEnvelopePosting(id="envp_edge", envelope_id="env_edge", posting_type="allocate",
                              amount=250.0, source_type="manual"),
    ]


@pytest.mark.parametrize(
    ("rows", "budget", "fixed"),
    [
        (lambda: [_snapshot(10000.0)], {}, True),
        (lambda: [_envelope(123.45)], {}, True),
        (_assigned, {}, True),
        (lambda: [_envelope(0.0, budgeted=400.0)], {}, True),
        (list, {"monthly_budget": 400.0}, True),
        (list, {"target_amount": 5000.0, "target_type": "balance"}, True),
        # A fresh installation, the night's snapshot of its empty ledger and a month's empty plan.
        (list, {}, False),
        (lambda: [_snapshot(0.0)], {}, False),
        (lambda: [_envelope(0.0)], {}, False),
    ],
    ids=["snapshot-with-money", "envelope-with-spend", "assigned-budget", "planned-envelope",
         "category-budget", "category-target", "fresh", "zero-snapshot", "empty-plan"],
)
async def test_history_in_the_base_fixes_the_base(
    client: AsyncClient, fresh_installation: AsyncSession, rows, budget: dict[str, object], fixed: bool
) -> None:
    db_session = fresh_installation
    if budget:
        await db_session.execute(update(Category).where(Category.id == "cat_groceries").values(**budget))
    db_session.add_all(rows())
    await db_session.commit()

    assert await base_currency.ledger_has_data(db_session) is fixed
    answer = await client.put("/api/v1/region", json={"base_currency": "USD"})
    assert answer.status_code == (409 if fixed else 200), answer.text


# ── an account re-created by force ───────────────────────────────────────────────────────────


async def _made(client: AsyncClient, **body: object) -> dict:
    created = await client.post("/api/v1/accounts", json={"iban": "NL00EDGE0000000009", "name": "Pot", **body})
    assert created.status_code == 201, created.text
    return created.json()


async def test_a_forced_re_create_that_names_no_currency_keeps_the_accounts(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The import dialog names none: the account keeps its own, not the country's."""
    await _made(client, balance=100.0, currency="EUR")
    assert (await client.put("/api/v1/region", json={"country": "US"})).status_code == 200

    again = await client.post("/api/v1/accounts?force=true", json={"iban": "NL00EDGE0000000009", "name": "Pot"})

    assert again.status_code == 200, again.text
    assert (again.json()["currency"], again.json()["balance"]) == ("EUR", 100.0)


async def test_a_forced_re_create_in_another_currency_is_refused_while_the_account_holds_money(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _made(client, balance=100.0, currency="EUR")

    again = await client.post(
        "/api/v1/accounts?force=true",
        json={"iban": "NL00EDGE0000000009", "name": "Pot", "balance": 150.0, "currency": "USD"},
    )

    assert again.status_code == 409, again.text
    assert "EUR" in again.json()["detail"] and "USD" in again.json()["detail"]
    adjustments = (await db_session.execute(select(AccountBalanceAdjustment))).scalars().all()
    assert adjustments == []
    account = (await db_session.execute(select(Account))).scalar_one()
    assert (account.currency, Decimal(repr(account.balance))) == ("EUR", Decimal("100.0"))


async def test_a_forced_re_create_moves_an_account_that_holds_nothing(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """No balance stated and no booking: nothing is in the old currency to relabel."""
    await _made(client, currency="EUR")

    again = await client.post(
        "/api/v1/accounts?force=true",
        json={"iban": "NL00EDGE0000000009", "name": "Pot", "balance": 150.0, "currency": "USD"},
    )

    assert again.status_code == 200, again.text
    assert (again.json()["currency"], again.json()["balance"]) == ("USD", 150.0)
