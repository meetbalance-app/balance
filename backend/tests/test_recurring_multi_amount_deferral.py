"""Proof test for the DEFERRED #11 (recurring: multiple amounts per IBAN/mandate).

We deliberately do NOT split a counterparty into one recurring group per stable amount
cluster: in the real data the overwhelming majority of IBANs with several stable amount
clusters are PSP/marketplace noise (PayPal, Adyen, NS travel, round-amount P2P), and
emitting a group per cluster would flood alerts/forecast/copilot with false-positive
subscriptions. The conservative single-modal-cluster logic suppresses that.

This test locks the conservative behavior so a future naive "one group per cluster" change
fails CI. If you reopen #11, do it with the gated design (each cluster must independently
pass full recurrence + a SEPA-mandate signal) and update this test.
"""
from __future__ import annotations

from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.recurring_expenses import detect_recurring_expenses
from tests.test_engine import _account, _txn

REFERENCE = date(2026, 7, 1)
PSP_IBAN = "NL00PSPX0000000001"


async def test_multi_amount_counterparty_does_not_explode_into_many_groups(
    db_session: AsyncSession,
) -> None:
    acc = _account(1, "NL00OWN00000000001")
    db_session.add(acc)
    await db_session.flush()

    # One counterparty (a PSP-like IBAN) with THREE regular monthly amount clusters
    # (€20, €50, €8). A naive "one group per stable cluster" would emit three groups;
    # the conservative detector must emit at most one for this key.
    idx = 0
    for amount in (-20.0, -50.0, -8.0):
        for month in range(1, 7):  # 6 regular monthly payments per amount
            idx += 1
            db_session.add(
                _txn(
                    f"psp{idx}",
                    acc.id,
                    amount=amount,
                    booking_date=date(2026, month, 12),
                    counterparty_iban=PSP_IBAN,
                    counterparty_name="Some Marketplace",
                )
            )
    await db_session.flush()

    groups = await detect_recurring_expenses(db_session, reference=REFERENCE)
    for_iban = [g for g in groups if g.key_value == PSP_IBAN]

    assert len(for_iban) <= 1, (
        f"Expected at most one recurring group for {PSP_IBAN}, got {len(for_iban)} "
        f"({[g.figures and g.figures.average for g in for_iban]}). The detector must not split "
        "a key into one group per amount cluster (#11 is deferred — reopen only with the "
        "gated design described in this test's docstring)."
    )
