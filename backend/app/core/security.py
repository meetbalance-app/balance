from __future__ import annotations

"""Cryptographic primitives for authentication.

Pure helpers without DB or request dependencies so they are independently testable:

* **Passwords** — Argon2id (``argon2-cffi``) with the library's secure
  defaults; ``verify_password`` is constant-time and ``password_needs_rehash``
  detects outdated parameters.
* **Session tokens** — opaque ``secrets`` token; only the SHA-256 *hash* is
  stored in the DB so a DB leak does not yield valid session cookies.
* **TOTP** — ``pyotp`` for enrollment (provisioning URI) and verification with
  a ±1 time window against clock drift.
* **Recovery codes** — one-time backup codes, stored Argon2-hashed.
* **Secret encryption** — the TOTP secret is encrypted at rest with a Fernet
  key derived from ``SECRET_KEY``.
"""

import base64
import binascii
import hashlib
import hmac
import secrets
import time
from pathlib import Path

import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from argon2.low_level import ARGON2_VERSION
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes, padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.config import get_settings

# Argon2id with the current secure defaults of argon2-cffi.
_password_hasher = PasswordHasher()

# Number of recovery codes issued during enrollment.
RECOVERY_CODE_COUNT = 10



def hash_password(password: str) -> str:
    """Hash a password with Argon2id."""
    return _password_hasher.hash(password)


def verify_password(stored_hash: str, password: str) -> bool:
    """Constant-time password verification. False on mismatch or corrupt hash."""
    try:
        return _password_hasher.verify(stored_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def _hash_of_no_password() -> str:
    """An Argon2 hash in the hasher's own parameters that no password matches, made without Argon2.

    Hashing a random password at import cost every start 64 MiB of peak memory (#2291). A random
    salt and a random digest, encoded with the parameters `hash_password` uses, cost a verification
    exactly what a real hash costs, since Argon2's work is set by its parameters alone, and the first
    unknown name pays one verification like every later one: no hash is made on first use.
    """
    def b64(n: int) -> str:
        return base64.b64encode(secrets.token_bytes(n)).decode("ascii").rstrip("=")

    hasher = _password_hasher
    return (
        f"$argon2{hasher.type.name.lower()}$v={ARGON2_VERSION}"
        f"$m={hasher.memory_cost},t={hasher.time_cost},p={hasher.parallelism}"
        f"${b64(hasher.salt_len)}${b64(hasher.hash_len)}"
    )


_HASH_OF_NO_PASSWORD = _hash_of_no_password()


def verify_password_of_no_one(password: str) -> None:
    """One `verify_password`'s work for a name not the account's, on a hash no password matches."""
    verify_password(_HASH_OF_NO_PASSWORD, password)


def password_needs_rehash(stored_hash: str) -> bool:
    """True if the hash was created with outdated parameters (needs rehashing)."""
    try:
        return _password_hasher.check_needs_rehash(stored_hash)
    except InvalidHashError:
        return False



def generate_session_token() -> tuple[str, str]:
    """Generate a session token. Returns ``(raw_token, token_hash)``.

    The raw token goes to the client as a cookie; only the hash is
    stored.
    """
    raw = secrets.token_urlsafe(48)
    return raw, hash_session_token(raw)


def hash_session_token(raw: str) -> str:
    """SHA-256 hash of a session token (hex)."""
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def constant_time_equals(a: str, b: str) -> bool:
    """Constant-time string comparison, on UTF-8 bytes (#1379).

    ``hmac.compare_digest`` raises ``TypeError`` on a ``str`` that is not ASCII, and every caller
    compares something a request sent — ``Authorization``, ``X-CSRF-Token``, the login challenge,
    the pending authenticator token — so one such character was a 500 instead of a refusal.
    ``surrogatepass`` so a lone surrogate, which plain UTF-8 refuses to encode, is a mismatch too.
    """
    return hmac.compare_digest(
        a.encode("utf-8", "surrogatepass"), b.encode("utf-8", "surrogatepass")
    )



def generate_totp_secret() -> str:
    """Generate a new base32 TOTP secret."""
    return pyotp.random_base32()


def totp_provisioning_uri(secret: str, account_name: str, issuer: str) -> str:
    """``otpauth://`` URI for QR enrollment in an authenticator app."""
    return pyotp.TOTP(secret).provisioning_uri(name=account_name, issuer_name=issuer)


def verify_totp_step(secret: str, code: str) -> int | None:
    """Verify a TOTP code (±1 window) and return the matched time-step, or None if invalid.

    The caller persists the step and rejects any code whose step is not strictly newer than the
    last one consumed — standard single-use enforcement so a code can't be replayed within its
    30s validity window.
    """
    code = code.strip().replace(" ", "")
    if not code.isdigit():
        return None
    totp = pyotp.TOTP(secret)
    timecode = int(time.time()) // 30  # default 30-second interval
    for offset in (-1, 0, 1):
        step = timecode + offset
        if pyotp.utils.strings_equal(code, totp.generate_otp(step)):
            return step
    return None



def generate_recovery_codes(count: int = RECOVERY_CODE_COUNT) -> list[str]:
    """Generate ``count`` one-time recovery codes (format ``xxxxx-xxxxx``)."""
    codes: list[str] = []
    for _ in range(count):
        raw = secrets.token_hex(5)  # 10 hex characters
        codes.append(f"{raw[:5]}-{raw[5:]}")
    return codes


def normalize_recovery_code(code: str) -> str:
    """Normalize an entered recovery code (lowercase, without spaces)."""
    return code.strip().lower().replace(" ", "")


def hash_recovery_code(code: str) -> str:
    """Argon2 hash of a (normalized) recovery code."""
    return _password_hasher.hash(normalize_recovery_code(code))


def verify_recovery_code(stored_hash: str, code: str) -> bool:
    """Constant-time verification of a recovery code against a hash."""
    try:
        return _password_hasher.verify(stored_hash, normalize_recovery_code(code))
    except (VerifyMismatchError, InvalidHashError):
        return False



# HKDF context strings for the SECRET_KEY-derived Fernet keys. Each at-rest domain uses a
# distinct ``info`` so the derived keys are cryptographically separated. The rotation tool
# (scripts/rotate_secret.py) re-encrypts every domain through these SAME constants, so a drift
# here would silently corrupt data — they live in one place on purpose.
TOTP_SECRET_HKDF_INFO = b"balance-totp-secret-v1"
NOTIFICATION_CHANNEL_HKDF_INFO = b"balance-notification-channel-v1"
BACKUP_HKDF_INFO = b"balance-backup-v1"
SIMPLEFIN_ACCESS_HKDF_INFO = b"balance-simplefin-access-v1"


def derive_fernet_key(key_material: str, info: bytes) -> bytes:
    """The 32 bytes :func:`derive_fernet` makes its key of: a signing half, then an encryption half.

    For :func:`decrypt_fernet_file`, which reads a token a chunk at a time where ``Fernet`` needs
    all of it in memory.
    """
    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=None,
        info=info,
    ).derive(key_material.encode("utf-8"))


def derive_fernet(key_material: str, info: bytes) -> Fernet:
    """Derive a deterministic Fernet key from ``key_material`` via HKDF-SHA256.

    Shared by every at-rest encryption domain (TOTP secret, notification-channel target,
    encrypted backups); each passes its own ``info`` context. The key is passed explicitly
    rather than read from ``SECRET_KEY`` so the rotation tool can derive with the old and the
    new key side by side.
    """
    return Fernet(base64.urlsafe_b64encode(derive_fernet_key(key_material, info)))


_FERNET_FILE_CHUNK = 1024 * 1024  # token characters read at a time
_FERNET_HEADER = 25  # version byte, 8-byte timestamp, 16-byte IV
_FERNET_SIGNATURE = 32  # HMAC-SHA256 over the header and the ciphertext


def decrypt_fernet_file(
    key: bytes, source: Path, target: Path, *, chunk_size: int = _FERNET_FILE_CHUNK
) -> None:
    """Decrypt the Fernet token in ``source`` into ``target``, a chunk at a time (#1778).

    The same bytes, and the same refusals, as ``Fernet(key).decrypt(source.read_bytes())``
    without the token, its decoded bytes or the plaintext in memory at once: an encrypted backup
    may be hundreds of megabytes. ``key`` is :func:`derive_fernet_key`'s. The token is decoded,
    signed over and decrypted as it is read; what is written to ``target`` is the caller's only
    once this returns, after the signature at the token's end has been checked and before the
    padding is looked at. On any refusal ``target`` is removed and ``InvalidToken`` raised. ASCII
    whitespace in the file is skipped, as Fernet's own decoding skips it.
    """
    signer = hmac.new(key[:16], digestmod=hashlib.sha256)
    unpadder = padding.PKCS7(algorithms.AES.block_size).unpadder()
    decryptor = None
    carry = b""
    pending = bytearray()
    try:
        with source.open("rb") as src, target.open("wb") as out:
            while chunk := src.read(chunk_size):
                text = carry + chunk.translate(None, b" \t\n\r\v\f")
                whole = len(text) - len(text) % 4
                carry = text[whole:]
                pending += base64.b64decode(text[:whole], altchars=b"-_", validate=True)
                if decryptor is None:
                    if len(pending) < _FERNET_HEADER:
                        continue
                    if pending[0] != 0x80:
                        raise InvalidToken
                    signer.update(pending[:_FERNET_HEADER])
                    iv = bytes(pending[9:_FERNET_HEADER])
                    decryptor = Cipher(algorithms.AES(key[16:]), modes.CBC(iv)).decryptor()
                    del pending[:_FERNET_HEADER]
                # The last 32 bytes read so far may be the signature: they wait for the next chunk.
                if len(pending) > _FERNET_SIGNATURE:
                    body = pending[:-_FERNET_SIGNATURE]
                    del pending[:-_FERNET_SIGNATURE]
                    signer.update(body)
                    out.write(unpadder.update(decryptor.update(body)))
            if carry or decryptor is None or len(pending) != _FERNET_SIGNATURE:
                raise InvalidToken
            if not hmac.compare_digest(signer.digest(), bytes(pending)):
                raise InvalidToken
            out.write(unpadder.update(decryptor.finalize()))
            out.write(unpadder.finalize())
    except BaseException as exc:
        target.unlink(missing_ok=True)
        if isinstance(exc, ValueError):  # the decoding, the block length or the padding
            raise InvalidToken from exc
        raise


def encrypt_fernet_file(
    key: bytes, source: Path, target: Path, *, chunk_size: int = _FERNET_FILE_CHUNK
) -> None:
    """Encrypt ``source`` into ``target`` as a Fernet token, a chunk at a time (#1778).

    The mirror of :func:`decrypt_fernet_file`: the token ``Fernet(key).encrypt`` gives for the
    whole file — version byte, timestamp, random IV, AES-CBC ciphertext, HMAC-SHA256, all
    urlsafe-base64 — without the file or its token in memory. Base64 is written in whole 3-byte
    groups as they fill, so the pieces join into the one encoding. On any failure ``target`` is
    removed.
    """
    iv = secrets.token_bytes(16)
    header = b"\x80" + int(time.time()).to_bytes(8, "big") + iv
    signer = hmac.new(key[:16], header, hashlib.sha256)
    padder = padding.PKCS7(algorithms.AES.block_size).padder()
    encryptor = Cipher(algorithms.AES(key[16:]), modes.CBC(iv)).encryptor()
    carry = header
    try:
        with source.open("rb") as src, target.open("wb") as out:
            while chunk := src.read(chunk_size):
                ciphertext = encryptor.update(padder.update(chunk))
                signer.update(ciphertext)
                text = carry + ciphertext
                whole = len(text) - len(text) % 3
                out.write(base64.urlsafe_b64encode(text[:whole]))
                carry = text[whole:]
            ciphertext = encryptor.update(padder.finalize()) + encryptor.finalize()
            signer.update(ciphertext)
            out.write(base64.urlsafe_b64encode(carry + ciphertext + signer.digest()))
    except BaseException:
        target.unlink(missing_ok=True)
        raise


def _fernet(info: bytes) -> Fernet:
    """Fernet instance for one at-rest domain, keyed off the active ``SECRET_KEY``."""
    return derive_fernet(get_settings().SECRET_KEY, info)


def encrypt_secret(plaintext: str, info: bytes = TOTP_SECRET_HKDF_INFO) -> str:
    """Encrypt a secret for storage, under its domain's ``info`` (the TOTP secret's by default)."""
    return _fernet(info).encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str, info: bytes = TOTP_SECRET_HKDF_INFO) -> str:
    """Decrypt a secret encrypted with :func:`encrypt_secret` under the same ``info``."""
    try:
        base64.b64decode(ciphertext.encode("utf-8"), altchars=b"-_", validate=True)
        return _fernet(info).decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except (InvalidToken, ValueError, TypeError, binascii.Error) as exc:
        raise ValueError("Could not decrypt secret (wrong SECRET_KEY?).") from exc



# The key the categorisation model file is signed with (#1770). A MAC, not an encryption, so the
# derived bytes are the key rather than a Fernet. The rotation tool does not re-sign the model: a
# model signed under the old key is refused and retrained (`categorization_ml`).
ML_MODEL_SIGNATURE_HKDF_INFO = b"balance-ml-model-signature-v1"


def ml_model_signature_key() -> bytes:
    """HMAC-SHA256 key for the categorisation model file, derived from the active ``SECRET_KEY``."""
    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=None,
        info=ML_MODEL_SIGNATURE_HKDF_INFO,
    ).derive(get_settings().SECRET_KEY.encode("utf-8"))



_CHALLENGE_NONCE_HEX = 32  # secrets.token_hex(16)


def credential_stamp(stored: str) -> str:
    """A keyed digest of a stored credential, for a token that a change to it must void (#2015)."""
    key = get_settings().SECRET_KEY.encode("utf-8")
    return hmac.new(key, b"stamp:" + stored.encode("utf-8"), hashlib.sha256).hexdigest()


def sign_login_challenge(user_id: int, stamp: str, ttl_seconds: int = 300) -> str:
    """Sign a short-lived challenge between the password and TOTP step.

    Format: ``base64(uid:expiry:nonce:stamp)`` + ``.`` + ``hex(hmac_sha256)``, stateless. The nonce
    makes each password step's challenge its own (#1778); the stamp is the password hash's
    `credential_stamp`, which a new password and signing out everywhere move.
    """
    expiry = int(_now_ts()) + ttl_seconds
    payload = f"{user_id}:{expiry}:{secrets.token_hex(_CHALLENGE_NONCE_HEX // 2)}:{stamp}"
    body = base64.urlsafe_b64encode(payload.encode("utf-8")).decode("utf-8")
    return f"{body}.{_challenge_sig(body)}"


def verify_login_challenge(token: str) -> tuple[int, str] | None:
    """Validate a challenge; return ``(user_id, stamp)`` or ``None`` if invalid/expired.

    The nonce must have the shape `sign_login_challenge` gives it, so a token of another shape under
    the same key — one without a nonce, or a pending authenticator token — is not a challenge.
    """
    try:
        body, signature = token.split(".", 1)
    except ValueError:
        return None
    if not constant_time_equals(signature, _challenge_sig(body)):
        return None
    try:
        payload = base64.urlsafe_b64decode(body.encode("utf-8")).decode("utf-8")
        uid_str, expiry_str, nonce, stamp = payload.split(":")
        user_id, expiry = int(uid_str), int(expiry_str)
    except (ValueError, UnicodeDecodeError):
        return None
    if len(nonce) != _CHALLENGE_NONCE_HEX or not set(nonce) <= set("0123456789abcdef"):
        return None
    if _now_ts() > expiry:
        return None
    return user_id, stamp


def _challenge_sig(body: str) -> str:
    secret = get_settings().SECRET_KEY.encode("utf-8")
    return hmac.new(secret, body.encode("utf-8"), hashlib.sha256).hexdigest()


def _now_ts() -> float:
    from time import time

    return time()
