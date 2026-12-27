"""The running balance in the transaction list (#1077, F19).

The owner's decision of 25 September 2026: the figure must agree with `account_balances`, the one
walk the dashboard's account split and the net-worth trace reconcile to. So the newest booking on
the account reads exactly the balance that walk counts for it, and every older booking reads the
next newer one's figure less that newer booking's amount — including a row the list does not show.

The designer's rule of 20 September 2026 decides where the column exists at all: exactly one
account, and the date's order. Anywhere else the rows carry no figure and the page says so.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services import exact_figures
from app.services.account_balances import account_balances_in_base

pytestmark = pytest.mark.asyncio


def _account(aid: str, balance: float, **extra: object) -> Account:
    return Account(
        id=aid,
        iban=f"NL00RUNB{aid[:10].ljust(10, '0')}",
        name=aid,
        balance=balance,
        currency=extra.pop("currency", "EUR"),
        is_active=True,
        is_manual=extra.pop("is_manual", False),
        **extra,
    )


def _txn(tid: str, account_id: str, day: int, amount: float, **extra: object) -> Transaction:
    return Transaction(
        id=tid,
        account_id=account_id,
        booking_date=date(2026, 9, day),
        amount=amount,
        currency=extra.pop("currency", "EUR"),
        counterparty_name=f"Party {tid}",
        category_id=extra.pop("category_id", None),
        is_internal_transfer=False,
        is_manual_override=False,
        **extra,
    )


async def _seed(db: AsyncSession, **account: object) -> None:
    """1000 now, after three bookings: +500 on the 1st, -200 on the 2nd, -50 on the 3rd."""
    db.add(_account("acc_run", 1000.0, **account))
    await db.flush()
    db.add_all(
        [
            _txn("run_a", "acc_run", 1, 500.0, category_id="cat_salary"),
            _txn("run_b", "acc_run", 2, -200.0, category_id="cat_groceries"),
            _txn("run_c", "acc_run", 3, -50.0, category_id="cat_salary"),
        ]
    )
    await db.commit()


async def _list(client: AsyncClient, **params: object) -> dict:
    response = await client.get(
        "/api/v1/transactions",
        params={"account_ids": "acc_run", "exclude_internal": "false", **params},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _by_id(body: dict) -> dict[str, float | None]:
    return {item["id"]: item["running_balance"] for item in body["items"]}


async def test_the_newest_row_reads_what_the_dashboard_counts_and_each_older_row_the_one_before(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)

    body = await _list(client)

    assert body["running_balance_currency"] == "EUR"
    assert [item["id"] for item in body["items"]] == ["run_c", "run_b", "run_a"]
    figures = _by_id(body)
    counted = await account_balances_in_base(db_session, *await exact_figures.conversion(db_session))
    # The top of the walk IS the figure `account_balances` puts in its total for this account.
    assert counted.total is not None and Decimal(repr(figures["run_c"])) == counted.total.amount
    assert figures["run_c"] == pytest.approx(1000.0)
    assert figures["run_b"] == pytest.approx(1050.0)
    assert figures["run_a"] == pytest.approx(1250.0)


async def test_a_row_the_filter_leaves_out_still_moves_the_rows_around_it(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)

    body = await _list(client, category_ids="cat_salary")

    # The -200 on the 2nd is not listed, and it is still between the two figures that are.
    assert _by_id(body) == {"run_c": pytest.approx(1000.0), "run_a": pytest.approx(1250.0)}


async def test_a_bank_row_the_reader_hid_is_still_inside_the_bank_figure(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)
    hidden = await db_session.get(Transaction, "run_b")
    assert hidden is not None
    hidden.duplicate_of_id = hidden.id  # hidden as its own survivor (#1234), on a linked account
    await db_session.commit()

    body = await _list(client)

    assert _by_id(body) == {"run_c": pytest.approx(1000.0), "run_a": pytest.approx(1250.0)}


async def test_a_later_page_carries_on_from_everything_newer_than_it(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)

    body = await _list(client, page_size=1, page=2)

    assert _by_id(body) == {"run_b": pytest.approx(1050.0)}


async def test_the_oldest_first_order_carries_the_same_figures(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)

    body = await _list(client, sort_by="booking_date", sort_dir="asc")

    assert [item["id"] for item in body["items"]] == ["run_a", "run_b", "run_c"]
    assert _by_id(body) == {
        "run_a": pytest.approx(1250.0),
        "run_b": pytest.approx(1050.0),
        "run_c": pytest.approx(1000.0),
    }


async def test_no_figure_off_the_date_order_or_without_exactly_one_account(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)
    db_session.add(_account("acc_two", 10.0))
    await db_session.commit()

    by_amount = await _list(client, sort_by="amount")
    both = await _list(client, account_ids="acc_run,acc_two")
    none = (await client.get("/api/v1/transactions", params={"exclude_internal": "false"})).json()

    for body in (by_amount, both, none):
        assert body["running_balance_currency"] is None
        assert all(item["running_balance"] is None for item in body["items"])


async def test_a_hand_kept_account_gets_no_walk(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Its balance is the reader's statement, moved by restatements and by transfers on other
    accounts; taking its own rows off it would print a history nobody had."""
    await _seed(db_session, is_manual=True)

    body = await _list(client)

    assert body["running_balance_currency"] is None
    assert all(item["running_balance"] is None for item in body["items"])


async def test_a_balance_nobody_measured_is_withheld_on_every_row(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session, balance_source="absent")

    body = await _list(client)

    # The column is there — one account, the date's order — and every figure in it is withheld,
    # exactly as `account_balances` withholds the account from its total.
    assert body["running_balance_currency"] == "EUR"
    assert [item["running_balance"] for item in body["items"]] == [None, None, None]


async def test_a_booking_in_another_currency_ends_the_walk(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The walk stops at it (#1559), as the sparkline's backfill and the net-worth history do: its
    own row keeps the figure it left, every older row is withheld, and the newer rows keep theirs."""
    await _seed(db_session)
    db_session.add(_txn("run_usd", "acc_run", 2, -10.0, currency="USD"))
    await db_session.commit()

    body = await _list(client)

    assert _by_id(body) == {
        "run_c": pytest.approx(1000.0),
        "run_usd": pytest.approx(1050.0),
        "run_b": None,
        "run_a": None,
    }
