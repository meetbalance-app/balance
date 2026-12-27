from __future__ import annotations

"""scripts/rotate_secret.py — rotate SECRET_KEY, re-encrypting at-rest secrets.

Replaces the SECRET_KEY in ``backend/.env`` with a fresh random key and re-encrypts every
SECRET_KEY-derived at-rest value (TOTP secrets, notification-channel targets) so 2FA and
notifications keep working with no re-enrolment. Runs the ``--auto`` heal that turns a
placeholder-install into a real key without bricking the boot.

Usage (run from backend/, e.g. ``cd /opt/balance/backend``):
    uv run python -m scripts.rotate_secret --auto     # heal only if the key is a placeholder/weak
    uv run python -m scripts.rotate_secret            # deliberately rotate a real key (prompts)
    uv run python -m scripts.rotate_secret --yes      # ... without the prompt

Crash-safe ordering (the new key can never be lost; no durable half-state corrupts):
    1. back up .env + STASH the new key (both 0600) + snapshot the DB
    2. re-encrypt the two columns and COMMIT; the copies in backups/ follow (#2081)
    3. only then write the new key to .env atomically; delete the stash on success

Recovery (also in docs/self-hosting/backup-and-recovery.md):
    * abort BEFORE the commit  -> .env and DB unchanged; just re-run
    * abort AFTER the commit    -> DB already on the new key; put the STASHED key into .env
      (never restore the DB, never re-run rotation)
    * fail AT the commit        -> not known whether it landed; the stash is kept: re-run, and if
      it refuses the old key, put the STASHED key into .env (#2708)

Must be runnable while the key is still a placeholder, so it parses .env at the file level and
builds its own engine — it never calls get_settings() (which would trip the startup validator).
"""

import argparse
import io
import os
import secrets
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

# Ensure backend/ is importable when run directly.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import dotenv_values  # noqa: E402 — after sys.path is set
from sqlalchemy.engine import make_url  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine  # noqa: E402

from app.core import key_check  # noqa: E402 — after sys.path is set
from app.core.config import BASE_DIR, env_file_path, secret_key_weakness  # noqa: E402
from app.core.env_lines import env_lines, format_env_value  # noqa: E402 — after sys.path is set
from app.core.key_rotation import RotationResult, rotate  # noqa: E402
from app.services import backup_cipher  # noqa: E402 — after sys.path is set
from scripts._env_sidecars import prune_env_sidecars, ring_dir  # noqa: E402

REPO_ROOT = BASE_DIR.parent
ENV_FILE = env_file_path()  # backend/.env, or the file BALANCE_ENV_FILE names — one resolver for every writer
DEFAULT_DATABASE_URL = f"sqlite+aiosqlite:///{BASE_DIR}/data/balance.db"


def _read_env_value(env_path: Path, key: str) -> str | None:
    """Read ``KEY=value`` from a .env file (no Settings construction, so a bad key can't block).

    Through the app's own reader, python-dotenv without expansion: the key's LAST line (#2114), an
    `export ` prefix and the escapes `format_env_value` writes (#2155). A reader of its own skipped
    `export DATABASE_URL=`, and the rotation re-encrypted the default database, not the app's. The
    name in any case, as the app reads it (`case_sensitive=False`, #2170): of dotenv's names, each
    lower-cased in turn, the last that matches wins.
    """
    if not env_path.exists():
        return None
    found = None
    for name, value in dotenv_values(env_path, encoding="utf-8", interpolate=False).items():
        if name.lower() == key.lower():
            found = value
    return found


def _assert_gitignored(path: Path) -> None:
    """Fail closed: refuse to write a plaintext-key sidecar to a path git would track."""
    try:
        result = subprocess.run(  # noqa: S603 — subprocess: list-form, no shell, controlled PATH
            ["git", "check-ignore", "-q", str(path)],  # noqa: S607 — subprocess: list-form, no shell, controlled PATH
            cwd=str(REPO_ROOT),
            capture_output=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise SystemExit(
            f"Refusing to write {path.name}: cannot verify it is gitignored ({exc})."
        ) from exc
    if result.returncode != 0:
        raise SystemExit(
            f"Refusing to write {path.name}: it is NOT gitignored — a plaintext SECRET_KEY must "
            "never land on a tracked path. Fix .gitignore (see the '**/.env.*' rule) and retry."
        )


def _write_0600(path: Path, text: str) -> None:
    """`text` at `path`, 0600 from its first byte and whole or not at all (#2170): written under a
    name of its own beside it (`.env.partial-…`, which no prune family matches), synced, renamed
    over it. A write that fails half-way leaves nothing, where a cut-off copy read as the newest."""
    fd, partial = tempfile.mkstemp(prefix=".env.partial-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(partial, path)
    except BaseException:
        Path(partial).unlink(missing_ok=True)
        raise


def _create_0600(path: Path, text: str) -> None:
    """`text` at `path` as `_write_0600` writes it, but only where no file of that name exists (#2715):
    the whole partial is linked into place, which fails with `FileExistsError` where one does, and is
    never renamed over it. A stash or a copy of `.env` is never replaced by another run's."""
    fd, partial = tempfile.mkstemp(prefix=".env.partial-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.link(partial, path)
    finally:
        Path(partial).unlink(missing_ok=True)


#: How many names one UTC second offers a rotation (`<stamp>`, then `<stamp>.1` …): past them it refuses.
STAMP_TRIES = 10


def _used_index(names: list[str], prefix: str, base: str, suffix: str = "") -> int:
    """The highest `<n>` of a name `<prefix><base>[.<n>]<suffix>` among `names` (0 for `<base>`), -1 for none."""
    used = -1
    for name in names:
        if not (name.startswith(prefix + base) and name.endswith(suffix)):
            continue
        rest = name[len(prefix + base) : len(name) - len(suffix)]
        if rest == "":
            used = max(used, 0)
        elif rest[0] == "." and rest[1:].isdigit():
            # `isdigit` also takes `²` and `٣`: a number in any digits but 0-9 is refused, never
            # parsed (#2719). It sorts past every name a run makes, so the prune would keep it in place
            # of this run's own copy.
            if not (rest[1:].isascii() and rest[1:].isdecimal()):
                raise SystemExit(
                    f"Refusing to rotate: {name!r} ends in a number not written in the digits 0-9. "
                    "Nothing was written; rename or remove that file, then run it again."
                )
            used = max(used, int(rest[1:]))
    return used


def _reserve_stamp(ring: Path, database_url: str, env_text: str | None, new_key: str) -> tuple[str, Path, Path]:
    """A stamp no earlier rotation used, with the new key's stash and the copy of `.env` made under it.

    A rotation run again in the same UTC second, the retry after a failure at the commit, took the
    same name and wrote its stash over the one that held the only copy of a committed key (#2715).
    So each file is created only where none of its name exists, and the stamp is one past the highest
    this second's stashes, copies and snapshots already use (`<stamp>.1` …, sorting after `<stamp>`),
    never a lower name the prune freed: the prune keeps the newest by name, and a run under a lower
    name would have its own copy pruned. Fails closed: nothing is replaced, and past `STAMP_TRIES`
    names it refuses with nothing written. The ring is synced once the files are in it; where that sync
    fails, the run removes them again and refuses, naming any it could not remove (#2719).
    """
    base = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    names = [entry.name for entry in ring.iterdir()]
    first = max(_used_index(names, ".env.bak.", base), _used_index(names, ".env.newkey.", base))
    if (paths := _snapshot_paths(database_url, base)) is not None and paths[1].parent.is_dir():
        snaps = [entry.name for entry in paths[1].parent.iterdir()]
        first = max(first, _used_index(snaps, f"{paths[0].stem}_", base, ".db"))
    for attempt in range(first + 1, STAMP_TRIES):
        stamp = base if attempt == 0 else f"{base}.{attempt}"
        bak_path = ring / f".env.bak.{stamp}"
        stash_path = ring / f".env.newkey.{stamp}"
        # Fail closed if a sidecar isn't gitignored.
        _assert_gitignored(bak_path)
        _assert_gitignored(stash_path)
        paths = _snapshot_paths(database_url, stamp)
        if os.path.lexists(bak_path) or (paths is not None and os.path.lexists(paths[1])):
            continue
        try:
            _create_0600(stash_path, new_key + "\n")
        except FileExistsError:
            continue
        if env_text is not None:
            try:
                _create_0600(bak_path, env_text)
            except FileExistsError:
                stash_path.unlink()  # this run's own, never used
                continue
            except BaseException:
                stash_path.unlink()
                raise
        try:
            folder = os.open(ring, os.O_RDONLY)
            try:
                os.fsync(folder)  # the stash may become the only copy of a committed key
            finally:
                os.close(folder)
        except BaseException as exc:
            # Nothing has used them yet: this run's stash and copy go, and what will not go is named (#2719).
            own_files = (stash_path, bak_path) if env_text is not None else (stash_path,)
            left: list[str] = []
            for own in own_files:
                try:
                    own.unlink(missing_ok=True)
                except OSError:
                    left.append(str(own))
            if not isinstance(exc, OSError):
                if left:
                    print(f"  WARNING: remove by hand: {', '.join(left)}", file=sys.stderr)
                raise
            removed = ", ".join(p.name for p in own_files)
            cleanup = f"Remove by hand: {', '.join(left)}." if left else f"Removed this run's {removed}."
            raise SystemExit(
                f"Refusing to rotate: the folder {ring} could not be synced ({exc.strerror or exc}). "
                f"Nothing was rotated. {cleanup}"
            ) from exc
        return stamp, bak_path, stash_path
    raise SystemExit(
        f"Refusing to rotate: rotations already used this second's last name in {ring} "
        f"(`<stamp>.{STAMP_TRIES - 1}`). Nothing was written; run it again in a moment."
    )


def _write_env_secret_key(env_path: Path, new_key: str) -> None:
    """Atomically replace (or append) the SECRET_KEY line, preserving every other line, split and
    spelled as the settings route does (#1739, #1998: `splitlines()` broke a value on U+2028)."""
    lines = env_lines(env_path.read_text(encoding="utf-8")) if env_path.exists() else []
    out: list[str] = []
    replaced = False
    new_line = f"SECRET_KEY={format_env_value(new_key)}"
    for line in lines:
        # Every line `_read_env_value` may take the key from (#2155, #2170): `export `, spaces around
        # `=`, the name in any case.
        if any(name.lower() == "secret_key" for name in dotenv_values(stream=io.StringIO(line), interpolate=False)):
            out.append(new_line)
            replaced = True
        else:
            out.append(line)
    if not replaced:
        out.append(new_line)
    _write_0600(env_path, "\n".join(out).rstrip("\n") + "\n")


def _snapshot_paths(database_url: str, stamp: str) -> tuple[Path, Path] | None:
    """The SQLite DB and where `_snapshot_db` puts its snapshot under `stamp`; None for no SQLite file."""
    try:
        url = make_url(database_url)
    except Exception:
        return None
    if not url.get_backend_name().startswith("sqlite") or not url.database:
        return None
    db_path = Path(url.database)
    if not db_path.is_absolute():
        db_path = Path.cwd() / db_path
    if not db_path.exists():
        return None
    return db_path, db_path.parent / "backups" / "pre-rotate" / f"{db_path.stem}_{stamp}.db"


def _snapshot_db(database_url: str, stamp: str, old_key: str) -> Path | None:
    """Consistent pre-rotation snapshot of a SQLite DB, encrypted under the old key until the rotation
    wraps it again with the rest (#2081). Returns the path, or None. Never over an earlier run's (#2715)."""
    if (paths := _snapshot_paths(database_url, stamp)) is None:
        return None
    db_path, dest = paths
    dest.parent.mkdir(parents=True, exist_ok=True)
    if os.path.lexists(dest):
        raise FileExistsError(f"Refusing to replace the snapshot {dest}")
    backup_cipher.snapshot(db_path, dest, secret_key=old_key)
    return dest


def _rewrap_copies(database_dir: Path, old_key: str, new_key: str) -> None:
    """Every copy on this server opens under the new key: its server slot wrapped again (#2081)."""
    moved = 0
    copies = [c for folder in backup_cipher.backup_folders(database_dir) for c in backup_cipher.encrypted_copies(folder)]
    for copy in copies:
        try:
            moved += backup_cipher.rewrap_server_slot(copy, old_key, new_key)
        except (backup_cipher.CopyRefused, OSError) as exc:
            print(f"  WARNING: {copy.name} stays under the old key, which the .env copy keeps: {exc}", file=sys.stderr)
    print(f"  {moved} database copies on this server now open under the new key.")


def _rewrite_key_check(database_url: str, new_key: str) -> None:
    """The key-check file beside the database proves the new key once the columns are committed (MA-015).

    After the commit, never before: the file says which key opens the data, and until the commit
    that is the old one, whose file `_drop_key_check` removed just before the commit. A failure here
    leaves the rotation done and no file; the next start writes it under the key it runs under only
    once that key opens the database's values (#2708), so a `.env` write that fails after this one
    leaves no file at all rather than one that proves the old key.
    """
    path = key_check.path_for(database_url)
    if path is None or not path.parent.is_dir():
        return
    try:
        key_check.write(path, new_key)
    except OSError as exc:
        print(f"  WARNING: the key-check file {path.name} could not be written under the new key ({exc.strerror}); the next start writes it once its key opens the data.", file=sys.stderr)
        try:
            path.unlink(missing_ok=True)
        except OSError:
            print(f"  WARNING: remove {path.name} beside the database by hand: it may hold a half-written check.", file=sys.stderr)


def _drop_key_check(database_url: str) -> None:
    """Remove the old key's key-check file just before the commit (#2708).

    From the commit on the data opens under the new key only, and the old key's file would still
    say `ok` to the old key in `.env` if the rotation were killed before `_rewrite_key_check`. With
    the file gone a start proves its key against the data before it writes one. A file that cannot
    be removed raises, and the rotation stops before its commit. The folder is synced after the
    removal, so a power loss cannot keep the file while the commit survives.
    """
    path = key_check.path_for(database_url)
    if path is None or not path.parent.is_dir():
        return
    path.unlink(missing_ok=True)
    folder = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(folder)
    finally:
        os.close(folder)


async def _run_rotation(
    database_url: str, old_key: str, new_key: str, commit_started: list[bool] | None = None
) -> RotationResult:
    """Re-encrypt the two columns and COMMIT (the caller writes .env only after this returns).

    `commit_started` gets an entry just before the commit: from there on a failure may come after a
    commit that landed (#2708), and the caller keeps the new key's stash.
    """
    engine = create_async_engine(database_url)
    try:
        async with AsyncSession(engine) as db:
            result = await rotate(db, old_key, new_key)
            _drop_key_check(database_url)
            if commit_started is not None:
                commit_started.append(True)
            await db.commit()
            return result
    finally:
        await engine.dispose()


def _print_backup_warning() -> None:
    print(
        "  NOTE: existing encrypted backups (.bkp) were encrypted with the OLD key and can no\n"
        "  longer be restored under the new one. Take a FRESH backup now (Settings -> System)."
    )


def main(argv: list[str] | None = None) -> int:
    import asyncio

    parser = argparse.ArgumentParser(description="Rotate SECRET_KEY, re-encrypting at-rest secrets.")
    parser.add_argument(
        "--auto",
        action="store_true",
        help="Heal only if the current SECRET_KEY is a placeholder/weak; otherwise no-op. "
        "Safe to run on every deploy.",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Skip the confirmation prompt when deliberately rotating a real key.",
    )
    args = parser.parse_args(argv)

    old_key = _read_env_value(ENV_FILE, "SECRET_KEY") or ""
    database_url = _read_env_value(ENV_FILE, "DATABASE_URL") or DEFAULT_DATABASE_URL
    weakness = secret_key_weakness(old_key)

    if args.auto and weakness is None:
        print("SECRET_KEY is already a real key — nothing to rotate.")
        return 0

    if weakness is not None:
        print(f"Current SECRET_KEY is unusable: {weakness}")
        print("Rotating to a fresh random key and re-encrypting 2FA + notification secrets…")
    else:
        print("Deliberately rotating a real SECRET_KEY to a fresh random key.")
        if not args.auto and not args.yes:
            _print_backup_warning()
            reply = input("Proceed with rotation? [y/N] ").strip().lower()
            if reply not in {"y", "yes"}:
                print("Aborted; nothing changed.")
                return 0

    new_key = secrets.token_hex(32)
    # Step 1 — durable safety nets BEFORE any DB change, each under a name no earlier run used (#2715).
    # Into the ring beside `.env` (#1115): outside `data/`, one place for every copy of the keys.
    env_text = ENV_FILE.read_text(encoding="utf-8") if ENV_FILE.exists() else None
    stamp, bak_path, stash_path = _reserve_stamp(ring_dir(ENV_FILE), database_url, env_text, new_key)
    snapshot = _snapshot_db(database_url, stamp, old_key)

    committed = False
    commit_started: list[bool] = []
    try:
        result = asyncio.run(_run_rotation(database_url, old_key, new_key, commit_started))  # Step 2: re-encrypt + COMMIT
        committed = True
        if snapshot is not None:  # the copies follow the database onto the new key
            _rewrap_copies(snapshot.parents[2], old_key, new_key)
        _rewrite_key_check(database_url, new_key)  # the key-check file follows the database too
        _write_env_secret_key(ENV_FILE, new_key)  # Step 3: only now touch .env
    except BaseException as exc:  # noqa: BLE001 — must report either recovery path, then re-raise intent
        if committed:
            print(
                f"\nERROR after commit: the DB is rotated but writing .env failed ({exc}).\n"
                f"  RECOVER: put the new key into {ENV_FILE} as `SECRET_KEY=<value>`. The value is\n"
                f"  stashed (0600) at: {stash_path}\n"
                "  Do NOT restore the database and do NOT re-run rotation — the DB is already correct.",
                file=sys.stderr,
            )
            return 2
        if commit_started:  # the commit may have landed: never drop the only copy of its key
            print(
                f"\nERROR at the commit: it is not known whether the database is rotated ({exc}).\n"
                f"  The new key stays stashed (0600) at: {stash_path}\n"
                "  Run the rotation again: if it refuses the old key, the database is already rotated;\n"
                f"  then put the stashed key into {ENV_FILE} as `SECRET_KEY=<value>`. Do NOT restore the database.\n"
                f"  The copies in backups/ were not moved to the new key: they still open under the old one,\n"
                f"  kept in {bak_path}.",
                file=sys.stderr,
            )
            return 2
        # Pre-commit failure: .env untouched, DB rolled back. The stashed new key was never used.
        stash_path.unlink(missing_ok=True)
        print(
            f"\nRotation aborted before commit — .env and the database are unchanged; safe to "
            f"re-run.\n  ({exc})",
            file=sys.stderr,
        )
        return 1

    stash_path.unlink(missing_ok=True)  # success: the key now lives in .env
    print(
        f"✓ SECRET_KEY rotated. Re-encrypted {result.totp_rows} TOTP secret(s), "
        f"{result.channel_rows} notification channel(s), {result.simplefin_rows} SimpleFIN "
        f"access(es) and {result.waitlist_rows} waitlist key(s)."
    )
    print(f"  Previous .env backed up (0600) at {bak_path}")
    # ONLY AFTER SUCCESS (#1115): the copy just made is the newest of its ring of two; a failed
    # rotation returns above this line and prunes nothing, because its copy and stash are exactly
    # what recovery reads.
    for gone in prune_env_sidecars(ENV_FILE):
        print(f"  Pruned an older sidecar: {gone.name}")
    if snapshot is not None:
        print(f"  Pre-rotation DB snapshot at {snapshot}")
    _print_backup_warning()
    print("  Restart the backend so it picks up the new key.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
