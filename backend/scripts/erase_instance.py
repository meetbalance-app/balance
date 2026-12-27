"""scripts/erase_instance.py — empty an instance of everything that belongs to its owner (#919).

Balance had no operation that removes a person's data: deleting a bank account, a conversation or a
remembered fact is not erasure. Self-hosted, deleting the box is erasure by construction; on a box
somebody else runs, it is this script, run by the operator on the owner's request (owner's decision
B, 20 September 2026: an operator script without UI, no endpoint before launch).

WHAT IT EMPTIES, and it is decided the other way round on purpose: EVERY table in the database is
emptied except the few named in ``KEPT`` below, each with the reason it holds nothing of the owner.
A table added next year is therefore erased by default; forgetting to list it errs toward erasure.
Three tables are handled row by row instead of emptied:

- ``categories`` keeps the tree every install ships with (``SHIPPED_CATEGORIES``) and returns it to
  its shipped state — names, parents, icons, and no budget, target, note, order or colour; every
  category the owner made is deleted;
- ``merchants`` / ``merchant_aliases`` keep the shipped dictionary and lose what the owner taught
  it (``source == "user"``), the same line the "forget what Balance learned" reset draws;
- ``app_settings`` loses every row but the waitlist's own two: its sealed key (#2080), without
  which the fingerprints kept with the waitlist match nothing again and an address that left could
  come back, and the date of the launch mail (#2145), from which the kept rows' last 30 days run.

And the files that hold the owner's data outside the database: attachments and the files behind
them, archived and shared reports, the daily database snapshots (each one IS the owner's data), the
statements an import stopped hard left waiting in ``import-uploads`` and the upload a restore
stopped hard left beside the database (``.restore-upload-*``), the
categorisation model trained on their transactions, the answers a model gave per counterparty
(``model_proposals.json``), the legacy Enable Banking session file with the ``.imported-*`` copies
it is renamed to, and the logs — the service's own, and ``backend/logs``, where the restore drill
and ``reset_manual_balances.py`` write — with the service's own drill folder beside the database
(``restore_drills``: its reports, and the database copies a drill stopped hard leaves in ``work/``).
A tracked ``.gitkeep`` stays: it is the repository's. So do
the two markers beside the database, which hold nothing of the owner's to read back: the places
list's fingerprint and the places model's one calibrated threshold.

WHAT IT DOES NOT REACH, said so the report can say it too: off-host copies of the snapshots
(`backup_offsite.sh` sends them to a remote this script cannot see), the systemd journal (root's to
read and to clear; this script runs as ``balance``), and the instance's own secrets
— ``backend/.env``, its copies in ``backend/.env-backups/`` (``data/env-backups/`` where the service
may not write there) and the Enable Banking key in ``data/certs/`` — which the instance needs to
start and which go with the host or container itself.

Run it with the services STOPPED — the app holds the database open and would write into it:

    sudo systemctl stop balance.service balance-frontend.service
    cd /opt/balance/backend
    setsid -w runuser -u balance -- .venv/bin/python -m scripts.erase_instance                           # counts only
    setsid -w runuser -u balance -- .venv/bin/python -m scripts.erase_instance --yes-erase-everything    # erases

The first run changes nothing and prints what the second would remove. After the second, the app
starts at the setup wizard, like a fresh install.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import (  # noqa: E402
    ATTACHMENTS_DIR,
    LEGACY_ATTACHMENTS_DIR,
    beside_database,
    data_dir,
    get_settings,
)
from app.core.logging import default_log_file  # noqa: E402 — after sys.path
from app.data.shipped_categories import EXCLUDED_FROM_CASHFLOW, SHIPPED_CATEGORIES  # noqa: E402
from app.models.category import INCOME_ROOT_ID, KIND_EXPENSE, KIND_INCOME  # noqa: E402
from app.services import import_task  # noqa: E402 — after sys.path
from app.services.backup_health import (  # noqa: E402 — after sys.path
    cli_drill_report_dir,
    drill_report_dir,
)
from app.services.waitlist import LAUNCH_SETTING  # noqa: E402 — after sys.path
from app.services.waitlist_key import KEY_SETTING  # noqa: E402 — after sys.path

#: The tables that hold nothing of the owner, and why. Everything else is emptied.
#:
#: ``city_coordinates`` is not one of them, though it reads like shipped data: nothing ships a row
#: into it, and every row it holds is a place the owner's own transactions had Balance look up
#: (``source = 'nominatim'``, before #1312) — their location history (#919).
KEPT: dict[str, str] = {
    "alembic_version": "the schema's revision, not data",
    "exchange_rates": "the ECB's public daily rates",
    "categorization_policy_versions": "which stages the engine runs, set by Balance, not by the owner",
    "waitlist_signups": "other people's addresses from the landing page, not the owner's",
    "waitlist_unsubscribes": "the fingerprints of other people's addresses that left the waitlist",
    "founding_surveys": "other people's answers from the landing page, not the owner's",
}
#: Handled row by row (see the module docstring), not emptied.
PARTIAL = ("categories", "merchants", "merchant_aliases", "app_settings")
#: The ``app_settings`` rows that are the waitlist's, not the owner's.
KEPT_SETTINGS = (KEY_SETTING, LAUNCH_SETTING)


@dataclass
class Report:
    rows: dict[str, int] = field(default_factory=dict)
    files: dict[str, int] = field(default_factory=dict)

    def lines(self, *, applied: bool) -> list[str]:
        verb = "removed" if applied else "would remove"
        out = [f"{name}: {verb} {count} row(s)" for name, count in sorted(self.rows.items()) if count]
        out += [f"{where}: {verb} {count} file(s)" for where, count in sorted(self.files.items()) if count]
        out.append(
            f"kept, holding nothing of the owner: {', '.join(sorted(KEPT))}, "
            "and the waitlist's key and launch date in app_settings"
        )
        out.append(
            "not reached: off-host copies of the snapshots, the systemd journal (root clears it), "
            "and the instance's own secrets "
            "(backend/.env, its copies in backend/.env-backups/ or, where the service may not write "
            "there, data/env-backups/, and data/certs/) — those go with the host."
        )
        return out


def _database_path() -> Path:
    url = get_settings().DATABASE_URL
    if ":memory:" in url:
        raise SystemExit("erase_instance: the configured database is in memory — nothing to erase")
    return Path(url.replace("sqlite+aiosqlite:///", ""))


def _tables(db: sqlite3.Connection) -> list[str]:
    """Every table to judge: real tables and virtual ones, never a virtual table's shadow tables —
    those belong to their FTS table, and deleting from them directly corrupts it."""
    rows = db.execute("SELECT name, sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()
    virtual = [name for name, sql in rows if (sql or "").upper().startswith("CREATE VIRTUAL TABLE")]
    return sorted(name for name, _ in rows if not any(name.startswith(f"{v}_") for v in virtual))


def _count(db: sqlite3.Connection, sql: str, params: tuple = ()) -> int:  # noqa: ANN001
    return int(db.execute(sql, params).fetchone()[0])


def _files_under(root: Path) -> list[Path]:
    """The files under a directory, or the root itself when it is a file. A ``.gitkeep`` stays: it
    is tracked, the repository's placeholder, and deleting it would leave the checkout dirty."""
    if root.is_file():
        return [root]
    return [p for p in root.rglob("*") if p.is_file() and p.name != ".gitkeep"] if root.is_dir() else []


def file_roots() -> dict[str, list[Path]]:
    """Where the owner's files live on this install, read from the settings the service uses."""
    settings = get_settings()
    session_file = Path(settings.ENABLE_BANKING_SESSION_FILE)
    return {
        "attachments": [ATTACHMENTS_DIR, LEGACY_ATTACHMENTS_DIR],
        "report archives": [Path(settings.REPORT_ARCHIVE_DIR)],
        "shared reports": [Path(settings.REPORT_SHARE_MOCK_DIR)],
        "database snapshots": [data_dir() / "backups"],
        # The statements an import stopped hard left waiting (#1541, #2022).
        "parked imports": [import_task.UPLOAD_ROOT],
        # The service's structured log and its rotations; and `backend/logs`, where the restore drill
        # writes and `reset_manual_balances.py` leaves a CSV of account names, IBANs and balances.
        "logs": [default_log_file().parent, cli_drill_report_dir()],
        # The service's own drill, beside the database: its reports, and in `work/` the two full
        # database copies a drill stopped hard leaves (#2102).
        "restore drills": [drill_report_dir()],
        # The legacy session file and the `.imported-<stamp>` copies it is renamed to once read
        # (#1098): session ids, account names, IBANs. Left behind it is worse than a leftover — the
        # sessions table is empty now, and an empty table is when the next start imports the file.
        "bank session file": [session_file, *session_file.parent.glob(f"{session_file.name}.imported-*")],
    }


def erase(database: Path, roots: dict[str, list[Path]], *, apply: bool) -> Report:
    """Count — and with ``apply``, remove — everything of the owner's. One transaction for the
    database, so a failure leaves it as it was; the files go only after the commit. ``roots`` is
    handed in rather than read here, so nothing but the caller decides which directories are
    touched."""
    report = Report()
    db = sqlite3.connect(str(database), timeout=30)
    try:
        db.execute("PRAGMA foreign_keys = OFF")
        shipped = {row[0]: row for row in SHIPPED_CATEGORIES}
        placeholders = ",".join("?" for _ in shipped)
        for name in _tables(db):
            if name in KEPT or name in PARTIAL:
                continue
            report.rows[name] = _count(db, f'SELECT count(*) FROM "{name}"')  # noqa: S608 — names from sqlite_master
            if apply:
                db.execute(f'DELETE FROM "{name}"')  # noqa: S608 — names from sqlite_master
        report.rows["categories"] = _count(
            db, f"SELECT count(*) FROM categories WHERE id NOT IN ({placeholders})", tuple(shipped)  # noqa: S608
        )
        report.rows["merchant_aliases"] = _count(db, "SELECT count(*) FROM merchant_aliases WHERE source = 'user'")
        report.rows["merchants"] = _count(db, "SELECT count(*) FROM merchants WHERE source = 'user'")
        report.rows["app_settings"] = _count(db, "SELECT count(*) FROM app_settings WHERE key NOT IN (?, ?)", KEPT_SETTINGS)
        if apply:
            db.execute("DELETE FROM app_settings WHERE key NOT IN (?, ?)", KEPT_SETTINGS)
            db.execute(f"DELETE FROM categories WHERE id NOT IN ({placeholders})", tuple(shipped))  # noqa: S608
            for cid, cname, parent, icon, is_system in SHIPPED_CATEGORIES:
                db.execute(
                    "UPDATE categories SET name = ?, parent_id = ?, icon = ?, is_system = ?, color = NULL, "
                    "monthly_budget = 0, monthly_budget_minor = 0, target_amount = NULL, "
                    "target_amount_minor = NULL, target_type = NULL, target_date = NULL, "
                    "target_due_day = NULL, target_snoozed_month = NULL, note = NULL, rollover_enabled = 0, "
                    "is_archived = 0, is_hidden_from_budgets = 0, sort_order = NULL, "
                    "is_excluded_from_cashflow = ?, kind = ? WHERE id = ?",
                    # `kind` too (#1042): this UPDATE bypasses the ORM listener that keeps it.
                    (cname, parent, icon, int(is_system), int(cid in EXCLUDED_FROM_CASHFLOW),
                     KIND_INCOME if INCOME_ROOT_ID in (cid, parent) else KIND_EXPENSE, cid),
                )
            db.execute("DELETE FROM merchant_aliases WHERE source = 'user'")
            db.execute("DELETE FROM merchants WHERE source = 'user'")
            db.commit()
            db.execute("VACUUM")  # the deleted pages still hold the rows until the file is rewritten
    finally:
        db.close()

    # The files. Each directory is emptied, not removed: the service expects to find it.
    # The model (`categorization_ml.model_file()`): beside the database, named after it for any but
    # `balance.db` (#2100), and under the bare name every database's model had before that.
    models = {beside_database(database, "categorization_model.pkl"), database.parent / "categorization_model.pkl"}
    # The answers a model gave, one per counterparty keyed by its name or IBAN, and the copy a write
    # cut off halfway leaves (`model_answers.cache_path()`): named as the model is since #2143.
    answers = {beside_database(database, "model_proposals.json"), database.parent / "model_proposals.json"}
    targets = {where: [f for root in dirs for f in _files_under(root)] for where, dirs in roots.items()}
    # Each with its HMAC (`categorization_ml.signature_file()`, #1770), and the copies a retrain cut off
    # halfway leaves: `_fit_and_persist` writes `.tmp` first (#1555), the signature's as well (#1780).
    targets["categorisation model"] = []
    for model in sorted(models):
        signature = model.with_name(model.name + ".hmac")
        targets["categorisation model"] += [
            p for p in (model, model.with_suffix(".tmp"), signature, signature.with_name(signature.name + ".tmp"))
            if p.is_file()
        ]
    targets["model answers"] = [
        p for answer in sorted(answers) for p in (answer, answer.with_suffix(".json.tmp")) if p.is_file()
    ]
    # An upload a restore stopped hard left beside the database, and its `.tgz`/`.sqlite` (#2022).
    targets["restore uploads"] = [p for p in database.parent.glob(".restore-upload-*") if p.is_file()]
    for where, paths in targets.items():
        report.files[where] = len(paths)
        if apply:
            for path in paths:
                path.unlink()
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Erase everything this instance holds about its owner (#919).")
    parser.add_argument(
        "--yes-erase-everything",
        action="store_true",
        help="Actually erase. Without it, nothing changes and the counts are printed.",
    )
    args = parser.parse_args(argv)
    database = _database_path()
    if not database.exists():
        raise SystemExit(f"erase_instance: no database at {database}")
    report = erase(database, file_roots(), apply=args.yes_erase_everything)
    for line in report.lines(applied=args.yes_erase_everything):
        print(line)
    if not args.yes_erase_everything:
        print("Nothing was changed. Stop the services, then run again with --yes-erase-everything.")
    else:
        print("Erased. The next start opens the setup wizard.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
