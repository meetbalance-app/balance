# Balance

### See what's left before you spend it.

[![License: AGPL-3.0](https://img.shields.io/badge/License-AGPL--3.0-2b271e.svg)](LICENSE)
[![CI](https://github.com/meetbalance-app/balance/actions/workflows/ci.yml/badge.svg)](https://github.com/meetbalance-app/balance/actions/workflows/ci.yml)
[![Live demo](https://img.shields.io/badge/demo-live-556B57)](https://demo.meetbalance.app)

<p align="center">
  <img src="landing/public/screenshots/dashboard.png" alt="Balance dashboard — light" width="49%" />
  <img src="landing/public/screenshots/dashboard-dark.png" alt="Balance dashboard — dark" width="49%" />
</p>

Balance brings your checking, savings and credit cards together, sorts your transactions and asks
about the ones it can't be sure of, and shows what you can still spend this month. It is a personal
finance dashboard you run on your own server — net worth, cash flow, envelopes, upcoming bills — and
your data stays in one SQLite file on your machine. No account, no telemetry.

Everything Balance does is on **[meetbalance.app](https://meetbalance.app)**.
You can **[try the live demo](https://demo.meetbalance.app)** before installing anything.

## Install

One command on a fresh Debian 12+ or Ubuntu 22.04+ server, as root or with `sudo`:

```bash
wget -qO- https://meetbalance.app/install.sh | bash
```

It installs everything, prints your dashboard URL, and a short wizard sets up your account and
two-factor login. The machine needs **3 GB of RAM and 2 CPUs**; the one-time frontend build is what sets that.

To update later:

```bash
sudo setsid -w runuser -u balance -- bash /opt/balance/scripts/apply_update.sh
```

An install from before the hardening, with no `balance` user yet, runs the same script as root
once, and that run hardens it ([updating](docs/self-hosting/updating.md)).

The [install guide](docs/self-hosting/install.md), [first run](docs/self-hosting/first-run.md)
and [updating](docs/self-hosting/updating.md) cover the details, including
[exposing Balance beyond your LAN](docs/self-hosting/expose.md).

## Getting transactions in

- **Statements** — ING CSV, ABN AMRO PDF, ICS credit-card PDF, CAMT.053, MT940, OFX and QFX in the app, and other banks' CSVs
  by their column headers. An import in the app shows every row before it writes one (the API's
  one-step import does not), re-importing the same file writes nothing, and an import can be
  undone. [Importing statements](docs/self-hosting/import-statements.md).
- **Live bank sync** — through [Enable Banking](https://enablebanking.com), with your own free
  developer key; read-only by construction. [Setting it up](docs/self-hosting/enable-banking.md).
  In the US and Canada through [SimpleFIN Bridge](https://beta-bridge.simplefin.org/), with your
  own subscription and setup token. [Setting it up](docs/self-hosting/simplefin.md).
- **By hand** — accounts and transactions you enter yourself.

## Your data

One local SQLite file. No telemetry. External services are contacted only for the features that
use them — bank sync and bank logos, exchange rates, price feeds, map tiles, the check for a new
release, and what you set up yourself: mail, push and notification channels, a copilot provider,
an off-site copy — and every one is listed under Settings → External services. The copilot
answers from your own figures; with no LLM provider configured nothing leaves your box. An encrypted backup download is built in.

A hosted version is on its way — details on [meetbalance.app](https://meetbalance.app).

## Under the hood

FastAPI and SQLite behind a Next.js frontend, as two sandboxed systemd services under a
non-root user. The REST API is documented on your own instance at `/api/scalar`.
[docs/](docs/README.md) is the operator handbook; [ARCHITECTURE.md](docs/ARCHITECTURE.md)
says how it is built and why. The app's own help is also on
[the wiki](https://github.com/meetbalance-app/balance/wiki), page for page.

## Contributing

Bugs and ideas go in [GitHub issues](https://github.com/meetbalance-app/balance/issues).
[CONTRIBUTING.md](CONTRIBUTING.md) has the setup and the quality gate — and one thing to know
first: small fixes merge as they arrive, larger changes are reviewed but held until a
Contributor License Agreement exists, so open an issue before starting anything big.

Security problems: not an issue, please — [SECURITY.md](SECURITY.md) has the private
disclosure process.

## License

Copyright (C) 2026 Mark Frelink. Released under [AGPL-3.0-only](LICENSE) — version 3 only, not
"or any later version"; see [NOTICE](NOTICE) and [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).

A separate commercial licence is available for use without the AGPL's source-disclosure
obligations: **licensing@meetbalance.app**.
