# Updating Balance

An update moves your install to the newest release: the newest `vX.Y.Z` tag on `main` whose
release is published with its bundles (#2085, the owner's decision of 5 October 2026). A release carries a ready-made dashboard for x64 and arm64
and a ready-made landing page, and the update deploys those, so nothing is built on the box;
v0.4.0 and the releases before it carry neither, and are built here as before. A bundle goes in only
once `gh attestation verify` says this repository's release workflow built it, which needs the
GitHub CLI logged in (`gh auth login`) for the `balance` user; without it the update builds the
release here, and its log says so (#2221). The in-app update
check offers the same release, the latest full release on GitHub
([releases-and-versioning.md](releases-and-versioning.md)). A fix therefore reaches an install with
the next release. The development box follows `main` instead, on the
[update channel `main`](#the-update-channel-main). Update when you want new features or fixes.

**Before any update:** read the release notes for the version you're moving to (on the GitHub
Releases page) — breaking or manual-action-required changes are
flagged there with a `[breaking]` marker ([releases-and-versioning.md](releases-and-versioning.md)) — and have a backup you trust. The
updater snapshots the database for you (and stops when it cannot), but
[backup-and-recovery.md](backup-and-recovery.md) is the real safety net.

## The supported path

```bash
sudo setsid -w runuser -u balance -- bash /opt/balance/scripts/apply_update.sh
```

That runs the update as the `balance` service user, which is how the in-app **Update & restart**
button runs it too (see "The other paths" below). `setsid -w` starts it in a session of its own,
with no controlling terminal, and waits for it (#2733, #2736); every `sudo setsid -w runuser -u balance -- …`
on this page does the same. Do not interrupt it: Ctrl-C does not stop the update. Depending on sudo it
does nothing, or it gives the prompt back while the update runs on without a terminal and fails at
its next write. Follow a long step in `GET /api/v1/system/update/status` or the journal instead. It
takes no arguments: `--help` prints what it
does and changes nothing, and any other argument is refused with exit code 2 (#2170). What it
does, in order:

0. Refuses, before anything moves, in two cases. **As root on a hardened install** — the
   `balance` user exists, `balance.service` runs as `User=balance` and the tree belongs to
   `balance` — it stops before its first step (#1523): every step would leave root-owned files in
   that tree, and the next update, run as `balance`, would stop on them. Its message names the
   command above, and [read access for the service user](#read-access-for-the-service-user),
   which a private repository needs first. **On anything but a clean `main`** (#1362) — a named
   branch other than `main`, a detached HEAD (a release tag), a `main` with uncommitted changes, or
   a `main` holding commits `origin/main` does not have: the backend service does not start from
   such a tree, and the steps below would first pull and migrate the database to its schema. The
   status file says so ("refused by the live-branch brake") and nothing is pulled, migrated or
   restarted; put the tree back on a clean `main` and run it again.
1. Snapshots the database to `backend/data/backups/pre-update/balance_<stamp>_<revision>.db` (a
   consistent `VACUUM INTO` copy, safe while the app runs, encrypted as every copy on the host is
   since #2081; the name carries the database's migration revision). The database is the one the app reads, found as the installer finds it:
   `DATABASE_URL` in `backend/.env` when it names one, else `backend/data/balance.db` (#1930) — a
   database elsewhere used to get no copy and was migrated all the same. If the snapshot fails, or
   `DATABASE_URL` names no SQLite file there is a copy to make of, the update **stops** here,
   before the pull and the migration (#1847): the status file says so and nothing is pulled,
   migrated or restarted. Free space under `backend/data/backups/pre-update` (or repair its
   permissions) and run it again. It used to warn and go on; the exact-money migration changes how
   every amount is stored, and this snapshot is the way back from a migration that went wrong. It
   is still not your only backup. The five newest copies are kept, and two more never go: the copy
   a failed update named (below), and the newest taken at another revision than the database's now,
   so retries after a failed migration cannot rotate the copy from before it away.
2. Fetches from the install's `origin` and fast-forwards `main` to the newest release that
   `origin/main` holds, so the install stays on `main`, where the backend service starts (#1362);
   a pre-release tag (`v0.5.0-rc.1`) is never one, nor a tag whose notes, `docs/releases/<tag>.md`,
   `main` does not carry: the release workflow publishes no tag without them, so a tag pushed by hand
   is passed over instead of stopping every install (#2221; where `main` carries no notes at all,
   a fork, every tag counts). Neither is a newer tag whose release does not
   yet attach this machine's dashboard (still being published, or its publication failed): the
   update check does not offer that one either. Only where no release from the newest tag down to
   the install's own attaches one (v0.4.0 and older, a private repository, a fork) it takes the
   newest tag and builds. An install already on that release runs every step below again, which
   finishes an update that was interrupted after it moved the code. An install past it, because it
   followed `main` before #2085, stays where it is: the update says there is nothing to update and
   stops, with nothing migrated or restarted, since going back could hand a database
   that later code migrated to older code. A repository without any release, a fork that never
   tagged one, follows `origin/main`; on the [update channel `main`](#the-update-channel-main) this
   step is `git pull --ff-only`. The `origin` is
   the repository it was installed from — a fork or mirror stays a fork or mirror. On a hardened
   install the pull runs as `balance`, so a *private* repository needs a credential that user can
   read: a read-only deploy key, set up once as in
   [Read access for the service user](#read-access-for-the-service-user). The installer does not
   set one up (it never writes the install token into `.git/config`, on purpose), so until then the
   pull fails there, the script rolls back cleanly, and its message points at that section.
   The pull asks for nothing, not even in a terminal: a login or a host key it would have to ask
   for fails it at once with git's or ssh's own reason (`terminal prompts disabled`,
   `Host key verification failed`), as in the button's run, which has no terminal to ask on. In a
   terminal the spinner would have erased the question while the update waited for its answer
   (#2084).
3. uv at the version `install.sh` pins: a uv on another version is replaced by that one, from
   Astral's installer for exactly that version, in `backend/.uv-bin` (the service user cannot
   replace `/usr/local/bin/uv`; the next run of the installer brings that one to the same version).
   Then backend dependencies (`uv sync --frozen`, on a Python of at least 3.11 and below 3.15, the
   bound `install.sh` states too: uv 0.13 would otherwise download 3.15, for which several
   packages have no wheels) and database migrations
   (`alembic upgrade head`).
4. Deploys the release's ready-made dashboard for this machine and, where `LANDING_PAGE` is on,
   its landing page, through `scripts/install_prebuilt_bundle.sh --match-tree` (#2085): each is
   checked against its `.sha256` and refused, before anything is swapped, unless it was built from
   the code the update moved to. No `npm` runs, and the packages an earlier build left in the
   frontend's `node_modules` go: the PDF renderer's browser would otherwise be installed for their
   Playwright instead of the bundle's. Where the release attaches no bundle for this
   machine (v0.4.0 and older, or a private repository the box cannot download from), and on the
   update channel `main`, it builds the frontend and the landing page instead (the build needs
   **3 GB of RAM and 2 CPUs**, same as at install time); a landing with analytics values of its own
   (`landing/.env.example`) is built here too, since the release's carries none. Between the two
   it reconciles the headless-Chromium revision with the Playwright version the dashboard carries,
   because the landing page's SEO prerender and PDF export launch that browser — without this an
   update that happens to bump Playwright would abort here. On the
   [prebuilt route](#the-prebuilt-route) the recorded artefact is deployed where the release brings
   none of its own.
5. Re-runs the hardening step (run as `balance` it cannot install changed unit files, and says
   so — see below), restarts both services, and runs a smoke check
   (`scripts/smoke_check.sh`: backend health, dashboard up, API reachable through the proxy —
   plus the landing and demo pages on installs that have those enabled). After a healthy smoke
   check it tags the deployed commit on this box, `deploy-<timestamp>-<short sha>` (#1320), a
   record of what ran here. A tag it cannot write is said, and changes nothing. (A clean-up
   migration checks the database's own revision instead, which every route leaves; see
   [An update that asks for v0.3.0 first](#an-update-that-asks-for-v030-first) and
   [for v0.4.0 first](#an-update-that-asks-for-v040-first).)
6. **If anything fails — at any step, not only the final smoke check — it rolls back
   automatically**: code back to the previous commit (on the releases, the previous release), unit files restored,
   the dashboard and the landing that served before put back if they'd already been touched
   forward (a deployed bundle was copied aside first and goes back as it was; a build is rebuilt
   from the old source), services
   restarted. That holds for a failure inside one of the script's own steps too, such as a
   restart the new version's unit refuses (#1569); such a failure used to end the script there,
   with no rollback. Each restart clears the units' start limit first (`systemctl reset-failed`):
   a new version that refuses to start uses up systemd's allowance of starts while the rollback
   runs, and the rollback's own restart was then refused as "start request repeated too quickly",
   which left the previous version down as well (#1649). On an install whose sudoers rule
   predates that grant the update says it could not clear the limit and restarts anyway;
   re-running the installer as root, as below, writes the new rule. Database migrations are
   **never** rolled back automatically — the script prints
   exactly that, in capitals, and prints the restore command with the copy to restore
   (`sudo bash /opt/balance/scripts/restore_pre_update_snapshot.sh <copy>`); the status the app
   reports (`GET /api/v1/system/update/status`) names it as well, and the Settings → System card
   shows that command under "The last update failed." (#1930). That copy is the one
   from before this update, or, when an earlier update failed after it had moved the code and no
   update has succeeded since, the one from before that first failure: the database a retry copies
   may already be migrated, half of it as well. That holds only while the database is as the
   failure left it and unlike that copy in revision or schema; a database used, restored or
   migrated since gets its own copy named. The helper without an argument restores the same
   copy (`backend/data/backups/pre-update/last-failed-update` names it; the restore, an installer
   update and an update that succeeds remove that file). The restore and an installer update also
   remove the failed status, so the card stops offering a command that would now drop the use
   since; a status that is not there reads as idle.
   Migrations are expand-only by policy (enforced by a repo check), so old code on a newer
   schema is safe by design; you normally only need the DB restore when a new migration itself
   caused the failure. The exception is a migration that removes something the old code still
   reads: the backend then does not start, and its journal names that migration; update again,
   or restore the copy (#1953). A `SECRET_KEY` heal in progress when a failure hits gets a special note
   instead of an automatic DB/key rollback — `rotate_secret --auto` is already crash-safe by
   design (ADR-0012), so layering a second recovery on top of it would just add risk; the note
   points you at the rotation runbook to verify state.

It can be run from any directory, but not as root on a hardened install (step 0). One consequence:
an update no longer installs changed systemd unit files, which need root. The hardening step says
so when the repository's units differ from the installed ones; re-run the installer for those,
through the one-liner: `wget -qO- https://meetbalance.app/install.sh | bash`, and on the prebuilt
route `wget -qO- https://meetbalance.app/install.sh | BALANCE_PREBUILT_FRONTEND=<the value in backend/.env> bash`.
Not the copy in `/opt/balance`: that file is `balance`'s between runs, and a process of that user's
could have rewritten it before root starts it (#2220). The variable has to be on that command line
(`sudo` would drop an exported one), and the installer does not read the record in `backend/.env`,
so without it a host that cannot build starts a source build where the release it installs brings
no bundle of its own. An install from before the hardening, with no `balance` user yet, still runs this
script as root, and that run hardens it. The update that gives the frontend a user of its own and
the dashboard HTTPS by default (#1765, #1764) is one of these: until the installer has run as root
once, the box keeps its old units and serves plain HTTP as before, and that run makes the
frontend's user, its settings file and the local certificate authority
([expose.md](expose.md), "Trust the local CA"). An update never changes the name your passkeys
work under, and behind a proxy named in `TRUSTED_PROXY_IPS` it sets up no local HTTPS (#1814; the
three rules are in [install.md](install.md)).

### Read access for the service user

On a hardened install the update pulls as `balance`, and since #2190 so does an installer run
on an installation that is there already, so `balance` has to be able to read `origin`. A public repository needs nothing here. A private one — a private fork, or a mirror that
asks for a login — needs a credential that `balance` can read, and an install leaves none: the
installer never writes its token into `.git/config`, and a credential kept in root's home is out of
`balance`'s reach. Until there is one, the pull fails, the update rolls back, and its message
points here. An installer re-run fails at its fetch the same way, before Balance stops, unless
it is given a token (its first argument, or `--token-file=PATH`); git never asks for a login
there. With the deploy key below it
fetches, but it also reads where `main` is at the repository as root itself, to check what
`balance` fetched (#2220), and root has no key: give a private repository's token as its first
argument (or `--token-file=PATH`) anyway, or the run stops there, before Balance does.

That credential is a **read-only deploy key**: an SSH key that can read this one repository and
nothing else. Set it up once, as root on the box. The commands use GitHub; for another host, put
its name where `github.com` stands.

**1. Make the key as `balance`**, in a directory only `balance` can read. It has no passphrase,
because the update runs unattended:

```bash
sudo install -d -m 0755 /etc/balance
sudo install -d -m 0700 -o balance -g balance /etc/balance/deploy-key
sudo setsid -w runuser -u balance -- ssh-keygen -t ed25519 -N '' -C "balance deploy key" -f /etc/balance/deploy-key/id_ed25519
```

**2. Add its public half to the repository as a deploy key, without write access.** Print it with
`sudo cat /etc/balance/deploy-key/id_ed25519.pub`. On GitHub, open the repository's
**Settings → Deploy keys → Add deploy key**, paste it, and leave **Allow write access** off.
GitLab and Gitea have the same under the repository's settings.

**3. Record the host's key for `balance`**, and check its fingerprint:

```bash
sudo setsid -w runuser -u balance -- sh -c 'ssh-keyscan -t ed25519 github.com > /etc/balance/deploy-key/known_hosts'
sudo ssh-keygen -lf /etc/balance/deploy-key/known_hosts
```

The fingerprint it prints must be the ED25519 one the host publishes (for GitHub, the page
"GitHub's SSH key fingerprints" in its documentation). If it is not, delete the file and stop:
something else answered in the host's place. Should the host ever change its key, the pull fails
with `Host key verification failed`; repeat this step.

**4. Send this install's pulls over SSH, with that key**, in the install's own git configuration
and as `balance`:

```bash
sudo setsid -w runuser -u balance -- git -C /opt/balance config core.sshCommand "ssh -i /etc/balance/deploy-key/id_ed25519 -o IdentitiesOnly=yes -o UserKnownHostsFile=/etc/balance/deploy-key/known_hosts"
sudo setsid -w runuser -u balance -- git -C /opt/balance config url."git@github.com:".insteadOf "https://github.com/"
```

The second line has git reach every `https://github.com/` address of this install over SSH
instead. It is a rewrite rather than `git remote set-url` because an installer run with
`BALANCE_REPO_URL` sets `origin` to that URL, and the rewrite survives that. An install
token still goes over https, since an address that carries one does not start with
`https://github.com/`. The installer's git in `/opt/balance` runs as `balance` too (#2190), so an
installer run without a token fetches over the same key, and then stops at root's own read of the
repository (above, #2220).

The update's pull runs the ssh git itself would choose, in git's order: an ssh command set in
git's environment, else `core.sshCommand`, else an ssh program named in git's environment, else
plain `ssh`. It adds `-o BatchMode=yes`, so it never waits for a question nobody sees
(#2084, #2170).

Keep both lines in the install's own `.git/config`, not in a file it includes: the installer reads
no repository whose configuration includes another file, and ends each of its git calls there at a
bound, ten minutes for a fetch and two for the rest (#2731).

**5. Check that `balance` can read the repository:**

```bash
sudo setsid -w runuser -u balance -- git -C /opt/balance ls-remote origin HEAD
```

It prints one line with a commit hash once `balance` can read the repository; from then on the
command at the top of this page and the in-app button can pull. If ssh warns that it could not
create a `.ssh` directory, that is harmless: `balance` has no home directory, and nothing here
needs one.

Anything that runs as `balance` can read this key, the backend included; that is why it may read
one repository and nothing more. To revoke it, delete the deploy key in the repository's
settings; the box then no longer pulls. Pushes would take the same rewrite and the same read-only
key, so don't set this up in a checkout you push from.

### The prebuilt route

An install that deployed a prebuilt frontend instead of building one ("Deploying a prebuilt
release" in [install.md](install.md)) keeps the artefact in `backend/.env` as
`BALANCE_PREBUILT_FRONTEND=…`, and every update reads it there, whether it was started by the
command above or by the in-app button (#1523):

- **The update builds no frontend.** It copies the serving bundle aside and deploys the recorded
  artefact through `scripts/install_prebuilt_bundle.sh --match-tree`, which refuses a bundle not
  built from the frontend the update moved to before it swaps anything: serving it would pair one
  version's dashboard with another's code. The update then rolls back and says why. An update to a
  release that attaches its own bundle for this machine takes that one instead (#2085): the line
  pins one release, which the next release's code would refuse. A version or
  a release URL is also checked against its build-provenance attestation, which needs a logged-in
  GitHub CLI for the `balance` user (#2221). Without one, the update passes the line over and builds
  from source, and says why, whether or not the release attaches its own bundle: the line's bundle
  would be refused after the code moved, and every update rolled back (#2237). Log the CLI in as
  `balance`, or delete the line. A release bundle named in the environment of one run is checked
  the same way before anything moves: without a logged-in CLI that run stops there and says so.
- **A rollback builds none either.** It puts the copied bundle back, and the landing page that
  served, where `LANDING_PAGE` is on (rebuilt only where it was built).
- **Point the line at the artefact built from the code you update to**: a version, a URL, or a
  tarball the `balance` user can read. A value in the environment of one run wins over the line
  for that run, and over a release's own bundle. Delete the line to stop using it.
- **Re-running the installer** deploys the named artefact only when the variable is in its own
  environment, with `--match-tree` since #2085, so one not built from the release it installs
  stops the run; a release's bundle that the GitHub CLI cannot check there (not logged in) stops it
  in step 1, before anything is fetched (#2261); without it, it takes that release's own bundle, or
  builds from source where the release has none, and leaves the line as it is.

### The update channel `main`

The development box follows `main` rather than the releases and builds there, as every update did
before #2085. That is one line in `backend/.env`:

```bash
BALANCE_UPDATE_CHANNEL=main
```

With it, step 2 is `git pull --ff-only` on `main` and step 4 builds the dashboard and the landing
page (or deploys a recorded artefact, as above); the installer's step 3 resets `main` to
`origin/main` and its step 5 builds. The installer writes the line when the variable is in its own
environment (`wget -qO- https://meetbalance.app/install.sh | BALANCE_UPDATE_CHANNEL=main bash`), as it records
`BALANCE_PREBUILT_FRONTEND`, and a value in the environment of one update wins for that run. No
line, or any other value, follows the releases. Delete the line to follow the releases again: an
install past the newest release then stays where it is until a newer one.

## Checking progress and recognising a failed update

Every stage writes `backend/data/update_status.json`, with the moment it started, and `GET
/api/v1/system/update/status` reads it back, with how long the running stage has taken by the
server's clock. The 202 the in-app "Update & restart" button gets says only that the update started.
The Settings → System card reads the status when it opens, and while the status names a running
stage it reads it again every three seconds (#2084), as it does for a minute after the button
started a run: it shows that step and its time, whether the button or a terminal started the run.
During the restart at the end the backend does not answer for a moment; the card keeps the last step
and says Balance is restarting, which is no failure; after five minutes without an answer it says
Balance has not come back and names the update's journal (#2170) with the command for this
installation, which the status carries (`journal_command`, #2227): the configured self-update unit,
read as a user unit on a hardened install and with `journalctl -u` on a legacy root one. An answer
brings the plain note back. When a run it followed ends well, it asks the update check again and offers to reload the
page, which still runs the version from before (#2170). After a failed run it says so, with the
restore command when the failure named a copy. A run still `in-progress` whose heartbeat stopped
reads there as `failed` (#2170): while a step runs, the script moves the status file's time every
half minute, so a file that has not moved for three minutes belongs to a script that stopped without
recording an outcome (killed, out of memory, or the box restarted under it), and its journal, below,
says where. A run that beats is judged by its beat alone, however long it builds: it is not called
`failed` while the file still moves, so the card offers no second update beside it (#2224), and
`POST /api/v1/system/update/apply` refuses one with 409 (`update.in_progress`) for as long as this
status reads `in-progress` (#2237), whoever started the running one. A status
written by an updater from before that, which does not beat, reads as `failed` an hour after the later
of the run's start and the file's last move (#1569, #2263): a stage it wrote lately means it is still
running, and a start time that cannot be read leaves the move alone.
The status, the 409 and the backend's own wait (closing past months and sealing backups wait while an
update may still roll the code back) ask one helper, `evaluate_update_status`, so the same file gives
the same answer in all three (#2263).

The script prints a line where each step begins and one where it ends, with the time it took
(`[update] Building frontend: done (3m 12s)`). In a terminal the running step turns the installer's
spinner with its time on the bottom line, and the commands' output scrolls above it; without one
(the button's journal, a pipe) a line every half minute says the step is still running
(`[update] Building frontend… still running (1m 30s)`). A rollback's steps, a rebuild of the
previous frontend among them, show the same (#2170).

If an update did fail (the output ends in the `❌ Update FAILED` banner instead of
`[update] Done — healthy.`), the rollback above already ran automatically; you don't need to do
anything unless the banner names an extra manual step (a migration or a `SECRET_KEY` heal in
flight). To dig into *why* it failed:

- For a manual run, the failing step's output is right there in your terminal, above the banner.
- For an in-app run on a legacy root install, look in `journalctl -u balance-self-update`. On a
  hardened (non-root) install the update runs as a systemd **user**-session unit in the
  `balance` account's own session (see ADR-0014 in `docs/decisions.md`), which the `-u` shorthand
  won't find even as root — use `journalctl _SYSTEMD_USER_UNIT=balance-self-update.service`
  instead. Either way, if that journal is empty, the launch itself failed and the error is in
  `journalctl -u balance.service`.
- Most causes are fixable in place (add swap for an OOM-killed build, fix a broken `.env` edit)
  — then simply **re-run `apply_update.sh`**; it is idempotent.
- If a migration half-applied and the app is unhappy even after the automatic code rollback,
  restore the pre-update snapshot: `sudo bash /opt/balance/scripts/restore_pre_update_snapshot.sh`
  (interactive; it takes a safety copy of the current database first, restores the copy the
  failed update named — the newest only when no update named one — restarts, and re-runs the
  smoke check). This restores the **database only** — and
  discards any data written since the snapshot. [backup-and-recovery.md](backup-and-recovery.md)
  covers it under "Finishing a rolled-back deploy".

### An update that asks for v0.3.0 first

An installation whose database was last updated by a Balance older than v0.3.0 (from before
24 September 2026) cannot go straight to a version that removes a table that older code still reads:
if the update then failed, its rollback would put the older code back on a database without that
table (#1320). Such an update stops before its first migration with a message that says
`Update to v0.3.0 first`, and the database is unchanged. Go through v0.3.0 once: put the code on
it, let it bring the database to v0.3.0, then update as usual. How depends on what stopped.

**After the updater** (the in-app button or `apply_update.sh`). It rolled the code back as for any
failure, and the tree is still the service user's. The message is in the update's status too
(`GET /api/v1/system/update/status`, after `Alembic refused:`), not only in its journal (#1997):

```bash
sudo setsid -w runuser -u balance -- git -C /opt/balance reset --hard v0.3.0
sudo systemctl restart balance.service     # v0.3.0 updates the database as it starts
sudo setsid -w runuser -u balance -- bash /opt/balance/scripts/apply_update.sh
```

**After the installer.** It stopped in step 4 with the new code in place and the tree handed to
the user who ran it: step 3 does that (once the service user exists, `.env`, `data/` and the venv
are that user's while step 4 runs the migration as it, #2162), and step 6, which gives the tree
back to the service user, never ran. Balance is stopped: step 3 stopped it before it handed the
tree over (#2189), and the service user cannot write that tree, so it does not start again until
this is done. The commands give the tree back to the service user first and run git and the venv
as it, as the installer does (#2190): as root they would run whatever that user left in the
repository's configuration or the venv. Running the installer again at the end starts Balance:

```bash
sudo chown -R balance:balance /opt/balance   # back to the service user, as the installer's next run does first
sudo setsid -w runuser -u balance -- git -C /opt/balance reset --hard v0.3.0
cd /opt/balance/backend   # the service user's uv cache and managed Python live here
sudo setsid -w runuser -u balance -- env HOME="$PWD/.uv-cache" UV_CACHE_DIR="$PWD/.uv-cache" UV_PYTHON_INSTALL_DIR="$PWD/.uv-python" uv sync --frozen   # v0.3.0's packages
sudo setsid -w runuser -u balance -- env HOME="$PWD/.uv-cache" UV_CACHE_DIR="$PWD/.uv-cache" UV_PYTHON_INSTALL_DIR="$PWD/.uv-python" uv run alembic upgrade head   # then its database
wget -qO- https://meetbalance.app/install.sh | bash   # the command you ran before, the same way
```

**What a rollback onto the new database still breaks.** v0.3.0 no longer reads the table, but its
reset still empties it, as every version before the one that removes it does. So when an update
that removed the table fails at a later step and rolls the code back, **Forget what Balance
learned from you** and **Clear all filing** (Settings → Categorization, under Start over) stop with
an error and change nothing, until an update gets through. Nothing else in those versions touches
the table.

### An update that asks for v0.4.0 first

The same holds one release later (#1911). An installation whose database was last updated by a
Balance older than v0.4.0 cannot go straight to a version that removes the scenario-planning
tables, which that older code still reads. The update stops before its first migration with a
message that says `Update to v0.4.0 first`, and the database is unchanged. Do as above with
`v0.4.0` in place of `v0.3.0` in each command, then update as usual. A database older than v0.3.0
is told v0.3.0 first, the oldest release it has to pass (#2224); after v0.3.0 the next update asks
for v0.4.0: go through v0.3.0, then v0.4.0.

**What a rollback onto the new database does.** Every version from v0.4.0 on still knows those
tables, but it also reads which removal the database went through, so rolled back onto it the
backend refuses to start and names the way back: update again, or restore the copy from before the
update.

### A setting in `.env` that starts with a blank and `#`

From python-dotenv 1.2.4 on, which Balance pins (#2365), a line in `backend/.env` with a blank or a
tab and then `#` after the `=`, such as `KEY= #something`, sets an empty value: the rest of the line
is a comment. Before, the value was the text from the `#` on. The installer, the update and the
scripts that read `.env` themselves read it the same way. For `TRUSTED_PROXY_IPS` this means that no
proxy is trusted instead of an entry that never matched, which is safe. For any other setting, look
for a value that starts with a blank and `#`: `grep -nE '^[^#]*=[[:blank:]]+#' backend/.env` lists
them. Write the value right after the `=`, or in quotes, to keep it. A `#` right after the `=`
(`KEY=#something`) is still part of the value.

## The other paths

- **Re-running the install one-liner** (`wget -qO- https://meetbalance.app/install.sh | bash`)
  also upgrades in place: it snapshots the database, then hard-resets `main` to the newest
  release (`origin/main` in a repository without one, or on the update channel `main`; an install
  already past the newest release stays on its commit, #2085) and re-runs the full install. It has **no smoke check and no auto-rollback**,
  and it discards any local commits or edits under `/opt/balance`. Running the local copy
  (`install.sh` in `/opt/balance`) updates the same way on a clean `main`, from a copy of its own,
  so the reset that rewrites the file during the run changes nothing of what runs (#2220), and
  hands over after step 3 to the `install.sh` the reset brought when it differs and knows this hand-over
  (not one from before #2286), once (#2286); where the
  `balance` user exists, use the one-liner instead, since that file is the user's and could be
  rewritten before root starts it. On another branch,
  a detached HEAD or a `main` with changed tracked files it stops before anything is built or
  migrated (#1362), and only an untracked file on a path the update writes makes it build what is
  there, saying so, on a box that has no `balance` user yet; where that user exists it stops there
  too (#2190), since the code would be that user's to change. See [install.md](install.md). Either
  form deploys a release's own ready-made dashboard and landing when the code is that release, and
  a named artefact only when `BALANCE_PREBUILT_FRONTEND` is in its own environment.
- **The in-app updater** (Settings → System) checks GitHub for tagged releases hourly, in the
  repository `origin` names, as the update below follows that repository's tags (#2224); with no
  releases published yet, a private repository it cannot read, or an origin that is no GitHub
  repository (another host, a local mirror), it never offers one. Its
  **Update & restart** button runs this same script as `balance`, in that account's own systemd
  user session (ADR-0014), and so goes to the release it offered: the latest full release is the
  newest `vX.Y.Z` tag on `main` whose release attaches its bundles (step 2). The command at the
  top of this page is its manual equivalent, and the status file above records how it went.
- **A bare `git pull` + manual build** works if you know what you're doing, but you own the
  steps the script would have done: `uv sync`, migrations, both builds, and restarting both
  services.

## Two rules about restarts

- **Frontend code changes only go live through a build** (`install.sh`, `apply_update.sh`, or
  `make rebuild`). A bare `systemctl restart balance-frontend.service` serves the old build.
- **The reverse also holds:** after any manual frontend build, restart
  `balance-frontend.service`, or the running server keeps serving stale chunk files and the
  dashboard breaks. Backend-only changes need just
  `sudo systemctl restart balance.service`.

The update script does all of this in the right order — these rules are for manual work.

**How long the app is mid-update.** An update that deploys a release's bundles builds nothing;
how long its window is has not been measured yet. Where it builds, the script builds while the
services are still running and
restarts afterwards, so there is a window in which the frontend serves a page built before the
update. Measured on a 4-core development box with a warm build cache: the frontend build takes
**38 s** and the landing build **5 s**, so **the window is at least ~45 seconds** — plus two
`npm ci` runs and the hardening step, which were not measured and are the larger part on a first
update or a cold cache. During that window the running server keeps serving its own build; only
the two build-id-scoped manifests (`_buildManifest.js`, `_ssgManifest.js`) stop resolving, which
affects client-side prefetching and not the page itself. The restart at the end clears it.

## Checking the result

```bash
systemctl is-active balance.service balance-frontend.service   # both: active
curl -s http://127.0.0.1:8000/health                           # status "ok" + new version
bash /opt/balance/scripts/smoke_check.sh                       # the full deploy gate, rerunnable
```

The version in `/health` (and Settings → System) is git-derived — seeing the new release's own
version (`0.5.0`), or on the update channel `main` the commits past it (`0.5.0+7.gade5093`),
confirms the new code is actually running, not just checked out.

## Further reading

- [backup-and-recovery.md](backup-and-recovery.md) — snapshots, restores, and finishing a
  rolled-back deploy
- [install.md](install.md) — what a full installer run does
- [troubleshooting.md](troubleshooting.md) — build OOM, migration state, stale chunks
