"""Every writer of `.env` keeps a setting on one line, spelled as the settings route spells it (#1998).

Since #1739 the settings route refuses a value with a control character, quotes a value that needs
it with its backslashes escaped, and splits the file only where the reader does. The other writers
did none of it. `install.sh` wrote with `sed`, which took the value for a replacement — `&` put the
old line back, `|` ended the command — and appended whatever came, a line break included, which is
a second setting. The rule lives in one module now (`app/core/env_lines.py`); the settings route,
the heal and the rotation go through it, and `install.sh`, whose root run may not import from a
tree the service user owns, carries the same rule in `env_write`, held to it here.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from app.core.env_lines import env_lines, format_env_value
from tests.test_install_proxy_and_passkeys import _functions

REPO_ROOT = Path(__file__).resolve().parents[2]
INSTALL_SH = REPO_ROOT / "install.sh"
#: What `str.splitlines()` breaks on besides `\n` and `\r` (#1739).
LINE_BREAKS_SPLITLINES_ADDS = ["\v", "\f", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029"]


def _install(tmp_path: Path, call: str, value: str, env: str) -> tuple[subprocess.CompletedProcess[str], str]:
    """`call` (an install.sh writer, with "$F" for the file and "$V" for the value) on `env`."""
    target = tmp_path / ".env"
    target.write_text(env, encoding="utf-8")
    target.chmod(0o600)
    script = "SUDO=''\n" + _functions(INSTALL_SH.read_text(encoding="utf-8"))
    done = subprocess.run(
        ["bash", "-c", script + call],
        env={**os.environ, "F": str(target), "V": value},
        capture_output=True,
        text=True,
        check=False,
    )
    return done, target.read_text(encoding="utf-8")


VALUES = ["plain", "a&b|c\\d", "two words", "with # hash", 'say "hi"', "it's", "tab\there", "back\\slash and space"]


@pytest.mark.parametrize("value", VALUES)
def test_install_sh_spells_a_value_as_the_settings_route_does(tmp_path: Path, value: str) -> None:
    done, env = _install(tmp_path, 'set_or_append_env "$F" KEY "$V"\n', value, "A=1\nKEY=old\nB=2\n")
    assert done.returncode == 0, done.stderr
    assert env == f"A=1\nKEY={format_env_value(value)}\nB=2\n"


@pytest.mark.parametrize("value", ["x\nADMIN_TOKEN=1", "x\rADMIN_TOKEN=1", "a\x01b", "a\x7fb", *LINE_BREAKS_SPLITLINES_ADDS])
@pytest.mark.parametrize("call", ['set_or_append_env "$F" KEY "$V"\n', 'set_env_if_missing "$F" NEW "$V"\n'])
def test_install_sh_refuses_a_value_that_is_more_than_one_line(tmp_path: Path, value: str, call: str) -> None:
    done, env = _install(tmp_path, call, value, "A=1\n")
    assert done.returncode != 0
    assert env == "A=1\n"
    with pytest.raises(ValueError):
        format_env_value(value)


def test_install_sh_sets_every_line_of_the_key_and_keeps_the_rest(tmp_path: Path) -> None:
    """The reader takes a name's last line, so emptying a setting means every line of it."""
    done, env = _install(
        tmp_path,
        'env_after_hardening set "$F" TLS_CERT_FILE ""\n',
        "",
        "TLS_CERT_FILE=/a\nNOTE=x\u2028y\nTLS_CERT_FILE=/b\n",
    )
    assert done.returncode == 0, done.stderr
    assert env == "TLS_CERT_FILE=\nNOTE=x\u2028y\nTLS_CERT_FILE=\n"
    assert (tmp_path / ".env").stat().st_mode & 0o777 == 0o600


def test_install_sh_appends_a_missing_key_after_a_blank_line(tmp_path: Path) -> None:
    done, env = _install(tmp_path, 'set_env_if_missing "$F" NEW "$V"\n', "v", "A=1\n")
    assert done.returncode == 0, done.stderr
    assert env == "A=1\n\nNEW=v\n"
    done, env = _install(tmp_path, 'set_env_if_missing "$F" A "$V"\n', "v", "A=1\n")
    assert env == "A=1\n"


def test_install_sh_fills_an_empty_line_only_where_missing(tmp_path: Path) -> None:
    done, env = _install(tmp_path, 'env_after_hardening if-missing "$F" RP "$V"\n', "box.lan", "RP=\nX=1\n")
    assert done.returncode == 0, done.stderr
    assert env == "RP=box.lan\nX=1\n"
    done, env = _install(tmp_path, 'env_after_hardening if-missing "$F" RP "$V"\n', "box.lan", "RP=mine.lan\n")
    assert env == "RP=mine.lan\n"
    done, env = _install(tmp_path, 'env_after_hardening if-missing "$F" RP "$V"\n', "box.lan", "X=1\n")
    assert env == "X=1\n\nRP=box.lan\n"


def _names(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


def test_install_sh_refuses_a_value_that_is_not_utf8_and_leaves_the_file(tmp_path: Path) -> None:
    """A byte that is not UTF-8 reaches the writer as a surrogate, which no control-character check
    sees; the writer that opened `.env` for writing first and encoded after left it empty."""
    before = "SECRET_KEY=keepme\nA=1\n"
    not_utf8 = "/srv/caf" + chr(0xDCE9) + "/b.tar"
    done, env = _install(tmp_path, 'set_or_append_env "$F" PREBUILT "$V"\n', not_utf8, before)
    assert done.returncode != 0
    assert (tmp_path / ".env").read_bytes() == before.encode()
    assert _names(tmp_path) == [".env"]


def test_the_shared_rule_refuses_a_value_that_is_not_utf8() -> None:
    """A lone surrogate (JSON `"\\udce9"`) passes the control-character check and cannot be written
    as UTF-8; refused by the rule, it never reaches a writer that truncates `.env` first (#2102)."""
    with pytest.raises(ValueError):
        format_env_value("a" + chr(0xDCE9))
    with pytest.raises(ValueError):
        format_env_value("/srv/caf" + chr(0xD800) + "/b.tar")


@pytest.mark.parametrize("key", ["KEY", "SETTING_5"], ids=["appended", "replaced"])
def test_install_sh_leaves_the_file_whole_when_the_write_fails(tmp_path: Path, key: str) -> None:
    """A full disk, stood in for by a file-size limit below the file's size: the write fails partway,
    and `.env` (its key among the lines) stays as it was, with no half-written copy beside it."""
    before = "SECRET_KEY=keepme\n" + "".join(f"SETTING_{i}=value\n" for i in range(200))
    done, env = _install(tmp_path, f'ulimit -f 1\nset_or_append_env "$F" {key} "$V"\n', "v", before)
    assert done.returncode != 0
    assert env == before
    assert _names(tmp_path) == [".env"]


def test_install_sh_keeps_the_owner_and_mode_of_the_file(tmp_path: Path) -> None:
    """The new text replaces the file whole, from a copy beside it that has the file's owner and mode
    (a `.env` that is a link is refused since #2190: test_install_env_write_refuses_a_link.py)."""
    real = tmp_path / "kept" / ".env"
    real.parent.mkdir()
    real.write_text("A=1\n", encoding="utf-8")
    real.chmod(0o640)
    if os.geteuid() == 0:
        os.chown(real, 65534, 65534)
    owner = (real.stat().st_uid, real.stat().st_gid)
    script = "SUDO=''\n" + _functions(INSTALL_SH.read_text(encoding="utf-8"))
    done = subprocess.run(
        ["bash", "-c", script + 'set_or_append_env "$F" A 2\n'],
        env={**os.environ, "F": str(real)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert real.read_text(encoding="utf-8") == "A=2\n"
    assert real.stat().st_mode & 0o7777 == 0o640
    assert (real.stat().st_uid, real.stat().st_gid) == owner
    assert _names(real.parent) == [".env"]


def test_the_lines_are_the_readers() -> None:
    text = "A=1\r\nB=x" + "".join(LINE_BREAKS_SPLITLINES_ADDS) + "y\rC=3\n"
    assert env_lines(text) == ["A=1", "B=x" + "".join(LINE_BREAKS_SPLITLINES_ADDS) + "y", "C=3"]
    assert env_lines("") == []
    assert env_lines("A=1") == ["A=1"]
