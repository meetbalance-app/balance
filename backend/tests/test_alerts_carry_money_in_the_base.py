"""An alert carries the money it decided on, in the installation's base (#1850, #1849).

`Alert.amount` and `.limit` were floats: the converted decisions handed the wire the float of each
`Money`, and the goal, the subscription and the suggested-threshold paths still computed in floats
of their own. Now a money kind carries `Money` in the base and says which (`base_currency`); the
box's kinds (the disk, the backups, the history, a double import) carry their percentage, days or
rows as before, and the schema holds each kind to its unit. On the wire both are the number they
were, so the OpenAPI document and the frontend's types do not move.

Parity, as `test_alerts_parity.py` holds the budget, balance and debit lines: the goal pace and the
subscription deviation are held to the float rules they replaced (frozen below) over tables of
figures on and a cent around each line, with EUR and with USD as the base; every decision or
figure that changed is named with its reason. A fingerprint an acknowledgement stored before the
change still hides its alert. The texts a mail or a push sends write the base's sign through
`currency_sign.sign_of`: a dollar installation's alert says $, never EUR.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from datetime import date, timedelta
from decimal import Decimal

import pytest
import time_machine
from httpx import AsyncClient
from pydantic import ValidationError
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.config import apply_db_overrides, get_settings
from app.core.money import Money
from app.core.timezone import today_local
from app.models.account import Account
from app.models.auth import AuthUser
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.schemas.dashboard import Alert
from app.schemas.dashboard_trends import SavingsGoal
from app.schemas.money import money_number
from app.services import alerts, demo_data, email_alerts, push_notifications
from app.services.alerts import build_alert_fingerprint
from app.services.recurring_expenses import invalidate_recurring_cache
from app.services.settings_store import load_settings_overrides
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency
from tests.schema_template import create_schema
from tests.test_engine import _account, _txn


def _m(text: str, code: str) -> Money:
    return Money(Decimal(text), code)


# ── The schema holds each kind to its unit ─────────────────────────────────────────────────────


def test_a_money_kind_carries_money_in_its_base_and_a_box_kind_never_does() -> None:
    usd = _m("460.00", "USD")
    alert = Alert(id="b", kind="budget_overrun", severity="warning", label="Food", base_currency="USD",
                  amount=usd, limit=_m("500.00", "USD"), pct=92.0)
    assert alert.amount == usd
    assert json.loads(alert.model_dump_json())["amount"] == 460.0, "on the wire: the number it was"
    with pytest.raises(ValidationError, match="only if its kind is money"):
        Alert(id="b", kind="budget_overrun", severity="warning", label="Food", amount=460.0)
    with pytest.raises(ValidationError, match="only if its kind is money"):
        Alert(id="d", kind="low_disk", severity="warning", label="Disk", amount=usd, base_currency="USD")
    with pytest.raises(ValidationError, match="in its base_currency"):
        Alert(id="b", kind="budget_overrun", severity="warning", label="Food", base_currency="EUR", amount=usd)
    days = Alert(id="s", kind="backup_stale", severity="warning", label="Backup", amount=3, limit=2)
    assert (days.amount, days.limit, days.base_currency) == (3.0, 2.0, None)


def test_the_wire_shape_of_an_amount_did_not_move() -> None:
    """`MoneyNumber | Mixed | None` folds to the float field's schema: OpenAPI and `types.ts` keep it."""
    properties = Alert.model_json_schema(mode="serialization")["properties"]
    for name in ("amount", "limit"):
        assert properties[name]["anyOf"] == [{"type": "number"}, {"type": "null"}]
    assert properties["base_currency"]["anyOf"] == [{"type": "string"}, {"type": "null"}]


# ── A fingerprint an acknowledgement holds ─────────────────────────────────────────────────────


def _old_fingerprint(alert: Alert, amount: float | None, limit: float | None) -> str:
    """`build_alert_fingerprint` before #1850 (frozen): the floats rounded to the cent."""
    payload = {
        "id": alert.id, "kind": alert.kind, "severity": alert.severity, "label": alert.label,
        "amount": None if amount is None else round(float(amount), 2),
        "limit": None if limit is None else round(float(limit), 2),
        "pct": None if alert.pct is None else round(float(alert.pct), 1),
        "message": alert.message, "category_id": alert.category_id, "account_id": alert.account_id,
    }
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@pytest.mark.parametrize("code", ["EUR", "USD", "JPY"])
def test_the_fingerprint_of_money_is_the_one_its_float_had(code: str) -> None:
    for text in ("0.01", "12.30", "1234.56", "999999.99", "-40.10"):
        amount = Money(Decimal(text), code) if code != "JPY" else Money(Decimal(text).to_integral_value(), code)
        alert = Alert(id="low_balance:a", kind="low_balance", severity="warning", label="Checking",
                      base_currency=code, amount=amount, limit=amount)
        assert build_alert_fingerprint(alert) == _old_fingerprint(alert, money_number(amount), money_number(amount))


def test_a_three_decimal_base_fingerprints_its_third_decimal() -> None:
    """THE ONE FINGERPRINT THAT MOVES: the float was rounded to two decimals whatever the base, so a
    dinar's third decimal was not in it. Now the amount is as sent: an acknowledged alert of a KWD
    installation whose amount has a third decimal shows once more, and two amounts a fils apart are
    two alerts."""
    amount = _m("1.235", "KWD")
    alert = Alert(id="low_balance:a", kind="low_balance", severity="warning", label="Checking",
                  base_currency="KWD", amount=amount, limit=_m("2.000", "KWD"))
    assert build_alert_fingerprint(alert) != _old_fingerprint(alert, 1.235, 2.0)
    assert build_alert_fingerprint(alert.model_copy(update={"amount": _m("1.234", "KWD")})) != (
        build_alert_fingerprint(alert)
    )


@time_machine.travel("2026-06-15 12:00:00", tick=False)
async def test_an_acknowledgement_stored_before_still_hides_its_alert(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The acknowledgement table holds the fingerprint the float alert had: it still matches."""
    reference = date(2026, 6, 15)
    monkeypatch.setattr("app.api.v1.endpoints.dashboard.today_local", lambda: reference)
    db_session.add(AuthUser(username="ack-before", password_hash="dummy-hash"))
    db_session.add(Category(id="cat_ack", name="Ack Groceries", monthly_budget=100.0))
    acc = _account("acc_ack", "NL00TEST0000001850")
    db_session.add(acc)
    # Another alert beside it, as one leaking in from elsewhere would be: the ack hides only its own.
    db_session.add(Account(id="acc_ack_low", iban="NL00TEST0000002112", name="Low", balance=5.0, currency="EUR",
                           is_active=True, is_own_account=True, balance_source="provider", low_balance_threshold=50.0))
    await db_session.flush()
    row = _txn("t_ack", acc.id, amount=-95.55, booking_date=date(2026, 6, 5))
    row.category_id = "cat_ack"
    db_session.add(row)
    await db_session.commit()

    listed = (await client.get("/api/v1/dashboard/alerts")).json()
    assert "low_balance:acc_ack_low" in [alert["id"] for alert in listed], listed
    (shown,) = [alert for alert in listed if alert["category_id"] == "cat_ack"]
    assert (shown["amount"], shown["limit"], shown["base_currency"]) == (95.55, 100.0, "EUR")
    before = Alert(id=shown["id"], kind="budget_overrun", severity="warning", label="Ack Groceries",
                   pct=95.55 / 100.0 * 100, category_id="cat_ack")
    stored = _old_fingerprint(before, 95.55, 100.0)
    assert shown["fingerprint"] == stored
    ack = await client.post(f"/api/v1/dashboard/alerts/{shown['id']}/ack", json={"fingerprint": stored})
    assert ack.status_code == 204
    after = (await client.get("/api/v1/dashboard/alerts")).json()
    assert [alert["id"] for alert in after] == [alert["id"] for alert in listed if alert["id"] != shown["id"]]


# ── An account's own threshold that cannot be read ─────────────────────────────────────────────


async def test_a_stored_infinite_threshold_is_none_and_the_next_one_applies(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """An infinity an old row holds has no twin (the trigger writes NULL): it is no threshold, so the
    global one decides, where an infinite line would have put every balance under it."""
    base = str(base_currency)
    db_session.add(Account(id="acc_inf", iban="NL00INFT0000001850", name="Checking", balance=50.0, currency=base,
                           is_active=True, is_own_account=True, balance_source="provider", low_balance_threshold=20.0))
    await db_session.commit()
    await db_session.execute(update(Account).where(Account.id == "acc_inf").values(low_balance_threshold=float("inf")))
    await db_session.commit()
    twin = await db_session.scalar(select(Account.low_balance_threshold_minor).where(Account.id == "acc_inf"))
    assert twin is None

    (alert,) = await alerts._low_balance_alerts(db_session, 100.0)
    assert (alert.account_id, alert.amount, alert.limit) == ("acc_inf", _m("50.00", base), _m("100.00", base))
    assert await alerts._low_balance_alerts(db_session, 0.0) == [], "no global line and no own one: silent"


# ── The goal pace, against the float rule it replaced ──────────────────────────────────────────

_REQUIRED = ("100.00", "0.30", "33.33", "1234.56", "7.00", "45.45", "0.10", "999.99", "5.65")


def _cent_around(value: Decimal) -> list[Decimal]:
    cent = Decimal("0.01")
    exact = value.quantize(cent)
    return [exact - cent, exact, exact + cent] if exact == value else [
        value.quantize(cent, rounding="ROUND_FLOOR"), value.quantize(cent, rounding="ROUND_CEILING")
    ]


def _old_goal(pace: float, required: float, months_left: int) -> tuple[str, float, float, float] | None:
    """`_goal_risk_alerts` before #1850 (frozen), over the card's floats."""
    if required <= 0.0:
        return None
    pace_pct = pace / required * 100.0
    if pace_pct >= 100.0:
        return None
    severity = "critical" if pace_pct < 80.0 or months_left <= 1 else "warning"
    return severity, round(pace, 2), round(required, 2), round(pace_pct, 1)


#: Every goal decision that changed, with why. ONE DID, and the new answer is the right one: a pace
#: of exactly 80 % is not under 80 %, so the goal is a warning, where the float quotient of 4.52
#: over 5.65 came out at 79.999… and called it critical. The severity is in the fingerprint, so a
#: critical goal alert acknowledged at exactly 80 % shows once more, as a warning. Every other pace
#: on and a cent around 80 % and 100 % fell on the same side in floats as in whole cents.
_GOAL_CHANGED: dict[tuple[str, str], str] = {
    ("5.65", "4.52"): "exactly 80 %: a warning, not critical (the float's 79.999… was under 80)",
}


@pytest.mark.parametrize("base", ["EUR", "USD"])
async def test_every_goal_pace_decision_is_the_float_one(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, base: str
) -> None:
    today = today_local()
    target = today + timedelta(days=400)
    goals = []
    for required in _REQUIRED:
        for share in (Decimal("0.8"), Decimal(1)):
            for pace in _cent_around(Decimal(required) * share):
                goals.append(SavingsGoal(
                    base_currency=base, account_id=f"{required}:{pace}", name="Goal", current_balance=None,
                    goal=_m("10000", base), progress=0.5, target_date=target, months_remaining=13,
                    required_monthly=_m(required, base), recent_monthly_rate=_m(str(pace), base),
                ))

    async def _goals(_db: AsyncSession, _today: date) -> list[SavingsGoal]:
        return goals

    monkeypatch.setattr("app.api.v1.endpoints.dashboard_trends.savings_goals_in_base", _goals)
    fired = {a.account_id: a for a in await alerts._goal_risk_alerts(db_session, today)}

    months_left = alerts._months_remaining(today, target)
    changed = {}
    for goal in goals:
        assert goal.required_monthly is not None and goal.recent_monthly_rate is not None
        required, pace = goal.required_monthly, goal.recent_monthly_rate
        old = _old_goal(money_number(pace), money_number(required), months_left)
        new = fired.get(goal.account_id)
        shown = None if new is None else (new.severity, money_number(new.amount), money_number(new.limit), new.pct)
        if shown != old:
            changed[(str(required.amount), str(pace.amount))] = _GOAL_CHANGED.get(
                (str(required.amount), str(pace.amount))
            )
        if new is not None:
            assert (new.amount, new.limit, new.base_currency) == (pace, required, base)
    assert changed == _GOAL_CHANGED
    assert {a.severity for a in fired.values()} == {"warning", "critical"}


# ── The subscription deviation, against the float rule it replaced ─────────────────────────────


def _old_anomaly(latest: float, prior: list[float]) -> tuple[float, float, float] | None:
    """`_subscription_anomaly_alerts` before #1850 (frozen): (amount, limit, pct), or None."""
    ordered = sorted(abs(a) for a in prior)
    mid = len(ordered) // 2
    median = ordered[mid] if len(ordered) % 2 == 1 else (ordered[mid - 1] + ordered[mid]) / 2.0
    if median == 0:
        return None
    deviation = (abs(latest) - median) / median
    if abs(deviation) < 0.15:
        return None
    return abs(latest), round(median, 2), round(deviation * 100, 1)


#: (party, latest, the charges before it). Each a subscription of its own, in the base.
_CHARGES = (
    ("up_on", "115.00", ("100.00", "100.00", "100.00")),
    ("up_under", "114.99", ("100.00", "100.00", "100.00")),
    ("down_on", "85.00", ("100.00", "100.00", "100.00")),
    ("down_under", "85.01", ("100.00", "100.00", "100.00")),
    ("odd_cents", "23.00", ("19.99", "20.01", "19.97")),
    ("half_a_cent", "1.50", ("1.00", "1.01", "1.01", "1.00")),
    ("two_history", "50.00", ("10.00", "10.00")),
    ("nine_up_on", "10.35", ("9.00", "9.00", "9.00")),
    ("eight_up_on", "9.20", ("8.00", "8.00", "8.00")),
    ("four_sixty_down_on", "3.91", ("4.60", "4.60", "4.60")),
)
#: What changed. A median of half a cent is rounded once, a half away from zero, where the float
#: rounded the binary 1.005 (1.00499…) down. And a charge exactly 15 % off its median is not "more
#: than 15 %": it never fires now. The float's quotient fell either side of 0.15 by the binary
#: noise: 10.35 against 9.00 was 0.1499… and stayed silent, 115 against 100 was 0.15 and fired.
#: Measured over every median from 0.20 to 2000.00 in steps of 0.20, a charge 15 % up and 15 %
#: down: the float fired on 12,420 of those 20,000 and stayed silent on 7,580.
_ANOMALY_CHANGED = {
    "half_a_cent": "the limit, 1.005 rounded once: 1.01 (the float rounded 1.00499… to 1.00)",
    "up_on": "exactly 15 % up is not more than 15 % (the float's 0.15 fired)",
    "down_on": "exactly 15 % down is not more than 15 % (the float's 0.15 fired)",
}


async def test_every_subscription_deviation_is_the_float_one(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    base = str(base_currency)
    today = today_local()
    acc = Account(id="acc_subs", iban="NL00SUBS0000001850", name="Checking", balance=0.0, currency=base,
                  is_active=True, is_own_account=True)
    db_session.add(acc)
    await db_session.flush()
    for party, latest, prior in _CHARGES:
        for back, amount in enumerate((latest, *prior)):
            day = today - timedelta(days=1 + 30 * back)
            db_session.add(Transaction(
                id=f"sub_{party}_{back}", account_id=acc.id, booking_date=day, value_date=day,
                amount=-float(amount), currency=base, counterparty_name=f"Sub {party}", is_subscription=True,
            ))
    await db_session.commit()

    fired = {a.label: a for a in await alerts._subscription_anomaly_alerts(db_session, today)}

    changed = {}
    for party, latest, prior in _CHARGES:
        old = _old_anomaly(float(latest), [float(p) for p in prior]) if len(prior) >= 3 else None
        new = fired.get(f"Sub {party}")
        shown = None if new is None else (money_number(new.amount), money_number(new.limit), new.pct)
        if shown != old:
            changed[party] = _ANOMALY_CHANGED.get(party)
        if new is not None:
            assert new.base_currency == base and isinstance(new.amount, Money) and new.amount.currency == base
    assert changed == _ANOMALY_CHANGED
    assert set(fired) == {"Sub odd_cents", "Sub half_a_cent"}


async def test_a_charge_in_another_currency_is_weighed_in_the_base(db_session: AsyncSession) -> None:
    """THE OTHER CHANGE: a subscription billed in dollars on a euro installation was shown and
    weighed as its own number, labelled euros. Now each charge is converted once; a charge no
    quote converts says nothing rather than a number in the wrong currency."""
    today = today_local()
    db_session.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    acc = Account(id="acc_usd_sub", iban="NL00SUBS0000001851", name="Checking", balance=0.0, currency="EUR",
                  is_active=True, is_own_account=True)
    db_session.add(acc)
    await db_session.flush()
    for party, code in (("dollar", "USD"), ("nowhere", "XYZ")):
        for back, amount in enumerate((25.0, 20.0, 20.0, 20.0)):
            day = today - timedelta(days=1 + 30 * back)
            db_session.add(Transaction(
                id=f"subx_{party}_{back}", account_id=acc.id, booking_date=day, value_date=day,
                amount=-amount, currency=code, counterparty_name=f"Sub {party}", is_subscription=True,
            ))
    await db_session.commit()

    fired = {a.label: a for a in await alerts._subscription_anomaly_alerts(db_session, today)}

    assert set(fired) == {"Sub dollar"}
    assert (fired["Sub dollar"].amount, fired["Sub dollar"].limit) == (_m("20.00", "EUR"), _m("16.00", "EUR"))
    assert fired["Sub dollar"].pct == 25.0


# ── The suggested threshold, against the float rule it replaced ────────────────────────────────


async def test_a_suggested_threshold_is_the_float_one_in_the_base(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """A week of three months' outflow, at least 50 and to the nearest 10 of the base; a half goes
    to the even ten, as the float's round() did (780 a quarter is 65 a week: 60, and 1020 is 85: 80)."""
    base = str(base_currency)
    today = today_local()
    totals = ("600.00", "780.00", "900.00", "1020.00", "1234.56", "100.00", "12345.67")
    for index, total in enumerate(totals):
        acc = Account(id=f"acc_th_{index}", iban=f"NL00THRE{index:010d}", name=f"T{index}", balance=0.0,
                      currency=base, is_active=True, is_own_account=True)
        db_session.add(acc)
        await db_session.flush()
        db_session.add(Transaction(id=f"th_{index}", account_id=acc.id, booking_date=today - timedelta(days=5),
                                   value_date=today - timedelta(days=5), amount=-float(total), currency=base))
    await db_session.commit()

    found = await alerts.detect_low_balance_thresholds(db_session, today=today)

    for index, total in enumerate(totals):
        weekly = (float(total) / 3) / 4.0
        old = max(50.0, round(weekly / 10.0) * 10.0)
        assert found[f"acc_th_{index}"] == _m(str(old), base), total
    assert found["acc_th_1"] == _m("60", base) and found["acc_th_3"] == _m("80", base)


# ── What a mail and a push say ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(("code", "spent", "budget", "written"), [
    ("EUR", "460.00", "500.00", "Spent €460.00 of €500.00 (92%)."),
    ("USD", "460.00", "500.00", "Spent $460.00 of $500.00 (92%)."),
    ("JPY", "46000", "50000", "Spent JPY 46000 of JPY 50000 (92%)."),
])
def test_a_mail_writes_the_base_s_sign(code: str, spent: str, budget: str, written: str) -> None:
    alert = Alert(id="b", kind="budget_overrun", severity="warning", label="Food", base_currency=code,
                  amount=_m(spent, code), limit=_m(budget, code), pct=92.0)
    assert email_alerts._alert_detail(alert) == written
    low = Alert(id="l", kind="low_balance", severity="critical", label="Checking", base_currency=code,
                amount=_m("-" + spent, code), limit=_m(budget, code))
    assert "EUR" not in email_alerts._alert_detail(low) or code == "EUR" and "€" in email_alerts._alert_detail(low)
    assert email_alerts._alert_detail(low).startswith("Balance -")


def test_an_upcoming_bill_push_says_dollars_on_a_dollar_installation() -> None:
    bill = Alert(id="u", kind="upcoming_bill", severity="warning", label="Rent", base_currency="USD",
                 amount=_m("1200.00", "USD"), deadline=date(2026, 10, 3))
    assert push_notifications.upcoming_bill_body(bill) == "Rent: ~$1200.00 expected 2026-10-03"
    unknown = bill.model_copy(update={"amount": None})
    assert push_notifications.upcoming_bill_body(unknown) == "Rent: ~? expected 2026-10-03"


# ── The two demo households ────────────────────────────────────────────────────────────────────


@pytest.fixture
def _settings_go_with_the_test() -> Iterator[None]:
    yield
    apply_db_overrides({})


async def _household_alerts(household: str) -> tuple[str, list[Alert], str]:
    """(the base, the alerts, the mail's text) of a demo household seeded for 1 March 2026."""
    from app.services import fx

    invalidate_recurring_cache()
    engine = create_async_engine("sqlite+aiosqlite://", connect_args={"check_same_thread": False},
                                 poolclass=StaticPool)
    with time_machine.travel("2026-03-01 12:00:00", tick=False):
        try:
            async with engine.begin() as conn:
                await conn.run_sync(create_schema)
            maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
            async with maker() as session:
                await session.run_sync(demo_data.build_household, household)
                await session.commit()
                await load_settings_overrides(session)
            async with maker() as db:
                found = await alerts.detect_alerts(
                    db, low_balance_threshold=get_settings().LOW_BALANCE_THRESHOLD, reference=today_local()
                )
                base = await fx.get_base_currency(db)
        finally:
            await engine.dispose()
            invalidate_recurring_cache()
    critical = [a for a in found if a.severity == "critical"]
    warnings = [a for a in found if a.severity == "warning"]
    return base, found, email_alerts._build_text(critical, warnings)


@pytest.mark.parametrize(("household", "sign", "foreign"), [("nl", "€", "$"), ("us", "$", "€")])
async def test_a_demo_household_s_alerts_are_money_in_its_base(
    _settings_go_with_the_test: None, household: str, sign: str, foreign: str
) -> None:
    base, found, mail = await _household_alerts(household)
    money = [a for a in found if isinstance(a.amount, Money) or isinstance(a.limit, Money)]
    assert {a.kind for a in money} >= {"budget_overrun", "upcoming_bill"}
    for alert in money:
        assert alert.base_currency == base
        assert all(f.currency == base for f in (alert.amount, alert.limit) if isinstance(f, Money))
    assert f"Spent {sign}" in mail
    assert "EUR" not in mail and foreign not in mail
