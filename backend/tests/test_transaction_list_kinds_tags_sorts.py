"""The transaction list's kind, tag and text-sort filters (#1077: F44, F43, F45).

F44 — four kinds that do not overlap. Income and spending are money in and out that is not a move
between your own accounts; transfers are only those moves; a balance correction is not a booking
(the owner's decision of 25 September 2026) and never comes out of this list.

F43 — one or more tags, a row matching when it carries any of them, each tag matched whole.

F45 — Description and Category sort on the text the list shows (the owner's decision of
25 September 2026): the reader's label or the cleaned counterparty name, and the category in the
order the client sends, because the category's name is in the reader's language.
"""

from __future__ import annotations

import unicodedata
from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio


async def _account(db: AsyncSession) -> None:
    db.add(
        Account(
            id="acc_kind",
            iban="NL00KIND0000000001",
            name="Kinds",
            balance=0.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
        )
    )
    await db.flush()


def _txn(tid: str, day: int, amount: float, **extra: object) -> Transaction:
    return Transaction(
        id=tid,
        account_id="acc_kind",
        booking_date=date(2026, 8, day),
        amount=amount,
        currency="EUR",
        counterparty_name=extra.pop("counterparty_name", f"Party {tid}"),
        category_id=extra.pop("category_id", None),
        is_internal_transfer=extra.pop("is_internal_transfer", False),
        is_manual_override=False,
        **extra,
    )


async def _ids(client: AsyncClient, **params: object) -> list[str]:
    response = await client.get(
        "/api/v1/transactions",
        params={"account_id": "acc_kind", "exclude_internal": "false", **params},
    )
    assert response.status_code == 200, response.text
    return [item["id"] for item in response.json()["items"]]


async def test_the_kinds_split_the_rows_and_leave_transfers_to_their_own(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _account(db_session)
    db_session.add_all(
        [
            _txn("k_salary", 1, 2000.0),
            _txn("k_shop", 2, -40.0),
            _txn("k_out", 3, -300.0, is_internal_transfer=True),
            _txn("k_in", 4, 300.0, is_internal_transfer=True),
        ]
    )
    await db_session.commit()

    assert await _ids(client, kind="income") == ["k_salary"]
    assert await _ids(client, kind="spending") == ["k_shop"]
    assert await _ids(client, kind="transfers") == ["k_in", "k_out"]

    # The foot is asked through the summary: it must count the same rows the list shows.
    summary = await client.get(
        "/api/v1/transactions/summary",
        params={"account_id": "acc_kind", "exclude_internal": "false", "kind": "spending"},
    )
    assert summary.status_code == 200, summary.text
    assert summary.json()["count"] == 1


async def test_a_correction_is_not_a_kind_this_list_answers(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _account(db_session)
    await db_session.commit()

    response = await client.get("/api/v1/transactions", params={"kind": "corrections"})

    assert response.status_code == 422


async def test_tags_match_any_of_them_and_only_whole(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _account(db_session)
    db_session.add_all(
        [
            _txn("t_work", 1, -10.0, tags=["work"]),
            _txn("t_both", 2, -10.0, tags=["work", "trip"]),
            _txn("t_trip", 3, -10.0, tags=["trip"]),
            _txn("t_home", 4, -10.0, tags=["homework", "café"]),
            _txn("t_none", 5, -10.0),
        ]
    )
    await db_session.commit()

    assert await _ids(client, tags="work") == ["t_both", "t_work"]
    assert await _ids(client, tags="work,trip") == ["t_trip", "t_both", "t_work"]
    assert await _ids(client, tags="café") == ["t_home"]
    assert await _ids(client, tags="nobody") == []
    summary = await client.get(
        "/api/v1/transactions/summary", params={"account_id": "acc_kind", "tags": "trip"}
    )
    assert summary.json()["count"] == 2

    offered = await client.get("/api/v1/transactions/tags")
    assert offered.status_code == 200, offered.text
    assert offered.json() == [
        {"tag": "café", "count": 1},
        {"tag": "homework", "count": 1},
        {"tag": "trip", "count": 2},
        {"tag": "work", "count": 2},
    ]


def _folded(text: str) -> str:
    return "".join(
        ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch)
    ).casefold()


async def test_the_description_sorts_on_the_name_the_row_shows(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _account(db_session)
    db_session.add_all(
        [
            # Raw, this is a "C"; shown, the terminal prefix is gone and it reads "Zonnestudio".
            _txn("d_sun", 1, -10.0, counterparty_name="CCV*Zonnestudio"),
            _txn("d_dekker", 2, -10.0, counterparty_name="Dekker"),
            # The reader's own label wins over the bank's "AAA".
            _txn("d_label", 3, -10.0, counterparty_name="AAA", counterparty_label="Yoga school"),
            _txn("d_emile", 4, -10.0, counterparty_name="Émile"),
            _txn("d_blank", 5, -10.0, counterparty_name=None, description="Bakery"),
        ]
    )
    await db_session.commit()

    response = await client.get(
        "/api/v1/transactions",
        params={
            "account_id": "acc_kind",
            "exclude_internal": "false",
            "sort_by": "description",
            "sort_dir": "asc",
        },
    )
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    ids = [item["id"] for item in items]
    assert ids.index("d_dekker") < ids.index("d_emile") < ids.index("d_label") < ids.index("d_sun")
    assert ids.index("d_blank") < ids.index("d_dekker")

    # Whatever the cleaner makes of a name, the order is the order of what the row shows.
    shown = [
        item["counterparty_label"] or item["merchant_clean_name"] or item["description"]
        for item in items
    ]
    assert [_folded(s) for s in shown] == sorted(_folded(s) for s in shown)

    backwards = await _ids(client, sort_by="description", sort_dir="desc")
    assert backwards == list(reversed(ids))
    second_page = await _ids(client, sort_by="description", sort_dir="asc", page=2, page_size=2)
    assert second_page == ids[2:4]


async def test_the_category_sorts_in_the_order_the_client_names_them(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _account(db_session)
    db_session.add_all(
        [
            _txn("c_food", 1, -10.0, category_id="cat_groceries"),
            _txn("c_pay", 2, 900.0, category_id="cat_salary"),
            _txn("c_move", 3, -50.0, category_id="cat_groceries", is_internal_transfer=True),
            _txn("c_none", 4, -5.0),
        ]
    )
    await db_session.commit()

    # The client's order: the names in the reader's language, the dash and the transfer included.
    order = "cat_salary,cat_internal,-,cat_groceries"
    ascending = await _ids(client, sort_by="category", category_order=order, sort_dir="asc")
    # A transfer reads "Internal transfer" whatever its category, as the cell prints it.
    assert ascending == ["c_pay", "c_move", "c_none", "c_food"]
    descending = await _ids(client, sort_by="category", category_order=order, sort_dir="desc")
    assert descending == ["c_food", "c_none", "c_move", "c_pay"]


async def test_a_category_sort_without_the_order_is_refused(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _account(db_session)
    await db_session.commit()

    response = await client.get("/api/v1/transactions", params={"sort_by": "category"})

    assert response.status_code == 422
