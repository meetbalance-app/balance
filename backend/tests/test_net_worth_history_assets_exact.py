"""Net worth on a past day reads the assets' whole-minor-unit twins, not their float columns (#1849).

`load_holdings` read a debt's or an asset's dated valuations (`ManualAssetValuation.value`) and an
investment's dated values (`InvestmentSnapshot.value_eur`, in the holding's currency) and own figure
(`Investment.current_value`) as floats, and the exact side read each float back with `from_float`.
It now reads the twins #1847 keeps beside them (`value_minor`, `value_eur_minor`,
`current_value_minor`) for the exact side; the float view keeps its columns.

THE PROBE: a twin that says one cent more than its float. The triggers keep the two equal, so the
probe writes the twin on its own: the figure is the twin's. A twin that is missing withholds the
day, never a zero. With EUR and with USD as the base.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.exchange_rate import ExchangeRate
from app.models.investment import Investment
from app.models.investment_snapshot import InvestmentSnapshot
from app.models.manual_asset import ManualAsset, ManualAssetValuation
from app.services.net_worth_history import net_worth_on
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency

pytestmark = pytest.mark.asyncio


def _days() -> tuple[date, date]:
    today = today_local()
    return today - timedelta(days=60), today - timedelta(days=30)


async def _seed(db: AsyncSession) -> date:
    valued, asked = _days()
    db.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db.add(ManualAsset(id="ma_nwa", name="House", kind="property", current_value=1000.0,
                       currency="EUR", is_active=True,
                       created_at=datetime.combine(valued, datetime.min.time())))
    db.add(Investment(id="inv_nwa", name="Fund", currency="USD", current_value=200.0,
                      is_active=True, created_at=datetime.combine(valued, datetime.min.time())))
    await db.flush()
    db.add(ManualAssetValuation(id="val_nwa", asset_id="ma_nwa", as_of=valued, value=1000.0,
                                source="manual", created_at=datetime.combine(valued, datetime.min.time())))
    db.add(InvestmentSnapshot(id="snap_nwa", investment_id="inv_nwa", snapshot_date=valued,
                              value_eur=200.0))
    await db.commit()
    return asked


async def test_the_exact_side_reads_the_twins(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    asked = await _seed(db_session)
    before = await net_worth_on(db_session, asked)
    assert before.figure is not None
    # One cent more in each twin than in its float.
    await db_session.execute(text("UPDATE manual_asset_valuations SET value_minor = 100001"))
    await db_session.execute(text("UPDATE investment_snapshots SET value_eur_minor = 20001"))
    await db_session.commit()
    after = await net_worth_on(db_session, asked)
    assert after.figure is not None
    # EUR base: 1000.01 + 200.01 dollars (160.008 euros, 160.01); USD base: 1250.01 + 200.01.
    assert (str(before.figure.amount), str(after.figure.amount)) == {
        "EUR": ("1160.00", "1160.02"),
        "USD": ("1450.00", "1450.02"),
    }[base_currency.code]


async def test_a_missing_twin_withholds_the_day(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    asked = await _seed(db_session)
    await db_session.execute(text("UPDATE manual_asset_valuations SET value_minor = NULL"))
    await db_session.commit()
    day = await net_worth_on(db_session, asked)
    assert day.figure is None


async def test_a_holding_valued_only_by_hand_reads_its_own_twin(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    valued, asked = _days()
    db_session.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db_session.add(Investment(id="inv_hand", name="Hand", currency="USD", current_value=200.0,
                              is_active=True, last_valued=datetime.combine(valued, datetime.min.time()),
                              created_at=datetime.combine(valued, datetime.min.time())))
    await db_session.commit()
    await db_session.execute(text("UPDATE investments SET current_value_minor = 20001"))
    await db_session.commit()
    day = await net_worth_on(db_session, asked)
    assert day.figure is not None
    assert str(day.figure.amount) == {"EUR": "160.01", "USD": "200.01"}[base_currency.code]
