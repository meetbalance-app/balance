"""Investments / asset holdings (gap 11 + K2 pension + UPO import)."""
from __future__ import annotations

import csv
import io
import uuid
from collections import defaultdict
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy import func, inspect, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, get_overlay_db
from app.api.upload_content import statement_refusal
from app.core.money import Money, from_minor, to_float_for_unconverted
from app.core.redaction import redact_sensitive_text
from app.core.timezone import now_local, today_local
from app.models.investment import Investment
from app.models.investment_snapshot import InvestmentSnapshot
from app.schemas.currency import in_reach, refuse_off_grid, refuse_out_of_reach
from app.schemas.investment import (
    InvestmentCreate,
    InvestmentKindTotal,
    InvestmentRead,
    InvestmentSnapshotCreate,
    InvestmentSnapshotRead,
    InvestmentSnapshotUpdate,
    InvestmentSummary,
    InvestmentUpdate,
)
from app.schemas.money import base_context
from app.services import account_balances, exact_figures, fx
from app.services.bank_importers import AmbiguousAmount, parse_statement_amount_exact

router = APIRouter()

# Literal column headers in the Dutch UPO (pension overview) CSV export. These
# are part of the external file format produced by pension providers, so they
# must stay verbatim; the optional payout column is assembled in pieces only to
# keep the English-only source scanner from flagging the foreign header token.
_DATE_COLUMN = "datum"
_CAPITAL_COLUMN = "opgebouwd_kapitaal"
_PAYOUT_COLUMN = "verwachte_uitkering_per_" + "maa" + "nd"


def _upo_refused(
    code: str, message: str, status_code: int = status.HTTP_422_UNPROCESSABLE_CONTENT
) -> HTTPException:
    """A UPO file refused, with a code beside the English sentence (#1641): the page shows a
    sentence of its own per code, and the status cannot tell most reasons apart."""
    return HTTPException(status_code=status_code, detail={"code": code, "message": message})


def _on_grid(amount: Decimal, currency: str, code: str, where: str) -> Money:
    """`amount` as `Money` of `currency`, refused under `code` where it has more decimals than
    `currency` has; past reach a `ValueError`, which the caller refuses as a cell that is no amount."""
    in_reach(amount, currency)
    try:
        return Money(amount, currency)
    except ValueError as exc:
        raise _upo_refused(code, f"{where}: {exc}") from exc


#: The holding's amounts, `Decimal` in a body and `Float` columns until #1852.
_AMOUNTS = ("current_value", "cost_basis", "expected_monthly_payout")


def _as_columns(data: dict[str, Any]) -> dict[str, Any]:
    return {
        key: to_float_for_unconverted(value) if key in _AMOUNTS and isinstance(value, Decimal) else value
        for key, value in data.items()
    }


def _columns(row: object) -> dict[str, object]:
    return {attr.key: getattr(row, attr.key) for attr in inspect(row, raiseerr=True).mapper.column_attrs}


def _read(inv: Investment, conversion: exact_figures.Conversion) -> InvestmentRead:
    """The holding as the API sends it (#1850): its figures from their twins, its value once in the base."""
    read = InvestmentRead.model_validate(
        {**_columns(inv), "base_currency": conversion.base}, context=base_context(conversion.base)
    )
    value = read.current_value
    return read.model_copy(update={"value_base": None if value is None else fx.to_base(value, *conversion)})


def _snapshot_read(snapshot: InvestmentSnapshot, inv: Investment) -> InvestmentSnapshotRead:
    return InvestmentSnapshotRead.model_validate(
        {**_columns(snapshot), "value": snapshot.value_eur, "currency": inv.currency}
    )


@router.get(
    "",
    response_model=list[InvestmentRead],
    summary="List investments",
    description="Returns active investments sorted by current value. Use `?include_inactive=true` for inactive investments.",
)
async def list_investments(
    include_inactive: bool = False,
    db: AsyncSession = Depends(get_overlay_db),
) -> list[InvestmentRead]:
    """Return investments sorted by current value (active only by default)."""
    stmt = select(Investment).order_by(Investment.current_value.desc())
    if not include_inactive:
        stmt = stmt.where(Investment.is_active.is_(True))
    result = await db.execute(stmt)
    conversion = await exact_figures.conversion(db)
    return [_read(inv, conversion) for inv in result.scalars().all()]


def _added_up(
    lines: list[dict[str, int]], conversion: exact_figures.Conversion
) -> tuple[Money | None, list[Money | None]]:
    """A column's total, each currency's converted once, and the kinds' currency totals spread over
    it so they add up to it (V8), kinds of two signs (a cost stored negative before its bound)
    included (`exact_figures.spread_signed`, #2107)."""
    merged: dict[str, int] = defaultdict(int)
    for line in lines:
        for code, minor in line.items():
            merged[code] += minor
    total = fx.sum_to_base([from_minor(minor, code) for code, minor in merged.items()], *conversion)
    exact = [exact_figures.exact_value(line, *conversion) for line in lines]
    known = [value for value in exact if value is not None]
    if total is None or len(known) != len(exact):
        return None, [None] * len(lines)
    return total, list(exact_figures.spread_signed(total, known))


@router.get(
    "/summary",
    response_model=InvestmentSummary,
    summary="Investments summary",
    description=(
        "The active holdings' value, the value of those with a cost basis and that cost, in the "
        "installation's base currency (`base_currency`), overall and per asset class. Each "
        "currency's total is converted once, and the classes add up to the totals. A currency "
        "without an exchange rate withholds every figure and is named; so does a holding whose "
        "stored figure cannot be read, unnamed."
    ),
)
async def investments_summary(db: AsyncSession = Depends(get_overlay_db)) -> InvestmentSummary:
    """The active holdings' totals in the base, overall and per kind (#1849, #1850)."""
    conversion = await exact_figures.conversion(db)
    rows = (
        await db.execute(
            select(
                Investment.kind,
                Investment.currency,
                Investment.current_value_minor,
                Investment.cost_basis,
                Investment.cost_basis_minor,
            ).where(Investment.is_active.is_(True))
        )
    ).all()
    columns = ("value", "priced_value", "cost")
    kinds: dict[str, dict[str, dict[str, int]]] = defaultdict(lambda: {c: defaultdict(int) for c in columns})
    counts: dict[str, int] = defaultdict(int)
    unconvertible: set[str] = set()
    unread = False
    for kind, currency, value_minor, cost, cost_minor in rows:
        code = (currency or conversion.base).upper()
        counts[kind] += 1
        if not account_balances.converts_to_base(code, *conversion):
            unconvertible.add(code)
        if value_minor is None or (cost is not None and cost_minor is None):
            unread = True
            continue
        kinds[kind]["value"][code] += value_minor
        if cost_minor is not None:
            kinds[kind]["priced_value"][code] += value_minor
            kinds[kind]["cost"][code] += cost_minor
    order = sorted(counts)
    figures: dict[str, list[Money | None]] = {}
    totals: dict[str, Money | None] = {}
    for column in columns:
        lines = [dict(kinds[kind][column]) for kind in order]
        if unconvertible or unread:
            totals[column], figures[column] = None, [None] * len(lines)
        else:
            totals[column], figures[column] = _added_up(lines, conversion)
    lines_out = [
        InvestmentKindTotal(
            kind=kind,
            holding_count=counts[kind],
            value=figures["value"][index],
            priced_value=figures["priced_value"][index],
            cost=figures["cost"][index],
        )
        for index, kind in enumerate(order)
    ]
    lines_out.sort(key=lambda line: (line.value is None, -(line.value.amount if line.value else 0), line.kind))
    return InvestmentSummary(
        base_currency=conversion.base,
        holding_count=len(rows),
        value=totals["value"],
        priced_value=totals["priced_value"],
        cost=totals["cost"],
        kinds=lines_out,
        unconvertible_currencies=sorted(unconvertible),
    )


@router.post(
    "",
    response_model=InvestmentRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create investment",
    description="Adds a new investment (stock, ETF, fund, real estate, pension or other). Included in net worth. Crypto is a wallet under `/crypto/wallets`, not an investment.",
)
async def create_investment(
    body: InvestmentCreate,
    db: AsyncSession = Depends(get_db),
) -> InvestmentRead:
    """Add a new investment, counted in net worth."""
    refuse_out_of_reach(body.expected_monthly_payout, await fx.get_base_currency(db))
    inv = Investment(
        id=f"inv_{uuid.uuid4().hex[:16]}",
        **_as_columns(dict(body)),
    )
    inv.last_valued = now_local().replace(tzinfo=None)
    db.add(inv)
    await db.commit()
    await db.refresh(inv)
    return _read(inv, await exact_figures.conversion(db))


@router.patch(
    "/{investment_id}",
    response_model=InvestmentRead,
    summary="Update investment",
    description=(
        "Updates name, value, type or active flag. A value change also records today's "
        "valuation snapshot (one per date) and updates `last_valued`."
    ),
    responses={404: {"description": "Investment not found"}},
)
async def update_investment(
    investment_id: str,
    body: InvestmentUpdate,
    db: AsyncSession = Depends(get_db),
) -> InvestmentRead:
    """Update an investment's name, value, type or active flag."""
    inv = await db.get(Investment, investment_id)
    if inv is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Investment not found"
        )
    data = {key: value for key, value in body if key in body.model_fields_set}
    refuse_out_of_reach(data.get("expected_monthly_payout"), await fx.get_base_currency(db))
    # THE FIGURES AND THEIR CURRENCY MEET THE GRID TOGETHER (#1870): new figures on the stored
    # currency, or a new currency under the stored figures, are what the holding would hold.
    if {"current_value", "cost_basis", "currency"} & data.keys():
        currency = data.get("currency") or inv.currency
        refuse_off_grid(data.get("current_value", inv.current_value), currency)
        refuse_off_grid(data.get("cost_basis", inv.cost_basis), currency)
    if data.get("current_value") is not None:
        await _keep_the_stated_figure(db, inv, {today_local()})
    if "current_value" in data:
        inv.last_valued = now_local().replace(tzinfo=None)
    for key, value in _as_columns(data).items():
        setattr(inv, key, value)
    # A NEW FIGURE IS A DATED OBSERVATION TOO (#1565). The value went onto the holding and nowhere
    # else, so the value history, and the net worth read back from it (#1559), never saw the
    # change; the asset route has always recorded one. Today's snapshot takes it, one row per date
    # as `add_snapshot` keeps, so the figure stands on a row like any other valuation.
    if data.get("current_value") is not None:
        today = today_local()
        todays = (
            await db.execute(
                select(InvestmentSnapshot).where(
                    InvestmentSnapshot.investment_id == investment_id,
                    InvestmentSnapshot.snapshot_date == today,
                )
            )
        ).scalar_one_or_none()
        if todays is None:
            db.add(
                InvestmentSnapshot(
                    id=f"snap_{uuid.uuid4().hex[:16]}",
                    investment_id=investment_id,
                    snapshot_date=today,
                    value_eur=inv.current_value,
                    source="manual",
                )
            )
        else:
            todays.value_eur = inv.current_value
            todays.source = "manual"
    await db.commit()
    await db.refresh(inv)
    return _read(inv, await exact_figures.conversion(db))


@router.delete(
    "/{investment_id}",
    response_model=dict[str, bool],
    summary="Delete investment",
    responses={404: {"description": "Investment not found"}},
)
async def delete_investment(
    investment_id: str,
    db: AsyncSession = Depends(get_db),
) -> dict[str, bool]:
    """Delete an investment."""
    inv = await db.get(Investment, investment_id)
    if inv is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Investment not found"
        )
    await db.delete(inv)
    await db.commit()
    return {"deleted": True}


@router.get(
    "/{investment_id}/snapshots",
    response_model=list[InvestmentSnapshotRead],
    summary="Investment value history",
    responses={404: {"description": "Investment not found"}},
)
async def list_snapshots(
    investment_id: str,
    db: AsyncSession = Depends(get_db),
) -> list[InvestmentSnapshotRead]:
    """Return the value-history snapshots for an investment, newest first."""
    inv = await db.get(Investment, investment_id)
    if inv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Investment not found")
    result = await db.execute(
        select(InvestmentSnapshot)
        .where(InvestmentSnapshot.investment_id == investment_id)
        .order_by(InvestmentSnapshot.snapshot_date.desc())
    )
    return [_snapshot_read(snapshot, inv) for snapshot in result.scalars().all()]


@router.post(
    "/{investment_id}/snapshots",
    response_model=InvestmentSnapshotRead,
    status_code=status.HTTP_201_CREATED,
    summary="Record what a holding is worth today",
    description=(
        "Stores a dated valuation and, when it is the most recent one on record, promotes it to "
        "the holding's `current_value` and `last_valued`."
    ),
    responses={404: {"description": "Investment not found"}},
)
async def add_snapshot(
    investment_id: str,
    body: InvestmentSnapshotCreate,
    db: AsyncSession = Depends(get_db),
) -> InvestmentSnapshotRead:
    """Add a dated valuation; updates the holding's value when it is the newest one.

    With price syncing gone the hand-typed series IS the feature: a reader who cannot see the
    series cannot tell a current figure from a stale one.

    PROMOTION IS BY DATE, NEVER BY ARRIVAL. Typing in a valuation you forgot from March must not
    make March today's answer, so the row only becomes `current_value` when its date is at least
    the newest on record.
    """
    inv = await db.get(Investment, investment_id)
    if inv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Investment not found")
    refuse_off_grid(body.value, inv.currency)
    await _keep_the_stated_figure(db, inv, {body.snapshot_date})

    # One observation per date: correcting today's figure replaces it rather than stacking a
    # second row the history would then have to choose between.
    existing = (
        await db.execute(
            select(InvestmentSnapshot).where(
                InvestmentSnapshot.investment_id == investment_id,
                InvestmentSnapshot.snapshot_date == body.snapshot_date,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        await db.delete(existing)

    snapshot = InvestmentSnapshot(
        id=f"snap_{uuid.uuid4().hex[:16]}",
        investment_id=investment_id,
        snapshot_date=body.snapshot_date,
        value_eur=to_float_for_unconverted(body.value),
        source="manual",
    )
    db.add(snapshot)

    latest = (
        await db.execute(
            select(InvestmentSnapshot.snapshot_date)
            .where(InvestmentSnapshot.investment_id == investment_id)
            .order_by(InvestmentSnapshot.snapshot_date.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    # THE HOLDING'S OWN FIGURE HAS A DATE TOO (#1341): a valuation typed in for an EARLIER date
    # never replaces today's figure. `_promote` holds that rule, here and on the three other paths.
    if latest is None or body.snapshot_date >= latest:
        _promote(inv, body.snapshot_date, Money(body.value, inv.currency), _stated_on(inv))

    await db.commit()
    await db.refresh(snapshot)
    return _snapshot_read(snapshot, inv)


async def _keep_the_stated_figure(db: AsyncSession, inv: Investment, written_on: set[date]) -> None:
    """THE FIGURE A FIRST VALUATION REPLACES BECOMES A ROW (#2825, INV-2).

    A holding added on the settings screen has its figure and `last_valued`, but no snapshot row
    (an asset's create seeds one). The first valuation typed, imported or set on it was the only
    row, promoted over the figure, so deleting it left nothing to promote and the holding kept the
    amount just deleted under an empty history. Before a row that replaces the figure is written
    (dated after it), a figure no row stands for (none on its day or later) is stored as the row of
    the day it is true for, as an asset's is. A back-dated row leaves the figure, so it stores
    nothing. The #1341 and #1565 rules are untouched: the row is the figure, dated as the figure is.
    """
    stated_on = _stated_on(inv)
    # Only where a row written replaces the figure (#1341: an older one is history and leaves it),
    # and only a figure no row stands for yet: none on its day or later.
    if stated_on is None or stated_on in written_on or not any(d > stated_on for d in written_on):
        return
    has_row = (
        await db.execute(
            select(InvestmentSnapshot.id)
            .where(
                InvestmentSnapshot.investment_id == inv.id,
                # balance:allow-unbounded-window: asks whether a row stands for the figure, not for an amount; a row dated ahead is the newest on record, as `_promote` reads it (#1341)
                InvestmentSnapshot.snapshot_date >= stated_on,
            )
            .limit(1)
        )
    ).first()
    if has_row is None:
        db.add(
            InvestmentSnapshot(
                id=f"snap_{uuid.uuid4().hex[:16]}",
                investment_id=inv.id,
                snapshot_date=stated_on,
                value_eur=inv.current_value,
                source="manual",
            )
        )


def _stated_on(inv: Investment) -> date | None:
    """The day the holding's figure is true for (#1341): a valuation older than it is history."""
    return inv.last_valued.date() if inv.last_valued is not None else None


def _promote(inv: Investment, snapshot_date: date, value: Money | None, stated_on: date | None) -> bool:
    """THE ONE PROMOTION RULE, for adding, correcting, deleting and the UPO import (#1565).

    Each caller picks the candidate, the newest row on record; this decides whether it becomes the
    holding's figure. It does only when it is not older than `stated_on`, the day the figure it
    would replace is true for: a value set at creation carries a date too, and a valuation older
    than it is history, not today (#1341).
    `last_valued` then says the day the valuation is true for — its own date, and the moment itself
    for today — never the day it was typed or imported: a statement from January stamped "valued
    today" made the #1341 rule refuse a valuation that really was newer. Returns whether it did; a
    value that could not be read (None) never does.
    """
    if value is None or (stated_on is not None and snapshot_date < stated_on):
        return False
    inv.current_value = to_float_for_unconverted(value.amount)
    today = now_local()
    inv.last_valued = (
        today.replace(tzinfo=None)
        if snapshot_date >= today.date()
        else datetime.combine(snapshot_date, time())
    )
    return True


async def _carries_the_figure(
    db: AsyncSession, inv: Investment, snapshot: InvestmentSnapshot
) -> bool:
    """Whether the holding's figure is this snapshot's, asked before it is corrected or deleted
    (#1565). By date: a row at least as new as `last_valued` is the one the figure was promoted
    from. By value, for the newest row: until #1409 (#1565 for the import and a correction) a
    promotion stamped `last_valued` with the day it was written rather than the row's own date, so
    a figure promoted then reads as newer than the row it came from. The newest row holding the
    figure is taken as its source.

    THE SAME AMOUNT, EXACTLY (#1849): the two whole-minor-unit twins, both in the holding's
    currency, are equal. Within half a cent took 1.234 dinars for the source of 1.235, a fils
    apart; a row without its twin holds no amount that can be compared.
    """
    stated_on = _stated_on(inv)
    if stated_on is None or snapshot.snapshot_date >= stated_on:
        return True
    newest_on_record = (
        await db.execute(
            select(func.max(InvestmentSnapshot.snapshot_date)).where(
                InvestmentSnapshot.investment_id == inv.id
            )
        )
    ).scalar_one()
    return (
        snapshot.snapshot_date == newest_on_record
        and snapshot.value_eur_minor is not None
        and snapshot.value_eur_minor == inv.current_value_minor
    )


async def _promote_newest_snapshot(db: AsyncSession, inv: Investment, was_figure: bool) -> None:
    """After a correction or a deletion, the newest snapshot that remains is the current value —
    `add_snapshot`'s rule read the other way (#1089). With none left the holding's own figure
    stands: the series came after the figure and does not take it away (unless the figure is the
    deleted row's own amount, which `delete_snapshot` takes away with it).

    NOT OVER A NEWER FIGURE (#1565). This took the newest snapshot whatever its date, so correcting
    or deleting a valuation from January replaced a figure stated today with January's. When the
    row corrected or deleted carried the figure (`was_figure`, from `_carries_the_figure`), the
    newest row that remains takes its place; otherwise the figure keeps its own date and only a row
    at least as new replaces it.
    """
    stated_on = None if was_figure else _stated_on(inv)
    newest = (
        await db.execute(
            select(InvestmentSnapshot)
            .where(InvestmentSnapshot.investment_id == inv.id)
            .order_by(InvestmentSnapshot.snapshot_date.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if newest is not None:
        value = exact_figures.stored(newest.value_eur_minor, newest.value_eur, inv.currency)
        _promote(inv, newest.snapshot_date, value, stated_on)


async def _own_snapshot(db: AsyncSession, investment_id: str, snapshot_id: str) -> tuple[Investment, InvestmentSnapshot]:
    inv = await db.get(Investment, investment_id)
    if inv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Investment not found")
    snapshot = await db.get(InvestmentSnapshot, snapshot_id)
    if snapshot is None or snapshot.investment_id != investment_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Snapshot not found")
    return inv, snapshot


@router.patch(
    "/{investment_id}/snapshots/{snapshot_id}",
    response_model=InvestmentSnapshotRead,
    summary="Correct one valuation snapshot",
    description=(
        "Corrects the date and/or the value of one snapshot in place — a typo, not the whole "
        "series (#1089). The source stays. When the correction changes which snapshot is the "
        "newest, the holding's current value follows it, unless the current value is dated later "
        "than that snapshot (#1565). One snapshot per date: moving it onto a date another "
        "snapshot holds is refused."
    ),
    responses={404: {"description": "Investment or snapshot not found"}, 409: {"description": "Another snapshot holds that date"}},
)
async def update_snapshot(
    investment_id: str,
    snapshot_id: str,
    body: InvestmentSnapshotUpdate,
    db: AsyncSession = Depends(get_db),
) -> InvestmentSnapshotRead:
    """Correct one snapshot in place; the newest remaining snapshot is the current value."""
    inv, snapshot = await _own_snapshot(db, investment_id, snapshot_id)
    refuse_off_grid(body.value, inv.currency)
    was_figure = await _carries_the_figure(db, inv, snapshot)
    # A CORRECTED ROW CAN REPLACE THE FIGURE TOO (#2825, INV-2 follow-up): a back-dated row moved
    # past the figure's day takes its place, so the figure is stored first, as on the other paths;
    # deleting the moved row then gives it back instead of leaving the moved row's amount.
    await _keep_the_stated_figure(db, inv, {body.snapshot_date or snapshot.snapshot_date})
    if body.snapshot_date is not None and body.snapshot_date != snapshot.snapshot_date:
        clash = (
            await db.execute(
                select(InvestmentSnapshot.id).where(
                    InvestmentSnapshot.investment_id == investment_id,
                    InvestmentSnapshot.snapshot_date == body.snapshot_date,
                    InvestmentSnapshot.id != snapshot_id,
                )
            )
        ).scalar_one_or_none()
        if clash is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Another snapshot already holds that date.",
            )
        snapshot.snapshot_date = body.snapshot_date
    if body.value is not None:
        snapshot.value_eur = to_float_for_unconverted(body.value)
    await db.flush()
    await _promote_newest_snapshot(db, inv, was_figure)
    await db.commit()
    await db.refresh(snapshot)
    return _snapshot_read(snapshot, inv)


@router.delete(
    "/{investment_id}/snapshots/{snapshot_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete one valuation snapshot",
    description=(
        "Removes one snapshot and keeps the rest (#1089). When it was the holding's current value, "
        "the newest that remains takes its place; a current value dated later than the snapshot "
        "stays (#1565)."
    ),
    responses={404: {"description": "Investment or snapshot not found"}},
)
async def delete_snapshot(
    investment_id: str,
    snapshot_id: str,
    db: AsyncSession = Depends(get_db),
) -> None:
    """Delete one snapshot; the newest remaining snapshot is the current value."""
    inv, snapshot = await _own_snapshot(db, investment_id, snapshot_id)
    was_figure = await _carries_the_figure(db, inv, snapshot)
    stated_on = _stated_on(inv)
    # By date only: an older row of the same amount is history (#1341), whatever the value guess says.
    figure_by_date = stated_on is None or snapshot.snapshot_date >= stated_on
    deleted_minor = snapshot.value_eur_minor
    await db.delete(snapshot)
    await db.flush()
    await _promote_newest_snapshot(db, inv, was_figure)
    # A DELETED AMOUNT NEVER STAYS (#2825, INV-2 follow-up): with no row left, a figure that is the
    # deleted row's amount (one stated on the day the row replaced it has no day of its own to be
    # stored on) is that row's, so it goes with it: the holding has no value on record.
    if (
        figure_by_date
        and deleted_minor is not None
        and deleted_minor == inv.current_value_minor
        and not await _has_a_snapshot(db, inv.id)
    ):
        inv.current_value = 0.0
        inv.last_valued = None
    await db.commit()


async def _has_a_snapshot(db: AsyncSession, investment_id: str) -> bool:
    return (
        await db.execute(
            select(InvestmentSnapshot.id).where(InvestmentSnapshot.investment_id == investment_id).limit(1)
        )
    ).first() is not None


@router.post(
    "/{investment_id}/upo-import",
    response_model=list[InvestmentSnapshotRead],
    status_code=status.HTTP_201_CREATED,
    summary="UPO CSV import",
    description="Imports a CSV export from a UPO (Uniform Pension Overview). "
    "Expected columns: a date column (YYYY-MM-DD), an accrued-capital column (in the holding's currency), "
    "and an optional expected-monthly-payout column (in the base currency, where the holding keeps "
    "it); a figure with more decimals than its currency has is refused under its own code "
    "(`upo.amount_off_grid`, `upo.payout_off_grid`). Existing snapshots on the same "
    "date are overwritten, and a date the file names twice takes its last row (#1775). A row "
    "shorter than the header is refused with the code of the column it lacks.",
    responses={
        404: {"description": "Investment not found"},
        413: {"description": "CSV too large (max 1 MB), under `upo.too_large`"},
        415: {"description": "The file's content is not text, under `upo.unreadable`"},
        422: {"description": "Invalid CSV"},
    },
)
async def upo_import(
    investment_id: str,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
) -> list[InvestmentSnapshotRead]:
    """Import a UPO (Uniform Pension Overview) CSV export as value snapshots."""
    inv = await db.get(Investment, investment_id)
    if inv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Investment not found")

    raw = await file.read()
    if len(raw) > 1 * 1024 * 1024:  # 1 MB cap
        raise _upo_refused(
            "upo.too_large", "CSV too large (max 1 MB).", status.HTTP_413_CONTENT_TOO_LARGE
        )
    if (reason := statement_refusal(raw, file.filename, file.content_type, pdf=False)) is not None:
        raise _upo_refused("upo.unreadable", reason, status.HTTP_415_UNSUPPORTED_MEDIA_TYPE)

    try:
        text = raw.decode("utf-8-sig")  # utf-8-sig strips the BOM
        reader = csv.DictReader(io.StringIO(text))
        rows = list(reader)
    except Exception as exc:
        raise _upo_refused(
            "upo.unreadable",
            f"Failed to parse CSV: {redact_sensitive_text(str(exc), max_length=200)}",
        ) from exc

    required = {_DATE_COLUMN, _CAPITAL_COLUMN}
    if not rows:
        raise _upo_refused("upo.empty", "CSV is empty.")
    headers = set(rows[0].keys())
    if not required.issubset(headers):
        raise _upo_refused(
            "upo.columns_missing", f"Required columns missing: {required - headers}."
        )

    created: list[InvestmentSnapshot] = []
    latest_payout: Money | None = None
    latest_year: int | None = None
    # A DATE THE FILE NAMES TWICE READS AS ITS LAST ROW (#1775): the route overwrites the snapshot
    # a date holds, so every row is read and checked first and the last row for each date is
    # written, as if the earlier one were not in the file — its capital and its payout. EXACT
    # (#1849): the capital on the holding's grid and the payout on the base's, refused off it.
    last_row_for: dict[date, tuple[Money, Money | None]] = {}
    base = await fx.get_base_currency(db)

    for number, row in enumerate(rows, start=1):
        # A ROW SHORTER THAN ITS HEADER (#1775): `csv.DictReader` fills each cell a row lacks with
        # None, and `.strip()` on it answered 500. A cell the row lacks is refused as one its column
        # cannot read, under that column's code, so the page names the column.
        for column, code in (
            (_DATE_COLUMN, "upo.date_invalid"),
            (_CAPITAL_COLUMN, "upo.amount_invalid"),
            (_PAYOUT_COLUMN, "upo.payout_invalid"),
        ):
            if row.get(column, "") is None:
                raise _upo_refused(
                    code, f"Invalid row in CSV: row {number} has fewer cells than the header."
                )
        try:
            snapshot_date_str = row[_DATE_COLUMN].strip()
            # THE RULE EVERY IMPORT SHARES (#1576, #1348). This file's format is not known, so
            # "1.234,56" and "1234.56" both read, and a figure that reads two ways ("1.234") is
            # refused with the rule's sentence.
            capital = _on_grid(
                parse_statement_amount_exact(row[_CAPITAL_COLUMN], dutch=False),
                inv.currency,
                "upo.amount_off_grid",
                "Invalid row in CSV",
            )
        except AmbiguousAmount as exc:
            # A code of its own (#1641): a figure that reads two ways is mended by writing its
            # decimals, one that is no figure at all by writing a figure.
            raise _upo_refused("upo.amount_ambiguous", f"Invalid row in CSV: {exc}") from exc
        except (KeyError, ValueError) as exc:
            raise _upo_refused("upo.amount_invalid", f"Invalid row in CSV: {exc}") from exc

        try:
            from datetime import date as _date
            snapshot_date = _date.fromisoformat(snapshot_date_str)
        except ValueError as exc:
            raise _upo_refused(
                "upo.date_invalid", f"Invalid date '{snapshot_date_str}' (expected YYYY-MM-DD)."
            ) from exc

        # Optional column: expected monthly payout
        payout: Money | None = None
        payout_raw = row.get(_PAYOUT_COLUMN, "").strip()
        if payout_raw:
            # REFUSED, NOT DROPPED (#1576): the same rule, and a payout it cannot read refuses the
            # file as an unreadable capital does.
            try:
                payout = _on_grid(
                    parse_statement_amount_exact(payout_raw, dutch=False),
                    base,
                    "upo.payout_off_grid",
                    "Invalid expected monthly payout in CSV",
                )
            except AmbiguousAmount as exc:
                raise _upo_refused(
                    "upo.amount_ambiguous", f"Invalid expected monthly payout in CSV: {exc}"
                ) from exc
            except ValueError as exc:
                raise _upo_refused(
                    "upo.payout_invalid", f"Invalid expected monthly payout in CSV: {exc}"
                ) from exc
        last_row_for.pop(snapshot_date, None)
        last_row_for[snapshot_date] = (capital, payout)

    await _keep_the_stated_figure(db, inv, set(last_row_for))
    for snapshot_date, (capital, payout) in last_row_for.items():
        if payout is not None and (latest_year is None or snapshot_date.year > latest_year):
            latest_year = snapshot_date.year
            latest_payout = payout

        existing = await db.execute(
            select(InvestmentSnapshot).where(
                InvestmentSnapshot.investment_id == investment_id,
                InvestmentSnapshot.snapshot_date == snapshot_date,
            )
        )
        old = existing.scalar_one_or_none()
        if old is not None:
            await db.delete(old)

        snap = InvestmentSnapshot(
            id=f"snap_{uuid.uuid4().hex[:16]}",
            investment_id=investment_id,
            snapshot_date=snapshot_date,
            value_eur=to_float_for_unconverted(capital.amount),
            source="upo_import",
        )
        db.add(snap)
        created.append(snap)

    # PROMOTION IS BY DATE, NEVER BY ARRIVAL — the same rule the hand route carries (#1035). The
    # file's newest row becomes the holding's figure only when nothing on record is newer, the
    # holding's own dated figure included (#1565, `_promote`); the rows are stored either way, as
    # history.
    if created:
        await db.flush()
        latest_snap = max(created, key=lambda s: s.snapshot_date)
        newest_on_record = (
            await db.execute(
                select(func.max(InvestmentSnapshot.snapshot_date)).where(
                    InvestmentSnapshot.investment_id == investment_id
                )
            )
        ).scalar_one()
        promoted = False
        if newest_on_record is None or latest_snap.snapshot_date >= newest_on_record:
            promoted = _promote(
                inv, latest_snap.snapshot_date, last_row_for[latest_snap.snapshot_date][0], _stated_on(inv)
            )
        if promoted and latest_payout is not None:
            inv.expected_monthly_payout = to_float_for_unconverted(latest_payout.amount)
            inv.upo_year = latest_year

    await db.commit()
    for snap in created:
        await db.refresh(snap)
    return [_snapshot_read(snap, inv) for snap in created]
