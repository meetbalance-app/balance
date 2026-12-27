"""An update is told from a new installation by any one of the installation's marks (#1894).

PR #1902's CI job "Install behind a proxy, then with a passkey" logged the second run of install.sh
as install-….log, and on production, 1 October 2026, two updates in a row were logged so. The run
asked systemd alone, `systemctl list-unit-files | grep -q '^balance\\.service'`, under
`set -euo pipefail`: grep leaves at the first match, systemctl, still writing, is killed by SIGPIPE,
and pipefail turns the pipeline false. On the development box, whose list is 275 lines with
balance.service on line 25, that was 20 runs in 20. A misread names the log install-…, the steps and
the header as for a new installation, and the error box's data line and the backup hint likewise;
the copy of the database in step 3 is made either way.

An installation now counts as existing when its unit file is on disk, when systemd lists the unit,
or when its database is there (the file DATABASE_URL in backend/.env names, backend/data/balance.db
when it names none). A systemctl that fails, or says nothing, decides nothing by itself.

These run install.sh's real `main` and its real `detect_update` through installer_screen_harness.py,
which moves the unit files and the installation into the test's own directory. Step 3's stand-in
runs the real snapshot and the real lines that say on screen that a copy was made.
"""

from __future__ import annotations

import re
import sqlite3
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests import installer_screen_harness as h

# Systemd that does not answer: exit 1 and nothing on stdout, as a systemctl does that cannot reach
# the manager (a container without it, a bus that times out).
FAILING = "#!/bin/bash\nexit 1\n"
# Systemd on a box with many units: balance.service near the top, then far more than a pipe holds.
# A reader that leaves at the first match kills this one with SIGPIPE.
CHATTY = '#!/bin/bash\necho "balance.service enabled enabled"\nseq -f "unit%g.service enabled enabled" 200000\n'


@pytest.fixture
def tmp() -> Iterator[Path]:
    """A short directory, so the log's path is as long as the real one (/var/log/balance/…)."""
    with tempfile.TemporaryDirectory(prefix="b", dir="/tmp") as d:
        yield Path(d)


def _note_lines() -> str:
    """Step 3's own lines that put the copy on screen: `if … SNAPSHOT_PATH … fi`."""
    lines = h.INSTALL_SH.read_text(encoding="utf-8").splitlines()
    start = lines.index('if [[ "$IS_UPDATE" == true && -n "$SNAPSHOT_PATH" ]]; then')
    end = lines.index("fi", start)
    return "\n".join(lines[start : end + 1])


# The steps of a run that succeeds, with step 3 making the copy as the real one does.
STEPS = h.STEPS_INSTALL + (
    '\nstep_download() {\nsnapshot_db_before_reset "$INSTALL_DIR"\nINSTALLED_VERSION=0.3.1\n' + _note_lines() + "\n}\n"
)


def _database(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE app_settings (key TEXT)")


def _run(tmp: Path, systemctl: str | None, *, unit: bool = False, lists: bool = False) -> h.Run:
    """A run on a box with the marks the test made: `unit` writes balance.service where the
    installer puts it; `systemctl` replaces the harness's stand-in (`lists`: it names the unit)."""
    script, env = h.prepare(tmp, STEPS, update=lists)
    if unit:
        (tmp / h.UNITS).mkdir(exist_ok=True)
        (tmp / h.UNITS / "balance.service").write_text("[Unit]\nDescription=Balance backend\n", encoding="utf-8")
    if systemctl is not None:
        (tmp / "stubs" / "systemctl").write_text(systemctl, encoding="utf-8")
    code, out = h.run_pipe(script, env)
    return h.Run(code, out, tmp / "log", tmp)


def _kind(run: h.Run) -> str:
    [log] = run.logs
    found = re.fullmatch(r"(install|update)-\d{8}-\d{6}\.log", log.name)
    assert found, log.name
    return found.group(1)


def test_a_failing_systemctl_on_a_box_with_the_unit_file_and_the_database_is_an_update(tmp: Path) -> None:
    _database(tmp / h.INSTALL / "backend" / "data" / "balance.db")
    run = _run(tmp, FAILING, unit=True)
    assert run.code == 0, run.out
    assert _kind(run) == "update", run.out
    [copy] = (tmp / h.INSTALL / "backend" / "data" / "backups" / "pre-upgrade").glob("balance_*.db")
    assert copy.stat().st_size > 0
    assert "A copy of your data was made first (backups/pre-upgrade)." in run.out, run.out
    assert re.search(r"^\[4/6\] Updating the database: done", run.out, re.M), run.out


def test_a_new_box_with_a_failing_systemctl_is_a_new_installation(tmp: Path) -> None:
    run = _run(tmp, FAILING)
    assert run.code == 0, run.out
    assert _kind(run) == "install", run.out
    assert not (tmp / h.INSTALL / "backend" / "data" / "backups").exists()
    assert "A copy of your data" not in run.out
    assert re.search(r"^\[4/6\] Setting up the database: done", run.out, re.M), run.out


@pytest.mark.parametrize(
    ("mark", "env_file", "db"),
    [
        ("the unit file", None, None),
        ("the database at its default path", None, "{install}/backend/data/balance.db"),
        ("the database DATABASE_URL names, relative", "DATABASE_URL='sqlite+aiosqlite:///./data/mine.db'\n", "{install}/backend/data/mine.db"),
        ("the database DATABASE_URL names, absolute", 'DATABASE_URL="sqlite+aiosqlite:///{tmp}/else where/mine.db"  # moved\n', "{tmp}/else where/mine.db"),
        ("the last DATABASE_URL line, as the app reads it", "DATABASE_URL=sqlite+aiosqlite:///./data/old.db\nDATABASE_URL=sqlite+aiosqlite:///./data/mine.db\n", "{install}/backend/data/mine.db"),
    ],
)
def test_each_mark_on_disk_is_enough_when_systemctl_fails(tmp: Path, mark: str, env_file: str | None, db: str | None) -> None:
    if env_file is not None:
        (tmp / h.INSTALL / "backend").mkdir(parents=True)
        (tmp / h.INSTALL / "backend" / ".env").write_text(env_file.format(tmp=tmp), encoding="utf-8")
    if db is not None:
        _database(Path(db.format(tmp=tmp, install=tmp / h.INSTALL)))
    run = _run(tmp, FAILING, unit=mark == "the unit file")
    assert run.code == 0, run.out
    assert _kind(run) == "update", mark


def test_a_database_url_naming_no_file_is_no_installation(tmp: Path) -> None:
    """A backend/.env alone is no installation: a first run that stopped before it made the
    database is run again as a first run."""
    (tmp / h.INSTALL / "backend").mkdir(parents=True)
    (tmp / h.INSTALL / "backend" / ".env").write_text("DATABASE_URL=sqlite+aiosqlite:///./data/mine.db\n", encoding="utf-8")
    run = _run(tmp, FAILING)
    assert run.code == 0, run.out
    assert _kind(run) == "install", run.out


@pytest.mark.parametrize("systemctl", ["lists the unit", "lists it first and is then killed by SIGPIPE"])
def test_systemd_listing_the_unit_is_enough_without_any_file(tmp: Path, systemctl: str) -> None:
    """The second is production's case: many units, balance.service near the top. Nothing in the
    run may read the list through a reader that leaves early."""
    run = _run(tmp, CHATTY if "SIGPIPE" in systemctl else None, lists=True)
    assert run.code == 0, run.out
    assert _kind(run) == "update", run.out
