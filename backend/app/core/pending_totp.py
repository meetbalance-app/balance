"""A new authenticator secret that is not yet the account's — signed, encrypted, short-lived (#1235).

WHY A TOKEN AND NOT A COLUMN. Re-enrolling two-step verification from Settings has a window
between "here is the new QR" and "the first code from the new app was right", and the old secret
must keep working across it — otherwise a reader who scans, then loses the phone before
confirming, is locked out of an account that used to open. `begin_totp_enrollment` cannot serve
that: it writes the new secret over `totp_secret` at once (it is the fresh-install path, where
there is nothing to lose). A `pending_totp_secret` column would carry the window, at the price of
a migration; the login challenge already shows the other shape — a stateless HMAC token with a
TTL (`security.sign_login_challenge`) — and that is the shape taken here: the pending secret rides
to the browser and back inside a token that is signed with the app's secret key and holds the TOTP
secret ENCRYPTED with the same key that encrypts the stored one. The browser cannot read it, cannot
forge it, and after ten minutes it is worth nothing. Nothing is written until the confirm.
"""

from __future__ import annotations

import base64

from app.core import security

TTL_SECONDS = 600


def sign_pending_totp(
    user_id: int, session_stamp: str, stamp: str, secret: str, ttl_seconds: int = TTL_SECONDS
) -> str:
    """The pending secret, encrypted, with the user, an expiry, the session's and a stamp, signed."""
    expiry = int(security._now_ts()) + ttl_seconds
    payload = f"{user_id}:{expiry}:{session_stamp}:{stamp}:{security.encrypt_secret(secret)}"
    body = base64.urlsafe_b64encode(payload.encode("utf-8")).decode("utf-8")
    return f"{body}.{security._challenge_sig(body)}"


def verify_pending_totp(token: str, *, user_id: int, session_stamp: str, stamp: str) -> str | None:
    """The secret of an unexpired token signed for this user, session and stamp; else ``None``."""
    try:
        body, signature = token.split(".", 1)
    except ValueError:
        return None
    if not security.constant_time_equals(signature, security._challenge_sig(body)):
        return None
    try:
        payload = base64.urlsafe_b64decode(body.encode("utf-8")).decode("utf-8")
        uid_str, expiry_str, token_session, token_stamp, ciphertext = payload.split(":", 4)
        user_ok = int(uid_str) == user_id
        expiry = int(expiry_str)
        secret = security.decrypt_secret(ciphertext)
    except (ValueError, UnicodeDecodeError):
        return None
    if not (
        user_ok
        and security.constant_time_equals(token_session, session_stamp)
        and security.constant_time_equals(token_stamp, stamp)
    ):
        return None
    if security._now_ts() > expiry:
        return None
    return secret
