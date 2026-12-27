from __future__ import annotations

"""Authentication models: user, sessions and login audit.

Single-user setup: there is at most one row in ``auth_users``. Sessions are
server-side (opaque token hash + absolute/idle timeout) so they can be revoked.
``login_audit`` records login attempts for forensic analysis.
"""

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin

if TYPE_CHECKING:
    pass


class AuthUser(Base, TimestampMixin):
    """The (single) application user with password + mandatory TOTP 2FA."""

    __tablename__ = "auth_users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)

    # TOTP secret (Fernet-encrypted at rest). Empty until 2FA enrollment is complete.
    totp_secret: Mapped[str | None] = mapped_column(Text, nullable=True)
    totp_enabled: Mapped[bool] = mapped_column(nullable=False, default=False)
    # Last consumed TOTP time-step — a code may be used only once (replay protection).
    last_totp_step: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)

    # Brute-force protection per account.
    failed_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    sessions: Mapped[list[AuthSession]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
    )
    recovery_codes: Mapped[list[RecoveryCode]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
    )
    webauthn_credentials: Mapped[list[AuthWebAuthnCredential]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
    )
    webauthn_challenges: Mapped[list[AuthWebAuthnChallenge]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
    )


class AuthSession(Base):
    """Server-side session. Only the hash of the token is stored."""

    __tablename__ = "auth_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("auth_users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    # Absolute expiry (hard) and idle expiry (slides on activity).
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    idle_expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    # CSRF token for double-submit; not secret but per-session.
    csrf_token: Mapped[str] = mapped_column(String(64), nullable=False)

    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)

    user: Mapped[AuthUser] = relationship(back_populates="sessions")


class RecoveryCode(Base):
    """One-time 2FA recovery code (Argon2-hashed)."""

    __tablename__ = "auth_recovery_codes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("auth_users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    code_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    user: Mapped[AuthUser] = relationship(back_populates="recovery_codes")


class AuthWebAuthnCredential(Base, TimestampMixin):
    """Persisted passkey credential for server-side WebAuthn verification."""

    __tablename__ = "auth_webauthn_credentials"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("auth_users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    credential_id: Mapped[str] = mapped_column(String(512), nullable=False, unique=True)
    credential_public_key: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    sign_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    transports: Mapped[str | None] = mapped_column(String(255), nullable=True)
    device_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    backed_up: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    user: Mapped[AuthUser] = relationship(back_populates="webauthn_credentials")


class AuthWebAuthnChallenge(Base):
    """One-time challenge for registration/authentication ceremonies."""

    __tablename__ = "auth_webauthn_challenges"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("auth_users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    ceremony_type: Mapped[str] = mapped_column(String(20), nullable=False)
    challenge: Mapped[str] = mapped_column(String(255), nullable=False)
    rp_id: Mapped[str] = mapped_column(String(255), nullable=False)
    origin: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)

    user: Mapped[AuthUser] = relationship(back_populates="webauthn_challenges")

    __table_args__ = (
        CheckConstraint(
            "ceremony_type IN ('registration','authentication')",
            name="ck_auth_webauthn_challenges_type",
        ),
    )


class LoginAudit(Base):
    """Audit record of a login attempt (success or failure)."""

    __tablename__ = "login_audit"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str | None] = mapped_column(String(64), nullable=True)
    event: Mapped[str] = mapped_column(String(40), nullable=False)
    success: Mapped[bool] = mapped_column(nullable=False, default=False)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)


class PasswordResetToken(Base):
    """A one-time password-reset link's token. Only the sha256 of the token is stored.

    Issued on the host by ``scripts.password_reset_token`` (on Balance Cloud the billing service
    runs it and mails the link; the app knows no address). ``scope`` is ``password`` (a new
    password, the second factor still asked) or ``full`` (lost 2FA too: a new password and the 2FA
    reset of ``scripts.reset_2fa``). ``ended_at`` is set when the token is spent, replaced by a
    newer one or revoked, and ``spent_at`` only when it was spent (a spent ``full`` token opens the
    setup it leaves for an hour from the spend or its last setup step, #2628); ``failures`` counts wrong second factors, and a token at the limit is
    dead. A new token deletes the rows that can no longer be spent, so the table holds two at most.
    """

    __tablename__ = "auth_password_reset_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    scope: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Set only by a successful reset; each setup step the spent `full` token passes moves it (#2628).
    spent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    __table_args__ = (
        CheckConstraint(
            "scope IN ('password','full')", name="ck_auth_password_reset_tokens_scope"
        ),
    )
