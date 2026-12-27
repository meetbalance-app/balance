from __future__ import annotations

import argparse
import json
import sqlite3
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from app.services import backup_cipher
from scripts.backup_copy import installation_secret_key

DEFAULT_DB_PATH = Path(__file__).resolve().parents[1] / "data" / "balance.db"
DEFAULT_LOG_DIR = Path(__file__).resolve().parents[1] / "logs"
CORE_TABLES = [
    "accounts",
    "categories",
    "transactions",
    "rules",
    "net_worth_snapshots",
]


@dataclass
class RestoreDrillReport:
    started_at: str
    source_db: str
    backup_db: str
    restored_db: str
    integrity_check: str
    source_counts: dict[str, int]
    restored_counts: dict[str, int]
    status: str


def _row_counts(conn: sqlite3.Connection, tables: list[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    cur = conn.cursor()
    for table in tables:
        cur.execute(f"SELECT COUNT(*) FROM {table}")  # noqa: S608 — hardcoded identifiers only; no user input reaches the query
        counts[table] = int(cur.fetchone()[0])
    return counts


def run_restore_drill(
    source_db: Path, output_path: Path, work_dir: Path | None = None, secret_key: str | None = None
) -> RestoreDrillReport:
    """Copy, restore and verify a database, writing a JSON report.

    ``work_dir`` chooses where the two intermediate copies live, else beside the source: never the
    temp directory, a ``PrivateTmp`` tmpfs (RAM) under the service, ~880 MB for a 438 MB database,
    and a plaintext ledger in /tmp for a CLI drill of the live one (#2171). An encrypted copy
    (#2081) is decrypted with ``secret_key`` (this installation's, by default) as its first copy;
    one that does not open is a drill that failed.
    """
    if not source_db.exists():
        raise FileNotFoundError(f"Source database not found: {source_db}")

    started_at = datetime.now(tz=UTC).isoformat()
    encrypted = backup_cipher.is_encrypted(source_db)

    if work_dir is not None:
        work_dir.mkdir(parents=True, exist_ok=True)

    with TemporaryDirectory(prefix=".balance-restore-drill-", suffix=".plain", dir=work_dir or source_db.parent) as tmpdir:
        temp_dir = Path(tmpdir)
        backup_db = temp_dir / "backup.db"
        restored_db = temp_dir / "restored.db"

        try:
            if encrypted:
                backup_cipher.decrypt_file(source_db, backup_db, secret_key=secret_key or installation_secret_key())
            else:
                # Consistent backup using SQLite backup API.
                source_conn = sqlite3.connect(source_db)
                try:
                    backup_conn = sqlite3.connect(backup_db)
                    try:
                        source_conn.backup(backup_conn)
                    finally:
                        backup_conn.close()
                finally:
                    source_conn.close()
        except backup_cipher.CopyRefused as exc:
            report = RestoreDrillReport(started_at, str(source_db), "", "", f"does not open: {exc}", {}, {}, "failed")
        else:
            restored_conn = sqlite3.connect(restored_db)
            try:
                backup_conn = sqlite3.connect(backup_db)
                try:
                    backup_conn.backup(restored_conn)
                finally:
                    backup_conn.close()

                source_conn = sqlite3.connect(backup_db if encrypted else source_db)
                try:
                    source_counts = _row_counts(source_conn, CORE_TABLES)
                finally:
                    source_conn.close()

                restored_counts = _row_counts(restored_conn, CORE_TABLES)

                integrity_result = str(
                    restored_conn.execute("PRAGMA integrity_check").fetchone()[0]
                )
            finally:
                restored_conn.close()

            status = "ok"
            if integrity_result.lower() != "ok" or source_counts != restored_counts:
                status = "failed"

            report = RestoreDrillReport(
                started_at=started_at,
                source_db=str(source_db),
                backup_db=str(backup_db),
                restored_db=str(restored_db),
                integrity_check=integrity_result,
                source_counts=source_counts,
                restored_counts=restored_counts,
                status=status,
            )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(asdict(report), indent=2))
    return report


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run a local SQLite backup+restore drill and validate integrity."
    )
    parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help="Path to source SQLite database",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Path for JSON drill report",
    )
    return parser.parse_args()


def _default_output_path() -> Path:
    stamp = datetime.now(tz=UTC).strftime("%Y%m%d-%H%M%S")
    return DEFAULT_LOG_DIR / f"restore_drill_{stamp}.json"


def main() -> int:
    args = parse_args()
    output_path = args.output or _default_output_path()

    try:
        report = run_restore_drill(args.db_path, output_path)
    except Exception as exc:  # noqa: BLE001
        print(f"Restore drill failed: {type(exc).__name__}: {exc}")
        return 1

    print("Restore drill complete")
    print(f"Status: {report.status}")
    print(f"Integrity check: {report.integrity_check}")
    print(f"Report: {output_path}")

    if report.status != "ok":
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
