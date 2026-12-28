# FAQ

Short answers to the questions self-hosters actually ask, with links to the full pages.

## Is Balance really single-user?

Yes, by design and in code: the application creates and recognises exactly one account — the
setup wizard refuses to run again once completed, no code path creates a second user, and all
data belongs to that one login. "Family dashboard" means one shared login on a trusted home network, not
per-person accounts. Multi-user is not a configuration away — it would be a rearchitecture.

## Which banks and countries work?

Bank sync uses [Enable Banking](enable-banking.md), a PSD2 AIS aggregator: all EEA countries
plus the UK are selectable, and within them any bank Enable Banking covers (their
[coverage list](https://enablebanking.com/open-banking-apis) is authoritative). The connection
is read-only — Balance can see accounts and transactions, never move money.

## My bank isn't covered (or I'm outside Europe) — what are my options?

[Statement import](import-statements.md) — with honest limits: the import dialog reads ING CSV,
ABN AMRO and ICS credit-card PDF statements, CAMT.053, MT940, OFX and QFX, and other banks' CSVs by their
column headers; a CSV whose headers it cannot read goes through an API-only endpoint that takes
the columns from you. If your bank exports none of those, Balance can still track
manual accounts with hand-entered transactions, but that is real work; read the import page
before committing.

## Is there a Docker image?

No. Balance installs as two systemd services via the installer ([install.md](install.md)),
which also handles hardening, updates and rollback — that is the supported and tested path.
There is currently no Docker image and no public commitment to one.

## Does the demo need a sign-in?

No. The [demo](https://meetbalance.app/demo/) is the app itself with an invented household, and it
runs entirely in your browser: its pages are files and every figure in it was recorded from a real
Balance. You can answer its questions, file payments and look at every period; what you change is
gone when you close the page, and what needs a server says it is not part of the demo.

An installation of your own can still serve a live one: with `DEMO_INSTANCE=true` it runs beside
your own data and signs in with `demo` / `balance` (no 2FA, which only a demo instance allows). It
holds keys of its own, sends nothing out, refuses statement imports and starts over every night at
03:00 server time.

## Is my data encrypted?

Precisely: the database itself is **not** encrypted at rest — protect the disk (the README's
"Where your data goes" section spells this out). The most sensitive fields in it (2FA secret,
notification channel targets) are encrypted with a key derived from your `SECRET_KEY`, and
the Settings → System "online backup" download is a fully Fernet-encrypted `.bkp` that is
safe to store anywhere — you need your `SECRET_KEY` to restore it.
[backup-and-recovery.md](backup-and-recovery.md) covers the implications.

## How do I get my data out?

Four ways, all under your control: a filtered CSV export of transactions (capped at 50,000
rows per export — filter for large histories); a portable JSON export of accounts,
categories, rules, investments and the newest 100,000 transactions (truncation is flagged);
a plain SQLite snapshot of the whole database; and the encrypted `.bkp` variant of the same
— the two snapshot forms are always complete. And the database is just a SQLite file on your
disk (`backend/data/balance.db`) — no export needed to *have* your data.

## What does the AGPL license mean for me? Can a company use Balance?

Balance is licensed **AGPL-3.0-only**. Self-hosting for yourself (or your household, or
internally at a company) carries no obligations beyond the license text — use it, modify it,
no strings. The network clause bites only when you offer a **modified** Balance to others as
a service: then those users must be offered your modified source. If that doesn't fit your
plans, the README points to a commercial-license option.

## What is Balance Cloud?

A separate, opt-in paid hosted offering. It is not open yet and has no date; the
[landing page](https://meetbalance.app) says so, and will say when it opens. Self-hosted Balance
is and stays free, and nothing in it depends on Cloud.

## Where do I ask something this page doesn't answer?

Open a GitHub issue (bug reports ideally with the privacy-safe logpack from
[troubleshooting.md](troubleshooting.md)), or start from the
[documentation index](../README.md).
