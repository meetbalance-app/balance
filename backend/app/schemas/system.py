from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.base_currency import BASE_CURRENCY_DESCRIPTION
from app.schemas.money import AmountNumber, MoneyNumber


class SystemConfigRead(BaseModel):
    """Status of runtime settings for the Settings screen."""

    enable_banking_app_id: str = Field(..., description="Enable Banking application ID (masked if set).")
    enable_banking_app_id_set: bool = Field(..., description="Whether the Enable Banking app ID is configured.")
    enable_banking_redirect_url: str = Field(..., description="Whitelisted Enable Banking OAuth redirect URL.")
    enable_banking_cert_uploaded: bool = Field(..., description="Whether the Enable Banking certificate is uploaded.")
    enable_banking_cert_path: str = Field(..., description="Filesystem path to the Enable Banking certificate.")
    # DEFAULTED, so a read that does not compute them (the plain view after a cert upload) still
    # validates — a read model narrower than its writers is a 500 on the whole answer (#631).
    enable_banking_redirect_url_editable: bool = Field(
        default=True,
        description="False on a cloud tenant (BALANCE_DEPLOYMENT=cloud), where the hosting side fixes the redirect URL and PUT refuses it.",
    )
    fixed_settings: list[str] = Field(
        default_factory=list,
        description="The settings a cloud tenant's hosting side fixes (BALANCE_FIXED_SETTINGS), by their field names here: drawn read-only, and PUT refuses them with 403. Empty on a self-hosted installation.",
    )
    enable_banking_redirect_url_is_default: bool = Field(
        default=False,
        description="True while the redirect URL is still the compiled-in localhost default, i.e. nobody has set one.",
    )
    enable_banking_installation_origin: str = Field(
        default="",
        description="Scheme and host this request reached the install on, for the screen to propose as the redirect address. Empty when unknown.",
    )
    sync_interval_hours: int = Field(..., description="Interval in hours between scheduled syncs.")
    transaction_history_mode: str = Field(..., description="Mode controlling how much transaction history to fetch.")
    transaction_history_days: int = Field(..., description="Number of days of transaction history to fetch.")
    transaction_sync_overlap_days: int = Field(..., description="Overlap window in days applied on each sync.")
    transfer_match_window_days: int = Field(..., description="Window in days used to match internal transfers.")
    salary_cycle_enabled: bool = Field(..., description="Whether the salary cycle (financial month) feature is enabled.")
    salary_day_auto: bool = Field(..., description="Whether the salary day is auto-detected from history (True) or pinned manually (False).")
    salary_day: int = Field(..., description="Day of the month used as the salary anchor (fallback / manual value).")
    salary_detect_window_days: int = Field(..., description="Window in days used to detect the salary transaction.")
    forecast_income_category_ids: str = Field(
        default="",
        description="Comma-separated category IDs treated as income for forecasting.",
    )
    low_balance_auto: bool = Field(
        default=True,
        description=(
            "Whether the low-balance alert derives its own threshold per account when no explicit "
            "one is set. The designer's panel 14 gives it a control; before this it was a key only "
            "the .env could reach, and the screen offered an amount with no way to say 'work it "
            "out yourself'."
        ),
    )
    forecast_income_auto: bool = Field(
        default=True,
        description=(
            "Whether recurring income categories are detected automatically when no explicit "
            "selection is stored."
        ),
    )
    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    low_balance_threshold: MoneyNumber | None = Field(
        ..., description="Default balance threshold for low-balance alerts, in `base_currency`. Null when the setting is no number."
    )
    fx_auto_refresh: bool = Field(..., description="Whether exchange rates are refreshed automatically.")
    demo_mode: bool = Field(..., description="Whether the synthetic demo overlay is enabled.")
    environment: str = Field(..., description="Runtime environment (development or production).")
    api_token_set: bool = Field(..., description="Whether the machine API token is configured.")
    cors_origins: list[str] = Field(..., description="Allowed CORS origins.")
    # THE PROXY TRUST LIST, AS BOTH READERS SEE IT (#1116 follow-up). `trusted_proxy_ips` is the
    # backend's value; `trusted_proxy_ips_proxy` is what the frontend proxy in front of this
    # request currently trusts, read from the header it puts on every request it forwards, so a
    # save that reached one reader and not the other is visible here rather than assumed.
    trusted_proxy_ips: str = Field(
        default="127.0.0.1,::1",
        description="Peers believed about the visitor (X-Forwarded-*): comma-separated addresses and CIDRs; the two loopback entries are always present.",
    )
    trusted_proxy_ips_editable: bool = Field(
        default=True,
        description="Whether this instance lets the operator change the list here (OPERATOR_ACTIONS); false where it is provisioned.",
    )
    # Where this instance runs (#2208): `cloud` hides the operator's tools on the System page.
    deployment: Literal["selfhost", "cloud"] = Field(
        default="selfhost",
        description="BALANCE_DEPLOYMENT: `selfhost`, or `cloud` for a Balance Cloud tenant, where the host-reaching routes answer 403.",
    )
    trusted_proxy_ips_proxy: str | None = Field(
        default=None,
        description="The list the bundled frontend proxy is applying right now, or null when the request did not come through it.",
    )
    trusted_proxy_ips_in_sync: bool | None = Field(
        default=None,
        description="Whether the frontend proxy's list equals the backend's; null when the proxy's value is unknown.",
    )
    # WHAT A NEW APP-ID LEAVES BEHIND (#1104): set on the answer to a save that carried an app-id,
    # null on every other read. Whether Enable Banking still honours those sessions under the new
    # key is its answer to give; the count is what the screen can say today.
    enable_banking_sessions_under_previous_app_id: int | None = Field(
        default=None,
        description="After a save that carried an app-id: how many open bank sessions were made under another app-id than the one saved. Null on every other read.",
    )
    ml_auto_retrain: bool = Field(default=True, description="Whether the ML categorizer retrains automatically.")
    category_proposals_enabled: bool = Field(
        default=False,
        description="Whether an external model may propose categories (opt-in; one line per counterparty, names coded, no amounts).",
    )
    smtp_host: str = Field(default="", description="SMTP server host for email alerts.")
    smtp_port: int = Field(default=587, description="SMTP server port for email alerts.")
    smtp_user: str = Field(default="", description="SMTP username for email alerts.")
    smtp_from: str = Field(default="", description="Sender address used for email alerts.")
    alert_email_to: str = Field(default="", description="Recipient address for email alerts.")
    alert_email_enabled: bool = Field(default=True, description="Whether email alerts are enabled.")
    assistant_provider: str = Field(default="", description="LLM provider for the assistant: empty (local only), anthropic, openai, or ollama (on-box).")
    assistant_api_key_anthropic_set: bool = Field(default=False, description="Whether an Anthropic API key is configured for the assistant.")
    assistant_api_key_openai_set: bool = Field(default=False, description="Whether an OpenAI API key is configured for the assistant.")
    assistant_ollama_url: str = Field(default="", description="Base URL of the on-box Ollama server (used only when provider is ollama).")
    assistant_model: str = Field(default="", description="Optional model override for the assistant LLM provider; required for ollama (the pulled model name).")
    assistant_share_transactions: bool = Field(default=True, description="Whether the copilot may send individual transaction rows to the LLM provider.")
    assistant_insights: bool = Field(default=False, description="Insights with AI: whether the Insights page offers the copilot's explanation under a finding; it also needs an enabled provider.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "enable_banking_app_id": "********",
                "enable_banking_app_id_set": True,
                "enable_banking_redirect_url": "https://balance.example.com/api/v1/sync/callback",
                "enable_banking_cert_uploaded": True,
                "enable_banking_cert_path": "/opt/balance/backend/data/eb_cert.pem",
                "enable_banking_redirect_url_is_default": False,
                "enable_banking_installation_origin": "https://balance.example.com",
                "sync_interval_hours": 12,
                "transaction_history_mode": "auto",
                "transaction_history_days": 365,
                "transaction_sync_overlap_days": 7,
                "transfer_match_window_days": 3,
                "salary_cycle_enabled": False,
                "salary_day_auto": True,
                "salary_day": 25,
                "salary_detect_window_days": 5,
                "forecast_income_category_ids": "cat_salary,cat_benefits",
                "forecast_income_auto": True,
                "base_currency": "USD",
                "low_balance_threshold": 100.0,
                "fx_auto_refresh": True,
                "demo_mode": False,
                "environment": "production",
                "api_token_set": True,
                "cors_origins": ["https://balance.example.com"],
                "ml_auto_retrain": True,
                "smtp_host": "smtp.example.com",
                "smtp_port": 587,
                "smtp_user": "alerts@example.com",
                "smtp_from": "alerts@example.com",
                "alert_email_to": "user@example.com",
                "alert_email_enabled": True,
                "assistant_provider": "ollama",
                "assistant_ollama_url": "http://localhost:11434",
                "assistant_model": "llama3.1",
            }
        }
    )


class SystemConfigUpdate(BaseModel):
    """Partial update of runtime settings written to the .env file."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "enable_banking_app_id": "00000000-0000-0000-0000-000000000000",
                "enable_banking_redirect_url": "https://balance.example.com/api/v1/sync/callback",
                "sync_interval_hours": 12,
                "transaction_history_mode": "auto",
                "transaction_history_days": 365,
                "transaction_sync_overlap_days": 7,
                "transfer_match_window_days": 3,
                "salary_cycle_enabled": False,
                "salary_day_auto": True,
                "salary_day": 25,
                "salary_detect_window_days": 5,
                "forecast_income_category_ids": "cat_salary,cat_benefits",
                "forecast_income_auto": True,
                "low_balance_threshold": 100.0,
                "fx_auto_refresh": True,
                "demo_mode": False,
                "ml_auto_retrain": True,
                "smtp_host": "smtp.example.com",
                "smtp_port": 587,
                "smtp_user": "alerts@example.com",
                "smtp_pass": "secret",
                "smtp_from": "alerts@example.com",
                "alert_email_to": "user@example.com",
                "alert_email_enabled": True,
            }
        },
    )

    enable_banking_app_id: str | None = Field(
        default=None,
        min_length=8,
        max_length=128,
        description="Enable Banking application ID.",
    )
    enable_banking_redirect_url: str | None = Field(
        default=None,
        min_length=1,
        max_length=512,
        description="Whitelisted Enable Banking OAuth redirect URL.",
    )
    sync_interval_hours: int | None = Field(
        default=None,
        ge=1,
        le=168,
        description="Interval in hours between scheduled syncs.",
    )
    transaction_history_mode: str | None = Field(
        default=None,
        pattern=r"^(auto|ytd|12m|24m|custom)$",
        description="Mode controlling how much transaction history to fetch.",
    )
    transaction_history_days: int | None = Field(
        default=None,
        ge=30,
        le=3650,
        description="Number of days of transaction history to fetch.",
    )
    transaction_sync_overlap_days: int | None = Field(
        default=None,
        ge=0,
        le=60,
        description="Overlap window in days applied on each sync.",
    )
    transfer_match_window_days: int | None = Field(
        default=None,
        ge=0,
        le=7,
        description="Window in days used to match internal transfers.",
    )
    salary_cycle_enabled: bool | None = Field(
        default=None,
        description="Whether the salary cycle (financial month) feature is enabled.",
    )
    salary_day_auto: bool | None = Field(
        default=None,
        description="Whether the salary day is auto-detected from history (True) or pinned manually (False).",
    )
    salary_day: int | None = Field(
        default=None,
        ge=1,
        le=31,
        description="Day of the month used as the salary anchor (fallback / manual value).",
    )
    salary_detect_window_days: int | None = Field(
        default=None,
        ge=0,
        le=15,
        description="Window in days used to detect the salary transaction.",
    )
    forecast_income_category_ids: str | None = Field(
        default=None,
        max_length=2048,
        description="Comma-separated category IDs treated as income for forecasting.",
    )
    low_balance_auto: bool | None = Field(
        default=None,
        description="Whether the low-balance alert derives its own threshold per account.",
    )
    forecast_income_auto: bool | None = Field(
        default=None,
        description=(
            "Whether recurring income categories are detected automatically when no explicit "
            "selection is stored."
        ),
    )
    low_balance_threshold: AmountNumber | None = Field(
        default=None,
        ge=0,
        le=1_000_000,
        description="Default balance threshold for low-balance alerts.",
    )
    fx_auto_refresh: bool | None = Field(
        default=None,
        description="Whether exchange rates are refreshed automatically.",
    )
    demo_mode: bool | None = Field(default=None, description="Whether the synthetic demo overlay is enabled.")
    trusted_proxy_ips: str | None = Field(
        default=None,
        description="Peers believed about the visitor: comma-separated addresses and CIDRs. Saved normalised — loopback first, always; a range of every address or one containing your own address is refused.",
    )
    ml_auto_retrain: bool | None = Field(
        default=None,
        description="Whether the ML categorizer retrains automatically.",
    )
    category_proposals_enabled: bool | None = Field(
        default=None,
        description="Whether an external model may propose categories (opt-in; one line per counterparty, names coded, no amounts).",
    )
    smtp_host: str | None = Field(default=None, max_length=253, description="SMTP server host for email alerts.")
    smtp_port: int | None = Field(default=None, ge=1, le=65535, description="SMTP server port for email alerts.")
    smtp_user: str | None = Field(default=None, max_length=256, description="SMTP username for email alerts.")
    smtp_pass: str | None = Field(default=None, max_length=256, description="SMTP password for email alerts.")
    smtp_from: str | None = Field(default=None, max_length=256, description="Sender address used for email alerts.")
    alert_email_to: str | None = Field(default=None, max_length=256, description="Recipient address for email alerts.")
    alert_email_enabled: bool | None = Field(default=None, description="Whether email alerts are enabled.")
    assistant_provider: str | None = Field(
        default=None, max_length=32, description="LLM provider: empty (local only), anthropic, openai, or ollama (on-box)."
    )
    assistant_api_key_anthropic: str | None = Field(
        default=None, max_length=512, description="Anthropic API key for the assistant (write-only)."
    )
    assistant_api_key_openai: str | None = Field(
        default=None, max_length=512, description="OpenAI API key for the assistant (write-only)."
    )
    assistant_ollama_url: str | None = Field(
        default=None, max_length=256, description="Base URL of the on-box Ollama server (used only when provider is ollama)."
    )
    assistant_model: str | None = Field(
        default=None, max_length=128, description="Optional model override for the assistant LLM provider; required for ollama."
    )
    assistant_share_transactions: bool | None = Field(
        default=None, description="Whether the copilot may send individual transaction rows to the LLM provider."
    )
    assistant_insights: bool | None = Field(
        default=None,
        description="Insights with AI: whether the Insights page offers the copilot's explanation under a finding; it also needs an enabled provider.",
    )


class SystemVersion(BaseModel):
    """Runtime version and environment information for the system."""

    app_version: str = Field(..., description="Displayed application version.")
    environment: str = Field(..., description="Runtime environment (development or production).")
    python_version: str = Field(..., description="Python interpreter version.")
    alembic_head: str | None = Field(..., description="Current Alembic migration revision, if available.")
    db_size_bytes: int = Field(..., description="Size of the database file in bytes.")
    db_path: str = Field(..., description="Filesystem path to the database file.")
    uptime_seconds: float = Field(..., description="Process uptime in seconds.")
    merchant_count: int = Field(default=0, description="Number of known merchants.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "app_version": "0.1.88+1a92fc7d",
                "environment": "production",
                "python_version": "3.13.0",
                "alembic_head": "048",
                "db_size_bytes": 10485760,
                "db_path": "/opt/balance/backend/data/balance.db",
                "uptime_seconds": 3600.0,
                "merchant_count": 1200,
            }
        }
    )


class IntegrationItem(BaseModel):
    """One external service Balance may contact at runtime."""

    key: str = Field(..., description="Stable identifier of the integration.")
    name: str = Field(..., description="Human-readable service name.")
    category: str = Field(
        ...,
        description="Grouping: banking, fx, investments, crypto, ai, notifications, enrichment, system.",
    )
    hosts: list[str] = Field(..., description="External host(s) contacted for this integration.")
    purpose: str = Field(..., description="What the service is used for.")
    data_sent: str = Field(..., description="What data leaves the host for this call.")
    auth: str = Field(..., description="Auth method: none, api_key, jwt, vapid, or user_configured.")
    optional: bool = Field(..., description="Whether the integration is optional (vs core to the app).")
    trigger: str = Field(..., description="When the call is made.")
    # Her 106: the settings screen gives a service its four-line block only when something of the
    # owner's own data goes out, so the catalog carries that fact rather than the per-install status.
    sends_your_data: bool = Field(
        ..., description="Whether anything of the owner's own data leaves this box for this call."
    )
    docs_url: str = Field(default="", description="Documentation or provider URL, if any.")
    alternatives: list[str] = Field(
        default_factory=list, description="Possible alternative providers, if any."
    )
    status: str = Field(
        ...,
        description="Per-install status: in_use (configured/has data), failing (on, and its last run "
        "failed), available, or off.",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "key": "coingecko",
                "name": "CoinGecko",
                "category": "crypto",
                "hosts": ["api.coingecko.com"],
                "purpose": "Crypto market prices (e.g. BTC, ETH) for valuation.",
                "data_sent": "Coin identifiers only.",
                "auth": "none",
                "optional": True,
                "trigger": "Crypto sync — only when you have a crypto wallet.",
                "sends_your_data": True,
                "docs_url": "",
                "alternatives": [],
                "status": "off",
            }
        }
    )


class IntegrationCatalog(BaseModel):
    """The full list of external services Balance may call, with per-install status."""

    items: list[IntegrationItem] = Field(
        ..., description="Every external integration with its purpose, data sent, auth, and status."
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "items": [
                    {
                        "key": "enable_banking",
                        "name": "Enable Banking",
                        "category": "banking",
                        "hosts": ["api.enablebanking.com"],
                        "purpose": "Syncs bank accounts and transactions over PSD2 (AIS).",
                        "data_sent": "OAuth consent + account/transaction reads. No payments.",
                        "auth": "jwt",
                        "optional": False,
                        "trigger": "Bank sync every 6 h + on-demand connect/sync.",
                        "sends_your_data": True,
                        "docs_url": "https://enablebanking.com",
                        "alternatives": [],
                        "status": "in_use",
                    }
                ]
            }
        }
    )


class OcrRuntimeDependencyStatus(BaseModel):
    """Availability status of a single OCR runtime dependency."""

    available: bool = Field(..., description="Whether the dependency is available.")
    path: str | None = Field(default=None, description="Resolved path to the dependency binary.")
    version: str | None = Field(default=None, description="Detected version of the dependency.")
    error: str | None = Field(default=None, description="Error message if detection failed.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "available": True,
                "path": "/usr/bin/tesseract",
                "version": "5.3.0",
                "error": None,
            }
        }
    )


class OcrRuntimeHealth(BaseModel):
    """Overall health of the OCR/PDF runtime dependencies."""

    ready: bool = Field(..., description="Whether all required OCR dependencies are present.")
    missing: list[str] = Field(..., description="Names of missing dependencies.")
    checks: dict[str, OcrRuntimeDependencyStatus] = Field(..., description="Per-dependency availability status.")
    recommended_install_command: str = Field(..., description="Command to install the missing dependencies.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "ready": False,
                "missing": ["tesseract"],
                "checks": {
                    "tesseract": {
                        "available": False,
                        "path": None,
                        "version": None,
                        "error": "not found",
                    }
                },
                "recommended_install_command": "make setup-system-deps",
            }
        }
    )


class SystemRestartResponse(BaseModel):
    """Response for a service restart request."""

    accepted: bool = Field(..., description="Whether the restart request was accepted.")
    detail: str = Field(..., description="Human-readable detail about the request outcome.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "accepted": True,
                "detail": "Restart scheduled.",
            }
        }
    )


class SystemRestoreResponse(BaseModel):
    """Response for a database restore request."""

    accepted: bool = Field(..., description="Whether the restore request was accepted.")
    detail: str = Field(..., description="Human-readable detail about the request outcome.")
    pre_restore_backup: str = Field(..., description="Path to the backup taken before restoring.")
    restored_version: str | None = Field(..., description="Alembic version of the restored database, if known.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "accepted": True,
                "detail": "Database restored; restarting backend.",
                "pre_restore_backup": "/opt/balance/backend/data/backups/pre_restore_20260619.db",
                "restored_version": "048",
            }
        }
    )


class RecoveryKeyStatus(BaseModel):
    """Whether this installation has a recovery key for its backups, and since when (#2081)."""

    exists: bool = Field(..., description="True once a recovery key has been made.")
    since: datetime | None = Field(None, description="When the current recovery key was made (UTC).")

    model_config = ConfigDict(json_schema_extra={"example": {"exists": True, "since": "2026-10-06T09:14:00Z"}})


class RecoveryKeyMade(BaseModel):
    """A new recovery key, shown this once; the server keeps only its public half (#2081)."""

    recovery_key: str = Field(..., description="The new recovery key, in groups of four letters and digits.")
    since: datetime = Field(..., description="When it was made (UTC).")
    copies: int = Field(..., ge=0, description="How many copies on this server are sealed to it, right after this answer.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "recovery_key": "XXXX XXXX XXXX XXXX XXXX XXXX XXXX XXXX XXXX XXXX XXXX XXXX XXXX",
                "since": "2026-10-06T09:14:00Z",
                "copies": 7,
            }
        }
    )


class UpdateCheckResponse(BaseModel):
    """Result of checking for an available application update."""

    current_version: str = Field(..., description="Currently installed application version.")
    latest_version: str | None = Field(..., description="Latest available version, if any.")
    update_available: bool = Field(..., description="Whether a newer version is available.")
    release_url: str | None = Field(..., description="URL of the latest release.")
    release_notes: str | None = Field(..., description="Release notes for the latest version.")
    checked_at: str = Field(..., description="Timestamp when the update check ran.")
    can_check: bool = Field(
        True,
        description="False when origin names no GitHub repository, or GitHub answers 401/404 (a private "
        "repository, or no release yet), so no release can be read: not the same as up to date.",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "current_version": "0.1.88+1a92fc7d",
                "latest_version": "0.1.90",
                "update_available": True,
                "release_url": "https://github.com/example/balance/releases/tag/0.1.90",
                "release_notes": "Bug fixes and improvements.",
                "checked_at": "2026-06-19T08:00:00Z",
                "can_check": True,
            }
        }
    )


class UpdateApplyResponse(BaseModel):
    """Response for applying an application update."""

    accepted: bool = Field(..., description="Whether the update request was accepted.")
    detail: str = Field(..., description="Human-readable detail about the request outcome.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "accepted": True,
                "detail": "Update started.",
            }
        }
    )


class UpdateStatusResponse(BaseModel):
    """Progress/outcome of the most recent `apply_update.sh` run.

    Read-only mirror of `backend/data/update_status.json`, which the update script
    writes at each stage boundary so a failure before the post-restart smoke check
    (previously invisible from the UI) is now something the frontend can poll and show.
    """

    stage: str = Field(
        ..., description="Update stage: none, starting, pull, deps, secret_heal, env_heal, "
        "scalar_assets, migrate, frontend_build, landing_build, harden, cleanup_legacy, "
        "restart, smoke, done, or rolled-back; a run refused before anything moved stops at "
        "backup or branch_brake."
    )
    status: str = Field(..., description="idle, in-progress, ok, or failed.")
    previous_commit: str | None = Field(default=None, description="Commit the update started from.")
    started_at: str | None = Field(default=None, description="UTC timestamp the update run started.")
    stage_elapsed_seconds: int | None = Field(
        default=None,
        description="Seconds the running stage has taken so far, by the server's clock; set while in-progress.",
    )
    detail: str | None = Field(default=None, description="Human-readable detail, set on failure.")
    journal_command: str | None = Field(
        default=None,
        description="The command that reads the in-app update's journal on this host: the "
        "configured self-update unit, as a user unit on a hardened install or a system unit on a "
        "legacy root one.",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "stage": "rolled-back",
                "status": "failed",
                "previous_commit": "1a92fc7d3e4b5c6d7e8f9a0b1c2d3e4f5a6b7c8d",
                "started_at": "20260724T120000Z",
                "detail": "failed during migrate (line 256, exit 1)",
                "journal_command": "journalctl _SYSTEMD_USER_UNIT=balance-self-update.service",
            }
        }
    )
