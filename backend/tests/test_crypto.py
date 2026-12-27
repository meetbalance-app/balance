"""Tests for Sprint K: crypto wallets (K1) and the pension/UPO import (K2).

Covers:
- K1: BTC/ETH balance parsing, address validation, FX conversion, net-worth integration.
- K2: pension fields on Investment, the UPO CSV import, snapshot storage.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from unittest.mock import AsyncMock, Mock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.crypto_wallet import CryptoWallet
from app.models.exchange_rate import ExchangeRate
from app.models.investment import Investment
from app.services.crypto_service import (
    _get_btc_quantity,
    _get_eth_quantity,
    sync_wallet,
)

# ── Helpers ──────────────────────────────────────────────────────────────────

def _wallet(**kwargs: object) -> CryptoWallet:
    defaults: dict[str, object] = {
        "id": f"cw_{uuid.uuid4().hex[:16]}",
        "label": "Test wallet",
        "blockchain": "BTC",
        "address": "bc1qtest000000000000000000000000000000",
        "balance_native": 0.0,
        "balance_eur": 0.0,
        "is_active": True,
        "created_at": datetime.utcnow(),
        "updated_at": datetime.utcnow(),
    }
    defaults.update(kwargs)
    return CryptoWallet(**defaults)


def _seed_rate(db: AsyncSession, currency: str, rate: float) -> ExchangeRate:
    # A coin's price as CoinGecko writes it: the source is what tells a price from an ECB quote
    # (`fx.load_coin_prices`, #1848), and the sync reads the price there since #1849.
    er = ExchangeRate(currency=currency, rate=rate, source="coingecko")
    db.add(er)
    return er


# ── K1: Address validation ────────────────────────────────────────────────────

def test_btc_address_validation_valid() -> None:
    """Valid BTC addresses (P2PKH, P2SH, Bech32) are accepted."""
    from app.schemas.crypto_wallet import _validate_address
    _validate_address("BTC", "1A1zP1eP5QGefi2DMPTfTL5SLmv7Divf")  # P2PKH genesis
    _validate_address("BTC", "3J98t1WpEZ73CNmQviecrnyiWrnqRhWNLy")  # P2SH
    _validate_address("BTC", "bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq")  # Bech32


def test_btc_address_validation_invalid() -> None:
    """Invalid BTC addresses are rejected."""
    import pytest as _pytest

    from app.schemas.crypto_wallet import _validate_address
    with _pytest.raises(ValueError):
        _validate_address("BTC", "invalidaddress!")


def test_eth_address_validation_valid() -> None:
    from app.schemas.crypto_wallet import _validate_address
    _validate_address("ETH", "0xAbCd1234abcd1234abcd1234abcd1234abcd1234")


def test_eth_address_validation_invalid() -> None:
    import pytest as _pytest

    from app.schemas.crypto_wallet import _validate_address
    with _pytest.raises(ValueError):
        _validate_address("ETH", "0xshort")


# ── K1: BTC balance-parsing ───────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_btc_balance_parsing() -> None:
    """blockstream.info response → the correct BTC balance (satoshi → BTC)."""
    blockstream_response = {
        "chain_stats": {
            "funded_txo_sum": 150_000_000,  # 1.5 BTC in satoshi
            "spent_txo_sum":   50_000_000,  # 0.5 BTC in satoshi
        }
    }
    mock_resp = Mock()
    mock_resp.json.return_value = blockstream_response
    mock_resp.raise_for_status = Mock()

    with patch("app.services.crypto_service.httpx.AsyncClient") as MockClient:
        instance = AsyncMock()
        instance.__aenter__.return_value = instance
        instance.get = AsyncMock(return_value=mock_resp)
        MockClient.return_value = instance
        balance = await _get_btc_quantity("bc1qtest")

    assert balance == pytest.approx(1.0)  # 1.5 - 0.5 BTC


# ── K1: ETH balance-parsing ───────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_eth_balance_parsing() -> None:
    """Etherscan response → the correct ETH balance (Wei → ETH)."""
    etherscan_response = {
        "status": "1",
        "message": "OK",
        "result": str(int(2.5 * 1e18)),  # 2.5 ETH in Wei
    }
    mock_resp = Mock()
    mock_resp.json.return_value = etherscan_response
    mock_resp.raise_for_status = Mock()

    with patch("app.services.crypto_service.httpx.AsyncClient") as MockClient:
        instance = AsyncMock()
        instance.__aenter__.return_value = instance
        instance.get = AsyncMock(return_value=mock_resp)
        MockClient.return_value = instance
        balance = await _get_eth_quantity("0xAbCd1234abcd1234abcd1234abcd1234abcd1234")

    assert balance == pytest.approx(2.5)


# ── K1: FX conversion ────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_sync_wallet_eur_conversion(db_session: AsyncSession) -> None:
    """sync_wallet converts balance_native → balance_eur through FX rates."""
    # Store a BTC rate in the DB (1 BTC = 60000 EUR)
    _seed_rate(db_session, "BTC", 60_000.0)
    await db_session.flush()

    wallet = _wallet(blockchain="BTC", address="1A1zP1eP5QGefi2DMPTfTL5SLmv7Divfna")
    db_session.add(wallet)
    await db_session.flush()

    blockstream_response = {
        "chain_stats": {
            "funded_txo_sum": 100_000_000,  # 1.0 BTC
            "spent_txo_sum":  0,
        }
    }
    mock_resp = AsyncMock()
    mock_resp.json.return_value = blockstream_response
    mock_resp.raise_for_status = lambda: None

    mock_client = AsyncMock()
    mock_client.get = AsyncMock(return_value=mock_resp)

    mock_resp = Mock()
    mock_resp.json.return_value = blockstream_response
    mock_resp.raise_for_status = Mock()

    with (
        patch("app.services.crypto_service.httpx.AsyncClient") as MockClient,
        patch("app.services.crypto_service.refresh_crypto_rates", new_callable=AsyncMock) as mock_refresh,
    ):
        instance = AsyncMock()
        instance.__aenter__.return_value = instance
        instance.get = AsyncMock(return_value=mock_resp)
        MockClient.return_value = instance
        mock_refresh.return_value = {}
        await sync_wallet(wallet, db_session)

    assert wallet.balance_native == pytest.approx(1.0)
    assert wallet.balance_eur == pytest.approx(60_000.0)
    assert wallet.last_error is None
    assert wallet.last_synced_at is not None


@pytest.mark.asyncio
async def test_sync_wallet_missing_rate_not_valued_one_to_one(db_session: AsyncSession) -> None:
    """A CoinGecko outage before any BTC rate exists must NOT persist the native
    balance 1:1 as EUR (the "1 BTC = EUR 1" corruption). sync_wallet must keep the
    wallet's last-known balance_eur and record last_error instead of a clean success.

    Regression for R2-c: without the guard, fx.to_eur falls back to rate 1.0 for the
    missing BTC rate, so balance_eur is set to the native balance (1.0) and flows into
    net worth grossly under-valued, with last_error left None (a silent success).
    """
    # No BTC rate anywhere in exchange_rates, and the refresh returns {} (outage).
    wallet = _wallet(
        blockchain="BTC",
        address="1A1zP1eP5QGefi2DMPTfTL5SLmv7Divfna",
        balance_eur=0.0,
        balance_native=0.0,
    )
    db_session.add(wallet)
    await db_session.flush()

    blockstream_response = {
        "chain_stats": {"funded_txo_sum": 100_000_000, "spent_txo_sum": 0},  # 1.0 BTC
    }
    mock_resp = Mock()
    mock_resp.json.return_value = blockstream_response
    mock_resp.raise_for_status = Mock()

    with (
        patch("app.services.crypto_service.httpx.AsyncClient") as MockClient,
        patch("app.services.crypto_service.refresh_crypto_rates", new_callable=AsyncMock) as mock_refresh,
    ):
        instance = AsyncMock()
        instance.__aenter__.return_value = instance
        instance.get = AsyncMock(return_value=mock_resp)
        MockClient.return_value = instance
        mock_refresh.return_value = {}  # CoinGecko unavailable → no rate learned
        await sync_wallet(wallet, db_session)

    # The 1:1 fallback (balance_eur == 1.0) must never be persisted; keep last-known.
    assert wallet.balance_eur == pytest.approx(0.0)
    assert wallet.last_error is not None
    assert "rate" in wallet.last_error.lower()


@pytest.mark.asyncio
async def test_sync_wallet_error_stored(db_session: AsyncSession) -> None:
    """On a sync error last_error is updated, and nothing is raised."""
    wallet = _wallet(blockchain="ETH", address="0xAbCd1234abcd1234abcd1234abcd1234abcd1234")
    db_session.add(wallet)
    await db_session.flush()

    mock_client = AsyncMock()
    mock_client.get = AsyncMock(side_effect=Exception("network timeout"))

    with (
        patch("app.services.crypto_service.httpx.AsyncClient") as MockClient,
        patch("app.services.crypto_service.refresh_crypto_rates", new_callable=AsyncMock) as mock_refresh,
    ):
        instance = AsyncMock()
        instance.__aenter__.return_value = instance
        instance.get = AsyncMock(side_effect=Exception("network timeout"))
        MockClient.return_value = instance
        mock_refresh.return_value = {}
        await sync_wallet(wallet, db_session)  # must not raise

    assert wallet.last_error is not None
    assert "timeout" in wallet.last_error.lower() or "network" in wallet.last_error.lower()


# ── K1: Net-worth integration ────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_crypto_counted_in_net_worth(db_session: AsyncSession) -> None:
    """Active crypto wallets count in record_net_worth_snapshot."""
    from app.services.sync_service import record_net_worth_snapshot

    wallet = _wallet(
        id="cw_nwtest",
        blockchain="BTC",
        address="bc1qnwtest00000000000000000000000",
        balance_eur=5_000.0,
        is_active=True,
    )
    db_session.add(wallet)
    await db_session.flush()

    await record_net_worth_snapshot(db_session)
    await db_session.commit()

    from sqlalchemy import select

    from app.models.net_worth_snapshot import NetWorthSnapshot
    result = await db_session.execute(select(NetWorthSnapshot))
    snapshots = list(result.scalars().all())
    assert len(snapshots) == 1
    assert snapshots[0].total_balance >= 5_000.0


# ── K1: REST endpoints ────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_crypto_crud(client: AsyncClient) -> None:
    """Create, fetch, update and delete a crypto wallet."""
    # Create
    resp = await client.post(
        "/api/v1/crypto/wallets",
        json={"label": "Mijn BTC", "blockchain": "BTC", "address": "1A1zP1eP5QGefi2DMPTfTL5SLmv7Divfna"},
    )
    assert resp.status_code == 201
    data = resp.json()
    wallet_id = data["id"]
    assert data["blockchain"] == "BTC"
    assert data["balance_native"] == 0.0

    # Fetch the list
    resp = await client.get("/api/v1/crypto/wallets")
    assert resp.status_code == 200
    assert any(w["id"] == wallet_id for w in resp.json())

    # Change the label
    resp = await client.patch(f"/api/v1/crypto/wallets/{wallet_id}", json={"label": "Nieuw label"})
    assert resp.status_code == 200
    assert resp.json()["label"] == "Nieuw label"

    # Delete
    resp = await client.delete(f"/api/v1/crypto/wallets/{wallet_id}")
    assert resp.status_code == 200
    assert resp.json()["deleted"] is True


@pytest.mark.asyncio
async def test_crypto_duplicate_address_rejected(client: AsyncClient) -> None:
    """Two wallets with the same address are rejected."""
    payload = {"label": "A", "blockchain": "BTC", "address": "1A1zP1eP5QGefi2DMPTfTL5SLmv7Divfna"}
    resp = await client.post("/api/v1/crypto/wallets", json=payload)
    assert resp.status_code == 201
    resp2 = await client.post("/api/v1/crypto/wallets", json=payload)
    assert resp2.status_code == 409


@pytest.mark.asyncio
async def test_crypto_invalid_address_rejected(client: AsyncClient) -> None:
    """An invalid BTC address → 422 from the Pydantic validator."""
    resp = await client.post(
        "/api/v1/crypto/wallets",
        json={"label": "Bad", "blockchain": "BTC", "address": "not-a-real-address"},
    )
    assert resp.status_code == 422


# ── K2: Pension on the Investment model ──────────────────────────────────────

@pytest.mark.asyncio
async def test_pension_investment_create(client: AsyncClient) -> None:
    """Create a pension investment with kind='pension' and the pension fields."""
    resp = await client.post(
        "/api/v1/investments",
        json={
            "name": "Zwitserleven Werkgeverspensioen",
            "kind": "pension",
            "current_value": 45_000.0,
            "pension_provider": "Zwitserleven",
            "pension_type": "werkgeverspensioen",
            "retirement_age": 68,
            "expected_monthly_payout": 850.0,
            "upo_year": 2025,
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["kind"] == "pension"
    assert data["pension_provider"] == "Zwitserleven"
    assert data["pension_type"] == "werkgeverspensioen"
    assert data["retirement_age"] == 68
    assert data["expected_monthly_payout"] == pytest.approx(850.0)
    assert data["upo_year"] == 2025


# ── K2: UPO CSV-import ────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_upo_import_basic(client: AsyncClient, db_session: AsyncSession) -> None:
    """The UPO CSV import processes snapshots and updates current_value."""
    # A pension whose figure has no date yet (#1565). One created through the API is stated today,
    # and a statement from 2025 is older than that: its rows would land as history and move nothing.
    inv_id = "inv_upo_basic"
    db_session.add(
        Investment(
            id=inv_id,
            name="ABP Pensioen",
            kind="pension",
            current_value=0.0,
            currency="EUR",
            is_active=True,
        )
    )
    await db_session.flush()

    # Make a CSV file
    csv_data = (
        "datum,opgebouwd_kapitaal,verwachte_uitkering_per_maand\n"
        "2023-01-01,30000.00,620.00\n"
        "2024-01-01,34000.00,680.00\n"
        "2025-01-01,38500.00,740.00\n"
    )
    resp = await client.post(
        f"/api/v1/investments/{inv_id}/upo-import",
        files={"file": ("upo.csv", csv_data.encode(), "text/csv")},
    )
    assert resp.status_code == 201
    snapshots = resp.json()
    assert len(snapshots) == 3
    dates = [s["snapshot_date"] for s in snapshots]
    assert "2025-01-01" in dates

    # Check that current_value was updated to the most recent snapshot
    resp = await client.get("/api/v1/investments")
    inv = next(i for i in resp.json() if i["id"] == inv_id)
    assert inv["current_value"] == pytest.approx(38_500.0)
    assert inv["expected_monthly_payout"] == pytest.approx(740.0)
    assert inv["upo_year"] == 2025


@pytest.mark.asyncio
async def test_upo_import_missing_columns(client: AsyncClient) -> None:
    """A UPO import without the required columns → 422."""
    resp = await client.post(
        "/api/v1/investments",
        json={"name": "Test", "kind": "pension", "current_value": 0.0},
    )
    inv_id = resp.json()["id"]

    csv_data = "verkeerde_kolom,ook_fout\n1,2\n"
    resp = await client.post(
        f"/api/v1/investments/{inv_id}/upo-import",
        files={"file": ("bad.csv", csv_data.encode(), "text/csv")},
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_upo_import_duplicate_dates_overwritten(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Importing repeatedly on the same date overwrites the existing snapshot."""
    resp = await client.post(
        "/api/v1/investments",
        json={"name": "Snapshot test", "kind": "pension", "current_value": 0.0},
    )
    inv_id = resp.json()["id"]

    csv_v1 = "datum,opgebouwd_kapitaal\n2025-01-01,20000.00\n"
    csv_v2 = "datum,opgebouwd_kapitaal\n2025-01-01,21000.00\n"

    resp1 = await client.post(
        f"/api/v1/investments/{inv_id}/upo-import",
        files={"file": ("v1.csv", csv_v1.encode(), "text/csv")},
    )
    assert resp1.status_code == 201

    resp2 = await client.post(
        f"/api/v1/investments/{inv_id}/upo-import",
        files={"file": ("v2.csv", csv_v2.encode(), "text/csv")},
    )
    assert resp2.status_code == 201

    # Only 1 snapshot for that date
    resp_snaps = await client.get(f"/api/v1/investments/{inv_id}/snapshots")
    assert resp_snaps.status_code == 200
    snaps = resp_snaps.json()
    date_snaps = [s for s in snaps if s["snapshot_date"] == "2025-01-01"]
    assert len(date_snaps) == 1
    assert date_snaps[0]["value_eur"] == pytest.approx(21_000.0)
