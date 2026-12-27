"""#2170 item 11 — the rotation and the heal read `.env` key names as the app does.

The app reads `.env` with `case_sensitive=False` (app/core/config.py): `database_url=…` is its
DATABASE_URL, and of a key's lines in any case the last wins. rotate_secret looked a key up as
written, so a hand-written `database_url=` was the app's database while the rotation fell back to
the default one and re-encrypted another database; and its writer replaced only `SECRET_KEY` lines,
so a later `secret_key=` line kept the app on the old key. heal_env_defaults split a line at `=`
as it stood, so `export KEY=<source text>` was never healed, and nor was a lower-case key, both of
which the app reads and warns about at every start.
"""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from dotenv import dotenv_values

from scripts import heal_env_defaults, rotate_secret


def _as_the_app_reads(env_file: Path, key: str) -> str | None:
    """pydantic-settings with case_sensitive=False: dotenv's values, every name lower-cased in turn."""
    lowered = {name.lower(): value for name, value in dotenv_values(env_file, interpolate=False).items()}
    return lowered.get(key.lower())


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("database_url=sqlite+aiosqlite:////srv/x.db\n", "sqlite+aiosqlite:////srv/x.db"),
        ("DATABASE_URL=sqlite:///a.db\ndatabase_url=sqlite:///b.db\n", "sqlite:///b.db"),
        ("database_url=sqlite:///a.db\nexport Database_Url=sqlite:///b.db\n", "sqlite:///b.db"),
    ],
    ids=["lower-case", "lower-case-last", "export-mixed-case-last"],
)
def test_the_rotation_reads_the_database_the_app_reads(tmp_path: Path, text: str, expected: str) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(text, encoding="utf-8")

    assert rotate_secret._read_env_value(env_file, "DATABASE_URL") == expected
    assert _as_the_app_reads(env_file, "DATABASE_URL") == expected


def test_the_rotation_moves_every_line_the_app_may_take_its_key_from(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("SECRET_KEY=first\nOTHER=kept\nsecret_key=the-one-in-force\n", encoding="utf-8")

    rotate_secret._write_env_secret_key(env_file, "n" * 64)

    assert _as_the_app_reads(env_file, "SECRET_KEY") == "n" * 64
    assert env_file.read_text(encoding="utf-8") == f"SECRET_KEY={'n' * 64}\nOTHER=kept\nSECRET_KEY={'n' * 64}\n"


@pytest.mark.parametrize(
    "line",
    [
        'export REPORT_ARCHIVE_DIR=BASE_DIR / "data" / "report_archives"',
        'report_archive_dir=BASE_DIR / "data" / "report_archives"',
        "export\tschedule_offset_minutes=None",
    ],
    ids=["export", "lower-case", "export-lower-case-none"],
)
def test_the_heal_finds_a_dead_line_however_the_app_would_read_it(line: str) -> None:
    text = f"SECRET_KEY=x\n{line}\n"
    assert dotenv_values(stream=io.StringIO(line), interpolate=False), "the app reads this line"

    assert heal_env_defaults.dead_lines(text) == [(2, line)]


def test_the_heal_still_leaves_a_real_path_alone_when_exported() -> None:
    assert heal_env_defaults.dead_lines("export REPORT_ARCHIVE_DIR=/srv/balance/archives\n") == []
