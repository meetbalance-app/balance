"""Encrypted copies of the database (#2081): every copy the server keeps, and the one it sends away.

A copy holds the database in AES-256-GCM chunks under a random data key; each nonce is the copy's
prefix, the chunk's number and a last-chunk mark, so a chunk moved, dropped or cut off does not open.
The header holds the data key, and the `SECRET_KEY` the copy was made under, under a key HKDF
derives from `SECRET_KEY` (the server slot, wrapped again by a rotation) and under the recovery
key's X25519 public half, the only half the server keeps. What leaves the host has the recovery
slot only. Every plaintext step is a 0600 file `wipe_unfinished` knows by its name.
"""

from __future__ import annotations

import base64
import binascii
import fcntl
import json
import logging
import os
import secrets
import shutil
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO
from urllib.parse import quote

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from app.core.config import data_dir

logger = logging.getLogger(__name__)

MAGIC = b"Balance copy v1\x00"
SQLITE_MAGIC = b"SQLite format 3\x00"
SERVER_SLOT_HKDF_INFO = b"balance-backup-server-slot-v1"
RECOVERY_SLOT_HKDF_INFO = b"balance-backup-recovery-slot-v1"
#: The `app_settings` row with the recovery key's public half: JSON, the half in base64 as "public".
RECOVERY_KEY_SETTING = "backup.recovery_public_key"
CHUNK = 1 << 20
_CHUNK_LIMIT = 1 << 26
_TAG = 16
_HEADER_LIMIT = 1 << 16
_UNFINISHED = (".plain", ".part")


class CopyRefused(ValueError):
    """The copy does not open: not a copy, no slot for the key given, or changed since it was made."""


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.b64decode(text, validate=True)


def _starts_with(path: Path, magic: bytes) -> bool:
    with path.open("rb") as handle:
        return handle.read(len(magic)) == magic


def is_encrypted(path: Path) -> bool:
    return _starts_with(path, MAGIC)


def _hkdf(material: bytes, info: bytes, salt: bytes | None = None) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=info).derive(material)


def _nonce(prefix: bytes, number: int, last: bool) -> bytes:
    return prefix + number.to_bytes(4, "big") + (b"\x01" if last else b"\x00")


def _header_bytes(header: dict[str, object]) -> bytes:
    raw = json.dumps(header, sort_keys=True).encode("utf-8")
    return MAGIC + len(raw).to_bytes(4, "big") + raw


def _read_header(handle: BinaryIO) -> dict[str, object]:
    if handle.read(len(MAGIC)) != MAGIC:
        raise CopyRefused("This file is not an encrypted Balance copy.")
    size = int.from_bytes(handle.read(4), "big")
    try:
        header = json.loads(handle.read(size)) if 0 < size <= _HEADER_LIMIT else None
    except ValueError:
        header = None
    if not isinstance(header, dict):
        raise CopyRefused("The copy's header is damaged.")
    return header


def _server_slot(data_key: bytes, secret_key: str, made_under: str) -> dict[str, str]:
    nonce = secrets.token_bytes(12)
    sealed = AESGCM(_hkdf(secret_key.encode("utf-8"), SERVER_SLOT_HKDF_INFO)).encrypt(
        nonce, data_key + made_under.encode("utf-8"), b"server"
    )
    return {"nonce": _b64(nonce), "key": _b64(sealed)}


def _open_server_slot(header: dict[str, object], secret_key: str) -> tuple[bytes, str]:
    """The data key, and the `SECRET_KEY` the copy was made under (`secret_key` when unnamed)."""
    slot = header.get("server")
    if not isinstance(slot, dict):
        raise CopyRefused("This copy has no slot this server can open.")
    kek = _hkdf(secret_key.encode("utf-8"), SERVER_SLOT_HKDF_INFO)
    try:
        opened = AESGCM(kek).decrypt(_unb64(slot["nonce"]), _unb64(slot["key"]), b"server")
    except (InvalidTag, KeyError, TypeError, ValueError) as exc:
        raise CopyRefused("This server's SECRET_KEY does not open this copy.") from exc
    return opened[:32], opened[32:].decode("utf-8") or secret_key


def _raw_public(key: X25519PrivateKey) -> bytes:
    return key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)


def _recovery_slot(data_key: bytes, secret_key: str, public: bytes) -> dict[str, str]:
    ephemeral = X25519PrivateKey.generate()
    sent = _raw_public(ephemeral)
    kek = _hkdf(ephemeral.exchange(X25519PublicKey.from_public_bytes(public)), RECOVERY_SLOT_HKDF_INFO, sent + public)
    nonce = secrets.token_bytes(12)
    sealed = AESGCM(kek).encrypt(nonce, data_key + secret_key.encode("utf-8"), b"recovery")
    return {"public": _b64(public), "ephemeral": _b64(sent), "nonce": _b64(nonce), "box": _b64(sealed)}


def _recovery_private(recovery_key: str) -> X25519PrivateKey:
    letters = "".join(recovery_key.split()).replace("-", "").upper()
    try:
        raw = base64.b32decode(letters + "=" * (-len(letters) % 8))
    except (binascii.Error, ValueError) as exc:
        raise CopyRefused("That is not a recovery key.") from exc
    if len(raw) != 32:
        raise CopyRefused("That is not a recovery key.")
    return X25519PrivateKey.from_private_bytes(raw)


def _open_recovery_slot(header: dict[str, object], recovery_key: str) -> tuple[bytes, str]:
    slot = header.get("recovery")
    if not isinstance(slot, dict):
        raise CopyRefused("This copy has no recovery slot.")
    private = _recovery_private(recovery_key)
    try:
        sent = _unb64(slot["ephemeral"])
        kek = _hkdf(private.exchange(X25519PublicKey.from_public_bytes(sent)), RECOVERY_SLOT_HKDF_INFO,
                    sent + _raw_public(private))
        opened = AESGCM(kek).decrypt(_unb64(slot["nonce"]), _unb64(slot["box"]), b"recovery")
    except (InvalidTag, KeyError, TypeError, ValueError) as exc:
        raise CopyRefused("This recovery key does not open this copy.") from exc
    return opened[:32], opened[32:].decode("utf-8")


def recovery_public(recovery_key: str) -> bytes:
    return _raw_public(_recovery_private(recovery_key))


def new_recovery_key() -> tuple[str, bytes]:
    """A recovery key as the owner writes it down (base32 in groups of four), and its public half."""
    private = X25519PrivateKey.generate()
    letters = base64.b32encode(private.private_bytes_raw()).decode("ascii").rstrip("=")
    return "-".join(letters[i : i + 4] for i in range(0, len(letters), 4)), _raw_public(private)


def recovery_public_key(database: Path) -> bytes | None:
    """The recovery key's public half `database` keeps, or None; read only, its log never folded in."""
    try:
        con = sqlite3.connect(f"file:{quote(str(database))}?mode=ro", uri=True, timeout=30)
        try:
            row = con.execute("SELECT value FROM app_settings WHERE key = ?", (RECOVERY_KEY_SETTING,)).fetchone()
        finally:
            con.close()
    except sqlite3.Error:
        return None
    if row is None:
        return None
    try:
        public = _unb64(json.loads(row[0])["public"])
        X25519PublicKey.from_public_bytes(public)
    except (ValueError, KeyError, TypeError):
        logger.warning(
            "The backup public-key row in app_settings is unreadable; copies get the server's slot only."
        )
        return None
    return public


def _temporary(beside: Path, suffix: str) -> Path:
    return beside.parent / f".{beside.name}.{secrets.token_hex(4)}{suffix}"


@contextmanager
def _replacing(target: Path, *, times_of: os.stat_result | None = None) -> Iterator[BinaryIO]:
    """A 0600 file that takes `target`'s place only once it is whole and on disk; as root, keeping its owner (#2163)."""
    part = _temporary(target, ".part")
    try:
        with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as out:
            yield out
            out.flush()
            os.fsync(out.fileno())
        if times_of is not None:
            os.utime(part, ns=(times_of.st_atime_ns, times_of.st_mtime_ns))
        if os.geteuid() == 0 and os.path.lexists(target):
            replaced = os.lstat(target)
            os.chown(part, replaced.st_uid, replaced.st_gid)
        os.replace(part, target)
    except BaseException:
        part.unlink(missing_ok=True)
        raise


def encrypt_file(
    source: Path, target: Path, *, secret_key: str, recovery_public: bytes | None, keep_times: bool = False
) -> None:
    """`source`'s bytes encrypted into `target`, with a recovery slot when there is a recovery key;
    `keep_times` keeps `source`'s times, by which the restore helper picks the newest."""
    data_key = AESGCM.generate_key(bit_length=256)
    prefix = secrets.token_bytes(7)
    header: dict[str, object] = {
        "chunk": CHUNK, "prefix": _b64(prefix), "server": _server_slot(data_key, secret_key, secret_key)
    }
    if recovery_public is not None:
        header["recovery"] = _recovery_slot(data_key, secret_key, recovery_public)
    cipher = AESGCM(data_key)
    with source.open("rb") as src, _replacing(target, times_of=os.stat(source) if keep_times else None) as out:
        out.write(_header_bytes(header))
        block, number = src.read(CHUNK), 0
        while True:
            following = src.read(CHUNK)
            out.write(cipher.encrypt(_nonce(prefix, number, not following), block, MAGIC))
            if not following:
                break
            block, number = following, number + 1


def decrypt_file(
    source: Path, target: Path, *, secret_key: str | None = None, recovery_key: str | None = None
) -> str:
    """The copy into a new 0600 `target`, by the server's or the recovery key; returns the key it was
    made under. `CopyRefused`, and no `target`, when it does not open or was changed."""
    with source.open("rb") as src:
        header = _read_header(src)
        if recovery_key is not None:
            data_key, made_under = _open_recovery_slot(header, recovery_key)
        elif secret_key is not None:
            data_key, made_under = _open_server_slot(header, secret_key)
        else:
            raise CopyRefused("No key to open the copy with.")
        try:
            chunk, prefix = int(str(header["chunk"])), _unb64(str(header["prefix"]))
        except (KeyError, ValueError) as exc:
            raise CopyRefused("The copy's header is damaged.") from exc
        if not 0 < chunk <= _CHUNK_LIMIT or len(prefix) != 7:
            raise CopyRefused("The copy's header is damaged.")
        cipher = AESGCM(data_key)
        with os.fdopen(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as out:
            try:
                block, number = src.read(chunk + _TAG), 0
                while True:
                    following = src.read(chunk + _TAG)
                    try:
                        out.write(cipher.decrypt(_nonce(prefix, number, not following), block, MAGIC))
                    except InvalidTag as exc:
                        raise CopyRefused("The copy was changed or cut short after it was made.") from exc
                    if not following:
                        break
                    block, number = following, number + 1
            except BaseException:
                target.unlink(missing_ok=True)
                raise
    return made_under


@contextmanager
def held(folder: Path | None) -> Iterator[None]:
    """One writer at a time in a backups folder, across processes (#2171): two sealers encrypted one copy twice, and
    a daily copy written during a new key's seal kept the old key. A folder not there yet has nothing to race over."""
    try:
        handle = None if folder is None else os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    except FileNotFoundError:
        handle = None
    if handle is None:
        yield
        return
    try:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield
    finally:
        os.close(handle)


def snapshot(database: Path, target: Path, *, secret_key: str) -> None:
    """A consistent copy of `database` (VACUUM INTO: its log included), encrypted into `target` under its folder's lock."""
    plain = _temporary(target, ".plain")
    os.close(os.open(plain, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    try:
        con = sqlite3.connect(str(database), timeout=30)
        try:
            con.execute("VACUUM INTO ?", (str(plain),))
        finally:
            con.close()
        within = target.parent.resolve()
        folder = next((f for f in backup_folders(database.parent) if within.is_relative_to(f.resolve())), None)
        with held(folder):
            encrypt_file(plain, target, secret_key=secret_key, recovery_public=recovery_public_key(database))
    finally:
        plain.unlink(missing_ok=True)


@contextmanager
def opened(copy: Path, *, secret_key: str, folder: Path | None = None) -> Iterator[Path]:
    """`copy` as a SQLite file while the block runs: decrypted with this server's key into a 0600
    file beside it (or in `folder`) and removed after; a copy still in plain SQLite as it is."""
    if not is_encrypted(copy):
        yield copy
        return
    plain = _temporary((folder or copy.parent) / copy.name, ".plain")
    try:
        decrypt_file(copy, plain, secret_key=secret_key)
        yield plain
    finally:
        plain.unlink(missing_ok=True)


def rewrap_server_slot(copy: Path, old_secret_key: str, new_secret_key: str) -> bool:
    """The data key wrapped again under the new key, the chunks as they are; False if it was already."""
    with copy.open("rb") as src:
        header = _read_header(src)
        try:
            _open_server_slot(header, new_secret_key)
            return False
        except CopyRefused:
            data_key, made_under = _open_server_slot(header, old_secret_key)
            header["server"] = _server_slot(data_key, new_secret_key, made_under)
        with _replacing(copy, times_of=os.stat(copy)) as out:
            out.write(_header_bytes(header))
            shutil.copyfileobj(src, out, CHUNK)
    return True


def set_recovery_slot(copy: Path, secret_key: str, public: bytes) -> bool:
    """The data key sealed to `public` through the server's slot; False if it already was."""
    with copy.open("rb") as src:
        header = _read_header(src)
        slot = header.get("recovery")
        if isinstance(slot, dict) and slot.get("public") == _b64(public):
            return False
        header["recovery"] = _recovery_slot(*_open_server_slot(header, secret_key), public)
        with _replacing(copy, times_of=os.stat(copy)) as out:
            out.write(_header_bytes(header))
            shutil.copyfileobj(src, out, CHUNK)
    return True


def offsite_copy(copy: Path, target: Path) -> None:
    """`copy` as it leaves the host, with the recovery slot only. `CopyRefused` when it has none."""
    with copy.open("rb") as src:
        try:
            header = _read_header(src)
        except CopyRefused as exc:
            raise CopyRefused("The newest backup is not encrypted yet, so it has no recovery slot.") from exc
        if not isinstance(header.get("recovery"), dict):
            raise CopyRefused("The newest backup has no recovery slot: there was no recovery key when it was made.")
        header.pop("server", None)
        with _replacing(target) as out:
            out.write(_header_bytes(header))
            shutil.copyfileobj(src, out, CHUNK)


def backup_folders(database_dir: Path) -> list[Path]:
    """Where copies lie: beside the database, and in the data folder, where the scripts put theirs."""
    folders = [database_dir / "backups", data_dir() / "backups"]
    return folders[:1] if folders[0].resolve() == folders[1].resolve() else folders


def encrypted_copies(folder: Path) -> Iterator[Path]:
    """Every encrypted copy under `folder`, links and unfinished files left out."""
    for root, dirs, files in os.walk(folder):
        dirs[:] = [name for name in dirs if not name.startswith(".")]
        for name in files:
            path = Path(root) / name
            try:
                if name.startswith(".") or path.is_symlink() or not is_encrypted(path):
                    continue
            except OSError:  # gone (the daily prune) or unreadable: the walk goes on without it
                logger.warning("The backup copy %s could not be read; it is left as it is.", name)
                continue
            yield path


def wipe_unfinished(folder: Path) -> list[Path]:
    """Remove what an interrupted copy, restore or drill left under `folder`; returns what went."""
    gone: list[Path] = []
    for root, dirs, files in os.walk(folder):
        for name in [*files, *dirs]:
            path = Path(root) / name
            if not (name.startswith(".") and name.endswith(_UNFINISHED)):
                continue
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path, ignore_errors=True)
                dirs.remove(name)
            else:
                path.unlink(missing_ok=True)
            gone.append(path)
    return gone


def seal_plain_copies(folder: Path, *, secret_key: str, recovery_public: bytes | None) -> list[Path]:
    """Encrypt in place, name and times kept, each copy under `folder` still in plain SQLite (its log
    folded in first), under the folder's lock; returns what was encrypted. One that cannot be is logged and stays."""
    with held(folder):
        return _seal_plain(folder, secret_key, recovery_public)


def _seal_plain(folder: Path, secret_key: str, recovery_public: bytes | None) -> list[Path]:
    sealed: list[Path] = []
    for root, dirs, files in os.walk(folder):
        dirs[:] = [name for name in dirs if not name.startswith(".")]
        for name in files:
            path = Path(root) / name
            try:
                if name.startswith(".") or path.is_symlink() or not _starts_with(path, SQLITE_MAGIC):
                    continue
                if Path(f"{path}-wal").exists():
                    con = sqlite3.connect(str(path), timeout=30)
                    try:
                        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                    finally:
                        con.close()
                encrypt_file(path, path, secret_key=secret_key, recovery_public=recovery_public, keep_times=True)
            except (OSError, sqlite3.Error):
                logger.warning("Could not encrypt the backup copy %s.", name, exc_info=True)
                continue
            for side in ("-wal", "-shm"):
                Path(f"{path}{side}").unlink(missing_ok=True)
            sealed.append(path)
    return sealed
