"""RPT-6 (#2825): the statement of net worth and the formula's net worth are the period's.

A report on a past period composes its statement on the period's last day from each component's
history: an account's walk back from its balance, an investment's last dated value, an asset's or a
debt's last valuation. A component whose value that day is not known withholds its line and the
totals with it. A period that runs to today or later reads the live figure, as the dashboard does.

The household, on 13 November 2026 and on 31 December 2025:

    checking      5,000.00 now     4,000.00 then (1,000.00 booked on 1 March 2026)
    savings       3,000.00         2,000.00 (1,000.00 booked on 1 February 2026)
    card            100.00 owed      300.00 owed (200.00 paid on 5 January 2026)
    fund         12,000.00        10,000.00 (snapshots of 15 December 2025 and 1 October 2026)
    house       300,000.00       280,000.00 (valuations of 1 June 2025 and 1 June 2026)
    mortgage    200,000.00       210,000.00 (valuations of 1 January 2025 and 1 January 2026)
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.models.account import Account
from app.models.account_hide_period import AccountHidePeriod
from app.models.crypto_wallet import CryptoWallet
from app.models.investment import Investment
from app.models.investment_snapshot import InvestmentSnapshot
from app.models.manual_asset import ManualAsset, ManualAssetValuation
from app.models.net_worth_snapshot import NetWorthSnapshot
from app.models.transaction import Transaction
from app.services import net_worth_history, report_planner
from app.services.net_worth import compute_net_worth_in_base

pytestmark = pytest.mark.asyncio

_TODAY = "2026-11-13 12:00:00"
_PAST = date(2025, 12, 31)
_MADE = datetime(2026, 11, 1, 12)


def _eur(amount: str) -> Money:
    return Money(Decimal(amount), "EUR")


async def _household(db: AsyncSession) -> None:
    db.add_all([
        Account(id="chk6", iban="NL00RPT60000000001", name="Current", balance=5000.0, currency="EUR",
                is_active=True, is_manual=False, is_own_account=True, manual_account_kind="checking"),
        Account(id="sav6", iban="NL00RPT60000000002", name="Savings", balance=3000.0, currency="EUR",
                is_active=True, is_manual=False, is_own_account=True, manual_account_kind="savings"),
        Account(id="card6", iban="NL00RPT60000000003", name="Card", balance=-100.0, currency="EUR",
                is_active=True, is_manual=False, is_own_account=True, manual_account_kind="card"),
        Investment(id="inv6", name="Fund", kind="fund", current_value=12_000.0, currency="EUR",
                   is_active=True),
        ManualAsset(id="house6", name="House", kind="property", current_value=300_000.0,
                    currency="EUR", is_active=True),
        ManualAsset(id="mort6", name="Mortgage", kind="mortgage", current_value=200_000.0,
                    currency="EUR", is_active=True),
    ])
    await db.flush()
    db.add_all([
        Transaction(id="t6_chk_1", account_id="chk6", booking_date=date(2025, 6, 1), amount=4000.0,
                    currency="EUR"),
        Transaction(id="t6_chk_2", account_id="chk6", booking_date=date(2026, 3, 1), amount=1000.0,
                    currency="EUR"),
        Transaction(id="t6_sav_1", account_id="sav6", booking_date=date(2025, 1, 10), amount=2000.0,
                    currency="EUR"),
        Transaction(id="t6_sav_2", account_id="sav6", booking_date=date(2026, 2, 1), amount=1000.0,
                    currency="EUR"),
        Transaction(id="t6_card_1", account_id="card6", booking_date=date(2025, 11, 15), amount=-300.0,
                    currency="EUR"),
        Transaction(id="t6_card_2", account_id="card6", booking_date=date(2026, 1, 5), amount=200.0,
                    currency="EUR"),
        InvestmentSnapshot(id="s6_1", investment_id="inv6", snapshot_date=date(2025, 12, 15),
                           value_eur=10_000.0),
        InvestmentSnapshot(id="s6_2", investment_id="inv6", snapshot_date=date(2026, 10, 1),
                           value_eur=12_000.0),
        ManualAssetValuation(id="v6_h1", asset_id="house6", as_of=date(2025, 6, 1), value=280_000.0,
                             source="manual", created_at=_MADE),
        ManualAssetValuation(id="v6_h2", asset_id="house6", as_of=date(2026, 6, 1), value=300_000.0,
                             source="manual", created_at=_MADE),
        ManualAssetValuation(id="v6_m1", asset_id="mort6", as_of=date(2025, 1, 1), value=210_000.0,
                             source="manual", created_at=_MADE),
        ManualAssetValuation(id="v6_m2", asset_id="mort6", as_of=date(2026, 1, 1), value=200_000.0,
                             source="manual", created_at=_MADE),
    ])
    await db.commit()


def _adds_up(sheet: dict) -> None:
    """The statement's lines add up to its totals, and its totals to its net worth."""
    assets = sum((v.amount for _label, v in sheet["asset_lines"]), Decimal(0))
    liabilities = sum((v.amount for v in sheet["liability_kinds"].values()), Decimal(0))
    assert sheet["total_assets"] == _eur(str(assets))
    assert sheet["total_liabilities"] == _eur(str(liabilities))
    assert sheet["net_worth"] == sheet["total_assets"] - sheet["total_liabilities"]


@time_machine.travel(_TODAY, tick=False)
async def test_a_past_day_is_composed_from_each_components_history(db_session: AsyncSession) -> None:
    await _household(db_session)

    sheet = await report_planner._net_worth_breakdown_in_base(db_session, as_of=_PAST)

    lines = dict(sheet["asset_lines"])
    assert lines["Cash & bank"] == _eur("4000")
    assert lines["Savings"] == _eur("2000")
    assert lines["Investments"] == _eur("10000")
    assert lines["Property"] == _eur("280000")
    assert sheet["liability_kinds"]["mortgage"] == _eur("210000")
    assert sheet["liability_kinds"]["Credit cards"] == _eur("300")
    assert sheet["total_assets"] == _eur("296000")
    assert sheet["total_liabilities"] == _eur("210300")
    assert sheet["net_worth"] == _eur("85700")
    _adds_up(sheet)
    # The trajectory's point for the same day says the same.
    assert (await net_worth_history.net_worth_on(db_session, _PAST)).figure == sheet["net_worth"]


@time_machine.travel(_TODAY, tick=False)
async def test_today_and_later_read_the_live_figure(db_session: AsyncSession) -> None:
    await _household(db_session)
    live, _trace = await compute_net_worth_in_base(db_session)

    for as_of in (None, date(2026, 11, 13), date(2026, 11, 30)):
        sheet = await report_planner._net_worth_breakdown_in_base(db_session, as_of=as_of)
        lines = dict(sheet["asset_lines"])
        assert (lines["Cash & bank"], lines["Investments"], lines["Property"]) == (
            _eur("5000"), _eur("12000"), _eur("300000")
        ), as_of
        assert sheet["liability_kinds"]["Credit cards"] == _eur("100"), as_of
        assert sheet["net_worth"] == live == _eur("119900"), as_of
        _adds_up(sheet)


@time_machine.travel(_TODAY, tick=False)
async def test_a_component_not_known_that_day_withholds_its_line_and_the_totals(
    db_session: AsyncSession,
) -> None:
    """A car first valued after the day: its line, the total assets and the net worth are withheld,
    and the lines that were known keep their figures."""
    await _household(db_session)
    db_session.add(ManualAsset(id="car6", name="Car", kind="vehicle", current_value=8_000.0,
                               currency="EUR", is_active=True))
    await db_session.flush()
    db_session.add(ManualAssetValuation(id="v6_car", asset_id="car6", as_of=date(2026, 5, 1),
                                        value=8_000.0, source="manual", created_at=_MADE))
    await db_session.commit()

    sheet = await report_planner._net_worth_breakdown_in_base(db_session, as_of=_PAST)

    lines = dict(sheet["asset_lines"])
    assert lines["Vehicle"] is None
    assert lines["Cash & bank"] == _eur("4000")
    assert sheet["total_assets"] is None
    assert sheet["total_liabilities"] == _eur("210300")
    assert sheet["net_worth"] is None

    rows = await report_planner._dataset_balance_statement(
        db=db_session, from_date=date(2025, 12, 1), to_date=_PAST, dimensions=["line"],
        metrics=["amount"], merged_filters={},
    )
    by_label = {row["label"]: row for row in rows}
    assert by_label["Vehicle"]["amount"] is None
    assert by_label["Total assets"]["amount"] is None
    assert by_label["Net worth"]["amount"] is None


@time_machine.travel(_TODAY, tick=False)
async def test_a_wallet_keeps_no_history_so_a_past_day_withholds_crypto(
    db_session: AsyncSession,
) -> None:
    await _household(db_session)
    db_session.add(CryptoWallet(id="cw6", label="Cold", blockchain="BTC",
                                address="1A1zP1eP5QGefi2DMPTfTL5SLmv7Divfna", balance_eur=500.0,
                                is_active=True))
    await db_session.commit()

    past = await report_planner._net_worth_breakdown_in_base(db_session, as_of=_PAST)
    assert dict(past["asset_lines"])["Crypto"] is None
    assert (past["total_assets"], past["net_worth"], past["crypto_never_valued"]) == (None, None, False)

    now = await report_planner._net_worth_breakdown_in_base(db_session, as_of=date(2026, 11, 13))
    assert dict(now["asset_lines"])["Crypto"] == _eur("500")
    assert now["net_worth"] == _eur("120400")


@time_machine.travel(_TODAY, tick=False)
async def test_the_report_prints_the_periods_statement_and_formula(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Through the preview: the statement's lines add up to its net worth, and the formula's assets,
    liabilities and net worth are the same day's."""
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)
    await _household(db_session)
    config = {
        "layout": [
            {"widgetId": "statement", "x": 0, "y": 0, "w": 6, "h": 4},
            {"widgetId": "formula", "x": 6, "y": 0, "w": 6, "h": 4},
        ],
        "widgets": [
            {"id": "statement", "type": "table", "datasource": {
                "key": "balance_statement", "dimensions": ["line"], "metrics": ["amount"], "filters": {}}},
            {"id": "formula", "type": "kpi", "datasource": {
                "key": "formula", "dimensions": ["line"], "metrics": ["value"],
                "filters": {"formula": "assets - liabilities"}}},
        ],
    }
    resp = await client.post("/api/v1/reports/preview", json={
        "from_date": "2025-12-01", "to_date": "2025-12-31", "locale": "en",
        "runtime_filters": {}, "config_json": config,
    })
    assert resp.status_code == 200, resp.text
    widgets = {w["widget_id"]: w for w in resp.json()["resolved_widgets"]}

    rows = widgets["statement"]["dataset"]
    amount = {row["label"]: Decimal(str(row["amount"])) for row in rows}
    asset_lines = [Decimal(str(r["amount"])) for r in rows if r["group"] == "asset" and r["kind"] == "line"]
    liability_lines = [
        Decimal(str(r["amount"])) for r in rows if r["group"] == "liability" and r["kind"] == "line"
    ]
    assert sum(asset_lines) == amount["Total assets"] == Decimal("296000")
    assert sum(liability_lines) == amount["Total liabilities"] == Decimal("210300")
    assert amount["Total assets"] - amount["Total liabilities"] == amount["Net worth"] == Decimal("85700")

    (formula,) = widgets["formula"]["dataset"]
    assert Decimal(str(formula["assets"])) == Decimal("296000")
    assert Decimal(str(formula["liabilities"])) == Decimal("210300")
    assert Decimal(str(formula["net_worth"])) == Decimal("85700")
    assert Decimal(str(formula["value"])) == Decimal("85700")


@time_machine.travel(_TODAY, tick=False)
async def test_a_stored_snapshot_that_agrees_keeps_the_figures(db_session: AsyncSession) -> None:
    """The household was in Balance by then (created in January 2025), and the day's stored
    snapshot measured what the walk reads: the statement prints its figures."""
    await _household(db_session)
    for model in (Account, Investment, ManualAsset):
        await db_session.execute(update(model).values(created_at=datetime(2025, 1, 1, 12)))
    db_session.add(NetWorthSnapshot(snapshot_date=_PAST, total_balance=85_700.0))
    await db_session.commit()
    assert (await net_worth_history.net_worth_on(db_session, _PAST)).computed is False

    sheet = await report_planner._net_worth_breakdown_in_base(db_session, as_of=_PAST)
    assert sheet["net_worth"] == _eur("85700")
    _adds_up(sheet)


@time_machine.travel(_TODAY, tick=False)
async def test_a_stored_snapshot_that_says_otherwise_withholds_the_totals(
    db_session: AsyncSession,
) -> None:
    """The trajectory prints the stored 90,000.00 for the day; the statement prints no second net
    worth beside it, and keeps the lines it composed."""
    await _household(db_session)
    for model in (Account, Investment, ManualAsset):
        await db_session.execute(update(model).values(created_at=datetime(2025, 1, 1, 12)))
    db_session.add(NetWorthSnapshot(snapshot_date=_PAST, total_balance=90_000.0))
    await db_session.commit()
    assert (await net_worth_history.net_worth_on(db_session, _PAST)).figure == _eur("90000")

    sheet = await report_planner._net_worth_breakdown_in_base(db_session, as_of=_PAST)
    assert (sheet["total_assets"], sheet["total_liabilities"], sheet["net_worth"]) == (None, None, None)
    assert dict(sheet["asset_lines"])["Cash & bank"] == _eur("4000")


@time_machine.travel(_TODAY, tick=False)
async def test_a_holding_switched_off_since_withholds_its_line(db_session: AsyncSession) -> None:
    """A fund held on the day and sold since: its value that day is on file, the day it went is
    not, so its line and the totals are withheld rather than printed without it."""
    await _household(db_session)
    db_session.add(Investment(id="inv6_sold", name="Sold", kind="fund", current_value=0.0,
                              currency="EUR", is_active=False))
    await db_session.flush()
    db_session.add(InvestmentSnapshot(id="s6_sold", investment_id="inv6_sold",
                                      snapshot_date=date(2025, 12, 20), value_eur=7_000.0))
    await db_session.commit()

    sheet = await report_planner._net_worth_breakdown_in_base(db_session, as_of=_PAST)
    assert dict(sheet["asset_lines"])["Investments"] is None
    assert (sheet["total_assets"], sheet["net_worth"]) == (None, None)
    # Before its first value it counted on no day, and withholds nothing.
    earlier = await report_planner._net_worth_breakdown_in_base(db_session, as_of=date(2025, 12, 16))
    assert dict(earlier["asset_lines"])["Investments"] == _eur("10000")
    assert earlier["net_worth"] is not None


@time_machine.travel(_TODAY, tick=False)
async def test_a_hand_figure_after_back_dated_history_is_the_holdings_value(
    db_session: AsyncSession,
) -> None:
    """Added on 1 October 2026 at 12,000.00, with a reading for December 2025 typed in afterwards:
    the reading is history, and on 31 October the holding is worth its own figure."""
    db_session.add(Investment(id="inv6_hand", name="Hand", kind="fund", current_value=12_000.0,
                              currency="EUR", is_active=True, last_valued=datetime(2026, 10, 1, 9)))
    await db_session.flush()
    db_session.add(InvestmentSnapshot(id="s6_hand", investment_id="inv6_hand",
                                      snapshot_date=date(2025, 12, 15), value_eur=10_000.0))
    await db_session.commit()

    october = await report_planner._net_worth_breakdown_in_base(db_session, as_of=date(2026, 10, 31))
    assert dict(october["asset_lines"])["Investments"] == _eur("12000")
    assert october["net_worth"] == _eur("12000")
    december = await report_planner._net_worth_breakdown_in_base(db_session, as_of=_PAST)
    assert december["net_worth"] == _eur("10000")


@time_machine.travel(_TODAY, tick=False)
async def test_a_closed_account_and_a_card_in_credit_on_the_day(db_session: AsyncSession) -> None:
    """An account closed in June 2026 held 700.00 on the day; a card owing 50.00 now stood 150.00
    in credit then. Both are on the day's statement, each on its own side, and it adds up."""
    await _household(db_session)
    db_session.add_all([
        Account(id="old6", iban="NL00RPT60000000004", name="Old", balance=700.0, currency="EUR",
                is_active=True, is_manual=False, is_own_account=True, manual_account_kind="checking",
                closed_on=date(2026, 6, 1)),
        Account(id="card7", iban="NL00RPT60000000005", name="Card 2", balance=-50.0, currency="EUR",
                is_active=True, is_manual=False, is_own_account=True, manual_account_kind="card"),
    ])
    await db_session.flush()
    db_session.add_all([
        Transaction(id="t6_old", account_id="old6", booking_date=date(2025, 3, 1), amount=700.0,
                    currency="EUR"),
        Transaction(id="t7_card_1", account_id="card7", booking_date=date(2025, 11, 1), amount=150.0,
                    currency="EUR"),
        Transaction(id="t7_card_2", account_id="card7", booking_date=date(2026, 2, 1), amount=-200.0,
                    currency="EUR"),
    ])
    await db_session.commit()

    sheet = await report_planner._net_worth_breakdown_in_base(db_session, as_of=_PAST)
    lines = dict(sheet["asset_lines"])
    assert lines["Cash & bank"] == _eur("4700")
    assert lines["Cards in credit"] == _eur("150")
    assert sheet["liability_kinds"]["Credit cards"] == _eur("300")
    assert sheet["net_worth"] == _eur("86550")
    _adds_up(sheet)
    assert (await net_worth_history.net_worth_on(db_session, _PAST)).figure == sheet["net_worth"]


# ── #2899: fewer false withholds ─────────────────────────────────────────────────────────────────
#
# Inside the stored series the household was in Balance from January 2025 on, every row with it,
# and the stored snapshot of the day measured 85,700.00 at 23:55, as the walk reads that day.

_HELD = datetime(2025, 1, 1, 12)
#: A morning in the new year, in UTC as the columns hold it: after the snapshot of 31 December.
_NEXT_MORNING = datetime(2026, 1, 2, 8)


async def _in_balance_since_2025(db: AsyncSession, snapshot_day: date = _PAST) -> None:
    for model in (Account, Investment, ManualAsset, Transaction):
        await db.execute(update(model).values(created_at=_HELD))
    db.add(NetWorthSnapshot(snapshot_date=snapshot_day, total_balance=85_700.0))
    await db.commit()


async def _late_payment(db: AsyncSession, row_id: str, booked: date, amount: float,
                        arrived: datetime = _NEXT_MORNING, **kwargs: object) -> None:
    """A payment out of the current account booked on `booked` that reached Balance at `arrived`;
    the bank's balance now holds it."""
    db.add(Transaction(id=row_id, account_id="chk6", booking_date=booked, amount=amount,
                       currency="EUR", created_at=arrived, **kwargs))
    account = await db.get(Account, "chk6")
    assert account is not None
    await db.execute(
        update(Account).where(Account.id == "chk6").values(balance=account.balance + amount)
    )
    await db.commit()


@time_machine.travel(_TODAY, tick=False)
async def test_a_booking_of_the_day_that_arrived_after_the_snapshot_keeps_the_totals(
    db_session: AsyncSession,
) -> None:
    """A payment of 50.00 booked on 31 December reached Balance on 2 January, after that day's
    snapshot. The day's walk holds it and the snapshot did not; that payment is the whole
    difference, so the statement prints the day it composed, and its lines add up."""
    await _household(db_session)
    await _in_balance_since_2025(db_session)
    await _late_payment(db_session, "t6_late", _PAST, -50.0)
    assert (await net_worth_history.net_worth_on(db_session, _PAST)).figure == _eur("85700")

    sheet = await report_planner._net_worth_breakdown_in_base(db_session, as_of=_PAST)

    assert dict(sheet["asset_lines"])["Cash & bank"] == _eur("3950")
    assert sheet["net_worth"] == _eur("85650")
    _adds_up(sheet)


@time_machine.travel(_TODAY, tick=False)
async def test_late_bookings_that_do_not_make_up_the_difference_still_withhold(
    db_session: AsyncSession,
) -> None:
    """The same late payment beside a snapshot that measured 1,000.00 more than the walk can see:
    the late bookings do not explain the difference, so the totals are withheld."""
    await _household(db_session)
    await _in_balance_since_2025(db_session)
    await db_session.execute(update(NetWorthSnapshot).values(total_balance=86_700.0))
    await _late_payment(db_session, "t6_late", _PAST, -50.0)

    sheet = await report_planner._net_worth_breakdown_in_base(db_session, as_of=_PAST)

    assert (sheet["total_assets"], sheet["total_liabilities"], sheet["net_worth"]) == (None, None, None)
    assert dict(sheet["asset_lines"])["Cash & bank"] == _eur("3950")


@time_machine.travel(_TODAY, tick=False)
async def test_a_booking_arrived_on_the_snapshots_own_day_is_not_late(
    db_session: AsyncSession,
) -> None:
    """A payment that reached Balance on 31 December itself may have been in that day's snapshot
    or not: nothing on file says which, so it explains nothing and the totals are withheld."""
    await _household(db_session)
    await _in_balance_since_2025(db_session)
    await _late_payment(db_session, "t6_same_day", _PAST, -50.0, arrived=datetime(2025, 12, 31, 21))

    sheet = await report_planner._net_worth_breakdown_in_base(db_session, as_of=_PAST)

    assert sheet["net_worth"] is None


@time_machine.travel(_TODAY, tick=False)
async def test_a_day_without_a_snapshot_is_explained_by_what_arrived_since_the_last(
    db_session: AsyncSession,
) -> None:
    """No snapshot was written after 28 December (no sync ran). A payment booked on 30 December
    arrived that day: it is what moved since the snapshot that answers the 31st."""
    await _household(db_session)
    await _in_balance_since_2025(db_session, snapshot_day=date(2025, 12, 28))
    await _late_payment(db_session, "t6_gap", date(2025, 12, 30), -50.0,
                        arrived=datetime(2025, 12, 30, 10))
    answer = await net_worth_history.net_worth_on(db_session, _PAST)
    assert (answer.as_of, answer.figure) == (date(2025, 12, 28), _eur("85700"))

    sheet = await report_planner._net_worth_breakdown_in_base(db_session, as_of=_PAST)

    assert sheet["net_worth"] == _eur("85650")
    _adds_up(sheet)


@time_machine.travel(_TODAY, tick=False)
async def test_an_account_added_after_the_snapshot_is_not_taken_as_late(
    db_session: AsyncSession,
) -> None:
    """An account linked on 10 January with 500.00 on it on 31 December: the series adds it to the
    snapshot on its own (the late entry), so its rows are no late bookings; the late payment on the
    current account is still the whole difference."""
    await _household(db_session)
    await _in_balance_since_2025(db_session)
    linked = datetime(2026, 1, 10, 12)
    db_session.add(Account(id="new6", iban="NL00RPT60000000006", name="New", balance=600.0,
                           currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                           manual_account_kind="checking", created_at=linked))
    await db_session.flush()
    db_session.add_all([
        Transaction(id="t6_new_1", account_id="new6", booking_date=date(2025, 12, 1), amount=500.0,
                    currency="EUR", created_at=linked),
        Transaction(id="t6_new_2", account_id="new6", booking_date=date(2026, 1, 5), amount=100.0,
                    currency="EUR", created_at=linked),
    ])
    await db_session.commit()
    await _late_payment(db_session, "t6_late", _PAST, -50.0)
    assert (await net_worth_history.net_worth_on(db_session, _PAST)).figure == _eur("86200")

    sheet = await report_planner._net_worth_breakdown_in_base(db_session, as_of=_PAST)

    assert dict(sheet["asset_lines"])["Cash & bank"] == _eur("4450")
    assert sheet["net_worth"] == _eur("86150")
    _adds_up(sheet)


@time_machine.travel(_TODAY, tick=False)
async def test_a_late_transfer_into_a_hand_kept_pot_moves_both_sides(db_session: AsyncSession) -> None:
    """A transfer of 100.00 into a hand-kept pot, booked on 31 December, arrived with a payment of
    50.00 the next morning; the transfer pass moved the pot then. The two accounts' moves cancel,
    so the payment alone is the difference, and the statement keeps its totals."""
    await _household(db_session)
    db_session.add(Account(id="pot6", iban="NL00RPT60000000007", name="Pot", balance=1_100.0, currency="EUR",
                           is_active=True, is_manual=True, is_own_account=True,
                           manual_account_kind="savings"))
    await db_session.commit()
    await _in_balance_since_2025(db_session)
    await db_session.execute(update(NetWorthSnapshot).values(total_balance=86_700.0))
    await _late_payment(db_session, "t6_to_pot", _PAST, -100.0, moved_manual_account_id="pot6",
                        moved_manual_minor_units=-10_000)
    await _late_payment(db_session, "t6_late", _PAST, -50.0)

    sheet = await report_planner._net_worth_breakdown_in_base(db_session, as_of=_PAST)

    lines = dict(sheet["asset_lines"])
    assert (lines["Cash & bank"], lines["Savings"]) == (_eur("3850"), _eur("3100"))
    assert sheet["net_worth"] == _eur("86650")
    _adds_up(sheet)


@time_machine.travel(_TODAY, tick=False)
async def test_a_holding_switched_off_before_the_day_is_left_out(db_session: AsyncSession) -> None:
    """A fund sold and a wallet emptied in early 2025, both switched off then and not touched since:
    on 31 December they were already off, so they withhold nothing."""
    await _household(db_session)
    db_session.add_all([
        Investment(id="inv6_gone", name="Gone", kind="fund", current_value=0.0, currency="EUR",
                   is_active=False, created_at=datetime(2024, 1, 1, 12),
                   updated_at=datetime(2025, 3, 1, 12)),
        CryptoWallet(id="cw6_gone", label="Old", blockchain="BTC",
                     address="1BoatSLRHtKNngkdXEeobR76b53LETtpyT", balance_eur=0.0, is_active=False,
                     created_at=datetime(2024, 1, 1, 12), updated_at=datetime(2025, 2, 1, 12)),
    ])
    await db_session.flush()
    db_session.add(InvestmentSnapshot(id="s6_gone", investment_id="inv6_gone",
                                      snapshot_date=date(2024, 6, 1), value_eur=7_000.0))
    await db_session.commit()

    sheet = await report_planner._net_worth_breakdown_in_base(db_session, as_of=_PAST)

    lines = dict(sheet["asset_lines"])
    assert (lines["Investments"], lines["Crypto"]) == (_eur("10000"), _eur("0"))
    assert sheet["net_worth"] == _eur("85700")
    # In June 2024 the fund was held, and it was switched off after that day: withheld then.
    earlier = await report_planner._net_worth_breakdown_in_base(db_session, as_of=date(2024, 6, 30))
    assert earlier["net_worth"] is None


@time_machine.travel(_TODAY, tick=False)
async def test_a_wallet_and_an_asset_switched_off_since_withhold_their_lines(
    db_session: AsyncSession,
) -> None:
    """A wallet added in 2025 and a car valued in 2025, both switched off in April 2026, and a boat
    added in 2025 but first valued in 2026, switched off too: each may have counted on 31 December,
    so each withholds its line and the totals; the lines known keep their figures."""
    await _household(db_session)
    added, off = datetime(2025, 6, 1, 12), datetime(2026, 4, 1, 12)
    db_session.add_all([
        CryptoWallet(id="cw6_off", label="Off", blockchain="BTC",
                     address="1BoatSLRHtKNngkdXEeobR76b53LETtpyT", balance_eur=0.0, is_active=False,
                     created_at=added, updated_at=off),
        ManualAsset(id="car6_off", name="Car", kind="vehicle", current_value=0.0, currency="EUR",
                    is_active=False, created_at=added, updated_at=off),
        ManualAsset(id="boat6_off", name="Boat", kind="other", current_value=0.0, currency="EUR",
                    is_active=False, created_at=added, updated_at=off),
    ])
    await db_session.flush()
    db_session.add_all([
        ManualAssetValuation(id="v6_car_off", asset_id="car6_off", as_of=date(2025, 6, 1),
                             value=8_000.0, source="manual", created_at=_MADE),
        ManualAssetValuation(id="v6_boat_off", asset_id="boat6_off", as_of=date(2026, 2, 1),
                             value=3_000.0, source="manual", created_at=_MADE),
    ])
    await db_session.commit()

    sheet = await report_planner._net_worth_breakdown_in_base(db_session, as_of=_PAST)

    lines = dict(sheet["asset_lines"])
    assert (lines["Crypto"], lines["Vehicle"], lines["Other"]) == (None, None, None)
    assert lines["Cash & bank"] == _eur("4000")
    assert (sheet["total_assets"], sheet["net_worth"]) == (None, None)


@time_machine.travel(_TODAY, tick=False)
async def test_inside_the_stored_series_a_holding_added_later_and_unknown_then_is_left_out(
    db_session: AsyncSession,
) -> None:
    """A wallet and a car added this year, the car first valued in May 2026: the day's snapshot
    could not have held them and the series counts neither on 31 December, so neither withholds
    the totals. Before the first snapshot the same day would withhold (the car test above)."""
    await _household(db_session)
    await _in_balance_since_2025(db_session)
    db_session.add_all([
        CryptoWallet(id="cw6_new", label="New", blockchain="BTC",
                     address="1A1zP1eP5QGefi2DMPTfTL5SLmv7Divfna", balance_eur=500.0,
                     is_active=True, created_at=datetime(2026, 3, 1, 12)),
        ManualAsset(id="car6_new", name="Car", kind="vehicle", current_value=8_000.0,
                    currency="EUR", is_active=True, created_at=datetime(2026, 5, 1, 12)),
    ])
    await db_session.flush()
    db_session.add(ManualAssetValuation(id="v6_car_new", asset_id="car6_new", as_of=date(2026, 5, 1),
                                        value=8_000.0, source="manual", created_at=_MADE))
    await db_session.commit()
    assert (await net_worth_history.net_worth_on(db_session, _PAST)).figure == _eur("85700")

    sheet = await report_planner._net_worth_breakdown_in_base(db_session, as_of=_PAST)

    lines = dict(sheet["asset_lines"])
    assert lines["Crypto"] == _eur("0")
    assert "Vehicle" not in lines
    assert sheet["net_worth"] == _eur("85700")
    _adds_up(sheet)


@time_machine.travel(_TODAY, tick=False)
async def test_rows_on_an_account_out_of_the_totals_that_day_explain_nothing(
    db_session: AsyncSession,
) -> None:
    """A joint account hidden from 1 December to 1 February, at 0.00 then: the snapshot of
    31 December did not hold it, so a payment of 400.00 on it booked that day and arrived on
    2 January is no late booking of that snapshot, and the totals are withheld."""
    await _household(db_session)
    db_session.add(Account(id="hid6", iban="NL00RPT60000000009", name="Joint", balance=0.0,
                           currency="EUR", is_active=True, is_manual=True, is_own_account=True,
                           manual_account_kind="checking"))
    await db_session.commit()
    await _in_balance_since_2025(db_session)
    db_session.add(AccountHidePeriod(account_id="hid6", hidden_on=date(2025, 12, 1),
                                     restored_on=date(2026, 2, 1)))
    db_session.add(Transaction(id="t6_hid", account_id="hid6", booking_date=_PAST, amount=-400.0,
                               currency="EUR", created_at=_NEXT_MORNING))
    await db_session.execute(update(Account).where(Account.id == "hid6").values(balance=-400.0))
    await db_session.commit()
    assert (await net_worth_history.net_worth_on(db_session, _PAST)).figure == _eur("85700")

    sheet = await report_planner._net_worth_breakdown_in_base(db_session, as_of=_PAST)

    assert sheet["net_worth"] is None


@time_machine.travel(_TODAY, tick=False)
async def test_rows_on_an_account_out_of_the_totals_between_the_snapshot_and_the_day(
    db_session: AsyncSession,
) -> None:
    """The last snapshot is of 28 December; an account hidden from 29 December to 1 February was
    in no total on the 31st, so a payment on it booked on the 30th explains nothing either."""
    await _household(db_session)
    db_session.add(Account(id="hid7", iban="NL00RPT60000000010", name="Joint", balance=0.0,
                           currency="EUR", is_active=True, is_manual=True, is_own_account=True,
                           manual_account_kind="checking"))
    await db_session.commit()
    await _in_balance_since_2025(db_session, snapshot_day=date(2025, 12, 28))
    db_session.add(AccountHidePeriod(account_id="hid7", hidden_on=date(2025, 12, 29),
                                     restored_on=date(2026, 2, 1)))
    db_session.add(Transaction(id="t7_hid", account_id="hid7", booking_date=date(2025, 12, 30),
                               amount=-50.0, currency="EUR", created_at=datetime(2025, 12, 30, 10)))
    await db_session.execute(update(Account).where(Account.id == "hid7").values(balance=-50.0))
    await db_session.commit()

    sheet = await report_planner._net_worth_breakdown_in_base(db_session, as_of=_PAST)

    assert sheet["net_worth"] is None
