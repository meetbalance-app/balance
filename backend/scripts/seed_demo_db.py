"""
scripts/seed_demo_db.py — Seed the persistent demo database.

Creates (or overwrites) ``balance_demo.db`` next to the main DB, runs all
Alembic migrations on it, creates a demo user (username: demo / password:
balance, no TOTP), and populates it with synthetic demo data from
``app.services.demo_data._build_dataset``. With ``--household us`` it seeds the
American household (``app.services.demo_household_us``, #1822) into
``balance_demo_us.db`` instead, and with ``--household tight`` the family on a tight budget
(``app.services.demo_household_tight``), which only the recorded demo on the website asks for.

Called from ``app/main.py`` at startup when ``DEMO_INSTANCE=true``, once per
household.

Usage (manual):
    cd /opt/balance/backend
    python -m scripts.seed_demo_db [--household nl|us|tight]
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

# Ensure backend/ is on sys.path when invoked directly or via importlib.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core import security
from app.models.auth import AuthUser
from app.services.demo_data import (
    DEMO_ARCHIVE_FILES,
    RECORDED_HOUSEHOLDS,
    _demo_db_url,
    _month_anchor,
    build_household,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _one_page_pdf(title: str, subtitle: str) -> bytes:
    """A real, openable PDF of two lines — the smallest artefact that is not a broken download.

    WHY BYTES AND NOT A ROW ALONE. `_seed_report_products` writes the `report_archives` rows and
    names the files; without the files every entry in the demo's archive is a 404 on click, which
    teaches a visitor that the feature is broken rather than that it exists. This is the other
    half, and it lives here because writing to disk is a side effect a DATA seeder must not have.

    IT IS ASSEMBLED RATHER THAN TEMPLATED because a PDF's cross-reference table is a list of byte
    offsets: hard-coding them makes a file that opens today and breaks the first time a caption
    changes length. Offsets are counted from the objects actually emitted.
    """

    def esc(s: str) -> str:
        # A PDF string escapes exactly three characters, and the backslash goes first or it
        # doubles the two it just wrote.
        return s.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")

    stream = (
        f"BT /F1 22 Tf 72 742 Td ({esc(title)}) Tj ET\n"
        f"BT /F1 12 Tf 72 716 Td ({esc(subtitle)}) Tj ET\n"
    ).encode("latin-1", "replace")

    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"endstream",
    ]

    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += str(number).encode() + b" 0 obj\n" + body + b"\nendobj\n"

    start_xref = len(out)
    out += b"xref\n0 " + str(len(objects) + 1).encode() + b"\n0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (
        b"trailer\n<< /Size " + str(len(objects) + 1).encode() + b" /Root 1 0 R >>\n"
        b"startxref\n" + str(start_xref).encode() + b"\n%%EOF\n"
    )
    return bytes(out)


def _write_demo_archive_files() -> int:
    """Put a readable PDF behind every archive row the dataset writes. Returns how many.

    Idempotent and non-fatal: the demo is re-seeded at every start, and a box where the archive
    directory cannot be written is a box with an archive list that 404s — worth a line on stderr,
    never worth refusing to seed the database.
    """
    from app.core.config import get_settings
    from app.core.timezone import today_local

    archive_dir = get_settings().REPORT_ARCHIVE_DIR
    try:
        archive_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:  # pragma: no cover — a read-only mount, reported not raised
        print(f"[demo] report archive directory not writable ({exc}); rows will have no files")
        return 0

    today = today_local()
    written = 0
    for months_back, title in DEMO_ARCHIVE_FILES:
        anchor = _month_anchor(today, months_back)
        path = archive_dir / f"monthly-overview-{anchor:%Y%m}-demo.pdf"
        try:
            path.write_bytes(_one_page_pdf(title, f"{anchor:%B %Y} · Balance demo data"))
        except OSError as exc:  # pragma: no cover — same reason as above
            print(f"[demo] could not write {path.name} ({exc})")
            continue
        written += 1
    return written


def _empty_what_visitors_left() -> None:
    """Empty the receipt and report folders in the demo's own data folder.

    WHY (#2017). A visitor's receipt and exported report are files, and the reseed replaced only the
    database, so they stayed for good, on the disk the operator's database lies on. ONLY IN THE
    DEMO'S OWN ENVIRONMENT (`_is_demo_subprocess`), and only a folder inside its data folder: run by
    hand in the operator's environment, these folders hold the operator's own receipts and reports.
    The archive's seeded PDFs are written again after the rows (`_write_demo_archive_files`).
    """
    import shutil

    from app.api.deps import _is_demo_subprocess
    from app.core.config import ATTACHMENTS_DIR, data_dir, get_settings

    if not _is_demo_subprocess():
        return
    root = data_dir().resolve()
    for folder in (ATTACHMENTS_DIR, get_settings().REPORT_ARCHIVE_DIR):
        path = folder.resolve()
        if root not in path.parents or not path.is_dir():
            continue
        try:
            shutil.rmtree(path)
        except OSError as exc:  # pragma: no cover — reported, never worth refusing the seed
            print(f"[demo] could not empty {path.name} ({exc})")


async def seed_demo_db(demo_db_url: str, household: str = "nl") -> None:
    """Idempotently seed the demo database at *demo_db_url* with *household*'s data."""
    # ── 1. Resolve the file path and wipe any stale demo DB ─────────────────
    db_path_str = demo_db_url.replace("sqlite+aiosqlite:///", "")
    db_path = Path(db_path_str)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    # Always start fresh — demo data is fully synthetic and deterministic.
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(db_path) + suffix)
        if p.exists():
            p.unlink()
    # Nor do the files the day's visitors left in the demo's data folder survive the reset.
    _empty_what_visitors_left()

    # ── 2. Create all tables directly via SQLAlchemy metadata ────────────────
    # We use Base.metadata.create_all instead of Alembic so we don't have to
    # fight with env.py's lru_cached get_settings() reading the wrong DB URL.
    # Then we stamp the demo DB with the current Alembic head so future
    # `alembic current` checks don't flag drift.
    from alembic.config import Config

    import app.models  # noqa: F401 — register all ORM models on Base.metadata
    from alembic import command as alembic_command
    from app.models.base import Base

    init_engine = create_async_engine(
        demo_db_url,
        connect_args={"check_same_thread": False},
    )
    async with init_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await init_engine.dispose()

    # Stamp demo DB with alembic head so drift checks pass.
    original_db_url = os.environ.get("DATABASE_URL")  # None if not set in environ
    os.environ["DATABASE_URL"] = demo_db_url
    try:
        from app.core.config import get_settings
        get_settings.cache_clear()

        def _stamp() -> None:
            cfg = Config(str(BACKEND_DIR / "alembic.ini"))
            cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
            cfg.set_main_option("sqlalchemy.url", demo_db_url)
            alembic_command.stamp(cfg, "head")

        await asyncio.to_thread(_stamp)
    finally:
        # Only restore if DATABASE_URL was explicitly set in environ before.
        # If it was only in .env, removing it lets Pydantic re-read .env correctly.
        if original_db_url is not None:
            os.environ["DATABASE_URL"] = original_db_url
        else:
            del os.environ["DATABASE_URL"]
        from app.core.config import get_settings
        get_settings.cache_clear()

    # ── 3. Seed demo data + demo user ────────────────────────────────────────
    engine = create_async_engine(
        demo_db_url,
        connect_args={"check_same_thread": False},
    )
    maker = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )

    async with maker() as session:
        # Create demo user if not already present
        from sqlalchemy import select

        existing = await session.execute(select(AuthUser).limit(1))
        existing_user = existing.scalar_one_or_none()
        if existing_user is None:
            user = AuthUser(
                username="demo",
                password_hash=security.hash_password("balance"),
            )
            session.add(user)
        else:
            # Always ensure the password is correct (handles stale demo DBs)
            existing_user.password_hash = security.hash_password("balance")
            session.add(existing_user)

        # Seed synthetic transactions, accounts, categories, etc.
        await session.run_sync(build_household, household)
        await session.commit()

    # The bytes behind the archive rows the dataset just wrote. After the commit, because a
    # file with no row is litter and a row with no file is a 404 — this order leaves at worst
    # the second, which the function reports.
    _write_demo_archive_files()

    await engine.dispose()


if __name__ == "__main__":
    import app.models  # noqa: F401 — register all models
    from app.core.config import get_settings

    parser = argparse.ArgumentParser(description="Seed a demo household's database.")
    parser.add_argument("--household", choices=RECORDED_HOUSEHOLDS, default="nl")
    args = parser.parse_args()

    from app.api.deps import _is_demo_subprocess

    settings = get_settings()
    # In the demo's own process (`main.demo_subprocess_env`) the database named IS the demo's; in
    # any other it is the operator's, and the demo's lies beside it (#2100).
    url = settings.DATABASE_URL if _is_demo_subprocess() else _demo_db_url(settings.DATABASE_URL, args.household)
    print(f"Seeding demo database ({args.household}): {url}")
    asyncio.run(seed_demo_db(url, args.household))
    print("Done.")
