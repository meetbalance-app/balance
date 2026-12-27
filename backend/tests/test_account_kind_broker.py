"""A broker account is its own kind, and its cash is not money you can spend — issue #416.

THE SAME TWO TRAPS AS THE CARD (test_account_kind_card.py), fourth value. Every consumer that
asks "is this spendable" as an exclusion list silently RECLASSIFIES a new kind into the payment
accounts — broker cash would join the buffer behind Safe-to-spend, and money parked to be
invested would read as money to spend. And the read-model Literal is a promise about what the
database holds: a stored 'broker' outside it 500s the whole account list, not the one row.

The kind token is "broker", the designer's own id in her picker drawing — deliberately NOT
"investment", because the net-worth trace's `sum_investments` step and the entries endpoint's
`investment` leg both mean the Investment TABLE. One word, one meaning per word.
"""
from __future__ import annotations

from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.services import buffer
from app.services.sync_service import _upsert_accounts

pytestmark = pytest.mark.asyncio


def _broker(account_id: str, iban: str, balance: float = 2500.0) -> Account:
    return Account(
        id=account_id, iban=iban, name="Broker", balance=balance, currency="EUR",
        is_active=True, is_manual=True, is_own_account=True, manual_account_kind="broker",
    )


async def test_broker_cash_is_not_part_of_the_buffer(db_session: AsyncSession) -> None:
    """THE MONEY ASSERTION. Broker cash is a waiting room: the money stands there to be
    invested. Under the exclusion list without 'broker' it joins the payment accounts and
    Safe-to-spend reports money the reader has explicitly set aside."""
    db_session.add_all(
        [
            Account(id="acc_br_chk", iban="NL02BANK0000000021", name="Betaalrekening",
                    balance=1000.0, currency="EUR", is_active=True, manual_account_kind="checking"),
            _broker("acc_br_deg", "NL02BANK0000000022"),
        ]
    )
    await db_session.flush()

    rows = (
        await db_session.execute(select(Account.name).where(*buffer._buffer_conditions()))
    ).scalars().all()

    assert set(rows) == {"Betaalrekening"}, f"buffer includes {sorted(rows)}"


async def test_the_assistant_buffer_agrees_about_broker(db_session: AsyncSession) -> None:
    """The assistant carries its own copy of the buffer filter, bound to the service by a
    comment. A copy that drifts answers the reader differently from the dashboard — so the
    copy is pinned here with the broker case the moment the kind exists."""
    from app.core.money import Money
    from app.services.assistant import _payment_buffer

    db_session.add_all(
        [
            Account(id="acc_br_chk2", iban="NL02BANK0000000023", name="Betaalrekening",
                    balance=1000.0, currency="EUR", is_active=True, is_own_account=True,
                    manual_account_kind="checking"),
            _broker("acc_br_deg2", "NL02BANK0000000024"),
        ]
    )
    await db_session.flush()

    total = await _payment_buffer(db_session)
    assert total == Money(Decimal(1000), "EUR")


async def test_the_account_list_survives_a_stored_broker(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """THE POISON-CLASS GUARD, broker edition: asks for the LIST, not the row."""
    db_session.add(_broker("acc_br_list", "NL00BANK0000000025"))
    await db_session.commit()

    resp = await client.get("/api/v1/accounts")
    assert resp.status_code == 200, resp.text
    kinds = {a["id"]: a["manual_account_kind"] for a in resp.json()}
    assert kinds["acc_br_list"] == "broker"


async def test_retype_accepts_broker_and_stamps_the_source(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(
        Account(id="acc_br_patch", iban="NL02BANK0000000026", name="DEGIRO",
                balance=15.0, currency="EUR", is_active=True, is_manual=False,
                is_own_account=True, manual_account_kind=None)
    )
    await db_session.commit()

    resp = await client.patch(
        "/api/v1/accounts/acc_br_patch", json={"manual_account_kind": "broker"}
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["manual_account_kind"] == "broker"
    assert body["account_kind_source"] == "user"


async def test_sync_never_overwrites_a_user_set_broker(db_session: AsyncSession) -> None:
    """Ruling 3 made concrete: the sync never seeds 'broker', and it never unseats one the
    reader set — the sticky-override invariant, fourth kind."""
    db_session.add(
        Account(id="eb_broker_1", iban="NL02BANK0000000027", name="DEGIRO",
                balance=500.0, currency="EUR", is_active=True, is_manual=False,
                is_own_account=True, manual_account_kind="broker", account_kind_source="user")
    )
    await db_session.commit()

    raw = [{
        "uid": "eb_broker_1",
        "identification": {"iban": "NL02BANK0000000027"},
        "name": "DEGIRO",
        "currency": "EUR",
        "balance": 600.0,
        "cash_account_type": "CACC",
    }]
    await _upsert_accounts(db_session, raw)
    await db_session.commit()

    acc = await db_session.get(Account, "eb_broker_1")
    await db_session.refresh(acc)
    assert acc.manual_account_kind == "broker"
    assert acc.account_kind_source == "user"
    assert acc.balance == 600.0


async def test_low_balance_alert_skips_a_broker(db_session: AsyncSession) -> None:
    """A low cash stand at a broker is the money doing what it is there for. The alert that
    would fire on it is a warning that things are going right — which teaches the reader to
    ignore warnings."""
    from app.services.alerts import _low_balance_alerts

    db_session.add(_broker("acc_br_low", "NL02BANK0000000028", balance=1.23))
    await db_session.commit()

    alerts = await _low_balance_alerts(db_session, global_threshold=100.0)
    assert [a for a in alerts if a.account_id == "acc_br_low"] == []
