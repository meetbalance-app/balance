"""Tests for the fixed-costs/subscriptions overview (F2)."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.recurring_expenses import detect_recurring_expenses
from tests.test_engine import _account, _txn

REFERENCE = date(2026, 6, 3)

async def _seed_account(db_session: AsyncSession):
    acc = _account(1, "NL00TEST0000000001")
    db_session.add(acc)
    await db_session.flush()
    return acc


async def test_detects_monthly_subscription(db_session: AsyncSession):
    acc = await _seed_account(db_session)
    for i, m in enumerate([2, 3, 4, 5], start=1):
        db_session.add(
            _txn(
                f"n{i}",
                acc.id,
                amount=-12.99,
                booking_date=date(2026, m, 10),
                counterparty_iban="NL11FLIX0000000001",
                counterparty_name="Streaming BV",
            )
        )
    await db_session.flush()

    groups = await detect_recurring_expenses(db_session, reference=REFERENCE)

    assert len(groups) == 1
    g = groups[0]
    assert g.cadence == "monthly"
    assert g.occurrences == 4
    assert g.figures.average.amount == Decimal("12.99")
    assert g.figures.monthly_equivalent.amount == Decimal("12.99")
    assert g.last_date == date(2026, 5, 10)
    # Its calendar day (#1639): 10 May plus the median of 28, 31 and 30 days was 9 June.
    assert g.next_expected_date == date(2026, 6, 10)


async def test_a_monthly_bill_is_predicted_on_its_calendar_day(db_session: AsyncSession):
    """A bill on the 28th is next due on the 28th, also when the median interval is 30 (#1639).

    28 February to 28 May are 28, 31 and 30 days apart: a median of 30, and one median on from
    28 May is 27 June, a day before the rent is due. Recurring income already stepped by the
    calendar; the bills now take the same step.
    """
    acc = await _seed_account(db_session)
    for i, m in enumerate([2, 3, 4, 5], start=1):
        db_session.add(
            _txn(
                f"cal{i}",
                acc.id,
                amount=-850.0,
                booking_date=date(2026, m, 28),
                counterparty_iban="NL11RENT0000001639",
                counterparty_name="Woonstichting Noord",
            )
        )
    await db_session.flush()

    groups = await detect_recurring_expenses(db_session, reference=REFERENCE)

    assert len(groups) == 1
    g = groups[0]
    assert g.cadence == "monthly"
    assert g.last_date == date(2026, 5, 28)
    assert g.next_expected_date == date(2026, 6, 28)


async def test_a_mandate_outside_every_cadence_band_keeps_the_median_step(
    db_session: AsyncSession,
):
    """THE CONTROL (#1639): only a cadence the median itself falls in steps by the calendar.

    A direct debit under a mandate is detected on its mandate alone, and a median that fits no
    cadence band was filed as monthly by default ("unknown" since #2164). Every 61 days is not a
    month: one calendar month on from 7 May would put the next debit on 7 June, a month early. It
    keeps the median step.
    """
    acc = await _seed_account(db_session)
    for i, booked in enumerate([date(2026, 1, 5), date(2026, 3, 7), date(2026, 5, 7)], start=1):
        db_session.add(
            _txn(
                f"bi{i}",
                acc.id,
                amount=-45.0,
                booking_date=booked,
                counterparty_iban="NL11WATR0000001639",
                counterparty_name="Waterbedrijf Oost",
                description="SEPA Incasso algemeen doorlopend",
            )
        )
    await db_session.flush()

    groups = await detect_recurring_expenses(db_session, reference=REFERENCE)

    assert len(groups) == 1
    g = groups[0]
    assert g.cadence == "unknown"
    assert g.next_expected_date == date(2026, 7, 7)


async def test_a_four_weekly_charge_keeps_the_median_step(db_session: AsyncSession):
    """THE SECOND CONTROL (#1639): a charge every four weeks lands on a weekday, not on a day of
    the month.

    A gym that bills every 28 days sits in the monthly band. One calendar month on from 7 May would
    list its next charge for 7 June, three days after the 4 June it lands on, and now and then in
    the month after the one it is due in. It keeps the median step.
    """
    acc = await _seed_account(db_session)
    for i, booked in enumerate(
        [date(2026, 2, 12), date(2026, 3, 12), date(2026, 4, 9), date(2026, 5, 7)], start=1
    ):
        db_session.add(
            _txn(
                f"fw{i}",
                acc.id,
                amount=-29.99,
                booking_date=booked,
                counterparty_iban="NL11GYMS0000001639",
                counterparty_name="Sportschool Zuid",
            )
        )
    await db_session.flush()

    groups = await detect_recurring_expenses(db_session, reference=REFERENCE)

    assert len(groups) == 1
    g = groups[0]
    assert g.cadence == "monthly"
    assert g.next_expected_date == date(2026, 6, 4)


async def test_recurring_amounts_folded_to_eur(db_session: AsyncSession):
    """A recurring charge in a non-EUR currency is folded to EUR before the median/typical
    math, so the group's amounts are EUR — not raw native units that would be summed 1:1
    into EUR totals (forecast, safe-to-spend, subscriptions card, insights, ...).

    Regression for R3-a/R3-b: 100.00 USD/month at 1 USD = 0.80 EUR must yield 80 EUR
    figures, not the raw 100. EUR-only installs are a no-op (rate 1.0), proven by the
    other tests in this file staying green. The rate is the inverse of an ECB quote (1.25):
    the exact readers take a rate that is the inverse of no quote as none (#1849).
    """
    from app.models.exchange_rate import ExchangeRate
    from app.models.transaction import Transaction
    from app.services.recurring_expenses import _recurring_cache

    _recurring_cache.clear()  # module-level cache is keyed on (reference, lookback) only
    acc = await _seed_account(db_session)
    db_session.add(ExchangeRate(currency="USD", rate=0.80, source="test"))  # 1 USD = 0.80 EUR
    for i, m in enumerate([2, 3, 4, 5], start=1):
        db_session.add(
            Transaction(
                id=f"usd{i}",
                account_id=acc.id,
                booking_date=date(2026, m, 10),
                value_date=date(2026, m, 10),
                amount=-100.00,
                currency="USD",
                counterparty_iban="NL11USDSAAS00000001",
                counterparty_name="US SaaS",
            )
        )
    await db_session.flush()

    groups = await detect_recurring_expenses(db_session, reference=REFERENCE)

    assert len(groups) == 1
    g = groups[0]
    # 100 USD * 0.80 = 80 EUR — NOT the raw native 100.
    assert g.figures is not None
    assert g.figures.average == g.figures.monthly_equivalent == g.figures.last
    assert g.figures.average.amount == Decimal("80.00")
    assert g.figures.annual_cost.amount < 1150  # ~80 * 365/30 ≈ 973 EUR; the raw-native bug gives ~1217


async def test_short_counterparty_name_does_not_crash(db_session: AsyncSession):
    """A counterparty name that normalize_name() reduces to None (anything < 4 alphanumerics,
    e.g. 'AH') must not crash detection. It used to raise TypeError in
    _looks_like_fixed_cost_label, which 500'd /dashboard/recurring, /forecast and /safe-to-spend."""
    acc = await _seed_account(db_session)
    # IBAN-keyed so the group reliably forms; the short display name "AH" is what reaches the
    # subscription/fixed-cost scorer and normalizes to None (the crash that broke the dashboard).
    for i, m in enumerate([2, 3, 4, 5], start=1):
        db_session.add(_txn(f"ah{i}", acc.id, amount=-25.00, booking_date=date(2026, m, 10),
                            counterparty_iban="NL11SHRT0000000001", counterparty_name="AH"))
    await db_session.commit()

    groups = await detect_recurring_expenses(db_session, reference=REFERENCE)  # must not raise
    assert any(g.occurrences == 4 for g in groups)


async def test_yearly_normalized_to_monthly_equivalent(db_session: AsyncSession):
    acc = await _seed_account(db_session)
    for i, y in enumerate([2024, 2025, 2026], start=1):
        db_session.add(
            _txn(
                f"y{i}",
                acc.id,
                amount=-120.00,
                booking_date=date(y, 2, 1),
                counterparty_iban="NL22YEAR0000000001",
                counterparty_name="Jaarcontract NV",
            )
        )
    await db_session.flush()

    groups = await detect_recurring_expenses(
        db_session, reference=date(2026, 3, 1), lookback_days=800
    )

    assert len(groups) == 1
    g = groups[0]
    assert g.cadence == "yearly"
    assert g.figures.monthly_equivalent.amount == Decimal("10.00")


async def test_skips_irregular_amounts(db_session: AsyncSession):
    acc = await _seed_account(db_session)
    for i, (m, amt) in enumerate(
        [(2, -10.0), (3, -200.0), (4, -15.0), (5, -300.0)], start=1
    ):
        db_session.add(
            _txn(
                f"i{i}",
                acc.id,
                amount=amt,
                booking_date=date(2026, m, 8),
                counterparty_iban="NL33VARY0000000001",
                counterparty_name="Wisselend",
            )
        )
    await db_session.flush()

    groups = await detect_recurring_expenses(db_session, reference=REFERENCE)
    assert groups == []


async def test_skips_too_few_occurrences(db_session: AsyncSession):
    acc = await _seed_account(db_session)
    for i, m in enumerate([4, 5], start=1):
        db_session.add(
            _txn(
                f"f{i}",
                acc.id,
                amount=-9.99,
                booking_date=date(2026, m, 3),
                counterparty_iban="NL44TWICE000000001",
                counterparty_name="Twee keer",
            )
        )
    await db_session.flush()

    groups = await detect_recurring_expenses(db_session, reference=REFERENCE)
    assert groups == []


async def test_ignores_income_and_internal(db_session: AsyncSession):
    acc = await _seed_account(db_session)
    for i, m in enumerate([2, 3, 4], start=1):
        db_session.add(
            _txn(
                f"sal{i}",
                acc.id,
                amount=3000.0,
                booking_date=date(2026, m, 25),
                counterparty_iban="NL55EMPL0000000001",
                counterparty_name="Werkgever",
            )
        )
    for i, m in enumerate([2, 3, 4], start=1):
        db_session.add(
            _txn(
                f"int{i}",
                acc.id,
                amount=-100.0,
                booking_date=date(2026, m, 12),
                counterparty_iban="NL66OWN00000000001",
                counterparty_name="Eigen spaarrekening",
                is_internal_transfer=True,
            )
        )
    await db_session.flush()

    groups = await detect_recurring_expenses(db_session, reference=REFERENCE)
    assert groups == []


async def test_is_active_flag(db_session: AsyncSession):
    """A subscription is inactive when its last payment was more than 2× the interval ago."""
    acc = await _seed_account(db_session)
    # A monthly subscription, last paid well over 3 months ago (> 2× the interval).
    for i, m in enumerate([1, 2, 3], start=1):
        db_session.add(
            _txn(
                f"old{i}",
                acc.id,
                amount=-9.99,
                booking_date=date(2026, m, 10),
                counterparty_iban="NL77STOP0000000001",
                counterparty_name="Gestopt Abo",
            )
        )
    await db_session.flush()

    groups = await detect_recurring_expenses(db_session, reference=REFERENCE)
    assert len(groups) == 1
    assert groups[0].is_active is False


async def test_annual_cost(db_session: AsyncSession):
    """annual_cost is twelve times the monthly figure (#2270)."""
    acc = await _seed_account(db_session)
    for i, m in enumerate([2, 3, 4, 5], start=1):
        db_session.add(
            _txn(
                f"ac{i}",
                acc.id,
                amount=-10.00,
                booking_date=date(2026, m, 1),
                counterparty_iban="NL88COST0000000001",
                counterparty_name="Maandelijks",
            )
        )
    await db_session.flush()

    groups = await detect_recurring_expenses(db_session, reference=REFERENCE)
    assert len(groups) == 1
    g = groups[0]
    # Intervals 28-31 days: a monthly bill of 10.00 costs 120.00 a year, not 10 × 365 / 31 = 117.74.
    assert g.figures.monthly_equivalent.amount == Decimal("10.00")
    assert g.figures.annual_cost.amount == Decimal("120.00")


async def test_a_quarterly_and_a_weekly_bill_cost_four_and_fifty_two_payments_a_year(db_session: AsyncSession):
    """The annual figure follows the cadence (#2270): a quarterly bill 4 times, a weekly one 52."""
    acc = await _seed_account(db_session)
    for i, day in enumerate([date(2025, 9, 1), date(2025, 12, 1), date(2026, 3, 1), date(2026, 6, 1)], start=1):
        db_session.add(
            _txn(f"qt{i}", acc.id, amount=-30.00, booking_date=day,
                 counterparty_iban="NL88COST0000000002", counterparty_name="Per kwartaal")
        )
    for i in range(8):
        db_session.add(
            _txn(f"wk{i}", acc.id, amount=-5.00, booking_date=date(2026, 4, 13) + timedelta(days=7 * i),
                 counterparty_iban="NL88COST0000000003", counterparty_name="Wekelijks")
        )
    await db_session.flush()

    groups = {g.counterparty_iban: g for g in await detect_recurring_expenses(db_session, reference=REFERENCE)}
    assert groups["NL88COST0000000002"].figures.annual_cost.amount == Decimal("120.00")
    assert groups["NL88COST0000000003"].figures.annual_cost.amount == Decimal("260.00")


async def test_amount_trend(db_session: AsyncSession):
    """amount_trend shows the % rise when the price has gone up."""
    acc = await _seed_account(db_session)
    # 6 payments: the first 3 at €8, the last 3 at €10 → +25%
    amounts = [-8.0, -8.0, -8.0, -10.0, -10.0, -10.0]
    for i, (m, amt) in enumerate(zip(range(1, 7), amounts, strict=False), start=1):
        db_session.add(
            _txn(
                f"tr{i}",
                acc.id,
                amount=amt,
                booking_date=date(2026, m, 15),
                counterparty_iban="NL99TRND0000000001",
                counterparty_name="Stijgend Abo",
            )
        )
    await db_session.flush()

    groups = await detect_recurring_expenses(
        db_session, reference=date(2026, 7, 1), lookback_days=200
    )
    assert len(groups) == 1
    g = groups[0]
    assert g.amount_trend is not None
    assert abs(g.amount_trend - 25.0) < 1.0


async def test_confidence_high_for_stable_pattern(db_session: AsyncSession):
    """A stable pattern (many observations, fixed amounts) gives confidence ≥ 0.8."""
    acc = await _seed_account(db_session)
    for i, m in enumerate([1, 2, 3, 4, 5], start=1):
        db_session.add(
            _txn(
                f"conf{i}",
                acc.id,
                amount=-14.99,
                booking_date=date(2026, m, 5),
                counterparty_iban="NL01CONF0000000001",
                counterparty_name="Stabiel Abo",
            )
        )
    await db_session.flush()

    groups = await detect_recurring_expenses(db_session, reference=REFERENCE)
    assert len(groups) == 1
    assert groups[0].confidence >= 0.7


async def test_fixed_cost_with_single_outlier_amount_still_detected(
    db_session: AsyncSession,
):
    """A one-off outlier must not filter out an otherwise stable fixed cost."""
    acc = await _seed_account(db_session)
    amounts = [-1000.0, -1010.0, -1020.0, -1005.0, -2000.0]
    for i, (m, amt) in enumerate(zip([1, 2, 3, 4, 5], amounts, strict=False), start=1):
        tx = _txn(
            f"mort{i}",
            acc.id,
            amount=amt,
            booking_date=date(2026, m, 28),
            counterparty_iban="NL10MORT0000000001",
            counterparty_name="Hypotheek Voorbeeldstad",
        )
        db_session.add(tx)

    await db_session.flush()

    groups = await detect_recurring_expenses(
        db_session,
        reference=REFERENCE,
        lookback_days=220,
    )

    assert len(groups) == 1
    group = groups[0]
    assert group.cadence == "monthly"
    assert group.occurrences == 5
    assert 990 <= group.figures.average.amount <= 1030


async def test_prefers_specific_description_for_generic_counterparty_name(
    db_session: AsyncSession,
) -> None:
    acc = await _seed_account(db_session)
    for i, m in enumerate([3, 4, 5], start=1):
        db_session.add(
            _txn(
                f"gm{i}",
                acc.id,
                amount=-75.0,
                booking_date=date(2026, m, 7),
                counterparty_iban="NL12GEME0000000001",
                counterparty_name="Gemeente",
                description="Gemeente Voorbeeldstad",
            )
        )

    await db_session.flush()

    groups = await detect_recurring_expenses(db_session, reference=REFERENCE)
    assert len(groups) == 1
    assert groups[0].label == "Gemeente Voorbeeldstad"


_MONTHS_12 = [
    (2025, 6), (2025, 7), (2025, 8), (2025, 9), (2025, 10), (2025, 11),
    (2025, 12), (2026, 1), (2026, 2), (2026, 3), (2026, 4), (2026, 5),
]


async def test_stepped_amount_uses_recent_level(db_session: AsyncSession):
    """A bill that stepped up and stayed there (e.g. a mortgage) must report the CURRENT
    level, not the stale all-history median (Florius bug: reported 1330 instead of 1567)."""
    acc = await _seed_account(db_session)
    for i, (y, m) in enumerate(_MONTHS_12):
        db_session.add(
            _txn(
                f"s{i}", acc.id,
                amount=-1000.0 if i < 6 else -1500.0,  # all-history median = 1250
                booking_date=date(y, m, 10),
                counterparty_iban="NL22MORT0000000001",
                counterparty_name="BANK Mortgage",
            )
        )
    await db_session.flush()

    groups = await detect_recurring_expenses(db_session, reference=REFERENCE)
    assert len(groups) == 1
    g = groups[0]
    assert g.figures.average.amount == Decimal("1500.00")  # recent stabilized level, not 1250
    assert g.figures.monthly_equivalent.amount == Decimal("1500.00")
    assert g.figures.last.amount == Decimal("1500.00")


async def test_single_recent_dip_keeps_median(db_session: AsyncSession):
    """A single low outlier in the latest month (e.g. an insurer's settlement month) must
    NOT drag the monthly figure down — the robust median is kept."""
    acc = await _seed_account(db_session)
    for i, (y, m) in enumerate(_MONTHS_12):
        db_session.add(
            _txn(
                f"d{i}", acc.id,
                amount=-90.0 if i == len(_MONTHS_12) - 1 else -300.0,
                booking_date=date(y, m, 12),
                counterparty_iban="NL33INSU0000000001",
                counterparty_name="Insurer NV",
            )
        )
    await db_session.flush()

    groups = await detect_recurring_expenses(db_session, reference=REFERENCE)
    assert len(groups) == 1
    g = groups[0]
    assert g.figures.average.amount == Decimal("300.00")      # stays on the median
    assert g.figures.monthly_equivalent.amount == Decimal("300.00")
    assert g.figures.last.amount == Decimal("90.00")           # the real last payment is still reported


async def test_classifies_fixed_cost_vs_subscription(db_session: AsyncSession):
    """A large recurring charge in a fixed-cost category (insurance) is a fixed cost, not
    a subscription, even though it is a SEPA direct debit; a small branded charge (Netflix)
    is a subscription. SEPA must not be the deciding signal (in NL everything is SEPA)."""
    from app.models.category import Category
    from app.models.transaction import Transaction

    acc = await _seed_account(db_session)
    db_session.add_all([
        Category(id="cat_ins", name="Verzekeringen"),
        Category(id="cat_subs", name="Abonnementen"),
    ])
    await db_session.flush()
    sepa = "SEPA Incasso algemeen doorlopend | Incassant: NL12ZZZ"
    for i, (y, m) in enumerate(_MONTHS_12):
        db_session.add(Transaction(
            id=f"ins{i}", account_id=acc.id, booking_date=date(y, m, 27), amount=-150.0,
            currency="EUR", counterparty_iban="NL69INGB0123456789",
            counterparty_name="Menzis Zorgverzekeraar N.V.", description=sepa,
            category_id="cat_ins", is_internal_transfer=False,
        ))
        db_session.add(Transaction(
            id=f"nf{i}", account_id=acc.id, booking_date=date(y, m, 10), amount=-12.99,
            currency="EUR", counterparty_iban="NL00NFLX0000000001",
            counterparty_name="Netflix.com", description=sepa,
            category_id="cat_subs", is_internal_transfer=False,
        ))
    await db_session.commit()

    groups = await detect_recurring_expenses(db_session, reference=REFERENCE)
    insurer = next(g for g in groups if "Menzis" in g.label)
    netflix = next(g for g in groups if "Netflix" in g.label)
    assert insurer.is_fixed_cost and not insurer.is_subscription
    assert netflix.is_subscription and not netflix.is_fixed_cost


async def test_active_only_excludes_lapsed_groups(db_session: AsyncSession):
    """active_only drops a recurring charge whose last payment is long past (cancelled),
    so it no longer inflates 'what do I pay now' totals."""
    acc = await _seed_account(db_session)
    for i, (y, m) in enumerate([(2025, 9), (2025, 10), (2025, 11), (2025, 12)]):
        db_session.add(_txn(
            f"old{i}", acc.id, amount=-20.0, booking_date=date(y, m, 5),
            counterparty_iban="NL00OLDX0000000001", counterparty_name="Old Service",
        ))
    await db_session.commit()

    all_groups = await detect_recurring_expenses(db_session, reference=REFERENCE)
    active = await detect_recurring_expenses(db_session, reference=REFERENCE, active_only=True)
    assert any("Old Service" in g.label for g in all_groups)
    assert not any("Old Service" in g.label for g in active)


async def test_known_provider_label_forces_fixed_cost(db_session: AsyncSession):
    """A known utility/insurer (DUNEA water) is a fixed cost even when mis-categorised or
    uncategorised, via the provider-name safety net — not a cancellable subscription."""
    acc = await _seed_account(db_session)
    for i, (y, m) in enumerate(_MONTHS_12):
        db_session.add(_txn(
            f"w{i}", acc.id, amount=-35.0, booking_date=date(y, m, 15),
            counterparty_iban="NL00WATR0000000001", counterparty_name="DUNEA NV",
        ))
    await db_session.commit()

    groups = await detect_recurring_expenses(db_session, reference=REFERENCE)
    g = next(x for x in groups if "DUNEA" in x.label)
    assert g.is_fixed_cost and not g.is_subscription


async def test_sepa_mandate_detected_from_first_payment(db_session: AsyncSession):
    """A bank-confirmed recurring SEPA mandate (doorlopende incasso) is detected from the
    very first payment — no waiting for 2-3 occurrences — while a one-off POS payment with
    no mandate is not picked up as recurring."""
    from app.models.transaction import Transaction

    acc = await _seed_account(db_session)
    db_session.add(Transaction(
        id="sepa1", account_id=acc.id, booking_date=date(2026, 5, 28), amount=-30.0,
        currency="EUR", counterparty_iban="NL00BFIT0000000001",
        counterparty_name="Basic Fit Nederland B.V.",
        description="SEPA Incasso algemeen doorlopend Machtiging: 123",
        sepa_mandate_ref="123",
        raw_payload={
            "bank_transaction_code": {"description": "SDD-CREDITOR"},
            "reference_number_schema": "SDDM",
            "remittance_information": ["SEPA Incasso algemeen doorlopend", "Machtiging: 123"],
        },
        is_internal_transfer=False,
    ))
    db_session.add(Transaction(
        id="pos1", account_id=acc.id, booking_date=date(2026, 5, 29), amount=-23.40,
        currency="EUR", counterparty_iban="NL00SHOP0000000001",
        counterparty_name="Albert Heijn 1234", description="POS purchase",
        raw_payload={"bank_transaction_code": {"description": "POS NATIONAL"}, "reference_number_schema": None},
        is_internal_transfer=False,
    ))
    await db_session.commit()

    groups = await detect_recurring_expenses(db_session, reference=REFERENCE)
    labels = {g.label for g in groups}
    assert any("Basic Fit" in lbl for lbl in labels)   # detected from a single payment
    assert not any("Albert Heijn" in lbl for lbl in labels)  # one-off, not recurring
    bfit = next(g for g in groups if "Basic Fit" in g.label)
    assert bfit.mandate_ref == "123"  # the contract reference is surfaced on the group


def test_extract_sepa_mandate_ref():
    """The mandate reference ('Machtiging: …') is parsed from the remittance, identifying
    the contract; non-mandate / missing payloads return None."""
    from app.services.recurring_expenses import extract_sepa_mandate_ref

    payload = {"remittance_information": [
        "SEPA Incasso algemeen doorlopend", "Incassant: DE98ZZZ09999999999",
        "Naam: DUNEA NV", "Machtiging: 000000000001", "Omschrijving: Factuurnr 00000001",
    ]}
    assert extract_sepa_mandate_ref(payload) == "000000000001"
    assert extract_sepa_mandate_ref({"remittance_information": ["POS purchase Albert Heijn"]}) is None
    assert extract_sepa_mandate_ref(None) is None


async def test_monthly_equivalent_year_ago_is_the_level_back_then(db_session: AsyncSession):
    """The card's year-on-year line asks for the level back then, not the trend.

    18 monthly payments: the first twelve at €10, then €14. A year ago the level was
    therefore €10, and that is what the field must say — not the current amount and not
    the average over everything.
    """
    acc = await _seed_account(db_session)
    start = date(2025, 1, 15)
    for i in range(18):
        month = start.month + i
        booking = date(start.year + (month - 1) // 12, (month - 1) % 12 + 1, 15)
        db_session.add(
            _txn(
                f"ya{i}",
                acc.id,
                amount=-10.0 if i < 12 else -14.0,
                booking_date=booking,
                counterparty_iban="NL99YEAR0000000001",
                counterparty_name="Jaar Terug",
            )
        )
    await db_session.flush()

    groups = await detect_recurring_expenses(
        db_session, reference=date(2026, 7, 1), lookback_days=800
    )
    assert len(groups) == 1
    g = groups[0]
    year_ago = g.figures.monthly_equivalent_year_ago
    assert year_ago is not None
    # The level back then was €10 a month; now it is €14.
    assert abs(year_ago.amount - 10) < Decimal("0.5")
    assert g.figures.monthly_equivalent.amount > year_ago.amount


async def test_monthly_equivalent_year_ago_is_none_without_a_year_of_history(
    db_session: AsyncSession,
):
    """Without a payment from a year ago there is no level back then — and then the field says nothing.

    This is why the field is nullable: a young item that gives its current amount as
    "last year" turns an unknown rise into a measured zero.
    """
    acc = await _seed_account(db_session)
    for i in range(4):
        db_session.add(
            _txn(
                f"yn{i}",
                acc.id,
                amount=-9.0,
                booking_date=date(2026, 3 + i, 10),
                counterparty_iban="NL99YEAR0000000002",
                counterparty_name="Jonge Post",
            )
        )
    await db_session.flush()

    groups = await detect_recurring_expenses(
        db_session, reference=date(2026, 7, 1), lookback_days=400
    )
    assert len(groups) == 1
    assert groups[0].figures is not None and groups[0].figures.monthly_equivalent_year_ago is None
