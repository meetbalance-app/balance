"""The instance erasure (#919): after it runs, nothing of the owner's is left — and nothing else went.

Measured on a database built by the migrations, not by the models, because erasure is about what a
real install holds: the FTS table and its shadow tables, the shipped category tree, the tables no
model declares. The migrations run on the target alone, through `_build_from_migrations` of
`test_schema_matches_migrations.py`, once per run into a template each test copies
(`tests/alembic_template.py`), and the real database is checked untouched either side.

The acceptance sentence of the issue, as tests: every table holding personal data is empty, the
attachment directory holds no file, and the operation reports what it removed. And its two limits:
a dry run changes nothing, and the tables that hold nothing of the owner keep their rows. And what
the audit of 23 September found left behind: the places the owner looked up, the model's answers,
the legacy bank-session file and the logs — with the one tracked placeholder a log directory keeps.
"""

from __future__ import annotations

import inspect
import pathlib
import sqlite3
from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.v1.endpoints import system
from app.core.config import get_settings
from app.core.logging import default_log_file
from app.models.account import Account
from app.models.auth import AuthUser
from app.models.category import Category
from app.models.city_coordinates import CityCoordinates
from app.models.exchange_rate import ExchangeRate
from app.models.merchant import Merchant, MerchantAlias
from app.models.transaction import Transaction
from app.services import backup_health, import_task
from app.services.backup_health import cli_drill_report_dir
from scripts import erase_instance
from tests.alembic_template import database_at
from tests.test_schema_matches_migrations import REAL_DB, _build_from_migrations


@pytest.fixture
def instance(tmp_path: pathlib.Path) -> tuple[pathlib.Path, dict[str, list[pathlib.Path]]]:
    before = REAL_DB.stat().st_mtime_ns if REAL_DB.exists() else None
    database = tmp_path / "balance.db"
    # The run's template (`tests/alembic_template.py`), which `_build_from_migrations` built once.
    database_at(database, "head", builder=_build_from_migrations)
    after = REAL_DB.stat().st_mtime_ns if REAL_DB.exists() else None
    assert after == before, f"{REAL_DB} changed while building a throwaway database"

    engine = create_engine(f"sqlite:///{database}")
    with Session(engine) as db:
        db.add(Account(id="acc_me", iban="NL00TEST0000000001", name="Mine", balance=1200.0,
                       currency="EUR", is_active=True, is_own_account=True))
        db.add(Transaction(id="t1", account_id="acc_me", booking_date=date(2026, 9, 1),
                           value_date=date(2026, 9, 1), amount=-42.0, currency="EUR",
                           counterparty_name="Dr. Jansen"))
        db.add(AuthUser(username="owner", password_hash="x"))
        db.add(Category(id="cat_my_own", name="Mijn hobby", monthly_budget=50.0))
        groceries = db.get(Category, "cat_groceries")
        assert groceries is not None, "the migrations did not build the shipped tree"
        groceries.monthly_budget = 300.0
        groceries.note = "the owner's note"
        db.add(ExchangeRate(currency="USD", rate=0.9, source="test"))
        # A place the owner's own transactions had Balance look up: location history, not shipped data.
        db.add(CityCoordinates(city_key="utrecht", city_name="Utrecht", latitude=52.09, longitude=5.12,
                               source="nominatim"))
        taught = Merchant(clean_name="Jansen", category_id="cat_health", source="user")
        db.add(taught)
        db.flush()
        db.add(MerchantAlias(merchant_id=taught.id, category_id="cat_health", search_string="jansen",
                             alias_type="exact", source="user"))
        db.commit()
    engine.dispose()

    data = tmp_path / "data"
    attachments = data / "attachments"
    attachments.mkdir(parents=True)
    (attachments / "receipt.pdf").write_bytes(b"%PDF the owner's receipt")
    (data / "backups" / "auto").mkdir(parents=True)
    (data / "backups" / "auto" / "balance_20260901.db").write_bytes(b"a copy of everything")
    logs = data / "logs"
    logs.mkdir()
    (logs / "balance.jsonl").write_text('{"msg": "synced NL00TEST0000000001"}\n')
    (logs / "balance.jsonl.1").write_text('{"msg": "an older line"}\n')
    (logs / ".gitkeep").touch()  # `backend/logs` tracks one: the repository's, not the owner's
    # Beside the database, where a real install keeps them: the model's answers per counterparty and
    # the copy a cut-off write leaves, and the legacy bank-session file with the copy it was renamed
    # to when it was imported.
    (tmp_path / "model_proposals.json").write_text('{"answers": {"name:dr jansen": {}}}')
    (tmp_path / "model_proposals.json.tmp").write_text("{}")
    # The categorisation model trained on the owner's corrections, and the half-written copy a
    # retrain cut off leaves beside it (#1555); and the signature beside it (#1770), whole and
    # half-written (#1780).
    (tmp_path / "categorization_model.pkl").write_bytes(b"a model of the owner's corrections")
    (tmp_path / "categorization_model.tmp").write_bytes(b"half a model")
    (tmp_path / "categorization_model.pkl.hmac").write_bytes(b"0" * 64)
    (tmp_path / "categorization_model.pkl.hmac.tmp").write_bytes(b"0" * 32)
    session_file = tmp_path / "eb_session.json"
    session_file.write_text('[{"session_id": "s-new"}]')
    imported = tmp_path / "eb_session.json.imported-20260901T000000Z"
    imported.write_text('[{"session_id": "s-old"}]')
    # Only these directories: the roots are handed in, so the real install's files are out of reach.
    roots = {
        "attachments": [attachments],
        "database snapshots": [data / "backups"],
        "logs": [logs],
        "bank session file": [session_file, imported],
    }
    return database, roots


def _rows(database: pathlib.Path, sql: str) -> list[tuple]:
    with sqlite3.connect(database) as db:
        return db.execute(sql).fetchall()


def test_a_dry_run_changes_nothing_and_counts_what_it_would(instance: tuple[pathlib.Path, dict[str, list[pathlib.Path]]]) -> None:
    database, roots = instance
    report = erase_instance.erase(database, roots, apply=False)

    assert report.rows["transactions"] == 1 and report.rows["accounts"] == 1
    assert report.rows["auth_users"] == 1
    assert report.files["attachments"] == 1 and report.files["database snapshots"] == 1
    assert report.files["logs"] == 2, "the tracked placeholder counted as a log, or a log did not"
    assert report.files["model answers"] == 2 and report.files["bank session file"] == 2
    assert report.files["categorisation model"] == 4, "the model, its signature or a half-written copy went uncounted"
    assert report.rows["city_coordinates"] == 1
    assert _rows(database, "SELECT count(*) FROM transactions") == [(1,)]
    assert (roots["attachments"][0] / "receipt.pdf").exists()
    assert (database.parent / "model_proposals.json").exists()


def test_nothing_of_the_owner_is_left(instance: tuple[pathlib.Path, dict[str, list[pathlib.Path]]]) -> None:
    database, roots = instance
    erase_instance.erase(database, roots, apply=True)

    with sqlite3.connect(database) as db:
        tables = erase_instance._tables(db)
        assert "transactions" in tables and "auth_users" in tables, "the instrument read no tables"
        for name in tables:
            if name in erase_instance.KEPT or name in erase_instance.PARTIAL:
                continue
            (count,) = db.execute(f'SELECT count(*) FROM "{name}"').fetchone()  # noqa: S608
            assert count == 0, f"{name} still holds {count} row(s) after the erasure"
        # The FTS index held the counterparty name; its shadow tables are its own, and empty now.
        assert db.execute("SELECT count(*) FROM transactions_fts WHERE transactions_fts MATCH 'jansen'").fetchone() == (0,)

        assert db.execute("SELECT count(*) FROM categories WHERE id = 'cat_my_own'").fetchone() == (0,)
        assert db.execute(
            "SELECT monthly_budget, note FROM categories WHERE id = 'cat_groceries'"
        ).fetchone() == (0, None), "the shipped category kept the owner's budget or note"
        assert db.execute("SELECT count(*) FROM merchant_aliases WHERE source = 'user'").fetchone() == (0,)
        assert db.execute("SELECT count(*) FROM merchants WHERE source = 'user'").fetchone() == (0,)
        assert db.execute("SELECT count(*) FROM city_coordinates").fetchone() == (0,), "a place the owner looked up survived"

    attachments = roots["attachments"][0]
    assert list(attachments.iterdir()) == [], "a file behind an attachment survived"
    assert attachments.is_dir(), "the directory the service expects is gone"
    backups = roots["database snapshots"][0]
    assert not any(p.is_file() for p in backups.rglob("*")), "a snapshot of the owner's data survived"
    logs = roots["logs"][0]
    assert [p.name for p in logs.iterdir()] == [".gitkeep"], "a log survived, or the tracked placeholder went"
    beside = sorted(p.name for p in database.parent.iterdir() if p.is_file())
    assert not [
        name for name in beside if name.startswith(("model_proposals", "eb_session", "categorization_model"))
    ], beside


def test_beside_a_database_by_another_name_the_model_goes_under_both_names(
    instance: tuple[pathlib.Path, dict[str, list[pathlib.Path]]],
) -> None:
    """Beside a database not named `balance.db` the model is named after it (#2100), and an older
    version left it under the bare name the fixture plants: both are the owner's."""
    database, roots = instance
    for suffix in ("-wal", "-shm"):
        assert not database.with_name(database.name + suffix).exists(), "the rename would leave a part behind"
    mine = database.rename(database.with_name("mydata.db"))
    for name in ("categorization_model.pkl", "categorization_model.tmp", "categorization_model.pkl.hmac",
                 "categorization_model.pkl.hmac.tmp"):
        mine.with_name(f"mydata.{name}").write_bytes(b"the owner's")

    report = erase_instance.erase(mine, roots, apply=True)

    assert report.files["categorisation model"] == 8
    assert not [p.name for p in mine.parent.iterdir() if "categorization_model" in p.name]


def test_beside_a_database_by_another_name_the_model_answers_go_under_both_names(
    instance: tuple[pathlib.Path, dict[str, list[pathlib.Path]]],
) -> None:
    """The model's answers are named after a database not named `balance.db` since #2143, and an
    older version left them under the bare name the fixture plants: both are the owner's. Run as
    the script runs, with the settings naming that database."""
    database, roots = instance
    mine = database.rename(database.with_name("mydata.db"))
    for name in ("model_proposals.json", "model_proposals.json.tmp"):
        mine.with_name(f"mydata.{name}").write_text('{"answers": {"name:dr jansen": {}}}')
    try:
        with pytest.MonkeyPatch.context() as mp:
            mp.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{mine}")
            get_settings.cache_clear()
            report = erase_instance.erase(mine, roots, apply=True)
    finally:
        get_settings.cache_clear()

    assert report.files["model answers"] == 4
    assert not [p.name for p in mine.parent.iterdir() if "model_proposals" in p.name]


def test_what_holds_nothing_of_the_owner_keeps_its_rows(instance: tuple[pathlib.Path, dict[str, list[pathlib.Path]]]) -> None:
    database, roots = instance
    shipped_before = _rows(database, "SELECT count(*) FROM categories WHERE is_system = 1")
    erase_instance.erase(database, roots, apply=True)

    assert _rows(database, "SELECT currency FROM exchange_rates WHERE source = 'test'") == [("USD",)]
    assert _rows(database, "SELECT count(*) FROM alembic_version") == [(1,)]
    assert _rows(database, "SELECT count(*) FROM categories WHERE is_system = 1") == shipped_before


def test_every_kept_table_exists(instance: tuple[pathlib.Path, dict[str, list[pathlib.Path]]]) -> None:
    """A stale name on the keep list protects nothing and reads as a decision; the list stays true."""
    database, _roots = instance
    with sqlite3.connect(database) as db:
        tables = set(erase_instance._tables(db))
    assert set(erase_instance.KEPT) <= tables
    assert set(erase_instance.PARTIAL) <= tables


def test_the_real_roots_reach_the_logs_and_the_bank_session_file() -> None:
    """The fixture hands in roots of its own, so this is what holds the script's list to the places
    a real install writes the owner's data outside the database: the service's structured log,
    `backend/logs`, and the legacy session file the next start would import into an emptied table."""
    roots = erase_instance.file_roots()
    assert default_log_file().parent in roots["logs"]
    assert cli_drill_report_dir() in roots["logs"]
    assert get_settings().ENABLE_BANKING_SESSION_FILE in roots["bank session file"]


def test_a_parked_import_and_a_cut_off_restore_upload_go_and_nothing_beside_them(
    instance: tuple[pathlib.Path, dict[str, list[pathlib.Path]]],
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The help promises everything, and two places were left (#2022): the statements an import
    stopped hard leaves waiting in `import-uploads`, and the upload a restore stopped hard leaves
    beside the database — `.restore-upload-<stamp>.tmp`, and the `.tgz` and `.sqlite` a `.bkp` is
    unpacked into. Read through the roots the script itself uses; what stands beside them stays."""
    database, _roots = instance
    data = tmp_path / "data"
    parked = data / "import-uploads"
    monkeypatch.setattr(import_task, "UPLOAD_ROOT", parked)
    batch = parked / "5f0c1d2e"
    batch.mkdir(parents=True)
    (batch / "0").write_bytes(b"a statement of the owner's")
    (batch / "1").write_bytes(b"another statement")
    # The instance's own key and `.env` copies, in the same data directory: never reached.
    (data / "certs").mkdir()
    (data / "certs" / "balance.pem").write_bytes(b"the instance's key")
    (data / "env-backups").mkdir()
    (data / "env-backups" / "env.20260901").write_text("the instance's settings")
    uploads = [database.with_name(f".restore-upload-20260901-120000{suffix}") for suffix in (".tmp", ".tgz", ".sqlite")]
    for upload in uploads:
        upload.write_bytes(b"a backup of everything")
    # The two markers that stay beside the database, and two names the glob must not take.
    kept = [database.with_name(name) for name in (
        "places_fixture.state.json", "places_model.state.json", ".restore-uploads", "restore-upload-1.tmp",
    )]
    for path in kept:
        path.write_text("{}")

    roots = {"parked imports": erase_instance.file_roots()["parked imports"]}
    counted = erase_instance.erase(database, roots, apply=False)
    assert counted.files["parked imports"] == 2 and counted.files["restore uploads"] == 3
    assert all(upload.exists() for upload in uploads), "a dry run removed a file"
    erase_instance.erase(database, roots, apply=True)

    assert not [p for p in parked.rglob("*") if p.is_file()], "a parked statement survived"
    assert parked.is_dir(), "the directory the service expects is gone"
    assert [upload.name for upload in uploads if upload.exists()] == [], "a cut-off restore upload survived"
    assert [path.name for path in kept if not path.exists()] == [], "the glob reached beside its target"
    assert (data / "certs" / "balance.pem").exists() and (data / "env-backups" / "env.20260901").exists()
    assert database.exists()


def test_the_two_names_follow_the_code_that_writes_them() -> None:
    """The fixture above plants the files by name; this holds those names to the code that writes
    them, so a renamed directory or prefix cannot slip past the erasure unseen."""
    assert erase_instance.file_roots()["parked imports"] == [import_task.UPLOAD_ROOT]
    assert 'with_name(f".restore-upload-' in inspect.getsource(system.restore_backup)


def test_the_report_sends_the_operator_to_the_env_copies_where_they_are() -> None:
    """#2155, item 6: the report and the module said the copies of `.env`, which carry SECRET_KEY, lie
    in `data/env-backups/`. Since #1115 they lie in `backend/.env-backups/`; only a box whose service
    may not write there still keeps them in the old place. Both names held to the code that writes."""
    backend = system.ENV_FILE.parent
    assert system.ENV_BACKUP_DIR.relative_to(backend).as_posix() == ".env-backups"
    assert system._ENV_BACKUP_FALLBACK_DIR.relative_to(backend).as_posix() == "data/env-backups"
    for text in (" ".join(erase_instance.Report().lines(applied=True)), " ".join((erase_instance.__doc__ or "").split())):
        ring, fallback = text.find("backend/.env-backups/"), text.find("data/env-backups/")
        assert ring != -1, text
        assert fallback == -1 or ring < fallback, "the old place is named before the ring"


def test_the_restore_drills_copies_and_reports_go(
    instance: tuple[pathlib.Path, dict[str, list[pathlib.Path]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The service's nightly drill works beside the database, in `restore_drills/work/`: two full
    copies of it, which a stop mid-drill leaves behind, and a report naming the database it read.
    The erasure reached only the command-line drill's folder (#2102). Read through the roots the
    script itself uses, with the database the drill would find."""
    database, _roots = instance
    monkeypatch.setattr(backup_health, "database_path", lambda: database)
    drills = database.parent / "restore_drills"
    planted = [drills / "work" / "balance-restore-drill-x" / name for name in ("backup.db", "restored.db")]
    planted.append(drills / "restore_drill_20260901_030000.json")
    for path in planted:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"a copy of everything")

    roots = {"restore drills": erase_instance.file_roots()["restore drills"]}
    assert roots["restore drills"] == [backup_health.drill_report_dir()]
    erase_instance.erase(database, roots, apply=True)

    assert [p.name for p in planted if p.exists()] == [], "a restore drill's copy survived"
    assert drills.is_dir()


def test_the_waitlists_fingerprints_and_their_key_outlive_the_erasure(
    instance: tuple[pathlib.Path, dict[str, list[pathlib.Path]]],
) -> None:
    """#2080, the owner's answer 1a: an address that unsubscribed stays known by its fingerprint,
    and a fingerprint is only worth its key. The erasure empties `app_settings` — the owner's
    settings — but keeps that one row, and the fingerprints with it; they hold nothing of the owner."""
    from app.services.waitlist_key import KEY_SETTING

    database, roots = instance
    with sqlite3.connect(database) as db:
        db.execute("INSERT INTO app_settings (key, value) VALUES (?, 'sealed-key')", (KEY_SETTING,))
        db.execute("INSERT INTO app_settings (key, value) VALUES ('SMTP_HOST', 'mail.example.test')")
        db.execute(
            "INSERT INTO waitlist_unsubscribes (fingerprint, unsubscribed_at) VALUES (?, '2026-10-01 12:00:00')",
            ("f" * 64,),
        )

    (settings,) = _rows(database, "SELECT count(*) FROM app_settings")[0]
    report = erase_instance.erase(database, roots, apply=False)
    assert report.rows["app_settings"] == settings - 1, "the dry run counted the key as the owner's"
    erase_instance.erase(database, roots, apply=True)

    assert _rows(database, "SELECT key, value FROM app_settings") == [(KEY_SETTING, "sealed-key")]
    assert _rows(database, "SELECT count(*) FROM waitlist_unsubscribes") == [(1,)]


def test_the_launch_mails_date_outlives_the_erasure_with_the_rows_it_ends(
    instance: tuple[pathlib.Path, dict[str, list[pathlib.Path]]],
) -> None:
    """#2145, item 3: the erasure keeps the waitlist's rows, and every row goes 30 days after the
    launch mail. The date of that mail is an `app_settings` row too; erased, the rows the mail never
    reached stayed up to their 24 months. It is the waitlist's state, not the owner's: it stays."""
    from app.services.waitlist import LAUNCH_SETTING
    from app.services.waitlist_key import KEY_SETTING

    database, roots = instance
    with sqlite3.connect(database) as db:
        db.execute("INSERT INTO app_settings (key, value) VALUES (?, 'sealed-key')", (KEY_SETTING,))
        db.execute("INSERT INTO app_settings (key, value) VALUES (?, '2026-11-02T09:00:00+00:00')", (LAUNCH_SETTING,))
        db.execute("INSERT INTO app_settings (key, value) VALUES ('SMTP_HOST', 'mail.example.test')")

    (settings,) = _rows(database, "SELECT count(*) FROM app_settings")[0]
    report = erase_instance.erase(database, roots, apply=False)
    assert report.rows["app_settings"] == settings - 2, "the dry run counted the waitlist's state as the owner's"
    erase_instance.erase(database, roots, apply=True)

    assert sorted(_rows(database, "SELECT key, value FROM app_settings")) == sorted([
        (KEY_SETTING, "sealed-key"), (LAUNCH_SETTING, "2026-11-02T09:00:00+00:00")
    ])
    assert any("launch" in line for line in report.lines(applied=True)), "the report does not say the date is kept"
