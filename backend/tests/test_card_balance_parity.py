"""`card_balance` on the money twins: the exact verdicts agree with the float ones (#1849, #1811).

`card_balance` decides which stored balance a total may add up (#410, #412). Its float functions
stay for the callers not converted yet; `is_unverified_minor` and `measured_money` read the
`balance_minor` twin #1847's triggers write and answer `Money`. This file holds the two to each
other on one ledger of synced and hand-kept accounts in EUR, USD, JPY and KWD: every verdict the
same, every figure withheld on the same rows, and every figure counted equal to the minor unit.
The module converts nothing and rounds nothing, so there is no rounding to hold it to; what it
must not do is move a verdict (a settled card at a float residue, a card owing money, a balance
nobody measured) when the float is replaced by the twin.

Each test runs with EUR and with USD as the base (`base_currency`): an account's twin is in its own
currency, so neither the verdicts nor the figures move with the base.
"""
from __future__ import annotations

import math
from decimal import ROUND_HALF_UP, Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money, from_minor, minor_exponent, to_minor
from app.models.account import Account
from app.services import card_balance

#: Each account: its id, balance, currency, kind, whether it is hand-kept, and its balance source.
_LEDGER: tuple[tuple[str, float, str, str | None, bool, str | None], ...] = (
    ("card_owes", -250.0, "EUR", "card", False, "provider"),
    ("card_positive", 250.0, "EUR", "card", False, "provider"),
    ("card_settled", 0.0, "EUR", "card", False, "provider"),
    # A settled card at the residue float arithmetic leaves: counted, at zero, on both sides.
    ("card_residue", 1e-12, "EUR", "card", False, "transactions"),
    ("card_half_a_cent_below", 0.004, "EUR", "card", False, "provider"),
    ("loan_usd", -1234.56, "USD", "debt", False, "provider"),
    ("loan_usd_positive", 10.0, "USD", "debt", False, "provider"),
    ("card_jpy", -5000.0, "JPY", "card", False, "provider"),
    ("card_jpy_by_hand", 3000.0, "JPY", "card", True, "user"),
    ("card_kwd", -12.345, "KWD", "card", False, "provider"),
    ("checking_absent", 1500.55, "EUR", "checking", False, "absent"),
    ("checking_unknown_source", 99.99, "EUR", "checking", False, "estimated"),
    ("checking_legacy", 42.1, "EUR", "checking", False, None),
    ("checking_usd_transfers", 17.35, "USD", None, True, "transfers"),
    ("checking_infinite", math.inf, "EUR", "checking", False, "provider"),
)


def _minor_units_of_float(value: float, currency: str) -> int:
    """A float figure in whole minor units, as `money_parity` records it: from its shortest decimal,
    a half away from zero."""
    scaled = Decimal(repr(value)).scaleb(minor_exponent(currency))
    return int(scaled.quantize(Decimal(1), rounding=ROUND_HALF_UP))


async def _seed(db: AsyncSession) -> dict[str, int | None]:
    """The ledger's accounts, flushed so the triggers write each twin; the twins read back by id."""
    db.add_all(
        Account(
            id=aid, iban=f"NL00CARD{index:010d}", name=aid, balance=balance,
            currency=currency, is_active=True, is_manual=is_manual, is_own_account=True,
            manual_account_kind=kind, balance_source=source,
        )
        for index, (aid, balance, currency, kind, is_manual, source) in enumerate(_LEDGER)
    )
    await db.flush()
    rows = await db.execute(select(Account.id, Account.balance_minor))
    return dict(rows.tuples().all())


async def test_every_verdict_and_every_figure_agrees_with_the_float_one(
    db_session: AsyncSession, base_currency: str
) -> None:
    twins = await _seed(db_session)

    counted = 0
    for aid, balance, currency, kind, is_manual, source in _LEDGER:
        old_verdict = card_balance.is_unverified(balance, kind, is_manual=is_manual, source=source)
        new_verdict = card_balance.is_unverified_minor(
            twins[aid], kind, is_manual=is_manual, source=source
        )
        assert new_verdict == old_verdict, aid

        # The float figure as `card_balance.measured` gave it before it went (#1849): NaN where
        # the float verdict refuses the balance.
        old = math.nan if old_verdict else balance
        new = card_balance.measured_money(
            twins[aid], currency, kind, is_manual=is_manual, source=source
        )
        if math.isnan(old):
            assert new is None, aid
            continue
        assert new is not None, aid
        assert new.currency == currency, aid
        assert to_minor(new) == _minor_units_of_float(old, currency), aid
        counted += 1

    # Both kinds of row are in the ledger, so the loop above cannot pass by skipping one of them.
    assert counted == 10
    assert sum(
        card_balance.is_unverified_minor(twins[aid], kind, is_manual=manual, source=source)
        for aid, _b, _c, kind, manual, source in _LEDGER
    ) == 5


async def test_a_twin_nobody_could_write_is_not_a_figure(
    db_session: AsyncSession, base_currency: str
) -> None:
    """The trigger leaves the twin NULL where the float holds no whole minor amount (an infinity,
    or past what a double holds exactly). That is no measurement, on any kind of account."""
    twins = await _seed(db_session)

    assert twins["checking_infinite"] is None
    assert card_balance.is_unverified_minor(None, "checking", is_manual=True, source="user")
    assert card_balance.measured_money(None, "EUR", None, is_manual=True, source="user") is None


@pytest.mark.parametrize("indicator", [None, "", "DBIT", "dbit ", "CRDT", " crdt", "OTHER"])
@pytest.mark.parametrize(
    ("text", "currency"),
    [("250.00", "EUR"), ("-250.00", "EUR"), ("0.00", "USD"), ("-1234.56", "USD"),
     ("5000", "JPY"), ("-5000", "JPY"), ("12.345", "KWD")],
)
def test_the_wire_sign_rule_is_the_same_on_money(
    text: str, currency: str, indicator: str | None
) -> None:
    """`balance_from_wire_money` is `balance_from_wire` on an exact amount: the indicator decides
    the sign where there is one, and without one the amount is kept as the provider sent it."""
    amount = Money(Decimal(text), currency)
    old = card_balance.balance_from_wire(float(text), indicator)

    new = card_balance.balance_from_wire_money(amount, indicator)

    assert new.currency == currency
    assert to_minor(new) == _minor_units_of_float(old, currency)
    assert abs(to_minor(new)) == abs(to_minor(amount))


def test_a_measured_figure_is_the_twin_in_its_currency() -> None:
    assert card_balance.measured_money(
        -25000, "EUR", "card", is_manual=False, source="provider"
    ) == from_minor(-25000, "EUR")
    assert card_balance.measured_money(
        3000, "JPY", "card", is_manual=True, source="user"
    ) == from_minor(3000, "JPY")
