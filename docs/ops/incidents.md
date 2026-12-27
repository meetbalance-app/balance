# Incident log

A lightweight, **append-only** record of reliability incidents — anything that broke or nearly
broke Balance for its user: an outage, a failed deploy that rolled back, a broken bank sync, a
failed/missed backup, data loss or corruption, or a security scare. It exists so the same
failure does not recur unnoticed and so the [SLO](slo.md) error budget has an audit trail.

**What is not here:** incidents on the maintainer's own development box. Those are kept in a
private log. This file records what touches Balance as shipped: the product, its installer and
its public origin.

**How to use:**

- Add a new entry at the **top** of the log (newest first) with the next `INC-NNNN` id.
- Never rewrite a past entry — if you learn more later, append a follow-up note with a date.
- Keep it short and factual. The value is the **root cause** and the **prevention**, not prose.
- Dates are absolute (`YYYY-MM-DD`); times in UTC.

**When to open an incident:**

- The [SLO](slo.md) error budget is being burned (a 5xx spike or an outage), **or**
- a unit failed (`systemctl --failed`, a failed restore drill / off-host copy), **or**
- a deploy auto-rolled-back ([apply_update.sh](../../scripts/apply_update.sh) smoke check failed), **or**
- backups, bank sync, or data integrity were affected.

**Severity:** `SEV1` user-facing outage or data loss · `SEV2` degraded / a safety net failed
(e.g. backups not running) · `SEV3` minor / self-healed.

---

## Entry template — copy this

```markdown
## INC-0001 — <one-line title>

- **Date:** YYYY-MM-DD · **Severity:** SEV_ · **Duration:** ~__ (start–end UTC)
- **Detected by:** external uptime monitor / failed unit / user-noticed / deploy rollback / …
- **Impact:** what the user (or a safety net) actually lost or couldn't do.
- **Error-budget impact:** rough % of the 30-day [SLO](slo.md) budget consumed (or "n/a").
- **Timeline:**
  - HH:MM — first symptom / alert
  - HH:MM — diagnosed
  - HH:MM — mitigated / recovered
- **Root cause:** the actual underlying reason (not "the service was down").
- **Resolution:** what fixed it.
- **Follow-ups / prevention:** concrete actions (link commits / ADRs / audit items). Check off
  when done. This is the part that earns the log its keep.
```

---

## Log

## INC-0001 — Public install.sh served at meetbalance.app drifted from canonical (resolved)

- **Date:** 2026-07-23 (detected) · **Severity:** SEV2 · **Duration:** ongoing (not yet resolved)
- **Detected by:** the 2026-07-23 milestone delta audit's deployment-seam pass (a live fetch of
  `https://meetbalance.app/install.sh` compared against the repo's `install.sh`). No automated
  monitor caught this — see prevention below.
- **Impact:** a fresh self-hoster running the documented public one-liner
  (`wget -qO- https://meetbalance.app/install.sh | bash`) gets a version missing `${SUDO}` on
  the Node.js install step (`install.sh:147`) — the step can fail or mis-run on a non-root shell.
  No impact to already-installed instances (`apply_update.sh` pulls from `git`, not from the
  served copy).
- **Error-budget impact:** n/a (affects new installs only, not uptime of existing instances).
- **Root cause:** the static asset served at the public origin (`landing/dist/install.sh`, built
  from the `landing/public/install.sh` → `../../install.sh` symlink) was not rebuilt/redeployed
  after a commit fixed the missing `${SUDO}`. The served copy's `Last-Modified` predates that
  fix's commit — this is a stale build artifact on the production host, not a code defect: the
  symlink and the local build both produce the correct file. The existing "served installer
  matches canonical" CI gate (`.github/workflows/ci.yml`) only diffs the symlink against
  `install.sh` **inside the same checkout**, so it structurally cannot see the deployed copy
  drift from `main`.
- **Resolution:** pending — see follow-ups.
- **Follow-ups / prevention:**
  - [x] **Manual, on the production host serving the public origin, by the operator:** run
    `apply_update.sh` (or, if the host is already on the latest `main`, just rebuild landing:
    `cd landing && npm ci --prefer-offline && PRERENDER_STRICT=1 npm run build`, then restart
    `balance-frontend.service`). Verify with:
    `diff <(curl -fsSL https://meetbalance.app/install.sh) install.sh` (run from a checkout of
    `main`) — no output means it matches.
  - [x] Added a network-tolerant, warn-only live-fetch diff check to `public-smoke.yml` (runs
    every 2 hours from an external GitHub runner, alongside the existing public-origin smoke
    probe) so this can't silently persist again — it warns via the job summary + a low-priority
    ntfy push (removed 17 Oct 2026), without failing the job or blocking any deploy (see the "Live installer drift
    check" step).
  - [x] Confirm the drift check fires green after the manual redeploy above.
- **Follow-up (2026-09-24) — resolved.** The served installer matches `main` again. Measured
  that day: `diff <(curl -fsSL https://meetbalance.app/install.sh) install.sh` against `main`
  printed nothing at 14:24 UTC, and the public-smoke drift check logged "served installer matches
  canonical install.sh" at 11:28 UTC. The served copy's `Last-Modified` read 14:09 UTC that day,
  the last rebuild of the landing, not necessarily the one that ended the drift, so the end of the
  incident is known only as "by 2026-09-24"; the Duration and Resolution lines above stay as
  first written, because the log is append-only. The drift check now also runs when the public
  smoke itself is red: it used to be skipped then, which is the day a stale served copy is most
  likely.
