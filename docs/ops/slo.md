# Service level objective (SLO)

Balance is a **single-user, self-hosted** app, so this is deliberately **two** SLOs and no more —
tracked reliability targets, not an SRE program. They exist so "is Balance reliable enough?" has an
objective answer and so the [incident log](incidents.md) has something to measure against. The
first is about the app answering at all; the second is about the one job it does while nobody is
watching.

---

## The SLO

> **API availability — ≥ 99.5 % of API requests succeed over a rolling 30-day window.**

- **SLI (what we measure):** the fraction of served HTTP requests that did **not** return a
  server error (`5xx`), from the Prometheus counter `http_requests_total` that `/metrics`
  already exposes.
- **Target:** **99.5 %** over the trailing **30 days**.
- **Error budget:** **0.5 %** of requests may fail per window. If the budget is being burned
  (a spike of 5xx, or a sustained outage), that is the trigger to open an [incident](incidents.md)
  and to freeze risky changes until it recovers.

### How to compute it

`/metrics` is token-protected when `API_TOKEN` is set (the same machine token as `/api/*`;
`install.sh` ensures one exists — it generates a token whenever `.env` lacks one). If you
hand-configured `.env` and left `API_TOKEN` unset (possible only outside production mode — with
`ENVIRONMENT=production` the app refuses to start without a 32+ char token), `/metrics` is
served unauthenticated — though still only on `127.0.0.1:8000`. With Prometheus scraping it,
the SLI is:

```promql
# 30-day success ratio (availability SLI)
sum(rate(http_requests_total{status!~"5.."}[30d]))
  /
sum(rate(http_requests_total[30d]))
```

```promql
# Remaining error budget for the window (1.0 = full budget, 0 = exhausted, <0 = over budget).
# error_rate = 1 - success_ratio; remaining = (target_error_rate - error_rate) / target_error_rate.
(
  0.005 - (1 - (
    sum(rate(http_requests_total{status!~"5.."}[30d]))
      / sum(rate(http_requests_total[30d]))
  ))
) / 0.005
```

**Prerequisite:** the `[30d]` window needs Prometheus to actually *retain* ≥ 30 days of samples.
The default `--storage.tsdb.retention.time` is **15d**, and a `[30d]` rate over a 15-day store
returns a valid-looking number computed over only ~15 days — silently under-measuring. Set
retention to the window plus headroom (e.g. `--storage.tsdb.retention.time=40d`). If the raw
30-day query is heavy at scrape time, precompute it with a recording rule.

Notes that make the number honest:

- The instrumentation groups status codes, so the `status` label is `2xx`/`3xx`/`4xx`/`5xx`;
  `status!~"5.."` therefore counts everything except server errors as a success.
- **`4xx` counts as a success** for availability — a `401`/`404`/`422` is the API working
  correctly, not an outage. Only `5xx` (the app broke) burns the budget.
- `/health` and `/metrics` are **excluded from `http_requests_total`** by the instrumentation
  (`excluded_handlers`), so probe traffic does not inflate or mask the SLI — it reflects real
  user/API traffic only.
- Request-ratio availability is **traffic-dependent** (a single-user app has bursty, low
  traffic, so a handful of 5xx can move the ratio a lot). Pair it with the **continuous,
  traffic-independent** signal from the external `/health` uptime monitor
  ([uptime-monitoring.md](uptime-monitoring.md)): the uptime monitor answers "was it up?",
  this SLO answers "when it was serving, how often did it break?". Together they cover
  availability from both sides.

### Why 99.5 %, not 99.9 %

One box, one user, pull-based deploys that briefly restart the services
([apply_update.sh](../../scripts/apply_update.sh)). At 99.9 % a couple of routine deploy
restarts a month would blow the budget and the target would just get ignored. 99.5 % is a
number that is both meaningful and actually defended — roughly "no more than a few hours of
brokenness, or a bad-deploy blip, per month." Ratchet it up only if the app proves quieter than
that for several months.

---

## SLO 2 — bank-sync freshness

> **The newest successful bank sync is no older than 2 x `SYNC_INTERVAL_HOURS`** (12 hours at the
> default interval of 6).

**Why this one and not a success *rate*.** A rate answers "how often did syncs fail", and failures
already announce themselves: they surface in Settings -> System, in the sync-error push, and on
`/health`. The failure nobody hears about is a sync that stops **running** — no error is raised,
so no alarm has anything to fire on. A freshness threshold is the only shape that catches silence,
and silence is the dangerous case.

**SLI (what we measure):** `balance_bank_sync_last_success_timestamp`, a gauge on `/metrics`.

It is read from the **database** at scrape time — `sync_history.last_success_at`, the answer
`/sync/status` and `/health` give too: the newest logged sync that fetched an account, with
`MAX(accounts.last_synced)` over active accounts as a floor only where a bank was ever linked
(#1296) — and deliberately not from the sync service's in-process state. Those module globals reset to
`None` on every restart of `balance.service`, so a process-sourced gauge would report a fresh
restart as a fresh sync, which is exactly backwards.

```promql
# Age of the newest successful bank sync, in seconds.
time() - balance_bank_sync_last_success_timestamp
```

```promql
# The SLO in force, at the default SYNC_INTERVAL_HOURS=6. Adjust 6 if you changed it.
(time() - balance_bank_sync_last_success_timestamp) > (2 * 6 * 3600)
```

**Error budget.** This one is a threshold rather than a ratio, so the budget is stated in time:
**one missed sync cycle is within budget, two in a row is not.** The 2x factor is the budget — it
absorbs a single provider hiccup or a deploy that lands during a scheduled run, and it stops
absorbing at the second consecutive miss.

### What to alert on

- **Sustained staleness only.** Fire when the query above holds for **at least one further
  interval** (`for: 6h` at the default). A one-off transient is inside the budget by construction,
  and an alert that fires on it gets muted, which costs more than it saves.
- **Consent expiry has its own monitor** and should not be folded in here: it is a *user must act*
  condition (SCA re-consent), not a reliability one, and it is watched on `sync.days_until_expiry`
  by [uptime-monitoring.md](uptime-monitoring.md), Monitor 2.
- **Never alert on the series being absent.** The gauge exports nothing on an install where no
  account has ever synced — every manual-only and import-only install. `absent()` would page those
  users forever about a sync they never asked for. Absence means "this SLO does not apply here".

Sync freshness is also surfaced in-app, independently of Prometheus, by the low-days / sync-error
reporting in **Settings -> System**.

## Disk space — two gauges and a `/health` block (#1111)

A full disk breaks SQLite writes, the daily backup and the journal, and the first signal used to
be a 500 on the next write. The partition the install writes on is measured in one place
(`app/services/disk_space.py`) and read by three surfaces: the in-app **Low disk** alert (and so
the daily digest), `/health` — a `disk` block with `free_bytes`, `total_bytes`, `free_ratio`,
`warning`, `critical`, or `null` when the disk could not be read (unknown, never "fine") — and
`/metrics`, as `balance_disk_free_bytes` and `balance_disk_free_ratio`. Two floors, either of
which is a warning: a share used (`DISK_ALERT_THRESHOLD_PCT`, default 90) and an absolute amount
free (`DISK_ALERT_MIN_FREE_GB`, default 2 — 10% of a 20 GB VPS is the floor that matters, 10% of a
4 TB disk is not); critical at 95% used or half the absolute floor.

```promql
# Fewer than 2 GiB free, sustained: a disk the daily backup will fail on.
balance_disk_free_bytes < 2 * 1024 * 1024 * 1024
```

---

## Reviewing the SLO

- **Cadence:** glance at the PromQL queries above (or `/metrics` directly) **monthly**, or
  whenever an [incident](incidents.md) is opened.
- **Budget spent → act:** open an incident, and hold risky deploys (schema-changing migrations,
  auth/crypto, EB flows) until the 30-day ratio is back above target.
- **Changing the target:** treat it like an [ADR](../decisions.md) — record *why* in the
  incident log or a decision entry; don't silently lower it to make a bad month look green.

## Related

- Incident log: [incidents.md](incidents.md)
- External uptime + alerting: [uptime-monitoring.md](uptime-monitoring.md)
- Metrics endpoint & instrumentation: `backend/app/main.py` (`Instrumentator(...).expose(...)`)
