"""The benchmark of the questions strip (#1527): its first read and a remembered one, on 26,000 rows.

The strip is read on every dashboard load and again after every answer. Each read used to work out
every open question from the whole ledger: 0.3-0.9 s per read on a copy of production of ~26,000
rows (25 September 2026). It is worked out once per ledger version now, and a remembered read has
to stay under 50 ms.

The ledger is made up and lives in memory: card payments at home and abroad, shops, people and a
payment channel, with the rows of three parties in ten waiting for a category. The live database
is never opened and nothing is written anywhere. Prints timings and counts only. Exits 1 when a
remembered read takes 50 ms or more:

    cd backend && uv run python -m scripts.measure_questions_strip
"""
from __future__ import annotations

import asyncio
import os
import random
import statistics
import time
from datetime import date, timedelta

# Before the app is imported: its settings must name neither the live database nor the model's
# answers kept beside it.
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"
os.environ["CATEGORY_PROPOSALS_ENABLED"] = "false"

from sqlalchemy import insert, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401 — every table, for create_all
from app.models.base import Base
from app.models.categorization_governance import CategorizationDecision
from app.models.transaction import Transaction
from app.services import questions
from app.services.category_memory import question_key

ROWS = 26_000
PARTIES = 1_500
BUDGET_MS = 50.0
READS = 5
_TRADES = ("Bakkerij", "Slagerij", "Kapsalon", "Garage", "Tuincentrum", "Drogisterij", "Boekhandel", "Bloemist")
_SURNAMES = ("Jansen", "De Vries", "Bakker", "Visser", "Smit", "Meijer", "De Boer", "Mulder", "De Groot", "Bos")
_CITIES = (("AMSTERDAM", "NLD"), ("UTRECHT", "NLD"), ("ROTTERDAM", "NLD"), ("BARCELONA", "ESP"))


def _party(n: int) -> tuple[str, str | None, str | None]:
    """(name, IBAN, description) of counterparty n, in one of four shapes a bank writes."""
    shop = f"{_TRADES[n % len(_TRADES)]} {_SURNAMES[n // len(_TRADES) % len(_SURNAMES)]} {n}"
    iban = f"NL{n % 89 + 10:02d}BANK{n:010d}"
    if n % 4 == 0:
        city, country = _CITIES[n // 4 % len(_CITIES)]
        return f"BEA, Apple Pay | CCV*{shop.upper()},PAS301 | NR:{n:06d} | {city}, Land: {country}", None, None
    if n % 4 == 1:
        return f"{shop} B.V.", iban, "SEPA Incasso"
    if n % 4 == 2:
        return f"{_SURNAMES[n % len(_SURNAMES)][0]}. {_SURNAMES[n // 7 % len(_SURNAMES)]}", iban, "Overboeking"
    return "Mollie Payments", "NL50MOLL0000000001", f"Naam: {shop} Omschrijving: bestelling {n}"


def _ledger(rng: random.Random) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """The rows, and the engine's held guess for each row that waits. A few parties hold most of
    the rows, as on a real ledger; three parties in ten are unknown, and all their rows wait."""
    start = date(2024, 10, 1)
    rows: list[dict[str, object]] = []
    guesses: list[dict[str, object]] = []
    for i in range(ROWS):
        n = int(PARTIES * rng.random() ** 2)
        name, iban, description = _party(n)
        waits = n * 7 % 10 < 3
        cents = rng.randrange(150, 15_000)
        rows.append({
            "id": f"bench{i:05d}",
            "account_id": None,
            "booking_date": start + timedelta(days=rng.randrange(730)),
            "amount": -cents / 100,
            "amount_minor": -cents,  # a Core insert passes no writer event (#1852)
            "currency": "EUR",
            "counterparty_name": name,
            "counterparty_iban": iban,
            "description": description,
            "category_id": None if waits else "cat_groceries",
            "is_manual_override": False,
            "is_locked_by_user": False,
            "is_internal_transfer": False,
        })
        if waits:
            guesses.append({
                "id": f"guess{i:05d}",
                "transaction_id": f"bench{i:05d}",
                "policy_version_id": "bench",
                "stage_name": "ml",
                "chosen_category_id": "cat_shopping",
                "confidence": 0.4,
                "explanation_json": {},
            })
    return rows, guesses


async def _read(sessions: async_sessionmaker[AsyncSession]) -> float:
    """One strip read in a session of its own, as a request makes it, in milliseconds."""
    async with sessions() as db:
        started = time.perf_counter()
        await questions.strip(db)
        return (time.perf_counter() - started) * 1000


async def main() -> int:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    rows, guesses = _ledger(random.Random(1527))  # noqa: S311 — made-up rows, not a secret
    async with sessions() as db:
        await db.execute(insert(Transaction), rows)
        await db.execute(insert(CategorizationDecision), guesses)
        await db.commit()

    # The first key imports the engine's model module: start-up, not the strip.
    question_key(None, "Bakkerij Jansen")
    first = await _read(sessions)
    remembered = statistics.median([await _read(sessions) for _ in range(READS)])
    # A filing starts a new ledger version, so the next read works everything out again.
    async with sessions() as db:
        filing = update(Transaction).where(Transaction.id == guesses[0]["transaction_id"])
        await db.execute(filing.values(category_id="cat_shopping"))
        await db.commit()
    after_filing = await _read(sessions)
    await engine.dispose()

    print(
        f"questions strip on {len(rows)} rows, {len(guesses)} waiting: first read {first:.0f} ms, "
        f"remembered {remembered:.1f} ms (median of {READS}), after a filing {after_filing:.0f} ms; "
        f"a remembered read has {BUDGET_MS:.0f} ms"
    )
    return 0 if remembered < BUDGET_MS else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
