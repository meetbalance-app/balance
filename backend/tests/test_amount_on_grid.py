"""Every write route refuses an amount off its currency's grid (#1870).

Measured on 1 October 2026 at #1849: the write routes took yen with cents and a split in euros with
three decimals. The triggers of #1847 round such a figure into the minor-unit twin while the float
column keeps it unrounded, so a module moved onto the twin computes with another amount than the
one stored. Now the money core's one grid check (`check_on_grid`, through `schemas/currency.py`)
refuses it with 422 and the reason, on each route: the hand-typed row and its retyping, the
balance correction, the split, the asset and its valuations, and the investment and its
snapshots. A figure on the grid is taken as before.
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio

#: (currency, an amount off its grid, an amount on it)
CASES = [("EUR", 12.345, 12.34), ("JPY", 1200.5, 1200), ("KWD", 1.2345, 1.234)]


def _refused_off_grid(response: Response, currency: str) -> bool:
    return response.status_code == 422 and f"more decimals than {currency} has" in response.text


# ── the hand-typed row, its retyping, and its split ───────────────────────────────────────


async def _manual_account(db: AsyncSession, currency: str, account_id: str | None = None) -> str:
    account_id = account_id or f"acc_grid_{currency.lower()}"
    db.add(Account(id=account_id, iban=f"NL00GRID{currency}000000001", name=f"Cash {currency}", balance=0.0,
                   currency=currency, is_active=True, is_manual=True, manual_account_kind="checking"))
    await db.commit()
    return account_id


async def _typed_row(client: AsyncClient, account_id: str, amount: float) -> Response:
    return await client.post(
        "/api/v1/transactions/manual",
        json={"account_id": account_id, "booking_date": "2026-05-15", "amount": amount, "kind": "expense"},
    )


@pytest.mark.parametrize(("currency", "off", "on"), CASES)
async def test_a_hand_typed_row_off_the_grid_is_refused(
    client: AsyncClient, db_session: AsyncSession, currency: str, off: float, on: float
) -> None:
    account_id = await _manual_account(db_session, currency)
    refused = await _typed_row(client, account_id, off)
    assert _refused_off_grid(refused, currency), refused.text
    taken = await _typed_row(client, account_id, on)
    assert taken.status_code in (200, 201), taken.text
    account = await db_session.get(Account, account_id)
    assert account is not None
    await db_session.refresh(account)
    assert account.balance == pytest.approx(-on)


@pytest.mark.parametrize(("currency", "off", "on"), CASES)
async def test_a_retyped_amount_off_the_grid_is_refused(
    client: AsyncClient, db_session: AsyncSession, currency: str, off: float, on: float
) -> None:
    account_id = await _manual_account(db_session, currency)
    row = await _typed_row(client, account_id, on)
    assert row.status_code in (200, 201), row.text
    refused = await client.patch(f"/api/v1/transactions/{row.json()['id']}", json={"amount": -off})
    assert _refused_off_grid(refused, currency), refused.text


async def test_a_row_moved_to_a_yen_account_keeps_no_cents(client: AsyncClient, db_session: AsyncSession) -> None:
    eur = await _manual_account(db_session, "EUR")
    jpy = await _manual_account(db_session, "JPY")
    row = await _typed_row(client, eur, 12.34)
    assert row.status_code in (200, 201), row.text
    refused = await client.patch(f"/api/v1/transactions/{row.json()['id']}", json={"account_id": jpy})
    assert _refused_off_grid(refused, "JPY"), refused.text
    moved = await client.patch(f"/api/v1/transactions/{row.json()['id']}", json={"account_id": jpy, "amount": -1200})
    assert moved.status_code == 200, moved.text


async def _a_row(db: AsyncSession, currency: str, amount: float) -> str:
    db.add(Transaction(id=f"tx_grid_{currency.lower()}", account_id=None, booking_date=date(2026, 5, 15),
                       amount=amount, currency=currency))
    await db.commit()
    return f"tx_grid_{currency.lower()}"


@pytest.mark.parametrize(
    ("currency", "total", "off_parts", "on_parts"),
    [
        ("EUR", -100.0, [-33.333, -66.667], [-33.33, -66.67]),
        ("JPY", -1000.0, [-333.5, -666.5], [-333, -667]),
    ],
)
async def test_a_split_part_off_the_grid_is_refused(
    client: AsyncClient,
    db_session: AsyncSession,
    currency: str,
    total: float,
    off_parts: list[float],
    on_parts: list[float],
) -> None:
    txn_id = await _a_row(db_session, currency, total)

    def _splits(parts: list[float]) -> dict[str, object]:
        return {"splits": [{"category_id": "cat_groceries", "amount": part} for part in parts]}

    refused = await client.patch(f"/api/v1/transactions/{txn_id}", json=_splits(off_parts))
    assert _refused_off_grid(refused, currency), refused.text
    taken = await client.patch(f"/api/v1/transactions/{txn_id}", json=_splits(on_parts))
    assert taken.status_code == 200, taken.text


# ── the balance stated on an account ──────────────────────────────────────────────────────


@pytest.mark.parametrize(("currency", "off", "on"), CASES)
async def test_a_balance_off_the_grid_is_refused(
    client: AsyncClient, db_session: AsyncSession, currency: str, off: float, on: float
) -> None:
    created = await client.post(
        "/api/v1/accounts", json={"iban": f"NL00NEWA{currency}000000001", "balance": off, "currency": currency}
    )
    assert created.status_code == 422 and f"more decimals than {currency} has" in created.text, created.text
    account_id = await _manual_account(db_session, currency)
    corrected = await client.patch(f"/api/v1/accounts/{account_id}", json={"balance": off})
    assert _refused_off_grid(corrected, currency), corrected.text
    taken = await client.patch(f"/api/v1/accounts/{account_id}", json={"balance": on})
    assert taken.status_code == 200, taken.text


# ── manual assets and their valuations ────────────────────────────────────────────────────


@pytest.mark.parametrize(("currency", "off", "on"), CASES)
async def test_an_asset_value_off_the_grid_is_refused(
    client: AsyncClient, currency: str, off: float, on: float
) -> None:
    refused = await client.post("/api/v1/assets", json={"name": "Car", "current_value": off, "currency": currency})
    assert refused.status_code == 422 and f"more decimals than {currency} has" in refused.text, refused.text
    created = await client.post("/api/v1/assets", json={"name": "Car", "current_value": on, "currency": currency})
    assert created.status_code == 201, created.text
    asset = created.json()["id"]
    assert _refused_off_grid(await client.patch(f"/api/v1/assets/{asset}", json={"current_value": off}), currency)
    valuation = await client.post(f"/api/v1/assets/{asset}/valuations", json={"as_of": "2026-05-01", "value": off})
    assert _refused_off_grid(valuation, currency), valuation.text
    kept = await client.post(f"/api/v1/assets/{asset}/valuations", json={"as_of": "2026-05-01", "value": on})
    assert kept.status_code == 201, kept.text
    corrected = await client.patch(f"/api/v1/assets/{asset}/valuations/{kept.json()['id']}", json={"value": off})
    assert _refused_off_grid(corrected, currency), corrected.text


async def test_an_asset_moved_to_yen_keeps_no_cents(client: AsyncClient) -> None:
    created = await client.post("/api/v1/assets", json={"name": "Car", "current_value": 12.34, "currency": "EUR"})
    assert created.status_code == 201, created.text
    refused = await client.patch(f"/api/v1/assets/{created.json()['id']}", json={"currency": "JPY"})
    assert _refused_off_grid(refused, "JPY"), refused.text


# ── investments and their snapshots ───────────────────────────────────────────────────────


@pytest.mark.parametrize(("currency", "off", "on"), CASES)
async def test_an_investment_value_off_the_grid_is_refused(
    client: AsyncClient, currency: str, off: float, on: float
) -> None:
    for field in ("current_value", "cost_basis"):
        refused = await client.post("/api/v1/investments", json={"name": "Fund", field: off, "currency": currency})
        assert refused.status_code == 422 and f"more decimals than {currency} has" in refused.text, refused.text
    created = await client.post("/api/v1/investments", json={"name": "Fund", "current_value": on, "currency": currency})
    assert created.status_code == 201, created.text
    holding = created.json()["id"]
    for field in ("current_value", "cost_basis"):
        assert _refused_off_grid(await client.patch(f"/api/v1/investments/{holding}", json={field: off}), currency)
    snapshot = await client.post(
        f"/api/v1/investments/{holding}/snapshots", json={"snapshot_date": "2026-05-01", "value_eur": off}
    )
    assert _refused_off_grid(snapshot, currency), snapshot.text
    kept = await client.post(
        f"/api/v1/investments/{holding}/snapshots", json={"snapshot_date": "2026-05-01", "value_eur": on}
    )
    assert kept.status_code == 201, kept.text
    corrected = await client.patch(
        f"/api/v1/investments/{holding}/snapshots/{kept.json()['id']}", json={"value_eur": off}
    )
    assert _refused_off_grid(corrected, currency), corrected.text
