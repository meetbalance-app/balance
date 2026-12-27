"""
Phase 3 tests — the Kruispost (transfer) algorithm + the categorisation engine.

Uses the same in-memory test database as the other tests.
No real API calls.
"""
from __future__ import annotations

from datetime import date, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.rule import Rule
from app.models.transaction import Transaction
from app.services.categorization import _propagate_employer_salary, apply_categorization
from app.services.category_memory import question_key
from app.services.merchant_lookup import learn_merchant_alias
from app.services.transfer_matcher import match_internal_transfers

# ── Helpers ───────────────────────────────────────────────────────────────────


# A creation stamp comfortably before the May-2026 fixtures below. Naive UTC, like every
# timestamp column in the app.
_BEFORE_THE_TRANSFERS = datetime(2026, 1, 1, 12, 0)


def _account(id_: str, iban: str) -> Account:
    return Account(
        id=id_,
        iban=iban,
        name=f"Rekening {id_}",
        balance=1000.0,
        currency="EUR",
        is_active=True,
    )


def _txn(
    id_: str,
    account_id: str,
    amount: float,
    booking_date: date,
    counterparty_iban: str | None = None,
    counterparty_name: str | None = None,
    description: str | None = None,
    is_manual_override: bool = False,
    is_internal_transfer: bool = False,
) -> Transaction:
    return Transaction(
        id=id_,
        account_id=account_id,
        booking_date=booking_date,
        amount=amount,
        currency="EUR",
        counterparty_iban=counterparty_iban,
        counterparty_name=counterparty_name,
        description=description,
        is_manual_override=is_manual_override,
        is_internal_transfer=is_internal_transfer,
    )


# ── Kruispost (transfer) tests ────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_kruispost_eenvoudig_paar(db_session: AsyncSession) -> None:
    """
    A simple transfer pair: a debit on A (T+0), a credit on B (T+1).
    Expected: both transactions is_internal_transfer=True, matcher_id filled in.
    """
    acc_a = _account("acc_a", "NL01TEST0000000001")
    acc_b = _account("acc_b", "NL02TEST0000000002")
    db_session.add_all([acc_a, acc_b])

    debet = _txn(
        "txn_debet",
        account_id="acc_a",
        amount=-500.0,
        booking_date=date(2026, 5, 10),
        counterparty_iban="NL02TEST0000000002",
    )
    credit = _txn(
        "txn_credit",
        account_id="acc_b",
        amount=500.0,
        booking_date=date(2026, 5, 11),
        counterparty_iban="NL01TEST0000000001",
    )
    db_session.add_all([debet, credit])
    await db_session.flush()

    matched = await match_internal_transfers(db_session)

    assert matched == 1
    await db_session.refresh(debet)
    await db_session.refresh(credit)

    assert debet.is_internal_transfer is True
    assert credit.is_internal_transfer is True
    assert debet.matched_transfer_id == credit.id
    assert credit.matched_transfer_id == debet.id


@pytest.mark.asyncio
async def test_kruispost_matcht_bij_identieke_floatrepresentatie(db_session: AsyncSession) -> None:
    """The amount match is exact; an identical float representation must match."""
    acc_a = _account("acc_float_exact_a", "NL51TEST0000000051")
    acc_b = _account("acc_float_exact_b", "NL52TEST0000000052")
    db_session.add_all([acc_a, acc_b])

    shared_amount = 0.1 + 0.2  # 0.30000000000000004
    debet = _txn(
        "txn_float_exact_debet",
        account_id="acc_float_exact_a",
        amount=-shared_amount,
        booking_date=date(2026, 6, 2),
        counterparty_iban="NL52TEST0000000052",
    )
    credit = _txn(
        "txn_float_exact_credit",
        account_id="acc_float_exact_b",
        amount=shared_amount,
        booking_date=date(2026, 6, 2),
        counterparty_iban="NL51TEST0000000051",
    )
    db_session.add_all([debet, credit])
    await db_session.flush()

    matched = await match_internal_transfers(db_session, timeframe_days=2)

    assert matched == 1
    await db_session.refresh(debet)
    await db_session.refresh(credit)
    assert debet.matched_transfer_id == credit.id
    assert credit.matched_transfer_id == debet.id


@pytest.mark.asyncio
async def test_kruispost_koppelt_bij_subcent_drift(db_session: AsyncSession) -> None:
    """A sub-cent difference (< MONEY_EPSILON, e.g. FX/rounding noise) must not block the pair
    link — this pairs now. A difference of ≥ 1 cent does not pair; that is proven in
    tests/test_transfer_matcher_tolerance.py."""
    acc_a = _account("acc_float_near_a", "NL53TEST0000000053")
    acc_b = _account("acc_float_near_b", "NL54TEST0000000054")
    db_session.add_all([acc_a, acc_b])

    debet = _txn(
        "txn_float_near_debet",
        account_id="acc_float_near_a",
        amount=-0.3001,
        booking_date=date(2026, 6, 3),
        counterparty_iban="NL54TEST0000000054",
    )
    credit = _txn(
        "txn_float_near_credit",
        account_id="acc_float_near_b",
        amount=0.3,
        booking_date=date(2026, 6, 3),
        counterparty_iban="NL53TEST0000000053",
    )
    db_session.add_all([debet, credit])
    await db_session.flush()

    matched = await match_internal_transfers(db_session, timeframe_days=2)

    # One pair match: the amount falls inside the shared MONEY_EPSILON band.
    assert matched == 1
    await db_session.refresh(debet)
    await db_session.refresh(credit)
    assert debet.is_internal_transfer is True
    assert credit.is_internal_transfer is True
    assert debet.matched_transfer_id == credit.id
    assert credit.matched_transfer_id == debet.id


@pytest.mark.asyncio
async def test_kruispost_schrikkeljaar_window(db_session: AsyncSession) -> None:
    """Item 4.3 — a window across the 28/29 Feb boundary in a leap year (2024).

    A debit on 28 Feb 2024, a credit on 1 Mar 2024: that is +2 calendar days
    (28 -> 29 -> 1 Mar), so inside the standard window of 2 days.
    """
    acc_a = _account("acc_leap_a", "NL91LEAP0000000001")
    acc_b = _account("acc_leap_b", "NL91LEAP0000000002")
    db_session.add_all([acc_a, acc_b])

    debet = _txn(
        "txn_leap_debet",
        account_id="acc_leap_a",
        amount=-321.0,
        booking_date=date(2024, 2, 28),
        counterparty_iban="NL91LEAP0000000002",
    )
    credit = _txn(
        "txn_leap_credit",
        account_id="acc_leap_b",
        amount=321.0,
        booking_date=date(2024, 3, 1),
        counterparty_iban="NL91LEAP0000000001",
    )
    db_session.add_all([debet, credit])
    await db_session.flush()

    matched = await match_internal_transfers(db_session)

    assert matched == 1
    await db_session.refresh(debet)
    await db_session.refresh(credit)
    assert debet.matched_transfer_id == credit.id
    assert credit.matched_transfer_id == debet.id


@pytest.mark.asyncio
async def test_kruispost_buiten_tijdvenster_geen_match(db_session: AsyncSession) -> None:
    """
    A debit on T+0, a credit on T+3: outside the standard window of 2 days.
    Expected: no direct pair, but two one-sided internal matches, because
    both counter-accounts are marked as own accounts.
    """
    acc_a = _account("acc_c", "NL03TEST0000000003")
    acc_b = _account("acc_d", "NL04TEST0000000004")
    db_session.add_all([acc_a, acc_b])

    debet = _txn(
        "txn_debet_laat",
        account_id="acc_c",
        amount=-200.0,
        booking_date=date(2026, 5, 1),
        counterparty_iban="NL04TEST0000000004",
    )
    credit = _txn(
        "txn_credit_laat",
        account_id="acc_d",
        amount=200.0,
        booking_date=date(2026, 5, 4),  # T+3
        counterparty_iban="NL03TEST0000000003",
    )
    db_session.add_all([debet, credit])
    await db_session.flush()

    matched = await match_internal_transfers(db_session, timeframe_days=2)
    assert matched == 2
    await db_session.refresh(debet)
    await db_session.refresh(credit)
    assert debet.is_internal_transfer is True
    assert credit.is_internal_transfer is True
    assert debet.matched_transfer_id is None
    assert credit.matched_transfer_id is None


@pytest.mark.asyncio
async def test_kruispost_slaat_niet_own_accounts_over(db_session: AsyncSession) -> None:
    """
    Only accounts with is_own_account=True count as internal transfers.
    """
    acc_a = _account("acc_own", "NL03TEST0000000103")
    acc_b = _account("acc_external", "NL44RABO0123456789")
    acc_b.is_own_account = False
    db_session.add_all([acc_a, acc_b])

    debet = _txn(
        "txn_own_to_external_debet",
        account_id="acc_own",
        amount=-75.0,
        booking_date=date(2026, 5, 2),
        counterparty_iban="NL44RABO0123456789",
    )
    credit = _txn(
        "txn_own_to_external_credit",
        account_id="acc_external",
        amount=75.0,
        booking_date=date(2026, 5, 2),
        counterparty_iban="NL03TEST0000000103",
    )
    db_session.add_all([debet, credit])
    await db_session.flush()

    matched = await match_internal_transfers(db_session)
    assert matched == 0

    await db_session.refresh(debet)
    await db_session.refresh(credit)
    assert debet.is_internal_transfer is False
    assert credit.is_internal_transfer is False


@pytest.mark.asyncio
async def test_kruispost_manual_override_niet_aangeraakt(db_session: AsyncSession) -> None:
    """
    The debit has is_manual_override=True → the algorithm skips it.
    """
    acc_a = _account("acc_e", "NL05TEST0000000005")
    acc_b = _account("acc_f", "NL06TEST0000000006")
    db_session.add_all([acc_a, acc_b])

    debet = _txn(
        "txn_debet_override",
        account_id="acc_e",
        amount=-300.0,
        booking_date=date(2026, 5, 15),
        counterparty_iban="NL06TEST0000000006",
        is_manual_override=True,
    )
    credit = _txn(
        "txn_credit_override",
        account_id="acc_f",
        amount=300.0,
        booking_date=date(2026, 5, 15),
        counterparty_iban="NL05TEST0000000005",
    )
    db_session.add_all([debet, credit])
    await db_session.flush()

    matched = await match_internal_transfers(db_session)
    assert matched == 0
    await db_session.refresh(debet)
    assert debet.is_internal_transfer is False


@pytest.mark.asyncio
async def test_kruispost_credit_override_bevestigt_intern_koppelt_debet(
    db_session: AsyncSession,
) -> None:
    """Regression: when the user has set the credit side to internal by hand
    (is_manual_override=True + is_internal_transfer=True), the matcher must still
    link the unmarked debit side. The user's override on the credit stays
    untouched; only the debit is filled in.
    """
    acc_from = _account("acc_kinderen", "NL02ABNA0123456789")
    acc_to = _account("acc_boodschappen", "NL91ABNA0417164300")
    db_session.add_all([acc_from, acc_to])

    debet = _txn(
        "txn_debet_kinderen",
        account_id="acc_kinderen",
        amount=-90.0,
        booking_date=date(2026, 6, 1),
        counterparty_iban="NL91ABNA0417164300",
        counterparty_name="Boodschappen",
    )
    credit = _txn(
        "txn_credit_boodschappen",
        account_id="acc_boodschappen",
        amount=90.0,
        booking_date=date(2026, 6, 1),
        counterparty_iban=None,
        counterparty_name="T T TESTER",
        is_manual_override=True,
        is_internal_transfer=True,
    )
    db_session.add_all([debet, credit])
    await db_session.flush()

    matched = await match_internal_transfers(db_session)
    assert matched >= 1
    await db_session.refresh(debet)
    await db_session.refresh(credit)
    assert debet.is_internal_transfer is True
    assert debet.matched_transfer_id == credit.id
    # The credit override stays untouched (manual_override stays True, the flag stays True);
    # only matched_transfer_id may be filled in symmetrically.
    assert credit.is_manual_override is True
    assert credit.is_internal_transfer is True
    assert credit.matched_transfer_id == debet.id


@pytest.mark.asyncio
async def test_kruispost_credit_override_expliciet_niet_intern_blokkeert(
    db_session: AsyncSession,
) -> None:
    """When the user has explicitly set the other side to NOT internal
    (is_manual_override=True + is_internal_transfer=False), the matcher must
    leave the other side alone, in the one-sided fallback too.
    """
    acc_from = _account("acc_x", "NL09TEST0000000009")
    acc_to = _account("acc_y", "NL10TEST0000000010")
    db_session.add_all([acc_from, acc_to])

    debet = _txn(
        "txn_debet_blocked",
        account_id="acc_x",
        amount=-50.0,
        booking_date=date(2026, 5, 20),
        counterparty_iban="NL10TEST0000000010",
    )
    credit = _txn(
        "txn_credit_blocked",
        account_id="acc_y",
        amount=50.0,
        booking_date=date(2026, 5, 20),
        counterparty_iban="NL09TEST0000000009",
        is_manual_override=True,
        is_internal_transfer=False,
    )
    db_session.add_all([debet, credit])
    await db_session.flush()

    matched = await match_internal_transfers(db_session)
    await db_session.refresh(debet)
    await db_session.refresh(credit)
    assert matched == 0
    assert debet.is_internal_transfer is False
    assert credit.is_internal_transfer is False


@pytest.mark.asyncio
async def test_kruispost_idempotent(db_session: AsyncSession) -> None:
    """
    Running the algorithm twice must not change the result.
    """
    acc_a = _account("acc_g", "NL07TEST0000000007")
    acc_b = _account("acc_h", "NL08TEST0000000008")
    db_session.add_all([acc_a, acc_b])

    debet = _txn(
        "txn_idem_debet",
        account_id="acc_g",
        amount=-100.0,
        booking_date=date(2026, 5, 20),
        counterparty_iban="NL08TEST0000000008",
    )
    credit = _txn(
        "txn_idem_credit",
        account_id="acc_h",
        amount=100.0,
        booking_date=date(2026, 5, 20),
        counterparty_iban="NL07TEST0000000007",
    )
    db_session.add_all([debet, credit])
    await db_session.flush()

    first = await match_internal_transfers(db_session)
    second = await match_internal_transfers(db_session)

    assert first == 1
    assert second == 0  # al gematcht, niets nieuws


@pytest.mark.asyncio
async def test_kruispost_matcht_ook_bij_omgekeerde_boekingsvolgorde(
    db_session: AsyncSession,
) -> None:
    """
    In practice a credit can book earlier than its debit.
    Within the same T+N window this must still be matched.
    """
    acc_a = _account("acc_rev_a", "NL17TEST0000000017")
    acc_b = _account("acc_rev_b", "NL18TEST0000000018")
    db_session.add_all([acc_a, acc_b])

    debet = _txn(
        "txn_rev_debet",
        account_id="acc_rev_a",
        amount=-500.0,
        booking_date=date(2026, 5, 11),
        counterparty_iban="NL18TEST0000000018",
    )
    credit = _txn(
        "txn_rev_credit",
        account_id="acc_rev_b",
        amount=500.0,
        booking_date=date(2026, 5, 10),
        counterparty_iban="NL17TEST0000000017",
    )
    db_session.add_all([debet, credit])
    await db_session.flush()

    matched = await match_internal_transfers(db_session, timeframe_days=2)
    await db_session.flush()
    await db_session.refresh(debet)
    await db_session.refresh(credit)

    assert matched == 1
    assert debet.is_internal_transfer is True
    assert credit.is_internal_transfer is True
    assert debet.matched_transfer_id == credit.id
    assert credit.matched_transfer_id == debet.id


@pytest.mark.asyncio
async def test_kruispost_matcht_zonder_debet_tegenpartij_iban_op_basis_van_omgekeerde_link(
    db_session: AsyncSession,
) -> None:
    """
    Some providers deliver no counterparty IBAN on the debit line.
    When the credit line does point at the debit account, matching must still work.
    """
    acc_a = _account("acc_missing_iban_a", "NL19TEST0000000019")
    acc_b = _account("acc_missing_iban_b", "NL20TEST0000000020")
    db_session.add_all([acc_a, acc_b])

    debet = _txn(
        "txn_missing_iban_debet",
        account_id="acc_missing_iban_a",
        amount=-321.0,
        booking_date=date(2026, 5, 12),
        counterparty_iban=None,
        counterparty_name="Eigen Spaarrekening",
    )
    credit = _txn(
        "txn_missing_iban_credit",
        account_id="acc_missing_iban_b",
        amount=321.0,
        booking_date=date(2026, 5, 12),
        counterparty_iban="NL19TEST0000000019",
        counterparty_name="Rekening acc_missing_iban_a",
    )
    db_session.add_all([debet, credit])
    await db_session.flush()

    matched = await match_internal_transfers(db_session, timeframe_days=2)
    await db_session.flush()
    await db_session.refresh(debet)
    await db_session.refresh(credit)

    assert matched == 1
    assert debet.is_internal_transfer is True
    assert credit.is_internal_transfer is True
    assert debet.matched_transfer_id == credit.id
    assert credit.matched_transfer_id == debet.id


@pytest.mark.asyncio
async def test_manual_savings_balance_derived_from_checking_transfers(db_session: AsyncSession) -> None:
    """
    Manual balances are updated automatically when the matcher detects a
    one-sided internal transfer to/from a manual account.
    """
    betaal = _account("acc_betaal_manual_flow", "NL11TEST0000000011")
    spaar = Account(
        id="acc_spaar_manual_flow",
        iban="NL22TEST0000000022",
        name="Spaarrekening handmatig",
        balance=1000.0,
        currency="EUR",
        is_active=True,
        is_manual=True,
        # Stated, not inherited from the clock: the transfers below are booked in May 2026,
        # and the manual-balance adjustment only acts on transfers from the day the account
        # existed onward. Leaving `created_at` to the server default would put creation
        # AFTER every transaction here and make the test assert the opposite of its name.
        created_at=_BEFORE_THE_TRANSFERS,
    )
    db_session.add_all([betaal, spaar])

    naar_spaar = _txn(
        "txn_naar_spaar",
        account_id="acc_betaal_manual_flow",
        amount=-200.0,
        booking_date=date(2026, 5, 10),
        counterparty_iban="NL22TEST0000000022",
    )
    van_spaar = _txn(
        "txn_van_spaar",
        account_id="acc_betaal_manual_flow",
        amount=50.0,
        booking_date=date(2026, 5, 11),
        counterparty_iban="NL22TEST0000000022",
    )
    db_session.add_all([naar_spaar, van_spaar])
    await db_session.flush()

    first = await match_internal_transfers(db_session)
    await db_session.flush()
    await db_session.refresh(spaar)
    await db_session.refresh(naar_spaar)
    await db_session.refresh(van_spaar)

    assert first == 2
    # -200 debit on the current account → +200 on savings; +50 credit on the current account → -50 on savings
    assert spaar.balance == pytest.approx(1000.0 + 200.0 - 50.0)  # 1150.0
    assert naar_spaar.is_internal_transfer is True
    assert van_spaar.is_internal_transfer is True

    second = await match_internal_transfers(db_session)
    await db_session.flush()
    await db_session.refresh(spaar)

    assert second == 0
    assert spaar.balance == pytest.approx(1150.0)  # no extra adjustment


@pytest.mark.asyncio
async def test_manual_savings_matching_works_with_spaced_iban(db_session: AsyncSession) -> None:
    betaal = _account("acc_betaal_spaced", "NL31TEST0000000031")
    spaar = Account(
        id="acc_spaar_spaced",
        iban="NL02 ABNA 0123 4567 89",
        name="Spaarrekening met spaties",
        balance=1000.0,
        currency="EUR",
        is_active=True,
        is_manual=True,
        # Stated, not inherited from the clock: the transfers below are booked in May 2026,
        # and the manual-balance adjustment only acts on transfers from the day the account
        # existed onward. Leaving `created_at` to the server default would put creation
        # AFTER every transaction here and make the test assert the opposite of its name.
        created_at=_BEFORE_THE_TRANSFERS,
    )
    db_session.add_all([betaal, spaar])

    transfer = _txn(
        "txn_spaced_iban_transfer",
        account_id="acc_betaal_spaced",
        amount=-125.0,
        booking_date=date(2026, 5, 12),
        counterparty_iban="NL02ABNA0123456789",
    )
    db_session.add(transfer)
    await db_session.flush()

    matched = await match_internal_transfers(db_session)
    await db_session.flush()
    await db_session.refresh(spaar)
    await db_session.refresh(transfer)

    assert matched == 1
    assert transfer.is_internal_transfer is True
    # -125 debit on the current account → +125 on savings
    assert spaar.balance == pytest.approx(1000.0 + 125.0)


@pytest.mark.asyncio
async def test_manual_savings_matching_works_with_name_only_counterparty(
    db_session: AsyncSession,
) -> None:
    betaal = _account("acc_betaal_name_only", "NL71TEST0000000071")
    spaar = Account(
        id="acc_spaar_name_only",
        iban="NL72TEST0000000072",
        name="Mijn Spaarrekening",
        balance=1000.0,
        currency="EUR",
        is_active=True,
        is_manual=True,
        # Stated, not inherited from the clock: the transfers below are booked in May 2026,
        # and the manual-balance adjustment only acts on transfers from the day the account
        # existed onward. Leaving `created_at` to the server default would put creation
        # AFTER every transaction here and make the test assert the opposite of its name.
        created_at=_BEFORE_THE_TRANSFERS,
    )
    db_session.add_all([betaal, spaar])

    transfer = _txn(
        "txn_name_only_transfer",
        account_id="acc_betaal_name_only",
        amount=-180.0,
        booking_date=date(2026, 5, 18),
        counterparty_iban=None,
        counterparty_name="Mijn Spaarrekening",
    )
    db_session.add(transfer)
    await db_session.flush()

    matched = await match_internal_transfers(db_session)
    await db_session.flush()
    await db_session.refresh(spaar)
    await db_session.refresh(transfer)

    assert matched == 1
    assert transfer.is_internal_transfer is True
    # -180 debit on the current account → +180 on savings
    assert spaar.balance == pytest.approx(1000.0 + 180.0)


@pytest.mark.asyncio
async def test_kruispost_matcht_op_iban_in_description_zonder_counterparty_velden(
    db_session: AsyncSession,
) -> None:
    """
    Some providers put the target account only in free text and not in the
    counterparty fields. An internal pair must then still match automatically.
    """
    acc_a = _account("acc_desc_a", "NL81TEST0000000081")
    acc_b = _account("acc_desc_b", "NL82TEST0000000082")
    db_session.add_all([acc_a, acc_b])

    debet = _txn(
        "txn_desc_debet",
        account_id="acc_desc_a",
        amount=-275.0,
        booking_date=date(2026, 5, 20),
        counterparty_iban=None,
        counterparty_name=None,
        description="Overboeking intern naar NL82 TEST 0000 0000 82",
    )
    credit = _txn(
        "txn_desc_credit",
        account_id="acc_desc_b",
        amount=275.0,
        booking_date=date(2026, 5, 20),
        counterparty_iban=None,
        counterparty_name=None,
        description="Interne ontvangst",
    )
    db_session.add_all([debet, credit])
    await db_session.flush()

    matched = await match_internal_transfers(db_session)
    await db_session.flush()
    await db_session.refresh(debet)
    await db_session.refresh(credit)

    assert matched == 1
    assert debet.is_internal_transfer is True
    assert credit.is_internal_transfer is True
    assert debet.matched_transfer_id == credit.id
    assert credit.matched_transfer_id == debet.id


@pytest.mark.asyncio
async def test_manual_savings_matching_works_with_iban_only_in_description(
    db_session: AsyncSession,
) -> None:
    """
    One-sided internal transfers must also be recognised automatically when
    the counter-account IBAN appears only in the description.
    """
    betaal = _account("acc_betaal_desc_only", "NL83TEST0000000083")
    spaar = Account(
        id="acc_spaar_desc_only",
        iban="NL84TEST0000000084",
        name="Spaarrekening omschrijving",
        balance=1000.0,
        currency="EUR",
        is_active=True,
        is_manual=True,
        # Stated, not inherited from the clock: the transfers below are booked in May 2026,
        # and the manual-balance adjustment only acts on transfers from the day the account
        # existed onward. Leaving `created_at` to the server default would put creation
        # AFTER every transaction here and make the test assert the opposite of its name.
        created_at=_BEFORE_THE_TRANSFERS,
    )
    db_session.add_all([betaal, spaar])

    transfer = _txn(
        "txn_desc_only_transfer",
        account_id="acc_betaal_desc_only",
        amount=-95.0,
        booking_date=date(2026, 5, 21),
        counterparty_iban=None,
        counterparty_name=None,
        description="Naar eigen spaarrekening NL84TEST0000000084",
    )
    db_session.add(transfer)
    await db_session.flush()

    matched = await match_internal_transfers(db_session)
    await db_session.flush()
    await db_session.refresh(spaar)
    await db_session.refresh(transfer)

    assert matched == 1
    assert transfer.is_internal_transfer is True
    # -95 debit through the description → +95 on savings
    assert spaar.balance == pytest.approx(1000.0 + 95.0)


# ── Categorisation tests ──────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_categorisatie_regex_match(db_session: AsyncSession) -> None:
    """
    A transaction with 'Albert Heijn' in the description is categorised
    by the active regex rule.
    """
    # Create the category and the rule
    cat = Category(
        id="cat_groceries_test",
        name="Boodschappen Test",
        color="#f59e0b",
        monthly_budget=400.0,
        is_system=False,
    )
    rule = Rule(
        pattern=r"albert\s*heijn",
        match_field="description",
        category_id="cat_groceries_test",
        priority=10,
        is_active=True,
    )
    db_session.add_all([cat, rule])
    await db_session.flush()

    acc = _account("acc_cat", "NL09TEST0000000009")
    db_session.add(acc)

    txn = _txn(
        "txn_ah_cat",
        account_id="acc_cat",
        amount=-55.0,
        booking_date=date(2026, 5, 24),
        description="AH Albert Heijn Boodschappen",
    )
    db_session.add(txn)
    await db_session.flush()

    changed = await apply_categorization(db_session, [txn])

    assert changed == 1
    assert txn.category_id == "cat_groceries_test"


@pytest.mark.asyncio
async def test_salaris_propageert_over_werkgever_betalingen(db_session: AsyncSession) -> None:
    """A confirmed employer (one payment with 'Salaris' in the text) gets its other monthly
    'SEPA Overboeking' payments as salary too — the bank sometimes leaves the keyword out —
    while a small one-off expense claim stays 'overig inkomen'."""
    db_session.add(_account("acc_sal", "NL09TEST0000000010"))  # cat_salary is seeded by conftest
    emp = "NL20INGB0001234567"

    def inc(id_: str, amount: float, day: int, desc: str) -> Transaction:
        return _txn(id_, "acc_sal", amount, date(2026, day, 25 if day != 4 else 3),
                    counterparty_iban=emp, counterparty_name="IT BUILDING BV", description=desc)

    keyword = inc("s_kw", 3000.0, 1, "Omschrijving: Salaris Januari 2026")
    keyword.category_id = "cat_salary"  # the description-keyword stage already labelled this one
    txns = [
        keyword,
        inc("s1", 3000.0, 2, "SEPA Overboeking"),          # keyword-less monthly paycheck
        inc("s2", 3000.0, 3, "SEPA Overboeking"),          # keyword-less monthly paycheck
        inc("s_bonus", 2800.0, 5, "SEPA Overboeking"),     # substantial extra (13th month/bonus)
        inc("s_decl", 220.0, 4, "SEPA Overboeking"),       # small declaration → stays other income
    ]
    db_session.add_all(txns)
    await db_session.flush()

    changed = await _propagate_employer_salary(db_session)

    assert changed == 3  # s1, s2, s_bonus
    assert txns[1].category_id == "cat_salary"
    assert txns[2].category_id == "cat_salary"
    assert txns[3].category_id == "cat_salary"  # bonus above half the median paycheck
    assert txns[4].category_id != "cat_salary"  # €220 declaration is below the threshold


@pytest.mark.asyncio
async def test_the_salary_pass_files_only_inside_the_cut(db_session: AsyncSession) -> None:
    """#1354: the pass relabelled rows the engine had held back for a question — three waiting rows
    filed as salary after a full pass. A synced row whose bank code is outside the cut stays waiting;
    a statement row (no code, a pair the cut trusts) is still relabelled."""
    db_session.add(_account("acc_sal2", "NL09TEST0000000011"))
    emp = "NL48INGB9000000015"

    def inc(id_: str, day: int, desc: str, code: str | None) -> Transaction:
        txn = _txn(id_, "acc_sal2", 3000.0, date(2026, day, 25), counterparty_iban=emp,
                   counterparty_name="IT BUILDING BV", description=desc)
        if code is not None:
            txn.raw_payload = {"bank_transaction_code": {"description": code}}
        return txn

    keyword = inc("k_kw", 1, "Omschrijving: Salaris Januari 2026", None)
    keyword.category_id = "cat_salary"
    # A code measured under the line for the description stage; one never measured counts as none (#1914).
    held = inc("k_held", 2, "SEPA Overboeking", "SCT INCOMING")
    held.category_id = "cat_uncategorized"
    plain = inc("k_plain", 3, "SEPA Overboeking", None)
    db_session.add_all([keyword, held, plain])
    await db_session.flush()

    await _propagate_employer_salary(db_session)

    assert held.category_id == "cat_uncategorized", "outside the cut: it waits for the reader"
    assert plain.category_id == "cat_salary"


@pytest.mark.asyncio
async def test_the_salary_pass_hears_the_model_veto(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1354: the pass asked the cut but not the model. A certain answer of the external model that
    names another category holds the row back here too, as it does in the engine, even on a
    statement row the cut alone would let through."""
    db_session.add(_account("acc_sal3", "NL09TEST0000000012"))
    emp = "NL48INGB9000000016"

    def inc(id_: str, day: int, desc: str) -> Transaction:
        return _txn(id_, "acc_sal3", 3000.0, date(2026, day, 25), counterparty_iban=emp,
                    counterparty_name="IT BUILDING BV", description=desc)

    keyword = inc("v_kw", 1, "Omschrijving: Salaris Januari 2026")
    keyword.category_id = "cat_salary"
    vetoed = inc("v_plain", 2, "SEPA Overboeking")
    third = inc("v_third", 3, "SEPA Overboeking")
    db_session.add_all([keyword, vetoed, third])
    await db_session.flush()
    key = question_key(emp, "IT BUILDING BV", "SEPA Overboeking")
    assert key is not None
    answers = {key: {"category_id": "cat_income_other", "certainty": "certain"}}
    monkeypatch.setattr("app.services.categorization.answers_for_veto", lambda enabled: answers)

    await _propagate_employer_salary(db_session)

    assert vetoed.category_id != "cat_salary", "the model says otherwise: it waits for the reader"
    assert third.category_id != "cat_salary"


@pytest.mark.asyncio
async def test_the_salary_pass_leaves_what_a_rule_or_the_memory_filed(db_session: AsyncSession) -> None:
    """#1354: the pass asked the cut about its own step and never read the row's source, so it
    re-filed what the reader had taught. With the rules "salaris" to Salary and "vakantiegeld" to
    other income, the holiday pay stood under Salary after a re-sort. A row a rule or the memory of a
    correction filed keeps that answer, and so does a dictionary filing whose decision the retention
    prune dropped: whose alias filed it is no longer on record. A paycheck waiting as a question is
    still relabelled."""
    db_session.add(_account("acc_sal4", "NL09TEST0000000013"))
    emp = "NL48INGB9000000017"

    def inc(id_: str, month: int, desc: str, category: str, source: str | None) -> Transaction:
        txn = _txn(id_, "acc_sal4", 3000.0, date(2026, month, 25), counterparty_iban=emp,
                   counterparty_name="IT BUILDING BV", description=desc)
        txn.category_id = category
        txn.categorization_source = source
        return txn

    keyword = inc("t_kw", 1, "Omschrijving: Salaris Januari 2026", "cat_salary", "rule")
    waiting = inc("t_waiting", 2, "SEPA Overboeking", "cat_uncategorized", None)
    by_memory = inc("t_memory", 3, "SEPA Overboeking", "cat_income_other", "memory")
    by_old_alias = inc("t_old_alias", 4, "SEPA Overboeking", "cat_income_other", "dictionary")
    by_rule = inc("t_rule", 5, "Vakantiegeld 2026", "cat_income_other", "rule")
    db_session.add_all([keyword, waiting, by_memory, by_old_alias, by_rule])
    await db_session.flush()

    changed = await _propagate_employer_salary(db_session)

    assert (by_rule.category_id, by_rule.categorization_source) == ("cat_income_other", "rule")
    assert (by_memory.category_id, by_memory.categorization_source) == ("cat_income_other", "memory")
    assert (by_old_alias.category_id, by_old_alias.categorization_source) == ("cat_income_other", "dictionary")
    assert waiting.category_id == "cat_salary"
    assert changed == 1


@pytest.mark.asyncio
async def test_the_salary_pass_leaves_a_filing_through_the_readers_own_alias(db_session: AsyncSession) -> None:
    """#1354: a dictionary filing looks the same in the row whether a shipped name or one the reader
    taught by correcting a row decided it; the row's latest decision says which, and the reader's
    stays where it is."""
    db_session.add(_account("acc_sal5", "NL69INGB0123456789"))
    db_session.add(Rule(pattern="salaris", match_field="description", category_id="cat_salary",
                        priority=10, is_active=True))
    rows = [
        _txn(id_, "acc_sal5", 3000.0, date(2026, month, 25), counterparty_name="Vrelmop Quarn",
             description=desc)
        for id_, month, desc in (
            ("u_kw", 1, "Salaris januari"),
            ("u_a", 2, "SEPA Overboeking"),
            ("u_b", 3, "SEPA Overboeking"),
        )
    ]
    db_session.add_all(rows)
    await db_session.flush()
    await learn_merchant_alias(db_session, "Vrelmop Quarn", None, "cat_income_other")
    await apply_categorization(db_session, rows)
    assert rows[0].category_id == "cat_salary"
    assert (rows[1].category_id, rows[1].categorization_source) == ("cat_income_other", "dictionary")

    await _propagate_employer_salary(db_session)

    assert [row.category_id for row in rows[1:]] == ["cat_income_other", "cat_income_other"]


@pytest.mark.asyncio
async def test_categorisatie_fallback_uncategorized(db_session: AsyncSession) -> None:
    """
    A transaction that matches no rule at all → cat_uncategorized.
    """
    acc = _account("acc_unc", "NL10TEST0000000010")
    db_session.add(acc)

    txn = _txn(
        "txn_geen_match",
        account_id="acc_unc",
        amount=-9.99,
        booking_date=date(2026, 5, 1),
        description="Mysterie betaling XYZ",
    )
    db_session.add(txn)
    await db_session.flush()

    await apply_categorization(db_session, [txn])
    assert txn.category_id == "cat_uncategorized"


@pytest.mark.asyncio
async def test_categorisatie_internal_transfer_krijgt_cat_internal(
    db_session: AsyncSession,
) -> None:
    """
    A transaction with is_internal_transfer=True always gets cat_internal,
    whatever rules there are.
    """
    acc = _account("acc_int_cat", "NL11TEST0000000011")
    db_session.add(acc)

    txn = _txn(
        "txn_intern_cat",
        account_id="acc_int_cat",
        amount=-250.0,
        booking_date=date(2026, 5, 10),
        is_internal_transfer=True,
    )
    db_session.add(txn)
    await db_session.flush()

    await apply_categorization(db_session, [txn])
    assert txn.category_id == "cat_internal"


@pytest.mark.asyncio
async def test_categorisatie_manual_override_niet_aangeraakt(
    db_session: AsyncSession,
) -> None:
    """
    A transaction with is_manual_override=True is skipped by the engine.
    """
    acc = _account("acc_mo", "NL12TEST0000000012")
    db_session.add(acc)

    txn = _txn(
        "txn_mo_cat",
        account_id="acc_mo",
        amount=-30.0,
        booking_date=date(2026, 5, 5),
        description="Handmatig ingesteld",
        is_manual_override=True,
    )
    txn.category_id = "cat_salary"  # manual category
    db_session.add(txn)
    await db_session.flush()

    changed = await apply_categorization(db_session, [txn])
    assert changed == 0
    assert txn.category_id == "cat_salary"


@pytest.mark.asyncio
async def test_categorisatie_ongeldige_regex_overgeslagen(
    db_session: AsyncSession,
) -> None:
    """
    A rule with an invalid regex must not crash the engine.
    The transaction gets cat_uncategorized as the fallback.
    """
    cat = Category(
        id="cat_bad_rule",
        name="Slechte Regel",
        color="#ff0000",
        monthly_budget=0.0,
        is_system=False,
    )
    bad_rule = Rule(
        pattern=r"[invalid(regex",
        match_field="description",
        category_id="cat_bad_rule",
        priority=100,
        is_active=True,
    )
    db_session.add_all([cat, bad_rule])
    await db_session.flush()

    acc = _account("acc_bad", "NL13TEST0000000013")
    db_session.add(acc)

    txn = _txn(
        "txn_bad_regex",
        account_id="acc_bad",
        amount=-5.0,
        booking_date=date(2026, 5, 1),
        description="Normale betaling",
    )
    db_session.add(txn)
    await db_session.flush()

    # Must not crash
    await apply_categorization(db_session, [txn])
    assert txn.category_id == "cat_uncategorized"


@pytest.mark.asyncio
async def test_external_iban_with_own_name_in_text_is_not_internal(
    db_session: AsyncSession,
) -> None:
    """An external SEPA direct debit (NS) whose description contains the account
    holder's own name must NOT be flagged internal. The free-text account fallback
    only applies when there is no counterparty IBAN; a present external IBAN means
    the transaction is external (regression for the NS->internal false positive)."""
    acc_pay = _account("acc_pay", "NL01TEST0000000001")
    acc_self = _account("acc_self", "NL02TEST0000000002")
    acc_self.name = "T T Tester"  # account named after the user (>= 8 chars)
    db_session.add_all([acc_pay, acc_self])

    debit = _txn(
        "txn_ns",
        account_id="acc_pay",
        amount=-90.0,
        booking_date=date(2026, 5, 10),
        counterparty_iban="NL44RABO0123456789",  # NS, an external (non-own) IBAN
        counterparty_name="NS GROEP IZ NS REIZIGERS",
        description="SEPA Incasso doorlopend | Naam: T T Tester",
    )
    db_session.add(debit)
    await db_session.flush()

    matched = await match_internal_transfers(db_session)
    await db_session.refresh(debit)

    assert matched == 0
    assert debit.is_internal_transfer is False


@pytest.mark.asyncio
async def test_own_name_in_text_without_iban_still_matches(
    db_session: AsyncSession,
) -> None:
    """With no counterparty IBAN the free-text fallback still flags a one-sided
    transfer when the description uniquely names an own account."""
    acc_pay = _account("acc_pay", "NL01TEST0000000001")
    acc_self = _account("acc_self", "NL02TEST0000000002")
    acc_self.name = "Vakantiepotje"  # distinctive own-account name (>= 8 chars)
    db_session.add_all([acc_pay, acc_self])

    debit = _txn(
        "txn_xfer",
        account_id="acc_pay",
        amount=-90.0,
        booking_date=date(2026, 5, 10),
        counterparty_iban=None,
        counterparty_name="Overboeking",
        description="Naar Vakantiepotje",
    )
    db_session.add(debit)
    await db_session.flush()

    await match_internal_transfers(db_session)
    await db_session.refresh(debit)

    assert debit.is_internal_transfer is True
