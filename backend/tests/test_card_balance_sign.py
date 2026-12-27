"""The sign of a card balance comes off the wire, or it does not come at all — issue #410, block 1.

WHAT THIS FILE REPLACES. `test_account_kind_card.py` hard-codes `balance=-250.0` into an ORM row
and then asserts a set of account NAMES. Nothing in it reads a number, so it would pass unchanged
if a card's balance arrived with the opposite sign — it asserts the fixture's author, not the
provider. The premise the whole branch rests on ("a card's outstanding amount reaches us negative")
was never pinned anywhere.

So every test below starts at the WIRE: a provider-shaped balances payload, handed to the code that
actually reads one. The three cases are the owner's spec:

  1. an indicator is present  -> it decides, whatever sign the amount happened to carry;
  2. no indicator, amount negative -> that IS the outstanding amount;
  3. no indicator, amount POSITIVE on a card -> nobody established the sign, so the figure is
     refused rather than guessed — and refusing means the *stored evidence* is left exactly as the
     provider sent it while every figure built on it is withheld.

The last two tests are the ones that would have caught the shipped bug: they check that the
refusal reaches the two places a wrong sign does real damage — the headline that decides
asset-or-debt, and the history that is replayed as fact forever.
"""

import math
from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.account_balance_snapshot import AccountBalanceSnapshot
from app.schemas.figure_trace import OP_CARD_SIGN_UNESTABLISHED
from app.services import buffer, exact_figures, fx, net_worth, sync_service
from app.services.sync_extractors import _extract_best_balance
from tests.sync_harness import CARD, CHECKING, run_sync, wire_balance

pytestmark = pytest.mark.asyncio


# The harness moved to `sync_harness` when a second file needed it (#412); these names are the
# local spelling so the tests below read unchanged.
_wire_balance = wire_balance
_sync = run_sync
_CARD = CARD
_CHECKING = CHECKING


# ── Rule 1: an indicator decides, whatever sign the amount carried ────────────────────────────
@pytest.mark.filterwarnings("ignore::pytest.PytestWarning")
def test_a_debit_indicator_makes_the_balance_an_outstanding_amount() -> None:
    """The rule the transaction path has always applied, arriving one field over. Before this, the
    parser enumerated a camelCase alias for every field it read EXCEPT the direction, so a provider
    that sent one was silently overruled by our own assumption."""
    parsed = _extract_best_balance(_wire_balance("250.00", indicator="DBIT"))

    assert parsed is not None
    assert parsed[0] == pytest.approx(-250.0), "a DBIT balance is money owed, not money held"


@pytest.mark.filterwarnings("ignore::pytest.PytestWarning")
def test_a_credit_indicator_wins_over_the_sign_the_provider_typed() -> None:
    """`-abs()`/`abs()`, not "flip if needed" — the indicator is authoritative, so a CRDT balance
    that arrived negative is still a credit. Reading it any other way makes the answer depend on
    which of two disagreeing fields we happened to trust."""
    parsed = _extract_best_balance(_wire_balance("-250.00", indicator="CRDT"))

    assert parsed is not None
    assert parsed[0] == pytest.approx(250.0)


# ── Rule 2: a negative amount is already the outstanding amount ───────────────────────────────
async def test_a_negative_card_balance_is_kept_and_is_answerable(db_session: AsyncSession) -> None:
    """The premise the branch was written on, finally pinned to a payload instead of a fixture: a
    card that reports -250 is a card owing 250, net worth can be computed, and it is LOWER by that
    amount than the checking account alone."""
    await _sync(
        db_session,
        [_CHECKING, _CARD],
        {
            "acc-checking": _wire_balance("1000.00"),
            "acc-card-visa": _wire_balance("-250.00"),
        },
    )

    card = (
        await db_session.execute(select(Account).where(Account.id == "acc-card-visa"))
    ).scalar_one()
    assert card.manual_account_kind == "card"
    assert card.balance == pytest.approx(-250.0)

    value, trace = await net_worth.compute_net_worth_traced(db_session)
    assert value == pytest.approx(750.0), "the debt is subtracted, not added"
    assert trace.result == pytest.approx(750.0)


# ── Rule 3: a positive amount on a card is refused, not guessed ───────────────────────────────
async def test_a_positive_card_balance_is_stored_verbatim_and_never_negated(
    db_session: AsyncSession,
) -> None:
    """REFUSING IS NOT THE SAME AS INVENTING A ZERO, and it is not the same as guessing either.
    The provider's own figure stays in the column as the evidence it is — a later sync, or the
    reader typing what the card owes, resolves it. What must never happen is a sign appearing out
    of nowhere."""
    await _sync(db_session, [_CARD], {"acc-card-visa": _wire_balance("250.00")})

    card = (
        await db_session.execute(select(Account).where(Account.id == "acc-card-visa"))
    ).scalar_one()
    assert card.balance == pytest.approx(250.0), "the wire's figure, untouched"
    assert card.balance != pytest.approx(0.0), "an absent figure must never read as zero"


async def test_net_worth_is_withheld_rather_than_counting_the_debt_as_money(
    db_session: AsyncSession,
) -> None:
    """THE MONEY ASSERTION, and the one the old file could not make. € 250 owed, folded in as € 250
    held, moves this figure by € 500 in the wrong direction while looking exactly as confident as a
    correct one. The trace has to say WHY, in its own words: no exchange rate will ever arrive to
    fix this, so it must not borrow the FX refusal's sentence."""
    await _sync(
        db_session,
        [_CHECKING, _CARD],
        {
            "acc-checking": _wire_balance("1000.00"),
            "acc-card-visa": _wire_balance("250.00"),
        },
    )

    value, trace = await net_worth.compute_net_worth_traced(db_session)

    assert value is None, "a figure nobody can state must not be shipped as a number"
    assert value != pytest.approx(1250.0), "the debt counted as an asset"
    assert trace.result is None
    assert [step.op for step in trace.steps] == [OP_CARD_SIGN_UNESTABLISHED]
    assert trace.steps[0].count == 1
    assert fx.finite_or_none(await sync_service.compute_net_worth_eur(db_session)) is None


async def test_the_card_is_out_of_the_buffer_by_a_number_not_by_a_name(
    db_session: AsyncSession,
) -> None:
    """The buffer excludes cards by kind, so it never sees the unverified balance at all and stays
    a real number. Asserted as EUR rather than as a set of account names: the exclusion is only
    worth anything if the figure it produces is the one the reader can spend."""
    await _sync(
        db_session,
        [_CHECKING, _CARD],
        {
            "acc-checking": _wire_balance("1000.00"),
            "acc-card-visa": _wire_balance("250.00"),
        },
    )

    value, _trace = await buffer.compute_buffer_in_base(db_session, *await exact_figures.conversion(db_session))

    assert value is not None and value.amount == 1000


async def test_the_same_positive_figure_on_a_current_account_is_left_alone(
    db_session: AsyncSession,
) -> None:
    """THE REGRESSION GUARD. Every existing account in every existing install reports a positive
    balance with no indicator, and none of them may change meaning. The refusal is card-shaped on
    purpose."""
    await _sync(db_session, [_CHECKING], {"acc-checking": _wire_balance("250.00")})

    value, trace = await net_worth.compute_net_worth_traced(db_session)

    assert value == pytest.approx(250.0)
    assert trace.result == pytest.approx(250.0)


async def test_a_card_balance_a_human_stated_is_their_own_authority(
    db_session: AsyncSession,
) -> None:
    """The ambiguity being refused is the WIRE's. A human who typed the number said what they
    meant, so a manual card is answerable even at a positive balance — otherwise the manual half
    of #126 could never produce a net worth at all.

    IT NOW RECORDS WHO STATED IT, and the rename is the point (#594). This test was called
    `test_a_card_the_reader_typed_themselves_is_their_own_authority` while its fixture set no
    `balance_source` at all — so it asserted `is_manual`, named a reader who appeared nowhere in
    it, and stayed green for two months over a card whose € 30 000 the TRANSFER MATCHER had
    written. The name is earned here by the fixture, and the claim it makes about the writers is
    held up by `test_manual_card_repayments`, which is where the matcher is kept out.
    """
    db_session.add(
        Account(
            id="acc_card_manual",
            iban="NL01BANK0000000009",
            name="Amex",
            balance=250.0,
            currency="EUR",
            is_active=True,
            is_manual=True,
            manual_account_kind="card",
            balance_source="user",
        )
    )
    await db_session.flush()

    value, _trace = await net_worth.compute_net_worth_traced(db_session)

    assert value == pytest.approx(250.0)


# ── The refusal must not leak into persisted history ──────────────────────────────────────────
async def test_an_unverified_card_balance_never_becomes_history(
    db_session: AsyncSession,
) -> None:
    """A SNAPSHOT IS REPLAYED AS FACT. The daily rows back the sparkline and the net-worth series,
    and the backfill walks up to ninety further days back from whatever it finds in the column, so
    one unestablished sign becomes ninety measured-looking days. The skip is a predicate, never
    `measured()`: a NaN in this NOT NULL column fails at COMMIT and takes the whole sync with it,
    and `balance or 0.0` would not absorb it either, because NaN is truthy."""
    db_session.add_all(
        [
            Account(
                id="acc_hist_chk", iban="NL01BANK0000000001", name="Betaalrekening",
                balance=1000.0, currency="EUR", is_active=True, manual_account_kind="checking",
            ),
            Account(
                id="acc_hist_card", iban="NL01BANK0000000002", name="ICS Visa",
                balance=250.0, currency="EUR", is_active=True, manual_account_kind="card",
            ),
        ]
    )
    await db_session.flush()

    created = await sync_service.backfill_account_balance_snapshots(db_session, days=30)
    await db_session.flush()

    rows = (await db_session.execute(select(AccountBalanceSnapshot.account_id))).scalars().all()

    assert created > 0, "the healthy account must still get its history"
    assert "acc_hist_chk" in rows
    assert "acc_hist_card" not in rows, "a sign nobody established must not be recorded as fact"


async def test_an_infinite_balance_is_not_a_measurement_either(db_session: AsyncSession) -> None:
    """MEASURED, not theoretical: SQLite stores a NaN as NULL (so the NOT NULL constraint rejects
    it) but stores an `inf` happily. It is the one non-finite value that can actually reach a read
    path from the database, and it is not a figure on any kind of account."""
    db_session.add(
        Account(
            id="acc_inf", iban="NL01BANK0000000007", name="Rekening",
            balance=math.inf, currency="EUR", is_active=True, manual_account_kind="checking",
        )
    )
    await db_session.flush()

    value, _trace = await net_worth.compute_net_worth_traced(db_session)

    assert value is None


@pytest.mark.filterwarnings("ignore::pytest.PytestWarning")
def test_a_transactions_running_balance_never_borrows_the_transactions_indicator() -> None:
    """The tempting wrong reuse, pinned so nobody adds it later. `credit_debit_indicator` is the
    sign of the transaction AMOUNT; the running balance beside it is the position that transaction
    left behind. A DBIT purchase on a card in credit still ends at a positive balance."""
    from app.services.sync_extractors import _extract_balance_from_transactions

    parsed = _extract_balance_from_transactions(
        [
            {
                "booking_date": date(2026, 8, 1).isoformat(),
                "credit_debit_indicator": "DBIT",
                "transaction_amount": {"amount": "40.00", "currency": "EUR"},
                "balance_after_transaction": {"amount": "275.25", "currency": "EUR"},
            }
        ]
    )

    assert parsed is not None
    assert parsed[0] == pytest.approx(275.25), "the position, not the movement"
