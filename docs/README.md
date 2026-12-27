# Balance — documentation index

Two tracks, depending on why you are here.

## Running Balance yourself (self-hosting)

Start with the root [README](../README.md) — requirements, the install one-liner, first run and
updating. The operator handbook lives in [self-hosting/](self-hosting/), with the
monitoring/SLO runbooks in [ops/](ops/):

| Guide | What it covers |
|---|---|
| [self-hosting/install.md](self-hosting/install.md) | Installing Balance — requirements, the one-liner vs. clone-and-run, what the installer actually does, where the data lives, ports & firewall, low-memory hosts. |
| [self-hosting/first-run.md](self-hosting/first-run.md) | First run — the three-step setup wizard (password, mandatory TOTP, one-time recovery codes) and what to do right after. |
| [self-hosting/enable-banking.md](self-hosting/enable-banking.md) | Create an Enable Banking developer account and link your first bank (PSD2 AIS). |
| [self-hosting/import-statements.md](self-hosting/import-statements.md) | Bank-statement import — what the dialog parses (ING CSV, ABN AMRO and ICS PDF statements, CAMT.053, MT940, OFX and QFX, and other banks' CSVs by their headers), duplicate protection, undoing an import, the one-step API. |
| [self-hosting/configuration.md](self-hosting/configuration.md) | Generated settings reference — every `backend/.env` variable, the app-managed keys, and the operator variables outside `.env`. |
| [self-hosting/expose.md](self-hosting/expose.md) | Remote access — reverse proxy / TLS / VPN, forwarding headers, and the WebAuthn / Enable Banking changes for a new origin. |
| [self-hosting/copilot.md](self-hosting/copilot.md) | The AI copilot — the local engine, optional LLM providers (incl. Ollama, on this box by default), exactly what leaves the box, and the cost/abuse guardrails. |
| [self-hosting/phone-shortcuts.md](self-hosting/phone-shortcuts.md) | Phone shortcuts — the Android long-press menu, and a Siri Shortcut that reads a figure with a read-only API key. Also states plainly which native niceties a PWA cannot have. |
| [self-hosting/notifications.md](self-hosting/notifications.md) | Notifications & alerts — in-app alerts, web push, Telegram/… channels, email, and how an operator sees a failed unit. |
| [self-hosting/releases-and-versioning.md](self-hosting/releases-and-versioning.md) | Versioning & releases — the version string git derives from the nearest tag, how release notes are written and generated ([releases/](releases/README.md)), what a tagged release contains. |
| [self-hosting/faq.md](self-hosting/faq.md) | FAQ — single-user by design, banks & countries, Docker, demo credentials, encryption, data export, AGPL & commercial use, Balance Cloud. |
| [self-hosting/updating.md](self-hosting/updating.md) | Updating — the `apply_update.sh` path with smoke-gated rollback, the honest half-applied failure mode, and recovery. |
| [self-hosting/locked-out.md](self-hosting/locked-out.md) | Locked out — the recovery ladder from the 15-minute lock down to the host-side 2FA/password reset. |
| [self-hosting/troubleshooting.md](self-hosting/troubleshooting.md) | Symptom-first triage — services & journals, `/health` semantics, port conflicts, `.env` errors, migrations, builds, logs. |
| [self-hosting/uninstall.md](self-hosting/uninstall.md) | Uninstalling — what to save first, every trace the installer leaves and how to remove it, or how to park an install instead. |
| [self-hosting/backup-and-recovery.md](self-hosting/backup-and-recovery.md) | Backups & disaster recovery — the artifacts to keep (DB + `.env`/`SECRET_KEY` + Enable Banking cert), verifying backups, off-host copies, `SECRET_KEY` rotation, 2FA recovery, full-host rebuild. |
| [ops/uptime-monitoring.md](ops/uptime-monitoring.md) | External uptime monitoring — off-box checks (serving chain, DB health, consent expiry, backup heartbeat). |
| [ops/slo.md](ops/slo.md) | The availability target (99.5 % over rolling 30 days) and how it is measured. |

**The end-user manual is the in-app help:** the 28 pages under [help/](help/) (budgets, rules,
transfer detection, balances and the rest of the in-app experience) are rendered into the app at
`/help` by `frontend/scripts/gen-help.mjs`. They are not listed in the table above because they are
written for the reader of the app, not for its operator. The [live demo](https://demo.meetbalance.app)
shows the app itself.

## Working on Balance (contributing)

Start with [CONTRIBUTING.md](../CONTRIBUTING.md) — setup, the quality gate, ground rules and PR
conventions. Then:

| File / dir | What it covers |
|---|---|
| [ARCHITECTURE.md](ARCHITECTURE.md) | High-level architecture and settled decisions — components, data flow, security & crypto model, transport. |
| [decisions.md](decisions.md) | Append-only ADR log — the *why* behind settled choices; new entries at the bottom, never rewritten. |
| [rules/](rules/README.md) | The Balance rule set — per-area conventions, pitfalls and gotchas (backend, frontend, security, copilot, imports, config…). |
| [enable-banking-api.md](enable-banking-api.md) | Enable Banking API reference — AIS-only summary restricted to what Balance uses. |
| [scripts.md](scripts.md) | Scripts index — every operational and gate script (`scripts/` + `backend/scripts/`), its purpose and audience. |
| [ops/incidents.md](ops/incidents.md) | Append-only incident log — root cause + prevention for every outage or deploy scare. |

The fast operational rules for AI agents live in [CLAUDE.md](../CLAUDE.md) at the repo root; it
routes each area to the matching `rules/` file.
