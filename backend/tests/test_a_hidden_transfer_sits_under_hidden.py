"""A hidden or merged transfer sits under Hidden, with its count and its "put back all".

Hiding a row (`POST /transactions/{id}/hide`) or merging it as a duplicate sets `duplicate_of_id` and
frees the OTHER leg of its transfer; the row itself keeps `is_internal_transfer`. The list leaves
transfers out unless asked (`exclude_internal` defaults to true), and the Hidden tab asked
`merged_only` without it, so a hidden transfer was listed, counted and gathered nowhere: not under
Hidden, the one place the help says a hidden row can always be put back. Found by the functional
audit of 13 November 2026. The tab now asks with `exclude_internal: false`
(`duplicate-suspects-dialog.tsx`, `hidden-rows.ts`, `useHiddenCount`); this holds the server's half.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio

FRONTEND = Path(__file__).resolve().parents[2] / "frontend/src"


async def test_a_hidden_transfer_is_listed_and_counted_under_hidden(client: AsyncClient, db_session: AsyncSession) -> None:
    db_session.add(Account(id="acc_hidt", iban="NL22ABNA0555000333", name="Current", balance=0.0,
                           currency="EUR", is_active=True, is_manual=False))
    await db_session.flush()
    db_session.add_all([
        Transaction(id="t_hidt_transfer", account_id="acc_hidt", booking_date=date(2026, 10, 7), amount=-500.0,
                    currency="EUR", counterparty_name="Own savings", category_id="cat_internal",
                    is_internal_transfer=True, is_manual_override=False),
        Transaction(id="t_hidt_shop", account_id="acc_hidt", booking_date=date(2026, 10, 7), amount=-20.0,
                    currency="EUR", counterparty_name="Bakery", is_internal_transfer=False, is_manual_override=False),
    ])
    await db_session.commit()
    for tid in ("t_hidt_transfer", "t_hidt_shop"):
        hidden = await client.post(f"/api/v1/transactions/{tid}/hide")
        assert hidden.status_code == 200 and hidden.json() == {"hidden": 1}, hidden.text

    tab = (await client.get(
        "/api/v1/transactions", params={"merged_only": "true", "exclude_internal": "false", "page_size": 200}
    )).json()

    assert sorted(item["id"] for item in tab["items"]) == ["t_hidt_shop", "t_hidt_transfer"]
    assert tab["total"] == 2


async def test_every_read_of_the_hidden_tab_asks_for_transfers_too() -> None:
    dialog = (FRONTEND / "components/dashboard/duplicate-suspects-dialog.tsx").read_text(encoding="utf-8")
    gather = (FRONTEND / "components/dashboard/hidden-rows.ts").read_text(encoding="utf-8")
    count = (FRONTEND / "hooks/queries/transactions.ts").read_text(encoding="utf-8")

    asks = [m.group(0) for text in (dialog, gather, count) for m in re.finditer(r"merged_only: true,[^}]*", text)]
    assert len(asks) == 4, asks
    assert all("exclude_internal: false" in ask for ask in asks), asks
