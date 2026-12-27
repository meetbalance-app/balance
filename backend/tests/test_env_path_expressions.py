"""A `.env` value that is a Python expression is not a path, and must not be obeyed.

THE DEFECT, MEASURED ON A PRODUCTION INSTALL (5 September 2026). `git status` there showed one
untracked entry:

    ?? "backend/BASE_DIR /"

Inside it, three nested directories and a real archived report:

    backend/BASE_DIR / "data" / "report_archives"/huishoudelijke-cashflow-20260625-131412-c74359cf.pdf

`backend/.env` carried, on two lines:

    REPORT_ARCHIVE_DIR=BASE_DIR / "data" / "report_archives"
    REPORT_SHARE_MOCK_DIR=BASE_DIR / "data" / "report_share_mock"

`gen_env_example.py` renders a field's default by `ast.literal_eval`, and a default written as an
expression over `BASE_DIR` cannot be evaluated that way. Its fallback was to emit the SOURCE TEXT
and carry on, under a comment reading "(should be in the overrides)". `install.sh` copies
`.env.example` to `.env`, the app read that text as a relative path, and created a directory whose
name is `BASE_DIR ` — trailing space and all.

WHY IT IS NOT COSMETIC. That directory sits outside `ReadWritePaths`, so under the hardened service
it is READ-ONLY: archiving a report there now fails with `[Errno 30]`, the third instance of the
same class as the certificate and the receipts. And because `ReportArchive.storage_path` is
absolute while `_resolve_storage_path` requires containment in the configured root, simply repairing
the setting would put an existing archive outside its own root — reachable by nothing.
"""

from __future__ import annotations

import pytest

from app.core.config import Settings


def test_an_unevaluated_default_in_env_is_not_obeyed(monkeypatch: pytest.MonkeyPatch) -> None:
    """The exact two lines the production `.env` carried."""
    monkeypatch.setenv("REPORT_ARCHIVE_DIR", 'BASE_DIR / "data" / "report_archives"')
    monkeypatch.setenv("REPORT_SHARE_MOCK_DIR", 'BASE_DIR / "data" / "report_share_mock"')

    settings = Settings()

    assert "BASE_DIR" not in str(settings.REPORT_ARCHIVE_DIR)
    assert "BASE_DIR" not in str(settings.REPORT_SHARE_MOCK_DIR)
    # And not merely sanitised into some other nonsense: it falls back to what the code ships.
    assert settings.REPORT_ARCHIVE_DIR.name == "report_archives"
    assert settings.REPORT_SHARE_MOCK_DIR.name == "report_share_mock"


def test_a_real_path_in_env_is_still_obeyed(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    """The repair must not swallow the setting itself — an operator who moves the archive elsewhere
    is doing something legitimate, and only the unevaluated-expression shape is refused."""
    elsewhere = tmp_path / "archives"
    monkeypatch.setenv("REPORT_ARCHIVE_DIR", str(elsewhere))

    settings = Settings()

    assert elsewhere == settings.REPORT_ARCHIVE_DIR


def test_the_generator_refuses_a_default_it_cannot_render() -> None:
    """The other half: the poison never reaches a `.env.example` again.

    Its fallback used to be `return text` under a comment saying the field "should be in the
    overrides". Every path setting is in the overrides today, so nothing is broken right now — and
    the sixth one somebody adds would repeat this exactly, silently, for every install made from
    the file afterwards.
    """
    from scripts import gen_env_example as generator

    name = "REPORT_ARCHIVE_DIR"
    expression = 'BASE_DIR / "data" / "report_archives"'

    assert generator._render_value(name, expression) == "./data/report_archives"

    saved = generator.VALUE_OVERRIDES.pop(name)
    try:
        with pytest.raises(ValueError, match="VALUE_OVERRIDES"):
            generator._render_value(name, expression)
    finally:
        generator.VALUE_OVERRIDES[name] = saved


# #1171 — the third shape of the same defect. `.env.example` is the file every fresh install copies
# to `.env`, and a `None` default rendered as the word `None`: pydantic read it as a string and
# every install between #1154 and this fix stopped at its first `get_settings()`. The two halves
# again: the file that ships must parse, and the generator must never write `None`.


def test_the_env_example_every_install_copies_parses(monkeypatch: pytest.MonkeyPatch) -> None:
    """`cp .env.example .env` is the install's first step; `Settings()` reading it is the second."""
    from pathlib import Path

    example = Path(__file__).resolve().parents[1] / ".env.example"
    # install.sh fills these two in right after the copy; the placeholders in the file are not values.
    monkeypatch.setenv("SECRET_KEY", "0123456789abcdef" * 3)
    monkeypatch.setenv("ENABLE_BANKING_APP_ID", "test-app-id")
    monkeypatch.delenv("SCHEDULE_OFFSET_MINUTES", raising=False)

    settings = Settings(_env_file=example)

    assert settings.SCHEDULE_OFFSET_MINUTES is None


def test_the_generator_leaves_a_none_default_unset() -> None:
    from scripts import gen_env_example as generator

    assert generator._render_value("SCHEDULE_OFFSET_MINUTES", "None") is None
    assert "# SCHEDULE_OFFSET_MINUTES=" in generator.build_env_example().splitlines()
    assert "SCHEDULE_OFFSET_MINUTES=None" not in generator.build_env_example()


def test_a_report_archived_under_the_rejected_root_is_still_readable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Repairing the setting must not strand what the broken one already wrote.

    `ReportArchive.storage_path` is absolute and `_resolve_storage_path` requires containment in
    the configured root — so moving that root puts every existing row outside it, and the archive
    answers as though the file were gone. The production box had exactly one such row.
    """
    from app.core import config as config_module
    from app.services.report_archives import _resolve_storage_path

    config_module.REJECTED_PATH_VALUES.clear()
    monkeypatch.setenv("REPORT_ARCHIVE_DIR", 'BASE_DIR / "data" / "report_archives"')
    config_module.get_settings.cache_clear()
    try:
        settings = config_module.get_settings()
        # The setting itself is healed...
        assert settings.REPORT_ARCHIVE_DIR.name == "report_archives"
        assert "BASE_DIR" not in str(settings.REPORT_ARCHIVE_DIR)

        stranded = (
            config_module.REJECTED_PATH_VALUES["REPORT_ARCHIVE_DIR"]
            / "huishoudelijke-cashflow-20260625-131412-c74359cf.pdf"
        )
        # ...and the row written under the old one still resolves rather than raising.
        assert _resolve_storage_path(str(stranded)) == stranded.resolve()
    finally:
        config_module.REJECTED_PATH_VALUES.clear()
        config_module.get_settings.cache_clear()


def test_a_path_outside_every_root_is_still_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """Accepting a second root must not turn the containment test into no test at all."""
    from app.core import config as config_module
    from app.services.report_archives import _resolve_storage_path

    config_module.REJECTED_PATH_VALUES.clear()
    monkeypatch.setenv("REPORT_ARCHIVE_DIR", 'BASE_DIR / "data" / "report_archives"')
    config_module.get_settings.cache_clear()
    try:
        with pytest.raises(ValueError, match="outside report archive directory"):
            _resolve_storage_path("/etc/passwd")
    finally:
        config_module.REJECTED_PATH_VALUES.clear()
        config_module.get_settings.cache_clear()


@pytest.mark.asyncio
async def test_the_relocation_carries_an_archive_out_of_the_named_directory(
    db_session, tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The directory is UNTRACKED inside the repository tree, so `git clean` would take the reports.

    Copies rather than moves, like the receipts before it: the service may not delete outside
    `data/`, and calling this a move would describe something the sandbox does not permit.
    """
    from app.core import config as config_module
    from app.models.auth import AuthUser
    from app.models.report_template import ReportArchive
    from app.services import local_files

    legacy_root = tmp_path / 'BASE_DIR / "data" / "report_archives"'
    new_root = tmp_path / "data" / "report_archives"
    stored = legacy_root / "huishoudelijke-cashflow-20260625-131412-c74359cf.pdf"
    stored.parent.mkdir(parents=True, exist_ok=True)
    stored.write_bytes(b"%PDF-1.4 a real report")

    monkeypatch.setenv("REPORT_ARCHIVE_DIR", str(new_root))
    config_module.get_settings.cache_clear()
    config_module.REJECTED_PATH_VALUES["REPORT_ARCHIVE_DIR"] = legacy_root
    try:
        owner = AuthUser(username="archive-owner", password_hash="dummy-hash")
        db_session.add(owner)
        await db_session.flush()
        db_session.add(
            ReportArchive(
                id="rpt_arc_probe",
                user_id=owner.id,
                filename=stored.name,
                storage_path=str(stored),
            )
        )
        await db_session.flush()

        moved = await local_files.relocate_report_archives(db_session)
        await db_session.flush()

        assert moved == 1
        row = await db_session.get(ReportArchive, "rpt_arc_probe")
        assert row is not None
        assert row.storage_path == str((new_root / stored.name).resolve())
        assert (new_root / stored.name).read_bytes() == b"%PDF-1.4 a real report"
        assert stored.exists(), "the original stays; the service may not delete outside data/"

        # Idempotent: it runs on every boot and keeps no marker.
        assert await local_files.relocate_report_archives(db_session) == 0
    finally:
        config_module.REJECTED_PATH_VALUES.clear()
        config_module.get_settings.cache_clear()


@pytest.mark.asyncio
async def test_an_install_that_never_had_a_bad_value_does_nothing(db_session) -> None:
    """Which is every install but the ones this repairs — the task must cost them nothing."""
    from app.core import config as config_module
    from app.services import local_files

    config_module.REJECTED_PATH_VALUES.clear()

    assert await local_files.relocate_report_archives(db_session) == 0
