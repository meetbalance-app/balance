from __future__ import annotations

import ipaddress
import logging
import os
import re
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import dotenv_values
from pydantic import ValidationError, ValidationInfo, field_validator, model_validator
from pydantic_settings import (
    BaseSettings,
    DotEnvSettingsSource,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)
from pydantic_settings.sources.utils import parse_env_vars

# Project root: /opt/balance/backend/
BASE_DIR = Path(__file__).resolve().parents[2]


def env_file_path() -> Path:
    """Where `.env` is: `backend/.env`, or the file `BALANCE_ENV_FILE` names.

    ONE RESOLVER FOR EVERY READER AND WRITER of that file — this settings model, the system
    endpoints that rewrite it, the capability probe that stats it, the push service that writes
    the VAPID keys into it — because until 14 September 2026 each spelled the path itself and
    nothing could point them elsewhere together. What needed to: the E2E harness. It runs the
    real backend, and a `PUT /system/config` in a spec would have rewritten the REAL `backend/.env`
    of the box the harness runs on (and, as root, left root-owned copies in `data/env-backups/`),
    so no spec ever wrote the config path and the whole path went unmeasured. The harness now
    copies `.env` to its own temp dir and names the copy here. Empty or unset means the default.
    """
    return Path(os.environ.get("BALANCE_ENV_FILE") or BASE_DIR / ".env")


def data_dir() -> Path:
    """Where the service writes: `backend/data`, or the directory `BALANCE_DATA_DIR` names.

    ONE RESOLVER FOR EVERYTHING THAT USED TO SPELL `BASE_DIR / "data"` ITSELF (#1155): the
    attachments and certificate roots below, the database default, the Enable Banking session
    file, the report archive and share-mock defaults, the structured log file, the update status
    file, the capability probe's write target and the backup drill's fallback root. Each spelled
    the path on its own, so nothing could point them elsewhere together — and a second backend
    started from the same checkout with only `DATABASE_URL` overridden (a review stack on :8010,
    as root) wrote `data/logs/balance.jsonl` and left the live service unable to open its own log.
    The container provisioning (#1122) and the test sandbox (#1152) want the same thing for the
    same reason. The legacy roots (`LEGACY_*`) stay `BASE_DIR`-relative on purpose: those are old
    places, read for relocation, never written. The env-backup ring follows `.env`, not this.
    Empty or unset means the default.
    """
    return Path(os.environ.get("BALANCE_DATA_DIR") or BASE_DIR / "data")


def beside_database(database: Path, name: str) -> Path:
    """The file `name` of the database file `database`: beside it, under the database's name first
    unless that is `balance.db`, so a demo's database shares no file with the operator's (#2100)."""
    return database.parent / (name if database.stem == "balance" else f"{database.stem}.{name}")


#: The networks a hosted renderer may be reached on over plain http:// (#2543): RFC 1918 and IPv6
#: unique-local. `ip_address.is_private` is wider (link-local, the cloud metadata address, test
#: and reserved ranges), so the ranges are named.
_INNER_NETWORKS = tuple(
    ipaddress.ip_network(net)
    for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")  # balance:allow-host
)

# ── WHERE THE SERVICE MAY WRITE ──────────────────────────────────────────────────────────────────
#
# Under `/opt/balance` exactly two paths are writable — `backend/.env` as a file bind and
# `backend/data` as a directory bind (`ReadWritePaths=` in `balance.service`); everything else,
# application code included, is read-only under `ProtectSystem=strict`. These two live under
# `data/` rather than widening `ReadWritePaths`, because the in-app update runs `systemd-run
# --user` as `balance` and ADR-0014 forbids a sudo grant — a unit change can never deploy itself.
#
# THE LEGACY ROOTS ARE NOT DEAD. Files written before this release still live there, and that
# directory stays readable. Every containment check accepts both, and the one-shot relocation at
# startup converges them. Defined here beside `BASE_DIR` because they are derived from it.
ATTACHMENTS_DIR = data_dir() / "attachments"
LEGACY_ATTACHMENTS_DIR = BASE_DIR / "storage" / "attachments"
CERTS_DIR = data_dir() / "certs"
LEGACY_CERTS_DIR = BASE_DIR / "certs"

# WHAT A `.env` SAID WHEN IT WAS NOT A PATH, kept so the startup relocation can find the files an
# install already wrote there. Empty on every install that never had one. See the validator below.
REJECTED_PATH_VALUES: dict[str, Path] = {}

# The names of the constants above, as they appear in this file's own default expressions. A `.env`
# whose value contains one of them is carrying SOURCE TEXT, not a path.
_PATH_CONSTANT_NAMES = ("BASE_DIR", "CERTS_DIR", "ATTACHMENTS_DIR")


# Substrings that flag an obviously non-random SECRET_KEY (the placeholder families that ship in
# examples/installers). Kept here — not in security.py — so the validator below can use it without
# a circular import; scripts.rotate_secret imports it too, so the startup check and the rotation
# --auto gate can never disagree on what counts as a placeholder.
_SECRET_KEY_PLACEHOLDER_MARKERS = (
    "change-this",
    "changeme",
    "your-secret",
    "your_secret",
    "secret-key-in-production",
    "example",
    "placeholder",
    "insecure",
    "replace-me",
)


# Placeholder ids an older `.env` may still carry: "is Enable Banking configured?" must not
# count them as a real id (#1096, #2251).
_EB_APP_ID_PLACEHOLDER_MARKERS = (
    "your-enable-banking",
    "app-id-here",
    "placeholder",
    "example",
    "changeme",
    "change-this",
    "replace-me",
)


def eb_app_id_configured(app_id: str | None) -> bool:
    """Whether ``app_id`` is a real Enable Banking application id: not empty, not a placeholder."""
    value = (app_id or "").strip().lower()
    return bool(value) and not any(marker in value for marker in _EB_APP_ID_PLACEHOLDER_MARKERS)


_SYNC_CALLBACK_PATH = "/api/v1/sync/callback"


def tenant_return_address_ok(url: str) -> bool:
    """Whether ``url`` can be a cloud tenant's bank return address (#2329): https, a public-looking
    host (no localhost, no loopback address), exactly the callback path, no query or fragment."""
    try:
        parts = urlsplit(url.strip())
        host = (parts.hostname or "").rstrip(".").lower()
        _ = parts.port  # a port that is no number raises ValueError here
    except ValueError:
        return False
    if parts.scheme.lower() != "https" or not host or parts.username is not None:
        return False
    if parts.path != _SYNC_CALLBACK_PATH or parts.query or parts.fragment:
        return False
    if host == "localhost" or host.endswith(".localhost"):
        return False
    try:
        return not ipaddress.ip_address(host).is_loopback
    except ValueError:
        return True  # a name, not an address


def secret_key_weakness(value: str) -> str | None:
    """Return a human-readable reason if ``value`` is an unusable SECRET_KEY, else ``None``.

    The single source of truth for "too weak to sign sessions / encrypt secrets with": empty,
    shorter than 32 chars, a member of the placeholder family, or too repetitive to be random.
    """
    hint = "Generate one with `openssl rand -hex 32`."
    if not value:
        return f"SECRET_KEY is empty. {hint}"
    if len(value) < 32:
        return f"SECRET_KEY must be at least 32 characters. {hint}"
    lowered = value.lower()
    if any(marker in lowered for marker in _SECRET_KEY_PLACEHOLDER_MARKERS):
        return f"SECRET_KEY looks like a placeholder, not a real secret. {hint}"
    if len(set(value)) < 10:
        return f"SECRET_KEY has too little entropy to be random. {hint}"
    return None


class _LiteralDotEnvSettingsSource(DotEnvSettingsSource):
    """`.env` read as it is written: python-dotenv's `${VAR}` expansion off (#1613).

    THE STOCK READER EXPANDS. pydantic-settings reads the file through `dotenv_values`, whose
    default resolves `${NAME}` and `${NAME:-default}` against the file itself AND the process
    environment, in every quoting form. `PUT /system/config` writes values into this file and
    `GET /system/config` shows the bank redirect address in clear, so a signed-in session could
    save `http://x${SECRET_KEY}/api/v1/sync/callback` (the address check passes it) and read the
    key back. API_TOKEN and whatever the unit loads into the environment went the same way, and a
    stored SMTP password would have carried a secret to whichever mail host the settings name.
    Every value is now the text on its line. Nothing shipped used expansion.

    `_read_env_file` is pydantic-settings' own per-file hook, not a public one. A release that
    renames it leaves this override dead, and `tests/test_env_is_read_literally.py` goes red.
    """

    def _read_env_file(self, file_path: Path) -> Mapping[str, str | None]:
        values = dotenv_values(
            file_path, encoding=self.env_file_encoding or "utf8", interpolate=False
        )
        return parse_env_vars(
            values, self.case_sensitive, self.env_ignore_empty, self.env_parse_none_str
        )


# APP_VERSION IS DELIBERATELY NOT A FIELD HERE — it lives in `app/core/version.py`, beside what
# resolves it: a field here is a value an operator's `.env`, which an update never rewrites, can
# pin forever.
class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # Read as written, no `${VAR}` expansion (#1613): `settings_customise_sources`.
        env_file=env_file_path(),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        # Never echo a rejected value back in the error: a secret (SECRET_KEY, API_TOKEN, DATABASE_URL
        # creds, Enable Banking IDs) would ride along in pydantic's `input_value=…` into journald.
        hide_input_in_errors=True,
    )

    # ── Application ──────────────────────────────────────────────────────────
    APP_NAME: str = "Balance"
    DEBUG: bool = False
    ENVIRONMENT: str = "development"
    LOG_FORMAT: str = "text"
    SECRET_KEY: str = "change-this-to-a-secure-random-secret-key"  # noqa: S105 — placeholder default; validate_secret_key rejects any obviously-weak key (empty, <32 chars, placeholder family, <10 distinct chars), this untouched default included (BaseSettings validates defaults), at startup in every environment; install.sh generates a real key
    # Optional Bearer token for API protection. Empty = disabled (dev).
    # Required in production — otherwise the app refuses to start (see validator).
    API_TOKEN: str = ""

    # ── Installation region (#1799) ──────────────────────────────────────────
    # The installation's country (ISO 3166-1 alpha-2), chosen at the first start and changed in
    # Settings → Country and time zone (stored in the database). It picks the notation of dates
    # and numbers, the bank connection offered, the price index Insights corrects with and the
    # currency of a new account. An installation from before the setting reads the Netherlands.
    INSTALLATION_COUNTRY: str = "NL"
    # The installation's timezone (IANA), chosen with the country: the clock of every day, month
    # and scheduled job. An installation from before the setting reads Europe/Amsterdam.
    INSTALLATION_TIMEZONE: str = "Europe/Amsterdam"

    # ── Database ─────────────────────────────────────────────────────────────
    DATABASE_URL: str = f"sqlite+aiosqlite:///{data_dir()}/balance.db"

    # ── Enable Banking API ───────────────────────────────────────────────────
    ENABLE_BANKING_BASE_URL: str = "https://api.enablebanking.com"
    ENABLE_BANKING_APP_ID: str = ""
    # Path to the PEM file containing the private key used for JWT signing.
    ENABLE_BANKING_CERT_PATH: Path = CERTS_DIR / "balance.pem"

    # OAuth callback URL — must match what is registered in the Enable Banking portal. Routed
    # through the frontend origin (:3000), which proxies /api/* to the backend; the backend
    # listens on loopback only, so the address never carries :8000. install.sh sets this to the
    # host's :3000 address. With BALANCE_DEPLOYMENT=cloud the hosting side sets it and a start
    # without it is refused (#2329).
    ENABLE_BANKING_REDIRECT_URL: str = "http://localhost:3000/api/v1/sync/callback"

    # ── Scheduler clock offset (#1123) ─────────────────────────────────────
    # Every install runs the same job table — six daily jobs between 08:00 and 08:30, the
    # report send at 08:10 starting a Chromium, the backup at 02:30. In Balance Cloud N containers
    # on one server share one clock, and at 08:10 N Chromiums start at once. INSTANCE_ID (the
    # provisioner sets the customer's subdomain) derives a stable offset, crc32 % 30 minutes,
    # added to every cron job and used as jitter on the interval jobs; empty keeps every time as
    # it is today. The net-worth snapshot at 23:55 takes the offset backward (never tomorrow).
    INSTANCE_ID: str = ""
    # Explicit clock offset in minutes (0..59) for the scheduler, overriding the one derived from
    # INSTANCE_ID; unset means derive (or 0 when INSTANCE_ID is empty).
    SCHEDULE_OFFSET_MINUTES: int | None = None

    # ── Sync ─────────────────────────────────────────────────────────────
    SYNC_INTERVAL_HOURS: int = 6
    TRANSFER_MATCH_WINDOW_DAYS: int = 2
    # Mode controlling how much transaction history is fetched:
    #   auto   = request the maximum available (bank returns whatever it has)
    #   ytd    = since 1 January of the current year
    #   12m    = last 12 months
    #   24m    = last 24 months
    #   custom = exactly TRANSACTION_HISTORY_DAYS days
    # Default "auto", with a one-time clamp to 90 days for banks that reject a wider window.
    TRANSACTION_HISTORY_MODE: str = "auto"
    TRANSACTION_HISTORY_DAYS: int = 1095
    TRANSACTION_SYNC_OVERLAP_DAYS: int = 7
    # Path where session data (session_id + account UIDs) is stored
    ENABLE_BANKING_SESSION_FILE: Path = data_dir() / "eb_session.json"

    # ── Salary cycle (optional) ──────────────────────────────────────────────
    # When enabled, the "financial month" runs from the effective salary date
    # up to (but not including) the next one, instead of the calendar month.
    SALARY_CYCLE_ENABLED: bool = False
    # When True (default), the salary day + detection window are auto-derived from
    # the salary transaction history; SALARY_DAY/SALARY_DETECT_WINDOW_DAYS are only
    # the fallback (and the value used when the user pins the day manually).
    SALARY_DAY_AUTO: bool = True
    SALARY_DAY: int = 25
    SALARY_DETECT_WINDOW_DAYS: int = 5

    # ── Forecast (optional) ──────────────────────────────────────────────────
    # Comma-separated list of category IDs to include in the income baseline.
    # Empty (default) = all positive external transactions count as income.
    # Set to e.g. "cat_salary,cat_freelance" to limit income to those categories
    # so one-time receipts (vacation pay, bonuses, tax refunds) do not
    # inflate the projected income.
    FORECAST_INCOME_CATEGORY_IDS: str = ""
    # When true (default) and no explicit list is set, the income baseline counts
    # only auto-detected recurring-income categories (excludes one-off receipts).
    FORECAST_INCOME_AUTO: bool = True

    # ── Alerts / notifications ───────────────────────────────────────────────
    # Balance threshold, in the base currency, for "low balance" alerts on payment accounts.
    # 0 disables the explicit global threshold (default); with LOW_BALANCE_AUTO on,
    # accounts without an explicit threshold fall back to an auto-detected one.
    LOW_BALANCE_THRESHOLD: float = 0.0
    # Auto-derive a per-account low-balance threshold from each account's own
    # spending (≈ one week of outflow) when no explicit threshold is set, so
    # alerts work out of the box without configuring numbers.
    LOW_BALANCE_AUTO: bool = True

    # Access logging: a request slower than this many milliseconds is logged at WARNING
    # (alongside every 4xx/5xx), so a misbehaving or slow endpoint is visible in the logs.
    # 0 disables the slow-request log (4xx/5xx are still logged).
    SLOW_REQUEST_MS: int = 3000

    # System monitor: emit a low-disk alert (warning) once disk usage reaches this percentage
    # (critical at >= 95%). 0 disables the disk alert. Default 90.
    DISK_ALERT_THRESHOLD_PCT: int = 90
    # The absolute floor beside the share (#1111): warn when fewer than this many GB are free,
    # whatever the percentage says — 10% of a 20 GB VPS is 2 GB, of a 4 TB disk 400 GB. Critical
    # at half of it. 0 disables the absolute floor. Default 2.
    DISK_ALERT_MIN_FREE_GB: float = 2.0

    # ── Assistant (F1) ───────────────────────────────────────────────────────
    # Optional cloud-LLM backing for the natural-language assistant. The
    # structured query engine always works locally; setting a provider + API key
    # adds free-text understanding and the agentic copilot. Leave ASSISTANT_PROVIDER
    # empty to keep the assistant fully local. Supported: anthropic, openai, ollama.
    #
    # `ollama` runs a model on the Ollama server ASSISTANT_OLLAMA_URL names: this machine by
    # default, and then nothing leaves it, so it is the most private option. Pointed at another
    # machine, that machine receives what a cloud provider would. It needs no API key, only
    # ASSISTANT_OLLAMA_URL and ASSISTANT_MODEL (the pulled model name, e.g. llama3.1).
    #
    # What a CLOUD provider receives (anthropic/openai, and an Ollama on another machine):
    # - single-shot `/ask` parsing: only the question text + an intent schema;
    # - the agentic `/chat`: the conversation text, your category/account NAMES
    #   (labels, never amounts) as grounding, and the COMPUTED AGGREGATES returned
    #   by the read tools. Individual transaction rows (date/amount/counterparty)
    #   are sent ONLY when ASSISTANT_SHARE_TRANSACTIONS is true — as are the proactive
    #   observations that name a counterparty (a price rise, a new or lapsed recurring
    #   charge, a possible double charge, an unusually large payment), whether the copilot
    #   asked for them or arrived with them. A rising CATEGORY is not one of those and is
    #   always sent, because a category name is a label rather than a transaction.
    ASSISTANT_PROVIDER: str = ""
    # API key per provider so switching providers keeps each key. The active
    # provider's key is used; ASSISTANT_API_KEY is a legacy single-key fallback.
    # Ollama needs no key (it talks to the local server unauthenticated).
    ASSISTANT_API_KEY: str = ""
    ASSISTANT_API_KEY_ANTHROPIC: str = ""
    ASSISTANT_API_KEY_OPENAI: str = ""
    # Base URL of the on-box Ollama server (used only when ASSISTANT_PROVIDER=ollama).
    # Chat hits {url}/v1/chat/completions (OpenAI-compatible) and model discovery {url}/api/tags.
    ASSISTANT_OLLAMA_URL: str = "http://localhost:11434"
    ASSISTANT_MODEL: str = ""
    # Privacy default: OFF. When false, the copilot may not read individual
    # transactions into the LLM (the row-level `transactions` tool is disabled); it
    # still answers from computed aggregates. Default false keeps transaction rows on
    # the box unless the operator explicitly opts in, matching the privacy promise;
    # turning it on trades that for richer detail answers. An install that has already
    # set this from the dashboard keeps its stored choice (this default only affects
    # fresh installs and ones that never touched the setting).
    ASSISTANT_SHARE_TRANSACTIONS: bool = False
    # Insights with AI. When true and a provider is configured, the Insights page offers "Why?"
    # under each finding and the provider puts that one finding into words. The figures are
    # recomputed on this server. The provider receives the category's name, the finding's
    # computed amounts and a recognized trip as a country, a number of days and a number of
    # payments; only with ASSISTANT_SHARE_TRANSACTIONS on also the month's three largest
    # merchants in that category and its largest payment (merchant, amount, date). Off by default.
    ASSISTANT_INSIGHTS: bool = False
    # Operational guardrails on the assistant endpoints (abuse + cloud-cost control).
    # Per-network sliding-window limit (per 60s; a network is an IPv4 address or an IPv6 /48)
    # on /ask, /chat and /chat/stream. A generous runaway-client ceiling, not a UX speed bump:
    # a human never types 60 questions a minute, but a looping script trips it instantly. 0 = off.
    ASSISTANT_RATE_LIMIT_PER_MINUTE: int = 60
    # Daily cap on cloud-backed assistant calls (resets at midnight in the installation's timezone); only
    # counted/enforced when a cloud provider is configured. 0 = off.
    ASSISTANT_DAILY_CALL_CAP: int = 200
    # Separate daily cap for the proactive copilot digest's cloud call. The digest is
    # passive — the weekly scheduler plus any dashboard poll of /assistant/digest — so
    # charging it to ASSISTANT_DAILY_CALL_CAP would let background polling eat the
    # interactive budget the operator is actually typing into. It gets its own bounded
    # budget instead; when exhausted the digest falls back to its deterministic summary
    # rather than failing. Also resets at the installation's midnight; Ollama is never counted.
    # The Insights page's "Why?" (ASSISTANT_INSIGHTS) spends this same budget; once it is
    # spent, "Why?" has no answer until midnight.
    # 0 = off (uncapped).
    ASSISTANT_DIGEST_DAILY_CALL_CAP: int = 24
    # Wall-clock budget (seconds) for one agent read/act loop; on timeout it stops and
    # falls back to a local answer. 0 = off.
    ASSISTANT_AGENT_BUDGET_SECONDS: int = 30
    # Conversation-history retention: assistant_conversations whose last activity
    # (updated_at) is older than this many days are pruned weekly (messages cascade).
    # These are the only truly unbounded tables. 0 = off (keep forever). Default 180.
    ASSISTANT_HISTORY_RETENTION_DAYS: int = 180

    # ── Email alerts (L5) ────────────────────────────────────────────────────
    # All vars are optional; leave SMTP_HOST empty to disable email alerts.
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASS: str = ""
    SMTP_FROM: str = ""
    # A file holding the SMTP password, read in place of SMTP_PASS (a container secret). Honoured
    # with BALANCE_DEPLOYMENT=cloud only, where the mail server is the hosting side's: there the
    # five SMTP_* values come from the process environment alone, never from `.env` or a setting
    # saved in the database, and setting both SMTP_PASS and this file refuses the start.
    SMTP_PASS_FILE: str = ""
    # Whether the mail server is the hosting side's own (a relay on the tenant's network that passes
    # the connection on to the real server), so its address may be a private one: the outbound
    # guard judges it as the report renderer's, on the check and on every connect. Honoured with
    # BALANCE_DEPLOYMENT=cloud only, and from the process environment only, as the SMTP_* values
    # are there; `true` or `false`, anything else refuses the start. Off (the default), or on a
    # self-hosted installation, the mail server is judged as every other destination.
    SMTP_HOST_HOSTING_SIDE: bool = False
    # What one installation may send through the hosting side's mail server (#2334): mails per hour,
    # mails per 24 hours, different addresses per 24 hours. Honoured on a cloud tenant with
    # SMTP_HOST_HOSTING_SIDE=true only, from the process environment only; 1 or more, or no start.
    SMTP_HOSTED_PER_HOUR: int = 20
    SMTP_HOSTED_PER_DAY: int = 50
    SMTP_HOSTED_RECIPIENTS_PER_DAY: int = 10
    ALERT_EMAIL_TO: str = ""
    ALERT_EMAIL_ENABLED: bool = True

    # ── Report distribution / archiving ─────────────────────────────────────
    # Optional explicit base URL of the frontend Playwright PDF render routes
    # (/render/report-pdf and /render/report-template). Leave empty to use the loopback
    # frontend at http://127.0.0.1:3000 — set this only if the frontend isn't on :3000.
    # NEVER derived from request headers (Host/Origin/X-Forwarded-*) to avoid SSRF.
    REPORT_PDF_RENDER_URL: str = ""
    # Local archive folder used by the report archive storage implementation.
    REPORT_ARCHIVE_DIR: Path = data_dir() / "report_archives"
    # Local mock outbox folder used when SMTP is not configured.
    REPORT_SHARE_MOCK_DIR: Path = data_dir() / "report_share_mock"

    # ── Web Push / VAPID (X8) ─────────────────────────────────────────────────
    # Set via .env; generated once at setup. Leave empty to disable push.
    VAPID_PRIVATE_PEM_B64: str = ""
    VAPID_PUBLIC_PEM_B64: str = ""
    VAPID_APPLICATION_SERVER_KEY: str = ""
    VAPID_SUBJECT: str = "mailto:admin@balance.local"
    PUSH_NOTIFICATIONS_ENABLED: bool = True

    # ── Exchange rates (F7) ──────────────────────────────────────────────────
    # The scheduler refreshes the ECB rates every morning on its own once anything is held in a
    # currency other than the euro (a crypto wallet too, where the base is not the euro); enabled,
    # this runs it every morning regardless. Default off.
    FX_AUTO_REFRESH: bool = False

    # ── Crypto wallets (K1) ──────────────────────────────────────────────────
    # Etherscan API key is optional; without a key the free limit applies (5 req/s).
    ETHERSCAN_API_KEY: str = ""
    # Sync interval in hours (default 4). Can be overridden via .env.
    CRYPTO_SYNC_INTERVAL_HOURS: int = 4

    # ── Large-debit notification ─────────────────────────────────────────────
    # A single day's debit at or beyond this magnitude in the base currency (a debit in
    # another currency converted first) triggers a large_debit notification (checked the
    # next morning, not at sync time).
    LARGE_DEBIT_THRESHOLD: float = 500.0

    # ── Automatic local backups ──────────────────────────────────────────────
    # Daily encrypted snapshot to backend/data/backups/auto/ (#2081). Disabling loses the daily
    # local safety net and the in-process restore drill — the off-host/verify tooling in
    # docs/self-hosting/backup-and-recovery.md is unaffected either way. BALANCE_DEPLOYMENT=cloud
    # turns it off: Balance Cloud keeps its copies off the machine.
    AUTO_BACKUP_ENABLED: bool = True
    # How many daily snapshots to keep before pruning the oldest.
    AUTO_BACKUP_RETAIN_DAYS: int = 7
    # Warn on the dashboard when the newest local snapshot is older than this many days.
    # The backup runs daily, so 2 leaves room for one missed night before crying wolf. A
    # backup that stops silently is worse than none — you believe you have one. 0 disables.
    BACKUP_STALE_ALERT_DAYS: int = 2
    # Restore drill: prove the newest snapshot is actually restorable. Runs in-process on
    # this cadence beside the backup, and stands down with it when AUTO_BACKUP_ENABLED is
    # off — the systemd timer in deploy/systemd/ is optional. 0 disables the drill.
    BACKUP_DRILL_INTERVAL_DAYS: int = 7
    # Warn when the last successful drill is older than this. 0 disables the warning.
    BACKUP_DRILL_STALE_ALERT_DAYS: int = 30
    # Warn when no off-host copy has completed within this many days. Off-host backup is
    # opt-in (it needs a destination — see docs/self-hosting/backup-and-recovery.md), but
    # its ABSENCE is not: every local snapshot sits on the same disk as the database, so a
    # dead disk takes both. 0 disables the warning.
    BACKUP_OFFSITE_STALE_ALERT_DAYS: int = 7

    # ── Demo instance ─────────────────────────────────────────────────────────
    # When true: seeds two demo databases, balance_demo.db (the Dutch household) and
    # balance_demo_us.db (the American household in dollars, #1822), and spawns a uvicorn
    # process for each, on ports 8100 and 8101. The frontend service spawns a second Next.js
    # instance on port 3001 that sends each visitor to one of them (English browsers to the
    # American household; ?household=us|nl chooses). Login: demo / balance (no TOTP).
    # Nightly reset at 03:00. Default off.
    DEMO_INSTANCE: bool = False

    # ── Landing page ─────────────────────────────────────────────────────────
    # Set LANDING_PAGE=true in .env to serve the marketing landing page on port 3100 alongside the
    # main application, and its waitlist routes (off, they answer 404, #2019). Requires a production
    # build at LANDING_DIST_PATH, which install.sh and apply_update.sh put there only while this is on.
    LANDING_PAGE: bool = False
    # The founding page's anonymous price survey (POST /api/v1/founding/survey) answers only where
    # this is on as well as LANDING_PAGE; off, it answers 404. Its one form went with the founding
    # checkout (#2604), so it stays off until a page posts to it again.
    FOUNDING_SURVEY: bool = False
    # Absolute path to the pre-built landing dist served on :3100; a local dev run points it at its own build.
    LANDING_DIST_PATH: str = "/opt/balance/landing/dist"
    # Port of this instance's landing server. A second instance on the same host sets
    # its own; each start stops only the landing server that instance started itself.
    LANDING_PORT: int = 3100
    # Address the landing server binds. All interfaces by default, for a reverse proxy on
    # another machine; set 127.0.0.1 when the proxy in front of the landing runs on the same host.
    LANDING_HOST: str = "0.0.0.0"  # noqa: S104 — static pages, for a reverse proxy on another machine
    # Set true when the waitlist opens: each signup from before the double opt-in then gets its one confirmation mail.
    WAITLIST_MAIL_OLD_SIGNUPS: bool = False
    # The public landing origin the waitlist's mails link to (its confirm and unsubscribe pages).
    # The name is from the founding checkout it once served (removed, #2604); kept so an .env keeps working.
    FOUNDING_REDIRECT_BASE: str = "https://meetbalance.app"

    # ── CORS ─────────────────────────────────────────────────────────────────
    # localhost:3000 = dev frontend, :5173 = vite, :3100 = the marketing landing.
    # The landing calls the API with RELATIVE paths on its own origin (a reverse proxy
    # routes /api/v1/waitlist and /api/v1/founding to the backend), so the waitlist is
    # same-origin and needs NO CORS entry — the :3100 default is just a harmless dev
    # convenience. In production, set CORS_ORIGINS in .env only to origins that genuinely
    # call the API cross-origin; the production validator below rejects localhost origins.
    CORS_ORIGINS: list[str] = [
        "http://localhost:3000",
        "http://localhost:5173",
        "http://localhost:3100",
    ]

    # ── Authentication / sessions ────────────────────────────────────────────
    # Server-side sessions with absolute + idle timeout (minutes).
    SESSION_ABSOLUTE_TIMEOUT_MINUTES: int = 43200  # 30-day hard max
    # 7-day inactivity window (slides on each request, capped by the absolute max).
    # Shorter than the absolute cap so a stolen, still-unlocked device logs out within
    # a week rather than staying authenticated for a month.
    SESSION_IDLE_TIMEOUT_MINUTES: int = 10080
    # Account lockout: lock after N failed attempts for M minutes.
    LOGIN_MAX_FAILED_ATTEMPTS: int = 5
    LOGIN_LOCKOUT_MINUTES: int = 15
    # Login-audit retention: rows older than N days are deleted nightly.
    LOGIN_AUDIT_RETENTION_DAYS: int = 90
    # Activity log retention (Settings → Activity log): rows older than N days are deleted
    # nightly. The owner's ruling of 19 September 2026: thirty days is enough; a log that never
    # prunes becomes a second database. The screen prints this number in its foot.
    ACTIVITY_LOG_RETENTION_DAYS: int = 30
    # Retention on disk (#1110), weekly: an archived report older than this is deleted, row and
    # file; 0 keeps them for ever. Default 365 (owner's decision, 19 September 2026).
    REPORT_ARCHIVE_RETENTION_DAYS: int = 365
    # An attachment no transaction points at is deleted, row and file, this many days after its
    # unlink (its upload if never linked); one a transaction holds never is. 0 = keep. Default 365.
    ATTACHMENT_ORPHAN_RETENTION_DAYS: int = 365
    # Cookie ``Secure`` flag. Default on. The session cookie carries it only when this is on AND the
    # request came over https: its own scheme, or X-Forwarded-Proto from a peer in TRUSTED_PROXY_IPS
    # (deps.set_session_cookie, #1116). ENVIRONMENT plays no part, so a plain-http LAN install still
    # signs in with it on. False leaves the flag off over https too; nothing forces it on over http.
    SESSION_COOKIE_SECURE: bool = True
    # Reverse-proxy trust. One line in backend/.env, three readers: the backend, where a direct peer
    # on this list (the local reverse proxy) is believed about X-Forwarded-For — the real client
    # IP for login rate-limiting and audit is the right-most hop that is not itself a trusted
    # proxy — and about X-Forwarded-Host / X-Forwarded-Proto, which decide the passkey RP ID and
    # the Secure flag on the session cookie (#1116); the bundled frontend proxy on :3000
    # (frontend/lib/proxy-headers.mjs), which reads the line from backend/.env.frontend (#1765) and
    # passes a visitor's X-Forwarded-Host / -Proto through only from a peer on this list, from any
    # other peer what it observed (the Host it was given, plain http); AND the public landing
    # (app/landing_static.py), a process the backend starts, which does the same for the forms it
    # relays. A self-hoster who puts their own TLS proxy in front of :3000 adds that proxy's IP
    # here, once; an on-box proxy is loopback and already covered. Empty disables forwarded-header
    # trust entirely. Default trusts loopback only. Editable from Settings → System: the server
    # keeps the two loopback entries and refuses a range that would trust the person saving it. The
    # backend and the frontend pick a save up without a restart (the backend clears its settings
    # cache and rewrites the frontend's copy, which the frontend re-reads when its inode, size,
    # mtime or ctime changes; a copy emptied mid-save keeps the last list for two seconds, then
    # trusts nobody until it holds a list again); the landing keeps its own cached settings and picks a save up at the next backend restart. A range
    # of every address (`0.0.0.0/0`, `::/0`, or `::ffff:0:0/96`) refuses the start (#1383, #2019):
    # it would let any visitor name their own address and host.
    TRUSTED_PROXY_IPS: str = "127.0.0.1,::1"
    # Whether the operator's own actions exist on this instance: the system restart, the in-app
    # update, the vacuum and the journal readers — and the write side of infrastructure settings
    # such as TRUSTED_PROXY_IPS. True on a self-hosted box, where the person at the screen is the
    # operator; false in a Balance Cloud container, where those are provisioned and a systemd
    # restart does not exist. With it off the seven host-reaching /system routes (restart,
    # update apply/check/status, vacuum, logs, logpack) answer 404 (#1120); /config, /cert,
    # /restore and the backup downloads stay open.
    OPERATOR_ACTIONS: bool = True
    # Where this instance runs (#2208): `selfhost` (the default, a box of the owner's own) or
    # `cloud` (a Balance Cloud tenant container behind the hosting side's proxy). The one setting a
    # tenant is configured by, and the rest follows from it: OPERATOR_ACTIONS goes off (set to true
    # beside it, the start is refused), the host-reaching /system routes answer 403 with a sentence
    # instead of 404, and the System page shows the reader's own data — backup and an erase request
    # — and not the operator's tools. The mail server is the hosting side's (#2328): the SMTP_*
    # values come from the process environment alone, and `PUT /system/config` refuses them with
    # the same sentence; so is the bank's return address, ENABLE_BANKING_REDIRECT_URL (#2329), and
    # an Ollama engine or address is refused and never used (#2328). A restore ends the process
    # once its answer is out, and the container's supervisor starts it on the restored database
    # (#2231). The start is refused, too, without ENVIRONMENT=production (and so an API_TOKEN),
    # with DEMO_INSTANCE=true, LANDING_PAGE=true or a SELF_UPDATE_UNIT_NAME,
    # without ENABLE_BANKING_REDIRECT_URL as an https address ending exactly in /api/v1/sync/callback on a host that is not loopback, without a
    # CLOUD_STATUS_TOKEN, and without
    # TRUSTED_PROXY_IPS holding loopback AND the proxy's network as an address or CIDR (without
    # it every visitor shares one address: one rate-limit bucket, and the cookie loses Secure). TLS
    # ends at the proxy: the container sets no TLS_CERT_FILE, so the dashboard's listener serves
    # the proxy's plain HTTP, no redirect.
    BALANCE_DEPLOYMENT: str = "selfhost"
    # A cloud tenant's volume quota in bytes, set by the hosting side (#2330). Read only with
    # BALANCE_DEPLOYMENT=cloud, where the node's filesystem is shared: the disk figures and alerts
    # are this quota against what the data directory holds. Empty or 0: no quota is known and no
    # disk figure is shown. Anything else that is not a whole number above 0 refuses the start.
    BALANCE_VOLUME_QUOTA_BYTES: int | None = None
    # The settings a cloud tenant's hosting side fixes (#2331), a comma list of the names the
    # dashboard otherwise saves in the database (`SYNC_INTERVAL_HOURS,ASSISTANT_MODEL`). Read with
    # BALANCE_DEPLOYMENT=cloud only, and from the process environment only, as REPORT_RENDERER_URL
    # is. A key named here keeps the value the environment, `.env` or the field's default gives
    # it: a row saved in `app_settings`, a restored backup's included, is ignored, the settings
    # screen draws it read-only, and a save of it is refused with 403. A name that is not such a
    # setting refuses the start. Empty (the default), or on a self-hosted installation, every setting stays the
    # customer's, the database's value winning over the environment's as before.
    BALANCE_FIXED_SETTINGS: str = ""
    # The egress proxy every outbound HTTP(S) call goes through (cloud #849), `http://host:port`:
    # a forward proxy that tunnels https with CONNECT. Set by the hosting side on a tenant whose
    # network reaches the internet only through it; the proxy's own address is the hosting side's
    # (`outbound_destination`), while each destination behind it is still judged as before. With
    # BALANCE_DEPLOYMENT=cloud it is read from the process environment only, as REPORT_RENDERER_URL
    # is: a line in /data/.env or a saved setting never reaches it. Empty (the default, a
    # self-hosted box): every call goes out directly, as it always has.
    BALANCE_EGRESS_PROXY: str = ""

    # The token the hosting side's waker reads `GET /api/cloud/background` with (#2208): whether
    # the background work that fell due is finished. It opens that one read and nothing else —
    # the route is outside /api/v1 and its gate — so the waker never holds API_TOKEN, which opens
    # every route. Required, at least 32 characters, with BALANCE_DEPLOYMENT=cloud; empty, the
    # route is not there.
    CLOUD_STATUS_TOKEN: str = ""
    # The first-run setup's token (#2467). A hosted tenant is on the internet from
    # its first start, and its setup wizard belonged to whoever reached it first. Set, it is the one
    # way in until setup is finished: `/auth/setup` and `/auth/setup/confirm` answer 403 to a
    # request without it in `X-Setup-Token`, and so does `/system/restore` while no account exists
    # (#2625). Once an account exists but its 2FA is unconfirmed (a first run cut short, a 2FA
    # reset), setup asks both the token and the account's password (#2628); a finished setup no
    # longer needs it. The hosting side mints it per
    # tenant and hands it over once, in the fragment of the welcome link (`/#setup=<token>`), which
    # no proxy or access log sees. Empty: setup as before on a self-hosted installation; with
    # BALANCE_DEPLOYMENT=cloud, setup stays closed (403 `setup.token_not_configured`) until setup is
    # finished, never open to the first visitor (#2230). When set, 32 to 256 letters, digits, `_` or `-`,
    # what the welcome link carries.
    SETUP_TOKEN: str = ""
    # When the welcome link stops opening setup (#2623): an ISO 8601 time in UTC, such as
    # `2026-10-30T12:00:00Z` (one without a zone is read as UTC). Past it the setup routes answer
    # 403 `setup.token_expired` to the right token, and the hosting side mints a new link. Empty: the
    # token does not expire, as before. A value that is no time keeps setup closed, as expired, and
    # the log says the expiry time is unreadable (never the value).
    SETUP_TOKEN_EXPIRES_AT: str = ""
    # Where a cloud tenant's sign-in page sends a reader who forgot the password: the hosting
    # side's recovery form (billing's `/recover`), which knows the customer's address and mails a
    # one-time reset link (`/reset-password#token=...`, minted on the host by
    # `scripts.password_reset_token`). Read with BALANCE_DEPLOYMENT=cloud only, and from the process
    # environment only, as REPORT_RENDERER_URL is: a line in /data/.env or a saved setting never
    # reaches it, so nothing the installation writes can point the link elsewhere. When set it is an
    # https:// address with a host, or the start is refused. Empty, or on a self-hosted
    # installation, the sign-in page shows no link (the host's `scripts.reset_2fa` is the way).
    FORGOT_PASSWORD_URL: str = ""
    # A hosted installation's report printer (#2250): the PDF of an export, a share or a scheduled
    # report is made by a separate renderer instead of a browser inside this installation. For an
    # export or a share the backend posts it one finished, self-contained HTML document; for a
    # scheduled report it posts the report's data and the id of the print template this installation
    # was built with. Both go with REPORT_RENDERER_TOKEN as a bearer, and the PDF comes back.
    # Honoured only with BALANCE_DEPLOYMENT=cloud and only when both are set (a cloud start refuses
    # an address that is not https://, or http:// to a loopback, private or single-label host, #2543);
    # empty, or on a self-hosted installation, every
    # report, a scheduled one included, prints in this installation's own browser, as always.
    # On a cloud tenant the address is the process environment's only (#2511): a line in
    # /data/.env or a saved setting never reaches it, so nothing the installation writes can
    # point its reports at another renderer. The token may sit in /data/.env.
    REPORT_RENDERER_URL: str = ""
    REPORT_RENDERER_TOKEN: str = ""
    # The systemd units this instance runs as (#1114), named once for the restart, the journal
    # readers, the service status and the self-update, so a renamed or templated unit
    # (balance@customer37.service) is the one they reach. The sudoers grant the installer writes
    # still names the default units — a renamed unit needs its own grant beside it.
    SERVICE_UNIT_NAME: str = "balance.service"
    FRONTEND_UNIT_NAME: str = "balance-frontend.service"
    # The transient unit the in-app update runs as (systemd-run --unit); no `.service` suffix,
    # systemd adds it.
    SELF_UPDATE_UNIT_NAME: str = "balance-self-update"

    # ── WebAuthn (Face ID / Touch ID) ─────────────────────────────────────
    # Empty, the passkey name is the host of the visit: the X-Forwarded-Host the dashboard's proxy
    # sends, which passes on a trusted reverse proxy's. So behind a proxy both stay empty, with the
    # proxy in TRUSTED_PROXY_IPS (the owner, 5 October 2026); install.sh empties the name it wrote
    # for its own certificate there while no passkey exists. Reached directly, it writes that name
    # where it is missing and no passkey exists yet, for a device on the LAN to enroll under.
    WEBAUTHN_RP_ID: str = ""   # the dashboard's registrable domain, e.g. balance.example.com
    WEBAUTHN_ORIGIN: str = ""  # the dashboard's full origin, e.g. https://balance.example.com

    # ── ML categorization (Sprint I) ─────────────────────────────────────────
    # Automatically retrain the model after each sync when new manually
    # categorized transactions are available. No screen draws it (ADR-0028): PUT /system/config
    # stores it in the database, where it wins over backend/.env.
    ML_AUTO_RETRAIN: bool = True

    # ── Category proposals from an external model (#1310, opt-in) ────────────
    # OFF by default. When on, a nightly job asks Anthropic's API about each counterparty ONCE: its
    # name and one description line as the bank writes them, payment metadata stripped and a
    # person's name replaced by a code — never an amount, an account number, a date or a balance.
    # The answer is a proposal on the question screen and never files anything by itself; a
    # certain answer can only hold the engine's own automatic filing back. Uses the key in
    # ASSISTANT_API_KEY_ANTHROPIC.
    CATEGORY_PROPOSALS_ENABLED: bool = False

    @field_validator(
        "ENABLE_BANKING_CERT_PATH",
        "ENABLE_BANKING_SESSION_FILE",
        "REPORT_ARCHIVE_DIR",
        "REPORT_SHARE_MOCK_DIR",
        mode="before",
    )
    @classmethod
    def _an_unevaluated_default_is_not_a_path(cls, v: object, info: ValidationInfo) -> object:
        """Refuse a value that is this file's own source text, and use the shipped default instead.

        A `.env` written by a generator that could not evaluate a default carries the literal
        expression (`REPORT_ARCHIVE_DIR=BASE_DIR / "data" / "report_archives"`). Read as a relative
        path it creates a directory named `BASE_DIR ` (trailing space) outside `ReadWritePaths`,
        where archiving a report fails with `[Errno 30]`, silently, forever.

        WHY NOT RAISE. `.env` is written once, on install day, and no update rewrites it — the same
        property that froze `APP_VERSION`. An install that boots is repairable; one that refuses to
        boot over a value the operator never chose is not. So it is refused, said out loud, and the
        default is used.

        ONLY THIS SHAPE. A path an operator genuinely set elsewhere is honoured as before: the test
        for that is beside the one for this.
        """
        text = str(v).strip()
        if not any(name in text for name in _PATH_CONSTANT_NAMES):
            return v

        field = info.field_name or ""
        default = cls.model_fields[field].default
        # Absolute, so the relocation can find what the install already wrote under it.
        REJECTED_PATH_VALUES[field] = BASE_DIR / text
        logging.getLogger(__name__).warning(
            "%s in .env is an unevaluated default (%r), not a path — using %s instead. "
            "The line can be deleted; nothing reads it.",
            field,
            text,
            default,
        )
        return default

    @field_validator("DATABASE_URL")
    @classmethod
    def validate_database_url(cls, v: str) -> str:
        if not v.startswith(("sqlite+aiosqlite://", "postgresql+asyncpg://")):
            raise ValueError(
                "DATABASE_URL must use 'sqlite+aiosqlite://' or 'postgresql+asyncpg://'"
            )
        return v

    @field_validator("TRANSACTION_HISTORY_MODE")
    @classmethod
    def validate_history_mode(cls, v: str) -> str:
        allowed = {"auto", "ytd", "12m", "24m", "custom"}
        value = v.strip().lower()
        if value not in allowed:
            raise ValueError(
                f"TRANSACTION_HISTORY_MODE must be one of {sorted(allowed)}"
            )
        return value

    @field_validator("BALANCE_EGRESS_PROXY")
    @classmethod
    def validate_egress_proxy(cls, v: str) -> str:
        value = v.strip()
        if not value:
            return ""
        try:
            parts = urlsplit(value)
            port = parts.port
        except ValueError:
            port = None
            parts = urlsplit("")
        if (
            parts.scheme != "http"
            or not parts.hostname
            or not port
            or parts.username is not None
            or parts.path not in ("", "/")
            or parts.query
            or parts.fragment
        ):
            raise ValueError(
                "BALANCE_EGRESS_PROXY must be http://host:port, the egress proxy's address, "
                "with no credentials or path."
            )
        return f"http://{parts.netloc}"

    @field_validator("BALANCE_DEPLOYMENT")
    @classmethod
    def validate_deployment(cls, v: str) -> str:
        value = v.strip().lower()
        if value not in {"selfhost", "cloud"}:
            raise ValueError("BALANCE_DEPLOYMENT must be 'selfhost' or 'cloud'")
        return value

    @field_validator("SECRET_KEY")
    @classmethod
    def validate_secret_key(cls, v: str) -> str:
        # Refuse an obviously non-random key; healing a placeholder install is the rotation
        # tool's job (it re-encrypts under a fresh key).
        reason = secret_key_weakness(v)
        if reason:
            raise ValueError(
                f"{reason} On an existing install run `python -m scripts.rotate_secret --auto` "
                "on the host (it re-encrypts 2FA + notification secrets under a fresh key) or "
                "re-run the updater; fresh installs get a real key from install.sh."
            )
        return v

    @field_validator("ENABLE_BANKING_APP_ID")
    @classmethod
    def validate_enable_banking_app_id(cls, v: str) -> str:
        # Empty is a state, not an error (#2251): an install that syncs through SimpleFIN, or a
        # fresh one before its owner enters an id in Settings, starts and reads as "Enable Banking
        # is not configured" (`eb_app_id_configured`); the client refuses to be built without one.
        if not v or not v.strip():
            return ""
        return v

    @field_validator("ENABLE_BANKING_CERT_PATH")
    @classmethod
    def validate_enable_banking_cert_path(cls, v: Path) -> Path:
        # Item 7.3 — tolerate missing cert until the first upload (chicken-and-egg
        # on a fresh install before POST /system/cert). If the file does exist,
        # it must have mode 0600 (owner read/write only).
        if not v.exists():
            return v
        try:
            mode = v.stat().st_mode & 0o777
        except OSError as exc:
            # Item 7.3 — an unreadable stat() is a real error, not skippable.
            raise ValueError(f"Could not read permissions of {v}: {exc}") from exc
        if mode & 0o077:
            raise ValueError(
                f"Certificate file {v} has insecure permissions {oct(mode)}; "
                "expected 0600 (group/other access forbidden)."
            )
        return v

    @field_validator("TRANSFER_MATCH_WINDOW_DAYS")
    @classmethod
    def validate_match_window(cls, v: int) -> int:
        if not (0 <= v <= 7):
            raise ValueError("TRANSFER_MATCH_WINDOW_DAYS must be between 0 and 7")
        return v

    @field_validator("SYNC_INTERVAL_HOURS")
    @classmethod
    def validate_sync_interval_hours(cls, v: int) -> int:
        # Item 6.5 — an interval of 0/negative breaks APScheduler IntervalTrigger.
        if not (1 <= v <= 168):
            raise ValueError("SYNC_INTERVAL_HOURS must be between 1 and 168")
        return v

    @field_validator("TRANSACTION_HISTORY_DAYS")
    @classmethod
    def validate_transaction_history_days(cls, v: int) -> int:
        if not (30 <= v <= 3650):
            raise ValueError("TRANSACTION_HISTORY_DAYS must be between 30 and 3650")
        return v

    @field_validator("TRANSACTION_SYNC_OVERLAP_DAYS")
    @classmethod
    def validate_transaction_sync_overlap_days(cls, v: int) -> int:
        if not (0 <= v <= 60):
            raise ValueError("TRANSACTION_SYNC_OVERLAP_DAYS must be between 0 and 60")
        return v

    @field_validator("INSTALLATION_COUNTRY")
    @classmethod
    def validate_installation_country(cls, v: str) -> str:
        from app.core import region

        v = (v or "").strip().upper()
        if not region.is_country(v):
            raise ValueError("INSTALLATION_COUNTRY must be an ISO 3166-1 alpha-2 country code")
        return v

    @field_validator("INSTALLATION_TIMEZONE")
    @classmethod
    def validate_installation_timezone(cls, v: str) -> str:
        from app.core import region

        v = (v or "").strip()
        if not region.is_timezone(v):
            raise ValueError("INSTALLATION_TIMEZONE must be an IANA timezone name, e.g. Europe/Amsterdam")
        return v

    @field_validator("SALARY_DAY")
    @classmethod
    def validate_salary_day(cls, v: int) -> int:
        if not (1 <= v <= 31):
            raise ValueError("SALARY_DAY must be between 1 and 31")
        return v

    @field_validator("ASSISTANT_PROVIDER")
    @classmethod
    def validate_assistant_provider(cls, v: str) -> str:
        v = (v or "").strip().lower()
        if v and v not in {"anthropic", "openai", "ollama"}:
            raise ValueError(
                "ASSISTANT_PROVIDER must be empty or one of: anthropic, openai, ollama"
            )
        return v

    @field_validator("TRUSTED_PROXY_IPS")
    @classmethod
    def validate_trusted_proxy_ips(cls, v: str) -> str:
        # A RANGE OF EVERY ADDRESS REFUSES THE START (#1383): a hand-written `.env` value meets no
        # save, and trusting every peer about the visitor's address is not worth a journal warning.
        from app.core.client_ip import trusts_every_address

        for part in v.split(","):
            entry = part.strip()
            if not entry:
                continue
            try:
                net = ipaddress.ip_network(entry, strict=False)
            except ValueError:
                continue
            if trusts_every_address(net):
                raise ValueError(
                    f"TRUSTED_PROXY_IPS contains '{entry}', a range of every address: any visitor "
                    "could name their own address and host. Remove it from backend/.env and list "
                    "only your reverse proxy's own address."
                )
        return v

    @field_validator("SALARY_DETECT_WINDOW_DAYS")
    @classmethod
    def validate_salary_detect_window_days(cls, v: int) -> int:
        if not (0 <= v <= 15):
            raise ValueError("SALARY_DETECT_WINDOW_DAYS must be between 0 and 15")
        return v

    @field_validator("SESSION_ABSOLUTE_TIMEOUT_MINUTES")
    @classmethod
    def validate_session_absolute_timeout(cls, v: int) -> int:
        if not (5 <= v <= 43200):  # 5 min .. 30 days
            raise ValueError("SESSION_ABSOLUTE_TIMEOUT_MINUTES must be between 5 and 43200")
        return v

    @field_validator("SESSION_IDLE_TIMEOUT_MINUTES")
    @classmethod
    def validate_session_idle_timeout(cls, v: int) -> int:
        if not (1 <= v <= 43200):
            raise ValueError("SESSION_IDLE_TIMEOUT_MINUTES must be between 1 and 43200")
        return v

    @field_validator("LOGIN_MAX_FAILED_ATTEMPTS")
    @classmethod
    def validate_login_max_failed_attempts(cls, v: int) -> int:
        if not (1 <= v <= 100):
            raise ValueError("LOGIN_MAX_FAILED_ATTEMPTS must be between 1 and 100")
        return v

    @field_validator("LOGIN_LOCKOUT_MINUTES")
    @classmethod
    def validate_login_lockout_minutes(cls, v: int) -> int:
        if not (1 <= v <= 1440):
            raise ValueError("LOGIN_LOCKOUT_MINUTES must be between 1 and 1440")
        return v

    @field_validator("ASSISTANT_RATE_LIMIT_PER_MINUTE")
    @classmethod
    def validate_assistant_rate_limit(cls, v: int) -> int:
        if not (0 <= v <= 1000):
            raise ValueError("ASSISTANT_RATE_LIMIT_PER_MINUTE must be between 0 and 1000")
        return v

    @field_validator("ASSISTANT_DAILY_CALL_CAP")
    @classmethod
    def validate_assistant_daily_call_cap(cls, v: int) -> int:
        if not (0 <= v <= 100000):
            raise ValueError("ASSISTANT_DAILY_CALL_CAP must be between 0 and 100000")
        return v

    @field_validator("ASSISTANT_DIGEST_DAILY_CALL_CAP")
    @classmethod
    def validate_assistant_digest_daily_call_cap(cls, v: int) -> int:
        if not (0 <= v <= 100000):
            raise ValueError("ASSISTANT_DIGEST_DAILY_CALL_CAP must be between 0 and 100000")
        return v

    @field_validator("ASSISTANT_AGENT_BUDGET_SECONDS")
    @classmethod
    def validate_assistant_agent_budget(cls, v: int) -> int:
        if not (0 <= v <= 600):
            raise ValueError("ASSISTANT_AGENT_BUDGET_SECONDS must be between 0 and 600")
        return v

    @field_validator("ASSISTANT_HISTORY_RETENTION_DAYS")
    @classmethod
    def validate_assistant_history_retention_days(cls, v: int) -> int:
        if not (0 <= v <= 3650):
            raise ValueError("ASSISTANT_HISTORY_RETENTION_DAYS must be between 0 and 3650")
        return v

    @field_validator("ENVIRONMENT")
    @classmethod
    def validate_environment(cls, v: str) -> str:
        env = (v or "").strip().lower()
        if env not in {"development", "production"}:
            raise ValueError("ENVIRONMENT must be 'development' or 'production'")
        return env

    @field_validator("LOG_FORMAT")
    @classmethod
    def validate_log_format(cls, v: str) -> str:
        log_format = (v or "").strip().lower()
        if log_format not in {"text", "json"}:
            raise ValueError("LOG_FORMAT must be 'text' or 'json'")
        return log_format

    @model_validator(mode="after")
    def validate_production_cors(self) -> Settings:
        if self.ENVIRONMENT != "production":
            return self

        insecure_origins = {
            origin
            for origin in self.CORS_ORIGINS
            if origin == "*"
            or "localhost" in origin.lower()
            or "127.0.0.1" in origin
        }

        if insecure_origins:
            joined = ", ".join(sorted(insecure_origins))
            raise ValueError(
                "CORS_ORIGINS contains insecure development origins for production: "
                f"{joined}"
            )

        return self

    @model_validator(mode="after")
    def validate_production_api_token(self) -> Settings:
        """Item 7.1 — API_TOKEN required in production to protect the API."""
        if self.ENVIRONMENT != "production":
            return self
        if not self.API_TOKEN or len(self.API_TOKEN) < 32:
            raise ValueError(
                "API_TOKEN must be set and at least 32 characters in production."
            )
        return self

    @model_validator(mode="after")
    def validate_setup_token(self) -> Settings:
        """A setup token short enough to guess would hand the account to the guesser (#2467), and
        one the welcome link cannot carry (the setup screen takes 32 to 256 of A-Z a-z 0-9 _ - from
        the link) would lock its customer out: either refuses the start."""
        if self.SETUP_TOKEN and not re.fullmatch(r"[A-Za-z0-9_-]{32,256}", self.SETUP_TOKEN):
            raise ValueError(
                "SETUP_TOKEN, when set, must be 32 to 256 characters of A-Z, a-z, 0-9, _ and -."
            )
        return self

    @field_validator("BALANCE_VOLUME_QUOTA_BYTES", mode="before")
    @classmethod
    def validate_volume_quota(cls, v: str | int | None) -> int | None:
        if v is None or (isinstance(v, str) and not v.strip()):
            return None
        if isinstance(v, bool) or not isinstance(v, (str, int)):
            raise ValueError("BALANCE_VOLUME_QUOTA_BYTES must be a whole number of bytes.")
        try:
            val = int(v)
        except (ValueError, TypeError):
            raise ValueError("BALANCE_VOLUME_QUOTA_BYTES must be a whole number of bytes.") from None
        if val < 0:
            raise ValueError("BALANCE_VOLUME_QUOTA_BYTES cannot be below 0.")
        return val or None

    @model_validator(mode="after")
    def validate_cloud_deployment(self) -> Settings:
        """A cloud tenant follows from BALANCE_DEPLOYMENT=cloud alone (#2208); what contradicts it
        refuses the start, so a tenant the stack set up wrong is an unhealthy container, not one
        that serves."""
        if self.BALANCE_DEPLOYMENT != "cloud":
            return self
        if "OPERATOR_ACTIONS" in self.model_fields_set and self.OPERATOR_ACTIONS:
            raise ValueError(
                "OPERATOR_ACTIONS=true contradicts BALANCE_DEPLOYMENT=cloud: a cloud tenant has no "
                "operator on the box. Remove the line."
            )
        self.OPERATOR_ACTIONS = False
        # The hosting side's nightly off-machine copy is the tenant's backup; a ring of seven in its
        # own volume would outgrow it. The download stays.
        if "AUTO_BACKUP_ENABLED" in self.model_fields_set and self.AUTO_BACKUP_ENABLED:
            raise ValueError(
                "AUTO_BACKUP_ENABLED=true contradicts BALANCE_DEPLOYMENT=cloud: the hosting side "
                "backs a tenant up off the machine, and the daily copies would fill its volume. "
                "Remove the line."
            )
        self.AUTO_BACKUP_ENABLED = False
        if self.ENVIRONMENT != "production":
            raise ValueError(
                "BALANCE_DEPLOYMENT=cloud needs ENVIRONMENT=production: a tenant is on the internet."
            )
        if self.DEMO_INSTANCE:
            raise ValueError("BALANCE_DEPLOYMENT=cloud takes no DEMO_INSTANCE=true.")
        # Only a self-hosted box or the project's own site serves the landing or updates in place (#2328).
        if self.LANDING_PAGE:
            raise ValueError("BALANCE_DEPLOYMENT=cloud takes no LANDING_PAGE=true. Remove the line.")
        if "SELF_UPDATE_UNIT_NAME" in self.model_fields_set:
            raise ValueError(
                "BALANCE_DEPLOYMENT=cloud takes no SELF_UPDATE_UNIT_NAME: the hosting side updates "
                "a tenant's image. Remove the line."
            )
        # The bank's return address is the hosting side's (#2329): from the tenant's environment, never
        # saved by the customer, never the placeholder or an address on the tenant's own loopback.
        if not tenant_return_address_ok(self.ENABLE_BANKING_REDIRECT_URL):
            raise ValueError(
                "BALANCE_DEPLOYMENT=cloud needs ENABLE_BANKING_REDIRECT_URL, the tenant's own "
                "https address ending in /api/v1/sync/callback: where a bank returns the customer."
            )
        if len(self.CLOUD_STATUS_TOKEN) < 32:
            raise ValueError(
                "BALANCE_DEPLOYMENT=cloud needs CLOUD_STATUS_TOKEN, at least 32 characters: the "
                "token the hosting side's waker reads the background status with."
            )
        entries = {part.strip() for part in self.TRUSTED_PROXY_IPS.split(",")}
        if not {"127.0.0.1", "::1"} <= entries:
            raise ValueError(
                "BALANCE_DEPLOYMENT=cloud needs TRUSTED_PROXY_IPS to keep 127.0.0.1 and ::1: the "
                "dashboard's own proxy reaches the backend over loopback."
            )
        proxy_networks = []
        for entry in entries:
            try:
                proxy_networks.append(ipaddress.ip_network(entry, strict=False))
            except ValueError:
                continue
        if not any(not net.is_loopback for net in proxy_networks):
            raise ValueError(
                "BALANCE_DEPLOYMENT=cloud needs TRUSTED_PROXY_IPS to name the proxy's network as "
                "an address or CIDR: without it every visitor shares the proxy's address."
            )
        self._take_mail_server_from_the_environment()
        environment = {name.upper(): value for name, value in os.environ.items()}
        self.BALANCE_EGRESS_PROXY = type(self).validate_egress_proxy(
            environment.get("BALANCE_EGRESS_PROXY", "")
        )
        self.REPORT_RENDERER_URL = environment.get("REPORT_RENDERER_URL", "")
        renderer = urlsplit(self.REPORT_RENDERER_URL.strip())
        if self.REPORT_RENDERER_URL.strip() and (
            renderer.scheme not in {"http", "https"} or not renderer.hostname
        ):
            raise ValueError(
                "REPORT_RENDERER_URL must be an http:// or https:// address with a host: the "
                "renderer the reports print on."
            )
        # The bearer token goes in clear only on the hosting side's own network (#2543): loopback,
        # RFC 1918, IPv6 unique-local or a single-label name (`http://renderer:3000`). A numeric
        # label (`http://134744072`) is an IPv4 address to the resolver: refused.
        if renderer.scheme == "http" and renderer.hostname:
            host = renderer.hostname
            try:
                address = ipaddress.ip_address(host)
            except ValueError:
                inner = bool(re.fullmatch(r"[a-z_][a-z0-9_-]{0,62}", host))
            else:
                inner = address.is_loopback or any(address in net for net in _INNER_NETWORKS)
            if not inner:
                raise ValueError(
                    "REPORT_RENDERER_URL must be an https:// address: http:// only reaches a "
                    "loopback, private (10/8, 172.16/12, 192.168/16, fc00::/7) or single-label host."  # balance:allow-host
                )
        self.FORGOT_PASSWORD_URL = environment.get("FORGOT_PASSWORD_URL", "").strip()
        forgot = urlsplit(self.FORGOT_PASSWORD_URL)
        if self.FORGOT_PASSWORD_URL and (forgot.scheme != "https" or not forgot.hostname):
            raise ValueError(
                "FORGOT_PASSWORD_URL must be an https:// address with a host: the hosting side's "
                "recovery form the sign-in page links to."
            )
        # From the process environment only: neither `.env` nor a database row can change the list.
        self.BALANCE_FIXED_SETTINGS = _fixed_settings_list(
            environment.get("BALANCE_FIXED_SETTINGS", "")
        )
        return self

    def _take_mail_server_from_the_environment(self) -> None:
        """On a cloud tenant the hosting side provides outgoing mail (#2328): the SMTP_* values
        are the process environment's, or the field's default. A `.env` line or a row saved in
        `app_settings` never reaches them, so the customer cannot point the hosting side's mail
        account at a server of their choosing. The password may come from SMTP_PASS_FILE."""
        environment = {name.upper(): value for name, value in os.environ.items()}
        fields = type(self).model_fields
        for name in ("SMTP_HOST", "SMTP_USER", "SMTP_PASS", "SMTP_FROM", "SMTP_PASS_FILE"):
            setattr(self, name, environment.get(name, fields[name].default))
        port = environment.get("SMTP_PORT", "").strip()
        try:
            self.SMTP_PORT = int(port) if port else fields["SMTP_PORT"].default
        except ValueError:
            raise ValueError("SMTP_PORT must be a whole number.") from None
        hosting_side = environment.get("SMTP_HOST_HOSTING_SIDE", "").strip().lower()
        if hosting_side not in ("", "true", "false"):
            raise ValueError("SMTP_HOST_HOSTING_SIDE must be true or false.")
        self.SMTP_HOST_HOSTING_SIDE = hosting_side == "true"
        for name in ("SMTP_HOSTED_PER_HOUR", "SMTP_HOSTED_PER_DAY", "SMTP_HOSTED_RECIPIENTS_PER_DAY"):
            raw = environment.get(name, "").strip()
            try:
                limit = int(raw) if raw else fields[name].default
            except ValueError:
                raise ValueError(f"{name} must be a whole number of 1 or more.") from None
            if limit < 1:
                raise ValueError(f"{name} must be a whole number of 1 or more.")
            setattr(self, name, limit)
        if not self.SMTP_PASS_FILE:
            return
        if self.SMTP_PASS:
            raise ValueError("Set SMTP_PASS or SMTP_PASS_FILE, not both.")
        try:
            self.SMTP_PASS = Path(self.SMTP_PASS_FILE).read_text(encoding="utf-8").rstrip("\r\n")
        except (OSError, UnicodeDecodeError):
            raise ValueError("SMTP_PASS_FILE names a file that cannot be read.") from None

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """The stock sources in the stock order, with `.env` read as written (#1613).

        HERE AND NOT BESIDE `model_config`: `gen_env_example.py` reads this class as text and stops
        at the first method, so one above the fields would hide them from `.env.example`. The
        literal reader is rebuilt from the stock one's own options, so `Settings(_env_file=…)`
        still reads the file it names.
        """
        assert isinstance(dotenv_settings, DotEnvSettingsSource)
        literal = _LiteralDotEnvSettingsSource(
            settings_cls,
            env_file=dotenv_settings.env_file,
            env_file_encoding=dotenv_settings.env_file_encoding,
            dotenv_filtering=dotenv_settings.dotenv_filtering,
            case_sensitive=dotenv_settings.case_sensitive,
            env_prefix=dotenv_settings.env_prefix,
            env_prefix_target=dotenv_settings.env_prefix_target,
            env_nested_delimiter=dotenv_settings.env_nested_delimiter,
            env_nested_max_split=dotenv_settings.env_nested_max_split,
            env_ignore_empty=dotenv_settings.env_ignore_empty,
            env_parse_none_str=dotenv_settings.env_parse_none_str,
            env_parse_enums=dotenv_settings.env_parse_enums,
        )
        return init_settings, env_settings, literal, file_secret_settings


# DB-backed settings overlay: what the settings UI saves is `app_settings` rows, so `.env` keeps
# secrets + bootstrap. `app/services/settings_store.py` loads them here at startup and on every
# change; get_settings() layers code defaults <- `.env` <- DB overrides, coerced by Pydantic.
_DB_OVERRIDES: dict[str, str] = {}



def _fixed_settings_list(raw: str) -> str:
    """BALANCE_FIXED_SETTINGS as the names it holds, upper case, sorted and comma-joined (#2331).

    A name that is not a DB-managed setting refuses the start: a typo would otherwise leave the key
    the customer's without a word. The error never quotes the entry, since a token pasted into the
    list can read as a name as well as any setting does; it names the DB-managed settings instead.
    """
    # Here and not at the top: settings_store imports this module.
    from app.services.settings_store import DB_MANAGED_KEYS

    names: set[str] = set()
    for part in raw.split(","):
        name = part.strip().upper()
        if not name:
            continue
        if name not in DB_MANAGED_KEYS:
            raise ValueError(
                "BALANCE_FIXED_SETTINGS holds an entry that is not a setting the dashboard saves "
                f"in the database; those are: {', '.join(sorted(DB_MANAGED_KEYS))}."
            )
        names.add(name)
    return ",".join(sorted(names))


def fixed_by_hosting_side(settings: Settings) -> frozenset[str]:
    """The DB-managed settings the hosting side fixes (#2331): BALANCE_FIXED_SETTINGS on a cloud
    tenant, none on a self-hosted installation."""
    if settings.BALANCE_DEPLOYMENT != "cloud":
        return frozenset()
    return frozenset(name for name in settings.BALANCE_FIXED_SETTINGS.split(",") if name)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Cached singleton settings instance (`.env` + defaults + DB overrides).

    A key the hosting side fixes (`fixed_by_hosting_side`) takes no DB override: the settings are
    built again without its row, so a saved or restored `app_settings` row never replaces the
    environment's value (#2331)."""
    overrides = dict(_DB_OVERRIDES)
    while overrides:
        try:
            settings = Settings(**overrides)
        except Exception as exc:
            # A BAD ROW IS LEFT OUT ON ITS OWN (#2026), named in the log; an error no row explains
            # falls back to `.env` alone rather than taking the app down.
            errors = exc.errors() if isinstance(exc, ValidationError) else []
            bad = {str(e["loc"][0]) for e in errors if e["loc"] and e["loc"][0] in overrides}
            if not bad:
                logging.getLogger(__name__).exception(
                    "Invalid DB settings override(s); using `.env`-only settings."
                )
                break
            for key in sorted(bad):
                logging.getLogger(__name__).warning(
                    "The stored setting %s is invalid and ignored; its `.env` value applies.", key
                )
                del overrides[key]
            continue
        fixed = sorted(fixed_by_hosting_side(settings) & overrides.keys())
        if not fixed:
            return settings
        for key in fixed:
            logging.getLogger(__name__).info(
                "The stored setting %s is ignored: the hosting side fixes it.", key
            )
            del overrides[key]
    return Settings()


def apply_db_overrides(overrides: dict[str, str]) -> None:
    """Replace the in-memory DB override layer and refresh the settings cache."""
    _DB_OVERRIDES.clear()
    _DB_OVERRIDES.update(overrides)
    get_settings.cache_clear()
