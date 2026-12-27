"""Each condition of the matcher's main pass on its own (#1652).

The counted mutation run of 26 September 2026, with Hypothesis fixed, left 108 mutants of
`match_internal_transfers` alive. They sit in conditions no test in mutmut's selection read on
their own: the window a caller passes, the filters of the settlement lowering (#1553), the
direction of a leg, a hidden row in each query, the ranking of candidates (K1), the cent buckets
around an amount, a loop that must read on past a row it skips, and what the pass logs and
counts. Each test here gives one condition the ledger that needs it.

Where a test needs a skipped row read before the row that matters, the skipped row is written
first, dated earlier and named lower; in the tests of the lowering and of the credit pool, its
counterparty IBAN sorts lower as well. The pass's answer does not depend on that order; only a
mutant that stops at the first skipped row does.

The pair's debug line prints the amount as well. Only its ids are read here: elsewhere in this
module a log line carries no figure.

Fourteen of the 108 change nothing the pass does, so no test here reads them:
  * `None` for the IBAN added to `own_ibans`, a settlement IBAN or an account's own (two
    mutants): the set is only asked whether it is empty;
  * the settlement IBAN's entry in `iban_to_account_id` keyed by `None`, valued `None` or
    nothing, or keyed by the card's id (four mutants): every lookup of a settlement IBAN is
    answered by `settlement_card_ids` first, and an IBAN an own account holds gets that
    account's entry either way;
  * the lowering's query without its test that the counterparty IBAN is present: a row without
    one normalises to no key and is passed over in the loop;
  * `break` for `continue` on a debit already reserved, and `None` reserved in place of the
    debit: each debit is read once, and every other reserved id is a credit's, above zero;
  * the settled cards read again through `iban_to_account_id` (`or` for `and`): that lookup
    gives a card the set holds already, or nothing;
  * `>= 1` for `> 1` in the name fallback's second branch: one candidate went to the first;
  * `break` for `continue` under the guard kept as a safety net: the credit pool's WHERE and the
    reservation keep that guard from ever firing (#170);
  * rank 3 for rank 2: the order of the ranks and the tie test stay the same;
  * the sort without its key: the key is the first element, and two entries share it only when
    they hold the same row, which compares equal to itself.
One more is left alive on purpose: `"XXXX"` for `""` as the key a row without a counterparty
IBAN looks a settled card up by. Only a card whose settlement IBAN is spelled XXXX tells the two
apart, and a test for it would pin mutmut's own string, not a rule.
So is one in the text fallback, `_resolve_target_accounts_from_text` (#1789): `"XX XX"` for the
`" "` that joins a row's counterparty name to its description. The two differ only for an own
account's IBAN or name that begins in one field and ends in the other, which the fallback is not
there to find; a test would make that accident a rule.
"""
from __future__ import annotations

import logging
import math
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.constants import CAT_INTERNAL, MONEY_EPSILON, PAYMENT_SERVICE_KIND
from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services.transfer_matcher import match_internal_transfers

pytestmark = pytest.mark.asyncio

MATCHER = "app.services.transfer_matcher"
IBAN_A = "NL00CNDA0000000001"
IBAN_B = "NL00CNDB0000000002"
IBAN_C = "NL00CNDC0000000003"
IBAN_ISSUER = "NL99ICSB0000000099"
# A party outside the household. It sorts before every own IBAN here.
IBAN_STRANGER = "DE00EXTERNAL0000000099"
_ISSUER = "INTERNATIONAL CARD SERVICES"
# What the sync stores for an account the provider gives no IBAN for: a card, a payment service.
_CARD_UID = "1c1c1c1c-1111-2222-3333-444444444444"
_PAYPAL_UID = "5a5a5a5a-1111-2222-3333-444444444444"
_TIKKIE_UID = "6b6b6b6b-1111-2222-3333-444444444444"
_PAYPAL = "PayPal Europe S.a r.l. et Cie, S.C.A."
_D = date(2026, 5, 10)
_CREATED = datetime(2026, 1, 1, 12, 0)


def _account(
    aid: str,
    iban: str,
    name: str,
    *,
    manual: bool = False,
    kind: str | None = None,
    balance: float = 0.0,
    currency: str = "EUR",
    settlement_iban: str | None = None,
) -> Account:
    """An active own account, made before every row here, so each move it takes counts."""
    return Account(
        id=aid, iban=iban, name=name, balance=balance, currency=currency, is_active=True,
        is_manual=manual, is_own_account=True, manual_account_kind=kind,
        settlement_iban=settlement_iban, created_at=_CREATED,
    )


async def _accounts(db: AsyncSession, *accounts: Account) -> None:
    """Written one at a time, so the pass reads them in the order given."""
    for account in accounts:
        db.add(account)
        await db.flush()


async def _two_accounts(db: AsyncSession) -> None:
    """A current account and a savings account, both linked."""
    await _accounts(
        db,
        _account("chk", IBAN_A, "Current account", kind="checking"),
        _account("sav", IBAN_B, "Savings account", kind="savings"),
    )


async def _with_a_card(db: AsyncSession, *more: Account) -> None:
    """A current account and a card paid at the issuer's IBAN (#1553), then any account given."""
    await _accounts(
        db,
        _account("chk", IBAN_A, "Current account", kind="checking"),
        _account("card", _CARD_UID, "ICS Visa", kind="card", settlement_iban=IBAN_ISSUER),
        *more,
    )


async def _row(
    db: AsyncSession,
    tid: str,
    account_id: str,
    amount: float,
    *,
    day: date = _D,
    cp_iban: str | None = None,
    cp_name: str | None = None,
    description: str | None = None,
    currency: str = "EUR",
    internal: bool = False,
    override: bool = False,
    category_id: str | None = None,
    hidden: bool = False,
) -> Transaction:
    """One row, flushed on its own. `hidden` is the reader's hide: the row its own survivor."""
    txn = Transaction(
        id=tid, account_id=account_id, booking_date=day, value_date=day, amount=amount,
        currency=currency, counterparty_iban=cp_iban, counterparty_name=cp_name,
        description=description, is_internal_transfer=internal, is_manual_override=override,
        category_id=category_id,
    )
    db.add(txn)
    await db.flush()
    if hidden:
        txn.duplicate_of_id = txn.id
        await db.flush()
    return txn


async def _collection(
    db: AsyncSession,
    tid: str,
    *,
    day: date = _D,
    internal: bool = False,
    category_id: str | None = None,
    hidden: bool = False,
) -> Transaction:
    """The card's monthly payment: from the current account to the issuer, never to the card."""
    return await _row(
        db, tid, "chk", -250.0, day=day, cp_iban=IBAN_ISSUER, cp_name=_ISSUER,
        internal=internal, category_id=category_id, hidden=hidden,
    )


def _said(caplog: pytest.LogCaptureFixture, level: int) -> list[str]:
    """What the matcher logged at exactly `level`, in order."""
    return [r.getMessage() for r in caplog.records if r.name == MATCHER and r.levelno == level]


def _said_before_the_count(caplog: pytest.LogCaptureFixture) -> list[str]:
    """What the matcher said at INFO before the line that counts what it did, always its last."""
    return _said(caplog, logging.INFO)[:-1]


def _count(
    *,
    pairs: int = 0,
    one_sided: int = 0,
    settlement_lowered: int = 0,
    manual_balance_updates: int = 0,
) -> str:
    """The pass's closing line, for the default window of two days and no payment service."""
    return (
        f"match_internal_transfers: {pairs + one_sided} total (pairs={pairs}, "
        f"one_sided={one_sided}, funding=0, funding_lowered=0, "
        f"settlement_lowered={settlement_lowered}, "
        f"manual_balance_updates={manual_balance_updates}, window=2 d)."
    )


# ── The window and the index of own accounts ──────────────────────────────────


async def test_the_window_a_caller_passes_is_the_window(db_session: AsyncSession) -> None:
    """A caller that passes its own window is held to it, not to the setting: a credit three days
    after the debit pairs inside a window of three."""
    assert get_settings().TRANSFER_MATCH_WINDOW_DAYS < 3
    await _two_accounts(db_session)
    debit = await _row(db_session, "d", "chk", -100.0, cp_iban=IBAN_B)
    credit = await _row(
        db_session, "c", "sav", 100.0, day=_D + timedelta(days=3), cp_iban=IBAN_A
    )

    await match_internal_transfers(db_session, timeframe_days=3)

    assert (debit.matched_transfer_id, credit.matched_transfer_id) == ("c", "d")


async def test_an_own_account_without_an_iban_does_not_end_the_index(
    db_session: AsyncSession,
) -> None:
    """A hand-kept cash account the reader gave no IBAN is passed over when the own accounts are
    read, and the accounts after it are still read: the transfer between them pairs."""
    await _accounts(
        db_session,
        _account("cash", "", "Cash", manual=True),
        _account("chk", IBAN_A, "Current account", kind="checking"),
        _account("sav", IBAN_B, "Savings account", kind="savings"),
    )
    debit = await _row(db_session, "d", "chk", -100.0, cp_iban=IBAN_B)
    credit = await _row(db_session, "c", "sav", 100.0, cp_iban=IBAN_A)

    await match_internal_transfers(db_session)

    assert (debit.matched_transfer_id, credit.matched_transfer_id) == ("c", "d")


# ── The settlement lowering (#1553, ADR-0037) ─────────────────────────────────


async def test_the_lowering_leaves_a_payment_without_the_flag_alone(
    db_session: AsyncSession,
) -> None:
    """The lowering takes down only a flag the one-sided pass once raised, and hands back only that
    flag's category. A payment to the issuer without the flag, filed under the internal category,
    is not its to touch and keeps that category."""
    await _with_a_card(db_session)
    collection = await _collection(db_session, "collection", category_id=CAT_INTERNAL)

    await match_internal_transfers(db_session)

    assert (collection.is_internal_transfer, collection.category_id) == (False, CAT_INTERNAL)


async def test_a_paired_payment_to_the_issuer_keeps_its_flag_on_the_next_run(
    db_session: AsyncSession,
) -> None:
    """A payment linked to the card's own row of it is the pair the rule asks for, and the next
    run leaves it standing: the lowering reads only a flag without a link."""
    await _with_a_card(db_session)
    collection = await _collection(db_session, "collection")
    await _row(
        db_session, "cards_row", "card", 250.0, day=_D + timedelta(days=1),
        cp_name="PAYMENT RECEIVED",
    )
    assert await match_internal_transfers(db_session) == 1

    assert await match_internal_transfers(db_session) == 0

    assert (collection.is_internal_transfer, collection.matched_transfer_id) == (True, "cards_row")


async def test_a_hidden_payment_to_the_issuer_keeps_its_flag(db_session: AsyncSession) -> None:
    """An earlier run flagged this payment on its own, and the reader hid it since. A hidden row is
    out of every figure, and the lowering leaves it as it lies, flag and category."""
    await _with_a_card(db_session)
    collection = await _collection(
        db_session, "collection", internal=True, category_id=CAT_INTERNAL, hidden=True
    )

    await match_internal_transfers(db_session)

    assert (collection.is_internal_transfer, collection.category_id) == (True, CAT_INTERNAL)


async def test_the_lowering_reads_on_past_a_flag_it_leaves(db_session: AsyncSession) -> None:
    """A one-sided flag on a transfer to the savings account is no settlement: the lowering passes
    it and still lowers the payment to the issuer after it. Both flags are what an earlier run
    left."""
    await _with_a_card(db_session, _account("sav", IBAN_B, "Savings account", kind="savings"))
    to_savings = await _row(
        db_session, "a_to_savings", "chk", -100.0, day=_D - timedelta(days=1), cp_iban=IBAN_B,
        internal=True, category_id=CAT_INTERNAL,
    )
    collection = await _collection(
        db_session, "b_collection", internal=True, category_id=CAT_INTERNAL
    )

    await match_internal_transfers(db_session)

    assert (to_savings.is_internal_transfer, collection.is_internal_transfer) == (True, False)


async def test_every_lowered_settlement_flag_is_counted(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """The pass counts the settlement flags it lowered, one for each: two months of payments to
    the issuer that an earlier run flagged on their own, with no row on the card beside either."""
    await _with_a_card(db_session)
    for month in (7, 8):
        await _collection(
            db_session, f"collection_{month}", day=date(2026, month, 18), internal=True,
            category_id=CAT_INTERNAL,
        )

    with caplog.at_level(logging.INFO, logger=MATCHER):
        assert await match_internal_transfers(db_session) == 0

    assert _said(caplog, logging.INFO) == [_count(settlement_lowered=2)]


# ── The pair path ─────────────────────────────────────────────────────────────


async def test_a_row_of_no_amount_is_no_debit(db_session: AsyncSession) -> None:
    """A debit is a row below zero. A row of 0.00 (a card check some banks list) takes no credit,
    not even one within half a cent of zero."""
    await _two_accounts(db_session)
    nothing = await _row(db_session, "zero", "chk", 0.0, cp_iban=IBAN_B)
    speck = await _row(db_session, "speck", "sav", 0.003, cp_iban=IBAN_A)

    await match_internal_transfers(db_session)

    assert (nothing.matched_transfer_id, speck.matched_transfer_id) == (None, None)


async def test_a_row_of_no_amount_is_no_credit(db_session: AsyncSession) -> None:
    """A credit is a row above zero. A debit of a fraction of a cent (a rounding remainder) does
    not take a row of 0.00 as its other leg."""
    await _two_accounts(db_session)
    remainder = await _row(db_session, "remainder", "chk", -0.003, cp_iban=IBAN_B)
    nothing = await _row(db_session, "zero", "sav", 0.0, cp_iban=IBAN_A)

    await match_internal_transfers(db_session)

    assert (remainder.matched_transfer_id, nothing.matched_transfer_id) == (None, None)


async def test_the_pair_path_finds_an_accounts_name_in_the_counterparty_name(
    db_session: AsyncSession,
) -> None:
    """With no counterparty IBAN and no exact name, the pair path looks for an own account's name
    in the counterparty name as well as in the description. Here only the counterparty name
    carries it, and the credit on that account pairs. That credit names no IBAN back, so nothing
    else could have found it."""
    await _two_accounts(db_session)
    debit = await _row(
        db_session, "d", "chk", -100.0, cp_name="Savings account M. de Vries",
        description="Monthly deposit",
    )
    credit = await _row(db_session, "c", "sav", 100.0, cp_name="M. de Vries")

    await match_internal_transfers(db_session)

    assert (debit.matched_transfer_id, credit.matched_transfer_id) == ("c", "d")


async def test_a_credit_naming_the_debits_account_outranks_one_naming_another(
    db_session: AsyncSession,
) -> None:
    """Rank 1 before rank 2 (K1): a credit whose counterparty name is the debit's account wins over
    one that names somebody else, though that one is nearer and its id lower."""
    await _two_accounts(db_session)
    debit = await _row(db_session, "d", "chk", -100.0, cp_iban=IBAN_B)
    await _row(db_session, "a_other", "sav", 100.0, cp_name="Standing order")
    await _row(
        db_session, "b_named", "sav", 100.0, day=_D + timedelta(days=2), cp_name="Current account"
    )

    await match_internal_transfers(db_session)

    assert debit.matched_transfer_id == "b_named"


async def test_a_credit_naming_the_debits_iban_outranks_one_naming_its_account(
    db_session: AsyncSession,
) -> None:
    """Rank 0 before rank 1 (K1): the debit's IBAN on a credit wins over the debit's account name
    on another, though the named one is nearer and its id lower."""
    await _two_accounts(db_session)
    debit = await _row(db_session, "d", "chk", -100.0, cp_iban=IBAN_B)
    await _row(db_session, "a_named", "sav", 100.0, cp_name="Current account")
    await _row(db_session, "b_iban", "sav", 100.0, day=_D + timedelta(days=2), cp_iban=IBAN_A)

    await match_internal_transfers(db_session)

    assert debit.matched_transfer_id == "b_iban"


async def test_a_debit_with_a_fraction_of_a_cent_finds_a_credit_in_its_own_cent(
    db_session: AsyncSession,
) -> None:
    """The cent a debit is looked up by is its amount rounded to the cent: 10.002 is looked for
    at 10.00, where the credit of 10.004 is, two tenths of a cent away."""
    await _two_accounts(db_session)
    debit = await _row(db_session, "d", "chk", -10.002, cp_iban=IBAN_B)
    credit = await _row(db_session, "c", "sav", 10.004, cp_iban=IBAN_A)

    await match_internal_transfers(db_session)

    assert (debit.matched_transfer_id, credit.matched_transfer_id) == ("c", "d")


async def test_a_credit_naming_another_payer_is_passed_over_not_the_end(
    db_session: AsyncSession,
) -> None:
    """A credit whose counterparty IBAN is somebody else's is not this debit's other leg, and the
    credit beside it that names the debit's account still is."""
    await _two_accounts(db_session)
    debit = await _row(db_session, "d", "chk", -100.0, cp_iban=IBAN_B)
    await _row(
        db_session, "a_from_stranger", "sav", 100.0, day=_D - timedelta(days=1),
        cp_iban=IBAN_STRANGER, cp_name="J. Smith",
    )
    await _row(
        db_session, "b_from_us", "sav", 100.0, day=_D + timedelta(days=1), cp_iban=IBAN_A
    )

    await match_internal_transfers(db_session)

    assert debit.matched_transfer_id == "b_from_us"


async def test_a_tie_is_said_and_a_nearer_credit_is_no_tie(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """Two credits at the same rank and distance are a tie (K2): the lower id takes it, and the log
    names both and the debit. A debit whose two credits lie at different distances has no tie,
    and nothing is said about it."""
    await _two_accounts(db_session)
    tied = await _row(db_session, "d_tie", "chk", -100.0, cp_iban=IBAN_B)
    await _row(db_session, "tie_b", "sav", 100.0, day=_D + timedelta(days=1), cp_iban=IBAN_A)
    await _row(db_session, "tie_a", "sav", 100.0, day=_D + timedelta(days=1), cp_iban=IBAN_A)
    clear = await _row(db_session, "d_clear", "chk", -20.0, cp_iban=IBAN_B)
    await _row(db_session, "clear_far", "sav", 20.0, day=_D + timedelta(days=1), cp_iban=IBAN_A)
    await _row(db_session, "clear_near", "sav", 20.0, cp_iban=IBAN_A)

    with caplog.at_level(logging.INFO, logger=MATCHER):
        await match_internal_transfers(db_session)

    assert (tied.matched_transfer_id, clear.matched_transfer_id) == ("tie_a", "clear_near")
    assert _said_before_the_count(caplog) == [
        "transfer_matcher: rank+date tie between tie_a and tie_b for debit d_tie"
        " — picking lowest id"
    ]


async def test_a_credit_the_reader_confirmed_takes_one_debit(db_session: AsyncSession) -> None:
    """A credit the reader marked internal can still be linked by the pass (#170), by one debit:
    a second debit of the same amount finds it taken and stays unpaired."""
    await _two_accounts(db_session)
    first = await _row(db_session, "d1", "chk", -100.0, cp_iban=IBAN_B)
    second = await _row(db_session, "d2", "chk", -100.0, cp_iban=IBAN_B)
    confirmed = await _row(
        db_session, "c", "sav", 100.0, cp_iban=IBAN_A, internal=True, override=True
    )

    await match_internal_transfers(db_session)

    assert {first.matched_transfer_id, second.matched_transfer_id} == {"c", None}
    assert confirmed.matched_transfer_id in {"d1", "d2"}


async def test_a_linked_pair_is_named_in_the_debug_log(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """The pass names each pair it links, the debit first, by id."""
    await _two_accounts(db_session)
    await _row(db_session, "d", "chk", -100.0, cp_iban=IBAN_B)
    await _row(db_session, "c", "sav", 100.0, cp_iban=IBAN_A)

    with caplog.at_level(logging.DEBUG, logger=MATCHER):
        await match_internal_transfers(db_session)

    said = _said(caplog, logging.DEBUG)
    assert len(said) == 1
    assert said[0].startswith("Internal transfer linked: d ↔ c")


async def test_a_name_two_own_accounts_share_is_said_and_not_guessed(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """Two own accounts carry the name a debit names (R1): the pass links to neither and says so,
    with the debit and how many accounts share the name."""
    await _accounts(
        db_session,
        _account("chk", IBAN_A, "Current account", kind="checking"),
        _account("joint_1", IBAN_B, "Joint savings", kind="savings"),
        _account("joint_2", IBAN_C, "Joint savings", kind="savings"),
    )
    debit = await _row(db_session, "d", "chk", -100.0, cp_name="Joint savings")

    with caplog.at_level(logging.INFO, logger=MATCHER):
        await match_internal_transfers(db_session)

    assert debit.is_internal_transfer is False
    assert _said_before_the_count(caplog) == [
        "transfer_matcher: name-fallback skipped for d — 2 own accounts share the counterparty "
        "name (ambiguous)"
    ]


# ── The one-sided pass ────────────────────────────────────────────────────────


async def test_a_hidden_row_is_never_a_transfer_on_its_own(db_session: AsyncSession) -> None:
    """A row the reader hid is out of every figure: the one-sided pass neither flags it nor moves
    the hand-kept pot it names."""
    pot = _account("pot", IBAN_B, "Holiday pot", manual=True, balance=1000.0)
    await _accounts(db_session, _account("chk", IBAN_A, "Current account", kind="checking"), pot)
    hidden = await _row(db_session, "hidden", "chk", -100.0, cp_iban=IBAN_B, hidden=True)

    await match_internal_transfers(db_session)

    assert hidden.is_internal_transfer is False
    assert pot.balance == pytest.approx(1000.0, abs=MONEY_EPSILON)


async def test_a_payment_to_the_issuer_does_not_end_the_one_sided_pass(
    db_session: AsyncSession,
) -> None:
    """The one-sided pass passes over a payment to a card's issuer (#1553) and reads on: the
    transfer to the savings account after it is still flagged."""
    await _with_a_card(db_session, _account("sav", IBAN_B, "Savings account", kind="savings"))
    collection = await _collection(db_session, "a_collection", day=_D - timedelta(days=1))
    to_savings = await _row(db_session, "b_to_savings", "chk", -100.0, cp_iban=IBAN_B)

    await match_internal_transfers(db_session)

    assert (collection.is_internal_transfer, to_savings.is_internal_transfer) == (False, True)


async def test_a_hidden_block_holds_nothing_back(db_session: AsyncSession) -> None:
    """A row the reader marked as no transfer holds the one-sided pass back from its other leg.
    Once hidden, it is out of every figure and holds nothing back."""
    await _two_accounts(db_session)
    debit = await _row(db_session, "d", "chk", -100.0, cp_iban=IBAN_B)
    await _row(
        db_session, "no_transfer", "sav", 100.0, cp_iban=IBAN_A, override=True, hidden=True
    )

    await match_internal_transfers(db_session)

    assert (debit.is_internal_transfer, debit.matched_transfer_id) == (True, None)


async def test_a_block_is_the_same_amount_in_minor_units(
    db_session: AsyncSession,
) -> None:
    """A block is the debit's amount mirrored, in whole minor units as stored (#1849). The block of
    20.004 is 20.00, as the debit of 20.002 is, and holds it back. The block of 10.503 is 10.50 and
    the debit of 10.506 is 10.51: a cent apart as stored, so the debit is flagged. Until #1849 the
    block was looked for in three cents around the amount on floats, and both held back."""
    await _two_accounts(db_session)
    below = await _row(db_session, "below", "chk", -10.506, cp_iban=IBAN_B)
    await _row(db_session, "below_block", "sav", 10.503, cp_iban=IBAN_A, override=True)
    own = await _row(db_session, "own", "chk", -20.002, cp_iban=IBAN_B)
    await _row(db_session, "own_block", "sav", 20.004, cp_iban=IBAN_A, override=True)

    await match_internal_transfers(db_session)

    assert (below.is_internal_transfer, own.is_internal_transfer) == (True, False)


async def test_a_move_no_rate_converts_is_named_and_the_next_row_still_moves(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """Dollars into a euro pot with no dollar rate move nothing (#1574) and are not marked until a
    rate can move them (#1984), and the log names the pot and the row with their currencies. The
    euro transfer after it still moves the pot."""
    pot = _account("pot", IBAN_B, "Holiday pot", manual=True, balance=1000.0)
    await _accounts(
        db_session,
        _account("usd", IBAN_C, "Dollar account", kind="checking", currency="USD"),
        _account("chk", IBAN_A, "Current account", kind="checking"),
        pot,
    )
    dollars = await _row(
        db_session, "a_dollars", "usd", -100.0, day=_D - timedelta(days=1), cp_iban=IBAN_B,
        currency="USD",
    )
    euros = await _row(db_session, "b_euros", "chk", -50.0, cp_iban=IBAN_B)

    with caplog.at_level(logging.WARNING, logger=MATCHER):
        await match_internal_transfers(db_session)

    assert pot.balance == pytest.approx(1050.0, abs=MONEY_EPSILON)
    assert (dollars.moved_manual_account_id, euros.moved_manual_account_id) == (None, "pot")
    assert (dollars.is_internal_transfer, euros.is_internal_transfer) == (False, True)
    assert _said(caplog, logging.WARNING) == [
        "Transfer NOT marked yet (no exchange rate moves the manual balance): "
        "account=pot (EUR) txn=a_dollars (USD)"
    ]



async def test_a_pot_whose_balance_cannot_be_read_is_named_not_a_rate(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """A euro row into a euro pot needs no rate, but the pot's balance is no finite number: the row
    waits unmarked as it does for a rate (#1984), and the log says the balance is not readable,
    not that a rate is missing (#2154)."""
    pot = _account("pot", IBAN_B, "Holiday pot", manual=True, balance=1000.0)
    await _accounts(db_session, _account("chk", IBAN_A, "Current account", kind="checking"), pot)
    euros = await _row(db_session, "euros", "chk", -50.0, cp_iban=IBAN_B)
    pot.balance = math.nan

    with caplog.at_level(logging.WARNING, logger=MATCHER), db_session.no_autoflush:
        await match_internal_transfers(db_session)

    assert (euros.is_internal_transfer, euros.moved_manual_account_id) == (False, None)
    assert _said(caplog, logging.WARNING) == [
        "Transfer NOT marked yet (the balance is not readable): account=pot (EUR) txn=euros (EUR)"
    ]


async def test_a_pot_whose_currency_is_no_code_is_named_not_the_ecb(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """A pot whose currency is no ISO 4217 code is no currency the ECB leaves unquoted: the row is
    a transfer as for the dirham, the pot stays as stated, and the log says the account's currency
    is not readable (#2154)."""
    pot = _account("pot", IBAN_B, "Holiday pot", manual=True, balance=1000.0, currency="€")
    await _accounts(db_session, _account("chk", IBAN_A, "Current account", kind="checking"), pot)
    euros = await _row(db_session, "euros", "chk", -50.0, cp_iban=IBAN_B)

    with caplog.at_level(logging.WARNING, logger=MATCHER):
        await match_internal_transfers(db_session)

    assert pot.balance == pytest.approx(1000.0, abs=MONEY_EPSILON)
    assert (euros.is_internal_transfer, euros.moved_manual_account_id) == (True, None)
    assert _said(caplog, logging.WARNING) == [
        "Manual balance NOT moved (the account's currency is not readable): "
        "account=pot (€) txn=euros (EUR)"
    ]


async def test_a_converted_move_leaves_the_pot_in_whole_cents(db_session: AsyncSession) -> None:
    """100 dollars at the ECB's 1.096 to the euro are 91.2408... euros, and the euro pot of 1000
    reads 1091.24: in whole cents, as the steps that take a move back round it (#1574)."""
    pot = _account("pot", IBAN_B, "Holiday pot", manual=True, balance=1000.0)
    await _accounts(
        db_session, _account("usd", IBAN_C, "Dollar account", kind="checking", currency="USD"), pot
    )
    db_session.add(ExchangeRate(currency="USD", rate=1 / 1.096, quote="1.096", source="ecb"))
    await db_session.flush()
    await _row(db_session, "dollars", "usd", -100.0, cp_iban=IBAN_B, currency="USD")

    await match_internal_transfers(db_session)

    assert pot.balance == pytest.approx(1091.24, abs=1e-9)


async def test_a_repayment_that_would_put_a_loan_in_credit_is_named_and_the_next_still_moves(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """A repayment of 150 on a hand-kept loan of 100 would leave it in credit (#1574): the loan is
    not moved, and the log names the loan and the row. The repayment of 40 after it moves the
    loan to -60."""
    loan = _account("loan", IBAN_B, "Car loan", manual=True, kind="debt", balance=-100.0)
    await _accounts(db_session, _account("chk", IBAN_A, "Current account", kind="checking"), loan)
    too_much = await _row(
        db_session, "a_too_much", "chk", -150.0, day=_D - timedelta(days=1), cp_iban=IBAN_B
    )
    repayment = await _row(db_session, "b_repayment", "chk", -40.0, cp_iban=IBAN_B)

    with caplog.at_level(logging.INFO, logger=MATCHER):
        await match_internal_transfers(db_session)

    assert loan.balance == pytest.approx(-60.0, abs=MONEY_EPSILON)
    assert (too_much.moved_manual_account_id, repayment.moved_manual_account_id) == (None, "loan")
    assert _said_before_the_count(caplog) == [
        "Manual balance NOT moved (a hand-kept loan would end in credit): "
        "account=loan txn=a_too_much"
    ]


async def test_every_pot_move_is_counted_and_named(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """The pass counts the hand-kept balances it moved, one for each row, and names each move by
    the account and the row, never by the amount."""
    pot = _account("pot", IBAN_B, "Holiday pot", manual=True, balance=1000.0)
    await _accounts(db_session, _account("chk", IBAN_A, "Current account", kind="checking"), pot)
    await _row(db_session, "r1", "chk", -100.0, cp_iban=IBAN_B)
    await _row(db_session, "r2", "chk", -50.0, cp_iban=IBAN_B)

    with caplog.at_level(logging.DEBUG, logger=MATCHER):
        assert await match_internal_transfers(db_session) == 2

    assert pot.balance == pytest.approx(1150.0, abs=MONEY_EPSILON)
    assert sorted(_said(caplog, logging.DEBUG)) == [
        "Manual balance updated: account=pot txn=r1",
        "Manual balance updated: account=pot txn=r2",
    ]
    assert _said(caplog, logging.INFO) == [_count(one_sided=2, manual_balance_updates=2)]


# ── The funding pass's accounts (#1395, ADR-0036) ─────────────────────────────


async def test_a_payment_service_funds_no_other_services_purchase(
    db_session: AsyncSession,
) -> None:
    """Every account of the payment-service kind is off the funding side. A Tikkie paid to PayPal
    of a PayPal purchase's amount is not the money that paid for it; the bank's payment to PayPal
    beside it still funds the purchase of its own amount."""
    await _accounts(
        db_session,
        _account("chk", IBAN_A, "Current account", kind="checking"),
        _account("paypal", _PAYPAL_UID, "PayPal", kind=PAYMENT_SERVICE_KIND),
        _account("tikkie", _TIKKIE_UID, "Tikkie", kind=PAYMENT_SERVICE_KIND),
    )
    await _row(db_session, "pp_bike", "paypal", -12.5, cp_name="Corner Bike Shop")
    await _row(db_session, "pp_books", "paypal", -20.0, cp_name="Corner Bookshop")
    funding = await _row(
        db_session, "bank_funding", "chk", -20.0, day=_D + timedelta(days=1), cp_name=_PAYPAL
    )
    tikkie = await _row(
        db_session, "tikkie_row", "tikkie", -12.5, day=_D + timedelta(days=1), cp_name=_PAYPAL
    )

    await match_internal_transfers(db_session)

    assert funding.matched_transfer_id == "pp_books"
    assert (tikkie.is_internal_transfer, tikkie.matched_transfer_id) == (False, None)
