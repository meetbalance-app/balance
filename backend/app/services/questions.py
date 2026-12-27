"""The question screen and the strip above the dashboard (#1310, #1276): what Balance asks, in
what order, and how far along the reader is.

ONE QUESTION PER COUNTERPARTY, NOT PER ROW. Every row that waits — no category, or Uncategorized,
and not the reader's own — is grouped under its counterparty (`category_memory.question_key`), and
one answer files the whole group through the existing bulk path, which also teaches the memory, so
the next row of that party is filed without asking.

RANKED BY THE NUMBER OF ROWS, because that is what moves the share; the amount is shown and never
ranks (her answer of 23 September 2026). Certain and doubtful questions run together: separating
them would break the order the promise on the dashboard is computed from.

THE NUMBERS ARE COMPUTED, never copied. "Balance files 78 % on its own" is the share of rows with
a category right now; "20 more questions and it's 93 %" adds the rows the first twenty questions
cover; the closing sentence is measured after the round, so an "I don't know" makes it lower than
the promise and it says the lower number.

WHAT IS THE READER'S lives in the database (`reader_preferences`, one JSON value): the round, the
questions closed with "I don't know" or "Not a trip", and when the strip was put away. The
external model's answers are a cache beside the database (`model_answers.py`).
"""
from __future__ import annotations

import bisect
import hashlib
import heapq
import hmac
import json
import re
import sys
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from itertools import chain
from typing import Any, Final, NamedTuple

from sqlalchemy import and_, case, event, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import ORMExecuteState, Session

from app.core import region, write_stamp
from app.core.constants import CAT_INTERNAL, CAT_UNCATEGORIZED, PAYMENT_SERVICE_KIND
from app.core.money import Money, from_minor, to_minor
from app.core.timezone import now_utc, today_local
from app.models.account import Account
from app.models.categorization_governance import CategorizationDecision
from app.models.category import KIND_INCOME, Category
from app.models.reader_preference import ReaderPreference
from app.models.transaction import Transaction
from app.schemas.money import Ratio
from app.services import exact_figures, fx, model_answers, transaction_search
from app.services.categorization_governance import STAGE_FALLBACK
from app.services.category_memory import question_key
from app.services.merchant_lookup import strip_payment_metadata
from app.services.pseudonymise import is_business, pseudonymise

STATE_KEY: Final = "questions.state"
ROUND_SIZE: Final = 20
# A question "has impact" when one answer files more than one row; a single row is still asked
# about on the screen, but it does not count toward a promise.
IMPACT_ROWS: Final = 2
# No strip when the promise is less than two points above today's share: "3 more questions and
# it's 79 %" is not an offer (her answer, §2).
MIN_GAIN: Final = 0.02
PATTERN_MIN: Final = 3
TRIP_MIN: Final = 5
TRIP_GAP_DAYS: Final = 3
_LAND = re.compile(r"^(?P<city>.*?),\s*land:\s*(?P<country>[a-z]{2,3})\b", re.IGNORECASE)


def home_country_codes() -> tuple[str, str]:
    """The installation's country the way a bank writes it after "Land:" on a card payment — its
    alpha-3 (NLD) or its alpha-2 (NL). A payment there is at home, not a trip (#1799)."""
    return region.alpha3(), region.installation_country()


def _id_key() -> bytes:
    """The key question ids are made under: derived from SECRET_KEY, never SECRET_KEY itself."""
    from app.core.config import get_settings

    return hmac.new(get_settings().SECRET_KEY.encode(), b"balance.question-id", hashlib.sha256).digest()


def question_id(key: str) -> str:
    """The id a question travels under in a URL, the reader's state and the round.

    KEYED, BECAUSE THE KEY IS NOT PUBLIC (#1379): a counterparty key carries a name or an account
    number (`iban:NL…`), and an unkeyed hash of one is undone by hashing the candidates. Without the
    installation's SECRET_KEY the id says nothing. Rotating SECRET_KEY changes every id, so a question
    closed before a rotation is asked again."""
    return hmac.new(_id_key(), key.encode(), hashlib.sha256).hexdigest()[:32]


def legacy_question_id(key: str) -> str:
    """The id from before #1379, an unkeyed hash. Only ever read: to recognise a question closed, or
    a round started, under it."""
    return hashlib.sha1(key.encode()).hexdigest()[:16]  # noqa: S324 — read only, never issued again


def is_closed(key: str, closed: Iterable[str] | dict[str, Any]) -> bool:
    """Whether the reader closed the question of `key`, under its id or under the one from before #1379."""
    return question_id(key) in closed or legacy_question_id(key) in closed


def _rekey(state: dict[str, Any], keys: Iterable[str]) -> bool:
    """Rewrites every id from before #1379 that a key of this ledger maps to under its new id, in the
    closed questions and in the round. True when it changed something."""
    renames = {legacy_question_id(key): question_id(key) for key in keys}
    changed = False
    closed = state.get("closed") or {}
    for old in [qid for qid in closed if qid in renames]:
        closed[renames[old]] = closed.pop(old)
        changed = True
    round_state = state.get("round")
    if round_state and any(qid in renames for qid in round_state.get("ids", ())):
        round_state["ids"] = [renames.get(qid, qid) for qid in round_state["ids"]]
        changed = True
    return changed




async def load_state(db: AsyncSession, *, fresh: bool = False) -> dict[str, Any]:
    row = await db.get(ReaderPreference, STATE_KEY, populate_existing=fresh)
    try:
        state = json.loads(row.value) if row else {}
    except ValueError:
        state = {}
    return state if isinstance(state, dict) else {}


async def save_state(db: AsyncSession, state: dict[str, Any]) -> None:
    value = json.dumps(state, ensure_ascii=False)
    row = await db.get(ReaderPreference, STATE_KEY)
    if row is None:
        db.add(ReaderPreference(key=STATE_KEY, value=value))
    else:
        row.value = value
    await db.commit()




@dataclass
class _Group:
    key: str
    names: Counter[str] = field(default_factory=Counter)
    row_ids: list[str] = field(default_factory=list)
    # Each row's amount in its own currency (#1849); `unread` when one could not be read.
    amounts: list[Money] = field(default_factory=list)
    unread: bool = False
    ways: set[str] = field(default_factory=set)
    currencies: set[str] = field(default_factory=set)
    dates: list[date] = field(default_factory=list)
    guesses: Counter[str] = field(default_factory=Counter)
    stages: Counter[str] = field(default_factory=Counter)
    person: bool = False
    # (date, id, bank text, amount) of each row: the card shows the last three.
    payments: list[tuple[date, str, str, Money]] = field(default_factory=list)


def _amount(minor: int | None, value: object, currency: str | None, base: str) -> Money | None:
    """A row's amount in its currency (none: the base); None where it cannot be read (#1850)."""
    try:
        return exact_figures.stored(minor, value, (currency or base).upper())
    except ValueError:
        return None


def _magnitude(amount: Money) -> Money:
    return from_minor(abs(to_minor(amount)), amount.currency)


def _location(name: str | None) -> tuple[str, str] | None:
    """(city, country) of a card payment abroad, from the "… | CITY, Land: ESP" a bank writes."""
    if not name or " | " not in name:
        return None
    last = name.split(" | ")[-1].strip()
    match = _LAND.match(last)
    if not match:
        return None
    return match.group("city").strip().title(), match.group("country").upper()


def _display(name: str | None) -> str:
    stripped = strip_payment_metadata(name or "") or (name or "")
    return stripped.strip() or "—"


def _share(filed: int, total: int) -> float:
    return filed / total if total else 0.0


async def _counts(db: AsyncSession) -> tuple[int, int]:
    """(rows Balance was asked to file, rows it filed itself) over the live ledger.

    WHAT BALANCE DID ITSELF (#1338, the owner's ruling of 24 September 2026). A row the reader filed
    by hand, in the list or by answering a question here, is theirs, so it is in neither number, as in
    the Settings sentence. Filed means a real category: a row whose question was closed with "I don't
    know" stays unfiled and stays in the base.
    """
    live = Transaction.duplicate_of_id.is_(None)
    own = Transaction.is_manual_override.is_(False)
    total = await db.scalar(select(func.count()).select_from(Transaction).where(live, own)) or 0
    filed = (
        await db.scalar(
            select(func.count())
            .select_from(Transaction)
            .where(live, own, Transaction.category_id.is_not(None), Transaction.category_id != CAT_UNCATEGORIZED)
        )
        or 0
    )
    return int(total), int(filed)


def _pattern(group: _Group) -> dict[str, Any] | None:
    """A standing payment to a person: the same amount out in at least three different months."""
    if not group.person or group.unread or len(group.row_ids) < PATTERN_MIN:
        return None
    amounts = set(group.amounts)
    if len(amounts) != 1 or next(iter(amounts)).amount >= 0:
        return None
    months = {(d.year, d.month) for d in group.dates}
    if len(months) < PATTERN_MIN:
        return None
    today = today_local()
    last12 = []
    for back in range(11, -1, -1):
        y, m = today.year, today.month - back
        while m <= 0:
            y, m = y - 1, m + 12
        last12.append((y, m) in months)
    return {
        "months": last12,
        "since": min(group.dates).isoformat(),
        "count": len(group.row_ids),
        "amount": _magnitude(next(iter(amounts))),
    }


# A QUESTION OFFERS THREE CATEGORIES when anything knows the party (the designer's brief, option
# 1a). The model's proposal goes first, then the engine's held guess, then the categories the reader
# files most for money in the same direction and an amount of the same size, then the most filed in
# that direction, and last the live categories of the matching kind in board order. "The same size"
# is the same band below: the brief does not define it, and a band is compared with < only
# (ADR-0003).
#
# NOTHING KNOWN, NOTHING OFFERED (#1890): a fill from usage is not knowledge. When neither the model
# nor the engine names a category this question could take, it carries none and the screen opens the
# picker. The engine's fallback (Other income for money in) is the amount's sign: it names nothing.
_BANDS: Final = (10, 100, 1000, 10000)
_OFFERED: Final = 3


@dataclass
class _Usage:
    """What the reader files, counted once per build: per (money in?, band) and per direction."""

    by_band: dict[tuple[bool, int], Counter[str]] = field(default_factory=lambda: defaultdict(Counter))
    by_direction: dict[bool, Counter[str]] = field(default_factory=lambda: defaultdict(Counter))
    live: list[str] = field(default_factory=list)
    income: set[str] = field(default_factory=set)


async def _usage(db: AsyncSession) -> _Usage:
    usage = _Usage()
    # On the twin, each edge in its row's own minor units (#1852 PR3a), as `_band` reads a Money.
    exponent = transaction_search._exponent()
    unit = case(*((exponent == places, 10**places) for places in sorted({2, *transaction_search._EXPONENTS.values()})))
    size = func.abs(Transaction.amount_minor)
    band = case(*((size < edge * unit, i) for i, edge in enumerate(_BANDS)), else_=len(_BANDS))
    money_in = Transaction.amount_minor > 0
    rows = (
        await db.execute(
            select(Transaction.category_id, money_in, band, func.count())
            .where(
                Transaction.duplicate_of_id.is_(None),
                Transaction.is_internal_transfer.is_(False),
                Transaction.category_id.is_not(None),
                Transaction.category_id.not_in((CAT_UNCATEGORIZED, CAT_INTERNAL)),
                Transaction.amount_minor != 0,
            )
            .group_by(Transaction.category_id, money_in, band)
        )
    ).all()
    for cat, is_in, bucket, count in rows:
        usage.by_band[(bool(is_in), int(bucket))][cat] += int(count)
        usage.by_direction[bool(is_in)][cat] += int(count)
    for cid, kind in (
        await db.execute(
            select(Category.id, Category.kind)
            .where(Category.is_archived.is_(False), Category.id.not_in((CAT_UNCATEGORIZED, CAT_INTERNAL)))
            .order_by(Category.sort_order.is_(None), Category.sort_order, Category.name)
        )
    ).all():
        usage.live.append(cid)
        if kind == KIND_INCOME:
            usage.income.add(cid)
    return usage


def _direction(group: _Group, conversion: exact_figures.Conversion) -> str | None:
    """"in" when the rows together brought money in, else "out": the sign of their total, in the base
    across currencies; where that is withheld, the sign every row shares, and None when they differ."""
    codes = {amount.currency for amount in group.amounts}
    total = None
    if not group.unread:
        total = (
            exact_figures.add(group.amounts, codes.pop())
            if len(codes) == 1
            else fx.sum_to_base(group.amounts, *conversion)
        )
    if total is None:
        return next(iter(group.ways)) if len(group.ways) == 1 else None
    return "in" if total.amount > 0 else "out"


def _band(amount: Money) -> int:
    return bisect.bisect_right(_BANDS, abs(amount.amount))


def _candidates(
    group: _Group, answer: dict[str, Any] | None, usage: _Usage, direction: str | None
) -> tuple[list[str], bool, dict[str, Any]]:
    """(categories to offer, most likely first, three when the tree has them and none when nothing
    knows the party; certain, only when the model's own category leads them, as Enter files it; the reason)."""
    engine = [cid for cid, _n in group.guesses.most_common() if cid not in (CAT_UNCATEGORIZED, CAT_INTERNAL)]
    certain = False
    if answer and answer.get("category_id"):
        certain = answer.get("certainty") == "certain"
        first = [answer["category_id"], *answer.get("alternatives", []), *engine]
        reason: dict[str, Any] = {"source": "model", "text": answer.get("reason") or ""}
    else:
        first = engine
        stage = group.stages.most_common(1)[0][0] if group.stages else None
        reason = {"source": "engine", "kind": stage or "none"}
        if engine:
            reason["category_id"] = engine[0]
    money_in = direction == "in"
    sizes = sorted(group.amounts, key=lambda amount: abs(amount.amount))
    band = _band(sizes[len(sizes) // 2]) if sizes else 0
    live = set(usage.live)
    if not any(cid in live and (money_in or cid not in usage.income) for cid in first):
        return [], False, reason
    offered: list[str] = []
    for cid in chain(
        first,
        (c for c, _n in usage.by_band.get((money_in, band), Counter()).most_common()),
        (c for c, _n in usage.by_direction.get(money_in, Counter()).most_common()),
        (c for c in usage.live if (c in usage.income) == money_in),
        usage.live,
    ):
        # A payment out is never offered an income category: the engine's own rule.
        if cid in offered or cid not in live or (not money_in and cid in usage.income):
            continue
        offered.append(cid)
        if len(offered) == _OFFERED:
            break
    return offered, certain and offered[0] == first[0], reason


def waiting_conditions() -> list[Any]:
    """THE ONE DEFINITION OF A ROW THAT WAITS FOR THE READER (#1358).

    Settings counted "waiting" with one predicate and the question screen built its questions with
    another: internal rows and locked rows counted in Settings and were never asked, so the demo said
    "78 waiting" over an empty screen. And a row the reader typed by hand was created with the
    override and the lock set, so one they left in Uncategorised was never asked at all. Both now read
    this: not hidden, not an internal transfer, no category — and either not the reader's own filing,
    or a hand-typed row nobody has filed yet, or a row the reader only said is no transfer (#1742):
    the override on it is the transfer matcher's refusal, and without the lock its category is not
    the reader's.
    """
    typed_by_hand = Transaction.id.like("manual\\_%", escape="\\")
    return [
        Transaction.duplicate_of_id.is_(None),
        Transaction.is_internal_transfer.is_(False),
        or_(Transaction.category_id.is_(None), Transaction.category_id == CAT_UNCATEGORIZED),
        or_(
            and_(Transaction.is_manual_override.is_(False), Transaction.is_locked_by_user.is_(False)),
            typed_by_hand,
            and_(Transaction.is_manual_override.is_(True), Transaction.is_locked_by_user.is_(False)),
        ),
    ]


def tally(questions: list[dict[str, Any]], total: int, filed: int) -> dict[str, int]:
    """THE ONE COUNT OF WHAT WAITS (#1586): the pill, the bell and Settings all say a figure of this.

    They counted three things three ways (the pill questions as transactions, Settings a pass of its
    own). Now each surface reads one figure here, and its text names the unit:

    - `questions`, the open questions whose answer files more than one row: the bell's line, and the
      pill offers the first twenty of them as a round;
    - `waiting`, the transactions behind every open question: Settings' line (a trip files nothing,
      so it adds none);
    - `transactions` and `sorted_by_balance`, the rows Balance was asked to file and the rows it filed
      itself (`_counts`): the pill's share and Settings' sentence.

    A question closed with "I don't know" is in neither `questions` nor `waiting`, and its rows are
    not in `sorted_by_balance`: it is not asked again, and Balance did not file it.
    """
    return {
        "transactions": total,
        "sorted_by_balance": filed,
        "questions": len(_with_impact(questions)),
        "waiting": sum(q["rows"] for q in questions if q["kind"] != "trip"),
    }


async def open_tally(db: AsyncSession) -> dict[str, int]:
    """`tally` over the open questions, for Settings, which has no list of its own."""
    return tally(*await _open_questions(db))


# THE MATCHER'S RULE WITHOUT AN IBAN, LESS THE WORDS. A pair that fits
# `transfer_matcher._match_without_iban` on everything but the words ("payment", "transfer") is not
# linked: it is asked, once, with both rows on the card, and the answer links it through the
# reader's own manual link (`POST /transactions/{id}/transfer-partner`). Two candidates on one side
# ask nothing — that stays a guess. A pair between two other own accounts (#1873) asks "Is this a
# transfer from {from} to {to}?" with the two accounts' names (`on_card` false).


def _leg(row: Any, names: dict[str, str], amount: Money) -> dict[str, Any]:
    """One row of a card-repayment question: its account, its date, its amount and the bank's text."""
    return {
        "id": row.id,
        "account_id": row.account_id,
        "account_name": names[row.account_id],
        "booking_date": row.booking_date.isoformat(),
        "description": row.description or row.counterparty_name or "",
        "amount": amount,
        "currency": amount.currency,
    }


async def _card_payment_pairs(db: AsyncSession, base: str) -> list[dict[str, Any]]:
    """The pairs to ask about: the payment's and the card's row ids, the card's name, the amount and
    the currency, and both rows as the card shows them."""
    from app.core.config import get_settings
    from app.services.card_balance import CARD_KIND
    from app.services.same_booking import PENDING_STATUSES
    from app.services.transfer_matcher import (
        _IBAN_SHAPE,
        CARD_SETTLEMENT_WINDOW_DAYS,
        _normalize_iban,
        _same_currency,
        _says_transfer,
    )

    # The matcher's accounts: active, the reader's own, synced, no payment service, no IBAN.
    names: dict[str, str] = {}
    kinds: dict[str, str | None] = {}
    for account_id, iban, name, is_manual, kind in (
        await db.execute(
            select(Account.id, Account.iban, Account.name, Account.is_manual, Account.manual_account_kind).where(
                Account.is_active.is_(True), Account.is_own_account.is_(True)
            )
        )
    ).all():
        normalized = _normalize_iban(iban)
        if is_manual or kind == PAYMENT_SERVICE_KIND or (normalized is not None and _IBAN_SHAPE.fullmatch(normalized)):
            continue
        names[account_id], kinds[account_id] = name, kind
    if len(kinds) < 2:
        return []

    booked = func.coalesce(Transaction.raw_payload["status"].as_string(), "").not_in(sorted(PENDING_STATUSES))
    columns = (
        Transaction.id, Transaction.account_id, Transaction.amount_minor, Transaction.currency,
        Transaction.booking_date, Transaction.counterparty_name, Transaction.description,
    )
    unnamed = (
        Transaction.account_id.in_(kinds),
        Transaction.counterparty_iban.is_(None),
        Transaction.duplicate_of_id.is_(None),
        Transaction.matched_transfer_id.is_(None),
        Transaction.amount_minor.is_not(None),
        booked,
    )
    # The matcher's credit leg: unprocessed, or confirmed internal by the reader.
    credit_flag = or_(
        and_(Transaction.is_internal_transfer.is_(False), Transaction.is_manual_override.is_(False)),
        and_(Transaction.is_internal_transfer.is_(True), Transaction.is_manual_override.is_(True)),
    )
    credits: dict[int, list[Any]] = defaultdict(list)
    for row in (await db.execute(select(*columns).where(*unnamed, Transaction.amount_minor > 0, credit_flag))).all():
        credits[row.amount_minor].append(row)
    if not credits:
        return []
    # Result rows, read by the matcher's own tests of the words and the currency as its rows are.
    debits: list[Any] = [
        row
        for row in (
            await db.execute(
                select(*columns).where(
                    *unnamed,
                    Transaction.amount_minor < 0,
                    Transaction.is_internal_transfer.is_(False),
                    Transaction.is_manual_override.is_(False),
                )
            )
        ).all()
        if -row.amount_minor in credits
    ]

    window = get_settings().TRANSFER_MATCH_WINDOW_DAYS
    partners: dict[str, list[Any]] = {}
    claimed_by: Counter[str] = Counter()
    for debit in debits:
        found = [
            credit
            for credit in credits[-debit.amount_minor]
            if credit.account_id != debit.account_id
            and _same_currency(credit, debit)
            and abs((credit.booking_date - debit.booking_date).days)
            <= (CARD_SETTLEMENT_WINDOW_DAYS if kinds[credit.account_id] == CARD_KIND else window)
        ]
        partners[debit.id] = found
        claimed_by.update(credit.id for credit in found)

    pairs: list[dict[str, Any]] = []
    for debit in debits:
        found = partners[debit.id]
        if len(found) != 1 or claimed_by[found[0].id] != 1:
            continue
        credit = found[0]
        # Both rows in the bank's words is the matcher's own pair, linked at the next pass.
        if _says_transfer(debit) and _says_transfer(credit):
            continue
        paid = _amount(debit.amount_minor, None, debit.currency, base)
        received = _amount(credit.amount_minor, None, credit.currency, base)
        if paid is None or received is None:
            continue
        pairs.append({
            "debit": debit.id, "credit": credit.id, "card": names[credit.account_id], "amount": received,
            "currency": received.currency, "legs": [_leg(debit, names, paid), _leg(credit, names, received)],
            "on_card": kinds[credit.account_id] == CARD_KIND,
        })
    return pairs


async def build_questions(db: AsyncSession) -> list[dict[str, Any]]:
    """Every open question, ranked. Closed ones ("I don't know", "Not a trip") are left out."""
    state = await load_state(db, fresh=True)
    closed = set((state.get("closed") or {}).keys())
    seen: list[str] = []

    def asked_before(key: str) -> bool:
        seen.append(key)
        return is_closed(key, closed)

    conversion = await exact_figures.conversion(db)
    base = conversion.base
    card_payments = [
        (qid, pair)
        for pair in await _card_payment_pairs(db, base)
        if not asked_before(key := f"card_payment:{pair['debit']}:{pair['credit']}") and (qid := question_id(key))
    ]
    # A pair's rows are asked about once, on its own card; "No" gives them back to their party's.
    on_a_card = {pair[leg] for _qid, pair in card_payments for leg in ("debit", "credit")}
    waiting = (
        await db.execute(
            select(
                Transaction.id,
                Transaction.counterparty_iban,
                Transaction.counterparty_name,
                Transaction.description,
                Transaction.amount_minor,
                Transaction.currency,
                Transaction.booking_date,
            ).where(*waiting_conditions())
        )
    ).all()
    guesses: dict[str, tuple[str | None, str]] = {}
    ids = [r.id for r in waiting]
    for start in range(0, len(ids), 500):
        chunk = ids[start : start + 500]
        for tx_id, cat, stage in (
            await db.execute(
                select(
                    CategorizationDecision.transaction_id,
                    CategorizationDecision.chosen_category_id,
                    CategorizationDecision.stage_name,
                ).where(CategorizationDecision.transaction_id.in_(chunk))
            )
        ).all():
            guesses[tx_id] = (cat, stage)

    groups: dict[str, _Group] = {}
    for row in waiting:
        if row.id in on_a_card:
            continue
        key = question_key(row.counterparty_iban, row.counterparty_name, row.description) or f"row:{row.id}"
        group = groups.setdefault(key, _Group(key=key))
        name = _display(row.counterparty_name)
        group.names[name] += 1
        group.row_ids.append(row.id)
        amount = _amount(row.amount_minor, None, row.currency, base)
        group.currencies.add(amount.currency if amount is not None else (row.currency or base).upper())
        if amount is None:
            # No twin, no sign (#1852 PR3a): it may go either way, so its group claims neither.
            group.unread = True
            group.ways.update(("in", "out"))
        else:
            group.amounts.append(amount)
            group.ways.add("in" if amount.amount > 0 else "out")
        if row.booking_date:
            group.dates.append(row.booking_date)
            if amount is not None:
                group.payments.append((row.booking_date, row.id, row.description or "", amount))
        cat, stage = guesses.get(row.id, (None, ""))
        if cat:
            # The engine's last step files by the sign of the amount (Other income for money in),
            # not by anything it knows of the party: no guess, or an unknown payer got chips (#1890).
            if stage != STAGE_FALLBACK:
                group.guesses[cat] += 1
            group.stages[stage] += 1
        # A coded name in a business's line ("Makelaar M. Klap") is not a person to pay a standing
        # amount to; this asks about the whole line, where the pseudonymiser decides each name.
        group.person = group.person or (pseudonymise(name, "")[1] > 0 and not is_business(name))

    from app.core.config import get_settings

    answers = model_answers.load_answers() if get_settings().CATEGORY_PROPOSALS_ENABLED else {}
    usage = await _usage(db)
    questions: list[dict[str, Any]] = []
    for key, group in groups.items():
        if asked_before(key):
            continue
        direction = _direction(group, conversion)
        candidates, certain, reason = _candidates(group, answers.get(key), usage, direction)
        currency = next(iter(group.currencies)) if len(group.currencies) == 1 else None
        whole = currency is not None and not group.unread
        sizes = sorted((_magnitude(a) for a in group.amounts), key=to_minor)
        total = exact_figures.add(group.amounts, currency) if whole and currency is not None else None
        pattern = _pattern(group)
        questions.append(
            {
                "id": question_id(key),
                "kind": "pattern" if pattern else "category",
                "party": group.names.most_common(1)[0][0],
                "rows": len(group.row_ids),
                "row_ids": group.row_ids,
                "amount_total": None if total is None else _magnitude(total),
                "amount_min": sizes[0] if whole and len(sizes) > 1 else None,
                "amount_max": sizes[-1] if whole and len(sizes) > 1 else None,
                "currency": currency,
                "certain": certain,
                "candidates": candidates,
                "reason": reason,
                "pattern": pattern,
                "trip": None,
                "direction": direction,
                "recent": [
                    {"id": tx_id, "booking_date": day.isoformat(), "description": text, "amount": amount,
                     "currency": amount.currency}
                    for day, tx_id, text, amount in heapq.nlargest(3, group.payments, key=lambda p: (p[0], p[1]))
                ],
            }
        )
    for qid, pair in card_payments:
        questions.append(
            {
                "id": qid,
                "kind": "card_payment",
                "party": pair["card"],
                "rows": 2,
                "row_ids": [pair["debit"], pair["credit"]],
                "amount_total": pair["amount"],
                "amount_min": None,
                "amount_max": None,
                "currency": pair["currency"],
                "certain": False,
                "candidates": [],
                "reason": {"source": "engine", "kind": "card_payment"},
                "pattern": None,
                "trip": None,
                "direction": "out",
                "recent": [],
                "legs": pair["legs"],
                "on_card": pair["on_card"],
            }
        )
    questions.extend(await _trips(db, asked_before, base))
    questions.sort(key=lambda q: (-q["rows"], _by_amount(q), q["id"]))
    if _rekey(state, seen) and not (db.new or db.dirty or db.deleted or db.info.get(_WROTE)):
        await save_state(db, state)
    return questions


def _by_amount(question: dict[str, Any]) -> Decimal:
    """Within the same rows, the largest total first; a question without one after them."""
    total: Money | None = question["amount_total"]
    return Decimal(0) if total is None else -total.amount


async def _trips(db: AsyncSession, asked_before: Callable[[str], bool], base: str) -> list[dict[str, Any]]:
    """Card payments abroad, close together in time: a trip to offer as a label, never a category."""
    rows = (
        await db.execute(
            select(Transaction.id, Transaction.counterparty_name, Transaction.amount_minor,
                   Transaction.currency, Transaction.booking_date, Transaction.tags).where(
                Transaction.duplicate_of_id.is_(None),
                Transaction.is_internal_transfer.is_(False),
                Transaction.counterparty_name.like("%Land:%"),
            )
        )
    ).all()
    by_country: dict[str, list[tuple[date, str, str, Money | None, str]]] = defaultdict(list)
    for tx_id, name, minor, currency, booked, tags in rows:
        loc = _location(name)
        if not loc or loc[1] in home_country_codes() or not booked or tags:
            continue
        amount = _amount(minor, None, currency, base)
        code = amount.currency if amount is not None else (currency or base).upper()
        by_country[loc[1]].append((booked, tx_id, loc[0], amount, code))
    trips: list[dict[str, Any]] = []
    for country, items in by_country.items():
        items.sort(key=lambda item: (item[0], item[1]))
        cluster: list[tuple[date, str, str, Money | None, str]] = []
        for item in [*items, None]:
            if item is not None and (not cluster or item[0] - cluster[-1][0] <= timedelta(days=TRIP_GAP_DAYS)):
                cluster.append(item)
                continue
            if len(cluster) >= TRIP_MIN:
                start, end = cluster[0][0], cluster[-1][0]
                key = f"trip:{country}:{start.isoformat()}"
                if not asked_before(key):
                    currencies = {c[4] for c in cluster}
                    read = [c[3] for c in cluster if c[3] is not None]
                    whole = len(currencies) == 1 and len(read) == len(cluster)
                    total = exact_figures.add(read, read[0].currency) if whole else None
                    trips.append(
                        {
                            "id": question_id(key),
                            "kind": "trip",
                            "party": Counter(c[2] for c in cluster).most_common(1)[0][0],
                            "rows": len(cluster),
                            "row_ids": [c[1] for c in cluster],
                            "amount_total": None if total is None else _magnitude(total),
                            "amount_min": None,
                            "amount_max": None,
                            "currency": next(iter(currencies)) if len(currencies) == 1 else None,
                            "certain": False,
                            "candidates": [],
                            "reason": {"source": "engine", "kind": "trip"},
                            "pattern": None,
                            "trip": {"country": country, "start": start.isoformat(), "end": end.isoformat()},
                            "direction": "out",
                            "recent": [],
                        }
                    )
            cluster = [item] if item is not None else []
    return trips


# THE STRIP AND THE SCREEN READ A MEMO, not the whole ledger: the strip is read on every dashboard
# load and after every answer, too often to work every question out from scratch each time.
#
# A NEW VERSION AT EVERY COMMIT THAT WROTE WHAT THE QUESTIONS ARE MADE OF: the rows, the engine's
# decisions, the categories and accounts they hang on (a delete cascades inside SQLite, past the
# rows), and the reader's state with the closed questions. The version is counted AFTER the commit
# and read BEFORE the rows, so a read that overlaps a commit files what it found under the old
# version, which the next read no longer asks for. The strip read straight after an answer or an
# "I don't know" is worked out again.
#
# WHAT THIS VERSION DOES NOT SEE — a write from another process (a maintenance script, a second
# worker if the service ever ran one), a write past the session — moves the database's write stamp
# (`core/write_stamp`), which the memo is filed under as well; its ten minutes count only where
# the stamp cannot watch the database (#2827, F2). A session with a
# ledger write it has not committed reads rows the next request may never see: it neither reads
# the memo nor fills it.

_MEMO_SECONDS: Final = 600.0
# Off under pytest, like the rates memo in `fx`: the suite's per-test reset stays authoritative. The
# tests of the memo switch it on.
_MEMO_ENABLED = "pytest" not in sys.modules
_LEDGER_TABLES: Final = frozenset(
    {"transactions", "categorization_decisions", "categories", "accounts", "reader_preferences"}
)
_WROTE: Final = "questions.wrote_ledger"
_WRITE_VERB = re.compile(r"\b(?:insert|update|delete|replace)\b", re.IGNORECASE)
_LEDGER_NAME = re.compile(r"\b(?:" + "|".join(sorted(_LEDGER_TABLES)) + r")\b", re.IGNORECASE)
_ledger_version = 0


class _Memo(NamedTuple):
    key: tuple[Any, ...]
    until_seconds: float
    questions: list[dict[str, Any]]
    total: int
    filed: int


_memo: _Memo | None = None


def _touches_ledger(objects: Iterable[object]) -> bool:
    return any(getattr(obj, "__tablename__", None) in _LEDGER_TABLES for obj in objects)


@event.listens_for(Session, "after_flush")
def _note_flush(session: Session, _context: Any) -> None:
    if _touches_ledger(chain(session.new, session.dirty, session.deleted)):
        session.info[_WROTE] = True


@event.listens_for(Session, "do_orm_execute")
def _note_statement(state: ORMExecuteState) -> None:
    """An INSERT, UPDATE or DELETE past the unit of work. Raw SQL is read for its verb and its
    table; a statement of a shape this cannot read counts as a write."""
    if state.is_select:
        return
    table = getattr(state.statement, "table", None)
    raw = getattr(state.statement, "text", None)
    if table is not None:
        wrote = getattr(table, "name", None) in _LEDGER_TABLES
    elif isinstance(raw, str):
        wrote = bool(_WRITE_VERB.search(raw) and _LEDGER_NAME.search(raw))
    else:
        wrote = True
    if wrote:
        state.session.info[_WROTE] = True


@event.listens_for(Session, "after_commit")
def _next_version(session: Session) -> None:
    global _ledger_version
    if session.info.pop(_WROTE, False):
        _ledger_version += 1


def ledger_version(db: AsyncSession) -> int | None:
    """The version a memo is filed under, here and beside it (#1597: the category proposals'
    preview, the copilot brief's typical month). None while the session holds a ledger write it has
    not committed: it reads rows the next request may never see, so it neither reads a memo nor
    fills one."""
    if db.info.get(_WROTE) or _touches_ledger(chain(db.new, db.dirty, db.deleted)):
        return None
    return _ledger_version


async def _open_questions(db: AsyncSession) -> tuple[list[dict[str, Any]], int, int]:
    """`build_questions` and `_counts`, worked out once per ledger version. The list is the caller's
    to sort; the questions in it are shared, and nothing changes them."""
    global _memo
    from app.core.config import get_settings

    enabled = get_settings().CATEGORY_PROPOSALS_ENABLED
    version = ledger_version(db)
    stamp = await write_stamp.memo_stamp(db)
    key = (version, stamp, today_local(), enabled, model_answers.load_answers() if enabled else None)
    usable = _MEMO_ENABLED and version is not None and stamp != write_stamp.PENDING
    memo = _memo
    # Under a stamp the memo is good until the next write, however long the reader was away; only a
    # database the stamp cannot watch keeps the ten minutes (#2827, F2).
    if usable and memo is not None and memo[0] == key and (stamp is not None or time.monotonic() < memo[1]):
        return list(memo[2]), memo[3], memo[4]
    questions = await build_questions(db)
    total, filed = await _counts(db)
    if usable:
        _memo = _Memo(key, time.monotonic() + _MEMO_SECONDS, questions, total, filed)
    return list(questions), total, filed


async def fill_memo(db: AsyncSession) -> None:
    """The memo `_open_questions` files, worked out before a reader asks (`first_screen_memos`)."""
    if _MEMO_ENABLED:
        await _open_questions(db)


def _with_impact(questions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [q for q in questions if q["rows"] >= IMPACT_ROWS]


def _promise(questions: list[dict[str, Any]], total: int, filed: int) -> tuple[list[dict[str, Any]], Ratio]:
    """The first twenty questions with impact, and the share once they are answered. A trip files
    nothing, so it moves nothing — the promise counts only what an answer actually files.

    An answer files BY HAND (#1338), so the rows it covers leave the base rather than joining what
    Balance filed: the promise is Balance's share of what is left for it."""
    first = _with_impact(questions)[:ROUND_SIZE]
    covered = sum(q["rows"] for q in first if q["kind"] != "trip")
    return first, _share(filed, total - covered)


async def _settle_round(
    db: AsyncSession, state: dict[str, Any], open_ids: set[str], share: float
) -> list[str]:
    """The round's resolved questions; when that is all of them, the round is finished NOW and the
    share at this moment is its measured result — whichever surface noticed first."""
    round_state = state["round"]
    resolved = [qid for qid in round_state["ids"] if qid not in open_ids]
    if len(resolved) == len(round_state["ids"]) and not round_state.get("finished_at"):
        round_state["finished_at"] = now_utc().isoformat()
        round_state["final_share"] = share
        state["round"] = round_state
        await save_state(db, state)
    return resolved


async def overview(db: AsyncSession) -> dict[str, Any]:
    """Everything the question screen draws: the share now, the round, and the ranked questions."""
    state = await load_state(db)
    questions, total, filed = await _open_questions(db)
    share = _share(filed, total)
    open_ids = {q["id"] for q in questions}
    round_state = state.get("round")
    if round_state:
        resolved = await _settle_round(db, state, open_ids, share)
        round_view = {
            "size": len(round_state["ids"]),
            "answered": len(resolved),
            "start_share": round_state["start_share"],
            "goal_share": round_state["goal_share"],
            "finished": bool(round_state.get("finished_at")),
            "ids": round_state["ids"],
        }
    else:
        round_view = None
    # The round's own questions first, in their order; the rest after, ranked.
    order = {qid: i for i, qid in enumerate(round_state["ids"])} if round_state else {}
    questions.sort(key=lambda q: (order.get(q["id"], len(order)), -q["rows"], _by_amount(q), q["id"]))
    remaining = [q for q in _with_impact(questions) if q["id"] not in order]
    # THE SINGLE PAYMENTS (the owner's decision of 25 September 2026: no bulk modal, and the screen
    # reaches every row that waits): the open questions whose answer files one row, ranked last.
    # The list stops at 200 and refills as they are answered; this counts all.
    single = sum(1 for q in questions if q["rows"] < IMPACT_ROWS)
    return {
        "share": share,
        "total_rows": total,
        "round": round_view,
        "questions": questions[:200],
        "remaining_with_impact": len(remaining),
        "remaining_single": single,
    }


async def start_round(db: AsyncSession) -> dict[str, Any]:
    """Snapshot the first twenty questions with impact and the promise that goes with them."""
    state = await load_state(db)
    questions, total, filed = await _open_questions(db)
    first, goal = _promise(questions, total, filed)
    state["round"] = {
        "ids": [q["id"] for q in first],
        "started_at": now_utc().isoformat(),
        "start_share": _share(filed, total),
        "goal_share": goal,
        "finished_at": None,
        "done_seen": False,
    }
    state.pop("strip_dismissed", None)
    await save_state(db, state)
    return await overview(db)


async def strip(db: AsyncSession) -> dict[str, Any]:
    """What the questions pill draws from, in one of its three states — or none."""
    state = await load_state(db)
    questions, total, filed = await _open_questions(db)
    # The pill and the bell count from the tally Settings reads too (#1586).
    counts = tally(questions, total, filed)
    share = _share(counts["sorted_by_balance"], counts["transactions"])
    open_ids = {q["id"] for q in questions}
    impact = counts["questions"]
    round_state = state.get("round")
    if round_state:
        resolved = await _settle_round(db, state, open_ids, share)
        if round_state.get("finished_at"):
            if not round_state.get("done_seen"):
                final = round_state.get("final_share", share)
                return {"state": "done", "share": final, "goal": round_state["goal_share"], "questions": 0,
                        "open_with_impact": impact}
        else:
            return {"state": "resume", "share": share, "goal": round_state["goal_share"],
                    "questions": len(round_state["ids"]) - len(resolved), "open_with_impact": impact}
    first, goal = _promise(questions, total, filed)
    if not first or goal - share < MIN_GAIN:
        return {"state": "none", "share": share, "goal": goal, "questions": 0, "open_with_impact": impact}
    # The round the pill offers is the first twenty of the questions the bell counts.
    return {"state": "begin", "share": share, "goal": goal, "questions": min(ROUND_SIZE, impact),
            "open_with_impact": impact}


async def strip_seen(db: AsyncSession) -> None:
    """A finished round was noticed; the next read offers the next round when there is one. The pill
    has no closing line, so there is no full stop for an immediate offer to undo."""
    state = await load_state(db)
    round_state = state.get("round")
    if round_state and round_state.get("finished_at"):
        round_state["done_seen"] = True
        state["round"] = round_state
        # A "Later" from before the pill is not a wish the reader can still see or take back.
        state.pop("strip_dismissed", None)
        await save_state(db, state)


async def close(db: AsyncSession, qid: str, kind: str) -> bool:
    """"I don't know" / "Not a trip": the question does not come back. False when unknown.

    Stored under the question's id — a hash of the counterparty key or the trip's own key — which
    is exactly what `build_questions` filters on, so a close holds across syncs."""
    if not any(q["id"] == qid for q in (await _open_questions(db))[0]):
        return False
    state = await load_state(db)
    state.setdefault("closed", {})[qid] = {"at": now_utc().isoformat(), "kind": kind}
    await save_state(db, state)
    return True


async def reopen(db: AsyncSession, qid: str) -> bool:
    """Undo of a close — the five-second "Undo" after "I don't know"."""
    state = await load_state(db)
    closed = state.get("closed") or {}
    if qid not in closed:
        return False
    del closed[qid]
    state["closed"] = closed
    await save_state(db, state)
    return True
