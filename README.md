<div align="center">

<picture>
  <source media="(prefers-color-scheme: light)" srcset="docs/images/icon-light.svg" />
  <img src="docs/images/icon-dark.svg" alt="" width="96" height="96" />
</picture>

# Balance

### See what's left before you spend it.

<p>
  <a href="https://meetbalance.app"><b>Website</b></a> &nbsp;·&nbsp;
  <a href="https://meetbalance.app/demo/"><b>Demo</b></a> &nbsp;·&nbsp;
  <a href="#install"><b>Install</b></a> &nbsp;·&nbsp;
  <a href="docs/README.md"><b>Docs</b></a> &nbsp;·&nbsp;
  <a href="https://github.com/meetbalance-app/balance/wiki"><b>Help</b></a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/dashboard-dark.webp" />
  <img src="docs/images/dashboard-light.webp" alt="The Balance dashboard: net worth, safe to spend, income, expenses and where the money went" width="100%" />
</picture>

</div>

Balance brings your checking, savings and credit cards together, sorts your transactions and asks
about the ones it can't be sure of, and shows what you can still spend this month. It runs on your
own server, and your data stays there. No account with us, no telemetry.

## Install

One command on a fresh Debian 12+ or Ubuntu 22.04+ server with 3 GB of RAM and 2 CPUs, as root or
with `sudo`:

```bash
wget -qO- https://meetbalance.app/install.sh | bash
```

It prints the address of your dashboard, and a short wizard does the rest. More in the
[install guide](docs/self-hosting/install.md) and [first run](docs/self-hosting/first-run.md).

## What you get

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/phone-dark.webp" />
  <img src="docs/images/phone-light.webp" alt="Balance on a phone: what is safe to spend today" width="30%" align="right" />
</picture>

- **Safe to spend** — what your checking accounts hold, minus this month's bills and your credit cards.
- **Envelopes** — a budget per category, with what is left rolling over.
- **Bills and subscriptions** — found in your transactions, with what is still to come.
- **Net worth** — accounts, investments, property and loans in one line.
- **Insights** — what stood out this month against what is normal for you.
- **On your phone** — the same Balance, laid out for a small screen.

Your transactions come in three ways:

- **From your bank** — read-only, through [Enable Banking](docs/self-hosting/enable-banking.md) in
  Europe and the UK, or [SimpleFIN Bridge](docs/self-hosting/simplefin.md) in the US and Canada.
- **From a file** — CSV, CAMT.053, MT940, OFX, QFX and a few banks' PDFs
  ([which ones](docs/self-hosting/import-statements.md)).
- **By hand** — when you would rather type them in.

<br clear="right" />

| Insights | Envelopes |
|---|---|
| ![Insights: a frugal month, with what came in, went out and stayed](docs/images/insights.webp) | ![Envelopes: what is budgeted, spent and still available](docs/images/budgets.webp) |

<sub>The pictures show an invented household.</sub>

## Your data

Everything is in one SQLite file on your machine, with an encrypted backup built in. Balance
contacts an outside service only for a feature that needs it, such as bank sync or exchange rates,
and Settings → External services lists every one.

## Updating

```bash
sudo setsid -w runuser -u balance -- bash /opt/balance/scripts/apply_update.sh
```

An install from before the hardening, with no `balance` user yet, runs the same script as root
once; [updating](docs/self-hosting/updating.md) says how.

## Contributing

Found a bug or have an idea? Open an [issue](https://github.com/meetbalance-app/balance/issues).
[CONTRIBUTING.md](CONTRIBUTING.md) has the setup; open an issue first when you plan something big.
Report a security problem privately, as [SECURITY.md](SECURITY.md) describes. How Balance is built
is in [ARCHITECTURE.md](docs/ARCHITECTURE.md).

## License

Copyright (C) 2026 Mark Frelink. [AGPL-3.0-only](LICENSE); see [NOTICE](NOTICE) and
[THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md). A commercial license is available:
**licensing@meetbalance.app**.
