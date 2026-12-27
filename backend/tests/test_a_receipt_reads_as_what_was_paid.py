"""A receipt reads as what was paid and on the day it was paid.

TWO WAYS A RECEIPT READ WRONG, each found by the functional audit of 13 November 2026:

1. A SUBTOTAL ABOVE THE TOTAL. A Dutch receipt prices with VAT included, so its subtotal stands above
   the total whenever a bonus, a coupon or a deposit return comes between them. "Subtotaal" counted
   as a total keyword ("subtotal" through "total"), both lines scored the same and the tie went to the
   larger figure: the receipt read as its subtotal, showed what was not paid and never linked to the
   payment it belongs to.
2. A DAY STILL TO COME. The receipt's date was the latest date it prints, so a return or coupon
   deadline ("Ruilen tot", "Geldig t/m", "Return by") became the day it was paid, and the match,
   which looks three days around that day, never found the payment.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
import time_machine
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services import receipt_ocr
from app.services.receipt_parser import parse_receipt_text

TODAY = "2026-11-13 15:00:00+01:00"

AH_WITH_BONUS = """
ALBERT HEIJN 1234
MELK                    1,29
KOFFIE                 24,18
SUBTOTAAL              25,47
BONUS KOFFIE           -3,00
TOTAAL                 22,47
PINNEN                 22,47
13-11-2026 14:32
"""


@pytest.mark.parametrize(
    ("text", "paid"),
    [
        pytest.param(AH_WITH_BONUS, "22.47", id="bonus-between-subtotaal-and-totaal"),
        pytest.param(
            "Subtotal   $50.00\nCoupon    -$10.00\nTotal      $40.00\n", "40.00", id="coupon-between-subtotal-and-total"
        ),
        pytest.param(
            "SUBTOTAAL 12,40\nSTATIEGELD RETOUR -0,75\nTE BETALEN 11,65\n", "11.65", id="deposit-return"
        ),
        pytest.param("Sub-total 20,00\nKorting -2,00\nTotaal 18,00\n", "18.00", id="sub-total-with-a-dash"),
        # A receipt that adds its tax keeps reading as the total, as it always did.
        pytest.param("Subtotal 12,50\nTotal 15,75\n", "15.75", id="tax-added"),
        pytest.param("Tussen totaal 25,47\nKorting -3,00\nTotaal 22,47\n", "22.47", id="tussen-totaal"),
        # A subtotal with no total behind it is still a figure on the receipt, above the cash handed over.
        pytest.param("SUBTOTAAL 25,47\nPINNEN 25,47\n", "25.47", id="only-a-subtotal"),
        pytest.param("SUBTOTAAL 22,47\nCONTANT 50,00\nWISSELGELD 27,53\n", "22.47", id="subtotal-and-cash"),
    ],
)
def test_the_amount_is_the_total_not_the_subtotal(text: str, paid: str) -> None:
    assert parse_receipt_text(text).amount == Decimal(paid)


@time_machine.travel(TODAY, tick=False)
@pytest.mark.parametrize(
    ("text", "day"),
    [
        pytest.param("13-11-2026 14:32\nTOTAAL 18,50\nRuilen tot 13-12-2026 met deze bon\n", date(2026, 11, 13),
                     id="return-deadline"),
        pytest.param("Geldig t/m 31-12-2026\n12-11-2026\nTOTAAL 4,99\n", date(2026, 11, 12), id="coupon-valid-until"),
        # A receipt from a zone ahead of the installation's may already say tomorrow.
        pytest.param("14-11-2026 00:10\nTOTAAL 7,20\n", date(2026, 11, 14), id="tomorrow-is-allowed"),
        # Only a day still to come: no day is read, rather than one that has not happened.
        pytest.param("Geldig t/m 31-12-2026\nTOTAAL 4,99\n", None, id="only-a-deadline"),
    ],
)
def test_the_date_is_the_day_it_was_paid(text: str, day: date | None) -> None:
    assert parse_receipt_text(text).date == day


@time_machine.travel(TODAY, tick=False)
async def test_a_receipt_with_a_bonus_links_to_its_payment(db_session: AsyncSession) -> None:
    db_session.add(Account(id="acc-a13r", iban="NL00TEST0000013013", name="Current", balance=0.0,
                           currency="EUR", is_active=True, is_manual=True, manual_account_kind="checking"))
    db_session.add(Transaction(id="pay-a13r", account_id="acc-a13r", booking_date=date(2026, 11, 13), amount=-22.47,
                               currency="EUR", counterparty_name="Albert Heijn", description="Albert Heijn",
                               is_internal_transfer=False, is_manual_override=False))
    await db_session.commit()

    parsed = parse_receipt_text(AH_WITH_BONUS + "Ruilen tot 13-12-2026\n")
    match = await receipt_ocr._find_auto_match_transaction(
        amount=parsed.amount, receipt_date=parsed.date, session=db_session, currency=parsed.currency
    )

    assert match is not None and match.id == "pay-a13r"
