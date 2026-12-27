# Balance — Architecture

High-level architecture and settled decisions. For the fast operational rules see
[CLAUDE.md](../CLAUDE.md); for domain detail (pitfalls, gotchas) see `docs/rules/*.md`.

## Overview

Balance is a **self-hosted, single-user** personal-finance dashboard. It syncs bank accounts via
[Enable Banking](https://enablebanking.com) (PSD2 **AIS only** — read access, no payment
initiation) in Europe and the UK, and via the reader's own SimpleFIN Bridge subscription in the US
and Canada (read-only as well, #1795), classifies transactions with a rule engine, detects internal transfers, and shows
net worth, cashflow, budgets, reports, and a privacy-preserving AI copilot. It is not
multi-tenant and is not publicly hosted; it runs on one Linux host as two systemd services: the
frontend serves the LAN and proxies `/api/*` to the loopback-only backend — there is no separate
reverse proxy in the shipped setup (ADR-0005).

## Components

- **Backend** (`backend/app`) — Python 3.11, FastAPI, SQLAlchemy 2.0 async, Pydantic v2.
  - `main.py`: app factory + middleware (auth, security headers, request-ID, access log) + scheduler.
  - `api/v1/endpoints/*`: HTTP routes; all inject `Depends(get_db)` from `api/deps.py`.
  - `services/*`: business logic (sync, transfer matcher, categorization, assistant + assistant
    agent, reports, forecast, alerts, insights, FX, …).
  - `models/*` (SQLAlchemy declarative) · `schemas/*` (Pydantic) · `core/*` (config, database,
    timezone, redaction, constants, security).
- **Frontend** (`frontend/src`) — Next.js 16 App Router, React, TypeScript, TailwindCSS.
  - `app/*` pages · `components/*` (incl. `dashboard/` and a phone-only `mobile/` shell) ·
    `hooks/use-api.ts` (TanStack Query) · `lib/{api,types,utils}.ts` · `lib/i18n/messages/*` (22 locales).
- **Database** — a single SQLite file in WAL mode (`aiosqlite`), schema-managed by Alembic
  (`backend/alembic/versions/`). No separate DB server.
- **Deployment** — `balance.service` (backend :8000) + `balance-frontend.service` (frontend :3000).
  The frontend is deployed once per deploy (`install.sh` / `apply_update.sh`): the release's
  ready-made bundle, or a build where there is none (#2085); a bare `systemctl restart` only
  re-serves the prebuilt `.next`.

## Core data flow

1. **Sync** (`services/sync_service.py::sync_all_accounts`): for each authorized Enable Banking
   session → per account, fetch balances + paginated transactions (upsert by `entry_reference`),
   checkpoint per account, isolate per-account errors. A SimpleFIN Bridge round
   (`services/simplefin_sync.py`) lands its accounts and rows through the same upserts and the same
   same-booking check, in the same sync slot.
2. **Match** internal transfers (`transfer_matcher.py`), then **categorize** (`categorization.py`,
   skips manual overrides), then **snapshot** net worth for the day.
3. **Net worth** is computed by the single formula `net_worth.compute_net_worth_in_base` (exactly, in
   the installation's base; `sync_service.compute_net_worth_eur` is its float view) — used by both
   the daily snapshot and live dashboard reads, so today's figure matches the historical series.
4. **Reads**: dashboard/report endpoints aggregate with `today_local()` (the installation's timezone, #1799) and
   FX-convert per currency via `services/fx.py`.
5. **Auth**: every `/api/v1/*` route is behind `enforce_auth` — a session cookie (browser SPA) or
   the machine `API_TOKEN`; unsafe methods require a CSRF token.
6. **Duplicate soft-merge (ADR-0013)**: a transaction confirmed as a duplicate (or, since #1455,
   one an import or a sync recognised on arrival as a second copy from another source) gets
   `duplicate_of_id` set (reversible, never hard-deleted). Every consumer above excludes
   soft-merged rows — transfer matching, categorization/learning, money aggregation, dashboards,
   reports and the assistant all filter `duplicate_of_id IS NULL`, so a hidden duplicate counts
   nowhere until unmerged.

## Settled architectural decisions

- **Single-user, self-hosted, AIS-only.** No multi-tenant code paths; no payment initiation (no
  PISP licence). Household/multi-user is deliberately deferred (single-user by design).
- **SQLite (WAL), one file, Alembic-migrated.** Fits a single-user host; simple backup/restore.
- **Money becomes exact (ADR-0045, 2026-09-30):** minor units in the database, `Money` with
  `Decimal` in Python, commercial rounding once per figure, and a base currency per installation,
  converted module by module until the contract step (#1852). Until then the code not yet
  converted is stored as `Float` under ADR-0003 (re-affirmed 2026-07-13): exact to the cent ≤ €1M,
  balances round to 2dp, and the only exact `==` on money are fail-safe SQL matches on same-origin
  values. Reconciliation, a split and a transfer's two legs compare exactly, to the smallest unit of
  the currency, since #1849 (they compared within €0.005). Rationale in
  [`docs/rules/deferred-issues.md`](rules/deferred-issues.md).
- **DB-first Enable Banking session persistence** (`enable_banking_sessions*` tables); the legacy
  `eb_session.json` is a one-time bootstrap fallback only.
- **`today_local()` everywhere** for date logic (the installation's timezone — Europe/Amsterdam until one is chosen, #1799), never naive `date.today()`.
- **Routes commit manually** (`db.commit()`); FastAPI rolls back otherwise.
- **Dual AI copilot with a privacy invariant**: a deterministic local engine + an agentic cloud
  engine; all figures are computed locally and only *narrated* by the LLM, so amounts can't be
  hallucinated. Transaction rows leave the box only when explicitly enabled.
- **i18n**: `en` is the source language; **`nl` is hand-written native Dutch** (never
  machine-translated); the 22-locale dictionaries are code-split (only `en` is eager).
- **Mobile shell is chosen before the desktop layout** in `layout/authenticated-layout.tsx`, so
  `md+` desktop stays byte-identical.
- **Auth**: at most one user; Argon2id password hashing, single-use TOTP, optional passkeys (a
  sign-in of their own, and the app lock), server-side sessions with absolute + idle timeout and
  per-session CSRF.

## Security & crypto model

This describes the cryptography as implemented (`backend/app/core/security.py`,
`services/notification_channels.py`, `core/redaction.py`, `core/config.py`). It is deliberately
precise about what is *hashed*, what is *encrypted*, and what is *neither* — see the honesty note
at the end.

### Authentication and sessions

- **Password** — Argon2id (`argon2-cffi` secure defaults); verification is constant-time and
  outdated parameters trigger a transparent rehash.
- **2FA (TOTP)** — `pyotp`, ±1 time-step window for clock drift, and **single-use enforcement**:
  the matched 30-second step is persisted and a code whose step is not strictly newer than the
  last one consumed is rejected (no replay within its validity window).
- **Recovery codes** — 10 one-time codes, stored **Argon2id-hashed**.
- **Passkeys (optional)** — a WebAuthn passkey signs in on its own, without the password and the
  code: user verification is required, so one passkey is two factors, and its two routes are open
  and rate-limited per IP like the password login. It is refused until 2FA is set up. The same
  passkeys unlock the SPA's app lock. Adding one asks for the password and the current code;
  signing out everywhere, a new password and the host-side 2FA reset remove every passkey
  (ADR-0035).
- **Session tokens** — a 48-byte `secrets.token_urlsafe` value is the cookie; the database stores
  **only its SHA-256 hash**, so a database leak yields no usable session cookies. Sessions have an
  absolute + idle timeout and a per-session CSRF token (required on unsafe methods).
- **Login challenge** — the half-authenticated state between the password and TOTP steps is a
  stateless HMAC-SHA256 token (`base64(user_id:expiry:nonce:stamp).hmac`, keyed by `SECRET_KEY`, 5-minute
  TTL; the stamp is a keyed digest of the password hash, so a new password or signing out everywhere voids
  it, #2015); no DB row is needed.
- **Machine access** — a shared `API_TOKEN` (env var) for ops/monitoring, and named API keys
  stored **SHA-256-hashed** with a 12-character plaintext prefix kept for lookup/display.

```mermaid
sequenceDiagram
    participant U as Browser
    participant API as Backend
    participant DB as SQLite
    alt password and code
        U->>API: POST /auth/login (username, password)
        API->>DB: read password hash
        API->>API: Argon2id verify (constant-time)
        API-->>U: signed challenge (HMAC-SHA256, 5-min TTL)
        U->>API: POST /auth/login/totp (challenge, code)
        API->>API: verify TOTP (±1 step, single-use)
    else passkey
        U->>API: POST /auth/webauthn/login/options
        API->>DB: store a single-use challenge
        API-->>U: challenge (discoverable credential)
        U->>API: POST /auth/webauthn/login/verify (assertion, user verified)
        API->>DB: read the passkey's public key, verify the assertion
    end
    API->>DB: store SHA-256(session token) + CSRF token
    API-->>U: Set-Cookie: session = 48-byte random token
```

### Secret encryption at rest

A few specific secrets are encrypted with **Fernet** (AES-128-CBC + HMAC-SHA256). The Fernet keys
are derived from `SECRET_KEY` with **HKDF-SHA256** (32-byte output, no salt), using a distinct
`info` label per purpose for domain separation — so the four encrypted stores use independent keys:

- TOTP secrets → `info = "balance-totp-secret-v1"`
- Notification channel target URLs (e.g. `discord://…`) → `info = "balance-notification-channel-v1"`
- The SimpleFIN Bridge access URL → `info = "balance-simplefin-access-v1"` (#1998; it shared the TOTP
  secret's key before, and a row from then moves to its own at the next sync or rotation)
- The downloadable **encrypted backup** (`POST /system/backup/online` → a `.bkp` = Fernet-encrypted
  `tar.gz` of a consistent DB snapshot) → `info = "balance-backup-v1"`

One is an AES-256-GCM key rather than a Fernet key: `info = "balance-backup-server-slot-v1"` wraps the
random data key of every copy of the database in `data/backups/` (#2081, `services/backup_cipher.py`),
which the copy's header also holds under the recovery key's X25519 public half.

```mermaid
flowchart TD
    SK["SECRET_KEY (env)<br/>≥32 chars, not default<br/>validated at startup"]
    SK -->|"HKDF-SHA256<br/>info = totp-secret-v1"| KA[Fernet key A]
    SK -->|"HKDF-SHA256<br/>info = notification-channel-v1"| KB[Fernet key B]
    SK -->|"HKDF-SHA256<br/>info = backup-v1"| KC[Fernet key C]
    SK -->|"HKDF-SHA256<br/>info = simplefin-access-v1"| KD[Fernet key D]
    SK -->|HMAC-SHA256| KS[login-challenge signature]
    SK -->|"HKDF-SHA256<br/>info = ml-model-signature-v1"| KM[HMAC key M]
    SK -->|"HKDF-SHA256<br/>info = backup-server-slot-v1"| KE[AES-GCM key E]
    KA --> EA[TOTP secret ciphertext]
    KD --> ES[SimpleFIN access URL ciphertext]
    KB --> EB[notification target URL ciphertext]
    KC --> EC[encrypted .bkp backup download]
    KM --> EM[categorisation model signature]
    KE --> EE[server slot of every copy in data/backups]
```

One more HKDF key is a MAC key rather than a Fernet key: `info = "balance-ml-model-signature-v1"`
signs the categorisation model file (`categorization_model.pkl.hmac`), which is unpickled only when
that signature matches its bytes (#1770).

`SECRET_KEY` is validated at startup: it must not be the placeholder default and must be at least
32 characters. Rotate it with `cd backend && sudo setsid -w runuser -u balance -- .venv/bin/python -m scripts.rotate_secret`
(interactive; `--yes` skips the prompt — the `--auto` form only heals a placeholder/weak key and
no-ops on a real one) per ADR-0012: the two `SECRET_KEY`-encrypted columns (TOTP secret,
notification targets), the SimpleFIN access URL and the waitlist's own key (#2080) are decrypted
with the old key and re-encrypted with the new one in place, and the server slot of every copy in
`data/backups/` is wrapped again (#2081) — nothing is lost and no re-enrolment is needed. Sessions survive (keyless SHA-256), and so do the links in the waitlist's mails, which are
signed with the waitlist's key; only in-flight login challenges and previously exported `.bkp`
backups are invalidated — take a fresh backup after rotating. The categorisation model's
signature is invalidated too: the model is refused until the next sync retrains it.

### What is protected, and how

| Data | At rest | Primitive |
|---|---|---|
| Password, recovery codes | hashed | Argon2id |
| Session token, named API keys | hashed | SHA-256 |
| PSU identifier (`psu_id_hash`) | stored as delivered — Enable Banking hashes it on their side; the app hashes nothing here | — |
| TOTP secret | encrypted | Fernet (HKDF key A) |
| SimpleFIN Bridge access URL (`app_settings` row `simplefin.access_url`, #1795) | encrypted | Fernet (HKDF key A, `security.encrypt_secret`) |
| Notification channel target URLs | encrypted | Fernet (HKDF key B) |
| Downloadable online backup (`.bkp`) | encrypted | Fernet (HKDF key C) |
| Enable Banking private key / certificate | file on disk | **not encrypted** — mode `0600` enforced at startup |
| Every copy of the database on the host: `data/backups/` (daily, before an update, an install, a restore, a reset or repair, a rotation) | encrypted (#2081) | AES-256-GCM in chunks; the data key under HKDF key E (server slot) and the recovery key's X25519 half (recovery slot) |
| Off-site copy of the newest daily copy | encrypted | the recovery slot only, then rclone *crypt* (#1124, #2081) |
| Plain `/system/backup` download | plaintext | **not encrypted** — the downloader keeps it |
| Transactions, balances, accounts, EB `session_id` + `raw_payload` | plaintext | **not encrypted** — see below |

### Transport and logging

- The backend binds **loopback only** (`127.0.0.1:8000`); the frontend serves the LAN and proxies
  `/api/*` — there is no separate reverse proxy in the shipped setup.
- Strict security headers: CSP `default-src 'none'` on the API, HSTS in production, and
  `Cache-Control: no-store` on `/api`. Per-IP rate limiting on login/sync.
- **Log redaction** (`core/redaction.py`, wired as a logging filter incl. tracebacks, with uvicorn's
  own loggers routed through it) strips emails, IBANs, bearer tokens, URL-embedded credentials and
  `apikey=`-style parameters, SQL bound parameters, names, monetary amounts, Luhn-valid card
  numbers and E.164 phone numbers before anything is written to a log; the engine also runs with
  `hide_parameters=True`, and a stored `last_error` is redacted the same way (#1616).

### Honesty note — what is *not* encrypted

The **SQLite database is not encrypted at rest.** Financial data (transactions, balances,
accounts) and Enable Banking session state (`session_id`, `raw_payload`, which can contain PSU
metadata) are stored in plaintext in the DB file. The Enable Banking private key is a plaintext PEM
file. These are protected by **filesystem permissions** (owned by the non-root `balance` user), the
**hardened systemd sandbox**, and the **loopback-only** backend — not by encryption. An attacker
with read access to the host's disk or the `balance` user can read them. At-rest database
encryption is a possible future hardening step, not a current guarantee. Do not describe Balance as
storing bank data "encrypted at rest".

The **copies of the database on the host are encrypted** (#2081, `data/backups/`): each under a data
key the copy's header holds under a key derived from `SECRET_KEY` and, once the owner made one, under
the recovery key. That key in `.env` sits on the same host, so this protects a copied backup file,
not against whoever reads `.env`. The **off-host copy** of the newest one (`backup_offsite.sh`)
carries the recovery slot only, so `.env` does not open it, and is encrypted again by rclone *crypt*
on its way out: the script sends only to a remote of that type and refuses any other destination
(#1124). The **manual encrypted-backup download** (`POST /system/backup/online` → `.bkp`) is
Fernet-encrypted and safe to store on any drive (you need `SECRET_KEY` to restore it). So "backups
are encrypted" is true for every copy Balance keeps or sends, and not for the plain `/system/backup`
download, which the person downloading keeps.

## Where to read more

| Area | File |
|---|---|
| Backend internals, sync, net worth, matcher, categorisation, migrations | `docs/rules/backend-architecture.md` |
| Dashboard, budgets, alerts, forecast, investments/assets, subscriptions | `docs/rules/dashboard-and-features.md` |
| AI copilot (local + cloud), insights, providers, privacy | `docs/rules/copilot.md` |
| Frontend conventions, theme, mobile shell, i18n | `docs/rules/frontend.md` |
| Design tokens, palette, contrast/CVD numbers, the amount-sign rule | `docs/rules/design-system.md` |
| Import + reports + headless PDF | `docs/rules/import-and-reports.md` |
| Security, auth, sessions, 2FA/WebAuthn | `docs/rules/security.md` |
| Enable Banking / PSD2 AIS | `docs/rules/enable-banking.md` + `docs/enable-banking-api.md` |
| Tests, config/env, conventions | `docs/rules/config-and-conventions.md` |
| How a claim about this repo is made safe: measuring, assertions that cannot fail, acceptance sentences | `docs/rules/working-practice.md` |
| Known deferred decisions | `docs/rules/deferred-issues.md` |
| Decision log (why, append-only) | `docs/decisions.md` |
