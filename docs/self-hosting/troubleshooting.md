# Troubleshooting

Symptom-first triage for a standard install (two systemd services on one box). Each section:
what you see, what to check, what it means, how to fix it.

## First, the three commands that locate any problem

```bash
systemctl status balance.service balance-frontend.service
sudo journalctl -u balance.service -n 200 --no-pager
bash /opt/balance/scripts/smoke_check.sh
```

`balance.service` is the backend (API, loopback `127.0.0.1:8000`); `balance-frontend.service`
is the dashboard (port 3000). `smoke_check.sh` is the same gate the updater uses: it probes
backend health, the dashboard, and the API route through the dashboard's proxy, and prints a
per-check pass/fail list ending in `[smoke] PASS` or `[smoke] FAIL`.

Two probes worth knowing:

- **On the box:** `curl -s http://127.0.0.1:8000/health` — **always returns HTTP 200**; read
  the JSON, not the status code. `"status": "ok"` is healthy; `"status": "degraded"` with a
  `database.error` means the backend runs but the database doesn't (worth a quick `df -h` —
  a full disk is the classic cause). It also reports the running
  version and last-sync state. `places.fixture` reads `"pending"` for about 45 seconds after a
  start, until the shipped shop list has been looked at; `"missing"` or `"unreadable"` means that
  list (`backend/data/merchant_fixture.jsonl.gz`) was missing or unreadable at the last start:
  Balance kept the list it had, and an update or a reinstall puts the file back. `/health` is *not* reachable via port 3000 (the dashboard only
  proxies `/api/*` paths).
- **From anywhere:** `curl -s --cacert ca.crt https://<name>:3000/api/v1/auth/status` (the local
  authority, `/etc/balance/tls/ca.crt`) — an unauthenticated liveness probe through the full
  serving chain (200 with a small JSON body when everything is up). Plain `http://` from another
  machine answers 308, the redirect to HTTPS; on the box itself `http://127.0.0.1:3000` still
  answers.

## The dashboard doesn't load at all

**Check:** `systemctl status balance-frontend.service`.

- **Flapping between `activating (auto-restart)` and `failed`**, journal shows
  `Error: listen EADDRINUSE ... :3000` — something else holds port 3000 (a stray
  `npm run dev`, an old server process). The frontend retries forever, every 5 seconds. Find
  and stop the holder, then restart:

  ```bash
  sudo ss -tlnp | grep ':3000'
  sudo systemctl restart balance-frontend.service
  ```

- **Failing, journal shows `Local TLS is configured but cannot be used: cannot read …`** — the
  certificate or key that `TLS_CERT_FILE` / `TLS_KEY_FILE` name is missing or unreadable for the
  frontend's user. The frontend refuses to fall back to plain HTTP where HTTPS was asked for.
  Check `sudo ls -l /etc/balance/tls/` (`server.key` is `0640 root:balance-frontend`); re-running
  the installer re-issues what is missing, and `TLS_CERT_FILE=` with `TLS_KEY_FILE=` (both empty)
  in `backend/.env` turns local TLS off — or an empty `TLS_CERT_FILE` and an installer run
  ([expose.md](expose.md)).
- **Restarting over and over, journal shows `TLS_CERT_FILE and TLS_KEY_FILE are set together, or
  both left empty`** — one of the two names a file and the other is empty. Empty `TLS_CERT_FILE`,
  `TLS_KEY_FILE` and `TLS_CA_FILE` in `backend/.env` (behind a proxy), or set both, and restart both
  services; running the installer again empties all three when the certificate line is empty.
- **Failing, journal shows `Local TLS is configured but cannot be used: TLS_CA_FILE … holds a key
  or another block beside the certificate`, `… must hold one certificate`, or `… holds no
  certificate that can be read`** — the dashboard hands the file `TLS_CA_FILE` names to anyone who
  asks (`/balance-local-ca.crt`), so it must hold the authority's certificate alone: one
  `CERTIFICATE` block, no key, no chain. Point the line at the authority's `ca.crt` (the
  installer's is `/etc/balance/tls/ca.crt`), or empty it for no download, and restart
  `balance-frontend.service`.
- **`activating` for a long time but not failing** — not the Playwright Chromium used for PDF
  export: the service's pre-start step only checks it, because the frontend's user may not write
  there, and the update and the installer install it beforehand. Look in the journal for what it
  waits on; the healthy-start marker is `Dashboard listener listening on https://...:3000`
  (`http://` with local TLS off). Without the browser the journal says `[pdf-deps] ⚠ no Chromium
  binary found …`, and PDF export fails until the next update or installer run.
- **Active, but not reachable from your machine** — the dashboard binds `EXPOSE_HOST`
  (default `0.0.0.0`). If it was set to `127.0.0.1` (proxy setups), only the box itself can
  reach it; check your firewall for port 3000 otherwise.

A note on that journal: the `"next start" does not work with "output: standalone"` warning at
every frontend start is **benign** — Balance uses its own server, and the warning is printed by
a code path that isn't in use.

## The dashboard loads, but every panel errors (or you see a bare "502 Bad Gateway")

The frontend is fine; the **backend** is down — the dashboard's `/api/*` proxy answers a plain
502 when it can't reach it. Check `systemctl status balance.service` and the backend journal.

A crash-looping backend gives up after ~5 attempts in a minute and settles in `failed`
(`start-limit-hit`). The journal from before the give-up has the real error — commonly one of:

### Bad `.env` at startup

The backend validates `backend/.env` on start and refuses to run on errors like:

- `SettingsError: error parsing value for field "CORS_ORIGINS"` — the value must be a JSON
  array (e.g. `CORS_ORIGINS=["http://192.0.2.10:3000"]`), not a bare list.
- `CORS_ORIGINS contains insecure development origins for production` — `localhost` /
  `127.0.0.1` entries are rejected when `ENVIRONMENT=production`.
- `API_TOKEN must be set and at least 32 characters in production.`
- `SECRET_KEY looks like a placeholder...` / `...must be at least 32 characters` — generate one
  with `openssl rand -hex 32`, or re-run the installer which heals it.

Fix the named field, then `sudo systemctl restart balance.service`. Note that `backend/.env` is
read by **both** services — after editing it, restart both.

### Port 8000 taken

Same pattern as the frontend port conflict: `sudo ss -tlnp | grep ':8000'`, remove the holder,
restart. The backend only binds loopback, so the holder is always local.

### Migration failure

See the next section.

## Migrations / "did the database update fully?"

```bash
cd /opt/balance/backend && sudo setsid -w runuser -u balance -- .venv/bin/alembic current
```

Healthy: the printed revision is marked `(head)`. If it isn't, a migration was interrupted.
The backend re-runs `alembic upgrade head` on every service start, so a transient cause
(disk full, power loss) usually heals with a restart. If the migration itself raises, the
recovery path is the pre-update snapshot — see [updating.md](updating.md) and
[backup-and-recovery.md](backup-and-recovery.md). Never hand-edit the schema.

## Frontend build dies (install or update)

**Symptom:** the installer/updater aborts during "Building the dashboard", output ends with
something like `build worker exited ... signal: SIGKILL`.

That's the kernel OOM-killing the build: the machine needs **3 GB of RAM and 2 CPUs**. If you cannot give it
more memory, swap will get the build through — slowly — and then re-run the install/update:

```bash
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile
sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

The installer already caps the build's heap and stops the running services during the build (an
update stops them before it, #2189) — the swap is the part it can't do for you.

## Dashboard broken right after a build or update (missing chunks, blank pages)

The running frontend serves the build it loaded at start. If a new build replaced
`frontend/.next` underneath it (manual `npm run build`, a half-finished update), the browser
requests chunk files that no longer exist and pages break while the service itself looks
healthy. Fix:

```bash
sudo systemctl restart balance-frontend.service
```

The standard install/update paths do this restart for you; the symptom appears when a build
happened outside them. The reverse rule also exists: a bare restart never deploys new frontend
code — builds do (see [updating.md](updating.md)).

## "Read-only file system" errors in the journal

The services are sandboxed: the whole filesystem — including the app's own code — is read-only
to them; each service can write only its own paths (backend: `backend/data` and `backend/.env`;
frontend: `frontend/.next/cache` and `frontend/.playwright-browsers`; plus a private `/tmp`
each). An `EROFS`/"Read-only file system" error means code tried to write somewhere else —
that's a bug worth reporting, not a broken disk.

Related: keep those writable paths owned by the `balance` user. Root-run manual operations can
leave root-owned files behind; if the backend suddenly can't write its database or logs, check
ownership under `backend/data` (`sudo chown -R balance:balance /opt/balance/backend/data`).
And treat `balance.db-wal` / `balance.db-shm` next to the database as part of it — never copy
or delete them separately (backups made by the app's own tooling are self-contained).

## Version drift ("works on my laptop, not on the box")

- **Node:** 24.15+ is required; the installer enforces and auto-installs it, and re-running it
  is how an existing box moves to a new major. `node -v` to check.
- **Python:** the services don't use the system Python at all — they run on an interpreter
  vendored under `backend/.uv-python` with their own virtualenv. If Python-side weirdness
  appears after manual tinkering, re-running the installer rebuilds the venv deterministically.

## Can't sign in

Login problems (the 15-minute account lock, lost 2FA devices, lost recovery codes or passwords,
`SECRET_KEY` trouble) have their own page: [locked-out.md](locked-out.md) walks the whole
escalation ladder down to the host-side reset.

## Collecting logs for a bug report

The safe default is the built-in **logpack**: Settings → Activity log has a "Download
privacy-safe diagnostics" button (redacted service logs plus non-secret runtime metadata) — use
that when filing an issue. For your own eyes on the box:

```bash
sudo journalctl -u balance.service --since "1 hour ago" --no-pager
sudo journalctl -u balance-frontend.service --since "1 hour ago" --no-pager
```

Backend application logs pass a redaction filter (IBANs, emails, tokens, amounts), but the
journal also captures output that *doesn't* go through it — startup errors, tracebacks raised
before logging is configured, frontend output. **Skim any raw journal excerpt for personal
data before posting it publicly**; when in doubt, use the logpack.

## Further reading

- [install.md](install.md) and [updating.md](updating.md) — the flows most problems trace back to
- [backup-and-recovery.md](backup-and-recovery.md) — restores, snapshots, drills
- [enable-banking.md](enable-banking.md) — bank-connection problems have their own
  troubleshooting table
- [expose.md](expose.md) — proxy-related symptoms (passkeys "cancelled", buffered
  copilot stream, cookie issues)
