"""Categorization quality eval — a labelled fixture measuring per-category accuracy.

Analogous to the assistant eval gate: a curated set of (merchant/description → expected category)
cases run through the real engine (curated merchant dictionary + description layers) and the
automatic-filing cut behind it (#1310). ``expected`` is what Balance WRITES on the row: the
engine's answer where the (stage, bank transaction code) pair is inside the cut, and
``cat_uncategorized`` where the answer is held back as a question.

A case may carry ``code`` — the ``bank_transaction_code.description`` a synced row arrives with.
Without one every case is the (stage, None) pair, which is how all 45 of the first cases stood and
why the cut was never part of this measurement; the cases with a code, one of them held, are what
put it in. The eval asserts 100 %, so every case holds on today's engine: it is a regression guard
(the vervoer over-match would show up as a drop here) and a measurement harness so stage order /
thresholds can be tuned against a number instead of a hunch — not a score of the engine's reach.

Run: ``uv run pytest tests/test_categorization_eval.py -q -s`` (``-s`` prints the per-category report).
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category
from app.models.transaction import Transaction
from app.services.business_lexicon import load_lexicon
from app.services.categorization import apply_categorization
from app.services.merchant_seed import load_curated, seed_curated_merchants

_FIXTURE = Path(__file__).parent / "fixtures" / "categorization_eval.json"


@pytest.mark.asyncio
async def test_categorization_eval(db_session: AsyncSession) -> None:
    # The in-memory test DB seeds only part of the taxonomy; make sure every category the curated
    # list (and the fixtures) reference exists so the merchant FK insert doesn't fail.
    existing = set((await db_session.execute(select(Category.id))).scalars().all())
    for cat_id in {*load_curated(), *load_lexicon()}:
        if cat_id not in existing:
            db_session.add(Category(id=cat_id, name=cat_id, monthly_budget=0.0))
    await db_session.flush()
    await seed_curated_merchants(db_session)
    await db_session.commit()

    cases = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    txns: list[Transaction] = []
    for i, case in enumerate(cases):
        txns.append(
            Transaction(
                id=f"eval_{i}",
                account_id=None,
                booking_date=date(2026, 5, 1),
                amount=case.get("amount", -10.0),
                currency="EUR",
                counterparty_name=case.get("name"),
                counterparty_iban=case.get("iban"),
                description=case.get("description"),
                raw_payload=(
                    {"bank_transaction_code": {"description": case["code"]}}
                    if case.get("code")
                    else None
                ),
                is_internal_transfer=False,
                is_manual_override=False,
            )
        )
    db_session.add_all(txns)
    await db_session.flush()
    await apply_categorization(db_session, txns)

    per_cat: dict[str, list[int]] = {}
    wrong: list[str] = []
    for case, tx in zip(cases, txns, strict=True):
        expected = case["expected"]
        stat = per_cat.setdefault(expected, [0, 0])
        stat[1] += 1
        if tx.category_id == expected:
            stat[0] += 1
        else:
            label = case.get("name") or case.get("description")
            wrong.append(f"{label!r}: expected {expected}, got {tx.category_id}")

    total = len(cases)
    correct = total - len(wrong)
    accuracy = correct / total if total else 0.0
    print(f"\ncategorization eval: {correct}/{total} = {accuracy:.1%}")
    for cat, (ok, n) in sorted(per_cat.items()):
        print(f"  {cat:18} {ok}/{n}")
    for w in wrong:
        print(f"  WRONG: {w}")

    assert accuracy == 1.0, f"{len(wrong)} eval case(s) regressed:\n" + "\n".join(wrong)
