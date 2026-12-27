<!-- help
group: system
order: 20
summary: A backup runs every night without you — but it holds the database and nothing else. A complete recovery is three things, and this is which three.
keywords: backup, backups, restore, sign-in, password, snapshot, offsite, off-host, drill, disk, stale, recovery, recovery key, new machine, data loss, attachments, secret key
-->

# Backups

Balance backs itself up every night. You do not have to arrange it and there is nothing to press.

What a backup **contains**, though, is not everything — and that gap is the one thing on this page to read before you need it rather than after.

:::key A complete recovery is three things, not one

Keep these off this machine:

1. **The newest snapshot** — `backend/data/backups/auto/balance_YYYYMMDD.db`, or the off-host copy
2. **Your recovery key** — shown once at the end of setup, and once more each time you make a new one under **Settings → System**. It opens every snapshot, on a new machine too, without this one's `.env`. Keep it in a password manager: not on this machine, and not where the off-host copy is
3. **The attachments directory** — `backend/data/attachments/`, if you have ever attached a receipt

The nightly backup produces the first one only. The key changes only when you make a new one, the attachments only when you add one.

:::

## What runs on its own

**A snapshot, every day.** The database is copied whole, encrypted, to `backend/data/backups/auto/`, named for the day it was taken. Seven are kept and the oldest is pruned.

**A restore drill, every week.** A backup you have never restored is a belief, not a backup. Balance takes the newest snapshot and proves it can actually be restored. If that ever stops working, you find out from the drill rather than from an emergency.

**Warnings when either goes quiet.** If the newest snapshot is more than two days old, the dashboard says so. If the last successful drill is more than a month old, it says that too: *a backup that stops silently is worse than none — you believe you have one.*

## What is in a snapshot

Everything Balance stores in its database: accounts, transactions, categories, rules, budgets and envelopes, your corrections, your settings, your bank links.

## Why those other two

:::warn What a snapshot leaves behind, and what it costs you

**Receipt images and attachments.** Files you uploaded onto transactions are stored on disk under `backend/data/attachments/`, and the database keeps only the path to them. A restore brings back the transaction and the reference; it does not bring back the image.

**Your recovery key.** Every snapshot is encrypted, and some values inside it — two-factor secrets, notification credentials, provider secrets — are encrypted again under the `SECRET_KEY` in `backend/.env`. The recovery key opens a snapshot without that file, and carries the key those values were written under, so a restore on a new machine moves them onto the new machine's key. An installation from before the recovery key has none until you make one, and the dashboard asks for it: until then a snapshot opens only with this machine's `.env`. **Lose both the recovery key and `.env`, and no snapshot can be restored.**

**The Enable Banking certificate.** Also a file, also not in the snapshot. Without it the app runs; bank syncing does not, until you upload it again.

:::

## The one you have to arrange yourself

**An off-host copy is opt-in**, and it is the one gap that actually loses data.

Every automatic snapshot sits on the same disk as the database it came from. A disk that dies takes both. Balance warns when no off-host copy has completed in a week — that warning is switched on by default even though the feature is not, because its absence is the risk.

Where "off-host" is depends on you — another machine, a NAS, an object store — with one condition Balance holds you to: **the copy that leaves the machine is encrypted, or it does not leave.** The off-host job sends the newest snapshot only to an rclone *crypt* remote, named in `BALANCE_BACKUP_RCLONE`, and only with the slot of your recovery key, so `.env` does not open it; until you have a recovery key, nothing is sent. A plain remote, a local path and `BALANCE_BACKUP_RSYNC` are refused, and a refused run counts as no copy at all, so the warning keeps standing until the destination is encrypted. Nothing is sent until you set a destination; [Backup and recovery](../self-hosting/backup-and-recovery.md) has the set-up.

## Restoring

Restoring is deliberate and it says what it will do:

> This overwrites all current data with 'balance_20260814.db'. A pre-restore backup is created automatically first; the backend then restarts.

Three facts in that sentence:

- **It overwrites.** A restore is not a merge. Anything since the snapshot is gone — except how you sign in, below.
- **It takes a backup of the current state first**, automatically, so a restore you regret is itself reversible.
- **The backend restarts.** The app is unreachable for a few seconds afterwards.

After that sentence, **Yes, restore** asks for your password and the code from your authenticator app: a restore replaces all your data, so an open session alone is not enough. Each code works once — if you just used one, wait for the next. An encrypted `.bkp` holds one database file and is refused when it holds more, or when that file is larger than an upload may be. A snapshot from `backups/auto/` restores too: the server opens it with its own key first.

**On a new machine**, or from the off-host copy, type the recovery key in the field under that sentence. To get your old account back as well, restore before you sign in, with the command [Backup and recovery](../self-hosting/backup-and-recovery.md) describes: it asks for the key at a prompt, never on the command line.

:::figure what-a-restore-brings-back

:::key Your sign-in stays as it is now

A restore brings back your data, not the way in to it. The password you have now, your authenticator app, your recovery codes and recovery key, your passkeys, the devices that are signed in and your API keys all stay exactly as they are — the backup's own are left behind.

That matters after a scare. If you set a new password or signed out everywhere, and then restore a backup from before, the old password, the signed-out devices and the API keys you switched off do not come back to life. The device you restore from stays signed in.

The one exception is a new machine that has no account yet: there is no sign-in to keep, so the backup's account comes with it, and you sign in with the password and authenticator from the old machine.

:::

## Downloading one yourself {#setting-system}

You can take a snapshot on demand from **Settings → System** and download it. That is how you get a copy off the machine by hand, and it is the simplest form the off-host copy can take: download it, put it somewhere else, done.

**It asks first.** **Download** asks for your password and the code from your authenticator app, the same two a restore asks: a backup holds everything, your sign-in included, so whoever holds one holds your whole ledger. An open session alone is not enough, and neither is the machine's own API token in a script — the download asks the account, whatever let the request in.

**Which copy is encrypted.** The file you download from **Settings → System** is a sealed archive (`.bkp`), unreadable without your `SECRET_KEY`. Every copy the app keeps on the machine (`data/backups/`) is encrypted as well, and opens with a key from that same `SECRET_KEY` or with your recovery key: the first guards against a copied backup file, not against whoever can read `.env` on the machine. The database itself is not encrypted. The off-host copy opens only with your recovery key, and is encrypted again by the crypt remote it goes to, with that remote's own password — keep that password off this machine too, because without it the off-host copy cannot be read back.

**The recovery key.** The same screen says whether there is one and since when. **New recovery key** asks for your password and your authenticator's code, and shows the new key once; the snapshots on this machine switch to it right after, and no longer open with the old one. Off-host copies already sent keep the old key until they are removed, after 30 days — keep the old key until then.

**How you reach Balance.** The same screen says whether you come in directly or through a proxy, who does HTTPS, and which name your passkeys work under. When a set name does not fit the address you came in on, it says so: a passkey signs in only under its own name, and with none yet, none can be added there, so App lock offers none. Behind a proxy, opened at the machine's own address rather than through your domain, it says this instead, and App lock offers no passkey there:

> Passkeys work through your own domain, not through this address.

## Erasing everything {#erase}

Deleting an account, a rule or a conversation is not erasure. On a machine that is yours, removing the machine is. When somebody else runs Balance for you, whoever runs it empties the instance on your request with one script, `backend/scripts/erase_instance.py` — there is no button for it.

Run on its own it only prints what it would remove. With `--yes-erase-everything`, both services stopped, it removes everything the instance holds about you — your tables, the categories and merchant names you made, the files, the logs, and what a stopped import or restore left behind — and the app starts at the setup wizard like a fresh install.

It cannot reach an off-host copy, on a remote it cannot see — delete that there — the systemd journal, which root clears, or the instance's own secrets, which go with the machine: `backend/.env`, its copies in `backend/.env-backups/` (or `data/env-backups/`) and `data/certs/`, the Enable Banking key.

## Disk space

The same screen shows how full the disk is:

> 74% used · 12 GB free

Worth a glance, because backups, attachments and the database share it. A full disk stops the nightly snapshot, and a snapshot that cannot run is the case the stale warning is there to catch.

## On a phone

**Settings → System** on a phone carries the same version and disk figures and the same two buttons above them, **Download backup** and **Restart backend** — though the disk line is a percentage on its own, without the free-space figure beside it. Restoring is not there at all: the file picker, and the sentence it shows you before it overwrites anything, are on a larger screen only.

**Download backup** asks for your password and your authenticator's code first, as on a larger screen, and then saves the file on the phone, by the same code that saves it there. Nothing is kept on the machine either — the snapshot is assembled beside the database and deleted before the response is sent. The phone says which of the two happened. When it works:

> Backup saved.

And when it does not:

> Something went wrong. Please try again.

## If backups are switched off

Automatic backups can be disabled in the configuration. If they are, none of the above happens: no nightly snapshot, no drill, and the warnings have nothing to report on. The key is `AUTO_BACKUP_ENABLED` — see the [Configuration reference](../self-hosting/configuration.md), which also lists the retention, warning and drill intervals and their defaults.

## In Balance Cloud {#in-balance-cloud}

Automatic backups are off: the service backs your instance up off the machine nightly.

**Settings → System → Erase my account** asks your password and code, and Balance Cloud then removes your instance, its data and every backup of it.
