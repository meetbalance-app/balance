"""Crypto-wallet CRUD and manual sync (K1)."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, inspect, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.demo import block_in_demo
from app.api.deps import get_db
from app.models.crypto_wallet import CryptoWallet
from app.schemas.crypto_wallet import (
    CryptoWalletCreate,
    CryptoWalletRead,
    CryptoWalletUpdate,
)
from app.schemas.money import base_context
from app.services import crypto_service, fx

router = APIRouter()


async def _read(db: AsyncSession, wallet: CryptoWallet) -> CryptoWalletRead:
    """The wallet as the API sends it, with the base its balance is in (#1850): the row's columns,
    its balance from its twin, and `base_currency`, which no column holds."""
    columns = {attr.key: getattr(wallet, attr.key) for attr in inspect(CryptoWallet).column_attrs}
    base = await fx.get_base_currency(db)
    return CryptoWalletRead.model_validate(
        {**columns, "balance_base": wallet.balance_eur, "base_currency": base}, context=base_context(base)
    )


@router.get(
    "",
    response_model=list[CryptoWalletRead],
    summary="List crypto wallets",
)
async def list_wallets(
    include_inactive: bool = False,
    db: AsyncSession = Depends(get_db),
) -> list[CryptoWalletRead]:
    """List crypto wallets, optionally including inactive ones."""
    stmt = select(CryptoWallet).order_by(CryptoWallet.created_at)
    if not include_inactive:
        stmt = stmt.where(CryptoWallet.is_active.is_(True))
    result = await db.execute(stmt)
    return [await _read(db, wallet) for wallet in result.scalars().all()]


@router.post(
    "",
    response_model=CryptoWalletRead,
    status_code=status.HTTP_201_CREATED,
    summary="Add crypto wallet",
    description="Validates the public address (Bitcoin or Ethereum) and adds the wallet. "
    "No private key required.",
    dependencies=[Depends(block_in_demo)],
)
async def create_wallet(
    body: CryptoWalletCreate,
    db: AsyncSession = Depends(get_db),
) -> CryptoWalletRead:
    """Validate the public address and add a new crypto wallet."""
    # ONE ACCOUNT, IN ANY CASE. An Ethereum address is hex: the checksum casing a wallet app copies
    # and the lower case an exchange prints are one account, and a bech32 Bitcoin address is
    # case-insensitive too (a QR code carries it in capitals). Compared as written, the other
    # casing was linked as a second wallet and net worth counted the same coins twice. A legacy
    # Bitcoin address is case-sensitive and is compared as written. `first()`, not
    # `one_or_none()`: two casings linked before this would otherwise turn the refusal into an error.
    folds = body.blockchain == "ETH" or body.address.lower().startswith("bc1")
    same_address = (
        func.lower(CryptoWallet.address) == body.address.lower()
        if folds
        else CryptoWallet.address == body.address
    )
    existing = await db.execute(select(CryptoWallet).where(same_address))
    if existing.scalars().first() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This wallet address is already linked.",
        )
    wallet = CryptoWallet(
        id=f"cw_{uuid.uuid4().hex[:16]}",
        label=body.label,
        blockchain=body.blockchain,
        address=body.address,
    )
    db.add(wallet)
    await db.commit()
    await db.refresh(wallet)
    return await _read(db, wallet)


@router.patch(
    "/{wallet_id}",
    response_model=CryptoWalletRead,
    summary="Update crypto wallet",
    responses={404: {"description": "Wallet not found"}},
)
async def update_wallet(
    wallet_id: str,
    body: CryptoWalletUpdate,
    db: AsyncSession = Depends(get_db),
) -> CryptoWalletRead:
    """Update mutable fields of an existing crypto wallet."""
    wallet = await db.get(CryptoWallet, wallet_id)
    if wallet is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Wallet not found")
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(wallet, key, value)
    await db.commit()
    await db.refresh(wallet)
    return await _read(db, wallet)


@router.delete(
    "/{wallet_id}",
    response_model=dict[str, bool],
    summary="Delete crypto wallet",
    responses={404: {"description": "Wallet not found"}},
)
async def delete_wallet(
    wallet_id: str,
    db: AsyncSession = Depends(get_db),
) -> dict[str, bool]:
    """Delete a crypto wallet by ID."""
    wallet = await db.get(CryptoWallet, wallet_id)
    if wallet is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Wallet not found")
    await db.delete(wallet)
    await db.commit()
    return {"deleted": True}


@router.post(
    "/{wallet_id}/sync",
    response_model=CryptoWalletRead,
    summary="Manual wallet sync",
    description="Fetches the current balance from the blockchain and updates balance_base.",
    responses={404: {"description": "Wallet not found"}},
    dependencies=[Depends(block_in_demo)],
)
async def sync_wallet(
    wallet_id: str,
    db: AsyncSession = Depends(get_db),
) -> CryptoWalletRead:
    """Fetch the current on-chain balance and update balance_eur."""
    wallet = await db.get(CryptoWallet, wallet_id)
    if wallet is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Wallet not found")
    await crypto_service.sync_wallet(wallet, db)
    await db.refresh(wallet)
    return await _read(db, wallet)
