"""A filing saved with "don't remember" stays unremembered, also by the memory's own passes (#1354).

Filing a selection offers "remember" or not. The choice was honoured at the moment of filing and
stored nowhere, so `bootstrap_from_overrides` and `bootstrap_from_consistent_history` — which
re-learn from every hand-filed row — learned exactly what the reader said not to. The owner's
ruling of 24 September 2026: store the choice; the memory learns only from rows the reader approved.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category_memory import CategoryMemory
from app.models.transaction import Transaction
from app.services import categorization_ml
from app.services.category_memory import bootstrap_from_consistent_history, bootstrap_from_overrides

pytestmark = pytest.mark.asyncio


async def _seed(db: AsyncSession, *ids: str, name: str) -> None:
    for id_ in ids:
        db.add(Transaction(id=id_, account_id=None, booking_date=date(2026, 5, 1), amount=-12.0,
                           currency="EUR", counterparty_name=name, category_id="cat_uncategorized",
                           categorization_source="dictionary", is_manual_override=False))
    await db.commit()


async def _file(client: AsyncClient, ids: list[str], *, remember: bool, category: str = "cat_groceries") -> None:
    r = await client.post("/api/v1/transactions/bulk-categorize",
                          json={"transaction_ids": ids, "category_id": category, "remember": remember})
    assert r.status_code == 200, r.text


async def _memory_for(db: AsyncSession, needle: str) -> list[str]:
    """Memory rows whose key holds `needle` — keys are stored lower-case with the spaces removed."""
    rows = (await db.execute(select(CategoryMemory))).scalars().all()
    return [m.category_id for m in rows if needle in (m.key_value or "")]


async def test_the_choice_is_stored_and_the_passes_honour_it(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session, "dr1", "dr2", name="Stall Nobody Remembers")
    await _file(client, ["dr1", "dr2"], remember=False)
    db_session.expire_all()
    for tid in ("dr1", "dr2"):
        row = await db_session.get(Transaction, tid)
        assert row is not None and row.memory_declined is True

    await bootstrap_from_overrides(db_session)
    await bootstrap_from_consistent_history(db_session)
    await db_session.commit()
    assert await _memory_for(db_session, "nobodyremembers") == []


async def test_remember_still_teaches_and_clears_the_mark(client: AsyncClient, db_session: AsyncSession) -> None:
    await _seed(db_session, "dr3", name="Stall Everyone Remembers")
    await _file(client, ["dr3"], remember=False, category="cat_dining")
    await _file(client, ["dr3"], remember=True)
    db_session.expire_all()
    row = await db_session.get(Transaction, "dr3")
    assert row is not None and row.memory_declined is False
    assert "cat_groceries" in await _memory_for(db_session, "everyoneremembers")


async def test_a_single_filing_clears_the_mark(client: AsyncClient, db_session: AsyncSession) -> None:
    await _seed(db_session, "dr4", name="Stall Filed Once More")
    await _file(client, ["dr4"], remember=False)
    r = await client.patch("/api/v1/transactions/dr4", json={"category_id": "cat_dining"})
    assert r.status_code == 200, r.text
    db_session.expire_all()
    row = await db_session.get(Transaction, "dr4")
    assert row is not None and row.memory_declined is False


async def test_back_to_automatic_does_not_relearn_a_declined_row(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """"Back to automatic" rebuilds the memory from the counterparty's other hand-filed rows
    (`propagate_unlearning`), and rebuilt it from a "don't remember" filing too, so undoing one
    correction taught what the reader had declined."""
    await _seed(db_session, "dr5", "dr6", name="Stall Reset Once")
    await _file(client, ["dr5"], remember=False)
    r = await client.patch("/api/v1/transactions/dr6", json={"category_id": "cat_dining"})
    assert r.status_code == 200, r.text
    r = await client.patch("/api/v1/transactions/dr6", json={"reset_to_default": True})
    assert r.status_code == 200, r.text

    assert await _memory_for(db_session, "resetonce") == []


async def test_the_model_does_not_train_on_a_declined_row(
    db_session: AsyncSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The owner's decision of 24 September 2026: the ruling holds for the local model as for the
    memory. It trains on the rows the reader filed by hand, and one filed with "don't remember" is no
    lesson for it either: thirty hand-filed rows, five of them declined, train on twenty-five."""
    names = ["Albert Heijn", "Jumbo", "Shell", "Etos", "Kruidvat"]
    cats = ["cat_groceries", "cat_groceries", "cat_transport", "cat_health", "cat_health"]
    for i in range(30):
        db_session.add(Transaction(
            id=f"ml{i}", account_id=None, booking_date=date(2026, 5, 1), amount=-12.0, currency="EUR",
            counterparty_name=f"{names[i % 5]} {i}", description=f"{names[i % 5]} purchase",
            category_id=cats[i % 5], is_manual_override=True, memory_declined=i < 5,
        ))
    await db_session.commit()
    monkeypatch.setattr(categorization_ml._cache, "model_path", lambda: tmp_path / "model.pkl")

    assert await categorization_ml.retrain_model(db_session) == 25
