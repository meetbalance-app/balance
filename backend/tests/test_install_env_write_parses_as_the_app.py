"""install.sh's env_write finds a key's lines by the app's own parse of backend/.env (#2261 items 7, 8).

env_write matched one line at a time, so a line inside another key's quoted value that looked like
`KEY=…` was rewritten as KEY's (the other key's value changed under it), and a value of KEY that ran
over lines kept its tail, which the app then read as more settings. It now reads the whole text as
python-dotenv does and writes only KEY's own bindings, each replaced whole. The `:8000` callback
migration rewrote every line of its key, an operator's earlier line too; its mode `last` replaces only
the line the app reads. Each `.env` here is then read by python-dotenv itself, the app's reader.
"""

from __future__ import annotations

import io
import subprocess
from pathlib import Path

import pytest
from dotenv import dotenv_values

from tests.test_env_writers_keep_one_line import INSTALL_SH, _install
from tests.test_install_remote_url import _block


def _read(text: str) -> dict[str, str | None]:
    return dict(dotenv_values(stream=io.StringIO(text)))


# Each: a .env, then what `set KEY new` must leave of every other setting the app reads.
FILES = {
    "a-line-inside-another-value": 'NOTE="first\nKEY=inside\nlast"\nKEY=old\n',
    "only-inside-another-value": "NOTE='a\nKEY=inside'\nB=2\n",
    "its-own-value-over-lines": 'A=1\nKEY="one\ntwo\nB=hidden"\nC=3\n',
    "export-and-lower-case": "export key=old\nNOTE=\"x\nkey=in\"\n",
    "after-a-comment-after-a-space": "KEY= # note\nNOTE='a\nKEY=no'\n",
}


@pytest.mark.parametrize("text", FILES.values(), ids=FILES.keys())
def test_set_changes_what_the_app_reads_of_the_key_and_nothing_else(tmp_path: Path, text: str) -> None:
    before = _read(text)
    done, after_text = _install(tmp_path, 'set_or_append_env "$F" KEY "$V"\n', "new", text)
    assert done.returncode == 0, done.stderr
    after = _read(after_text)
    assert {k: v for k, v in after.items() if k.lower() != "key"} == {k: v for k, v in before.items() if k.lower() != "key"}
    assert [v for k, v in after.items() if k.lower() == "key"][-1] == "new"


def test_a_line_inside_another_keys_value_is_left_as_it_is(tmp_path: Path) -> None:
    """The issue's proof: a value spanning lines that holds `KEY=...` is left untouched by `set`."""
    text = 'NOTE="first\nKEY=inside\nlast"\nKEY=old\n'
    done, after = _install(tmp_path, 'set_or_append_env "$F" KEY "$V"\n', "new", text)
    assert done.returncode == 0, done.stderr
    assert after == 'NOTE="first\nKEY=inside\nlast"\nKEY=new\n'


def test_a_value_of_the_key_over_lines_is_replaced_whole(tmp_path: Path) -> None:
    done, after = _install(tmp_path, 'set_or_append_env "$F" KEY "$V"\n', "new", 'A=1\nKEY="one\nB=2"\nC=3\n')
    assert done.returncode == 0, done.stderr
    assert after == "A=1\nKEY=new\nC=3\n"


@pytest.mark.parametrize("mode", ["if-absent", "if-missing"])
def test_a_key_only_inside_another_value_is_absent_to_every_mode(tmp_path: Path, mode: str) -> None:
    text = "NOTE='a\nKEY=\nb'\n"
    done, after = _install(tmp_path, f'env_write {mode} "$F" KEY "$V"\n', "new", text)
    assert done.returncode == 0, done.stderr
    assert after == text + "\nKEY=new\n"
    assert _read(after)["NOTE"] == "a\nKEY=\nb"


# ── `last`: the `:8000` callback migration (item 8) ────────────────────────────────────────────

OLD = "http://box.lan:8000/api/v1/sync/callback"
NEW = "http://box.lan:3000/api/v1/sync/callback"


@pytest.mark.parametrize("operator, old", [
    ("ENABLE_BANKING_REDIRECT_URL=https://bank.example/cb\n", f"ENABLE_BANKING_REDIRECT_URL={OLD}\n"),
    ("ENABLE_BANKING_REDIRECT_URL=https://bank.example/cb\n", f"export ENABLE_BANKING_REDIRECT_URL={OLD}\n"),
    ("enable_banking_redirect_url=https://bank.example/cb\n", f"ENABLE_BANKING_REDIRECT_URL={OLD}\n"),
], ids=["plain", "export", "an-earlier-lower-case-line"])
def test_the_callback_migration_rewrites_only_the_line_the_app_reads(tmp_path: Path, operator: str, old: str) -> None:
    done, after = _install(tmp_path, 'env_write last "$F" ENABLE_BANKING_REDIRECT_URL "$V"\n', NEW, operator + old)
    assert done.returncode == 0, done.stderr
    assert after == operator + f"ENABLE_BANKING_REDIRECT_URL={NEW}\n"


def test_last_rewrites_the_spelling_the_app_reads_and_keeps_it(tmp_path: Path) -> None:
    """Of two spellings the app reads the one whose first line comes last, at its own last line
    (env_value's rule): `N=a`, `n=b`, `N=c` reads b. So `last` rewrites the `n=` line, spelled `n`,
    and the app reads the new value."""
    text = "N=a\nn=b\nN=c\n"
    done, after = _install(tmp_path, 'env_write last "$F" N "$V"\n', "new", text)
    assert done.returncode == 0, done.stderr
    assert after == "N=a\nn=new\nN=c\n"
    reads = subprocess.run(["bash", "-c", "SUDO=''\n" + _block("env_value() {", "}") + f'env_value "{tmp_path / ".env"}" N\n'],
                           capture_output=True, text=True, check=True).stdout
    assert reads == "new\n"


def test_step_4_migrates_the_callback_with_last() -> None:
    text = INSTALL_SH.read_text(encoding="utf-8")
    branch = text.split('elif [[ "$current_redirect" == *":8000/api/v1/sync/callback" ]]; then\n', 1)[1].split("\nfi\n", 1)[0]
    assert 'env_write last "$BACKEND_DIR/.env" "ENABLE_BANKING_REDIRECT_URL"' in branch
    assert "set_or_append_env" not in branch


def test_set_either_makes_the_app_read_the_value_or_writes_nothing(tmp_path: Path) -> None:
    """Fail closed: a later bare KEY hides any line set writes, so set refuses and leaves the file;
    a line of KEY's own that opens a quote it never closes is still replaced, and the app reads it."""
    hidden = "KEY=old\nKEY\n"
    done, after = _install(tmp_path, 'set_or_append_env "$F" KEY "$V"\n', "new", hidden)
    assert done.returncode != 0 and "nothing was written" in done.stderr
    assert after == hidden

    opened = "KEY=\"abc\nCORS_ORIGINS='[\"http://box.lan:3000\"]'\n"
    done, after = _install(tmp_path, 'set_or_append_env "$F" KEY "$V"\n', '["x"]', opened)
    assert done.returncode == 0, done.stderr
    assert _read(after) == {"KEY": '["x"]', "CORS_ORIGINS": '["http://box.lan:3000"]'}
