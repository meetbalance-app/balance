"""The `.env` repair removes only source text, and leaves a real path alone.

The warning this fixes is visible on every boot of an install written before the generator was
taught to refuse an unrenderable default — twice per process, so four to six times per update. The
danger of a tool that edits `.env` is the opposite one: deleting a line the operator meant. Both
directions are asserted here, and the constants are held against `config.py` so the two lists
cannot drift apart.
"""

from __future__ import annotations

from app.core.config import _PATH_CONSTANT_NAMES
from scripts.heal_env_defaults import (
    NONE_DEFAULT_KEYS,
    PATH_CONSTANT_NAMES,
    WATCHED_KEYS,
    dead_lines,
)


def test_the_two_lists_are_the_same_list() -> None:
    """A constant added to config.py's validator must reach the repair, or it heals nothing."""
    assert set(PATH_CONSTANT_NAMES) == set(_PATH_CONSTANT_NAMES)


def test_watched_keys_are_the_ones_config_validates() -> None:
    """Read from the source rather than restated: the validator's decorator lists them."""
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "app" / "core" / "config.py").read_text()
    block = source[source.index("REJECTED_PATH_VALUES: dict") : source.index("_an_unevaluated_default_is_not_a_path")]
    for key in WATCHED_KEYS:
        assert f'"{key}"' in block, f"{key} is not in config.py's validator list"


def test_removes_an_unevaluated_default() -> None:
    text = 'REPORT_ARCHIVE_DIR=BASE_DIR / "data" / "report_archives"\n'
    assert [number for number, _ in dead_lines(text)] == [1]


def test_removes_every_watched_key_in_that_shape() -> None:
    text = "\n".join(f'{key}=BASE_DIR / "data" / "x"' for key in WATCHED_KEYS) + "\n"
    assert len(dead_lines(text)) == len(WATCHED_KEYS)


def test_leaves_a_real_path_alone() -> None:
    """THE DIRECTION THAT MATTERS. An operator who set a genuine path keeps it."""
    text = (
        "REPORT_ARCHIVE_DIR=/srv/balance/archives\n"
        "ENABLE_BANKING_CERT_PATH=/etc/balance/eb.pem\n"
    )
    assert dead_lines(text) == []


def test_leaves_an_unrelated_key_alone_even_in_that_shape() -> None:
    """The key must be watched AND the value be source text; one alone is not enough."""
    assert dead_lines('SOME_OTHER_DIR=BASE_DIR / "data" / "x"\n') == []


def test_ignores_comments_and_blank_lines() -> None:
    text = '# REPORT_ARCHIVE_DIR=BASE_DIR / "data" / "report_archives"\n\n'
    assert dead_lines(text) == []


# #1171 — a `KEY=None` line for a key whose default is None.


def test_none_default_keys_are_the_ones_config_defaults_to_none() -> None:
    import re
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "app" / "core" / "config.py").read_text()
    in_config = set(re.findall(r"^\s+([A-Z_]+): [^=\n]*\| None = None\b", source, re.MULTILINE))
    assert set(NONE_DEFAULT_KEYS) == in_config, f"config.py's None-defaults are {sorted(in_config)}"


def test_removes_a_none_written_as_a_word() -> None:
    text = "SCHEDULE_OFFSET_MINUTES=None\nSYNC_INTERVAL_HOURS=6\n"
    assert dead_lines(text) == [(1, "SCHEDULE_OFFSET_MINUTES=None")]


def test_leaves_a_set_offset_alone() -> None:
    assert dead_lines("SCHEDULE_OFFSET_MINUTES=17\n") == []
    assert dead_lines("SCHEDULE_OFFSET_MINUTES=\n") == []


def test_a_heal_leaves_a_ring_of_two_backups_not_a_heap(tmp_path, monkeypatch, capsys) -> None:
    """#1115: the copy the heal makes joins a ring of two per family; older copies go."""
    from scripts import heal_env_defaults

    env = tmp_path / ".env"
    env.write_text('SECRET_KEY=abc\nREPORT_ARCHIVE_DIR=BASE_DIR / "data" / "report_archives"\n', encoding="utf-8")
    for stamp in ("20260901120000", "20260902120000"):
        (tmp_path / f".env.bak-{stamp}").write_text("SECRET_KEY=old\n", encoding="utf-8")
    monkeypatch.setattr(heal_env_defaults, "ENV_FILE", env)
    monkeypatch.setattr(heal_env_defaults.sys, "argv", ["heal_env_defaults", "--auto"])

    assert heal_env_defaults.main() == 0

    # The new copy lands in the ring beside `.env` (#1115); the two seeded ones lie beside the file
    # as copies from before the move did. One family across both places: the oldest goes.
    ring = tmp_path / ".env-backups"
    left = sorted(p.name for p in [*tmp_path.glob(".env.bak-*"), *ring.glob(".env.bak-*")])
    assert len(left) == 2 and ".env.bak-20260901120000" not in left
    assert len(list(ring.glob(".env.bak-*"))) == 1, "the fresh copy is in the ring"
    assert "pruned an older backup: .env.bak-20260901120000" in capsys.readouterr().out


# #1998 — the heal splits `.env` where the reader does (#1739), and nowhere else.


def test_a_heal_keeps_a_line_with_a_character_splitlines_breaks_on(tmp_path, monkeypatch) -> None:
    """`str.splitlines()` also breaks on U+2028, U+0085, \\v, \\f and \\x1c-\\x1e. The heal read the file
    with it and wrote it back joined by `\\n`, so such a character inside a value came out as a line
    break, and what followed it as a line of its own: a setting the operator never wrote."""
    from scripts import heal_env_defaults

    env = tmp_path / ".env"
    kept = 'SMTP_FROM="Balance\u2028ADMIN_TOKEN=x"\nNOTE=a\x1cb\n'
    env.write_text(kept + 'REPORT_ARCHIVE_DIR=BASE_DIR / "data" / "report_archives"\n', encoding="utf-8")
    monkeypatch.setattr(heal_env_defaults, "ENV_FILE", env)
    monkeypatch.setattr(heal_env_defaults.sys, "argv", ["heal_env_defaults", "--auto"])

    assert heal_env_defaults.main() == 0

    assert env.read_text(encoding="utf-8") == kept


def test_the_line_numbers_are_the_readers() -> None:
    text = 'NOTE=a\u2028b\nREPORT_ARCHIVE_DIR=BASE_DIR / "x"\n'
    assert [number for number, _ in dead_lines(text)] == [2]
