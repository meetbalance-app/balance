"""What happens to files the service was never allowed to write, and to the ones already there.

TWO DIRECTORIES LIVED OUTSIDE THE SANDBOX. `backend/certs/` and `backend/storage/attachments/` are
read-only under `ProtectSystem=strict` — only `backend/.env` and `backend/data` are writable — so a
certificate upload and a receipt upload each died on `[Errno 30] Read-only file system`. Both move
under `data/`.

THE HAZARD THAT MAKES THIS ITS OWN CHANGE, and the first test below is it. `storage_path` is stored
relative to `backend/`, and both download routes test containment against ONE root:

    if root not in resolved.parents or not resolved.is_file():
        raise HTTPException(404, "File not found")

Move the root and every row written before this release resolves outside it. The endpoint then
returns 404 for a file that exists and is readable — indistinguishable from one that is genuinely
gone. Nothing in the suite would have caught that, which is why it is pinned first.
"""

from __future__ import annotations

import errno
import os
from datetime import date
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import attachments as attachments_endpoint
from app.models.account import Account
from app.models.transaction import Transaction
from app.models.transaction_attachment import AttachmentOcrStatus, TransactionAttachment
from app.services import local_files


async def _seed_account(db: AsyncSession) -> Account:
    acc = Account(
        id="acc_relo",
        iban="NL01RELO0000000001",
        name="Relocation test",
        balance=100.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
    )
    db.add(acc)
    await db.flush()
    return acc


async def _seed_txn(db: AsyncSession) -> Transaction:
    txn = Transaction(
        id="txn_relo",
        account_id="acc_relo",
        booking_date=date(2026, 5, 10),
        value_date=date(2026, 5, 10),
        amount=-25.0,
        currency="EUR",
        description="Relocation test",
        is_manual_override=False,
        is_internal_transfer=False,
    )
    db.add(txn)
    await db.flush()
    return txn


async def _seed_attachment(db: AsyncSession, storage_path: str) -> TransactionAttachment:
    att = TransactionAttachment(
        user_id=None,
        transaction_id="txn_relo",
        filename="receipt.png",
        storage_path=storage_path,
        content_type="image/png",
        file_size=5,
        ocr_status=AttachmentOcrStatus.matched,
    )
    db.add(att)
    await db.flush()
    await db.refresh(att)
    return att


@pytest.fixture
def two_roots(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """A new root and a legacy root, both under a throwaway BASE_DIR.

    Patched on every module that holds one, because the point of the change is that they agree —
    a fixture that patched only the endpoint would hide exactly the drift being guarded against.
    """
    base = tmp_path / "backend"
    new_root = base / "data" / "attachments"
    legacy_root = base / "storage" / "attachments"
    new_root.mkdir(parents=True)
    legacy_root.mkdir(parents=True)

    from app.core import config as config_module
    from app.models import transaction_attachment as model_module

    for module in (config_module, attachments_endpoint, model_module, local_files):
        if hasattr(module, "BASE_DIR"):
            monkeypatch.setattr(module, "BASE_DIR", base, raising=False)
        if hasattr(module, "ATTACHMENTS_DIR"):
            monkeypatch.setattr(module, "ATTACHMENTS_DIR", new_root, raising=False)
        if hasattr(module, "LEGACY_ATTACHMENTS_DIR"):
            monkeypatch.setattr(module, "LEGACY_ATTACHMENTS_DIR", legacy_root, raising=False)
    return new_root, legacy_root


# ── The hazard ───────────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_file_written_before_the_move_still_downloads(
    client: AsyncClient,
    db_session: AsyncSession,
    two_roots: tuple[Path, Path],
) -> None:
    """THE ONE THAT WAS MISSING. A row from before the move, read after it, must not 404.

    Red against a containment check that knows one root: the file resolves under the legacy tree,
    the new root is not among its parents, and the route answers "File not found" about a file it
    is looking straight at.
    """
    _new_root, legacy_root = two_roots
    await _seed_account(db_session)
    await _seed_txn(db_session)

    stored = legacy_root / "_legacy" / "old.png"
    stored.parent.mkdir(parents=True, exist_ok=True)
    stored.write_bytes(b"bytes")

    att = await _seed_attachment(db_session, "storage/attachments/_legacy/old.png")
    await db_session.commit()

    response = await client.get(f"/api/v1/transactions/attachments/{att.id}/file")
    assert response.status_code == 200, (
        "a receipt uploaded before the move became unreachable — the row still points at the "
        "legacy root and the containment check only knows the new one"
    )
    assert response.content == b"bytes"


@pytest.mark.asyncio
async def test_the_second_download_route_agrees(
    client: AsyncClient,
    db_session: AsyncSession,
    two_roots: tuple[Path, Path],
) -> None:
    """Two routes carry the same check, byte for byte. Fixing one and not the other is the defect."""
    _new_root, legacy_root = two_roots
    await _seed_account(db_session)
    await _seed_txn(db_session)

    stored = legacy_root / "_legacy" / "old2.png"
    stored.parent.mkdir(parents=True, exist_ok=True)
    stored.write_bytes(b"bytes")

    att = await _seed_attachment(db_session, "storage/attachments/_legacy/old2.png")
    await db_session.commit()

    response = await client.get(f"/api/v1/transactions/txn_relo/attachments/{att.id}")
    assert response.status_code == 200, "the per-transaction download route was left behind"


@pytest.mark.asyncio
async def test_a_path_under_neither_root_is_still_refused(
    client: AsyncClient,
    db_session: AsyncSession,
    two_roots: tuple[Path, Path],
    tmp_path: Path,
) -> None:
    """Accepting two roots must not mean accepting anything — this is a traversal guard."""
    await _seed_account(db_session)
    await _seed_txn(db_session)

    escaped = tmp_path / "elsewhere.png"
    escaped.write_bytes(b"bytes")

    att = await _seed_attachment(db_session, str(escaped))
    await db_session.commit()

    response = await client.get(f"/api/v1/transactions/attachments/{att.id}/file")
    assert response.status_code == 404, "a path outside both roots was served"


# ── The relocation itself ────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_relocation_copies_the_file_and_rewrites_the_row(
    db_session: AsyncSession,
    two_roots: tuple[Path, Path],
) -> None:
    new_root, legacy_root = two_roots
    await _seed_account(db_session)
    await _seed_txn(db_session)

    stored = legacy_root / "7" / "receipt.png"
    stored.parent.mkdir(parents=True, exist_ok=True)
    stored.write_bytes(b"bytes")
    att = await _seed_attachment(db_session, "storage/attachments/7/receipt.png")
    await db_session.commit()

    moved = await local_files.relocate_attachments(db_session)
    await db_session.commit()

    assert moved == 1
    refreshed = await db_session.get(TransactionAttachment, att.id)
    assert refreshed is not None
    assert refreshed.storage_path == "data/attachments/7/receipt.png"
    assert (new_root / "7" / "receipt.png").read_bytes() == b"bytes"
    assert stored.exists(), (
        "the original must stay — the service may not delete outside data/, and pretending "
        "otherwise would make this look like a move that half worked"
    )


@pytest.mark.asyncio
async def test_a_data_folder_outside_backend_stores_the_absolute_path(
    db_session: AsyncSession,
    two_roots: tuple[Path, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`BALANCE_DATA_DIR` elsewhere: the copy is stored by its absolute path, as an upload is."""
    _, legacy_root = two_roots
    elsewhere = tmp_path / "elsewhere" / "attachments"
    elsewhere.mkdir(parents=True)
    monkeypatch.setattr(local_files, "ATTACHMENTS_DIR", elsewhere)
    await _seed_account(db_session)
    await _seed_txn(db_session)

    stored = legacy_root / "7" / "receipt.png"
    stored.parent.mkdir(parents=True, exist_ok=True)
    stored.write_bytes(b"bytes")
    att = await _seed_attachment(db_session, "storage/attachments/7/receipt.png")
    await db_session.commit()

    assert await local_files.relocate_attachments(db_session) == 1
    await db_session.commit()

    refreshed = await db_session.get(TransactionAttachment, att.id)
    assert refreshed is not None
    assert refreshed.storage_path == (elsewhere / "7" / "receipt.png").resolve().as_posix()
    assert (elsewhere / "7" / "receipt.png").read_bytes() == b"bytes"


@pytest.mark.asyncio
async def test_relocation_runs_again_and_changes_nothing(
    db_session: AsyncSession,
    two_roots: tuple[Path, Path],
) -> None:
    """Idempotent, because it runs on every boot and has no marker to keep in sync."""
    _new_root, legacy_root = two_roots
    await _seed_account(db_session)
    await _seed_txn(db_session)

    stored = legacy_root / "7" / "twice.png"
    stored.parent.mkdir(parents=True, exist_ok=True)
    stored.write_bytes(b"bytes")
    await _seed_attachment(db_session, "storage/attachments/7/twice.png")
    await db_session.commit()

    assert await local_files.relocate_attachments(db_session) == 1
    await db_session.commit()
    assert await local_files.relocate_attachments(db_session) == 0


@pytest.mark.asyncio
async def test_a_row_whose_file_is_gone_is_left_alone(
    db_session: AsyncSession,
    two_roots: tuple[Path, Path],
) -> None:
    """It was already broken. Rewriting the row would move the breakage somewhere harder to see."""
    await _seed_account(db_session)
    await _seed_txn(db_session)
    att = await _seed_attachment(db_session, "storage/attachments/7/vanished.png")
    await db_session.commit()

    assert await local_files.relocate_attachments(db_session) == 0
    refreshed = await db_session.get(TransactionAttachment, att.id)
    assert refreshed is not None
    assert refreshed.storage_path == "storage/attachments/7/vanished.png"


@pytest.mark.asyncio
async def test_a_row_that_already_moved_is_not_touched(
    db_session: AsyncSession,
    two_roots: tuple[Path, Path],
) -> None:
    """Migration 038 once backfilled a `data/attachments/<transaction_id>/` shape.

    So "already under the new root" is a real state that predates this change, and it must not be
    read as "therefore this run has work to do".
    """
    new_root, _legacy_root = two_roots
    await _seed_account(db_session)
    await _seed_txn(db_session)

    stored = new_root / "txn_relo" / "already.png"
    stored.parent.mkdir(parents=True, exist_ok=True)
    stored.write_bytes(b"bytes")
    await _seed_attachment(db_session, "data/attachments/txn_relo/already.png")
    await db_session.commit()

    assert await local_files.relocate_attachments(db_session) == 0


@pytest.mark.asyncio
async def test_a_copy_that_fails_leaves_the_row_pointing_at_the_file_that_exists(
    db_session: AsyncSession,
    two_roots: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """File first, row second. The reverse order would point a row at bytes that never arrived."""
    _new_root, legacy_root = two_roots
    await _seed_account(db_session)
    await _seed_txn(db_session)

    stored = legacy_root / "7" / "unlucky.png"
    stored.parent.mkdir(parents=True, exist_ok=True)
    stored.write_bytes(b"bytes")
    att = await _seed_attachment(db_session, "storage/attachments/7/unlucky.png")
    await db_session.commit()

    def _no_space(*args: object, **kwargs: object) -> int:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(local_files.shutil, "copyfile", _no_space)

    assert await local_files.relocate_attachments(db_session) == 0
    refreshed = await db_session.get(TransactionAttachment, att.id)
    assert refreshed is not None
    assert refreshed.storage_path == "storage/attachments/7/unlucky.png"


# ── The certificate ──────────────────────────────────────────────────────────────────────────────


@pytest.fixture
def cert_roots(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    new_root = tmp_path / "backend" / "data" / "certs"
    legacy_root = tmp_path / "backend" / "certs"
    new_root.mkdir(parents=True)
    legacy_root.mkdir(parents=True)
    monkeypatch.setattr(local_files, "CERTS_DIR", new_root)
    return new_root, legacy_root


def test_certificate_is_copied_and_the_pin_follows(
    cert_roots: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    new_root, legacy_root = cert_roots
    pinned = legacy_root / "balance.pem"
    pinned.write_bytes(b"-----BEGIN PRIVATE KEY-----\n")
    pinned.chmod(0o600)

    written: dict[str, str | int] = {}
    monkeypatch.setattr(local_files, "_upsert_env", written.update)

    assert local_files.relocate_certificate(pinned) is True
    copied = new_root / "balance.pem"
    assert copied.read_bytes() == pinned.read_bytes()
    assert written == {"ENABLE_BANKING_CERT_PATH": str(copied)}
    assert pinned.exists(), "the original key stays until an update removes it"


def test_the_new_key_is_0600_before_it_holds_key_material(
    cert_roots: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The mode is set at creation, not afterwards — there must be no window at 0644.

    Asserted by watching `os.open`, not by reading the mode back: this suite runs as root, where a
    permission check proves nothing about what a non-root reader could have done in between.
    """
    _new_root, legacy_root = cert_roots
    pinned = legacy_root / "balance.pem"
    pinned.write_bytes(b"-----BEGIN PRIVATE KEY-----\n")
    pinned.chmod(0o600)

    modes: list[int | None] = []
    real_open = os.open

    def _watch(path, flags, mode=0o777, **kwargs):
        if int(flags) & os.O_CREAT:
            modes.append(int(mode))
        return real_open(path, flags, mode, **kwargs)

    monkeypatch.setattr(local_files.os, "open", _watch)
    monkeypatch.setattr(local_files, "_upsert_env", lambda _updates: None)

    assert local_files.relocate_certificate(pinned) is True
    assert modes, "nothing was created — the probe measured the wrong call"
    assert all(m == 0o600 for m in modes), f"a key file was created with mode(s) {modes}"


def test_a_failed_copy_leaves_the_pin_where_it_was(
    cert_roots: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A bank that still syncs beats a tidy path. The `.env` is only rewritten after the bytes land."""
    _new_root, legacy_root = cert_roots
    pinned = legacy_root / "balance.pem"
    pinned.write_bytes(b"-----BEGIN PRIVATE KEY-----\n")
    pinned.chmod(0o600)

    def _boom(*args: object, **kwargs: object) -> int:
        raise OSError(errno.EROFS, "Read-only file system")

    monkeypatch.setattr(local_files.os, "open", _boom)

    def _must_not_run(_updates: dict[str, str | int]) -> None:
        raise AssertionError("the pin was rewritten after the copy failed")

    monkeypatch.setattr(local_files, "_upsert_env", _must_not_run)
    assert local_files.relocate_certificate(pinned) is False
    assert pinned.read_bytes() == b"-----BEGIN PRIVATE KEY-----\n"


def test_a_certificate_already_in_place_is_not_recopied(
    cert_roots: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    new_root, _legacy_root = cert_roots
    already = new_root / "balance.pem"
    already.write_bytes(b"key")
    already.chmod(0o600)

    def _must_not_run(_updates: dict[str, str | int]) -> None:
        raise AssertionError("the pin was rewritten for a certificate that had not moved")

    monkeypatch.setattr(local_files, "_upsert_env", _must_not_run)
    assert local_files.relocate_certificate(already) is False


def test_a_missing_certificate_is_not_an_error(
    cert_roots: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Most installs have no bank link at all, and their boot must not log a failure."""
    _new_root, legacy_root = cert_roots
    monkeypatch.setattr(local_files, "_upsert_env", lambda _updates: None)
    assert local_files.relocate_certificate(legacy_root / "absent.pem") is False


# ── Where a new upload lands ─────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_new_upload_lands_under_data(
    client: AsyncClient,
    db_session: AsyncSession,
    two_roots: tuple[Path, Path],
) -> None:
    new_root, _legacy_root = two_roots
    await _seed_account(db_session)
    await _seed_txn(db_session)
    await db_session.commit()

    files = {"file": ("receipt.png", b"\x89PNG\r\n\x1a\n", "image/png")}
    response = await client.post("/api/v1/transactions/txn_relo/attachments", files=files)
    assert response.status_code in (200, 201), response.text
    assert response.json()["storage_path"].startswith("data/attachments/")

    rows = (await db_session.execute(select(TransactionAttachment.storage_path))).scalars().all()
    assert any(p.startswith("data/attachments/") for p in rows)
    assert list(new_root.rglob("*.png")), "nothing was written under the new root"


# ── A row outlives its file, and the screen has to say so ───────────────────────────────────────


@pytest.mark.asyncio
async def test_a_row_whose_file_is_gone_says_so_instead_of_offering_a_download(
    client: AsyncClient,
    db_session: AsyncSession,
    two_roots: tuple[Path, Path],
) -> None:
    """Measured on a production install: three of four rows named a file that no longer exists.

    They predate the move under `data/`, and the relocation deliberately leaves such a row alone —
    rewriting it would move the breakage somewhere a reader is less likely to look. Nothing said
    so. The reader saw a receipt, clicked it, and got a bare 404 that reads exactly like a bug.

    The label and the click must agree, which is why both come from `_readable_stored_file`.
    """
    _new_root, legacy_root = two_roots
    await _seed_account(db_session)
    await _seed_txn(db_session)

    gone = await _seed_attachment(db_session, "storage/attachments/7/vanished.png")
    present_path = legacy_root / "7" / "here.png"
    present_path.parent.mkdir(parents=True, exist_ok=True)
    present_path.write_bytes(b"bytes")
    present = await _seed_attachment(db_session, "storage/attachments/7/here.png")
    await db_session.commit()

    listed = await client.get("/api/v1/transactions/txn_relo/attachments")
    assert listed.status_code == 200
    by_id = {row["id"]: row for row in listed.json()}

    assert by_id[gone.id]["file_missing"] is True
    assert by_id[present.id]["file_missing"] is False, (
        "a receipt that is still on disk must not be labelled missing"
    )

    # And the two answers agree: what the list calls missing is what the download refuses.
    assert (await client.get(f"/api/v1/transactions/attachments/{gone.id}/file")).status_code == 404
    assert (await client.get(f"/api/v1/transactions/attachments/{present.id}/file")).status_code == 200


@pytest.mark.asyncio
async def test_a_link_loop_for_the_data_folder_ends_the_pass_without_raising(
    db_session: AsyncSession,
    two_roots: tuple[Path, Path],
) -> None:
    new_root, legacy_root = two_roots
    await _seed_account(db_session)
    await _seed_txn(db_session)
    new_root.rmdir()
    other = new_root.parent / "attachments-loop"
    new_root.symlink_to(other)
    other.symlink_to(new_root)
    (legacy_root / "7").mkdir(parents=True, exist_ok=True)
    (legacy_root / "7" / "receipt.png").write_bytes(b"bytes")
    row = await _seed_attachment(db_session, "storage/attachments/7/receipt.png")
    await db_session.commit()

    assert await local_files.relocate_attachments(db_session) == 0
    kept = await db_session.get(TransactionAttachment, row.id)
    assert kept is not None and kept.storage_path == "storage/attachments/7/receipt.png"


@pytest.mark.asyncio
async def test_a_row_that_cannot_be_judged_is_skipped_and_the_rest_still_move(
    db_session: AsyncSession,
    two_roots: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scripts import legacy_attachment_rows

    new_root, legacy_root = two_roots
    await _seed_account(db_session)
    await _seed_txn(db_session)
    (legacy_root / "7").mkdir(parents=True, exist_ok=True)
    (legacy_root / "7" / "doubt.png").write_bytes(b"bytes")
    (legacy_root / "7" / "receipt.png").write_bytes(b"bytes")
    doubt = await _seed_attachment(db_session, "storage/attachments/7/doubt.png")
    fine = await _seed_attachment(db_session, "storage/attachments/7/receipt.png")
    await db_session.commit()
    real = legacy_attachment_rows.points_into

    def _judge(storage_path: str, base_dir: Path, root: Path) -> bool:
        if storage_path.endswith("doubt.png"):
            raise ValueError("cannot resolve")
        return real(storage_path, base_dir, root)

    monkeypatch.setattr(legacy_attachment_rows, "points_into", _judge)

    assert await local_files.relocate_attachments(db_session) == 1
    await db_session.commit()
    kept = await db_session.get(TransactionAttachment, doubt.id)
    moved = await db_session.get(TransactionAttachment, fine.id)
    assert kept is not None and kept.storage_path == "storage/attachments/7/doubt.png"
    assert moved is not None and moved.storage_path == "data/attachments/7/receipt.png"


@pytest.mark.asyncio
async def test_a_row_the_sandbox_may_not_stat_is_skipped_and_the_rest_still_move(
    db_session: AsyncSession,
    two_roots: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A legacy link into /home under `ProtectHome=yes`: `is_file()` raises PermissionError on
    # Python 3.12 instead of answering False, and that ended the pass (and the report pass) on
    # every start.
    new_root, legacy_root = two_roots
    await _seed_account(db_session)
    await _seed_txn(db_session)
    (legacy_root / "7").mkdir(parents=True, exist_ok=True)
    (legacy_root / "7" / "denied.png").write_bytes(b"bytes")
    (legacy_root / "7" / "receipt.png").write_bytes(b"bytes")
    denied = await _seed_attachment(db_session, "storage/attachments/7/denied.png")
    fine = await _seed_attachment(db_session, "storage/attachments/7/receipt.png")
    await db_session.commit()
    real_is_file = Path.is_file

    def _is_file(self: Path) -> bool:
        if self.name == "denied.png":
            raise PermissionError(errno.EACCES, "Permission denied", str(self))
        return real_is_file(self)

    monkeypatch.setattr(Path, "is_file", _is_file)

    assert await local_files.relocate_attachments(db_session) == 1
    await db_session.commit()
    kept = await db_session.get(TransactionAttachment, denied.id)
    moved = await db_session.get(TransactionAttachment, fine.id)
    assert kept is not None and kept.storage_path == "storage/attachments/7/denied.png"
    assert moved is not None and moved.storage_path == "data/attachments/7/receipt.png"


@pytest.mark.asyncio
async def test_a_legacy_tree_linked_to_another_disk_still_moves(
    db_session: AsyncSession,
    two_roots: tuple[Path, Path],
    tmp_path: Path,
) -> None:
    # The update deletes `backend/storage/` once nothing counts inside it; a row spelled through
    # a linked `storage/attachments` counts there, so the relocation must move it too.
    new_root, legacy_root = two_roots
    elsewhere = tmp_path / "other-disk"
    (elsewhere / "7").mkdir(parents=True)
    (elsewhere / "7" / "receipt.png").write_bytes(b"bytes")
    legacy_root.rmdir()
    legacy_root.symlink_to(elsewhere)
    await _seed_account(db_session)
    await _seed_txn(db_session)
    att = await _seed_attachment(db_session, "storage/attachments/7/receipt.png")
    await db_session.commit()

    assert await local_files.relocate_attachments(db_session) == 1
    await db_session.commit()
    refreshed = await db_session.get(TransactionAttachment, att.id)
    assert refreshed is not None and refreshed.storage_path == "data/attachments/7/receipt.png"
    assert (new_root / "7" / "receipt.png").read_bytes() == b"bytes"


@pytest.mark.asyncio
async def test_a_legacy_tree_linked_above_the_data_folder_moves_once(
    db_session: AsyncSession,
    two_roots: tuple[Path, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # `storage/attachments` links to a folder that also holds the data folder: the copy lands inside
    # the legacy tree too, and a second start must not copy it one level deeper.
    _new_root, legacy_root = two_roots
    shared = tmp_path / "srv"
    (shared / "7").mkdir(parents=True)
    (shared / "7" / "receipt.png").write_bytes(b"bytes")
    data_attachments = shared / "data" / "attachments"
    data_attachments.mkdir(parents=True)
    monkeypatch.setattr(local_files, "ATTACHMENTS_DIR", data_attachments)
    legacy_root.rmdir()
    legacy_root.symlink_to(shared)
    await _seed_account(db_session)
    await _seed_txn(db_session)
    att = await _seed_attachment(db_session, "storage/attachments/7/receipt.png")
    await db_session.commit()

    assert await local_files.relocate_attachments(db_session) == 1
    await db_session.commit()
    first = await db_session.get(TransactionAttachment, att.id)
    assert first is not None
    moved_to = first.storage_path
    assert Path(moved_to) == data_attachments / "7" / "receipt.png"

    assert await local_files.relocate_attachments(db_session) == 0
    await db_session.commit()
    second = await db_session.get(TransactionAttachment, att.id)
    assert second is not None and second.storage_path == moved_to
    assert not (data_attachments / "data").exists()


@pytest.mark.asyncio
async def test_a_legacy_tree_linked_to_the_data_folder_is_rewritten_not_copied(
    db_session: AsyncSession, two_roots: tuple[Path, Path]
) -> None:
    # `storage/attachments` links to the data attachments folder itself: the file is already where
    # it belongs, so nothing is copied, but the row must stop naming the legacy tree, or the update
    # counts it on every run and never removes `backend/storage/`.
    from scripts.legacy_attachment_rows import points_into

    new_root, legacy_root = two_roots
    (new_root / "7").mkdir()
    (new_root / "7" / "receipt.png").write_bytes(b"bytes")
    legacy_root.rmdir()
    legacy_root.symlink_to(new_root)
    base = new_root.parent.parent
    await _seed_account(db_session)
    await _seed_txn(db_session)
    att = await _seed_attachment(db_session, "storage/attachments/7/receipt.png")
    await db_session.commit()
    assert points_into("storage/attachments/7/receipt.png", base, base / "storage")

    assert await local_files.relocate_attachments(db_session) == 1
    await db_session.commit()
    first = await db_session.get(TransactionAttachment, att.id)
    assert first is not None and first.storage_path == "data/attachments/7/receipt.png"
    assert not points_into(first.storage_path, base, base / "storage")
    assert sorted(p.name for p in new_root.rglob("*")) == ["7", "receipt.png"]

    assert await local_files.relocate_attachments(db_session) == 0
    await db_session.commit()
    second = await db_session.get(TransactionAttachment, att.id)
    assert second is not None and second.storage_path == "data/attachments/7/receipt.png"
