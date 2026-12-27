"""Every script that reads backend/.env reads a line as the app reads it (#2221, item 4).

The app reads `.env` through python-dotenv with names in any case (`case_sensitive=False`): a line
may start with `export `, spell the name in lower case, put spaces around the `=`, quote the value
and end in a comment, and the last line naming the setting wins. The scripts matched `^NAME=` with
sed or grep, so `export DATABASE_URL=sqlite:///x.db` or `database_url=…` made the pre-update copy
and its check take balance.db in the default folder, not the database the app runs on; the update
read the channel, the recorded bundle and the landing switch past such a line, and backup_copy
looked the name up case-sensitively. Each reader below runs as written (a script, or its function
or block cut out by its own lines) over one `.env` per line shape, and must read what the app's
own reader (`_LiteralDotEnvSettingsSource`) reads from the same file. #2238 adds what a line-by-line
reader got wrong: escapes in quotes, a quoted value over lines, and a name in two spellings taking
turns; each copy of `env_value` is held to the app on those and on random files.
"""

from __future__ import annotations

import os
import random
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

from app.core.config import Settings, _LiteralDotEnvSettingsSource

REPO_ROOT = Path(__file__).resolve().parents[2]
INSTALL_SH = REPO_ROOT / "install.sh"
APPLY_UPDATE = REPO_ROOT / "scripts" / "apply_update.sh"
DATABASE_PATH = REPO_ROOT / "scripts" / "database_path.sh"
SMOKE_CHECK = REPO_ROOT / "scripts" / "smoke_check.sh"

# The line shapes, `{N}` the name as the app spells it, `{n}` in lower case, `{V}` the value.
SHAPES = {
    "plain": "{N}={V}\n",
    "export": "export {N}={V}\n",
    "lower-case": "{n}={V}\n",
    "spaces-around-the-sign": "{N} = {V}\n",
    "a-non-breaking-space-before-the-sign": "{N}\u00a0={V}\n",
    "export-quoted-commented": '  export {N}="{V}"  # set by hand\n',
    "single-quoted": "{N}='{V}'\n",
    "last-line-wins": "{N}=an-earlier-value\nexport {n}={V}\n",
    "a-comment-line-after": "{N}={V}\n# {N}=commented-out\n",
    "crlf": "OTHER=1\r\n{N}={V}\r\n",
    # #2238: the app keeps a spelling's place from its first line and reads the last spelling placed.
    "interleaved-spellings": "{N}=an-earlier-value\n{n}={V}\n{N}=a-later-value\n",
    "a-quoted-value-over-lines-holds-the-name": '{N}={V}\nOTHER="one\n{N}=inside-a-value\n"\n',
    "a-single-quoted-value-over-lines": "{N}={V}\nOTHER='one\n{N}=inside-a-value'  # c\n",
}


def _lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines()


def _function(path: Path, name: str) -> str:
    """The function `name` of the script, to its closing brace; nothing where the script has none."""
    lines = _lines(path)
    starts = [i for i, line in enumerate(lines) if line.startswith(f"{name}() {{")]
    if not starts:
        return ""
    return "\n".join(lines[starts[0] : lines.index("}", starts[0] + 1) + 1]) + "\n"


def _fenced(path: Path, marker: str, end: str) -> str:
    """From the line holding `marker` to the next line equal to `end`."""
    lines = _lines(path)
    start = next(i for i, line in enumerate(lines) if marker in line)
    return "\n".join(lines[start : lines.index(end, start + 1) + 1]) + "\n"


def _bash(script: str, cwd: Path) -> str:
    env = {k: v for k, v in os.environ.items()
           if k not in ("DATABASE_URL", "BALANCE_DATA_DIR", "BALANCE_PREBUILT_FRONTEND", "BALANCE_UPDATE_CHANNEL")}
    # Bytes, not text: universal newlines would turn a `\r` a reader kept into a line end.
    done = subprocess.run(["bash", "-c", script], cwd=cwd, env=env, capture_output=True, timeout=60)
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    return done.stdout.decode("utf-8").rstrip("\n")


def _tree(tmp: Path, env_text: str) -> Path:
    (tmp / "backend").mkdir(parents=True, exist_ok=True)
    (tmp / "backend" / ".env").write_text(env_text, encoding="utf-8", newline="")
    return tmp


# ── The readers, each over `<tree>/backend/.env` ──────────────────────────────────────────────


def _database_path(tree: Path) -> str:
    (tree / "scripts").mkdir(exist_ok=True)
    (tree / "scripts" / "database_path.sh").write_text(DATABASE_PATH.read_text(encoding="utf-8"), encoding="utf-8")
    return _bash(f'bash "{tree}/scripts/database_path.sh"', tree)


def _install_function(tree: Path, call: str) -> str:
    helpers = "".join(_function(INSTALL_SH, name) for name in ("env_value", "env_last", "app_database", "follows_main",
                                                             "proxies_outside_the_box"))
    return _bash(f'set -euo pipefail\nSUDO=""\nBACKEND_DIR="{tree}/backend"\nINSTALL_DIR="{tree}"\n'
                 + helpers + call, tree)


def _update_block(tree: Path, marker: str, end: str, echo: str) -> str:
    return _bash("set -Eeuo pipefail\n" + f'REPO_ROOT="{tree}"\n' + _function(APPLY_UPDATE, "env_value")
                 + _fenced(APPLY_UPDATE, marker, end) + f'echo "{echo}"\n', tree)


def _smoke_token(tree: Path) -> str:
    """The smoke check's line that reads the token, run from a file: the reader before #2221 nests
    quotes in `$(…)`, which the suite's net for `bash -c` scripts cannot read."""
    line = next(line for line in _lines(SMOKE_CHECK) if line.startswith('api_token="$('))
    script = tree / "smoke-token.sh"
    script.write_text(f'set -euo pipefail\nREPO_ROOT="{tree}"\n' + _function(SMOKE_CHECK, "env_value") + line
                      + '\necho "$api_token"\n', encoding="utf-8")
    return _bash(f'bash "{script}"', tree)


def _backup_copy(tree: Path, call: str, monkeypatch: pytest.MonkeyPatch) -> str:
    from scripts import backup_copy

    monkeypatch.setattr(backup_copy, "env_file_path", lambda: tree / "backend" / ".env")
    for name in ("DATABASE_URL", "SECRET_KEY", "database_url", "secret_key"):
        monkeypatch.delenv(name, raising=False)
    if call == "database":
        return str(backup_copy.installation_database())
    return backup_copy.installation_secret_key()


DB_URL = "sqlite+aiosqlite:////srv/ledger/x2221.db"
DB_FILE = "/srv/ledger/x2221.db"

Reader = Callable[[Path, pytest.MonkeyPatch], str]
# (name, value, what the reader shows for it, the reader)
READERS: dict[str, tuple[str, str, str, Reader]] = {
    "database_path.sh": ("DATABASE_URL", DB_URL, DB_FILE, lambda t, _: _database_path(t)),
    "install.sh app_database": (
        "DATABASE_URL", DB_URL, DB_FILE, lambda t, _: _install_function(t, f'app_database "{t}"\n')),
    "install.sh env_last": (
        "WEBAUTHN_RP_ID", "home.local", "home.local", lambda t, _: _install_function(t, "env_last WEBAUTHN_RP_ID\n")),
    "install.sh follows_main": (
        "BALANCE_UPDATE_CHANNEL", "main", "main",
        lambda t, _: _install_function(t, "if follows_main; then echo main; else echo releases; fi\n")),
    "install.sh proxies_outside_the_box": (
        "TRUSTED_PROXY_IPS", "192.0.2.10", "192.0.2.10", lambda t, _: _install_function(t, "proxies_outside_the_box\n")),
    "apply_update.sh BALANCE_PREBUILT_FRONTEND": (
        "BALANCE_PREBUILT_FRONTEND", "/srv/bundles/balance-frontend.tar.gz", "/srv/bundles/balance-frontend.tar.gz",
        lambda t, _: _update_block(t, "# THE ROUTE THE INSTALL TOOK (#1523).", "fi", "$PREBUILT_FRONTEND")),
    "apply_update.sh BALANCE_UPDATE_CHANNEL": (
        "BALANCE_UPDATE_CHANNEL", "main", "main",
        lambda t, _: _update_block(t, "# THE UPDATE CHANNEL (#2085", "fi", "$UPDATE_CHANNEL")),
    "apply_update.sh LANDING_PAGE": (
        "LANDING_PAGE", "true", "1",
        lambda t, _: _update_block(t, "# THE LANDING ONLY WHERE IT IS SERVED (#2085).", "esac", "$LANDING_ON")),
    "smoke_check.sh API_TOKEN": ("API_TOKEN", "t2221-token", "t2221-token", lambda t, _: _smoke_token(t)),
    "backup_copy installation_database": (
        "DATABASE_URL", DB_URL, DB_FILE, lambda t, mp: _backup_copy(t, "database", mp)),
    "backup_copy installation_secret_key": (
        "SECRET_KEY", "k2221-from-the-file", "k2221-from-the-file", lambda t, mp: _backup_copy(t, "key", mp)),
}


def _app_reads(path: Path, name: str) -> str | None:
    """What the app's settings read for `name` from the file at `path`."""
    source = _LiteralDotEnvSettingsSource(Settings, env_file=path)
    return source._read_env_file(path).get(name.lower())


@pytest.mark.parametrize("shape", list(SHAPES))
@pytest.mark.parametrize("reader", list(READERS))
def test_each_reader_reads_a_line_as_the_app_does(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reader: str, shape: str,
) -> None:
    name, value, shown, read = READERS[reader]
    tree = _tree(tmp_path, SHAPES[shape].format(N=name, n=name.lower(), V=value))

    assert _app_reads(tree / "backend" / ".env", name) == value, "the app reads the value from this shape"
    assert read(tree, monkeypatch) == shown


# ── The four copies of the shell reader, value for value against the app (#2238, item 2) ──────

COPIES = {"install.sh": INSTALL_SH, "apply_update.sh": APPLY_UPDATE, "database_path.sh": DATABASE_PATH,
          "smoke_check.sh": SMOKE_CHECK}

# What a value's text decodes to, the file each shape writes, for the setting `X`.
DECODED = {
    "double-quoted-escapes": "X=\"a\\nb\\tc\\\\d\\\"e\\'f\"\n",
    "double-quoted-control-escapes": 'X="<\\a\\b\\f\\v\\r>"\n',
    "an-escaped-backslash-before-n": 'X="a\\\\nb"\n',
    "an-unknown-escape-stays": 'X="a\\qb"\n',
    "single-quoted-escapes": "X='a\\nb\\'c\\\\d\\\"e'\n",
    "double-quoted-over-lines": 'X="one\ntwo  # not a comment\nthree"  # a comment\n',
    "single-quoted-over-lines": "X='one\ntwo'\n",
    "an-escaped-newline-in-quotes": 'X="one\\\ntwo"\n',
    "interleaved-spellings": "X=a\nx=b\nX=c\n",
    "interleaved-the-other-way": "x=a\nX=b\nx=c\n",
    "a-value-over-lines-hides-a-line": 'X=a\nY="one\nX=hidden\n"\n',
    "junk-after-a-value-over-lines": 'X=a\nY="one\nX=hidden" junk\nZ=1\n',
    "an-unclosed-quote-skips-its-line": 'X="unclosed\nX=b\n',
    "a-bare-name-unsets": "X=a\nX\n",
    "a-bare-name-in-another-spelling-unsets": "X=a\nx # gone\n",
    "a-quoted-name": "'X'=b\n",
    "a-byte-order-mark": "\ufeffX=b\n",
    "carriage-returns-alone": "Y=1\rX=b\r",
    "a-space-and-a-hash-after-the-sign": "X= # a comment\n",
    "a-tab-and-a-hash-after-the-sign": "X=\t#a comment\nY=1\n",
    "a-hash-right-after-the-sign": "X=# kept\n",
    "a-non-breaking-space-and-a-hash-after-the-sign": "X=\u00a0#c\nY=1\n",
    "a-non-breaking-space-before-a-comment": "X=a\u00a0#c\n",
    "a-non-breaking-space-before-the-sign": "X\u00a0=1\n",
    "a-non-breaking-space-before-the-sign-of-a-later-line": "X=a\nX\u00a0=sqlite:////srv/other/money.db\n",
    "a-bare-name-and-a-non-breaking-space-unsets": "X=a\nX\u00a0#c\n",
    "no-final-newline": "X=b",
}


def _copy_reads(script: Path, env: Path) -> str:
    """What the script's env_value gives a caller (`$(…)`, trailing newlines dropped) for X."""
    code = 'SUDO=""\n' + _function(script, "env_value") + 'v="$(env_value "$1" X)"\nprintf %s "$v"\n'
    done = subprocess.run(["bash", "-c", code, "reader", str(env)], capture_output=True, timeout=30)
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    return done.stdout.decode("utf-8")


@pytest.mark.parametrize("shape", list(DECODED))
@pytest.mark.parametrize("copy", list(COPIES))
def test_each_copy_of_the_shell_reader_decodes_a_value_as_the_app_does(tmp_path: Path, copy: str, shape: str) -> None:
    env = tmp_path / ".env"
    env.write_text(DECODED[shape], encoding="utf-8", newline="")
    app = _app_reads(env, "X")

    assert _copy_reads(COPIES[copy], env) == (app or "").rstrip("\n")


def test_the_shapes_above_are_what_the_app_reads(tmp_path: Path) -> None:
    """The table's expectations, spelled out, so a python-dotenv that reads one differently shows."""
    expected = {
        "double-quoted-escapes": "a\nb\tc\\d\"e'f",
        "an-escaped-backslash-before-n": "a\\nb",
        "an-unknown-escape-stays": "a\\qb",
        "single-quoted-escapes": "a\\nb'c\\d\\\"e",
        "double-quoted-over-lines": "one\ntwo  # not a comment\nthree",
        "interleaved-spellings": "b",
        "interleaved-the-other-way": "b",
        "a-value-over-lines-hides-a-line": "a",
        "junk-after-a-value-over-lines": "a",
        "an-unclosed-quote-skips-its-line": "b",
        "a-bare-name-unsets": None,
        "a-quoted-name": "b",
        "a-byte-order-mark": "b",
        # python-dotenv 1.2.4 (#2365): whitespace and then `#` after the sign is an empty value and a
        # comment; a `#` right after the sign is still the value's first character.
        "a-space-and-a-hash-after-the-sign": "",
        "a-tab-and-a-hash-after-the-sign": "",
        "a-hash-right-after-the-sign": "# kept",
        # A non-breaking space is whitespace to the app as well (#2382).
        "a-non-breaking-space-and-a-hash-after-the-sign": "",
        "a-non-breaking-space-before-a-comment": "a",
        # The name ends at it too (#2382).
        "a-non-breaking-space-before-the-sign": "1",
        "a-non-breaking-space-before-the-sign-of-a-later-line": "sqlite:////srv/other/money.db",
        "a-bare-name-and-a-non-breaking-space-unsets": None,
    }
    read = {}
    for shape in expected:
        env = tmp_path / f"{shape}.env"
        env.write_text(DECODED[shape], encoding="utf-8", newline="")
        read[shape] = _app_reads(env, "X")

    assert read == expected


# The pieces a random file is made of: names in two spellings, quotes, escapes, comments, line ends.
_PIECES = ["X", "x", "Y", "export ", "=", " ", "\t", "#", '"', "'", "\\", "\n", "\r", "a", "n", " #", "\\n",
           '\\"', "\\'", "\\\\", "'X'", "\f", "\ufeff", "é",
           "\u00a0", "à", "©"]


@pytest.mark.parametrize("copy", list(COPIES))
def test_each_copy_reads_random_files_as_the_app_does(tmp_path: Path, copy: str) -> None:
    """Six hundred files of random pieces, one bash for all: any shape the table above misses."""
    rnd = random.Random(2238)
    files, apps = [], []
    for k in range(600):
        env = tmp_path / f"{k}.env"
        env.write_text("".join(rnd.choice(_PIECES) for _ in range(rnd.randint(1, 25))), encoding="utf-8", newline="")
        files.append(str(env))
        apps.append((_app_reads(env, "X") or "").rstrip("\n"))
    code = ('SUDO=""\n' + _function(COPIES[copy], "env_value")
            + 'for f in "$@"; do v="$(env_value "$f" X)"; printf "%s\\0" "$v"; done\n')
    done = subprocess.run(["bash", "-c", code, "reader", *files], capture_output=True, timeout=120)
    shell = done.stdout.decode("utf-8").split("\0")[:-1]

    differ = [(Path(f).read_text(encoding="utf-8"), a, s) for f, a, s in zip(files, apps, shell, strict=True) if a != s]
    assert differ == [], differ[:5]


@pytest.mark.parametrize("copy", list(COPIES))
def test_each_copy_reads_a_large_file_in_one_pass(tmp_path: Path, copy: str) -> None:
    """Reading the file as one text must not cost a pass per line: a megabyte took 16 s that way,
    and these 2.6 MB stay inside the reader's 30 s only when it reads them once."""
    env = tmp_path / ".env"
    env.write_text("".join(f"KEY_{i}=value-{i}-{'x' * 30}\n" for i in range(50000)) + "X=found\n", encoding="utf-8")

    assert _copy_reads(COPIES[copy], env) == "found"


# ── What the update does with the bank certificate's old folder ──────────────────────────────


def _cleanup_certs(tmp: Path, env_text: str) -> bool:
    """Runs the update's cleanup over a tree whose key moved into backend/data/certs; True when the
    old backend/certs/ is still there afterwards."""
    tree = _tree(tmp, env_text)
    (tree / "backend" / "data" / "certs").mkdir(parents=True)
    (tree / "backend" / "data" / "certs" / "balance.pem").write_text("key\n", encoding="utf-8")
    (tree / "backend" / "certs").mkdir()
    (tree / "backend" / "certs" / "balance.pem").write_text("key\n", encoding="utf-8")
    _bash("set -Eeuo pipefail\n" + f'REPO_ROOT="{tree}"\n' + _function(APPLY_UPDATE, "env_value")
          + _function(APPLY_UPDATE, "used_file_inodes") + _function(APPLY_UPDATE, "shared_inodes")
          + _function(APPLY_UPDATE, "mounts_below")
          + _function(APPLY_UPDATE, "cleanup_legacy_write_targets") + "cleanup_legacy_write_targets\n", tree)
    return (tree / "backend" / "certs").is_dir()


@pytest.mark.parametrize(
    ("env_text", "kept"),
    [
        ("ENABLE_BANKING_CERT_PATH={root}/backend/data/certs/balance.pem\n", False),
        ("export ENABLE_BANKING_CERT_PATH={root}/backend/data/certs/balance.pem\n", False),
        ('enable_banking_cert_path="{root}/backend/data/certs/balance.pem"\n', False),
        # The app reads the last line: the key it uses is still the old folder's.
        ("ENABLE_BANKING_CERT_PATH={root}/backend/data/certs/balance.pem\n"
         "ENABLE_BANKING_CERT_PATH={root}/backend/certs/balance.pem\n", True),
        ("# ENABLE_BANKING_CERT_PATH={root}/backend/data/certs/balance.pem\n", True),
    ],
    ids=["plain", "export", "lower-case-quoted", "last-line-is-the-old-folder", "commented-out"],
)
def test_the_old_certificate_folder_goes_only_when_the_path_the_app_reads_points_at_the_new_one(
    tmp_path: Path, env_text: str, kept: bool,
) -> None:
    assert _cleanup_certs(tmp_path, env_text.format(root=tmp_path)) is kept


# ── What the installer writes, judged by the same reading ──────────────────────────────────────


def _install_helpers() -> str:
    from tests.test_install_proxy_and_passkeys import _functions

    return _functions(INSTALL_SH.read_text(encoding="utf-8"))


def _step_4_settings_block() -> str:
    """install.sh's step 4 from the line after the `.env` backup to the comment that opens the
    venv's part: the key, the defaults, the bank callback, the API token and the bind address."""
    lines = _lines(INSTALL_SH)
    prune = next(i for i, line in enumerate(lines) if line.startswith('  done < <(find "$BACKEND_DIR/.env-backups"'))
    start = lines.index("fi", prune) + 1
    end = next(i for i in range(start, len(lines)) if lines[i].startswith("# ROOT RUNS NO PYTHON OF THE SERVICE USER'S"))
    return "\n".join(lines[start:end]) + "\n"


def test_a_re_run_keeps_the_settings_an_operator_wrote_with_export_or_in_lower_case(tmp_path: Path) -> None:
    """A key it took for missing got a new one written after it, which the app then reads: every
    secret encrypted under the old key no longer opens, and the dashboard was bound to the LAN."""
    kept = {
        "SECRET_KEY": "k2221-the-operators-key-0123456789abcdef",
        "API_TOKEN": "t2221-the-operators-token",
        "EXPOSE_HOST": "127.0.0.1",
        "CORS_ORIGINS": '["https://home.example"]',
        "ENABLE_BANKING_REDIRECT_URL": "https://home.example/api/v1/sync/callback",
    }
    env_text = (
        f"export SECRET_KEY={kept['SECRET_KEY']}\n"
        f"api_token={kept['API_TOKEN']}\n"
        f"export EXPOSE_HOST={kept['EXPOSE_HOST']}\n"
        f"export CORS_ORIGINS='{kept['CORS_ORIGINS']}'\n"
        f"enable_banking_redirect_url = {kept['ENABLE_BANKING_REDIRECT_URL']}\n"
        "ENVIRONMENT=production\nLOG_FORMAT=json\n"
    )
    tree = _tree(tmp_path, env_text)
    _bash(f'set -euo pipefail\nSUDO=""\nBACKEND_DIR="{tree}/backend"\nenv_was_fresh=false\n'
          'FRONTEND_HOST=192.0.2.35\nFRONTEND_PORT=3000\n' + _install_helpers() + _step_4_settings_block(), tree)

    env = tree / "backend" / ".env"
    assert {name: _app_reads(env, name) for name in kept} == kept, env.read_text(encoding="utf-8")


HIDDEN = {
    "a later bare name": "{N}={V}\n{N}\n",
    "inside an unclosed quote": 'NOTE="half\n{N}={V}\nOTHER="x"\n',
}


@pytest.mark.parametrize("shape", list(HIDDEN))
@pytest.mark.parametrize("name", ["SECRET_KEY", "API_TOKEN", "ENABLE_BANKING_REDIRECT_URL"])
def test_a_re_run_stops_on_a_setting_the_app_cannot_read_and_keeps_its_line(tmp_path: Path, name: str, shape: str) -> None:
    """The app reads no value here, but a line still holds one by the writer's line rule. Taking
    that for missing had the writer overwrite the line with a new key: the key the data is encrypted
    under was gone, and the app still read none. The installer stops and names the line instead."""
    value = "k2238-the-key-the-data-is-encrypted-under"
    others = {"SECRET_KEY": "k-other", "API_TOKEN": "t-other",
              "ENABLE_BANKING_REDIRECT_URL": "https://home.example/api/v1/sync/callback"}
    env_text = "".join(f"{k}={v}\n" for k, v in others.items() if k != name)
    env_text += "ENVIRONMENT=production\nLOG_FORMAT=json\nCORS_ORIGINS='[\"https://home.example\"]'\nEXPOSE_HOST=0.0.0.0\n"
    env_text += HIDDEN[shape].format(N=name, V=value)
    tree = _tree(tmp_path, env_text)
    env = tree / "backend" / ".env"
    assert _app_reads(env, name) is None, "the app reads no value for the name in this shape"
    script = (f'set -euo pipefail\nSUDO=""\nBACKEND_DIR="{tree}/backend"\nenv_was_fresh=false\n'
              'FRONTEND_HOST=192.0.2.35\nFRONTEND_PORT=3000\n' + _install_helpers() + _step_4_settings_block())
    done = subprocess.run(["bash", "-c", script], cwd=tree, capture_output=True, text=True, timeout=60)

    assert env.read_text(encoding="utf-8") == env_text, "the line that holds the value is kept"
    assert done.returncode != 0
    line = env_text.splitlines().index(f"{name}={value}") + 1
    assert f"line {line}" in done.stderr and name in done.stderr, done.stderr
    assert value not in done.stderr + done.stdout


@pytest.mark.parametrize("env_text", ["SECRET_KEY=\nAPI_TOKEN=''\n", "OTHER=x\n", 'SECRET_KEY=""\n', "SECRET_KEY\nAPI_TOKEN\n"])
def test_a_key_that_is_empty_or_absent_is_still_made(tmp_path: Path, env_text: str) -> None:
    tree = _tree(tmp_path, env_text)
    env = tree / "backend" / ".env"
    _bash(f'set -euo pipefail\nSUDO=""\nBACKEND_DIR="{tree}/backend"\nenv_was_fresh=false\n'
          'FRONTEND_HOST=192.0.2.35\nFRONTEND_PORT=3000\n' + _install_helpers() + _step_4_settings_block(), tree)

    assert len(_app_reads(env, "SECRET_KEY") or "") == 64, env.read_text(encoding="utf-8")
    assert len(_app_reads(env, "API_TOKEN") or "") == 64
    assert _app_reads(env, "ENABLE_BANKING_REDIRECT_URL") == "http://192.0.2.35:3000/api/v1/sync/callback"


@pytest.mark.parametrize(
    ("line", "mode", "read"),
    [
        ("export TLS_CERT_FILE=/etc/ssl/own.crt", "if-missing", "/etc/ssl/own.crt"),
        ("tls_cert_file='/etc/ssl/own.crt'", "if-missing", "/etc/ssl/own.crt"),
        ("export TLS_CERT_FILE=", "if-missing", "/etc/balance/tls/server.crt"),
        ("export TLS_CERT_FILE=/etc/ssl/own.crt", "if-absent", "/etc/ssl/own.crt"),
        ("export TLS_CERT_FILE=/etc/ssl/own.crt", "set", "/etc/balance/tls/server.crt"),
        ("# TLS_CERT_FILE=/etc/ssl/own.crt", "if-absent", "/etc/balance/tls/server.crt"),
    ],
)
def test_the_installers_writer_finds_a_setting_as_the_app_reads_it(tmp_path: Path, line: str, mode: str, read: str) -> None:
    tree = _tree(tmp_path, f"SECRET_KEY=x\n{line}\nOTHER=y\n")
    env = tree / "backend" / ".env"
    _bash('set -euo pipefail\nSUDO=""\n' + _install_helpers()
          + f'env_write {mode} "{env}" TLS_CERT_FILE /etc/balance/tls/server.crt\n', tree)

    assert _app_reads(env, "TLS_CERT_FILE") == read, env.read_text(encoding="utf-8")
    assert _app_reads(env, "OTHER") == "y"


# ── The installer's passkey count, which decides whether the passkey name may be emptied ──────


def test_the_passkey_count_reads_the_database_an_export_line_names(tmp_path: Path) -> None:
    from tests.test_install_proxy_and_passkeys import _count, _database

    _database(tmp_path / "elsewhere" / "ledger.db", 2)
    _database(tmp_path / "backend" / "data" / "balance.db", 5)
    code, out, _ = _count(tmp_path, f"export database_url=sqlite+aiosqlite:///{tmp_path / 'elsewhere' / 'ledger.db'}\n")

    assert (code, out) == (0, "2"), "the app's database, not the default one"


def test_a_database_password_never_reaches_the_passkey_counts_command_line(tmp_path: Path) -> None:
    from tests.test_install_proxy_and_passkeys import _count

    code, out, calls = _count(tmp_path, "export DATABASE_URL=postgresql+asyncpg://balance:pw2221@db/balance\n")

    assert code != 0 and out == ""
    assert "pw2221" not in calls, calls
