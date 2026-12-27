from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

# A password's bounds: the floor deliberately strict for a publicly reachable app, the cap every form takes.
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 256


class AuthStatus(BaseModel):
    """Public status used by the frontend routing (login vs. setup vs. app)."""

    setup_complete: bool = Field(..., description="Whether initial single-user setup has been completed.")
    authenticated: bool = Field(..., description="Whether the current request carries a valid session.")
    username: str | None = Field(default=None, description="Username of the authenticated user, if any.")
    totp_enabled: bool = Field(default=False, description="Whether TOTP two-factor authentication is enabled.")
    demo_instance: bool = Field(default=False, description="Whether this instance is running in demo mode.")
    forgot_password_url: str | None = Field(
        default=None,
        description="Where a reader who forgot the password asks for a reset link: a hosted installation's recovery form. None on a self-hosted one.",
    )
    hosted: bool = Field(
        default=False,
        description="Whether this is a hosted installation (BALANCE_DEPLOYMENT=cloud), so the screens before a session name no server steps. Nothing else about the deployment is shown here.",
    )
    setup_token_required: bool = Field(
        default=False,
        description="Whether setup asks for the welcome link's setup token (`X-Setup-Token`): setup is unfinished (no account yet, or one whose 2FA is not confirmed, as after a 2FA reset) and the installation has a setup token, or is a hosted one.",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "setup_complete": True,
                "authenticated": True,
                "username": "alice",
                "totp_enabled": True,
                "demo_instance": False,
                "hosted": False,
                "setup_token_required": False,
            }
        }
    )


class SetupRequest(BaseModel):
    """Initial credentials submitted to begin first-time setup."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "username": "alice",
                "password": "correct horse battery",
            }
        },
    )

    username: str = Field(min_length=3, max_length=64, description="Desired username for the single account.")
    password: str = Field(
        min_length=MIN_PASSWORD_LENGTH,
        max_length=MAX_PASSWORD_LENGTH,
        description="Account password; must meet the minimum length requirement.",
    )


class SetupBeginResponse(BaseModel):
    """TOTP enrollment data; shown once during setup."""

    provisioning_uri: str = Field(..., description="otpauth provisioning URI for the authenticator app.")
    secret: str = Field(..., description="TOTP shared secret for manual entry.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "provisioning_uri": "otpauth://totp/Balance:alice?secret=JBSWY3DPEHPK3PXP&issuer=Balance",
                "secret": "JBSWY3DPEHPK3PXP",
            }
        }
    )


class TotpReenrollBeginRequest(BaseModel):
    """Enrol a new authenticator from the app (#1235): the password, and the current code — or a
    recovery code where the old phone is gone. Nothing is written by this step."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"example": {"current_password": "correct horse battery", "totp_code": "123456"}},
    )

    current_password: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH, description="The user's current password.")
    totp_code: str | None = Field(
        default=None, min_length=6, max_length=8, description="The current code from the old authenticator app."
    )
    recovery_code: str | None = Field(
        default=None, min_length=1, max_length=64, description="A recovery code, in place of the code, when the old phone is gone."
    )


class TotpReenrollBeginResponse(BaseModel):
    """The new secret, shown once: a QR, its text, and the token the confirm step hands back."""

    provisioning_uri: str = Field(..., description="otpauth provisioning URI for the new authenticator app.")
    secret: str = Field(..., description="The new TOTP shared secret for manual entry.")
    token: str = Field(
        ...,
        description=(
            "The pending secret, encrypted and signed by the server, valid for ten minutes. Sent "
            "back with the first code from the new app; nothing is stored until then."
        ),
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "provisioning_uri": "otpauth://totp/Balance:alice?secret=JBSWY3DPEHPK3PXP&issuer=Balance",
                "secret": "JBSWY3DPEHPK3PXP",
                "token": "MTo...==.9f2a…",
            }
        }
    )


class TotpReenrollConfirmRequest(BaseModel):
    """The first code from the new app, with the token the begin step issued."""

    model_config = ConfigDict(
        extra="forbid", json_schema_extra={"example": {"token": "MTo...==.9f2a…", "code": "654321"}}
    )

    token: str = Field(min_length=1, max_length=2048, description="The token from the begin step.")
    code: str = Field(min_length=6, max_length=8, description="The first code from the new authenticator app.")


class SetupConfirmRequest(BaseModel):
    """Final setup submission confirming credentials and a TOTP code."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "username": "alice",
                "password": "correct horse battery",
                "code": "123456",
            }
        },
    )

    username: str = Field(min_length=3, max_length=64, description="Username chosen during setup.")
    password: str = Field(
        min_length=MIN_PASSWORD_LENGTH,
        max_length=MAX_PASSWORD_LENGTH,
        description="Account password; must meet the minimum length requirement.",
    )
    code: str = Field(min_length=6, max_length=10, description="TOTP code confirming the authenticator enrollment.")


class RecoveryCodesStatus(BaseModel):
    """How many single-use recovery codes are still unused (#1068) — a count, never the codes."""

    remaining: int = Field(..., ge=0, description="Recovery codes not yet used.")
    total: int = Field(..., ge=0, description="Recovery codes issued in the current set.")

    model_config = ConfigDict(json_schema_extra={"example": {"remaining": 7, "total": 10}})


class RegenerateRecoveryCodesRequest(BaseModel):
    """Replace the recovery-code set: the password and the current authenticator code, both (#1068).

    The old set stops working the moment the new one is issued; the new codes are returned once,
    like at setup.
    """

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"example": {"current_password": "correct horse battery", "totp_code": "123456"}},
    )

    current_password: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH, description="The user's current password.")
    totp_code: str = Field(min_length=6, max_length=8, description="The current code from the authenticator app.")


class WebAuthnRegisterOptionsRequest(BaseModel):
    """What the reader proves before a new passkey is added (#1353, the owner's ruling).

    A passkey signs in on its own. Adding one needed nothing but a session, so whoever held a
    session — a borrowed laptop, a stolen cookie — could leave a way in behind that outlived it. The
    step-up asks the two factors the reader holds, like new recovery codes do.
    """

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"example": {"current_password": "correct horse battery", "totp_code": "123456"}},
    )

    current_password: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH, description="The user's current password.")
    totp_code: str = Field(min_length=6, max_length=8, description="The current code from the authenticator app.")


class WebAuthnResetCredentialsRequest(BaseModel):
    """What the reader proves before every passkey of the account is deleted (#1583).

    Deleting them all takes the app lock and the passkey sign-in off every device at once. It needed
    nothing but a session, and the app called it by itself whenever a registration failed; it now
    asks the two factors that adding a passkey asks.
    """

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"example": {"current_password": "correct horse battery", "totp_code": "123456"}},
    )

    current_password: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH, description="The user's current password.")
    totp_code: str = Field(min_length=6, max_length=8, description="The current code from the authenticator app.")


class StepUpRequest(BaseModel):
    """The two factors asked before deleting one passkey or signing out everywhere (#1759).

    The step-up that adding a passkey asks: the password and the current authenticator code, the
    code accepted once.
    """

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"example": {"current_password": "correct horse battery", "totp_code": "123456"}},
    )

    current_password: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH, description="The user's current password.")
    totp_code: str = Field(min_length=6, max_length=8, description="The current code from the authenticator app.")


class RecoveryCodesResponse(BaseModel):
    """One-time recovery codes generated for the account."""

    recovery_codes: list[str] = Field(..., description="List of single-use recovery codes.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "recovery_codes": ["ABCD-1234", "EFGH-5678", "IJKL-9012"],
            }
        }
    )


class SetupConfirmResponse(RecoveryCodesResponse):
    """The recovery codes, and the backups' recovery key when setup made one (#2081); each once."""

    recovery_key: str | None = Field(
        None,
        description=(
            "The recovery key that opens the encrypted backups, in groups of four letters and digits. "
            "Made here when the installation has none yet and shown this once; the server keeps only "
            "its public half. Null when one exists already (a setup after a 2FA reset)."
        ),
    )


class LoginRequest(BaseModel):
    """Username and password submitted to begin the login flow."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "username": "alice",
                "password": "correct horse battery",
            }
        },
    )

    username: str = Field(min_length=1, max_length=64, description="Username to log in with.")
    password: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH, description="Account password.")


class LoginChallengeResponse(BaseModel):
    """Intermediate step: password accepted, two-factor authentication required."""

    challenge: str = Field(..., description="Opaque challenge token to be returned with the TOTP code.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "challenge": "ch_8f2a1c9e4b6d",
            }
        }
    )


class TotpVerifyRequest(BaseModel):
    """Second login step verifying a TOTP code or a recovery code against a challenge."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "challenge": "ch_8f2a1c9e4b6d",
                "code": "123456",
                "recovery_code": None,
            }
        },
    )

    challenge: str = Field(min_length=1, description="Challenge token issued by the password login step.")
    code: str | None = Field(default=None, max_length=10, description="TOTP code from the authenticator app.")
    recovery_code: str | None = Field(default=None, max_length=32, description="Single-use recovery code, used instead of a TOTP code.")


class MeResponse(BaseModel):
    """Profile information for the currently authenticated user."""

    username: str = Field(..., description="Username of the authenticated user.")
    totp_enabled: bool = Field(..., description="Whether TOTP two-factor authentication is enabled.")
    csrf_token: str = Field(..., description="CSRF token to include on unsafe requests for this session.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "username": "alice",
                "totp_enabled": True,
                "csrf_token": "csrf_3d9f1b7c2a",
            }
        }
    )


class ChangePasswordRequest(BaseModel):
    """Request to change the account password, behind the password and the current code (#2014)."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "current_password": "correct horse battery",
                "totp_code": "123456",
                "new_password": "tr0ub4dor and more",
            }
        },
    )

    current_password: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH, description="The user's current password.")
    totp_code: str = Field(min_length=6, max_length=8, description="The current code from the authenticator app.")
    new_password: str = Field(
        min_length=MIN_PASSWORD_LENGTH,
        max_length=MAX_PASSWORD_LENGTH,
        description="The new password; must meet the minimum length requirement.",
    )


class WebAuthnCeremonyOptionsResponse(BaseModel):
    """Server-generated options for a WebAuthn registration or authentication ceremony."""

    challenge_id: str = Field(..., description="Identifier correlating the ceremony with its server-side challenge.")
    options: dict[str, Any] = Field(..., description="WebAuthn options object passed to the browser API.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "challenge_id": "wa_5c1e2f8a",
                "options": {"challenge": "base64url-encoded-bytes", "rpId": "balance.example.com"},
            }
        }
    )


class WebAuthnRegistrationVerifyRequest(BaseModel):
    """Request to verify a WebAuthn registration ceremony result."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "challenge_id": "wa_5c1e2f8a",
                "credential": {"id": "credential-id", "type": "public-key"},
            }
        },
    )

    challenge_id: str = Field(min_length=1, max_length=64, description="Identifier of the registration challenge.")
    credential: dict[str, Any] = Field(..., description="WebAuthn credential object returned by the browser.")


class WebAuthnAuthenticationOptionsRequest(BaseModel):
    """Request to begin a WebAuthn authentication ceremony, optionally scoped to a credential."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "credential_id": "credential-id",
            }
        },
    )

    credential_id: str | None = Field(default=None, max_length=512, description="Optional credential to authenticate with.")


class WebAuthnAuthenticationVerifyRequest(BaseModel):
    """Request to verify a WebAuthn authentication ceremony result."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "challenge_id": "wa_5c1e2f8a",
                "credential": {"id": "credential-id", "type": "public-key"},
            }
        },
    )

    challenge_id: str = Field(min_length=1, max_length=64, description="Identifier of the authentication challenge.")
    credential: dict[str, Any] = Field(..., description="WebAuthn credential object returned by the browser.")


class WebAuthnVerifyResponse(BaseModel):
    """Result of verifying a WebAuthn ceremony."""

    verified: bool = Field(..., description="Whether the WebAuthn ceremony was successfully verified.")
    credential_id: str = Field(..., description="Identifier of the credential involved in the ceremony.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "verified": True,
                "credential_id": "credential-id",
            }
        }
    )


class WebAuthnCredentialRead(BaseModel):
    """One registered passkey, as the settings list shows it (#1084).

    No name column: the owner's decision of 20 September 2026 (B) -- the list carries what the
    model already holds, so nothing had to migrate. The browser tells a passkey from its own by
    `credential_id`, which is what `app-lock.ts` stores when the lock is switched on there.
    """

    id: int = Field(..., description="Row id; what DELETE /webauthn/credentials/{id} takes.")
    credential_id: str = Field(
        ...,
        description=(
            "The authenticator's credential id, base64url. The browser that registered this "
            "passkey holds the same value in its app-lock state, so the list can mark 'this device'."
        ),
    )
    device_type: str | None = Field(
        default=None,
        description=(
            "'single_device' or 'multi_device' as the authenticator reported it at registration "
            "(a synced passkey is multi-device); null when it said nothing."
        ),
    )
    backed_up: bool = Field(
        default=False, description="Whether the authenticator reported the credential as backed up (synced)."
    )
    transports: list[str] = Field(
        default_factory=list,
        description="Transports the authenticator advertised (internal, hybrid, usb, ...), sorted; empty when unknown.",
    )
    created_at: datetime = Field(..., description="When this passkey was registered.")
    last_used_at: datetime | None = Field(
        default=None, description="When it last unlocked the app; null until its first use."
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": 3,
                "credential_id": "Zm9vYmFy",
                "device_type": "multi_device",
                "backed_up": True,
                "transports": ["hybrid", "internal"],
                "created_at": "2026-09-01T09:12:00",
                "last_used_at": "2026-09-21T07:40:00",
            }
        }
    )


class AuthSessionRead(BaseModel):
    """One signed-in device, as Settings → Devices and sessions lists it (#1087).

    `AuthSession` already carries everything a row needs, so nothing migrated. Never the token
    hash or the CSRF token: what the screen needs is which device, since when, seen when.
    """

    id: int = Field(..., description="Row id; what DELETE /sessions/{id} takes.")
    device: str | None = Field(
        default=None,
        description=(
            "The device as its user agent names it -- 'Safari on iPhone', 'Chrome on Windows' -- "
            "read by `session_device.describe_user_agent`; null when the string says nothing "
            "that reading understands (a script, an empty header)."
        ),
    )
    user_agent: str | None = Field(
        default=None, description="The raw User-Agent the session signed in with, for the row's title."
    )
    ip_address: str | None = Field(default=None, description="The client address at sign-in.")
    created_at: datetime = Field(..., description="When this device signed in.")
    last_seen_at: datetime = Field(..., description="When it last made a request.")
    current: bool = Field(
        ..., description="True for the session making this request -- the row that reads 'this device'."
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": 12,
                "device": "Safari on iPhone",
                "user_agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 19_0 like Mac OS X) … Safari/604.1",
                "ip_address": "203.0.113.42",
                "created_at": "2026-09-18T21:04:00",
                "last_seen_at": "2026-09-21T07:40:00",
                "current": False,
            }
        }
    )


class PasswordResetCheckRequest(BaseModel):
    """A reset link's token, to learn what the reset will ask before the reader types anything."""

    model_config = ConfigDict(extra="forbid", json_schema_extra={"example": {"token": "q3Zt..."}})

    token: str = Field(min_length=1, max_length=128, description="The token from the reset link's fragment.")


class PasswordResetCheckResponse(BaseModel):
    """What a live reset link resets, and whether it asks the second factor."""

    scope: str = Field(..., description="`password` (a new password) or `full` (a new password and 2FA set up again).")
    needs_second_factor: bool = Field(..., description="Whether the reset asks an authenticator code or a recovery code.")

    model_config = ConfigDict(json_schema_extra={"example": {"scope": "password", "needs_second_factor": True}})


class PasswordResetRequest(BaseModel):
    """A new password from a one-time reset link, with the second factor when the link asks it."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "token": "q3Zt...",
                "new_password": "tr0ub4dor and more",
                "totp_code": "123456",
                "recovery_code": None,
            }
        },
    )

    token: str = Field(min_length=1, max_length=128, description="The token from the reset link's fragment.")
    new_password: str = Field(
        min_length=MIN_PASSWORD_LENGTH,
        max_length=MAX_PASSWORD_LENGTH,
        description="The new password; the app's password rule applies.",
    )
    totp_code: str | None = Field(default=None, max_length=10, description="The current code from the authenticator app.")
    recovery_code: str | None = Field(default=None, max_length=32, description="An unused recovery code, instead of a code.")
