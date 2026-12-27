#!/usr/bin/env python3
"""Delete `.env` lines that hold this file's own source text instead of a value.

WHAT THIS REPAIRS, and it is visible on every boot until it is. `backend/.env` is written once, on
install day, from `.env.example`. The generator that wrote that example could not evaluate a default
like ``BASE_DIR / "data" / "report_archives"``, so it emitted the EXPRESSION, and the install copied
it into `.env` as a literal string:

    REPORT_ARCHIVE_DIR=BASE_DIR / "data" / "report_archives"

`config.py` refuses that shape and says so — "an unevaluated default …, not a path — using … instead.
The line can be deleted; nothing reads it." — twice per process start, so an update prints it four
or six times. The generator has since been fixed to raise rather than emit an unrenderable default,
so no NEW install carries these lines. Every existing one still does, and nothing rewrites `.env`.

WHY A SEPARATE TOOL RATHER THAN A BOOT-TIME HEAL. The service must not rewrite its own
configuration file while running: a config repair belongs to the operator's update, the same place
`rotate_secret --auto` sits, and for the same reason. Both are invoked by `install.sh` and
`scripts/apply_update.sh`.

WHAT IT WILL NOT TOUCH, which is the whole safety of it: a line is removed ONLY when its key is one
config.py watches AND its value contains one of the path constants that can only come from
unevaluated source text. A path an operator genuinely set is left exactly as it is — there is a test
for that beside the one for this.

    Dry run (default), prints what it would remove:
        cd backend && uv run python -m scripts.heal_env_defaults

    Repair, backing the file up first:
        cd backend && uv run python -m scripts.heal_env_defaults --auto

IT ALSO MOVES THE APP'S OLD `.env` COPIES (#2046), first and whether or not `.env` needs a repair:
the copies kept in `data/env-backups/` before #1115 go into `backend/.env-backups/` when that ring
exists, so a copy of the data is not a copy of the keys (`_env_sidecars.move_legacy_ring`). It
prints their names, never their content; the dry run says what `--auto` would move.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

from app.core.env_lines import env_lines
from scripts._env_sidecars import move_legacy_ring, prune_env_sidecars, ring_dir

BACKEND_DIR = Path(__file__).resolve().parents[1]
# Stdlib-only on purpose (this runs from install.sh before the app can import), so the resolver in
# `app/core/config.py::env_file_path` is mirrored here rather than imported: backend/.env, or the file
# BALANCE_ENV_FILE names — the same answer every other reader and writer of .env gives.
ENV_FILE = Path(os.environ.get("BALANCE_ENV_FILE") or BACKEND_DIR / ".env")

#: The keys `config.py` validates with `_an_unevaluated_default_is_not_a_path`, and the constant
#: names whose presence proves a value is source text rather than a path. Both mirror
#: `app/core/config.py`; `test_heal_env_defaults.py` holds them against it so they cannot drift.
WATCHED_KEYS = (
    "REPORT_ARCHIVE_DIR",
    "REPORT_SHARE_MOCK_DIR",
    "ENABLE_BANKING_CERT_PATH",
    "ENABLE_BANKING_SESSION_FILE",
)
PATH_CONSTANT_NAMES = ("BASE_DIR", "CERTS_DIR", "ATTACHMENTS_DIR")
#: Keys whose default is `None`. `.env.example` wrote `KEY=None` for these between #1154 and #1171
#: (14–15 September 2026), and pydantic reads that as the string "None": a fresh install from that
#: window failed at its first `get_settings()`. The line means "unset" and is dead; it goes.
#: `test_heal_env_defaults.py` holds this against config.py's `… | None = None` fields, so a later
#: one (BALANCE_VOLUME_QUOTA_BYTES, #2330) is listed too: its "None" would refuse the start as well.
NONE_DEFAULT_KEYS = ("SCHEDULE_OFFSET_MINUTES", "BALANCE_VOLUME_QUOTA_BYTES")


def _setting(line: str) -> tuple[str, str]:
    """A line's key and value as the app reads them (#2170): an `export` before the name is no part
    of it, and the name is read in any case (`case_sensitive=False`), here in capitals."""
    key, _, value = re.sub(r"^export[ \t]+", "", line.strip()).partition("=")
    return key.strip().upper(), value


def dead_lines(text: str) -> list[tuple[int, str]]:
    """The 1-indexed lines that carry an unevaluated default. Pure, so the test can call it."""
    out: list[tuple[int, str]] = []
    for number, line in enumerate(env_lines(text), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = _setting(stripped)
        if key in NONE_DEFAULT_KEYS and value.strip() == "None":
            out.append((number, line))
            continue
        if key not in WATCHED_KEYS:
            continue
        if any(name in value for name in PATH_CONSTANT_NAMES):
            out.append((number, line))
    return out


def main() -> int:
    apply = "--auto" in sys.argv
    # First, and whatever `.env` needs (#2046): this is the step every install and update runs.
    legacy = move_legacy_ring(ENV_FILE, apply=apply)
    for name in legacy.moved:
        print(f"[heal-env] {'moved' if apply else 'would move'} {name} from data/env-backups/ into .env-backups/.")
    for name in legacy.kept:
        print(f"[heal-env] left {name} in data/env-backups/: .env-backups/ already holds a copy of that name.")
    for name in legacy.pruned:
        print(f"[heal-env] pruned an older copy: {name}")
    for line in legacy.failed:
        print(f"[heal-env] {line}.")
    if legacy.removed_dir:
        print("[heal-env] removed the emptied data/env-backups/.")
    if legacy.left_in_place:
        count = len(legacy.left_in_place)
        print(f"[heal-env] {count} .env {'copy' if count == 1 else 'copies'} left in place in data/env-backups/: "
              ".env-backups/ does not exist yet; re-run install.sh as root, which makes it with the unit "
              "that may write it.")
    if not ENV_FILE.exists():
        print(f"[heal-env] no {ENV_FILE.name} — nothing to do.")
        return 0

    text = ENV_FILE.read_text(encoding="utf-8")
    dead = dead_lines(text)
    if not dead:
        print("[heal-env] OK — no unevaluated defaults in .env.")
        return 0

    for number, line in dead:
        key, value = _setting(line)
        what = "says `None`, which means unset" if value.strip() == "None" else "holds source text, not a path"
        print(f"[heal-env] line {number}: {key} {what} — "
              f"{'removing' if apply else 'would remove'} it (nothing reads it).")
    if not apply:
        print("[heal-env] dry run. Pass --auto to remove them (the file is backed up first).")
        return 0

    doomed = {number for number, _ in dead}
    # Split where the reader splits (#1998): `splitlines()` also broke on U+2028 and seven more, and
    # the join below made each a line break, the text after it a setting of its own.
    kept = [line for number, line in enumerate(env_lines(text), start=1) if number not in doomed]
    # NOT `with_suffix`: on a file called `.env` the whole name reads as the suffix, so it
    # produced `.env.env.bak-…`. Built from the parent instead.
    # Into the ring beside `.env` (#1115) rather than a sidecar in `backend/`: one place for every
    # copy of the secrets, outside `data/`, so a copy of the data is not a copy of the keys.
    backup = ring_dir(ENV_FILE) / f".env.bak-{datetime.now().strftime('%Y%m%d%H%M%S')}"
    shutil.copy2(ENV_FILE, backup)
    ENV_FILE.write_text("\n".join(kept) + "\n", encoding="utf-8")
    print(f"[heal-env] removed {len(dead)} line(s). Backup: {backup.name}")
    # The ring, not the heap (#1115): the copy just made is the newest, the older ones beyond the
    # ring carried the same secrets for nothing.
    for gone in prune_env_sidecars(ENV_FILE):
        print(f"[heal-env] pruned an older backup: {gone.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
