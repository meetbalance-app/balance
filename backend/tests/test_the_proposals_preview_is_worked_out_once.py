"""The category proposals' preview is worked out once per change (#1597).

The Filing settings read the preview on every visit and, while a retry runs, every five seconds for
three minutes, and each read ran the patterns that scrub a line over every row of the ledger. The
lines are kept under the questions' ledger version now, with the stored answers and the salt in the
key: a read of an unchanged ledger scrubs nothing, and a commit that wrote a row is read again.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.transaction import Transaction
from app.services import model_answers, model_proposals

pytestmark = pytest.mark.asyncio

PREVIEW = "/api/v1/questions/proposals/preview"


@pytest.fixture(autouse=True)
def _cache_in_tmp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "model_proposals.json"
    monkeypatch.setattr(model_answers, "cache_path", lambda: path)
    monkeypatch.setattr(model_answers, "_cache", None)


def _tx(id_: str, name: str, description: str) -> Transaction:
    return Transaction(
        id=id_, account_id=None, booking_date=date(2026, 5, 1), amount=-12.5, currency="EUR",
        counterparty_name=name, description=description,
    )


async def test_the_preview_scrubs_the_ledger_once_per_change(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(model_proposals, "_MEMO_ENABLED", True)
    monkeypatch.setattr(model_proposals, "_memo", None)
    db_session.add_all([
        _tx("pp1", "Hair Studio", "cut 05-05-2026"),
        _tx("pp2", "Hair Studio", "cut"),
        _tx("pp3", "Corner Bakery", "bread EUR 3,20"),
    ])
    await db_session.commit()
    scrubbed = {"n": 0}
    real_scrub = model_proposals._scrub

    def counting(text: str, *, description: bool = False) -> str:
        scrubbed["n"] += 1
        return real_scrub(text, description=description)

    monkeypatch.setattr(model_proposals, "_scrub", counting)

    first = (await client.get(PREVIEW)).json()
    worked = scrubbed["n"]
    assert first["counterparties"] == 2
    assert worked > 0
    for _ in range(3):  # the retry's poll: three more reads of an unchanged ledger
        assert (await client.get(PREVIEW)).json() == first
    assert scrubbed["n"] == worked

    db_session.add(_tx("pp4", "Book Shop", "novel"))
    await db_session.commit()
    after = (await client.get(PREVIEW)).json()
    assert scrubbed["n"] > worked
    assert after["counterparties"] == 3
    # What the memo answers is what the ledger answers.
    monkeypatch.setattr(model_proposals, "_MEMO_ENABLED", False)
    assert (await client.get(PREVIEW)).json() == after
