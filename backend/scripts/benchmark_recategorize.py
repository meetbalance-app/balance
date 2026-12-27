"""Time one full re-sort of a ledger: the benchmark #1533 is judged by.

THE ACCEPTANCE (#1533): a full re-sort of the owner's ~26,000 rows in under 30 seconds. On a copy of
production on 25 September 2026 it took 67 s on a quiet host and 110–127 s on a busy one. This times
the call the re-sort task, a reset and the rematch after an account change make —
`recategorize_all` over the whole table — and nothing around it.

IT NEVER WRITES THE DATABASE IT IS GIVEN. A re-sort writes a category and a decision for every row,
so every run starts from a fresh copy in a work directory of its own, taken with SQLite's backup
API, beside the files the engine reads next to a database: the reader's model, the places model's
calibration and the external model's stored answers. The app's data directory points there too, so
nothing the run writes lands beside a live service. The directory is removed at the end, whatever
happened. Give it a copy of production, or the live file when run as the service user: the backup
reads one consistent snapshot next to a running service.

    cd backend && uv run python -m scripts.benchmark_recategorize --db /path/to/balance.db
    cd backend && uv run python -m scripts.benchmark_recategorize --db /path/to/balance.db --runs 3

Prints which models it found, then per run the wall and CPU time and the host's load, and no figure
read from the ledger (code scanning reads one in the output as data leaving); exits 1 when the median run is slower than ``--limit-s`` (30 by default) and 2 when
the database cannot be read. ``--workdir`` puts the copies on a disk of your choosing; the default is
the system's temporary directory, which may live in memory.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import shutil
import sqlite3
import statistics
import sys
import tempfile
import time
from pathlib import Path

LIMIT_S = 30.0
# What the engine reads beside a database: the reader's model (`categorization_ml.model_file`), the
# signature it is loaded by (`categorization_ml.signature_file`), the places model's calibrated
# threshold (`places_model.state_path`) and the external model's stored answers
# (`model_answers.cache_path`), each named after the database unless it is `balance.db`
# (`config.beside_database`; #2152, #2175: a source of another name kept its own behind).
NAMED_AFTER_THE_DB = (
    "categorization_model.pkl",
    "categorization_model.pkl.hmac",
    "places_model.state.json",
    "model_proposals.json",
)


def fresh_copy(source: Path, workdir: Path) -> Path:
    """A consistent copy of ``source`` in ``workdir``, with the files the engine reads beside it."""
    target = workdir / "balance.db"
    for stale in (target, workdir / "balance.db-wal", workdir / "balance.db-shm"):
        stale.unlink(missing_ok=True)
    # `money_parity.copy_database`'s rule: plain `mode=ro` makes a `-wal` and `-shm` beside it.
    real = source.resolve()
    flags = "mode=ro" if Path(f"{real}-wal").exists() else "mode=ro&immutable=1"
    src = sqlite3.connect(f"{real.as_uri()}?{flags}", uri=True)
    try:
        dst = sqlite3.connect(target)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    from app.core.config import beside_database

    for name in NAMED_AFTER_THE_DB:
        if (origin := beside_database(source, name)).is_file():
            shutil.copy2(origin, beside_database(target, name))
    return target


async def run(source: Path, workdir: Path, runs: int) -> list[float]:
    """Time ``runs`` full re-sorts, each on a fresh copy; the wall time of each, in seconds."""
    # Everything the app derives from its database and its data directory (the session, the files
    # beside the database, anything a module writes) follows these two, so both point into the work
    # directory before the app is imported, by the copy's naming of the files beside it too.
    os.environ["BALANCE_DATA_DIR"] = str(workdir)
    os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{workdir / 'balance.db'}"
    fresh_copy(source, workdir)
    from app.core.database import AsyncSessionLocal, engine
    from app.services import categorization_ml, places_model
    from app.services.categorization import recategorize_all

    threshold = places_model.auto_threshold()
    print(
        f"reader's model {'present' if categorization_ml.model_file().is_file() else 'absent'}; "
        f"places model {'present' if places_model.available() else 'absent'}, "
        f"{'not calibrated' if threshold is None else f'threshold {threshold:.2f}'}"
    )
    walls: list[float] = []
    try:
        for n in range(1, runs + 1):
            if n > 1:
                fresh_copy(source, workdir)
            load = os.getloadavg()[0]
            cpu_started, wall_started = time.process_time(), time.perf_counter()
            async with AsyncSessionLocal() as session:
                await recategorize_all(session)
            wall = time.perf_counter() - wall_started
            walls.append(wall)
            print(
                f"run {n}: wall {wall:.1f} s, "
                f"cpu {time.process_time() - cpu_started:.1f} s, load {load:.2f}"
            )
    finally:
        await engine.dispose()
    return walls


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--db", type=Path, required=True, help="the database to time; it is copied, never written")
    parser.add_argument("--runs", type=int, default=1, help="runs, each on a fresh copy (default 1)")
    parser.add_argument("--limit-s", type=float, default=LIMIT_S, help="the median run must stay under this (default 30)")
    parser.add_argument("--workdir", type=Path, default=None, help="where the copies go (default: the system's temporary directory)")
    args = parser.parse_args()
    source = args.db.resolve()
    if not source.is_file():
        print(f"benchmark: {source} is not a file", file=sys.stderr)
        return 2
    workdir = Path(tempfile.mkdtemp(prefix="balance-benchmark-", dir=args.workdir))
    try:
        walls = asyncio.run(run(source, workdir, max(1, args.runs)))
    except sqlite3.Error as exc:
        print(f"benchmark: cannot read {source}: {exc}", file=sys.stderr)
        return 2
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    median = statistics.median(walls)
    print(f"median {median:.1f} s: {'under' if median < args.limit_s else 'OVER'} the {args.limit_s:.0f} s limit")
    return 0 if median < args.limit_s else 1


if __name__ == "__main__":
    sys.exit(main())
