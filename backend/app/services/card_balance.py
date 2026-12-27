"""What a stored card balance means, and the refusal when the wire never said.

TWO RULES THAT MUST NOT DRIFT, WHICH IS WHY THEY ARE ONE FILE. The WRITER decides what a number in
``accounts.balance`` means for a card; the READER decides which stored number it may not add up.
Put them in different modules and they drift, and the failure that drift produces is the worst one
available on this path: a debt counted as an asset, by a reader that trusted a writer who had
never established the sign.

THE SPEC (owner, issue #410):

  1. a ``credit_debit_indicator`` is present  -> it is AUTHORITATIVE;
  2. no indicator and the amount is negative  -> that IS the outstanding amount;
  3. no indicator and the amount is POSITIVE **on a card** -> ambiguous, so REFUSE the balance
     rather than guess.

Case 3 is where a guess is worst, and it is not hypothetical arithmetic: € 250 owed, folded in as
€ 250 held, moves net worth by € 500 in the wrong direction.

WHERE THE REFUSAL PHYSICALLY LIVES, AND WHY IT IS NOT IN THE COLUMN. The intended shape was the one
``fx`` already uses — yield ``NaN`` so the figure is withheld rather than estimated
(:mod:`app.services.fx`, gated by ``scripts/check_nan_absorbers.py``). MEASURED: a ``NaN`` cannot be
stored. SQLite writes a ``NaN`` REAL as NULL, and ``accounts.balance`` is ``nullable=False``::

    >>> c.execute("CREATE TABLE t (bal REAL NOT NULL DEFAULT 0.0)")
    >>> c.execute("INSERT INTO t (bal) VALUES (?)", (float("nan"),))
    IntegrityError: NOT NULL constraint failed: t.bal

So the refusal cannot be a persisted value, and a nullable column was ruled out for its own reasons
(a migration, plus ~16 backend and ~35 frontend read sites learning to tolerate ``None`` — checks
that enforce nothing). What IS persisted is the EVIDENCE: the provider's own figure, verbatim,
exactly as before. The refusal is then applied at every fold, keyed on the one fact the column can
carry — *a positive balance on a SYNCED card is a number whose sign nobody established*.

THE COST, WRITTEN DOWN SO IT IS A DECISION AND NOT A BUG. A card that is genuinely IN CREDIT (you
overpaid the issuer) is withheld too, because a stored ``+250`` cannot be told apart from an
unestablished sign. That is the conservative direction — a figure withheld rather than a debt
displayed as money — and it is the one place where a nullable column would actually buy something.
It is also barely reachable: Enable Banking's documented balance object has six fields and no
indicator of any kind (``docs/enable-banking-api.md``, ``GET /accounts/{id}/balances``), so rule 1
cannot fire from ``/balances`` today, which leaves no route to a *verified* positive card balance.

A MANUAL card is never withheld. The ambiguity being refused here is the wire's; a human who typed
the number is the authority on what it meant.

AND THAT SENTENCE IS A CLAIM ABOUT THE WRITERS, WHICH IS WHERE IT IS KEPT TRUE (#594). It held only
for as long as every writer of a hand-kept card's balance was a person. It was not: the one-sided
pass in ``transfer_matcher`` resolved each monthly repayment to the card and added the amount to
this column, so twelve € 2 500 settlements became a € 30 000 asset and net worth grew by exactly
what had been paid off — measured, with ZERO transactions on the card and no alert anywhere.

The repair is in that pass, not in the predicate below: it does not touch a card's balance at all,
and ``test_manual_card_repayments`` is what stops the writer coming back. Keying this refusal on
``balance_source`` instead was measured and REJECTED — NULL has to mean "counted" for a hand-kept
card (an upgrade must not blank an install's net worth) and "withheld" for a synced one (rule 3
above), and one source test cannot mean both. So nothing here changed, and no verdict moved.

EXACT BESIDE FLOAT (#1849, ADR-0045). Each rule has two spellings until every caller is converted.
The float ones (`balance_from_wire`, `is_unverified`) take the `Float` column and stay, unchanged,
for the sync, which ADR-0003 still governs until #1852; they hold no currency, so they keep the
half-cent tolerance a float residue needs. The exact ones take what a converted path reads:
`is_unverified_minor` and `measured_money` the `balance_minor` twin #1847's triggers write (whole
minor units of the account's currency, so a settled card's residue is 0 and a sign needs no
tolerance), `balance_from_wire_money` a `Money`. `account_balances` and `net_worth` call the exact
ones. `test_card_balance_parity.py` holds the two spellings to each other, verdict for verdict.
"""

from __future__ import annotations

import logging
import math

from app.core.constants import MONEY_EPSILON
from app.core.money import Money, from_minor, to_minor

logger = logging.getLogger(__name__)

CARD_KIND = "card"
# A loan or mortgage account (#1021). Stored the way a card is: an outstanding amount NEGATIVE, so
# the same sign rule below applies — a positive stand on a synced debt account is a sign the wire
# never established, not money the reader has.
DEBT_KIND = "debt"

# The `balance_source` the one-sided transfer pass writes on a hand-kept account it topped up
# (#594). Named here rather than in `transfer_matcher` because this module owns the vocabulary —
# the set below is the only place that decides what a source MEANS, and a value spelled at its
# writer drifts from the reader that has to recognise it.
TRANSFERS = "transfers"

# A `balance_source` this code may add up (#412). NULL is IN the set on purpose: it means the row
# predates the column, and an upgrade must not blank an install's net worth. Everything NOT in the
# set is withheld, so a later 'stale' or 'estimated' is refused the day it is first written rather
# than silently summed until somebody notices the total drifted.
#
# `transfers` IS IN THE SET, AND MEASURING THAT WAS THE WHOLE DECISION (#594). The one-sided pass
# tops up a hand-kept savings, current or broker account from the bank — that is what it exists
# for — and it used to leave `balance_source` saying `user` about a number no human typed. Now it
# says what it did. Adding the value WITHOUT adding it here would have withheld every hand-kept
# account that pass has ever touched, and net worth with them: the ordinary install, answered with
# an em-dash. So the honesty is free of charge, deliberately, and
# `test_a_balance_the_matcher_stated_is_still_a_figure_totals_may_use` fails if it is taken out.
COUNTABLE_BALANCE_SOURCES = frozenset({None, "provider", "transactions", "user", TRANSFERS})
ABSENT = "absent"


def balance_from_wire(amount: float, indicator: str | None) -> float:
    """The value to STORE for a balance just read off the provider.

    The indicator is authoritative WHENEVER IT IS PRESENT, on any kind of account — that is what
    "authoritative" means, and it is the same rule the transaction path has always applied
    (``sync_service``: ``DBIT`` -> ``-abs``, ``CRDT`` -> ``abs``, regardless of the sign the
    provider happened to send). Without one the amount is stored verbatim, which is the behaviour
    every existing account already has: this function is a no-op for all of them.

    It cannot express case 3. Refusing there means refusing to TRANSFORM — the provider's figure is
    kept as the evidence it is, and :func:`is_unverified` is what stops a reader adding it up.

    MEASURED: no source this app reads carries an indicator on a BALANCE today. Enable Banking's
    documented balance object has six fields and none of them is directional; ``/details`` returns
    a flat scalar or the same indicator-less shape; and a transaction's own indicator describes the
    transaction AMOUNT, not the account position, so it must never be borrowed for the running
    balance. The branch is kept anyway, because ``get_balances`` is an untyped passthrough of
    whatever the bank sent and the documented schema is a curated subset — an indicator that does
    arrive should be obeyed, not dropped in silence. Until one does, this reads exactly like the
    verbatim assignment it replaces.
    """
    sign = _indicated_sign(indicator)
    return amount if sign is None else sign * abs(amount)


def balance_from_wire_money(amount: Money, indicator: str | None) -> Money:
    """:func:`balance_from_wire` on an exact amount (#1849): the same rule, in whole minor units."""
    sign = _indicated_sign(indicator)
    return amount if sign is None else from_minor(sign * abs(to_minor(amount)), amount.currency)


def _indicated_sign(indicator: str | None) -> int | None:
    """The sign a credit/debit indicator states (``DBIT`` -1, ``CRDT`` +1), None without one."""
    code = (indicator or "").strip().upper()
    if code == "DBIT":
        return -1
    if code == "CRDT":
        return 1
    return None


def is_unverified(balance: float, kind: str | None, *, is_manual: bool, source: str | None) -> bool:
    """True when a stored balance is not a figure anyone may add up.

    TWO REFUSALS NOW, AND ONLY ONE OF THEM IS ABOUT CARDS. ``source`` is the account's
    ``balance_source`` (#412): when nothing measured the balance, the column still holds a value
    because it is ``nullable=False``, and that value is a placeholder rather than a figure. It is
    refused here for the same reason an unestablished card sign is — the alternative is a number
    that looks exactly as confident as a correct one. ``source`` is keyword-only and REQUIRED so
    that every existing call site is a hard error until it passes the new fact; missing one is not
    unlikely, it is not compilable. (The module name is now too narrow. Renaming it belongs in a
    change that is not also carrying a migration.)

    WHAT THIS DOES NOT BUY. The placeholder ``0.0`` still sits in the column, so ``AccountRead``,
    the reconcile endpoint and the data export all still hand a reader that literal zero. This buys
    "no reader SUMS it", not "no reader SEES it"; only a nullable column buys the second, and that
    was weighed and declined above.

    Read as a sentence: on a card the sync typed itself, a positive balance is the shape case 3
    leaves behind, because rule 2 stores an outstanding amount NEGATIVE and rule 1 never fires on
    a balance Enable Banking sends. Compared against ``MONEY_EPSILON`` rather than ``0.0`` because
    money is ``Float`` (ADR-0003) and a settled card sits at a rounding residue, not at zero.

    THE SYNC'S PREDICATE: the per-account balance snapshots it WRITES skip the row, because a
    ``NaN`` reaching a ``nullable=False`` column fails at COMMIT and takes the whole sync
    transaction with it. Read paths take :func:`measured_money`, whose ``None`` withholds a total.
    """
    if source not in COUNTABLE_BALANCE_SOURCES:
        return True
    if not math.isfinite(balance):
        # REACHABLE, and measured: SQLite stores a ``NaN`` as NULL (so the NOT NULL constraint
        # rejects it) but stores an ``inf`` happily. An infinite balance is not a measurement on
        # any kind of account, so it is refused here rather than summed into a headline figure.
        return True
    return kind in (CARD_KIND, DEBT_KIND) and not is_manual and balance > MONEY_EPSILON


def is_unverified_minor(
    balance_minor: int | None, kind: str | None, *, is_manual: bool, source: str | None
) -> bool:
    """:func:`is_unverified` on the exact balance: the ``balance_minor`` twin (#1847), whole minor
    units of the account's currency (#1849).

    The same two refusals. A NULL twin is a float the trigger could not make a whole minor amount
    of — an infinity, or a figure past what a double holds exactly — which is no measurement on any
    kind of account, as an infinite float is not. The sign needs no tolerance: the twin is an
    integer, and a settled card's float residue is a twin of 0, so a positive twin is a positive
    balance.
    """
    if source not in COUNTABLE_BALANCE_SOURCES or balance_minor is None:
        return True
    return kind in (CARD_KIND, DEBT_KIND) and not is_manual and balance_minor > 0


def measured_money(
    balance_minor: int | None,
    currency: str,
    kind: str | None,
    *,
    is_manual: bool,
    source: str | None,
) -> Money | None:
    """The stored balance as a figure someone may sum: the ``balance_minor`` twin as `Money` of
    ``currency`` (the account's, a code in capitals), ``None`` when it was never established (#1849).

    `fx.sum_to_base` cannot take ``None``, so the caller withholds the figure the account is in,
    and every figure it does not touch keeps its value.
    """
    if balance_minor is None or is_unverified_minor(
        balance_minor, kind, is_manual=is_manual, source=source
    ):
        return None
    return from_minor(balance_minor, currency)


def warn_sign_unestablished(account_uid: str) -> None:
    """Name the account once, for the operator, before any response reaches a reader.

    The amount is deliberately absent: this line says WHICH account cannot be stated, never what it
    holds (CLAUDE.md — never log financial data). ``uid`` is the provider's opaque identifier, the
    same key the sync's other account-level warnings use.
    """
    logger.warning(
        "Card balance arrived positive with no credit/debit indicator for account uid=%s — its "
        "sign cannot be established, so figures containing it are withheld rather than guessed.",
        account_uid,
    )
