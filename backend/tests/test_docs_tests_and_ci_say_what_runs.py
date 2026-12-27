"""Eleven places in the docs, the tests and CI that described old behaviour or hid a failure (#2175).

Each test reads the fact out of the code where it can and holds the sentence, the reset, the
child process or the workflow step to it, so a change on either side fails here.
"""

from __future__ import annotations

import ast
import os
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

REPO = Path(__file__).resolve().parents[2]
HELP = REPO / "docs" / "help"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _page(name: str, lang: str = "en") -> str:
    return _read(HELP / name if lang == "en" else HELP / lang / name)


def _paragraph(page: str, needle: str) -> str:
    """The one paragraph (blank-line separated) that holds `needle`."""
    found = [block for block in re.split(r"\n\s*\n", page) if needle in block]
    assert len(found) == 1, f"expected one paragraph holding {needle!r}, found {len(found)}"
    return found[0]


def test_the_german_security_and_activity_pages_say_what_the_english_says() -> None:
    """Item 1: a new password switches the lock off, both switch API keys off, ten kinds of row."""
    en = _paragraph(_page("security.md"), "**Sign out everywhere**, at the top")
    de = _paragraph(_page("security.md", "de"), "**Überall abmelden** ist die Schaltfläche")
    assert "removes the passkeys and switches the lock off here" in en
    assert "entfernt die Passkeys ebenfalls und schaltet die App-Sperre hier aus" in de
    assert "[API key](#setting-api-keys) off" in en
    assert "[API-Schlüssel](#setting-api-keys) aus" in de
    assert "Unconfirmed by the server, it signs nothing out" in en
    assert "meldet sie niemanden ab" in de

    types = _read(REPO / "frontend" / "src" / "lib" / "types.ts")
    listed = re.search(r"ACTIVITY_KINDS: readonly ActivityKind\[\] = \[(.*?)\];", types, re.S)
    assert listed, "ACTIVITY_KINDS not found"
    kinds = [k for k in re.findall(r'"(\w+)"', listed.group(1)) if k != "journal"]
    assert len(kinds) == 10 and "waitlist" in kinds
    en_row = _paragraph(_page("errors.md"), "**Access**")
    de_row = _paragraph(_page("errors.md", "de"), "**Zugriff**")
    assert "Ten kinds of row" in en_row and "**Waitlist**" in en_row
    assert "Zehn Arten von Zeilen" in de_row and "**Warteliste**" in de_row
    assert "the passkey or recovery code it took" in en_row
    assert "dem Passkey oder Wiederherstellungscode, den sie verwendet hat" in de_row


def test_the_property_help_says_an_entry_without_a_rate_comes_last_on_its_side() -> None:
    """Item 2: the list sorts a withheld value after every priced one on its side (#2150)."""
    section = _read(REPO / "frontend" / "src" / "components" / "settings" / "sections" / "assets-and-investments.tsx")
    assert "Number(isOwed(a)) - Number(isOwed(b)) ||\n      Number(baseOf(a) === null) - Number(baseOf(b) === null)" in section
    paragraph = _paragraph(_page("property-and-debt.md"), "has no exchange rate")
    assert "comes last on its side" in paragraph


def test_the_erase_help_names_everything_the_script_reports_it_cannot_reach() -> None:
    """Item 3: the off-host copies, the journal, `.env` with its copies, and the certificates."""
    from scripts import erase_instance

    not_reached = next(line for line in erase_instance.Report().lines(applied=False) if line.startswith("not reached"))
    paragraph = _paragraph(_page("backups.md"), "cannot reach")
    for named in ("off-host cop", "systemd journal", "backend/.env", "backend/.env-backups/", "data/env-backups/", "data/certs/"):
        assert named in not_reached, f"the script's report no longer names {named!r}"
        assert named in paragraph, f"the #erase help does not name {named!r}"


def test_the_access_line_docs_name_the_client_and_the_subject_the_line_carries() -> None:
    """Item 4: since #2113 a failed or slow request's line names the client and the subject."""
    main = _read(REPO / "backend" / "app" / "main.py")
    assert main.count("client=%r, subject=%s, request_id=%s)") == 2
    rules = _read(REPO / "docs" / "rules" / "security.md")
    row = next(line for line in rules.splitlines() if line.lstrip().startswith("| journald, `balance.service`"))
    assert "client address" in row and "subject" in row
    en = _paragraph(_page("errors.md"), "**What a request id finds.**")
    assert "the client's address, the user or API key that asked" in en
    de = _paragraph(_page("errors.md", "de"), "**Was eine Request-ID findet.**")
    assert "der Adresse des Clients, dem Benutzer oder API-Schlüssel, der gefragt hat" in de


def test_the_audit_holds_the_pinned_scalar_version_to_the_advisory_database() -> None:
    """Item 5: no lockfile holds the Scalar bundle, so the audit asks OSV about the pinned version."""
    import sys

    import yaml

    sys.path.insert(0, str(REPO / "scripts"))
    import check_scalar_advisories as audit

    installer = _read(REPO / "backend" / "scripts" / "install_scalar_assets.sh")
    version = re.search(r'^VERSION="([^"]+)"$', installer, re.M)
    assert version and audit.pinned(audit.INSTALLER) == version.group(1)

    workflow = yaml.safe_load(_read(REPO / ".github" / "workflows" / "dependency-audit.yml"))
    runs = [step.get("run", "") for job in workflow["jobs"].values() for step in job.get("steps", [])]
    assert "python3 scripts/check_scalar_advisories.py" in runs

    asked: list[str] = []

    def answer(vulns: list[dict[str, str]]):
        def query(pinned_version: str) -> dict:
            asked.append(pinned_version)
            return {"vulns": vulns} if vulns else {}

        return query

    assert audit.main(query=answer([])) == 0
    assert audit.main(query=answer([{"id": "GHSA-xxxx-yyyy-zzzz"}])) == 1
    assert asked == [version.group(1)] * 2

    def offline(_version: str) -> dict:
        raise OSError("no route to api.osv.dev")

    assert audit.main(query=offline) == 2, "an audit that could not run never passes as clean"
    assert "OSV" in _paragraph(_read(REPO / "docs" / "rules" / "security.md"), "check_scalar_advisories.py")


def test_the_unlinked_receipt_upload_declares_the_404_it_answers() -> None:
    """Item 6: a `transaction_id` that names no transaction answers 404, on both upload routes."""
    from app.main import app

    endpoint = _read(REPO / "backend" / "app" / "api" / "v1" / "endpoints" / "attachments.py")
    assert 'status_code=status.HTTP_404_NOT_FOUND,\n            detail="Transaction not found"' in endpoint
    paths = app.openapi()["paths"]
    for path in ("/api/v1/transactions/attachments", "/api/v1/transactions/{transaction_id}/attachments"):
        assert paths[path]["post"]["responses"]["404"]["description"] == "Transaction not found", path


def test_four_comments_say_a_figure_without_a_rate_is_withheld_and_a_budget_is_in_the_base() -> None:
    """Item 7: no 1:1 valuation, no EUR target, and a goal with nothing arrived reads behind."""
    from app.models.category import Category

    frontend = REPO / "frontend" / "src"
    for path in frontend.rglob("*.ts*"):
        text = _read(path)
        assert "1:1-valued" not in text and "1:1 guess" not in text, path.relative_to(REPO)
    assert [c.name for c in Category.__table__.columns if c.doc and "EUR" in c.doc] == []
    assert "base currency" in (Category.__table__.columns["monthly_budget"].doc or "")
    alerts = _read(REPO / "backend" / "app" / "services" / "alerts.py")
    assert "shows a dash\n        # for both" not in alerts
    assert "where it reads behind (#2106)" in alerts
    fx_health = _read(REPO / "backend" / "tests" / "test_fx_health.py")
    assert "valued at a rate that does not exist" not in fx_health


@pytest.mark.asyncio
async def test_the_reset_between_tests_leaves_every_table_empty(db_session: AsyncSession) -> None:
    """Item 8: every table the models hold is emptied between tests, not only the ones named once."""
    from app.models.base import Base
    from app.models.founding_survey import FoundingSurvey
    from app.models.net_worth_milestone import NetWorthMilestone
    from tests.conftest import _RESET_TABLES, _reset_database

    db_session.add_all([FoundingSurvey(amount=5, locale="nl"), NetWorthMilestone(date=date(2026, 1, 1), label="House")])
    await db_session.commit()
    await _reset_database(db_session)

    left = {}
    for table in Base.metadata.sorted_tables:
        if table.name != "categories":
            left[table.name] = (await db_session.execute(text(f"SELECT COUNT(*) FROM {table.name}"))).scalar_one()
    assert {name: count for name, count in left.items() if count} == {}

    named = {*_RESET_TABLES, "categories"}
    assert [t.name for t in Base.metadata.sorted_tables if t.name not in named] == []


def _inherits_the_environment(node: ast.expr, module: ast.Module) -> bool:
    """An `env=` built on `os.environ` (or naming the variable itself), directly or through a name."""
    if isinstance(node, ast.Name):
        values = [
            n.value
            for n in ast.walk(module)
            if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == node.id for t in n.targets)
        ]
        return bool(values) and all(_inherits_the_environment(v, module) for v in values)
    if isinstance(node, ast.Dict):
        return any(k is None and ast.unparse(v) == "os.environ" for k, v in zip(node.keys, node.values, strict=True)) or any(
            isinstance(k, ast.Constant) and k.value == "PYTHONFAULTHANDLER" for k in node.keys
        )
    return False


def test_every_alembic_child_the_tests_start_prints_its_stack_on_a_crash() -> None:
    """Item 9: an alembic child that dies at exit under xdist leaves a stack, not nothing (6 October)."""
    child = subprocess.run(
        [sys.executable, "-c", "import faulthandler; print(faulthandler.is_enabled())"],
        env={**os.environ},
        capture_output=True,
        text=True,
        check=True,
    )
    assert child.stdout.strip() == "True", "a child of the test session starts without the fault handler"

    scratch = ast.parse('env = {"DATABASE_URL": "sqlite+aiosqlite:///x.db"}')
    assert not _inherits_the_environment(ast.parse("env", mode="eval").body, scratch)
    calls = 0
    for path in sorted((REPO / "backend" / "tests").glob("test_*.py")):
        module = ast.parse(_read(path))
        for node in ast.walk(module):
            if not (isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.List)):
                continue
            if not any(isinstance(e, ast.Constant) and e.value == "alembic" for e in node.args[0].elts):
                continue
            calls += 1
            env = next((k.value for k in node.keywords if k.arg == "env"), None)
            assert env is None or _inherits_the_environment(env, module), f"{path.name}:{node.lineno}"
    assert calls >= 20, f"found {calls} alembic children; the search no longer reads the tests"


def test_a_background_step_in_ci_that_fails_still_writes_its_exit_code(tmp_path: Path) -> None:
    """Item 11: under GitHub's `bash -e` a failing command ended its subshell before `echo $?`,
    and the wait read a 300 s timeout instead of the code. Each line runs here as the runner runs
    it, with its commands replaced by ones that fail with 3."""
    workflow = _read(REPO / ".github" / "workflows" / "ci.yml")
    lines = [line.strip() for line in workflow.splitlines() if re.fullmatch(r"\s*\(.*\.exit\"\) &", line)]
    assert len(lines) == 3, lines
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    (tmp_path / "frontend").mkdir()
    (stubs / "nohup").write_text('#!/bin/sh\nexec "$@"\n')
    for name in ("uv", "npx", "apt-get"):
        (stubs / name).write_text("#!/bin/sh\nexit 3\n")
    for stub in stubs.iterdir():
        stub.chmod(0o755)
    for line in lines:
        # The job's files live in its own $E2E_TMP (under $RUNNER_TEMP), not in a shared /tmp.
        probe = line.replace('"$E2E_TMP/', f'"{tmp_path}/').replace("sudo ", "")
        subprocess.run(
            ["bash", "-e", "-o", "pipefail", "-c", f"{probe}\nwait"],
            cwd=tmp_path,
            env={"PATH": f"{stubs}:/usr/bin:/bin"},
            check=True,
            timeout=60,
        )
        exit_file = Path(re.findall(r"> \"(\S+\.exit)\"\)", probe)[-1])
        assert exit_file.is_file() and exit_file.read_text().strip() == "3", line
