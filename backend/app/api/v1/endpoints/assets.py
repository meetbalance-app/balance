"""Manual assets & liabilities — a complete net-worth picture (F7).

Track non-bank assets (house, car, valuables, external accounts) and liabilities
(mortgage, loan, credit) with periodic value updates. Asset values add to net
worth; liability values are subtracted. Value history is kept per item.
"""
from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, inspect, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, get_overlay_db
from app.core.money import Money, to_float_for_unconverted, to_minor
from app.core.timezone import now_utc, today_local
from app.models.account import Account
from app.models.manual_asset import LIABILITY_KINDS, ManualAsset, ManualAssetValuation
from app.models.transaction import Transaction
from app.schemas.currency import refuse_off_grid
from app.schemas.manual_asset import (
    IncomingCandidate,
    ManualAssetCreate,
    ManualAssetKindTotal,
    ManualAssetRead,
    ManualAssetSummary,
    ManualAssetUpdate,
    ManualAssetValuationCreate,
    ManualAssetValuationRead,
    ManualAssetValuationUpdate,
)
from app.schemas.money import base_context
from app.services import exact_figures, fx

router = APIRouter()


def _columns(row: object) -> dict[str, object]:
    return {attr.key: getattr(row, attr.key) for attr in inspect(row, raiseerr=True).mapper.column_attrs}


def _asset_read(
    asset: ManualAsset, conversion: exact_figures.Conversion, latest_as_of: date | None = None
) -> ManualAssetRead:
    """The asset as the API sends it (#1850): its value from its twin, and that value once in the base."""
    read = ManualAssetRead.model_validate(
        {**_columns(asset), "is_liability": asset.is_liability, "latest_as_of": latest_as_of,
         "base_currency": conversion.base},
        context=base_context(conversion.base),
    )
    value = read.current_value
    return read.model_copy(update={"value_base": None if value is None else fx.to_base(value, *conversion)})


def _valuation_read(valuation: ManualAssetValuation, asset: ManualAsset) -> ManualAssetValuationRead:
    return ManualAssetValuationRead.model_validate({**_columns(valuation), "currency": asset.currency})


async def _free_the_day(db: AsyncSession, asset_id: str, as_of: date) -> None:
    """One valuation per day (#1978): a new one replaces every row its day holds, a doubled day's too."""
    held = await db.execute(
        select(ManualAssetValuation).where(
            ManualAssetValuation.asset_id == asset_id, ManualAssetValuation.as_of == as_of
        )
    )
    for row in held.scalars().all():
        await db.delete(row)


def _record_valuation(db: AsyncSession, asset: ManualAsset, value: Decimal, as_of: date) -> None:
    """Add a dated valuation row for an asset."""
    db.add(
        ManualAssetValuation(
            id=f"val_{uuid.uuid4().hex[:16]}",
            asset_id=asset.id,
            as_of=as_of,
            value=to_float_for_unconverted(value),
            source="manual",
            created_at=now_utc(),
        )
    )


@router.get(
    "",
    response_model=list[ManualAssetRead],
    summary="List manual assets and liabilities",
    description="Returns active assets and liabilities sorted by value. Use `?include_inactive=true` to include archived items.",
)
async def list_assets(
    include_inactive: bool = False,
    db: AsyncSession = Depends(get_overlay_db),
) -> list[ManualAssetRead]:
    """Return manual assets and liabilities (active only by default).

    Each row carries the date of its newest dated valuation. That is the only figure that can say
    how OLD a value is — `last_valued` is stamped with today whenever anybody writes one, whatever
    date the observation itself carries — and the screen needs it per row to answer how much of
    your net worth is standing still. One index lookup each, on the index the valuations table has
    carried since it was created (`ix_manual_asset_valuations_asset_date`), so it rides along with
    the list rather than becoming a second request per row.
    """
    newest = (
        select(
            ManualAssetValuation.asset_id.label("asset_id"),
            func.max(ManualAssetValuation.as_of).label("latest_as_of"),
        )
        .group_by(ManualAssetValuation.asset_id)
        .subquery()
    )
    stmt = (
        select(ManualAsset, newest.c.latest_as_of)
        .outerjoin(newest, newest.c.asset_id == ManualAsset.id)
        .order_by(ManualAsset.current_value.desc())
    )
    if not include_inactive:
        stmt = stmt.where(ManualAsset.is_active.is_(True))
    result = await db.execute(stmt)
    conversion = await exact_figures.conversion(db)
    return [_asset_read(asset, conversion, latest) for asset, latest in result.all()]


@router.get(
    "/summary",
    response_model=ManualAssetSummary,
    summary="Manual assets/liabilities summary",
    description=(
        "Totals across active manual assets and liabilities, in the installation's base currency "
        "(`base_currency`), and per kind, each side's total spread over its kinds so they add up."
    ),
)
async def assets_summary(
    db: AsyncSession = Depends(get_overlay_db),
) -> ManualAssetSummary:
    """Return the base-currency totals for active manual assets and liabilities, and per kind.

    EXACT, IN THE BASE (#1849, ADR-0045), by the rule net worth's own asset steps follow: each
    value is its whole-minor-unit twin, and each currency's total is converted once
    (`fx.sum_to_base`). The kinds are that total spread over them (V8, #1919).
    """
    from app.services import account_balances

    base, quotes, coin_prices = await exact_figures.conversion(db)
    rows = (
        await db.execute(
            select(
                ManualAsset.kind,
                ManualAsset.current_value_minor,
                ManualAsset.current_value,
                ManualAsset.currency,
            ).where(ManualAsset.is_active.is_(True))
        )
    ).all()
    assets: list[Money] = []
    liabilities: list[Money] = []
    held: defaultdict[str, defaultdict[str, int]] = defaultdict(lambda: defaultdict(int))
    # THE CODES, the reason printed beside the dash: never a 1:1 estimate beside a flag.
    unconvertible: set[str] = set()
    unread = False
    for kind, minor, value, currency in rows:
        code = (currency or base).upper()
        if not account_balances.converts_to_base(code, base, quotes, coin_prices):
            unconvertible.add(code)
            continue
        amount = exact_figures.stored(minor, value, code)
        if amount is None:
            unread = True
        else:
            (liabilities if kind in LIABILITY_KINDS else assets).append(amount)
            held[kind][code] += to_minor(amount)
    counts = Counter(kind for kind, *_ in rows)
    values: dict[str, Money | None] = dict.fromkeys(counts)
    liability_count = sum(1 for kind, *_ in rows if kind in LIABILITY_KINDS)
    asset_count = len(rows) - liability_count
    total_assets = fx.sum_to_base(assets, base, quotes, coin_prices)
    total_liabilities = fx.sum_to_base(liabilities, base, quotes, coin_prices)

    if unconvertible or unread or total_assets is None or total_liabilities is None:
        # The COUNTS survive, a fact this endpoint can still answer; only the money is absent,
        # with the currencies named beside it.
        return ManualAssetSummary(
            base_currency=base,
            total_assets=None,
            total_liabilities=None,
            net=None,
            asset_count=asset_count,
            liability_count=liability_count,
            kinds=_kind_lines(counts, values),
            unconvertible_currencies=sorted(unconvertible),
        )

    for owed, total in ((False, total_assets), (True, total_liabilities)):
        names = sorted(kind for kind in counts if (kind in LIABILITY_KINDS) is owed)
        exact = [exact_figures.exact_value(held[kind], base, quotes, coin_prices) for kind in names]
        known = [value for value in exact if value is not None]
        if len(known) == len(exact):
            values.update(zip(names, exact_figures.spread_signed(total, known), strict=True))
    return ManualAssetSummary(
        base_currency=base,
        total_assets=total_assets,
        total_liabilities=total_liabilities,
        net=total_assets - total_liabilities,
        asset_count=asset_count,
        liability_count=liability_count,
        kinds=_kind_lines(counts, values),
    )


def _kind_lines(counts: Counter[str], values: dict[str, Money | None]) -> list[ManualAssetKindTotal]:
    lines = [ManualAssetKindTotal(kind=kind, count=count, value=values[kind]) for kind, count in counts.items()]
    return sorted(lines, key=lambda line: (line.value is None, -(line.value.amount if line.value else 0), line.kind))


@router.post(
    "",
    response_model=ManualAssetRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create manual asset or liability",
    description="Adds a manually tracked asset or liability. Assets add to net worth; liabilities are subtracted.",
)
async def create_asset(
    body: ManualAssetCreate,
    db: AsyncSession = Depends(get_db),
) -> ManualAssetRead:
    """Create a manual asset or liability and seed its first valuation."""
    columns = {**dict(body), "current_value": to_float_for_unconverted(body.current_value)}
    asset = ManualAsset(id=f"ast_{uuid.uuid4().hex[:16]}", **columns)
    asset.last_valued = now_utc()
    db.add(asset)
    _record_valuation(db, asset, body.current_value, today_local())
    await db.commit()
    await db.refresh(asset)
    return _asset_read(asset, await exact_figures.conversion(db))


@router.patch(
    "/{asset_id}",
    response_model=ManualAssetRead,
    summary="Update manual asset or liability",
    description="Updates name, value, kind or active flag. A value change records the valuation for today, replacing one today holds, and updates `last_valued`.",
    responses={404: {"description": "Asset not found"}},
)
async def update_asset(
    asset_id: str,
    body: ManualAssetUpdate,
    db: AsyncSession = Depends(get_db),
) -> ManualAssetRead:
    """Update a manual asset or liability."""
    asset = await db.get(ManualAsset, asset_id)
    if asset is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Asset not found")
    data = {key: value for key, value in body if key in body.model_fields_set}
    # THE VALUE AND ITS CURRENCY MEET THE GRID TOGETHER (#1870): a new value on the stored currency,
    # or a new currency under the stored value, is the pair the item would hold.
    value = data.get("current_value")
    currency = data.get("currency")
    if value is not None or currency is not None:
        refuse_off_grid(asset.current_value if value is None else value, currency or asset.currency)
    if "current_value" in data and data["current_value"] is not None:
        asset.last_valued = now_utc()
        await _free_the_day(db, asset.id, today_local())
        _record_valuation(db, asset, data["current_value"], today_local())
        data["current_value"] = to_float_for_unconverted(data["current_value"])
    for key, value in data.items():
        if value is not None or key == "notes":
            setattr(asset, key, value)
    await db.commit()
    await db.refresh(asset)
    return _asset_read(asset, await exact_figures.conversion(db))


@router.delete(
    "/{asset_id}",
    response_model=dict[str, bool],
    summary="Delete manual asset or liability",
    responses={404: {"description": "Asset not found"}},
)
async def delete_asset(
    asset_id: str,
    db: AsyncSession = Depends(get_db),
) -> dict[str, bool]:
    """Delete a manual asset or liability and its valuation history."""
    asset = await db.get(ManualAsset, asset_id)
    if asset is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Asset not found")
    await db.delete(asset)
    await db.commit()
    return {"deleted": True}


@router.get(
    "/{asset_id}/valuations",
    response_model=list[ManualAssetValuationRead],
    summary="Asset value history",
    description="Returns the dated value observations for an asset or liability, newest first.",
    responses={404: {"description": "Asset not found"}},
)
async def list_valuations(
    asset_id: str,
    db: AsyncSession = Depends(get_db),
) -> list[ManualAssetValuationRead]:
    """Return the value-history observations for an asset, newest first."""
    asset = await db.get(ManualAsset, asset_id)
    if asset is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Asset not found")
    result = await db.execute(
        select(ManualAssetValuation)
        .where(ManualAssetValuation.asset_id == asset_id)
        .order_by(ManualAssetValuation.as_of.desc())
    )
    return [_valuation_read(valuation, asset) for valuation in result.scalars().all()]


@router.post(
    "/{asset_id}/valuations",
    response_model=ManualAssetValuationRead,
    status_code=status.HTTP_201_CREATED,
    summary="Add asset valuation",
    description="Records a dated value observation. When it is the most recent, the item's current value is updated.",
    responses={404: {"description": "Asset not found"}},
)
async def add_valuation(
    asset_id: str,
    body: ManualAssetValuationCreate,
    db: AsyncSession = Depends(get_db),
) -> ManualAssetValuationRead:
    """Add a dated valuation; updates the item's current value when newest."""
    asset = await db.get(ManualAsset, asset_id)
    if asset is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Asset not found")
    refuse_off_grid(body.value, asset.currency)
    await _free_the_day(db, asset_id, body.as_of)

    valuation = ManualAssetValuation(
        id=f"val_{uuid.uuid4().hex[:16]}",
        asset_id=asset_id,
        as_of=body.as_of,
        value=to_float_for_unconverted(body.value),
        source="manual",
        created_at=now_utc(),
    )
    db.add(valuation)

    latest = (
        await db.execute(
            select(ManualAssetValuation.as_of)
            .where(ManualAssetValuation.asset_id == asset_id)
            .order_by(ManualAssetValuation.as_of.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if latest is None or body.as_of >= latest:
        asset.current_value = valuation.value
        asset.last_valued = now_utc()

    await db.commit()
    await db.refresh(valuation)
    return _valuation_read(valuation, asset)


async def _promote_newest_valuation(db: AsyncSession, asset: ManualAsset) -> None:
    """After a correction or a deletion, the newest observation that remains is the current value.

    `add_valuation` promotes by date on the way in; this is the same rule read the other way, for
    the two writes that can change which row is newest (#1089). With no observation left the
    item's own figure stands — the history came after the figure and does not take it away —
    unless it is the deleted row's own amount, which `delete_valuation` takes away with it.
    """
    newest = (
        await db.execute(
            select(ManualAssetValuation)
            .where(ManualAssetValuation.asset_id == asset.id)
            .order_by(ManualAssetValuation.as_of.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    code = asset.currency
    if newest is not None and exact_figures.stored(newest.value_minor, newest.value, code) != exact_figures.stored(
        asset.current_value_minor, asset.current_value, code
    ):
        asset.current_value = newest.value
        asset.last_valued = now_utc()


async def _own_valuation(db: AsyncSession, asset_id: str, valuation_id: str) -> tuple[ManualAsset, ManualAssetValuation]:
    asset = await db.get(ManualAsset, asset_id)
    if asset is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Asset not found")
    valuation = await db.get(ManualAssetValuation, valuation_id)
    if valuation is None or valuation.asset_id != asset_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Valuation not found")
    return asset, valuation


@router.patch(
    "/{asset_id}/valuations/{valuation_id}",
    response_model=ManualAssetValuationRead,
    summary="Correct one asset valuation",
    description=(
        "Corrects the date and/or the value of one observation in place — a typo, not the whole "
        "history (#1089). The source stays. When the correction changes which observation is the "
        "newest, the item's current value follows it. One observation per date: moving it onto a "
        "date another observation holds is refused."
    ),
    responses={404: {"description": "Asset or valuation not found"}, 409: {"description": "Another observation holds that date"}},
)
async def update_valuation(
    asset_id: str,
    valuation_id: str,
    body: ManualAssetValuationUpdate,
    db: AsyncSession = Depends(get_db),
) -> ManualAssetValuationRead:
    """Correct one valuation in place; the newest remaining observation is the current value."""
    asset, valuation = await _own_valuation(db, asset_id, valuation_id)
    refuse_off_grid(body.value, asset.currency)
    if body.as_of is not None and body.as_of != valuation.as_of:
        clash = (
            await db.execute(
                select(ManualAssetValuation.id).where(
                    ManualAssetValuation.asset_id == asset_id,
                    ManualAssetValuation.as_of == body.as_of,
                    ManualAssetValuation.id != valuation_id,
                )
            )
        ).scalars().first()
        if clash is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Another observation already holds that date.",
            )
        valuation.as_of = body.as_of
    if body.value is not None:
        valuation.value = to_float_for_unconverted(body.value)
    await db.flush()
    await _promote_newest_valuation(db, asset)
    await db.commit()
    await db.refresh(valuation)
    return _valuation_read(valuation, asset)


@router.delete(
    "/{asset_id}/valuations/{valuation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete one asset valuation",
    description=(
        "Removes one observation and keeps the rest (#1089). When it was the newest, the item's "
        "current value follows the newest that remains."
    ),
    responses={404: {"description": "Asset or valuation not found"}},
)
async def delete_valuation(
    asset_id: str,
    valuation_id: str,
    db: AsyncSession = Depends(get_db),
) -> None:
    """Delete one valuation; the newest remaining observation is the current value."""
    asset, valuation = await _own_valuation(db, asset_id, valuation_id)
    deleted_minor = valuation.value_minor
    await db.delete(valuation)
    await db.flush()
    await _promote_newest_valuation(db, asset)
    # A DELETED AMOUNT NEVER STAYS (#2825, INV-2 follow-up): with no observation left, a figure
    # that is the deleted row's amount is that row's (a value changed on the day of its only row
    # replaced that row), so it goes with it: the item has no value on record.
    remains = (
        await db.execute(
            select(ManualAssetValuation.id).where(ManualAssetValuation.asset_id == asset.id).limit(1)
        )
    ).first()
    if remains is None and deleted_minor is not None and deleted_minor == asset.current_value_minor:
        asset.current_value = 0.0
        asset.last_valued = None
    await db.commit()


#: How far the money may lie from the day the debt was stated, and from its amount — the filter #604
#: measured: on 50 synthetic payouts of EUR 1.000 or more it found the payout and nothing else in
#: every one (0 other candidates, 50 of 50).
_CANDIDATE_DAYS = 7
_CANDIDATE_SHARE = Fraction(1, 100)


@router.get(
    "/{asset_id}/incoming-candidates",
    response_model=list[IncomingCandidate],
    summary="Bookings that could be the money a debt brought in",
    description=(
        "For a liability: incoming bookings in its currency within 7 days of the date it was "
        "stated and within 1% of its amount — the step after saving a debt offers these, and the "
        "reader chooses (#604). Empty for an asset, and for a debt with no such booking."
    ),
    responses={404: {"description": "No asset with this id."}},
)
async def incoming_candidates(asset_id: str, db: AsyncSession = Depends(get_db)) -> list[IncomingCandidate]:
    asset = await db.get(ManualAsset, asset_id)
    if asset is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Asset not found.")
    if asset.kind not in LIABILITY_KINDS:
        return []
    # A debt of nothing, or of an amount nobody could state, has no money to look for; one stored
    # negative before the bound is looked for at its size, as the float route compared it.
    debt = exact_figures.stored(asset.current_value_minor, asset.current_value, asset.currency)
    size = 0 if debt is None else abs(to_minor(debt))
    if not size:
        return []
    stated = (
        await db.execute(
            select(func.max(ManualAssetValuation.as_of)).where(ManualAssetValuation.asset_id == asset.id)
        )
    ).scalar_one_or_none() or today_local()
    rows = (
        await db.execute(
            select(Transaction, Account.name)
            .join(Account, Account.id == Transaction.account_id)
            .where(
                Transaction.amount > 0,
                Transaction.currency == asset.currency,
                Transaction.booking_date >= stated - timedelta(days=_CANDIDATE_DAYS),
                Transaction.booking_date <= stated + timedelta(days=_CANDIDATE_DAYS),
                Transaction.duplicate_of_id.is_(None),
                Transaction.is_internal_transfer.is_(False),
            )
        )
    ).all()
    # WITHIN ONE PERCENT, in whole minor units of the one currency (#1849): exact, so a payout one
    # percent off is in, where the float band's binary edge left it out.
    found: list[tuple[Transaction, str, Money, int]] = []
    for txn, account_name in rows:
        paid = exact_figures.stored(txn.amount_minor, txn.amount, asset.currency)
        if paid is None:
            continue
        off = abs(to_minor(paid) - size)
        if off <= size * _CANDIDATE_SHARE:
            found.append((txn, account_name, paid, off))
    found.sort(key=lambda hit: (abs((hit[0].booking_date - stated).days), hit[3]))
    return [
        IncomingCandidate(
            transaction_id=txn.id,
            booking_date=txn.booking_date,
            counterparty_name=txn.counterparty_name,
            amount=paid,
            currency=txn.currency,
            account_name=account_name,
            excluded_from_reports=txn.excluded_from_reports,
        )
        for txn, account_name, paid, _ in found
    ]
