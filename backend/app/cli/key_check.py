"""Does this SECRET_KEY open the data beside a key-check file? `python -m app.cli.key_check verify <file>`

For a restore drill (MA-015): it reads the file and the key, never the database, and opens no
network. The key is read as the app reads it (`Settings`: the environment, then `.env`); there is
no SECRET_KEY_FILE, and a call that sets one is never checked against another key than the
caller meant (#2708): exit 3, or 2 when there is no file to check. One line on stdout, and the exit code says the same;
`-h` prints its help on stderr and exits 3, never the 0 of a pass:

    0  key-check: ok                    the key is the one the file was written under
    1  key-check: wrong key             it is not, or the app would refuse this SECRET_KEY outright
    2  key-check: unproven (no file)    there is no file, so nothing is proven (never a pass)
    3  key-check: unreadable            the file cannot be read or is not a v1 file, the
                                        settings around the key do not load, or the call is wrong
"""

from __future__ import annotations

import argparse
import contextlib
import os
import sys
from pathlib import Path

from pydantic import ValidationError

from app.core import key_check
from app.core.config import Settings

OK, WRONG_KEY, UNPROVEN, UNREADABLE = 0, 1, 2, 3
_LINES = {
    OK: "key-check: ok",
    WRONG_KEY: "key-check: wrong key",
    UNPROVEN: "key-check: unproven (no file)",
    UNREADABLE: "key-check: unreadable",
}
_BY_STATE = {
    key_check.KeyCheck.OK: OK,
    key_check.KeyCheck.WRONG_KEY: WRONG_KEY,
    key_check.KeyCheck.MISSING: UNPROVEN,
    key_check.KeyCheck.UNREADABLE: UNREADABLE,
    key_check.KeyCheck.MALFORMED: UNREADABLE,
}


def _secret_key() -> str | int:
    """The SECRET_KEY as the app reads it, or the exit code when it cannot be had."""
    # The app reads no SECRET_KEY_FILE: the key it names is not the one that would be checked.
    if "SECRET_KEY_FILE" in os.environ:
        return UNREADABLE
    try:
        return Settings().SECRET_KEY
    except ValidationError as exc:
        refused = any(error["loc"] and error["loc"][0] == "SECRET_KEY" for error in exc.errors())
        return WRONG_KEY if refused else UNREADABLE
    except Exception:  # noqa: BLE001 — settings that cannot load leave the key unknown: exit 3, never a traceback that could carry it
        return UNREADABLE


def run(path: Path) -> int:
    # The file before the key: a missing or unreadable file says so whatever the key is.
    fault = key_check.file_fault(path)
    if fault is not None:
        return _BY_STATE[fault]
    secret_key = _secret_key()
    if isinstance(secret_key, int):
        return secret_key
    return _BY_STATE[key_check.verify(path, secret_key)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.cli.key_check", description=__doc__.splitlines()[0]
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("verify", help="Check the SECRET_KEY against a key-check file.").add_argument(
        "path", type=Path
    )
    try:
        with contextlib.redirect_stdout(sys.stderr):  # help on stderr: stdout holds the one line
            args = parser.parse_args(argv)
    except SystemExit:
        code = UNREADABLE  # a usage error or a help request is no verdict: never 0, 1 or 2
    else:
        try:
            code = run(args.path)
        except Exception:  # never a traceback in place of the line
            code = UNREADABLE
    print(_LINES[code])
    return code


if __name__ == "__main__":
    sys.exit(main())
