# Uninstalling Balance

The installer touches a known, finite set of places. This page removes them all — or lets you
park the install safely instead.

**Before anything else: save your data.** Everything Balance stores lives under
`/opt/balance`; once that directory is gone, so is your financial history. At minimum copy
`backend/data/` — the whole directory, which holds the database, your Enable Banking certificate,
any attached receipts and any archived reports — and `backend/.env`, whose `SECRET_KEY` decrypts
parts of the database (see [backup-and-recovery.md](backup-and-recovery.md)).
If you might come back, "stop and disable the services" is a complete pause; nothing else
about the install costs anything while dormant.

## 1. Stop and remove the services

```bash
sudo systemctl disable --now balance.service balance-frontend.service
sudo rm -f /etc/systemd/system/balance.service \
           /etc/systemd/system/balance-frontend.service
```

If you installed the optional backup timers ([backup-and-recovery.md](backup-and-recovery.md)), the
health timer ([uptime-monitoring.md](../ops/uptime-monitoring.md)) or the certificate renewal
([expose.md](expose.md), on by default since #1764):

```bash
sudo systemctl disable --now balance-backup-verify.timer balance-backup-offsite.timer \
                             balance-health.timer balance-tls-renew.timer
sudo rm -f /etc/systemd/system/balance-backup-verify.* \
           /etc/systemd/system/balance-backup-offsite.* \
           /etc/systemd/system/balance-health.* \
           /etc/systemd/system/balance-tls-renew.*
# The root-owned copy of the off-site backup's script, which the installer puts there (#1930),
# and the retired alert handler's, if an older install left it:
sudo rm -f /usr/local/sbin/balance-backup-offsite /usr/local/sbin/balance-notify-failure
```

Then reload systemd and confirm nothing is left:

```bash
sudo systemctl daemon-reload
systemctl list-units 'balance*' --all
```

## 2. Remove the sudoers rule and the service users

The installer keeps a systemd user manager running as `balance` (lingering, for the in-app
updater), and `userdel` refuses a user that still has a process running. Turn lingering off first:
that stops the manager and removes `/var/lib/systemd/linger/balance`. Should `userdel` still name a
running process, give it a few seconds and run it again.

```bash
sudo rm -f /etc/sudoers.d/balance
sudo loginctl disable-linger balance
sudo userdel balance          # the system user has no home directory to clean up
sudo userdel balance-frontend # the frontend service's own user (#1765), likewise
```

## 3. Remove the app directory

This is the destructive step — your database lives in here:

```bash
sudo rm -rf /opt/balance
```

## 4. Remove the leftovers (optional)

- **The installer's logs** (#1894): `sudo rm -rf /var/log/balance`. Every run of the installer
  writes one there, an update's too.
- **The installation's certificate authority** (`/etc/balance/tls`, #1764):
  `sudo rm -rf /etc/balance`, and the root-owned copy of its tool:
  `sudo rm -f /usr/local/sbin/balance-local-tls`. With its key gone the authority can sign nothing
  new; remove it from the devices that trust it as well (where you added it, [expose.md](expose.md)).
- **The uv binary** the installer placed for the service user: `sudo rm -f /usr/local/bin/uv`
  — plus the invoking user's own copy and data (`~/.local/bin/uv`, the downloaded
  interpreters under `~/.local/share/uv`, and `~/.cache/uv`). Skip if you use uv for
  anything else.
- **The git safe-directory entry** an installation before #2190, or an update run as root before
  #2220, added (an installer run since #2220 removes it):
  `sudo git config --system --unset-all safe.directory /opt/balance`
- **The NodeSource apt repository**, if you don't want Node.js 24 maintained from it anymore:
  `sudo rm -f /etc/apt/sources.list.d/nodesource.sources /usr/share/keyrings/nodesource.gpg
  /etc/apt/preferences.d/nodejs /etc/apt/preferences.d/nsolid` (the last one exists only on a box
  that installed Node before #1756) followed by `sudo apt-get update`. Node.js itself, and the apt packages the installer added
  (`tesseract-ocr`, `poppler-utils`, `build-essential`, …), are shared system packages — remove
  them only if nothing else on the box needs them.

## What is deliberately *not* on this list

Balance never touches your firewall rules or cron. Under home directories it leaves only the
invoking user's own tool files from a non-root install (`~/.local`/`~/.cache` entries for uv
and npm — the uv ones are covered above). If you added a ufw
rule for port 3000 ([install.md](install.md)) or an external reverse-proxy site
([expose.md](expose.md)), remove those where you created them. Your Enable Banking consents
outlive the install — revoke them in your bank's interface or delete the application in the
[Enable Banking Control Panel](https://enablebanking.com/sign-in/) if you're leaving for good.
The copies the off-site backup sent stay at your destination: with its timer gone nothing prunes
them, so delete them there (`rclone purge remote:path`) when you no longer want them.
