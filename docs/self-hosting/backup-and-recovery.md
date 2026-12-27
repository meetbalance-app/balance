# Disaster recovery & backups

Balance holds your financial history, so treat backups as a first-class concern.
This runbook covers what is backed up, how to verify it, how to keep an off-host
copy, and how to recover from a full host loss.

## ⚠️ What you must keep — not just the database

A backup of `balance.db` alone is **not enough**. Some fields are encrypted at
rest with a key derived from `SECRET_KEY` (TOTP 2FA secrets, notification target
URLs), and every copy is encrypted as a whole (#2081). To fully recover you need:

1. **`backend/data/`** — the whole directory, not just the database file. It holds
   `balance.db`, the app's own snapshots, your Enable Banking certificate, archived report PDFs
   and every receipt you have attached to a transaction. Each of those is a **file** whose only
   trace in the database is a path, so a `.db` copied on its own restores the row and not the
   thing it points at.
2. **The recovery key** (#2081) — shown once in the first-run screen, right after the account
   and the 2FA, and once more each time a new one is made under Settings → System; never in the
   installer's terminal output, which can end up in a log. Every copy has a slot it opens, which
   also holds the `SECRET_KEY` the copy was made under, so a copy restores on a new machine
   **without the old `.env`**: the encrypted fields move onto the new machine's key (below). Keep
   it in a password manager — **not on this server, and not where the off-site copy is** (not in
   the same cloud account). The server keeps its public half only; once the screen that showed
   it is closed, the secret half is nowhere on the server.

**`.env` is no longer what restores the database**, and the advice to keep a copy of it beside the
backups is withdrawn. What it holds besides `SECRET_KEY` (`API_TOKEN`, the VAPID push keys, the
Enable Banking app-id, provider keys) is configuration: a new install mints the keys again and you
enter the rest again. If you keep a copy of it anyway, never beside the off-site copy.

**What this protects, honestly.** The server's key is in `.env` on the same server, so it protects
the copies on the server against a copied backup file (a leaked folder, a disk or VM image without
`.env`), not against someone who can read `.env`. The off-site copy opens only with the recovery
key. An installation from before #2081 has no recovery key until one is made — the dashboard asks
for it — and until then a copy opens only with this server's `.env`. **Lose both `.env` and the
recovery key, and no copy can be restored.**

> **A copy of `backend/data/` used to be a copy of `.env`, and since #1115 it is not.** Every rewrite
> of `.env` from the settings screen first puts a full copy in a ring of ten — `SECRET_KEY`,
> `API_TOKEN`, the VAPID private key and the Enable Banking app-id in clear text — and that ring
> lives in `backend/.env-backups/`, beside the file and outside `data/`, together with the copies the
> installer, the heal script and a key rotation make (the ten are the screen's own; those keep their
> own newest two each, #2102). So `data/` holds the database and its
> snapshots and no key; a plain copy of it is still your money, so treat it as you treat the
> database, but it is no longer the key too. The ring directory needs the protection you would give
> the key. The off-host job ships **one file**, the newest `backups/auto/balance_<YYYYMMDD>.db` with
> its recovery slot only (#2081, below) — what leaves the host through `scripts/backup_offsite.sh` is
> that encrypted copy and nothing beside it. (A box whose service unit has not yet been reinstalled with the ring in its
> `ReadWritePaths` writes the copy under `data/env-backups/` as before, and says so in its log; so
> does a box where the ring exists but refuses the copy, #2102. A copy the disk cuts off half-way is
> removed rather than left as the newest one, #2155.)
> Every install moves the copies it finds under `data/env-backups/` — those made before #1115
> included — into `backend/.env-backups/`, keeps the newest ten, and removes the emptied directory;
> an update does the same once an install has made the ring. A box whose service unit has not been
> reinstalled since #1115 keeps writing and keeping them under `data/env-backups/` until
> `install.sh` is re-run as root.
> A step of the installer or the update that finds `backend/.env-backups` a symbolic link, holding
> one, belonging to someone other than the owner of `backend/` and the user running it, or writable
> by group or others (or `backend/` so writable), refuses to put a copy of `.env` there and says
> which (#2093); so does one that finds `backend/.env` itself a symbolic link (#2162). Only someone
> who could write `backend/` put it there: find out who, remove it (or
> give the folder back, or `chmod go-w` the folder it names), and run the step again.

Two things, and that is the whole list. It used to be four, because the certificate and the
attachments lived outside `backend/data/` — anywhere the hardened service was not allowed to write
was also somewhere a backup could quietly miss. They are inside it now.

Keep both somewhere the production host cannot take down with it, and never the key beside the
off-site copy.

## What runs automatically

- **Daily auto-backup** — the app makes a consistent `VACUUM INTO` snapshot to
  `backend/data/backups/auto/balance_<YYYYMMDD>.db` (one per day; the name is the database
  file's, so a second database in the same data directory — `review.db` — gets
  `review_<YYYYMMDD>.db` beside it, never over it) and keeps the last
  `AUTO_BACKUP_RETAIN_DAYS` (default 7) of its own. Set `AUTO_BACKUP_ENABLED=false` in `.env` to disable it
  entirely; `BALANCE_DEPLOYMENT=cloud` turns it off by itself, since a Balance Cloud tenant is
  copied off the machine every night by the hosting side. These snapshots live on the **same host** — they protect
  against accidental deletes/corruption, not against losing the host.
  > **Every copy on the host is encrypted (#2081).** The daily copy and the copies before an update,
  > an installer run, a restore, a reset or repair and a key rotation are no SQLite files: each is
  > encrypted (AES-256-GCM, a chunk at a time) under a random key of its own, which the copy's header
  > holds twice — under a key derived from `SECRET_KEY` (the server's slot, for the restores on this
  > host), and, once a recovery key exists, under the recovery key, whose slot also carries the
  > `SECRET_KEY` the copy was made under. The plaintext step `VACUUM INTO` writes is a 0600 file beside
  > the copy, gone once the copy is written; one a crash left is removed at the next start, and the
  > first start after the update encrypts every copy made before it, keeping its name and date, once
  > the update has passed its checks: one that fails rolls back to a version whose restore helper
  > cannot open an encrypted copy.
  > **What it protects against:** the server's key is in `.env` on this same host, so it protects a
  > copied backup file (a leaked folder, a disk or VM image without `.env`), not against whoever can
  > read `.env`. Until a recovery key exists a copy has the server's slot only: without `.env` no copy
  > can be restored. A new recovery key (setup, or Settings → System, there right after the key is
  > shown, #2163) seals every copy on the host to it, through the server's own slot; only the header
  > changes. To read one by hand, as the service user from `backend/`:
  > `.venv/bin/python -m scripts.backup_copy decrypt <copy> <new file>` (a new 0600 file).
- **A copy before a step that deletes rows** — starting the filing over, resetting one bank
  account and the repair scripts each copy the database into `backend/data/backups/manual` first,
  as `<db>.<what>.<time>.bak`, encrypted as the daily copy is. Each new copy prunes that folder as the
  daily snapshots are pruned:
  the newest `AUTO_BACKUP_RETAIN_DAYS` (default 7) copies of that database stay, and always the
  newest of each kind, so the way back from a repair outlives any number of resets after it. A file
  of another name in that folder is left alone. Every copy aside, and the pre-restore copy, asks for
  its room first (#2324): twice the database, its `-wal` included, and 64 MiB beside it, or the step
  is refused before anything is written or changed (507 for a reload, asked before the bank is, and
  for a restore; a failed task for starting the filing over; `no_backup` for the month catch-up).
  A repair's copy asks the same (#2326): its script stops before it changes anything, and the
  two repairs under Settings (a statement imported twice, the old statement's keys) answer 507.
  A restore under Settings counts its upload before writing a byte: twice what the upload says
  it is (it and the file opened from it), or twice the 256 MiB an upload may be, plus 64 MiB,
  and a `.bkp`'s database again once its header names its size. The recovery-key restore
  (`restore_with_recovery_key`) asks before its copy of the database it replaces: exit 3, nothing changed.
  Under `BALANCE_DEPLOYMENT=cloud` one copy of each kind stays: a new copy removes the older ones of
  its own kind once it is written (the same `<what>` in `backups/manual`, or the older
  `backups/pre-restore-*.db` for a restore's copy), never another kind's, so the scheduled month
  catch-up never takes the way back from a restore or a reset. A repair's copy prunes its own kind
  the same way (#2326).

## Verification runs by itself; the off-host copy is yours to set up

A backup you have never restored is not a backup, so **Balance restore-drills its own newest
snapshot** — open it with the server's key, restore, `PRAGMA integrity_check`, row-count compare —
every `BACKUP_DRILL_INTERVAL_DAYS` (7 by default). The opened copy lies beside the copy (or in the
drill's work folder), never in `/tmp`, and is gone afterwards; a copy the key does not open is a drill
that failed. It runs inside the backend service, exactly like
the daily backup does, so it needs no unit file, no `sudo`, and no decision from you. The
result lands in `backend/data/restore_drills/`. The dashboard warns if the last drill failed or
found no snapshot, if no drill has passed yet, or if the last drill that **passed** is older than
`BACKUP_DRILL_STALE_ALERT_DAYS`. A drill
that ends in an error is re-run every night, and a re-run is not a pass, so a drill that keeps
erroring still ends in the warning. With `AUTO_BACKUP_ENABLED=false` the in-process drill does not
run and the dashboard shows no backup warnings; the optional verify and off-site timers are not
affected.

That leaves one thing the app cannot do for you: **putting a copy on another machine.** Every
snapshot lives next to the database, so a dead disk takes the data and all seven copies
together. Off-host copying stays opt-in because only you can supply a destination — but the
dashboard warns when no copy has completed within `BACKUP_OFFSITE_STALE_ALERT_DAYS`, so its
absence is visible rather than assumed fine.

```bash
# Copy the newest backup off-host (configure a destination first — see below):
bash scripts/backup_offsite.sh

# Run a drill by hand (the scheduled one already does this):
bash scripts/verify_latest_backup.sh
```

Both record what happened where the app can see it: the drill writes a JSON report, and the
off-host script writes `backend/data/backups/.offsite_last_run.json` — including when it ran
with no destination configured, which is precisely the case that used to look like success.

Scheduling the off-host copy needs the provided systemd units (the drill does not):

```bash
sudo cp deploy/systemd/balance-backup-verify.* /etc/systemd/system/
sudo cp deploy/systemd/balance-backup-offsite.* /etc/systemd/system/

# The off-site unit runs as root, for root's rclone.conf, and from the root-owned copy of the
# script the installer puts in /usr/local/sbin/balance-backup-offsite on every run (#1930): a root
# job never runs a file the service user can rewrite. An update through the app cannot write there,
# so the copy changes when the installer runs again; to put it in place by hand:
sudo install -m 0755 -o root -g root scripts/backup_offsite.sh /usr/local/sbin/balance-backup-offsite
# A unit set up before ran scripts/backup_offsite.sh from the tree; the next run of the installer
# points its ExecStart at the copy and leaves the rest of it alone.
# Off-host destination — edit the .service and set:
#   Environment=BALANCE_BACKUP_RCLONE=remote:bucket/balance   (`remote` must be an rclone *crypt* remote)
# and, only to keep the copies there longer or shorter than 30 days (0 keeps every copy):
#   Environment=BALANCE_BACKUP_OFFSITE_RETAIN_DAYS=30
sudoedit /etc/systemd/system/balance-backup-offsite.service

sudo systemctl daemon-reload
sudo systemctl enable --now balance-backup-verify.timer balance-backup-offsite.timer
systemctl list-timers 'balance-*'
```

After the first off-site run, check its journal shows an actual copy — an *unconfigured*
destination exits successfully with a "not configured" message, so the timer looks healthy
while copying nothing and the unit never shows as failed:
`sudo journalctl -u balance-backup-offsite.service -n 20`.

> **The off-host copy is encrypted, or it is not sent (#1124).** It contains your full financial
> history, so the script checks the destination's remote with `rclone listremotes --long` and
> sends only to one of type `crypt`. A plain remote, a local path and `BALANCE_BACKUP_RSYNC` are
> refused: the run exits 1, records `refused`, and the dashboard keeps its *No off-site backup*
> warning, saying why. Wrap your storage remote in a crypt remote (`rclone config`, type `crypt`)
> and point `BALANCE_BACKUP_RCLONE` at that.

**What leaves opens only with the recovery key (#2081).** The file sent is the newest daily copy
with its recovery slot only: the server's slot, whose key is in `.env`, is left out, so whoever
holds the off-site copy and `.env` together still opens nothing. The backend's own script makes it,
run as the owner of the data with an empty environment, so nothing the unit's environment carries
reaches that user (`scripts.backup_copy offsite`, into `backups/offsite/`), and it is removed once sent. A copy without a recovery slot (made while there was no recovery key) is not
sent: the run exits 1, records `no_recovery_key`, and the dashboard says so. **An update through the
app does not refresh root's copy of the script** in `/usr/local/sbin`: run the installer once after
this update, or until then the old script sends the daily copy with both slots.

### What the off-site job does — and does not — cover

`backup_offsite.sh` copies exactly **one file**: the newest daily database snapshot, with its
recovery slot only.

**It keeps the copies there for 30 days (#1908).** After each copy lands, it deletes from the same
destination the copies whose name dates them 30 or more days back (`balance_<YYYYMMDD>.db`), so
about thirty nightly copies stay, and something you delete in Balance is gone from the off-site
copies 30 days later, provided the storage deletes what it is told to (below).
`BALANCE_BACKUP_OFFSITE_RETAIN_DAYS` in the unit sets another number of days, and `0` keeps every
copy, as the script did before. It never deletes the newest copy, even when every copy is older (a
daily snapshot that stopped does not empty the destination), and never a file that is not one of
its own copies, nor anything in a subfolder. A retention that is not a whole number of days, or a
listing that fails, deletes nothing; a delete that fails leaves that one copy, and the others past
the retention still go. Either way the new copy stays, the stamp still records it, and the run
exits 1, so the unit shows as failed in `systemctl --failed`.

- **The storage must delete for real.** What a delete does is up to the storage the crypt remote
  wraps, and several keep what they are told to delete (rclone's documented defaults, not measured
  here): Backblaze B2 only hides the file unless the B2 remote has `hard_delete = true`, and a
  bucket's default lifecycle keeps every hidden version; an S3 bucket with versioning on keeps the
  old version until a lifecycle rule expires noncurrent versions; Google Drive moves the file to its
  trash unless `use_trash = false`, and OneDrive to its recycle bin unless `hard_delete = true`.
  Set that on the storage remote (`rclone config`), or the copies outlive the 30 days there.
- **Its key needs delete rights.** An append-only or write-once key can copy but not prune, so
  every run then exits 1 and alerts. Give it delete rights, or set the retention to `0` and prune
  there yourself.
- **Updating from a version without it prunes at once.** The first run after the update deletes
  every copy there dated 30 or more days back, a year of history included. To keep them, set the
  retention in the unit (`0` keeps every copy) before you update.
- **The days are the host's.** The script counts today on the host's clock and reads each copy's
  date from its name, which is the installation's day. On a host more than five hours ahead of the
  installation a copy goes a day early, and with the installation 19 or more hours ahead of its
  host (New Zealand on an American host) a day late. `Environment=TZ=` with the installation's
  zone in the unit makes both count the same days.
- **Switching it off stops the pruning too.** Once the timer is gone, or the installation is
  removed, the copies already there stay until you delete them yourself
  (`rclone purge remote:path`).

It does **not** cover the other artifacts:

- **The Enable Banking cert has no automated off-host path.** It is a file in
  `backend/data/certs/`: copy it off-host yourself, once, and again when it is renewed. `.env` is no
  longer needed to restore the database — the recovery key is (#2081).
- **`backend/data/report_archives/` is outside every backup path** — the daily snapshot, the
  Settings download (the Fernet `.bkp` too — it is database-only), the off-site copy and the
  verify drill all handle only the database. If archived report PDFs matter to you, add that
  directory to your own off-host copy — and treat it with the same encrypt-at-rest care as the
  database: the PDFs are plaintext financial reports.
  **And it is pruned**: an archived report older than `REPORT_ARCHIVE_RETENTION_DAYS` (default
  365; `0` keeps them) is deleted weekly, row and file — so an off-host copy is the only place
  an older print survives. The same weekly job deletes attachments no transaction points at
  any more once `ATTACHMENT_ORPHAN_RETENTION_DAYS` (default 365) have passed since they were
  unlinked, or since the upload for one that never had a booking; a receipt a booking still holds
  is never pruned, whatever its age.
- **The rclone *crypt* password (and `rclone.conf`) is itself unrecoverable state.** Losing the host must not mean losing the ability to *read* your
  off-site backups — store the crypt password with the recovery key, in your password manager, and
  neither of them in the storage account the off-site copy is in.

### Seeing that something failed

A failed unit shows in `systemctl --failed` and in the journal; the dashboard shows its own
notices when backups are late or failing. Detecting a job that *never runs* (a dead backup timer) needs the external heartbeat monitor —
see [ops/uptime-monitoring.md](../ops/uptime-monitoring.md).

## Restoring

### From the dashboard (preferred)

Settings → restore an uploaded `.db` — or a `.bkp`: the encrypted download restores through the
same upload (it decrypts with the running `SECRET_KEY`, so restore the original `.env` first). A copy
from `backend/data/backups/` restores the same way (#2081): opened with the server's key first, into
a file beside the database. A copy of another machine, or the off-site copy, opens with the
recovery key typed in the field under the restore's warning (form field `recovery_key`); its
encrypted fields are then re-keyed from the `SECRET_KEY` the copy was made under onto this
server's, the step a rotation takes, before the live sign-in is written into it. So is a copy of
this server made before a key rotation. A copy that does not open is refused (422,
`backup.copy_refused`) and nothing changes. The app validates the magic header,
`PRAGMA integrity_check`, required tables, and that the backup's Alembic
`version_num` matches the running schema, and that it holds the running database's triggers and
views, none more (a crafted one would run on the restore's own writes, #2102) and none fewer (a money
twin without its trigger stops following its amount, #2155), makes a pre-restore backup, swaps the
DB atomically, cleans up WAL/SHM, and restarts the backend. From just before the swap another process
(an operator script, a `sqlite3` shell) that opens the file being replaced is answered "database is locked", so
no log of the old file lands beside the restored copy (#2998); once the copy is in place it opens that one. A
process that already has the database open when a restore starts would keep the replaced file and, on its first
read after the restart, read it through the restored copy's log: the restore waits up to five seconds for it to
close the database and otherwise answers 409 and changes nothing (#3009). The pre-restore backup is encrypted. Once an account exists the restore
asks for the password and the current authenticator code first (form fields `current_password`
and `totp_code` on `POST /api/v1/system/restore`; the password alone while the account has no
authenticator yet; a refusal answers 403), and so do the two downloads, `POST
/api/v1/system/backup` and `POST /api/v1/system/backup/online` — a script holding the machine
`API_TOKEN` included. **The restore keeps the sign-in you have now**: the account, its password
and authenticator, the signed-in devices, passkeys, recovery codes, API keys and the login audit
— and the recovery key's public half (#2081), so the copies after it go on opening with the key
you hold; with none there yet, the key you typed to open the copy becomes it — are written into the restored database before it takes the live one's place, so a backup from
before a new password or "sign out everywhere" does not bring the old ones back. Only onto an
installation with no account yet (a new machine before setup) does the backup's own sign-in
come with it; where `SETUP_TOKEN` is set, that restore needs the setup token in `X-Setup-Token`,
as setup does (403 without it, #2625), and a cloud installation without one refuses it. A `.bkp` must hold
exactly one database file, no larger than the upload limit (256 MB) once unpacked; anything else is
refused with 400 before it is written to disk. It is decrypted into a temporary file beside the
database and unpacked from there, a chunk at a time, so the room a large restore needs is on that
disk rather than in memory. The `.bkp` download is packed and encrypted the same way, in a
hidden `.part` folder under `backups/` beside the database rather than in the system's temporary
directory, which may be a tmpfs held in memory; nothing of it stays there once it has been
sent, and the backend's start removes one a stopped process left. It asks for about one and a half
times the database's size free on that disk and 64 MiB more, again before the token is written,
builds one download at a time, and answers 507 rather than fill it.

### Manually (host recovery)

```bash
sudo systemctl stop balance.service
# On a new host, put back the old host's backend/.env and the Enable Banking cert first: decrypt
# opens the copy with the key in that .env, and the copy's secrets come out under it; keep it.
# A copy this server made is encrypted (#2081): open it with the server's key into a new file.
( cd /opt/balance/backend && sudo setsid -w runuser -u balance -- .venv/bin/python -m scripts.backup_copy decrypt \
    /path/to/backup/balance_<ts>.db data/balance.db.restoring )
sudo mv /opt/balance/backend/data/balance.db.restoring /opt/balance/backend/data/balance.db
sudo rm -f /opt/balance/backend/data/balance.db-wal /opt/balance/backend/data/balance.db-shm
sudo chown balance:balance /opt/balance/backend/data/balance.db
sudo systemctl start balance.service
bash scripts/smoke_check.sh    # confirm it came back healthy
```

**This path brings back the backup's own sign-in**, unlike the restore in the app: the password,
authenticator, signed-in devices, passkeys, recovery codes and API keys as they were when the
backup was made, an old password and a device signed out since included. So does the restore of
an update's snapshot (below). If that matters, sign in afterwards, choose
**Sign out everywhere** under Settings → Devices and sessions, and set the password again.

> Restoring a DB backup by hand (`backup_copy decrypt` above) requires a `SECRET_KEY` in `.env` that
> opens the copy: the **original** one it was made under, or this server's after a rotation, which
> wraps every copy on the server again. Its two Fernet-encrypted columns (see below) come out under
> the key it is opened with, moved onto it when the copy was made under an older one (#2171), so keep
> that `.env` afterwards; a secret that does not open under the key the copy names is cleared and
> named, and set up again afterwards. If you no longer have such a key, restore with the recovery key
> instead (below), which re-keys them; without either, don't restore against a mismatched one — if
> only 2FA is affected, run the host-side 2FA reset (see [locked-out.md](locked-out.md)).

### On a new machine, with the recovery key

A copy of the old machine — one from its `backups/`, or the off-site copy fetched through the rclone
crypt remote (`rclone copy remote:path/balance_<YYYYMMDD>.db /tmp/restore/`) — restores on a fresh
install with only the file and the recovery key (#2081):

```bash
sudo systemctl stop balance.service
sudo install -o balance -g balance -m 0600 /tmp/restore/balance_<YYYYMMDD>.db /opt/balance/backend/data/
( cd /opt/balance/backend && sudo setsid -w runuser -u balance -- .venv/bin/python -m scripts.restore_with_recovery_key \
    data/balance_<YYYYMMDD>.db )      # asks for the recovery key; never pass it as an argument
sudo systemctl start balance.service
```

The key is typed or pasted at the prompt (or piped in), never given on the command line, where it
would stay in the shell's history. The script refuses while the backend runs; it opens the copy into
a 0600 file in `backups/` beside the database (one an interrupted run leaves is removed at the next
start), checks
it, migrates a copy of an older version (one of a newer version is refused: update first), checks it
against the database it replaces as the restore under Settings does — the tables every ledger holds,
and the same triggers and views, no more and no fewer (#2163) — moves the
encrypted fields from the old machine's `SECRET_KEY`, which the recovery slot carries, onto this
machine's with the step `rotate_secret` takes, keeps the database it replaces as an encrypted
`backups/pre-restore-<stamp>.db`, and puts the copy in its place. A secret of the copy that does not
open under the key the copy names — a notification channel left under an older key — is cleared and
named, not the copy refused (#2163): set it up again (a channel's target, the SimpleFIN connection; the
authenticator with `scripts.reset_2fa`). A wrong key, or none, changes nothing (exit 3). The copy's own sign-in comes with it: you sign in with the old machine's password
and authenticator. The recovery key you typed becomes this installation's, so the copies made after
the restore open with it, also when the copy's database still named an older key (a copy sealed to a
new key after it was made). What the copy does not hold — the Enable Banking certificate and attachments —
you put back as below. **Do not put the old `.env`'s `SECRET_KEY` back afterwards**: the fields now
open under the new machine's key.

### Finishing a rolled-back deploy (migration mismatch)

`scripts/apply_update.sh` auto-rolls the **code** back to the previous commit if the post-update
smoke check fails, but it does **not** revert **database migrations** — the schema stays at head
(reverting the live financial DB automatically would silently drop any writes made since the
update, so a human decides). The rolled-back older code then runs against a newer schema, and it
**starts**: `scripts.init_db` (run on every start of the unit) sees a revision it does not know,
says so in the journal, and leaves the database alone instead of failing `upgrade head` (#1361) —
a newer migration that only adds keeps everything the older code reads. A migration that removes
something does not, and since #1953 the database keeps the newest one it went through: older code
that does not know it does **not** start, and the journal names that migration and the way back
(update the code again, or restore the copy below). Code from before #1953 cannot tell and starts
anyway. The one contraction so far, the removal of `rule_suggestion_dismissals` (#1320), leaves one gap: the older
code's reset still empties that table, so its **Forget what Balance learned from you** and **Clear
all filing** stop with an error and change nothing until the code is updated again (see
[updating.md](updating.md#an-update-that-asks-for-v030-first)). Updating the code again brings the
two level. The recovery itself runs every step to its end, restarts the
services and writes the status even when one of its steps fails, and names that step in the
status. Only if a *new migration* is what broke the deploy, finish the rollback with the
one-command helper:

```bash
sudo bash scripts/restore_pre_update_snapshot.sh <copy>   # the copy the failure message names
sudo bash scripts/restore_pre_update_snapshot.sh          # the same copy, from last-failed-update
# sudo bash scripts/restore_pre_update_snapshot.sh --yes  # skip the confirmation prompt
```

Which copy (#1930): the failure message, and the status the app reports, name it with its path.
It is the copy from before the update that failed, or, after several failed updates with no
successful one between, the copy from before the first: a retry copies a database the first
failure may have migrated already, as long as the database is still where that failure left it
(its revision then, and a revision or schema unlike the copy's): a later failure after a restore,
after an installer update or after a failure that left the database alone names its own copy, so
the command never drops the weeks of use since. Without an argument the helper restores that same
copy, which `backend/data/backups/pre-update/last-failed-update` records until a restore, an
installer update or an update that succeeds removes it; only when no update named one does it
take the newest. That record and `pre-update/` lie in the service user's tree and the helper runs
as root, so it follows the record only to a regular file, not a link, directly in `pre-update/` and
named as an update names its copies; anything else it refuses, restores nothing, and asks you to
name the copy. The newest it takes only among such copies.
A restore and an installer update also remove the failed update's status, so the Settings → System
card no longer offers the restore command. Each copy's name carries the database's migration
revision, `balance_<stamp>_<revision>.db`. It restores onto the database the app reads
(`DATABASE_URL` in `backend/.env`, else `backend/data/balance.db`).

The copies are encrypted (#2081): the helper first opens the one it restores with the server's key,
through the backend's own script and as the owner of the data, into a 0600 file beside the database;
a copy made before a key rotation has its secrets moved onto the current key there (#2171), as the
restore under Settings moves them. A copy that does not open stops nothing. It stops the backend then (#1380): the database runs in WAL
mode, and a copy taken while the service writes can miss its newest writes. Then it takes a **safety
copy** of the current DB, encrypted (into `backend/data/backups/pre-restore/`, with the `-wal`/`-shm`
files beside it when a stop that was not clean left them), restores the pre-update copy, clears WAL/SHM,
restores ownership, restarts, and smoke-checks. A safety copy that fails restores nothing and starts
the backend again. When the backend's Python does not start (a rollback that names `backend-deps`
left `backend/.venv` broken, #2163), a copy still in plain SQLite is copied as it is and the safety
copy is plain too, 0600, until the backend encrypts it at its next start; an encrypted copy is then
refused with that reason, not the key's. It is **manual only** — never run automatically.

> **Prevention — expand-only migrations.** New migrations must be **expand-only** (additive) so a
> code-only rollback is always safe; a destructive change is split across two deploys (ship the
> code that stops using the column first, contract in a later deploy). This is checked by
> [scripts/check_migration_expand_only.py](../../scripts/check_migration_expand_only.py) — a
> contracting `upgrade()` or helper it uses (drop/rename column or table, add NOT NULL — including
> a new NOT NULL column without a server default — add a unique constraint or index, a check
> constraint or a foreign key, narrow a type, or destructive SQL handed to `execute`,
> `exec_driver_sql`, `sa.text` or `sa.DDL`, written in the call or held in a name) must carry a
> `# balance:allow-contract: <reason>` marker confirming the two-phase intent, and the marker
> counts only in a revision whose `upgrade_floor` names an earlier revision: the update then
> refuses to jump to it from before that floor.

## Rotating SECRET_KEY

Rotation replaces a *known* key (still in `.env`) with a fresh one and re-encrypts the two
`SECRET_KEY`-derived DB columns (`auth_users.totp_secret`, `notification_channels.target_encrypted`)
in place — nothing is lost and no re-enrolment is needed. It does **not** log anyone out (sessions
are keyless SHA-256) and does not touch WebAuthn, Enable Banking, or Argon2 password/recovery
hashes. The copies under `backend/data/backups/` follow (#2081): the server's slot of each is wrapped
again under the new key, after the database is committed and before `.env` is written, so every copy
on this host opens under the new key; only the header changes. A copy holds the database as it was
made, so one from before the rotation still has the columns under the old key; both its slots
name that key, and a restore through Settings or with the recovery key re-keys them onto the current
one. It **cannot**
re-encrypt already-exported `.bkp` backups (off-box, encrypted with the old key) — take a fresh one
afterwards.

The key-check file beside the database (`backend/data/key_check.json`, 0600: a random nonce and an
HMAC under a key derived from `SECRET_KEY`, never the key) follows the database too: the rotation
removes it just before its commit and writes it again under the new key after it, so a rotation
killed in between leaves no file rather than the old key's. The app writes it at start when it is missing
or not a well-formed v1 file (an older format), and only when its key opens every value the database
holds encrypted under a key derived from `SECRET_KEY` (the authenticator's secret, the notification
targets, the SimpleFIN access, the waitlist's key), or the database holds none: a server started
with the wrong key, or a rotation that committed and then failed to write both this file and `.env`,
writes no file rather than one that proves the wrong key, and logs a warning. It never writes over a
file that does not match its key — that file is the sign that key and data parted. A demo backend
writes none. When the file no longer matches although key and data are known to agree (a roll back
to the pre-rotate snapshot with `.env.bak`, or a rotation killed before it wrote `.env` on a database
that holds no encrypted value, whose next start wrote the old key's file), delete `key_check.json`; the next start writes it under the running key once that key
opens the data.
`python -m app.cli.key_check verify <file>` (from `backend/`, the key read as the app reads it:
the environment's `SECRET_KEY`, then `.env`'s; there is no `SECRET_KEY_FILE`, and a call that sets
one is never checked: exit 3, or 2 when there is no file) checks a key against it without opening the database: exit 0
`key-check: ok`, 1 `key-check: wrong key`, 2 `key-check: unproven (no file)`, 3 `key-check:
unreadable` (a wrong call too, `-h` included; a path that starts with `-` goes after `--`).

Rotation is crash-safe by design: before touching anything it backs up `.env`, stashes the new
key to a file, and takes its own database snapshot, encrypted
(`backend/data/backups/pre-rotate/balance_<stamp>.db`; the CLI prints the path, and a snapshot
failure aborts the rotation before anything has changed). No manual pre-rotation backup is
needed.

Both `install.sh` and `scripts/apply_update.sh` run the healing form (`rotate_secret --auto`, after
the `.env` setup and before migrations), so re-running either on a box still carrying a placeholder
key mints a real key and re-encrypts the at-rest secrets. Healing a box is therefore **one command,
as root** — it needs root to write `/etc` and manage the services (the `balance` service user
can't):

```bash
sudo bash install.sh
```

> Cloning the public repository needs no credentials. Pass a GitHub token as the first argument
> (`sudo bash install.sh <token>`, or `sudo bash install.sh --token-file=PATH` to keep it out of the
> process list) **only** if you install from a private fork.
>
> A note on what that run does to the checkout. The **piped** one-liner, a run from a checkout
> *outside* `/opt/balance`, and a run from *inside* `/opt/balance` on a clean `main` all fetch
> new code: each first snapshots every `backend/data/*.db`, then resets `main` to the newest
> release (`origin/main` without one, or on the update channel `main`, #2085). From inside `/opt/balance` on a `main` with changes to tracked
> files, on a named branch other than `main` or on a detached HEAD, it stops at its start and
> changes nothing — no build, no migration (#1362): the backend service refuses to start from such
> a tree, and the run's migration step would have moved the database to that tree's schema
> first. Commit or discard the changes, or switch back to `main`, and run it again (see
> [install.md](install.md), option 2). The updater (`apply_update.sh`) refuses the same way,
> before its snapshot and its pull. Only an untracked file on a path the update's commit tracks makes
> the installer build what is there without updating: it fetches, leaves the checkout as it is,
> and says so at the start and again at the end; where the `balance` user exists it stops instead
> (#2190). (Until 5 September 2026 a run from inside skipped
> the update silently, and a website host rebuilt yesterday's code twice without a word.) On a
> dev box, run `git status` first and stash or commit anything worth keeping.

It's a no-op on a box whose key is already real. (Transition caveat: on a box whose *on-disk*
`install.sh` still predates this heal step, the first run stops at the migration step — the updated
validator rejects the placeholder before the older installer reaches the heal; just run it again, or
use the CLI below for a clean single pass.)

**Fallback — the CLI directly** (when a full `install.sh` run isn't the right tool: a targeted heal
on an already-updated box, or a deliberate rotation of a real key). No `git pull` — this assumes the
code is already present. Run the tools as the **service user** so `.env` and the database stay
`balance`-owned:

```bash
sudo systemctl stop balance.service
( cd /opt/balance/backend && sudo setsid -w runuser -u balance -- .venv/bin/python -m scripts.rotate_secret --auto )  # bare/--yes for a REAL key
( cd /opt/balance/backend && sudo setsid -w runuser -u balance -- .venv/bin/python -m scripts.init_db )               # apply migrations
sudo systemctl start balance.service
# Verify: log in with a fresh authenticator TOTP code — it must succeed against the re-encrypted secret.
```

**Three crash windows, each with a documented, safe recovery** (the CLI prints the same guidance and
exits `1`/`2`/`2` respectively):

- **Before the DB commit** (exit `1`) — `.env` and the database are both unchanged; just re-run
  `rotate_secret --auto`. Two refusals come before any change too (#2719): a file in
  `backend/.env-backups/` (or a snapshot in `backups/pre-rotate/`) whose number after the timestamp
  is not written in the digits 0-9 is named, for you to rename or remove; and when the ring folder
  cannot be synced, the run removes the stash and `.env` backup it had just made, or names those it
  could not remove.
- **After the DB commit, before the `.env` write** (exit `2`) — the database is already on the new
  key but `.env` still holds the old one. Recovery: put the **stashed** new key (the CLI prints its
  path, `backend/.env-backups/.env.newkey.<timestamp>`) into `backend/.env` as `SECRET_KEY=<value>`. **Never
  restore the database** (it's already correct) and **never re-run rotation** (it would try to
  decrypt with the wrong old key).
- **At the DB commit** (exit `2`, "it is not known whether the database is rotated", #2708) — the
  commit may or may not have landed, so the stash is kept. Re-run the rotation: if it refuses the
  old key, the database is already on the stashed key; put that key into `backend/.env`. A re-run
  never writes over the stash, the `.env` backup or the snapshot of an earlier run: each is made
  only where no file of its name exists, and a rotation in the same UTC second takes the name past
  the highest that second already used (`<timestamp>.1`, `.2` …, #2715). The copies
  in `backups/` were not moved to the new key on this path and still open under the old key, which
  the `.env` backup the CLI names keeps.

If 2FA itself is the problem (lost authenticator + recovery codes, or `totp_secret` left
undecryptable by a hand-edited key instead of a rotation), the host-side 2FA reset is the
supported alternative to keeping/recovering the original `SECRET_KEY` — it drops the account
back to the setup wizard with your data and password intact (the reopened wizard asks for that
password; `--new-password` sets a new one on the host). The full procedure, including its
security caveats, lives in [locked-out.md](locked-out.md).

## Upgrading a legacy root install

An install from an OLD Balance version — set up as **root** (no `balance` service user, no `sudo`),
with a directory layout that predates the current `install.sh` — needs care. `install.sh` assumes
the app already lives at `/opt/balance` as a git checkout. It has two guards: on an existing
`/opt/balance/.git` checkout it snapshots every `backend/data/*.db`, and the database the app
reads wherever it lies, to `backend/data/backups/pre-upgrade/` (same host) before `reset --hard`
(a copy of the app's database that fails stops the run; any other is best-effort), and it
refuses to `rm -rf` a directory holding a `.db` (it looks up to 4 levels deep and ignores
anything under a `backups/` folder) unless `BALANCE_FORCE_WIPE=1`. The guards only
inspect `/opt/balance`: a legacy install living elsewhere still gets a fresh empty clone with
your data stranded at the old path, and the snapshot stays on the box being upgraded — so the
off-box cold backup below is still mandatory. Work the gates first; **if any trips, stop and
migrate by hand.**

### 1. Go / no-go — read-only checks on the box

```bash
# Where do the app + DB live, and is it /opt/balance WITH a .git?
systemctl cat <your-unit> 2>/dev/null | grep -Ei 'WorkingDirectory|ExecStart|^User='
ls -la /opt/balance/.git 2>/dev/null || echo "NO /opt/balance/.git"
grep -E '^DATABASE_URL' <appdir>/backend/.env ; find / -xdev -name balance.db 2>/dev/null

git -C <appdir> ls-files | grep -iE '\.(db|sqlite)'      # is the DB TRACKED? (must be EMPTY)
git -C <appdir> status --porcelain                       # uncommitted edits reset --hard would discard
git -C <appdir> rev-parse HEAD                            # record this — the commit to roll back to
sqlite3 <db> "SELECT version_num FROM alembic_version;"  # exactly 1 row, an id present in backend/alembic/versions/
sqlite3 <db> "PRAGMA integrity_check;"                   # must say 'ok'
id balance ; command -v sudo                             # install sudo FIRST if absent (hardening needs it)
```

**Stop and migrate by hand if:** the app is not at `/opt/balance/.git` (install.sh refuses the
`rm -rf` if it finds a `.db` under `/opt/balance`, but a legacy install elsewhere is untouched —
you get an empty clone at `/opt/balance` and your data is stranded at the old path); the DB is
**tracked** in git (`reset --hard`
deletes it); or the stamped `alembic_version` is not one of the current migration ids (`alembic
upgrade head` aborts with "Can't locate revision"). To relocate safely: clone fresh into
`/opt/balance`, then copy the real `backend/data/` and `backend/.env` in **before**
the first migration.

### 2. Cold backup, off the box (install.sh's own pre-upgrade snapshot stays on the same host)

```bash
sudo systemctl stop <your-unit>       # or: sudo pkill -f uvicorn
sqlite3 <db> ".backup '/root/balance-preupgrade-$(date +%F).db'"   # consistent single-file snapshot
cp <appdir>/backend/.env /root/env.preupgrade
cp <appdir>/backend/data/certs/balance.pem /root/balance.pem.preupgrade 2>/dev/null
sqlite3 /root/balance-preupgrade-*.db "PRAGMA integrity_check; SELECT count(*) FROM transactions;"
scp /root/balance-preupgrade-*.db /root/env.preupgrade /root/balance.pem.preupgrade you@another-host:
```

Keep these together — the `.env` **`SECRET_KEY`** decrypts the 2FA and notification secrets; a DB
copy alone is not recoverable.

### 3. Dry-run the migration on a COPY (proves the whole chain works on YOUR data)

```bash
cp /root/balance-preupgrade-*.db /tmp/dryrun.db
git clone https://github.com/meetbalance-app/balance.git /tmp/balance-new
cd /tmp/balance-new/backend && uv sync --frozen
DATABASE_URL='sqlite+aiosqlite:////tmp/dryrun.db' uv run alembic upgrade head   # must finish clean
sqlite3 /tmp/dryrun.db "PRAGMA integrity_check; SELECT count(*) FROM transactions;"   # count unchanged
```

If it fails (e.g. `009_normalize_ibans` aborts on duplicate IBANs), fix the cause **before** touching
the real box. `alembic downgrade` is NOT a rollback here — several downgrades are no-ops or lossy.

### 4. Upgrade — only after the gates pass and the dry-run is green

```bash
sudo apt-get install -y sudo          # else the box half-migrates: user created, but services stay root
git -C /opt/balance status            # must be clean — reset --hard discards uncommitted work
sudo bash install.sh                  # creates the balance user, hardens, migrates, rebuilds, restarts
```

Then verify and clean up:

```bash
cd /opt/balance/backend && uv run alembic current                                    # == the head revision
sqlite3 /opt/balance/backend/data/balance.db "SELECT count(*) FROM transactions;"    # your rows survived
sudo systemctl disable --now <old-unit>   # kill any legacy root-named service (port 8000/3000 conflict)
# then log in with a fresh authenticator TOTP code.
```

### 5. Rollback if the migration fails halfway — restore the snapshot, never `alembic downgrade`

A failed `alembic upgrade head` leaves new code on a partially-migrated DB with **no automatic
rollback**. Restore the snapshot and reset the code. The installer stopped in its step 4, before
step 6 hands the tree to the `balance` user (and, on a box that never had one, creates it). Its
step 3 gave the tree to the user who ran the installer (the one `sudo` was run from, else root),
so that owner's git resets it and that owner writes the copies; root only reads its own files
under `/root` and hands them over, so it follows no link in a tree another user owns. The
`sudo setsid -w runuser -u balance -- git` of [updating.md](updating.md) is for a tree that user owns
(#2238, #2262). On a box where a `balance` user already existed, step 4 gave `backend/` to that user: there
pass `balance` as the second block's first argument (it writes only under `backend/`), and keep the
`git reset` as the tree's owner.

The second block runs as one script that stops at the first command that fails. Give it the one
snapshot step 2 wrote by its date (`YYYY-MM-DD`; several dated copies are never joined into one).
It refuses a missing or empty copy, writes each copy beside its target with a umask of 077 (`.env`
holds `SECRET_KEY`), and moves it over the live file only once it is whole and, for the database,
passes SQLite's integrity check and holds tables. So a missing or broken copy never truncates the
live database or `.env`.

```bash
sudo systemctl stop balance.service
OWNER="$(stat -c %U /opt/balance)"
sudo setsid -w runuser -u "$OWNER" -- git -C /opt/balance reset --hard <the-commit-recorded-in-step-1>
sudo bash -euo pipefail -s "$OWNER" YYYY-MM-DD <<'RESTORE'
OWNER="$1" SNAP="/root/balance-preupgrade-$2.db"
[[ "$2" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]] && test -s "$SNAP" && test -s /root/env.preupgrade
cat "$SNAP" | sudo setsid -w runuser -u "$OWNER" -- sh -c 'umask 077; cat > /opt/balance/backend/data/balance.db.restore'
sudo setsid -w runuser -u "$OWNER" -- test -s /opt/balance/backend/data/balance.db.restore
test "$(sudo setsid -w runuser -u "$OWNER" -- sqlite3 /opt/balance/backend/data/balance.db.restore "PRAGMA integrity_check;")" = ok
test "$(sudo setsid -w runuser -u "$OWNER" -- sqlite3 /opt/balance/backend/data/balance.db.restore "SELECT count(*) FROM sqlite_master;")" -gt 0
sudo setsid -w runuser -u "$OWNER" -- rm -f /opt/balance/backend/data/balance.db-wal /opt/balance/backend/data/balance.db-shm /opt/balance/backend/data/balance.db.restore-wal /opt/balance/backend/data/balance.db.restore-shm
sudo setsid -w runuser -u "$OWNER" -- mv /opt/balance/backend/data/balance.db.restore /opt/balance/backend/data/balance.db
cat /root/env.preupgrade | sudo setsid -w runuser -u "$OWNER" -- sh -c 'umask 077; cat > /opt/balance/backend/.env.restore'
sudo setsid -w runuser -u "$OWNER" -- test -s /opt/balance/backend/.env.restore
sudo setsid -w runuser -u "$OWNER" -- mv /opt/balance/backend/.env.restore /opt/balance/backend/.env
RESTORE
sudo systemctl start <the-service-you-can-start>
```

## Full host loss — rebuild from scratch

1. Provision a fresh Debian/Ubuntu host.
2. `wget -qO- https://meetbalance.app/install.sh | bash` (or clone + `bash install.sh`).
3. Before first login, restore the newest copy with the recovery key, as under "On a new machine"
   above (#2081): the old `.env` is not needed. Put back the Enable Banking cert in
   `backend/data/certs/` — and `chown balance:balance` anything you copy in as root (the
   sandboxed services cannot read or write root-owned files in their data paths).
4. `sudo systemctl restart balance.service balance-frontend.service`
5. `bash scripts/smoke_check.sh` and check the dashboard; sign in with the old machine's password
   and authenticator.

If the schema in the copy is older than the installed code, the restore script migrates it before it
re-keys it; one of a newer version is refused. Verify with `cd backend && uv run alembic current`.
Without the recovery key, the way back is the old way: the original `.env` and
`scripts.backup_copy decrypt`, as under "Manually" above.

### Post-restore checklist — what the installer does *not* bring back

A fresh `install.sh` reinstalls the app and the three main systemd units, but several pieces of a working setup live outside the repo
and outside every backup. Walk this list after a rebuild:

- [ ] **The rest of the old `backend/.env`**, if you kept it — never its `SECRET_KEY` over a
  database the recovery key re-keyed (#2081). A fresh install mints new API/provider keys; the
  `VAPID_*` push keys live only in `.env`, and without the originals every browser push
  subscription in the restored database is dead and must be re-subscribed.
- [ ] **The Enable Banking certificate** (`backend/data/certs/`) — never touched by the installer.
- [ ] **The backup timers** — `balance-backup-verify.*` and `balance-backup-offsite.*` are
  installed manually (section above), including the hand-edited off-site destination line in
  the copied service file.
- [ ] **The rclone destination config** — root's `rclone.conf` with the crypt password.
- [ ] **`backend/data/report_archives/`** — if you kept an off-host copy of the archived
  report PDFs, put it back; the restored database rows point at those files.
- [ ] Any reverse-proxy or `.env` customisations you made per [expose.md](expose.md)
  (`TRUSTED_PROXY_IPS`, `WEBAUTHN_*`, `EXPOSE_HOST`).

## If you suspect the box or a backup was compromised

Two facts shape the response: **`SECRET_KEY` rotation revokes no sessions** (session tokens are
random values independent of the key — rotating alone does not eject anyone), and a stolen
*plaintext* backup or `.env` cannot be un-stolen — assume its contents are read. A copy from
`backups/` is encrypted (#2081), but one stolen together with `.env`, or with the recovery key,
is as good as plaintext.

Work through [locked-out.md](locked-out.md)'s "If you suspect someone else got in" sequence
first (change password — which revokes every other session —, wipe passkeys, reset 2FA for
fresh codes). Then, additionally:

- **Terminate every session including your own:** *Sign out everywhere* under Settings → Devices
  and sessions, or `POST /api/v1/auth/logout-all` with a logged-in session and a JSON body
  `{"current_password": …, "totp_code": …}` (a step-up); then sign back in.
- **Rotate the machine and provider secrets:** `API_TOKEN` (edit `backend/.env`, restart the
  backend), named API keys (delete and recreate them in Settings), assistant provider keys
  (paste new keys in Settings → Assistant *and* revoke the old ones at the provider), and
  rotate `SECRET_KEY` itself (section above) so a stolen `.env` stops decrypting future
  backups.
- **Make a new recovery key** under Settings → System if the old one may have leaked, **and rotate
  `SECRET_KEY` as well** (section above). A new key alone is not enough: every copy sealed to the
  old key also carries the `SECRET_KEY` it was made under, so whoever holds the old key and one such
  copy — an off-site copy included — has that `SECRET_KEY`, which opens every copy on this server,
  the ones made after the new key too, and the two-factor and notification fields inside them. The
  new key makes the copies on this server open with it at once and no longer with the old; the
  rotation moves them and the database off the leaked `SECRET_KEY`. Off-site copies already sent
  keep the old key, and stay a risk, until the off-site retention removes them (30 days), or until
  you delete them there yourself.
- **Re-authorise with your bank** at your discretion: the Enable Banking cert in a stolen
  backup allows read access to account data until the consent expires — unlink and relink the
  bank (or revoke the cert in the Enable Banking Control Panel) if the cert may have leaked.

## Test it once a year for real

Spin up a throwaway host, restore your latest off-host backup end-to-end, and log
in. Knowing the recovery works beats hoping it does.
