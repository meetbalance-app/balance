"""Which of the engine's answers Balance files on its own, and which it turns into a question.

THE CUT (#1310, #1314). The engine computes an answer for every row, and the categorisation gate
measures that answer and what this module lets it file (#1319). A row is filed on its own only when
the pair that decided it — the stage, and the bank's own code beside it — did not measure below 98 %
right, and the external model (when the reader switched it on) does not say, with certainty,
something else. Every other answer is kept as a proposal: the row stays in "Uncategorized", the
guess in its decision row, and the question screen asks about the counterparty.

A CODE MEASURED NOWHERE (#1914). A code the owner's ledgers carry keeps the allowlist's verdict
(`TRUSTED_PAIRS`) at every stage, and a code measured nowhere holds no answer by itself: it is read
for the kind of payment it names (`PAYMENT_FAMILIES`: a tester's IDEAL is the owner's SEPA IDEAL
TRANSFERS, which measured under the line) and takes the verdict the owner's ledgers gave that kind
for that stage, or, naming none, is judged like no code. Every other stage is held. Which of the
three cuts files is one constant (`CUT`); the categorisation gate measures all three from a tester's
labels file (`scripts/measure_categorisation.py --labels`). What each measured: ADR-0026.

WHAT IS ALWAYS FILED, because the reader taught it: a rule of the reader's, the memory of a
correction, a dictionary alias the reader created by correcting a row, and an internal transfer. The
cut judges the engine's own guesses, never the reader's own answers. A rule exactly as Balance ships
it is Balance's answer, not the reader's (#1925): a new answer files where it measured at the line
(`SHIPPED_RULES_AT_THE_LINE`) until a correction here (#1946), else proposes; what it filed stays.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from collections.abc import Set as AbstractSet
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import CAT_UNCATEGORIZED
from app.core.region import categorisation_region
from app.models.categorization_governance import CategorizationDecision
from app.models.transaction import Transaction
from app.services.categorization_governance import (
    STAGE_DESCRIPTION,
    STAGE_DICTIONARY,
    STAGE_INTERNAL_TRANSFER,
    STAGE_MEMORY,
    STAGE_RULE,
    latest_decisions,
)
from app.services.category_memory import question_key
from app.services.shipped_rules import off_the_line

TRUSTED_PAIRS: Final[frozenset[tuple[str, str | None]]] = frozenset(
    {
        (STAGE_DICTIONARY, None),
        (STAGE_DICTIONARY, "POS NATIONAL"),
        (STAGE_DICTIONARY, "POS INTERNATIONAL"),
        (STAGE_DICTIONARY, "SDD-CREDITOR"),
        (STAGE_DICTIONARY, "ATM US ON THEM NATIONAL"),
        (STAGE_DESCRIPTION, None),
        (STAGE_DESCRIPTION, "POS NATIONAL"),
        (STAGE_DESCRIPTION, "PERIODICAL TRANSFER"),
    }
)
_MEASURED_ON_THE_OWNERS_LEDGERS: Final[frozenset[tuple[str, str | None]]] = frozenset(
    {
        (STAGE_DICTIONARY, None),
        (STAGE_DICTIONARY, "POS NATIONAL"),
        (STAGE_DICTIONARY, "SDD-CREDITOR"),
        (STAGE_DICTIONARY, "SEPA IDEAL TRANSFERS"),
        (STAGE_DICTIONARY, "POS INTERNATIONAL"),
        (STAGE_DICTIONARY, "ATM US ON THEM NATIONAL"),
        (STAGE_DICTIONARY, "SCT INCOMING"),
        (STAGE_DICTIONARY, "ATM US ON THEM INTERNATIONAL"),
        (STAGE_DICTIONARY, "SCT BATCHES CRED INDIVUALS"),  # the bank's own spelling
        (STAGE_DICTIONARY, "ATM DEPOSIT"),
        (STAGE_DICTIONARY, "SCT SINGLE OUTG"),
        (STAGE_DESCRIPTION, None),
        (STAGE_DESCRIPTION, "POS NATIONAL"),
        (STAGE_DESCRIPTION, "PERIODICAL TRANSFER"),
        (STAGE_DESCRIPTION, "POS INTERNATIONAL"),
        (STAGE_DESCRIPTION, "SEPA IDEAL TRANSFERS"),
        (STAGE_DESCRIPTION, "SCT SINGLE OUTG"),
        (STAGE_DESCRIPTION, "SCT INCOMING"),
        (STAGE_DESCRIPTION, "SDD-CREDITOR"),
    }
)
MEASURED_BELOW_THE_LINE: Final[frozenset[tuple[str, str | None]]] = _MEASURED_ON_THE_OWNERS_LEDGERS - TRUSTED_PAIRS
# A code counted there at any stage is no unmeasured code: beside every stage it keeps the allowlist's
# verdict, so nothing changes on the owner's kind of ledger (a dictionary answer beside PERIODICAL
# TRANSFER, the salary pass's description beside SCT BATCHES CRED INDIVUALS).
_MEASURED_CODES: Final[frozenset[str | None]] = frozenset(code for _stage, code in _MEASURED_ON_THE_OWNERS_LEDGERS)
# The two stages whose answer the bank code judges; every other stage's answer is held.
_JUDGED_BY_THE_CODE: Final[frozenset[str]] = frozenset({STAGE_DICTIONARY, STAGE_DESCRIPTION})
_READER_TAUGHT: Final[frozenset[str]] = frozenset({STAGE_INTERNAL_TRANSFER, STAGE_RULE, STAGE_MEMORY})
# The keys of the shipped rules measured at the line (`at_the_line`) on the owner's DEV ledger and pinned sample
# (#1925, `scripts.measure_shipped_rules`); every other one proposes. A key it loses keeps what it filed.
SHIPPED_RULES_AT_THE_LINE: Final[frozenset[tuple[str, str]]] = frozenset({
    (r"albert\s*heijn|jumbo|lidl|\baldi(?![a-z])|^plus\b|\*\s*plus\b|^dirk\s*$|^dirk\s+\d"
     r"|^dirk\s+v(an)?\s*d(en)?\s*broek|ekoplaza|picnic", "counterparty_name"),  # groceries: 71 of 71, 4 Oct 2026
})

# THE KIND OF PAYMENT A CODE NAMES (#1914). A tester's bank writes BETAALAUTOMAAT, INCASSO, IDEAL, ONLINE
# BANKIEREN, none of them on the owner's ledgers; judged like no code all would be filed, while IDEAL is
# the kind of payment SEPA IDEAL TRANSFERS is, which measured under the line. So a code measured
# nowhere is read for its family: upper-cased, on whole words (a phrase is words in a row), or for a
# German compound's stem inside a word (the third element; POS, SCT and the like are whole words).
# The first family in this order wins: iDEAL, a standing order and a batch before the plain transfer.
PAYMENT_FAMILIES: Final[tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...]] = (
    ("ideal", ("IDEAL", "WERO"), ()),
    ("periodical", ("PERIODICAL TRANSFER", "STANDING ORDER", "PERIODIEKE OVERBOEKING", "PERIODIEKE OVERSCHRIJVING"),
     ("DAUERAUFTRAG",)),
    ("batch", ("BATCH", "BATCHES", "VERZAMELBETALING"), ("SAMMELÜBERWEISUNG", "SAMMELUEBERWEISUNG")),
    ("atm", ("ATM", "GELDAUTOMAAT", "GELDAUTOMAT"), ()),
    ("pos", ("POS", "CARD PAYMENT", "BETAALAUTOMAAT", "PINBETALING", "KAARTBETALING"), ("KARTENZAHLUNG",)),
    ("direct_debit", ("SDD", "DIRECT DEBIT", "INCASSO", "EUROINCASSO"), ("LASTSCHRIFT",)),
    ("transfer", ("SCT", "TRANSFER", "ONLINE BANKING", "ONLINE BANKIEREN", "INTERNETBANKIEREN",
                  "TELEFONISCH BANKIEREN", "OVERSCHRIJVING", "OVERBOEKING"), ("ÜBERWEISUNG", "UEBERWEISUNG")),
)
_FAMILY_WORDS: Final = tuple(
    (family, tuple(tuple(phrase.split()) for phrase in phrases), stems) for family, phrases, stems in PAYMENT_FAMILIES
)
_WORD: Final = re.compile(r"[^\W_]+")


def payment_family(code: str | None) -> str | None:
    """The kind of payment a bank code names (`PAYMENT_FAMILIES`), or None when it names none."""
    words = tuple(_WORD.findall(code.upper())) if code else ()
    for family, phrases, stems in _FAMILY_WORDS:
        if any(words[i : i + len(phrase)] == phrase for phrase in phrases for i in range(len(words) - len(phrase) + 1)):
            return family
        if any(stem in word for stem in stems for word in words):
            return family
    return None


# WHAT THE OWNER'S LEDGERS SAY OF EACH FAMILY, per stage, derived from the lists above: held when every
# code of it measured for that stage stayed under the line, filed when one cleared it (POS NATIONAL
# beside POS INTERNATIONAL), no verdict when none was measured, so its code then counts as none.
def _family_verdicts() -> dict[tuple[str, str], bool]:
    held: dict[tuple[str, str], bool] = {}
    for stage, code in _MEASURED_ON_THE_OWNERS_LEDGERS:
        family = payment_family(code)
        if family is not None:
            below = (stage, code) in MEASURED_BELOW_THE_LINE
            held[(stage, family)] = held.get((stage, family), True) and below
    return held


_FAMILY_HELD: Final = _family_verdicts()

# WHICH CUT FILES (#1914): one constant, so the owner chooses; the gate measures each of them from a
# tester's labels file.
CUT_ALLOWLIST: Final = "allowlist"  # 23 September 2026: only a pair in `TRUSTED_PAIRS` is filed
CUT_NO_CODE: Final = "no_code"  # a measured code as the allowlist; one measured nowhere counts as none
CUT_FAMILIES: Final = "families"  # as no_code, but a code measured nowhere takes its family's verdict
CUTS: Final = (CUT_ALLOWLIST, CUT_NO_CODE, CUT_FAMILIES)
CUT: Final = CUT_FAMILIES
# A tester's labels per cut (#1926, #1319): (rows it files, right of them), as `measure_categorisation --labels` prints.
CUTS_ON_THE_LABELS: Final[Mapping[str, tuple[int, int]]] = {}
LINE_ROWS: Final = 50


def at_the_line(rows: int, right: int) -> bool:
    """The owner's line of 4 October 2026 (#1946): 100 % right over at least `LINE_ROWS` rows; one error and it asks."""
    return rows >= LINE_ROWS and right == rows


def cut_at_the_line() -> bool:
    """Whether the labels measured `CUT` at the line: until then the start files none of what it now files."""
    return at_the_line(*CUTS_ON_THE_LABELS.get(CUT, (0, 0)))

HELD_OUTSIDE_CUT: Final = "outside_cut"
HELD_MODEL_VETO: Final = "model_veto"
#: A fallback the owner's rules keep as the answer, asked rather than filed (#1984).
HELD_FALLBACK: Final = "fallback"
#: A dictionary hit on a name written as a person's, or on a name stub, asked rather than filed (#2268).
HELD_PERSON: Final = "person"


def transaction_code(raw_payload: object) -> str | None:
    """The bank's own code for a synced row (`bank_transaction_code.description`), upper-cased.

    A statement import carries no payload, so its code is always None — which is a bucket of its
    own in the cut, not a missing value.
    """
    if not isinstance(raw_payload, Mapping):
        return None
    btc = raw_payload.get("bank_transaction_code")
    if not isinstance(btc, Mapping):
        return None
    description = btc.get("description")
    if not isinstance(description, str):
        return None
    return description.strip().upper() or None


def reader_taught(stage: str, detail: Mapping[str, Any] | None) -> bool:
    """True when the answer is the reader's own: a rule, a remembered correction, their alias. A rule
    whose detail names it `shipped` is Balance's (#1925); a name stub learned before #2268 ("jan de")
    is no answer of the reader's (`person`)."""
    if stage == STAGE_RULE:
        return not (detail or {}).get("shipped")
    if stage in _READER_TAUGHT:
        return True
    return (stage == STAGE_DICTIONARY and (detail or {}).get("alias_source") == "user"
            and not (detail or {}).get("person"))


def _shipped_key(detail: Mapping[str, Any] | None) -> tuple[Any, Any]:
    return ((detail or {}).get("shipped"), (detail or {}).get("match_field"))


def shipped_rule_at_the_line(detail: Mapping[str, Any] | None) -> bool:
    """Whether a rule stage's answer is a shipped rule's at the line (#1925, Dutch), not `corrected` (#1946)."""
    return (_shipped_key(detail) in SHIPPED_RULES_AT_THE_LINE and not (detail or {}).get("corrected")
            and categorisation_region() is None)


def outside_the_cut(stage: str, code: str | None, cut: str | None = None) -> bool:
    """Whether the cut holds an answer of this stage, beside this bank code, as a proposal (#1914).

    ``code`` is the one `transaction_code` reads, upper-cased; ``cut`` one of `CUTS`, `CUT` when
    None. Only a dictionary or description answer can be filed on its own. A code measured on the
    owner's ledgers keeps the allowlist's verdict under every cut; the cuts differ on one measured
    nowhere, which counts as no code or takes its family's verdict.
    """
    rule = cut or CUT
    if rule == CUT_ALLOWLIST or stage not in _JUDGED_BY_THE_CODE or code in _MEASURED_CODES:
        return (stage, code) not in TRUSTED_PAIRS
    if rule == CUT_NO_CODE:
        return False
    family = payment_family(code)
    return family is not None and _FAMILY_HELD.get((stage, family), False)


def held_reason(
    stage: str,
    detail: Mapping[str, Any] | None,
    code: str | None,
    category_id: str,
    model_answer: Mapping[str, Any] | None,
    *,
    cut: str | None = None,
    known_ids: AbstractSet[str] = frozenset(),
) -> str | None:
    """Why the engine's answer is kept as a proposal instead of filed, or None to file it.

    ``model_answer`` is the external model's cached answer for this row's counterparty, present
    only when the reader switched the model on; a certain answer that names another category, one of
    ``known_ids`` when given (not archived, #2115), holds the row back. It never holds back an answer
    the reader taught, nor a shipped rule's filing it keeps (`kept`). A dictionary hit on a person's name
    (`person`, #2268) is asked under every cut. ``cut`` is the gate's, else `CUT`."""
    if reader_taught(stage, detail) or (detail or {}).get("kept"):
        return None
    if (detail or {}).get("fallback"):
        return HELD_FALLBACK
    if (detail or {}).get("person"):
        return HELD_PERSON
    if not shipped_rule_at_the_line(detail) if stage == STAGE_RULE else outside_the_cut(stage, code, cut):
        return HELD_OUTSIDE_CUT
    if (
        model_answer
        and model_answer.get("certainty") == "certain"
        and model_answer.get("category_id")
        and model_answer.get("category_id") != category_id
        and (not known_ids or model_answer.get("category_id") in known_ids)
    ):
        return HELD_MODEL_VETO
    return None


# The reader's own filings as the source column spells them: an internal transfer's source is
# "manual", not its stage name.
_READER_TAUGHT_SOURCES: Final[frozenset[str]] = frozenset({STAGE_RULE, STAGE_MEMORY, "manual"})


def filed_by_the_reader(
    source: str | None, category_id: str | None, decision: CategorizationDecision | None
) -> bool:
    """Whether a row's filing is the reader's own answer rather than the engine's guess (#1354).

    The source column says so for a rule, the memory and an internal transfer. A dictionary filing
    reads the same whether a shipped name or one the reader created by correcting a row decided it,
    so the row's latest decision is asked: it must have chosen the row's category, through the
    reader's alias. A dictionary filing whose decision the retention prune dropped reads as the
    engine's here; a caller that must not guess checks for the missing decision itself.
    """
    if source in _READER_TAUGHT_SOURCES:
        return True
    if source != STAGE_DICTIONARY or decision is None or decision.chosen_category_id != category_id:
        return False
    return decided_by_the_reader(decision)


def decided_by_the_reader(decision: CategorizationDecision) -> bool:
    """Whether a decision's answer is one the reader taught, read off the stage that decided it and
    that stage's detail in the trace: the one place a dictionary answer says whose alias it was."""
    trace = (decision.explanation_json or {}).get("stage_trace") or []
    detail = next(
        (
            step.get("detail")
            for step in trace
            if isinstance(step, dict) and step.get("stage") == decision.stage_name and step.get("matched")
        ),
        None,
    )
    return reader_taught(decision.stage_name, detail)


async def filings_outside_the_cut(session: AsyncSession) -> set[str]:
    """The rows the engine filed on its own where the cut would have asked: filings from before it.

    #1354, the owner's decision: old filings come back as a question. The cut governs every row the
    engine decides from the day it landed, but a row filed before kept its guess until a full
    re-sort, which a sync never runs. These are the rows to re-sort: filed (a category other than
    Uncategorized), by the engine (a source, no override, no lock, not a transfer), by a pair
    outside the cut.

    One such filing is still the reader's own: a dictionary answer from an alias the reader created.
    The row cannot tell that alias from a curated one, so its latest decision is asked, and a row it
    names as the reader's alias stays filed. That is what lets a second pass find nothing. A row
    whose decision the retention prune dropped is picked once more, and comes out the same.

    A rule's filing is never picked, a shipped rule's included: what it filed before keeps its category (#1925).
    """
    # The bank code straight out of the stored JSON: the payload is kilobytes a row, this runs on
    # every start, and only this one key of it is needed. Read as JSON, not as text, so a code that
    # is no string arrives as no string on SQLite and PostgreSQL alike (#2966).
    code = Transaction.raw_payload[("bank_transaction_code", "description")]
    rows = (await session.execute(
        select(Transaction.id, Transaction.categorization_source, Transaction.category_id, code).where(
            Transaction.is_manual_override.is_(False),
            Transaction.is_locked_by_user.is_(False),
            Transaction.is_internal_transfer.is_(False),
            Transaction.categorization_source.is_not(None),
            Transaction.categorization_source.notin_(_READER_TAUGHT_SOURCES),
            Transaction.category_id.is_not(None),
            Transaction.category_id != CAT_UNCATEGORIZED,
        )
    )).all()
    outside: dict[str, tuple[str | None, str | None]] = {}
    for tx_id, source, category_id, raw_code in rows:
        # The same reading as `transaction_code`: a string, trimmed and upper-cased, or no code.
        bank_code = (raw_code.strip().upper() or None) if isinstance(raw_code, str) else None
        if outside_the_cut(source, bank_code):
            outside[tx_id] = (source, category_id)

    by_dictionary = [tx_id for tx_id, (source, _) in outside.items() if source == STAGE_DICTIONARY]
    latest: dict[str, CategorizationDecision] = {}
    for start in range(0, len(by_dictionary), 500):
        chunk = by_dictionary[start:start + 500]
        for decision in (await session.execute(
            select(CategorizationDecision).where(CategorizationDecision.transaction_id.in_(chunk))
        )).scalars():
            current = latest.get(decision.transaction_id)
            if current is None or (decision.decided_at, decision.id) > (current.decided_at, current.id):
                latest[decision.transaction_id] = decision
    for tx_id, decision in latest.items():
        if filed_by_the_reader(*outside[tx_id], decision):
            del outside[tx_id]
    return set(outside)


async def held_rows_the_cut_now_files(session: AsyncSession) -> set[str]:
    """The rows that wait only because an earlier cut held their pair, which `CUT` now files (#1914).

    Waiting (Uncategorized, no source, no override or lock, not a transfer or a hidden duplicate),
    with a LATEST decision whose stage, beside the row's bank code, the allowlist held and the cut now
    files once the labels measured it at the line (#1926; one kept from before the cut gives no reason),
    or whose shipped rule is at the line here (#1925, #1946). Never a row the reader had a say on: his filings
    carry a source, his answers were never held, and a question he closed with "I don't know" stays
    closed. A vetoed row waited for the model. A re-sort leaves it filed or held: a second pass finds nothing.
    """
    from app.services.questions import is_closed, load_state

    measured = cut_at_the_line()
    if not measured and not SHIPPED_RULES_AT_THE_LINE:
        return set()
    corrected = await off_the_line(session)
    code = Transaction.raw_payload[("bank_transaction_code", "description")]
    rows = (await session.execute(
        select(
            Transaction.id, Transaction.counterparty_iban, Transaction.counterparty_name,
            Transaction.description, code,
        ).where(
            Transaction.is_manual_override.is_(False),
            Transaction.is_locked_by_user.is_(False),
            Transaction.is_internal_transfer.is_(False),
            Transaction.duplicate_of_id.is_(None),
            Transaction.categorization_source.is_(None),
            (Transaction.category_id.is_(None)) | (Transaction.category_id == CAT_UNCATEGORIZED),
        )
    )).all()
    latest = await latest_decisions(session, [row.id for row in rows])
    closed = set((await load_state(session)).get("closed") or {})
    picked: set[str] = set()
    for tx_id, iban, name, description, raw_code in rows:
        decision = latest.get(tx_id)
        if (
            decision is None
            or (decision.explanation_json or {}).get("held") in (HELD_MODEL_VETO, HELD_FALLBACK, HELD_PERSON)
            or decision.chosen_category_id in (None, CAT_UNCATEGORIZED)
        ):
            continue
        # The same reading as `transaction_code`: a string, trimmed and upper-cased, or no code.
        bank_code = (raw_code.strip().upper() or None) if isinstance(raw_code, str) else None
        stage = decision.stage_name
        if stage == STAGE_RULE:
            steps = (decision.explanation_json or {}).get("stage_trace") or ()
            detail = next((s.get("detail") for s in steps if s.get("stage") == STAGE_RULE and s.get("matched")), None)
            if not shipped_rule_at_the_line(detail) or _shipped_key(detail) in corrected:
                continue
        elif not measured or not _only_the_cut_files(stage, bank_code):
            continue
        if is_closed(question_key(iban, name, description) or f"row:{tx_id}", closed):
            continue
        picked.add(tx_id)
    return picked


def _only_the_cut_files(stage: str, code: str | None) -> bool:
    return outside_the_cut(stage, code, CUT_ALLOWLIST) and not outside_the_cut(stage, code)


async def waiting_for_the_labels(
    session: AsyncSession, rows: Iterable[Transaction], latest: Mapping[str, CategorizationDecision] | None = None
) -> set[str]:
    """The waiting rows among these whose latest decision only `CUT` files, the start's to file once the
    labels measured it at the line (#1926): until then the engine and the salary pass judge them by the
    allowlist. A row without a decision is new, the cut's (#1914). ``latest``: the caller's, or read here."""
    if cut_at_the_line():
        return set()
    waiting = [tx for tx in rows if tx.categorization_source is None and tx.category_id in (None, CAT_UNCATEGORIZED)]
    if latest is None:
        latest = await latest_decisions(session, [tx.id for tx in waiting])
    picked: set[str] = set()
    for tx in waiting:
        decision = latest.get(tx.id)
        if (
            decision is not None
            and (decision.explanation_json or {}).get("held") not in (HELD_MODEL_VETO, HELD_PERSON)
            and decision.chosen_category_id not in (None, CAT_UNCATEGORIZED)
            and _only_the_cut_files(decision.stage_name, transaction_code(tx.raw_payload))
        ):
            picked.add(tx.id)
    return picked
