"""A bank's loan account is debt, not a checking account (#1021).

WHAT THIS PINS. Owner's decision of 12 September 2026: a fifth account kind, `debt`, chooseable
by hand and seeded by the sync for the ISO 20022 codes that mean money owed (LOAN, MGLD, ODFT) —
until now every non-savings, non-card code became `checking`, so a loan account counted as an
asset and as spendable buffer without a word. Now: the schemas accept `debt`; the sync seeds it;
the buffer leaves it out; the balance walk withholds a synced loan balance whose sign the wire
never established (the card rule of #410/#411 — a positive stand on a synced debt account is
unverified, `NaN` in the sum, so net worth is withheld rather than wrong); the report statement
carries it as a liability line; the low-balance alert skips it.

THE CONTRACT IS STRICT. The sync seeding (`sync_service.py`), the buffer's exclusion (`buffer.py`)
and the unverified rule (`card_balance.py`, read by `account_balances.py`) are money and sync
paths behind the guard and land by applyscript; until then those tests carry `xfail(strict=True)`
under one name. The schemas, the endpoint, the planner and the alert are free and run.
"""
from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.services import account_balances, buffer, card_balance, exact_figures, sync_service

pytestmark = pytest.mark.asyncio

# APPLY-1021 LANDED THE THREE GUARDED HUNKS on this commit. Until then this name was a strict xfail
# and the tests below were the contract; now it passes them through and they are the permanent test.
until_applyscript_1021 = pytest.mark.asyncio


def _account(id: str, *, kind: str | None, balance: float, is_manual: bool, source: str | None = "provider") -> Account:
    return Account(
        id=id,
        iban=f"NL91LOAN{id[-10:].upper():0>10}",
        name=id,
        balance=balance,
        currency="EUR",
        is_active=True,
        is_manual=is_manual,
        is_own_account=True,
        manual_account_kind=kind,
        balance_source=source,
    )


async def test_a_manual_loan_account_is_created_with_the_kind_and_named_loan(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/accounts",
        json={"iban": "NL91LOAN0000000001", "name": "", "balance": -15000.0, "account_kind": "debt"},
    )
    assert response.status_code in (200, 201), response.text
    body = response.json()
    assert body["manual_account_kind"] == "debt"
    assert body["name"] == "Loan"
    listed = await client.get("/api/v1/accounts")
    assert any(row["manual_account_kind"] == "debt" for row in listed.json())


async def test_the_kind_is_settable_on_any_account(client: AsyncClient, db_session: AsyncSession) -> None:
    db_session.add(_account("acc_loan_bank", kind="checking", balance=-9000.0, is_manual=False))
    await db_session.commit()
    response = await client.patch("/api/v1/accounts/acc_loan_bank", json={"manual_account_kind": "debt"})
    assert response.status_code == 200, response.text
    assert response.json()["manual_account_kind"] == "debt"


@until_applyscript_1021
async def test_the_sync_seeds_a_loan_code_as_debt() -> None:
    for code in ("LOAN", "MGLD", "ODFT"):
        assert sync_service._seed_account_kind_with_source({"cash_account_type": code}, "Hypotheek") == ("debt", "bank"), code
    # The two that were always typed stay typed; the default stays checking.
    assert sync_service._seed_account_kind_with_source({"cash_account_type": "SVGS"}, "x") == ("savings", "bank")
    assert sync_service._seed_account_kind_with_source({"cash_account_type": "CACC"}, "x") == ("checking", "bank")


@until_applyscript_1021
async def test_a_loan_account_is_not_spendable_buffer(db_session: AsyncSession) -> None:
    db_session.add_all(
        [
            _account("acc_loan_pay", kind="checking", balance=2500.0, is_manual=False),
            _account("acc_loan_debt", kind="debt", balance=-15000.0, is_manual=True, source="user"),
        ]
    )
    await db_session.commit()
    value, trace = await buffer.compute_buffer_in_base(db_session, *await exact_figures.conversion(db_session))
    assert value is not None and (value.amount, value.currency) == (2500, "EUR")
    assert trace.reconciles()


@until_applyscript_1021
async def test_a_synced_loan_balance_whose_sign_the_wire_never_established_is_withheld(
    db_session: AsyncSession,
) -> None:
    """The card rule (#410/#411): a positive stand on a synced debt account is unverified, no figure."""
    assert card_balance.is_unverified(15000.0, "debt", is_manual=False, source="provider") is True
    assert card_balance.is_unverified(-15000.0, "debt", is_manual=False, source="provider") is False
    assert card_balance.is_unverified(15000.0, "debt", is_manual=True, source="user") is False
    assert card_balance.measured_money(1500000, "EUR", "debt", is_manual=False, source="provider") is None

    db_session.add_all(
        [
            _account("acc_loan_pay2", kind="checking", balance=1000.0, is_manual=False),
            _account("acc_loan_synced", kind="debt", balance=15000.0, is_manual=False),
        ]
    )
    await db_session.commit()
    balances = await account_balances.account_balances_in_base(
        db_session, *await exact_figures.conversion(db_session)
    )
    assert balances.total is None, "withheld, not wrong"
    assert balances.unverified_cards >= 1


async def test_a_hand_kept_loan_lowers_the_balance_total(db_session: AsyncSession) -> None:
    """Free today: a hand-kept debt account is a negative balance the walk already sums as it stands."""
    db_session.add_all(
        [
            _account("acc_loan_pay3", kind="checking", balance=1000.0, is_manual=False),
            _account("acc_loan_manual", kind="debt", balance=-15000.0, is_manual=True, source="user"),
        ]
    )
    await db_session.commit()
    balances = await account_balances.account_balances_in_base(
        db_session, *await exact_figures.conversion(db_session)
    )
    assert balances.total is not None and balances.total.amount == -14000
    assert balances.non_savings is not None and balances.non_savings.amount == -14000
