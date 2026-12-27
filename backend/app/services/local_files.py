"""Bring the files the service writes inside the only directory it is allowed to write.

WHY THIS EXISTS. Measured in the running service's own mount namespace: under `/opt/balance` there
are exactly two writable paths, `backend/.env` and `backend/data`. Everything else is read-only
under `ProtectSystem=strict`. Two directories the app wrote to sat outside that — `backend/certs/`
and `backend/storage/attachments/` — so uploading a certificate or a receipt failed with
`[Errno 30] Read-only file system`, every time, on every hardened install.

WHY IT IS A STARTUP TASK AND NOT A MIGRATION. The file has to be in its new place before the row
that names it is rewritten, and no migration in this repository touches the filesystem — all 96 are
pure SQL. Splitting the two halves across a migration and something else would leave a window where
a row points at bytes that are not there yet. So both halves live here, per row, in that order, and
`main.py` runs it once a couple of minutes after boot exactly as it runs the derived-memory prune.

WHY IT COPIES AND DOES NOT MOVE. The service may write inside `data/` and may not delete outside
it. The original therefore stays where it is; `apply_update.sh` removes the legacy tree on a later
update, once no row still points into it. Calling this a move would describe something the sandbox
does not permit.

NO MARKER, BECAUSE THE PRECONDITION IS ITS OWN LEDGER. After one pass every row that could move has
moved, so a later boot finds nothing to do — the same property that lets
`prune_derived_memory` run unguarded on every start.

Nothing here raises. A boot must not fail because a receipt could not be copied.
"""

from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints.system import _upsert_env
from app.core.config import (
    ATTACHMENTS_DIR,
    BASE_DIR,
    CERTS_DIR,
    LEGACY_ATTACHMENTS_DIR,
    REJECTED_PATH_VALUES,
    get_settings,
)
from app.models.report_template import ReportArchive
from app.models.transaction_attachment import TransactionAttachment

logger = logging.getLogger(__name__)


def _is_within(path: Path, root: Path) -> bool:
    """Strict containment, resolved — the same test the download routes make."""
    try:
        return root.resolve() in path.resolve().parents
    except OSError:  # pragma: no cover — a path that cannot be resolved is not inside anything
        return False


def _write_private_copy(source: Path, target: Path) -> None:
    """Copy `source` to `target`, private from the moment the file exists.

    `os.open` with the mode in the call, never a `chmod` afterwards: a key file that is briefly
    world-readable is a key file that leaked, and the window is not something a later `chmod` can
    close. `shutil.copyfile` writes into the descriptor this opened, so the mode is the one this
    chose rather than the one the umask would have given.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.close(fd)
    shutil.copyfile(source, target)


def relocate_certificate(pinned: Path) -> bool:
    """Copy the Enable Banking key under `data/` and repoint `.env` at the copy. True if it moved.

    THE ORDER IS THE SAFETY. The bytes are copied and compared first; only then is
    `ENABLE_BANKING_CERT_PATH` rewritten. A half-written key that already owned the pin would stop
    every bank sync, and the operator's only clue would be a JWT that no longer signs.

    Returns False — without complaint — when there is nothing to do: no certificate (most installs
    have no bank link), or one already under the new root.
    """
    target = CERTS_DIR / "balance.pem"
    try:
        if _is_within(pinned, CERTS_DIR) or not pinned.is_file():
            return False
        source_bytes = pinned.read_bytes()
        _write_private_copy(pinned, target)
        if target.read_bytes() != source_bytes:
            logger.warning(
                "The certificate copy under data/ does not match its source; leaving the "
                "configured path untouched."
            )
            return False
    except OSError:
        logger.warning(
            "Could not copy the Enable Banking certificate into data/ (non-fatal). The bank link "
            "keeps using the file it already points at.",
            exc_info=True,
        )
        return False

    _upsert_env({"ENABLE_BANKING_CERT_PATH": str(target)})
    logger.info(
        "The Enable Banking certificate now lives beside the database, so a backup of "
        "backend/data/ and backend/.env is complete on its own."
    )
    return True


async def relocate_attachments(session: AsyncSession) -> int:
    """Copy every receipt still under the legacy root into `data/`. Returns rows rewritten.

    A row whose file is missing is left exactly as it is. It was already broken before this ran,
    and rewriting it would move the breakage somewhere a reader is less likely to look.
    """
    # EVERY ROW, FILTERED BY THE SAME PREDICATE THE DOWNLOAD ROUTE USES. A `LIKE
    # 'storage/attachments/%'` would have read the stored string instead of the path it resolves
    # to, and missed a row that names the legacy tree by an absolute path — a shape
    # `_absolute_storage_path` accepts and this would then never move. One pass, once per install.
    # `points_into` is also what the update asks before it deletes the legacy tree (#2260).
    from scripts.legacy_attachment_rows import points_into

    rows = (await session.execute(select(TransactionAttachment))).scalars().all()

    try:
        attachments_root = ATTACHMENTS_DIR.resolve()
    except (OSError, RuntimeError):  # a link loop on the way to the data folder: nothing can move
        return 0

    moved = 0
    for attachment in rows:
        source = BASE_DIR / attachment.storage_path
        try:
            inside = points_into(attachment.storage_path, BASE_DIR, LEGACY_ATTACHMENTS_DIR)
        except (OSError, RuntimeError, ValueError):  # unresolvable (a NUL byte, a link loop): not inside
            continue
        try:  # a legacy link the sandbox may not follow (`ProtectHome=`) raises on 3.12: skip the row
            if not inside or not source.is_file():
                continue
        except OSError:
            continue
        try:  # a link loop below the data folder leaves this row as it is, never the whole pass
            source_real = source.resolve()
        except (OSError, RuntimeError):
            continue
        # A legacy tree linked into or above the data folder: the file already lies inside it, so
        # it is not copied (a copy would nest one level deeper on every start), but the row is still
        # told where the file lies, or it keeps naming the legacy tree and the update never removes
        # it.
        if source_real.is_relative_to(attachments_root):
            target = source_real
        else:
            try:
                tail = source_real.relative_to(LEGACY_ATTACHMENTS_DIR.resolve())
            except ValueError:  # spelled through the legacy tree but lands outside it: keep the spelling
                try:
                    tail = Path(os.path.abspath(source)).relative_to(os.path.abspath(LEGACY_ATTACHMENTS_DIR))
                except ValueError:  # the tree moved between the two readings: this row waits for the next start
                    continue
            target = ATTACHMENTS_DIR / tail
            try:
                if not target.is_file() or target.stat().st_size != source.stat().st_size:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(source, target)
                if target.stat().st_size != source.stat().st_size:
                    raise OSError("the copy is a different size than its source")
            except OSError:
                logger.warning(
                    "Could not copy a receipt into data/ (non-fatal); its row still points at the "
                    "file that exists.",
                    exc_info=True,
                )
                continue
        # Relative to backend/ when the copy is under it, else absolute: a data folder elsewhere
        # (`BALANCE_DATA_DIR`) is stored the way the upload route stores it (#1736).
        try:
            resolved_target = target.resolve()
        except (OSError, RuntimeError):
            continue
        try:
            stored = resolved_target.relative_to(BASE_DIR.resolve()).as_posix()
        except ValueError:
            stored = resolved_target.as_posix()
        if stored != attachment.storage_path:
            attachment.storage_path = stored
            moved += 1

    if moved:
        await session.flush()
        logger.info(
            "Moved %d receipt(s) into backend/data/, where the service is allowed to write. "
            "The originals stay until an update removes them.",
            moved,
        )
    return moved


async def relocate_report_archives(session: AsyncSession) -> int:
    """Copy archived reports out of the directory a rejected `.env` value named. Rows rewritten.

    THE THIRD DIRECTORY OUTSIDE THE SANDBOX, and the only one nobody wrote on purpose. A `.env`
    carrying `REPORT_ARCHIVE_DIR=BASE_DIR / "data" / "report_archives"` — the generator's source
    text, copied into every install made from that `.env.example` — made the app create a directory
    literally named `BASE_DIR `, trailing space included. It sits outside `ReadWritePaths`, so
    archiving a report there fails on a hardened install; and it is UNTRACKED inside the repository
    tree, so a `git clean` would take the reports with it.

    Nothing runs here on an install that never had such a value: `REJECTED_PATH_VALUES` is empty
    unless the validator in `config.py` refused something this boot.

    Copies, does not move, for the same reason as the receipts above: the service may not delete
    outside `data/`. A row whose file is missing is left alone.
    """
    legacy = REJECTED_PATH_VALUES.get("REPORT_ARCHIVE_DIR")
    if legacy is None:
        return 0

    target_root = get_settings().REPORT_ARCHIVE_DIR
    rows = (await session.execute(select(ReportArchive))).scalars().all()

    moved = 0
    for archive in rows:
        source = Path(archive.storage_path)
        if not source.is_absolute():
            source = legacy / source
        if not _is_within(source, legacy) or not source.is_file():
            continue
        tail = source.resolve().relative_to(legacy.resolve())
        target = target_root / tail
        try:
            if not target.is_file() or target.stat().st_size != source.stat().st_size:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
            if target.stat().st_size != source.stat().st_size:
                raise OSError("the copy is a different size than its source")
        except OSError:
            logger.warning(
                "Could not copy an archived report into data/ (non-fatal); its row still points "
                "at the file that exists.",
                exc_info=True,
            )
            continue
        # Absolute, because that is the shape `archive_report_pdf` writes and the download route
        # resolves. The bytes are in place before the row is told about them.
        archive.storage_path = str(target.resolve())
        moved += 1

    if moved:
        await session.flush()
        logger.info(
            "Moved %d archived report(s) into backend/data/, out of a directory named after an "
            "unevaluated setting. The originals stay until an update removes them.",
            moved,
        )
    return moved
