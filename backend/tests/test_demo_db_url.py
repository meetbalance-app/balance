"""The demo's database is a file of its own beside the operator's, whatever that one is called (#2100).

`demo_data._demo_db_url` rewrote only a URL holding `balance.db` (or `balance_demo.db`) and handed
any other back unchanged, and `scripts/seed_demo_db.py` starts by unlinking the file it is given:
a main database named `mydata.db`, with the demo on, was deleted and seeded with the demo's
household. Measured here:

- the demo's file is `balance_demo.db` (`balance_demo_us.db` for the American household) in the
  main database's directory, whatever the main file is called, and a directory whose name holds
  `balance.db` is left alone;
- the URL handed back is never the main one: a main database by the demo's own name, or one that is
  no SQLite file, is refused;
- the seed run by hand in the operator's environment on `mydata.db` leaves it whole and seeds the
  demo's own file beside it; on a main database by the demo's name it refuses and deletes nothing;
- the ZAP scan's provisioning (`.github/workflows/zap-baseline.yml`), which seeds by hand while its
  `.env` names `balance_demo.db` for the backend it scans, still fills that file instead of tripping
  the refusal.
"""

from __future__ import annotations

import os
import re
import secrets
import shlex
import sqlite3
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from app.services.demo_data import _demo_db_url

BACKEND = Path(__file__).resolve().parents[1]
ZAP = BACKEND.parent / ".github" / "workflows" / "zap-baseline.yml"
SQLITE = "sqlite+aiosqlite:///"


@pytest.mark.parametrize("main", ["/data/mydata.db", "/data/balance.db", "/data/ledger.sqlite"])
def test_the_demo_lies_beside_the_main_database_whatever_it_is_called(main: str) -> None:
    assert _demo_db_url(f"{SQLITE}{main}") == f"{SQLITE}/data/balance_demo.db"
    assert _demo_db_url(f"{SQLITE}{main}", "us") == f"{SQLITE}/data/balance_demo_us.db"


def test_a_relative_main_database_keeps_its_directory() -> None:
    assert _demo_db_url(f"{SQLITE}./data/mydata.db") == f"{SQLITE}./data/balance_demo.db"
    assert _demo_db_url(f"{SQLITE}mydata.db", "us") == f"{SQLITE}balance_demo_us.db"


def test_a_directory_named_like_the_database_is_not_rewritten() -> None:
    main = f"{SQLITE}/srv/balance.db-files/mydata.db"
    assert _demo_db_url(main) == f"{SQLITE}/srv/balance.db-files/balance_demo.db"


def test_the_dutch_demos_own_url_names_the_american_one() -> None:
    assert _demo_db_url(f"{SQLITE}/data/balance_demo.db", "us") == f"{SQLITE}/data/balance_demo_us.db"


@pytest.mark.parametrize(
    ("main", "household"),
    [
        ("/data/balance_demo.db", "nl"),
        ("./data/balance_demo.db", "nl"),
        ("/data/balance_demo_us.db", "us"),
        ("/data/balance_demo.db?mode=rwc", "nl"),
    ],
)
def test_a_main_database_by_the_demos_name_is_refused(main: str, household: str) -> None:
    with pytest.raises(ValueError, match="demo"):
        _demo_db_url(f"{SQLITE}{main}", household)


@pytest.mark.parametrize(
    "main", ["sqlite+aiosqlite:///:memory:", "postgresql+asyncpg://balance@db.invalid/balance"]
)
def test_a_main_database_that_is_no_sqlite_file_is_refused(main: str) -> None:
    with pytest.raises(ValueError, match="demo"):
        _demo_db_url(main)


def _seed_by_hand(data: Path, database: Path) -> subprocess.CompletedProcess[str]:
    """`python -m scripts.seed_demo_db` in the operator's environment: the flag on, no marker."""
    (data / "operator.env").write_text("", encoding="utf-8")
    env = {
        **{name: os.environ[name] for name in ("PATH", "HOME", "TMPDIR") if name in os.environ},
        "DEMO_INSTANCE": "true",
        "BALANCE_ENV_FILE": str(data / "operator.env"),
        "BALANCE_DATA_DIR": str(data),
        "DATABASE_URL": f"{SQLITE}{database}",
        "SECRET_KEY": secrets.token_hex(32),
        "ENABLE_BANKING_APP_ID": "demo-placeholder",
        "ENVIRONMENT": "development",
    }
    return subprocess.run(  # noqa: S603 — list-form, this interpreter, a module of this tree
        [sys.executable, "-m", "scripts.seed_demo_db", "--household", "nl"],
        cwd=str(BACKEND),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def _ledger(path: Path) -> None:
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE operator_rows (note TEXT)")
        db.execute("INSERT INTO operator_rows VALUES ('the operator''s own')")


def _rows(path: Path) -> list[tuple[str]]:
    with sqlite3.connect(path) as db:
        return db.execute("SELECT note FROM operator_rows").fetchall()


def test_a_seed_by_hand_leaves_a_main_database_not_named_balance_whole(tmp_path: Path) -> None:
    data = tmp_path / "data"
    data.mkdir()
    mine = data / "mydata.db"
    _ledger(mine)

    done = _seed_by_hand(data, mine)

    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
    assert _rows(mine) == [("the operator's own",)]
    with sqlite3.connect(data / "balance_demo.db") as demo:
        assert demo.execute("SELECT count(*) FROM accounts").fetchone()[0] > 0


def test_a_seed_by_hand_on_a_main_database_by_the_demos_name_deletes_nothing(tmp_path: Path) -> None:
    data = tmp_path / "data"
    data.mkdir()
    mine = data / "balance_demo.db"
    _ledger(mine)

    done = _seed_by_hand(data, mine)

    assert done.returncode != 0
    assert "ValueError" in done.stderr, done.stderr[-2000:]
    assert _rows(mine) == [("the operator's own",)]


def _zap_provisioning() -> tuple[str, list[str]]:
    """The `.env` the ZAP scan's backend reads and the command that seeds it, from the step that
    provisions that backend."""
    step = re.search(
        r"- name: Provision backend[^\n]*\n\s*run: \|\n(.*?)\n\n", ZAP.read_text(encoding="utf-8"), re.DOTALL
    )
    assert step, "no step provisions the scan's backend"
    dotenv = re.search(r"cat > \.env <<EOF\n(.*?)\n\s*EOF\n", step.group(1), re.DOTALL)
    seeds = [line.strip() for line in step.group(1).splitlines() if "scripts.seed_demo_db" in line]
    assert dotenv and len(seeds) == 1, step.group(1)
    return textwrap.dedent(dotenv.group(1)), shlex.split(seeds[0])


def test_the_zap_scans_seed_fills_the_database_its_backend_reads(tmp_path: Path) -> None:
    """The step as the workflow runs it, `$(pwd)` its backend directory. Its `.env` names
    `balance_demo.db` for the backend it scans; a seed by hand given that name refuses it as the
    demo's own, so the step went red and the scan never ran."""
    dotenv, command = _zap_provisioning()
    here = str(tmp_path)
    dotenv = dotenv.replace("$(pwd)", here).replace("$(openssl rand -hex 32)", secrets.token_hex(32))
    assert "$(" not in dotenv, dotenv
    (tmp_path / ".env").write_text(dotenv + "\n", encoding="utf-8")
    (tmp_path / "data").mkdir()
    overrides: dict[str, str] = {}
    while command and re.fullmatch(r"[A-Z_]+=\S*", command[0]):
        name, _, value = command.pop(0).partition("=")
        overrides[name] = value.replace("$(pwd)", here)
    assert command == ["uv", "run", "python", "-m", "scripts.seed_demo_db"]
    env = {
        **{name: os.environ[name] for name in ("PATH", "HOME", "TMPDIR") if name in os.environ},
        "BALANCE_ENV_FILE": str(tmp_path / ".env"),
        "BALANCE_DATA_DIR": str(tmp_path / "data"),
        **overrides,
    }

    done = subprocess.run(  # noqa: S603 — list-form, this interpreter, a module of this tree
        [sys.executable, "-m", "scripts.seed_demo_db"],
        cwd=str(BACKEND),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )

    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
    scanned = re.search(r"^DATABASE_URL=sqlite\+aiosqlite:///(\S+)$", dotenv, re.MULTILINE)
    assert scanned and scanned.group(1) == f"{here}/data/balance_demo.db", dotenv
    with sqlite3.connect(scanned.group(1)) as demo:
        assert demo.execute("SELECT count(*) FROM accounts").fetchone()[0] > 0
