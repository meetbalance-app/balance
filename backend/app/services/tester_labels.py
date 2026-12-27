"""The tester's label screen (#1563): fifty transactions without Balance's choice, and the file.

THE SET-UP OF THE OWNER'S BLIND LABEL PAGE FOR #1319, brought into the app: a random sample, a list
of the categories plus "I don't know", every choice saved the moment it is made, and a file at the
end. Blind means blind: a sampled row carries no category, no source and no confidence (the
response schema has no field for them), so nothing on the screen can lead the tester's hand.

ROWS THE READER FILED BY HAND ARE NOT SAMPLED: a label on a row the reader already decided measures
the reader, not Balance. The model marks such a row three ways (`Transaction.is_auto_categorized`):
`is_manual_override`, `is_locked_by_user`, or the source `manual`. A hidden duplicate is left out as
everywhere else.

WHERE IT LIVES: `reader_preferences`, key `tester.labels`, one JSON value — the sampled ids in their
order and the choice per id. The same fifty come back after a reload or a restart until the tester
asks for a new sample, which drops the choices with them. No table, so no migration.

THE FILE carries per row the tester's choice beside Balance's, with the source of Balance's choice
when it is known, and goes through the same `Anonymiser` as the export (#1562). The screen shows
the tester's own data as it is; the file does not.

THE FILE IS ALSO A MEASUREMENT (#1914): the second ledger the 98 % cut is re-measured on (#1319). So
it carries the engine's own answer from the row's latest decision — also where the cut held it back,
which Balance's category does not show — the stage that gave it, why it waits (empty when the row is
filed), whether the reader taught it, and the bank's transaction code
(`automatic_filing.transaction_code`). `scripts/measure_categorisation.py --labels` reads exactly
these to work out each cut from one file. A bank code is a generic label (POS NATIONAL, IDEAL), not
personal data; the anonymised columns are unchanged.
"""
from __future__ import annotations

import json
from typing import Any, Final

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category
from app.models.reader_preference import ReaderPreference
from app.models.transaction import Transaction
from app.services.automatic_filing import decided_by_the_reader, transaction_code
from app.services.categorization_governance import latest_decisions
from app.services.tester_anonymise import Anonymiser, write_csv

STATE_KEY: Final = "tester.labels"
SAMPLE_SIZE: Final = 50
# The tester's own answer that the row cannot be told, which is not the same as no answer yet.
DONT_KNOW: Final = "dont_know"
DONT_KNOW_LABEL: Final = "I don't know"
LABEL_COLUMNS: Final = (
    "row",
    "month_and_weekday",
    "amount_range",
    "currency",
    "direction",
    "counterparty",
    "description",
    "tester_choice",
    "tester_category",
    "balance_category_id",
    "balance_category",
    "balance_source",
    "engine_category_id",
    "engine_category",
    "engine_stage",
    "held_reason",
    "reader_taught",
    "bank_code",
)


class UnknownCategory(ValueError):
    """The choice names no category."""


def direction(amount: float) -> str:
    """Money in or money out, by the sign alone."""
    return "in" if amount > 0 else "out"


async def _state(db: AsyncSession) -> tuple[list[str], dict[str, str]] | None:
    row = await db.get(ReaderPreference, STATE_KEY)
    try:
        state = json.loads(row.value) if row else None
    except ValueError:
        state = None
    if not isinstance(state, dict) or not isinstance(state.get("ids"), list):
        return None
    ids = [i for i in state["ids"] if isinstance(i, str)]
    choices = state.get("choices")
    kept = (
        {k: v for k, v in choices.items() if isinstance(k, str) and isinstance(v, str)}
        if isinstance(choices, dict)
        else {}
    )
    return ids, kept


async def _save(db: AsyncSession, ids: list[str], choices: dict[str, str]) -> None:
    value = json.dumps({"ids": ids, "choices": choices})
    row = await db.get(ReaderPreference, STATE_KEY)
    if row is None:
        db.add(ReaderPreference(key=STATE_KEY, value=value))
    else:
        row.value = value
    await db.commit()


async def _rows(db: AsyncSession, ids: list[str], choices: dict[str, str]) -> dict[str, Any]:
    found = {
        row.id: row
        for row in (
            await db.execute(
                select(
                    Transaction.id,
                    Transaction.booking_date,
                    Transaction.counterparty_name,
                    Transaction.description,
                    Transaction.amount,
                    Transaction.currency,
                ).where(Transaction.id.in_(ids), Transaction.duplicate_of_id.is_(None))
            )
        ).all()
    }
    rows = [
        {
            "id": txn_id,
            "date": found[txn_id].booking_date.isoformat(),
            "merchant": found[txn_id].counterparty_name or "",
            "description": found[txn_id].description or "",
            "amount": found[txn_id].amount,
            "currency": found[txn_id].currency,
            "direction": direction(found[txn_id].amount),
            "choice": choices.get(txn_id),
        }
        for txn_id in ids
        if txn_id in found
    ]
    return {"rows": rows, "answered": sum(1 for row in rows if row["choice"])}


_ELIGIBLE: Final = (
    Transaction.duplicate_of_id.is_(None),
    Transaction.is_manual_override.is_(False),
    Transaction.is_locked_by_user.is_(False),
    or_(Transaction.categorization_source.is_(None), Transaction.categorization_source != "manual"),
)


async def draw(db: AsyncSession) -> dict[str, Any]:
    """Fifty new random rows, none filed by hand; the choices on the old ones go."""
    ids = list(
        (
            await db.execute(
                select(Transaction.id).where(*_ELIGIBLE).order_by(func.random()).limit(SAMPLE_SIZE)
            )
        ).scalars()
    )
    await _save(db, ids, {})
    return await _rows(db, ids, {})


async def sample(db: AsyncSession) -> dict[str, Any]:
    """The sample set aside, or a first one when there is none yet."""
    state = await _state(db)
    if state is None:
        return await draw(db)
    ids, choices = state
    # A SAMPLE DRAWN TOO EARLY IS DRAWN AGAIN. Opened before the first sync or import, the page kept
    # an empty sample for good, and a day-one sample of five rows stayed five. A short sample with
    # no choice on it yet is drawn again once more rows can be sampled; one the tester has worked
    # on stays until the tester asks for a new one.
    if len(ids) < SAMPLE_SIZE and not choices:
        eligible = await db.scalar(select(func.count(Transaction.id)).where(*_ELIGIBLE)) or 0
        if eligible > len(ids):
            return await draw(db)
    return await _rows(db, ids, choices)


async def choose(db: AsyncSession, transaction_id: str, choice: str | None) -> dict[str, Any] | None:
    """Save one choice at once; None when the row is not in the sample. A null choice clears it."""
    state = await _state(db)
    if state is None or transaction_id not in state[0]:
        return None
    ids, choices = state
    known = choice is None or choice == DONT_KNOW
    if not known and await db.scalar(select(Category.id).where(Category.id == choice)) is None:
        raise UnknownCategory(choice)
    if choice is None:
        choices.pop(transaction_id, None)
    else:
        choices[transaction_id] = choice
    await _save(db, ids, choices)
    return await _rows(db, ids, choices)


async def labels_csv(db: AsyncSession) -> str:
    """The file: per sampled row the tester's choice beside Balance's, anonymised like the export."""
    state = await _state(db)
    ids: list[str] = state[0] if state else []
    choices: dict[str, str] = state[1] if state else {}
    found = {
        row.id: row
        for row in (
            await db.execute(
                select(
                    Transaction.id,
                    Transaction.booking_date,
                    Transaction.amount,
                    Transaction.currency,
                    Transaction.counterparty_name,
                    Transaction.description,
                    Transaction.category_id,
                    Transaction.categorization_source,
                    Transaction.raw_payload,
                ).where(Transaction.id.in_(ids), Transaction.duplicate_of_id.is_(None))
            )
        ).all()
    }
    names: dict[str, str] = dict((await db.execute(select(Category.id, Category.name))).tuples().all())
    decisions = await latest_decisions(db, list(found))
    anonymiser = await Anonymiser.for_ledger(db)
    out: list[dict[str, str]] = []
    for number, txn_id in enumerate((i for i in ids if i in found), start=1):
        row = found[txn_id]
        choice = choices.get(txn_id, "")
        decision = decisions.get(txn_id)
        engine = decision.chosen_category_id if decision else None
        # WHY IT WAITS, ONLY WHILE IT WAITS. A held row carries no source; a filed one does. A
        # decision recorded before #1914 kept its reason when only the cut changed (one that still
        # named the same stage and category was left as it stood), so a row a later cut filed can
        # still read as held there until it is sorted again.
        held = (decision.explanation_json or {}).get("held") if decision and not row.categorization_source else None
        out.append(
            {
                "row": str(number),
                "month_and_weekday": anonymiser.day(row.booking_date),
                "amount_range": anonymiser.amount(row.amount),
                "currency": row.currency,
                "direction": direction(row.amount),
                "counterparty": anonymiser.text(row.counterparty_name),
                "description": anonymiser.text(row.description, description=True),
                "tester_choice": choice,
                "tester_category": DONT_KNOW_LABEL if choice == DONT_KNOW else names.get(choice, ""),
                "balance_category_id": row.category_id or "",
                "balance_category": names.get(row.category_id, "") if row.category_id else "",
                "balance_source": row.categorization_source or "",
                "engine_category_id": engine or "",
                "engine_category": names.get(engine, "") if engine else "",
                "engine_stage": decision.stage_name if decision else "",
                "held_reason": held or "",
                "reader_taught": "yes" if decision and decided_by_the_reader(decision) else "",
                "bank_code": transaction_code(row.raw_payload) or "",
            }
        )
    answered = sum(1 for row in out if row["tester_choice"])
    summary = anonymiser.summary("Balance: labels for a test round", len(out))
    summary.insert(
        1,
        f"# The tester chose for {answered} of {len(out)} rows. tester_choice stands beside "
        "balance_category, and balance_source says how Balance chose when it is known. "
        "engine_category is the answer Balance worked out, also where it waits as a question "
        "(held_reason says why), with the step that gave it and the bank's code for the payment.",
    )
    return write_csv(summary, LABEL_COLUMNS, out)
