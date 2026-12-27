# External uptime monitoring runbook

**Goal:** know within minutes when Balance stops serving traffic, when its database
degrades, when the Enable Banking consent is about to expire, or when the weekly backup
restore-drill silently stops running — via an **externally hosted** monitor that alerts you
through a notification channel of your choice (email, Telegram, …).

> **Why external?** A monitor running on the Balance host cannot tell you the host is down —
> if the box is off, the monitor is off too. Uptime monitoring only works from a **different
> machine**: a cheap VPS, a spare Raspberry Pi, another always-on box on your LAN, or a free
> hosted checker. Everything below runs on that *external* host, never on the Balance box.
>
> Steps you must perform on the **external host** are marked **[EXTERNAL]**. The one step that
> touches the Balance box is marked **[ON-BOX]** and is optional.
>
> **There is an on-box half too, and it catches something an external monitor does not.**
> `balance-health.timer` runs `smoke_check.sh --health` every fifteen minutes, outside the app
> process, and the unit fails (visible in `systemctl --failed`) when it does. An external monitor asks whether the page
> answers; this one asks the page which stylesheets and scripts it needs and then fetches those —
> the failure it exists for is a 200 whose every asset returns 400, which leaves the app blank
> while every liveness probe stays green. Enable it with
> `sudo systemctl enable --now balance-health.timer`, turn it off with `disable --now`; nothing
> else depends on it. It cannot tell you the host is off, which is what the external monitor above
> is for.

---

## 0. Network reality of Balance (read this first — it determines the URLs)

Balance's own hardening constrains what a monitor can reach (see
[ADR-0005](../decisions.md) and [rules/security.md](../rules/security.md)):

| Surface | Bind | Reachable off-box? |
|---|---|---|
| Backend API | `127.0.0.1:8000` (loopback only) | **No** — never exposed |
| Frontend / dashboard | `EXPOSE_HOST:3000` (default `0.0.0.0`, i.e. the LAN) | Yes, on the LAN |
| Frontend proxy | forwards **only** `/api/*` → backend | `/api/*` yes; nothing else |

Consequences that drive the monitor URLs:

- The **rich health endpoint** `GET /health` (returns `status`, `database.ok`,
  `sync.last_sync_at`, `sync.days_until_expiry`) lives at the **backend root**, *not* under
  `/api/`, so the frontend does **not** proxy it. It is **only reachable on `127.0.0.1:8000`**.
- The only **public, unauthenticated, proxied** endpoint suitable for a liveness probe is
  **`GET /api/v1/auth/status`** — it returns `200` only when frontend + proxy + backend + the
  DB-backed session layer are all up. (`/api/v1/system/health` exists but **requires a login
  session**, so it is not usable for an anonymous monitor.)

You therefore have two tiers of monitoring, and you can do both:

- **Tier A — LAN liveness (no tunnel).** Point the monitor at `http://<balance-host>:3000/api/v1/auth/status`.
  Proves the whole serving chain is up. Requires the external monitor to be able to reach the
  Balance host's `:3000` (same LAN, VPN, or a port forward you trust).
- **Tier B — rich health (recommended, needs a tunnel).** Expose `127.0.0.1:8000` to the
  external monitor over a **secure tunnel** (Tailscale / WireGuard / Cloudflare Tunnel) and
  monitor `/health` directly — this is the only way to watch DB health and Enable Banking
  consent expiry from outside. **Do not** rebind the backend to `0.0.0.0` to achieve this; a
  tunnel keeps the loopback-only guarantee intact. Note: the tunnel alone is not enough — the
  backend listens only on loopback, so the tailnet IP does not serve `:8000` by itself. Add a
  small on-box forwarder onto `127.0.0.1:8000` (e.g. `tailscale serve --bg --tcp 8000
  127.0.0.1:8000`, or a `socat`/systemd socket-proxy unit) so the
  `http://<balance-tailscale-ip>:8000/health` URLs below actually connect.

---

## 1. What to monitor (three monitors)

### Monitor 1 — Liveness / health

- **Tier A (no tunnel), simplest.** Type: **HTTP(s)**. URL:
  `http://<balance-host>:3000/api/v1/auth/status`. Accepted status codes: `200`. Interval 60 s.
  This flips to DOWN if the frontend, the `/api` proxy, the backend, or the DB session layer
  fails.
- **Tier B (tunnel), recommended.** Type: **HTTP(s) - Keyword**. URL:
  `http://<balance-tailscale-ip>:8000/health`. **Keyword:** `"status":"ok"`.
  `/health` always returns `200` with a JSON body and reports `"status":"degraded"` when the
  database is unreachable — so a *status-code-only* check would miss a degraded DB. The keyword
  check catches it.

### Monitor 2 — Certificate / consent expiry

Pick the one that matches your setup (or use both):

- **If you front Balance with HTTPS** (reverse proxy, Cloudflare Tunnel, Tailscale Funnel):
  add an **HTTP(s)** monitor on the public `https://…` URL and turn on Uptime Kuma's
  **"Certificate Expiry Notification"** (Monitor → *Certificate Expiry Notification*, default
  reminders at 21/14/7 days). Kuma reads the served TLS certificate automatically.
- **With the installation's own HTTPS** (the default since #1764): the dashboard's certificate is
  renewed on the box by `balance-tls-renew.timer`, 30 days before it runs out; a monitor that
  trusts the local authority can watch its expiry the same way.
- **If you run plain HTTP on the LAN** (local TLS switched off): there is no *serving* TLS
  certificate to watch. The expiry that actually breaks Balance is the **Enable Banking consent/session** —
  when it lapses, bank sync silently stops. It is surfaced in `/health` as
  `sync.days_until_expiry`. Watch it with a **HTTP(s) - Json Query** monitor (Tier B / tunnel):
  - URL: `http://<balance-tailscale-ip>:8000/health`
  - **Json Query:** `$.sync.days_until_expiry`
  - **Condition:** `>` **`7`** → so the monitor goes DOWN (and alerts) once fewer than 7 days
    remain, giving you time to re-authorise the bank before sync dies.
- **Note (not externally observable):** the Enable Banking **signing key**
  (`backend/data/certs/balance.pem` — it signs the API JWT; no mutual TLS is involved) also
  expires. It is a private key on the box, so no external
  monitor can see it — track its expiry with a calendar reminder and the in-app
  **Settings → System** view.

### Monitor 3 — Backup restore-drill heartbeat (dead-man's-switch)

The weekly restore drill (`balance-backup-verify.timer` →
[verify_latest_backup.sh](../../scripts/verify_latest_backup.sh)) proves your backups are
actually restorable. If that **timer silently stops firing** (host off for a week, timer
disabled, systemd generator error), nothing tells you — the drill just never runs. A
push/heartbeat monitor is the only thing that catches a job that *doesn't run*.

- **[EXTERNAL]** In Uptime Kuma add a **Push** monitor. Set **Heartbeat Interval** to
  `691200` seconds (8 days = weekly drill + slack). Kuma gives you a **push URL** like
  `https://<kuma-host>/api/push/<token>?status=up&msg=OK`.
- **[ON-BOX]** Make the drill ping that URL **only on success**. Because
  `balance-backup-verify.service` is `Type=oneshot`, an `ExecStartPost=` runs *only if*
  `ExecStart` (the drill) succeeded. Add a drop-in on the Balance box (no repo change needed):

  ```bash
  sudo systemctl edit balance-backup-verify.service
  ```

  ```ini
  [Service]
  # Ping the external heartbeat monitor only after a successful restore drill.
  # Put the secret push URL in an EnvironmentFile so it is not world-readable in the unit.
  EnvironmentFile=-/etc/balance/heartbeat.env
  # The leading "-" makes a failed ping non-fatal: a Kuma outage / DNS blip must not mark the
  # (successful) drill as failed — Kuma still catches a genuinely missed ping via its own
  # heartbeat-interval dead-man's-switch.
  ExecStartPost=-/usr/bin/curl -fsS -m 15 "${BALANCE_BACKUP_HEARTBEAT_URL}"
  ```

  ```bash
  # /etc/balance/heartbeat.env  (chmod 0600, owner root)
  BALANCE_BACKUP_HEARTBEAT_URL=https://<kuma-host>/api/push/<token>?status=up&msg=verify-ok
  ```

- **Alternative:** [healthchecks.io](https://healthchecks.io) is purpose-built for exactly this
  cron dead-man's-switch with its own notification channels; if you prefer it over a Kuma Push monitor,
  point the same `ExecStartPost` curl at its ping URL instead. Everything else below is
  unchanged.

---

## 2. Notification wiring  **[EXTERNAL]**

This is an **infrastructure** channel that must work **even when Balance is down**, so it lives
entirely on the external monitor, not in the app.

1. **Pick where alerts should reach you** — email, Telegram, Discord, or any other notification
   type Uptime Kuma offers.
2. **Add the notification in Uptime Kuma:** *Settings → Notifications → Setup Notification →*
   choose the type and fill in its fields.
3. **Attach the notification to all three monitors** (enable the toggle on each monitor, or set
   it as default before creating them).
4. **Test it:** *Test* button in the notification dialog → you should get a message within
   seconds.

---

## 3. Install snippet for the external host  **[EXTERNAL]**

Run this on the **external** machine (VPS / Pi / other box), **not** on the Balance host.
It brings up Uptime Kuma.

`docker-compose.yml`:

```yaml
services:
  uptime-kuma:
    image: louislam/uptime-kuma:1
    container_name: uptime-kuma
    restart: unless-stopped
    ports:
      - "3001:3001"           # Kuma web UI — reach it at http://<external-host>:3001
    volumes:
      - uptime-kuma-data:/app/data

volumes:
  uptime-kuma-data:
```

```bash
docker compose up -d
# then open http://<external-host>:3001 and complete Kuma's first-run admin setup.
```

Harden the external host as you would any small service box: keep the Kuma UI off the public
internet (LAN/VPN only, or put it behind your own auth).

---

## 4. What you must do — checklist

- [ ] **[EXTERNAL]** Provision a host that is **not** the Balance box and keep it always-on.
- [ ] **[EXTERNAL]** `docker compose up -d` the stack in §3 (Kuma); finish Kuma setup.
- [ ] **[EXTERNAL]** Add a **notification** in Kuma (§2) and test it.
- [ ] **[EXTERNAL]** Create **Monitor 1** (liveness). Tier A URL
      `http://<balance-host>:3000/api/v1/auth/status`, or Tier B keyword `"status":"ok"` on the
      tunneled `/health`.
- [ ] **[EXTERNAL]** Create **Monitor 2** (cert/consent expiry) — TLS cert-expiry notification
      if HTTPS-fronted, else the `days_until_expiry` Json-Query monitor.
- [ ] **[EXTERNAL]** Create **Monitor 3** (backup heartbeat) as a **Push** monitor, interval
      ~8 days; copy its push URL.
- [ ] **[EXTERNAL]** *(Tier B only)* Set up the secure tunnel (Tailscale/WireGuard/Cloudflare)
      from the external host to Balance's `127.0.0.1:8000` (plus an on-box forwarder onto
      `127.0.0.1:8000`, e.g. `tailscale serve --bg --tcp` — see §0 Tier B).
- [ ] **[ON-BOX]** *(Monitor 3)* Add the `ExecStartPost` heartbeat drop-in + `/etc/balance/heartbeat.env`
      (§1, Monitor 3).
- [ ] **[EXTERNAL]** Attach the notification to all three monitors.
- [ ] **[EXTERNAL]** Verify each: pause the service / feed a bad URL and confirm an alert
      arrives, then restore.

---

## 5. Related

- Reliability target and incident log: [ops/slo.md](slo.md), [ops/incidents.md](incidents.md).
- Backups, off-host copy and restore drill:
  [backup-and-recovery.md](../self-hosting/backup-and-recovery.md).
