"""Time the hot paths of #1378, #1530 and #1532 on a synthetic ledger, before and after their repairs.

Each point runs on identical copies of one seeded database, the repaired way first and the old way
second, so whatever the first run warms up can only flatter the old code: a gain printed here is a
floor, never an inflation.

* **iban** (#1530): the shared-IBAN count (`merchant_lookup.distinct_merchants_on_iban`) for up to
  a hundred of the ledger's IBANs, with `ix_transactions_counterparty_iban_normalized` in place and
  dropped: milliseconds per scan, and how many of the scans SQLite reads through that index.
* **answer**: one answered row on an IBAN (`record_feedback`: the memory, the alias and the
  propagation), the same two ways, and how many of the answer's IBAN questions read the index.
  The fastest of three.
* **resort**: `recategorize_all` over the whole ledger, the same two ways.
* **walk** (#1532): the envelope walk's spend over every month of the ledger,
  `_sum_spending_by_month_in_base` against one `_sum_spending_for_month_in_base` per month (what the
  walk ran before), both at one conversion read before them, and the whole walk as it runs now.
* **categories** (#1532): the dashboard's category breakdown over the last month, the last three
  and the last twelve, with every spend category budgeted and an envelope in every month. The
  after only: the before is the issue's own count on a copy of the owner's ledger, 174 statements
  for one month and 856 for twelve.
* **places** (`--places`, a few minutes): the first load of the places list and a reload after a
  new version, beside the curated list an install holds, with `ix_merchant_aliases_merchant_id` in
  place and dropped, and the longest the event loop went unanswered meanwhile. The parse left the
  event loop in #1481, which this does not undo: the before of that half is the issue's own
  measurement, 36.3 s for a first load and 34.7 s for a reload, with the loop blocked for the parse.

"Before" is therefore today's code on a database without the new index, or the loop the walk
replaced: the plans an installed database ran before the migration, not a copy of older code.

The fifth point of #1378, `content.json` in the dashboard's first bundle, is a fact about imports
rather than a time: `frontend/src/app/the-dashboard-carries-no-help-articles.test.ts` walks them.

NEVER A REAL LEDGER. Everything runs on files in a new temporary directory, each deleted when its
measurement ends, and the app's own database setting points there before anything imports the app.
The ledger is invented. It prints timings and statement counts only; `--json FILE` keeps them.

    cd backend && uv run python -m scripts.measure_hot_paths [--rows 26000] [--months 36] [--places] [--json FILE]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import sys
import tempfile
import time
from collections.abc import AsyncIterator, Awaitable
from contextlib import asynccontextmanager
from datetime import date, timedelta
from pathlib import Path
from typing import Any

IBAN_INDEX = "ix_transactions_counterparty_iban_normalized"
ALIAS_INDEX = "ix_merchant_aliases_merchant_id"
_DROP = {
    IBAN_INDEX: "DROP INDEX IF EXISTS ix_transactions_counterparty_iban_normalized",
    ALIAS_INDEX: "DROP INDEX IF EXISTS ix_merchant_aliases_merchant_id",
}
#: What every IBAN question compares, as SQLAlchemy writes it for SQLite.
IBAN_QUESTION = "upper(replace(transactions.counterparty_iban"

ACCOUNT = "acc_hot_paths"
SPEND_CATEGORIES = ("cat_groceries", "cat_dining", "cat_transport")
ANSWER_CATEGORY = "cat_personal_care"
LEDGER_CATEGORIES = ("cat_uncategorized", "cat_internal", *SPEND_CATEGORIES, ANSWER_CATEGORY)
#: What each spend category is budgeted every month, so the dashboard's breakdown walks a board.
MONTHLY_BUDGET = 500.0
#: The first row of the second counterparty, whose IBAN is spelled with spaces on this row.
ANSWER_ROW = "hot-000001"
ROWS_PER_PARTY = 50
IBAN_SCANS = 100


class _Meter:
    """What one engine sent: every statement, and the IBAN questions among them with their values."""

    def __init__(self) -> None:
        self.statements = 0
        self.lookups: list[tuple[str, Any]] = []

    def reset(self) -> None:
        self.statements = 0
        self.lookups = []

    def seen(
        self, conn: Any, cursor: Any, statement: str, parameters: Any, context: Any, executemany: bool
    ) -> None:
        self.statements += 1
        if IBAN_QUESTION in statement and not statement.startswith("EXPLAIN"):
            self.lookups.append((statement, parameters))


@asynccontextmanager
async def _database(path: Path, meter: _Meter | None = None) -> AsyncIterator[Any]:
    """A session on one scratch file, with the app's own engine settings and connection pragmas."""
    from sqlalchemy import event
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
    from sqlalchemy.pool import NullPool

    from app.core.database import _configure_sqlite_pragmas

    engine = create_async_engine(
        f"sqlite+aiosqlite:///{path}",
        connect_args={"check_same_thread": False, "timeout": 30},
        poolclass=NullPool,
    )
    event.listen(engine.sync_engine, "connect", _configure_sqlite_pragmas)
    if meter is not None:
        event.listen(engine.sync_engine, "before_cursor_execute", meter.seen)
    session = AsyncSession(engine, expire_on_commit=False, autoflush=False)
    try:
        yield session
    finally:
        await session.close()
        await engine.dispose()


def _copy(seed: Path, to: Path) -> Path:
    for suffix in ("", "-wal"):
        if Path(f"{seed}{suffix}").exists():
            shutil.copyfile(f"{seed}{suffix}", f"{to}{suffix}")
    return to


def _discard(path: Path) -> None:
    for suffix in ("", "-wal", "-shm"):
        Path(f"{path}{suffix}").unlink(missing_ok=True)


async def _create_schema(path: Path) -> None:
    import app.models  # noqa: F401 — registers every table on the metadata
    from app.models.base import Base

    async with _database(path) as session:
        await (await session.connection()).run_sync(Base.metadata.create_all)
        await session.commit()


async def _drop(session: Any, index: str) -> None:
    from sqlalchemy import text

    await session.execute(text(_DROP[index]))
    await session.commit()


async def _timed(meter: _Meter, work: Awaitable[Any]) -> dict[str, Any]:
    """Seconds and statements for one awaited piece of work; the meter counts from here on."""
    meter.reset()
    started = time.perf_counter()
    await work
    return {"seconds": time.perf_counter() - started, "statements": meter.statements}


async def _stalled(meter: _Meter, work: Awaitable[Any]) -> dict[str, Any]:
    """`_timed`, and the longest the event loop went between two turns of a 10 ms ticker."""
    longest = 0.0
    running = True

    async def tick() -> None:
        nonlocal longest
        last = time.perf_counter()
        while running:
            await asyncio.sleep(0.01)
            now = time.perf_counter()
            longest = max(longest, now - last)
            last = now

    ticker = asyncio.create_task(tick())
    try:
        measured = await _timed(meter, work)
    finally:
        running = False
        await ticker
    return {**measured, "longest_stall_seconds": longest}


def _month(index: int) -> tuple[int, int]:
    """The `index`-th month counted from January 2023, as (year, month)."""
    return 2023 + index // 12, index % 12 + 1


def _iban_of(party: int) -> str:
    """The counterparty IBAN of one synthetic party, as the memory keys it."""
    return f"NL{10 + party % 90:02d}HOTP{party:010d}"


async def _seed_ledger(path: Path, *, rows: int, months: int) -> tuple[list[str], list[str]]:
    """`rows` payments over `months` months, fifty to a counterparty, each counterparty on an IBAN
    of its own that every other row spells with spaces, as some feeds do; every spend category
    budgeted, with an envelope in every month. Returns the months and the IBANs."""
    from sqlalchemy import insert

    from app.models.account import Account
    from app.models.budget_envelope import BudgetEnvelope
    from app.models.category import Category
    from app.models.money_minor_writer import minor_of
    from app.models.transaction import Transaction

    await _create_schema(path)
    parties = max(2, rows // ROWS_PER_PARTY)
    keys = [f"{year:04d}-{month:02d}" for year, month in map(_month, range(months))]
    async with _database(path) as session:
        session.add_all(
            Category(
                id=cid, name=cid, monthly_budget=MONTHLY_BUDGET if cid in SPEND_CATEGORIES else 0.0
            )
            for cid in LEDGER_CATEGORIES
        )
        session.add(Account(id=ACCOUNT, iban="NL00HOTP0000000001", name="Hot paths", balance=0.0,
                            currency="EUR", is_active=True, is_manual=False, is_own_account=True))
        await session.flush()
        session.add_all(
            BudgetEnvelope(id=f"env-{key}-{cid}", month_key=key, category_id=cid,
                           budgeted_amount=MONTHLY_BUDGET, status="open")
            for key in keys
            for cid in SPEND_CATEGORIES
        )
        batch: list[dict[str, Any]] = []
        for i in range(rows):
            party = i % parties
            iban = _iban_of(party)
            year, month = _month(i % months)
            day = date(year, month, 1 + (i // months) % 28)
            amount = -round(5 + (i % 200) * 0.37, 2)
            batch.append({
                "id": f"hot-{i:06d}",
                "account_id": ACCOUNT,
                "booking_date": day,
                "value_date": day,
                "amount": amount,
                "amount_minor": minor_of(amount, "EUR"),  # a Core insert passes no writer event (#1852)
                "currency": "EUR",
                "counterparty_name": f"Store{party:05d}",
                "counterparty_iban": " ".join(iban[k:k + 4] for k in range(0, len(iban), 4)) if i % 2 else iban,
                "description": "Card payment",
                "category_id": SPEND_CATEGORIES[party % len(SPEND_CATEGORIES)],
                "categorization_source": "ml",
            })
            if len(batch) == 1_000:
                await session.execute(insert(Transaction), batch)
                batch = []
        if batch:
            await session.execute(insert(Transaction), batch)
        await session.commit()
    return keys, [_iban_of(party) for party in range(parties)]


async def _on_index(session: Any, asked: list[tuple[str, Any]]) -> int:
    """How many of these IBAN questions SQLite answers through the expression index."""
    connection = await session.connection()
    hits = 0
    for statement, parameters in asked:
        plan = await connection.exec_driver_sql("EXPLAIN QUERY PLAN " + statement, tuple(parameters))
        hits += any(IBAN_INDEX in str(step[-1]) for step in plan.all())
    return hits


async def _iban(scratch: Path, seed: Path, ibans: list[str], *, index: bool) -> dict[str, Any]:
    """The shared-IBAN count for up to a hundred of the ledger's IBANs: milliseconds per scan, and
    how many of the scans SQLite reads through the expression index."""
    from app.services.merchant_lookup import distinct_merchants_on_iban

    asked = ibans[:IBAN_SCANS]
    path = _copy(seed, scratch / f"iban-{index}.db")
    meter = _Meter()
    async with _database(path, meter) as session:
        if not index:
            await _drop(session, IBAN_INDEX)

        async def every_scan() -> None:
            for iban in asked:
                await distinct_merchants_on_iban(session, iban)

        measured = await _timed(meter, every_scan())
        questions = list(meter.lookups)
        measured["scans"] = len(asked)
        measured["ms_per_scan"] = measured["seconds"] * 1000 / len(asked)
        measured["lookups"] = len(questions)
        measured["lookups_on_index"] = await _on_index(session, questions)
    _discard(path)
    return measured


async def _answer(scratch: Path, seed: Path, *, index: bool) -> dict[str, Any]:
    """One answered row on an IBAN, filed the way the transaction screen files it; the fastest of
    three fresh copies."""
    from app.models.transaction import Transaction
    from app.services.categorization_governance import record_feedback

    runs = []
    for attempt in range(3):
        path = _copy(seed, scratch / f"answer-{index}-{attempt}.db")
        meter = _Meter()
        async with _database(path, meter) as session:
            if not index:
                await _drop(session, IBAN_INDEX)
            row = await session.get(Transaction, ANSWER_ROW)
            assert row is not None, "the seeded ledger has no row to answer"
            previous = row.category_id
            row.category_id = ANSWER_CATEGORY
            row.is_manual_override = True
            row.is_locked_by_user = True
            await session.flush()
            measured = await _timed(meter, record_feedback(
                session, transaction_id=ANSWER_ROW, previous_category_id=previous,
                corrected_category_id=ANSWER_CATEGORY, feedback_source="user_override",
            ))
            asked = list(meter.lookups)
            measured["lookups"] = len(asked)
            measured["lookups_on_index"] = await _on_index(session, asked)
            await session.commit()
        _discard(path)
        runs.append(measured)
    return min(runs, key=lambda run: run["seconds"])


async def _resort(scratch: Path, seed: Path, *, index: bool) -> dict[str, Any]:
    """A re-sort of the whole ledger, as the settings screen starts one."""
    from app.services.categorization import recategorize_all

    path = _copy(seed, scratch / f"resort-{index}.db")
    meter = _Meter()
    async with _database(path, meter) as session:
        if not index:
            await _drop(session, IBAN_INDEX)
        measured = await _timed(meter, recategorize_all(session, refresh_subscriptions=False))
        measured["lookups"] = len(meter.lookups)
    _discard(path)
    return measured


async def _walk(scratch: Path, seed: Path, months: list[str]) -> dict[str, Any]:
    """The envelope walk's spend: every month in one pass now, one month at a time before."""
    from app.services import exact_figures
    from app.services.budget_envelopes import (
        _sum_spending_by_month_in_base,
        _sum_spending_for_month_in_base,
        board_subtrees,
    )
    from app.services.budget_rollover import derive_available_series_in_base

    ids = list(SPEND_CATEGORIES)
    path = _copy(seed, scratch / "walk.db")
    meter = _Meter()
    async with _database(path, meter) as session:
        subtrees = await board_subtrees(session, ids)
        conversion = await exact_figures.conversion(session)

        async def month_by_month() -> None:
            for month in months:
                await _sum_spending_for_month_in_base(
                    session, month, ids, *conversion, subtrees=subtrees
                )

        async def in_one_pass() -> None:
            await _sum_spending_by_month_in_base(
                session, months[0], months[-1], ids, *conversion, subtrees=subtrees
            )

        after = await _timed(meter, in_one_pass())
        before = await _timed(meter, month_by_month())
        whole = await _timed(meter, derive_available_series_in_base(
            session, category_ids=ids, first_month=months[0], last_month=months[-1],
            **conversion._asdict(),
        ))
    _discard(path)
    return {"after": after, "before": before, "whole_walk": whole}


async def _categories(scratch: Path, seed: Path, months: list[str]) -> dict[str, Any]:
    """The dashboard's category breakdown over the last month, the last three and the last twelve,
    each on a session that starts empty, so no span inherits the rows another one loaded."""
    from app.api.v1.endpoints.dashboard import get_categories
    from app.models.money_minor_triggers import BASE_CURRENCY_CACHE_KEY
    from app.services import fx
    from app.services.budget_envelopes import month_bounds

    _, end_exclusive = month_bounds(months[-1])
    to_date = end_exclusive - timedelta(days=1)
    path = _copy(seed, scratch / "categories.db")
    meter = _Meter()
    measured: dict[str, Any] = {}
    async with _database(path, meter) as session:
        for span in (1, 3, 12):
            if span > len(months):
                continue
            from_date, _ = month_bounds(months[-span])
            session.expunge_all()
            # The base currency a session reads once (#1849) is read again too: every span starts empty.
            session.info.pop(BASE_CURRENCY_CACHE_KEY, None)
            session.info.pop(fx._RATE_ROWS_KEY, None)  # and the rates it reads once (#2696)
            measured["1 month" if span == 1 else f"{span} months"] = await _timed(
                meter, get_categories(from_date=from_date, to_date=to_date, db=session)
            )
    _discard(path)
    return measured


async def _places(scratch: Path, *, index: bool) -> dict[str, Any]:
    """The places list on the shipped file: its first load, then a reload after a new version,
    beside the curated list every install holds."""
    from app.models.category import Category
    from app.services.merchant_fixture import adopt_places_seed, fixture_file, iter_fixture_records
    from app.services.merchant_seed import load_curated, seed_curated_merchants

    if not fixture_file().is_file():
        raise RuntimeError("the places fixture is not installed here; measure without --places")
    path = scratch / f"places-{index}.db"
    marker = scratch / f"places-{index}.state.json"
    categories = {str(r["category_id"]) for r in iter_fixture_records() if r.get("category_id")}
    categories |= set(load_curated())
    await _create_schema(path)
    meter = _Meter()
    async with _database(path, meter) as session:
        session.add_all(Category(id=cid, name=cid) for cid in sorted(categories))
        await session.commit()
        await seed_curated_merchants(session, commit_every=500)
        await session.commit()
        if not index:
            await _drop(session, ALIAS_INDEX)
        first = await _stalled(meter, adopt_places_seed(session, state=marker))
        # A marker from an older version: the next start retires every places row and loads anew.
        marker.write_text(
            json.dumps({"fixture_version": "older", "countries": [], "all_countries": True}),
            encoding="utf-8",
        )
        reload = await _stalled(meter, adopt_places_seed(session, state=marker))
    _discard(path)
    marker.unlink(missing_ok=True)
    return {"first_load": first, "reload": reload}


async def measure(scratch: Path, *, rows: int, months: int, places: bool) -> dict[str, Any]:
    """Every point, the repaired way first, on files in `scratch` that are gone when it returns."""
    report: dict[str, Any] = {"rows": rows, "months": months}
    seed = scratch / "ledger.db"
    try:
        keys, ibans = await _seed_ledger(seed, rows=rows, months=months)
        after = await _iban(scratch, seed, ibans, index=True)
        report["iban"] = {"after": after, "before": await _iban(scratch, seed, ibans, index=False)}
        after = await _answer(scratch, seed, index=True)
        report["answer"] = {"after": after, "before": await _answer(scratch, seed, index=False)}
        after = await _resort(scratch, seed, index=True)
        report["resort"] = {"after": after, "before": await _resort(scratch, seed, index=False)}
        report["walk"] = await _walk(scratch, seed, keys)
        report["categories"] = {"after": await _categories(scratch, seed, keys)}
    finally:
        _discard(seed)
    if places:
        after = await _places(scratch, index=True)
        report["places"] = {"after": after, "before": await _places(scratch, index=False)}
    return report


def _describe(result: dict[str, Any]) -> str:
    words = [f"{result['seconds'] * 1000:10.1f} ms", f"{result['statements']:7,d} statements"]
    if "ms_per_scan" in result:
        words.append(f"{result['ms_per_scan']:.3f} ms per scan")
    if "lookups_on_index" in result:
        words.append(
            f"IBAN questions through the index: {result['lookups_on_index']} of {result['lookups']}"
        )
    if "longest_stall_seconds" in result:
        words.append(f"longest event-loop stall {result['longest_stall_seconds'] * 1000:.0f} ms")
    return "  ".join(words)


def _print(report: dict[str, Any]) -> None:
    print(f"hot paths: {report['rows']:,} synthetic payments over {report['months']} months")
    for point in ("iban", "answer", "resort", "walk", "categories", "places"):
        for mode in ("before", "after", "whole_walk"):
            measured = report.get(point, {}).get(mode)
            if measured is None:
                continue
            steps = [("", measured)] if "seconds" in measured else list(measured.items())
            for step, result in steps:
                label = " ".join(part for part in (point, mode, step) if part)
                print(f"  {label:<30}{_describe(result)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Time the hot paths of #1378, before and after.")
    parser.add_argument("--rows", type=int, default=26_000, help="payments in the ledger (100 or more)")
    parser.add_argument("--months", type=int, default=36, help="months the payments span (1 to 600)")
    parser.add_argument("--places", action="store_true", help="also time the places list (minutes)")
    parser.add_argument("--json", type=Path, default=None, help="also write the report to this file")
    args = parser.parse_args(argv)
    if args.rows < 2 * ROWS_PER_PARTY or not 1 <= args.months <= 600:
        parser.error("--rows takes 100 or more and --months 1 to 600")
    scratch = Path(tempfile.mkdtemp(prefix="balance-hot-paths-"))
    # THE APP'S OWN DATABASE SETTING POINTS INTO THE SCRATCH DIRECTORY before anything imports the
    # app, so nothing measured here can reach the database an install's `.env` names.
    os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{scratch / 'unused.db'}"
    try:
        report = asyncio.run(measure(scratch, rows=args.rows, months=args.months, places=args.places))
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    _print(report)
    if args.json is not None:
        args.json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
