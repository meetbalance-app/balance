from __future__ import annotations

import time
from datetime import UTC, datetime

import pyotp
import pytest
import time_machine

from app.core import security


def test_password_hash_and_verify() -> None:
    hashed = security.hash_password("correct horse battery staple")
    assert hashed != "correct horse battery staple"
    assert security.verify_password(hashed, "correct horse battery staple")
    assert not security.verify_password(hashed, "wrong password")


def test_verify_password_handles_corrupt_hash() -> None:
    assert not security.verify_password("not-a-valid-hash", "whatever")


def test_session_token_roundtrip() -> None:
    raw, token_hash = security.generate_session_token()
    assert raw
    assert token_hash == security.hash_session_token(raw)
    assert len(token_hash) == 64
    # Different tokens → different hashes.
    raw2, hash2 = security.generate_session_token()
    assert raw != raw2
    assert token_hash != hash2


def test_totp_generate_and_verify() -> None:
    secret = security.generate_totp_secret()
    code = pyotp.TOTP(secret).now()
    # The one check the app uses: it returns the code's time step, which the caller spends (#1379).
    assert security.verify_totp_step(secret, code) is not None
    assert security.verify_totp_step(secret, "abc") is None


@time_machine.travel(datetime(2026, 9, 26, 10, 0, 5, tzinfo=UTC), tick=False)
def test_totp_window_is_one_step_either_side() -> None:
    """A code two steps away is refused: only the window's inside was measured, so a wider window
    passed (#2013)."""
    secret = "JBSWY3DPEHPK3PXP"
    totp = pyotp.TOTP(secret)
    step = int(time.time()) // 30
    for offset in (-1, 0, 1):
        assert security.verify_totp_step(secret, totp.generate_otp(step + offset)) == step + offset
    for offset in (-2, 2):
        assert security.verify_totp_step(secret, totp.generate_otp(step + offset)) is None, offset


def test_totp_provisioning_uri() -> None:
    secret = security.generate_totp_secret()
    uri = security.totp_provisioning_uri(secret, "balance-user", "Balance")
    assert uri.startswith("otpauth://totp/")
    assert "issuer=Balance" in uri
    assert secret in uri


def test_recovery_codes_generation_and_verify() -> None:
    codes = security.generate_recovery_codes(8)
    assert len(codes) == 8
    assert len({*codes}) == 8  # uniek
    hashed = security.hash_recovery_code(codes[0])
    assert security.verify_recovery_code(hashed, codes[0])
    # Insensitive to case and spaces thanks to normalisation.
    assert security.verify_recovery_code(hashed, f"  {codes[0].upper()} ")
    assert not security.verify_recovery_code(hashed, codes[1])


def test_secret_encryption_roundtrip() -> None:
    secret = security.generate_totp_secret()
    ciphertext = security.encrypt_secret(secret)
    assert ciphertext != secret
    assert security.decrypt_secret(ciphertext) == secret


def test_constant_time_equals() -> None:
    assert security.constant_time_equals("abc", "abc")
    assert not security.constant_time_equals("abc", "abd")


def test_constant_time_equals_refuses_what_is_not_ascii_rather_than_raising() -> None:
    # compare_digest raises TypeError on a str that is not ASCII, and every caller compares
    # something a request sent: a 500 where a refusal belongs (#1379).
    assert not security.constant_time_equals("\xe9", "e")
    assert security.constant_time_equals("t\xf6ken", "t\xf6ken")
    assert not security.constant_time_equals("\ud800", "x")


def test_decrypt_secret_rejects_tampered_ciphertext() -> None:
    ciphertext = security.encrypt_secret("hello")
    with pytest.raises(ValueError):
        security.decrypt_secret(ciphertext + "tampered")
