"""INV-5 (#2825): the net-worth trace says what the accounts that hold money hold.

The dashboard card's sentence under the legs is a share of what is owned. The accounts leg is net:
a card owed and a bank loan account (the sync's `debt` kind) are taken off inside it, so the
`sum_accounts` step carries `held`, the balances above zero before anything owed is taken off.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.schemas.figure_trace import CalcStep
from app.services.net_worth import compute_net_worth_in_base

pytestmark = pytest.mark.asyncio


def _account(id_: str, balance: float, kind: str, **kwargs: object) -> Account:
    return Account(id=id_, iban=f"NL00INV50000000{id_[-1]}", name=id_, balance=balance,
                   currency=kwargs.pop("currency", "EUR"), is_active=True, is_manual=False,
                   is_own_account=True, manual_account_kind=kind, **kwargs)


async def _accounts_step(db: AsyncSession) -> CalcStep:
    total, trace = await compute_net_worth_in_base(db)
    assert total is not None
    return next(step for step in trace.steps if step.op == "sum_accounts")


async def test_a_card_and_a_loan_account_owed_are_not_taken_off_what_is_held(
    db_session: AsyncSession,
) -> None:
    db_session.add_all([
        _account("chk1", 25_000.0, "checking"),
        _account("sav2", 2_000.0, "savings"),
        _account("crd3", -1_500.0, "card"),
        _account("mgl4", -250_000.0, "debt"),
        _account("zro5", 0.0, "checking"),
    ])
    await db_session.commit()

    step = await _accounts_step(db_session)

    assert Decimal(str(step.result)) == Decimal("-224500")
    assert step.detail == {"held": "27000.00"}


async def test_with_no_account_owing_held_is_the_accounts_leg(db_session: AsyncSession) -> None:
    db_session.add_all([_account("chk1", 1_000.0, "checking"), _account("sav2", 500.0, "savings")])
    await db_session.commit()

    step = await _accounts_step(db_session)

    assert step.detail == {"held": "1500.00"}
    assert Decimal(str(step.result)) == Decimal("1500")
