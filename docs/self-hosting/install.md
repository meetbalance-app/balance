# Installing Balance

This guide covers what the installer needs, the two ways to run it, what it actually does to
your machine, and the network layout you end up with. If you just want the short version, the
root [README](../../README.md) has it; this page is the full picture for operators who want to
know what a script does before piping it into bash.

## Requirements

| | Minimum |
|---|---|
| OS | Debian 12+ / Ubuntu 22.04+ (any apt-based host; the installer exits on anything without `apt-get`), with the kernel's hard-link protection on (`fs.protected_hardlinks = 1`, the default on both; the installer stops at step 1 without it) |
| CPU / RAM | **3 GB of RAM and 2 CPUs** — minimum and recommended are the same figure; measured, see [How much memory each route needs](#how-much-memory-each-route-needs) |
| Disk | ~8 GB free |
| Privileges | root, or a non-root user with sudo |
| Node.js | 24.15+ — installed automatically via NodeSource if missing or older |
| Python | 3.11 — the installer provisions its own interpreter via uv; the system Python is only used for bootstrap steps |
| Network | Direct outbound HTTPS for the bank, the exchange rates and an assistant provider. **An outbound HTTP proxy (`HTTP_PROXY`, `HTTPS_PROXY`) is not supported**: the calls whose destination Balance checks at the connect (SimpleFIN, an assistant on Ollama) connect to it themselves, because the check must see its real address, so they ignore a proxy that other calls would use ([security notes](../rules/security.md#outbound-clients-the-connect-judge-does-not-see-2264)) |

The installer performs no disk-space check and checks only port 3000 (just before it starts the
services, when Balance's own dashboard is not the one on it), so make sure ports 3000 (dashboard)
and 8000 (backend, loopback-only) are free and the disk has room before you start.

## Option 1 — the one-liner

```bash
wget -qO- https://meetbalance.app/install.sh | bash
```

Run it as root or as a sudo-capable user (plain `bash`, not `sudo bash` — the script elevates
the privileged steps itself). The served file is a copy of [`install.sh`](../../install.sh) from
this repository, maintained separately, so it can drift from the repo in either direction. If
you would rather run exactly what is in git, use option 2.

### What you see (#1894)

Six steps, each with a mark and the time it took — *Checking this computer*, *Installing the tools
Balance needs*, *Downloading Balance*, *Setting up the database*, *Building the dashboard* (the
long one), *Securing and starting Balance*. The running step turns a spinner beside its time so
far, and *Building the dashboard* shows its four jobs on lines of their own under it, each with its
own spinner and time: the dashboard's packages, the PDF renderer, the landing page (only where
`LANDING_PAGE` is on) and the dashboard build (a ready-made dashboard takes the place of the first
and the last). That needs a
terminal of at least 16 rows. A shorter one, a pipe, CI or `TERM=dumb` gets a line where a step
starts and one where it ends, a line where each job ends, and in between, every half minute, a
line that says the step is still running and for how long; those lines go into the log too
(#2084). Then a box with the address to open, a QR code of it for your phone, the three lines Settings → System shows (how you reach it, who does HTTPS, the
passkey name), what to do next, and the path of the log. An update also shows, at the top, the
version it goes from and to and what is new in it. The QR code needs a terminal of at least 80
columns and 24 rows; a smaller one gets the box without it, and one narrower than an address gets
the same lines without a frame.

Everything apt, uv, npm and the build print goes to a log file instead of the screen:
`/var/log/balance/install-<date>-<time>.log`, or `update-<date>-<time>.log` when the run updates an
installation (it finds one by any of three marks: the backend's systemd unit file, systemd listing
that unit, or the database `backend/.env` names); root's alone (0600), the newest ten of each
kept. A token in a URL is taken out of every line, and the contents of `backend/.env` are never
written there, so the log holds no passwords or keys and you can attach it when you ask for help.
To see it all on screen as well:

```bash
wget -qO- https://meetbalance.app/install.sh | bash -s -- --verbose
```

(or `BALANCE_VERBOSE=1`). A token for a private fork stays the first argument that is not a flag,
or put it in a file only you can read and name that with `--token-file=PATH` (or
`BALANCE_GH_TOKEN_FILE=PATH`), which keeps it out of your shell history and the process list as well. Either way git gets
the token only from a credential helper that lives as long as the run: never on its command line,
never in `.git/config`, never in the log.
When a step fails, a box names the step and says what happened, whether your data is safe (with
the path of the copy an update makes first), whether Balance still runs, what you can do — as
commands you can paste — and the last lines of the log. Ctrl-C gives the same box.

Without a terminal (a CI job, output to a file) or with `TERM=dumb`, each step is one line when
it starts and one when it ends, and the box is plain lines, with no escape codes at all.
`NO_COLOR` takes the colour away and keeps bold and dim. A locale that is not UTF-8 gets ASCII
marks (`[ok]`, `[xx]`, `!`). The whole script runs from one function called on its last line, so a
download that breaks off half-way runs nothing.

## Option 2 — clone and run

```bash
git clone https://github.com/meetbalance-app/balance.git
cd balance
bash install.sh
```

On a fresh box, the script detects that it is running from a git checkout, clones that checkout
into `/opt/balance`, and proceeds identically to option 1. The clone takes the branch your
checkout is on, and the backend service starts only from a clean `main` (see below), so run it
from `main`, which the script then puts on the newest release (see "Which version" below); a
fork whose default branch has another name needs a `main` as well.
Cloning straight into `/opt/balance`
and running `bash install.sh` there also works. One caveat: if `/opt/balance` already holds a
git checkout (an existing install), the script updates *that* checkout to the newest release of
its `origin` instead — your local clone is not used. Run from inside `/opt/balance` itself, the
script updates that checkout when it is on `main` with no changes to tracked files; once the
`balance` user exists, re-run it through the one-liner instead, since the script in `/opt/balance`
is then that user's file (#2220). Run from a file, the script runs from a copy of its own in a
folder only its user can open, so a file rewritten while it runs changes nothing of the run.
When step 3 brings an `install.sh` other than the one running, the run starts that one after
step 3, with the same arguments, once (#2286), so an installer change takes one run, not two. An
installer from before #2286 does not know this hand-over: then the run goes on, and the next run
is the new one's.
A run that updates an existing installation reads where `main` is at its repository itself before
it fetches, so that repository must be reachable from the box: where it is not (offline, or a
private repository without a token), the run stops in step 3 with "root could not read where main
is at <the repository> itself, and builds nothing the service user fetched without that", and
changes nothing (#2262).
Anywhere else the script stops at its start and changes nothing: on a named branch other than
`main`, on a detached HEAD (a release tag, one checked-out commit), and on a `main` with changes to
tracked files. The backend service refuses to start from each of those (#1362), because it
migrates the database on every start and the live database must not take a schema no reviewed
`main` holds, and the script's own migration step would have done exactly that. Switch back
(`sudo setsid -w runuser -u balance -- git -C /opt/balance switch main`, as the tree's owner: root's own git
refuses it as of dubious ownership; before the `balance` user exists, `git -C /opt/balance switch main`),
or commit or discard the changes, and run it again; develop in a clone of your own. A service that was restarted in such a state may have hit systemd's start
limit (a start refused as "start request repeated too quickly"): then run
`sudo systemctl reset-failed balance.service` before `sudo systemctl start balance.service`. The
service also refuses a `main` holding a commit `origin/main` does not; a `main` merely behind
`origin/main` starts.
Untracked files — a note, a download — do not block the update and are left where they are; the
one exception is an untracked file on a path the release it goes to tracks, which the update
would overwrite: the script refuses and names it.

**Which version (#2085).** A new installation, and a re-run of the script, take the newest
release: the newest `vX.Y.Z` tag that `main` holds (a pre-release such as `v0.5.0-rc.1` never, nor
a tag whose notes, `docs/releases/<tag>.md`, `main` does not carry, #2221), with the local `main`
put on its commit, so the backend service starts. As an update does, it passes over a newer tag
whose release does not yet attach this machine's dashboard (still being published, or its
publication failed), and takes the newest tag only where no release attaches one (#2223). Where that release
attaches a ready-made dashboard for this machine (x64 or arm64) and, with `LANDING_PAGE` on, a
ready-made landing page, nothing is built: see [below](#deploying-a-prebuilt-release). v0.4.0 and
the releases before it attach neither, and are built here. A repository without any release, a fork
that never tagged one, follows `main` and builds, as before. An installation that is already past
the newest release, because it followed `main` before this, stays where it is until a newer
release: going back could hand a database that later code migrated to older code. With
`BALANCE_UPDATE_CHANNEL=main`, in the script's environment or already in `backend/.env`, it
follows `main` and builds instead, as before #2085: the development box does. The script records a
value given in its environment in `backend/.env`, where every update reads it
([updating.md](updating.md#the-update-channel-main)).

The install's `origin` is the repository the code came from: your checkout's own origin under
option 2, `BALANCE_REPO_URL` when you set one, otherwise the public repository — never the
directory you ran the script from, and never with a token left in it. A later run keeps the
`origin` an install already has, unless `BALANCE_REPO_URL` names another; where the `balance` user
exists, an `origin` other than the public repository is kept only when `BALANCE_REPO_URL` names it,
since otherwise only the installation's own git configuration, which that user can change, would
say where the code comes from (#2220). Every re-run checks the commit and the files the update left
against where `main` and the release tags are at that repository, read by root itself: the commit
must be the release "Which version" above names, or one after it on `main` (#2233), and the run
stops before anything is built when they differ. `apply_update.sh` pulls
from that origin, so a fork or mirror keeps updating from itself. It pulls as the `balance` user,
so a private repository needs a read-only deploy key that user can read; set one up once, as in
[updating.md](updating.md#read-access-for-the-service-user).

Either way, read the script before running it — that is the whole point of this option.

> **Updates go through `sudo setsid -w runuser -u balance -- bash /opt/balance/scripts/apply_update.sh`**,
> or the in-app **Update & restart** button, which runs the same script — see
> [updating.md](updating.md). Re-running the installer through the one-liner updates a clean `main`
> too, as described above, but without the update's smoke check and automatic rollback.

## What the installer actually does

In order:

1. **apt packages:** `git curl ca-certificates gnupg build-essential python3 python3-venv
   python3-pip tesseract-ocr poppler-utils sudo procps psmisc qrencode` (Tesseract and Poppler are
   used by PDF statement import; gnupg reads NodeSource's signing key in step 2; psmisc is `fuser`,
   which the frontend service runs before it starts to free the demo's port; qrencode draws the QR
   code in the closing box).
2. **Node.js 24** — only if Node is missing or below the floor (24.15). It downloads NodeSource's
   signing key, refuses it unless its fingerprint is the one the installer pins
   (`NODESOURCE_FINGERPRINT`), and writes the apt source `node_24.x`, the keyring and an apt
   preference for `nodejs` — what NodeSource's setup script writes, without running that script —
   then apt-installs `nodejs`, which apt checks against that key. The keyring holds that one key
   and no other (#1930): the downloaded file is imported into a keyring of its own and only the
   pinned key is exported from it, so a second key in the file is never trusted. On a box that already runs an
   older major this is also the upgrade path: the apt source is rewritten to the new major line
   and the install that follows moves the box onto it.
3. **uv** (the Python package manager) at the version CI pins (`.github/requirements/uv.txt`,
   which the workflows install with `--require-hashes`). It reads the uv first on a PATH that starts with `~/.local/bin`,
   the one a later step copies to `/usr/local/bin` so the service user can reach it. When there
   is none, or it is on another version, it downloads Astral's release archive of exactly that
   version from GitHub, refuses it unless its sha256 is the one the installer pins for this
   machine (`UV_SHA256_X86_64`, `UV_SHA256_AARCH64`), and unpacks `uv` and `uvx` into
   `~/.local/bin`, replacing a uv of your own there. If the uv it then finds first is still
   another version, the installer stops. `scripts/check_workflow_hardening.py` holds the
   installer's version equal to the workflows' pin.
4. **Code** into `/opt/balance`: fresh clone, or on an existing install `git fetch`; then `main`
   is reset to the newest release, or to `origin/main` in a repository without one ("Which
   version" above; a pre-upgrade database snapshot is taken first; any local
   commits or edits under `/opt/balance` are discarded — the database and `.env` survive). The
   snapshot is SQLite's own `VACUUM INTO` copy, made with the system `python3` as the user who owns
   `backend/` (the service user, whose `.env` names the database; the backend's Python only when
   that cannot run, and never as root), never a file copy of a database the service is writing; a
   name already in the copies' folder, a link included, is never written through. That copy is made
   by the code as it was; once the new code is in place and the key's heal has run, the installer
   encrypts it, and every other copy still in plain SQLite (#2081). The database the
   app reads (`DATABASE_URL` in `backend/.env`, outside `backend/data` as well) is copied first; if
   that copy cannot be made, the update stops there, before the code moves or the database is
   migrated, and the error box says the data is untouched (#1930). Any other database under
   `backend/data` is copied too, named from its path there (`a/balance.db` as
   `a_balance_<stamp>.db`); one that cannot be copied is a warning in the log, and the update goes
   on. Once the new code is in place, an update stops both services (#2189): from here to step 9
   the files are not the service user's and the database moves to the new version, which the old
   backend's scheduled jobs failed on. A run that stops before this point leaves Balance running.
   The health check and the weekly restore drill, where they run, stop with the services and start
   again at the end of the run, a failed one too (#2190): they found Balance down and raised an
   alert on every update.
5. **Backend:** `uv sync --frozen`, then creates or patches `backend/.env` — generating a random
   `SECRET_KEY` and `API_TOKEN`, setting `ENVIRONMENT=production`, `CORS_ORIGINS`, the Enable
   Banking redirect URL and `EXPOSE_HOST=0.0.0.0`. On updates, values you set are preserved
   (the previous `.env` is backed up first); the exceptions are empty or placeholder secrets,
   which are regenerated — a healing step re-encrypts existing data when it replaces a
   placeholder `SECRET_KEY` — and a legacy `:8000` Enable Banking redirect URL, which is
   migrated to the `:3000` form.
6. **Database:** Alembic migrations (`alembic upgrade head`) plus first-time initialisation.
7. **Frontend:** on a release with a ready-made dashboard for this machine, that bundle
   (`--match-tree`, below), and the packages an earlier build left in the frontend's `node_modules` go, so
   the browser below is the one the bundle looks for; otherwise `npm ci` and the production build.
   Then Playwright Chromium
   (for PDF export) into `frontend/.playwright-browsers`, plus a self-hosted copy of the
   API-reference assets. The marketing landing page only where `LANDING_PAGE` is on (#2085): the
   release's own, or built here when the release has none or when you set its analytics values at
   build time (`landing/.env.example`), which the release's landing never carries. Where the
   `balance` user exists already, a build from source (the packages, Chromium, the builds) runs as
   that user in `frontend/` and `landing/`, lent to it for the step, since they read files nobody
   tracks there (`.npmrc`, `.env*`); then the folders are root's again and checked against the
   commit (#2220). Chromium's system libraries, which only root may install, are then not
   installed by this step; the renderer warns when one is missing.
8. **Hardening:** creates the `balance` system user (nologin, no home), rebuilds the backend
   venv against a uv-managed Python 3.11, chowns `/opt/balance` to `balance`, installs a
   sudoers rule limited to restarting the two Balance units and clearing their start limit
   (plus `systemctl daemon-reload`),
   and installs the sandboxed systemd units (`balance.service`, `balance-frontend.service` —
   `NoNewPrivileges`, `ProtectSystem=strict`, minimal writable paths).
9. **Start:** enables and (re)starts both services, waits up to 30 s for the backend health
   check (fatal if it never comes up) and 30 s for the frontend (warning only — a frontend
   warning at the very end usually resolves itself seconds later).
10. **Health check:** installs and enables `balance-health.timer` (started at the very end of the
    run, once the backend answers, #2190), which every fifteen minutes
    asks the app for its own page and then fetches the stylesheets and scripts that page names.
    On by default because it only talks to this machine — it is the app noticing it is broken,
    not something done with your data. `sudo systemctl disable --now balance-health.timer` turns
    it off and nothing else depends on it. See [uptime-monitoring](../ops/uptime-monitoring.md).
11. **Off-site backup:** named, never set up for you, and never asked about. This one sends
    copies of your database to another machine, so it needs a destination you supply
    ([backup-and-recovery](backup-and-recovery.md)); the installer only tells you it exists and
    where to read about it. It used to ask when it detected a terminal, which meant an unattended
    `curl … | bash` skipped the question while an operator updating by hand was blocked mid-run —
    so the question is gone. `check_installed_units.sh` reports the two units as not installed;
    an existing `/etc/balance/backup-offsite.declined` from an older install is still read there
    and still reported as declined.

No step runs a script it downloads (#1756). The two third-party downloads are checked before
they are used: NodeSource's signing key against a pinned fingerprint (apt then checks every
Node.js package against that key), and the uv archive against a pinned sha256. Both only happen
when Node is missing or below its floor, or uv is missing or on another version — install Node
24.15+ and uv at the version CI pins yourself first and the installer skips both. The frontend
and landing dependencies install with `npm ci`, from their lockfiles only.

The installer is idempotent: re-running it is the supported "repair" path and (via the
one-liner) also an in-place upgrade. A wipe guard refuses to delete a target directory that
already contains a database, and its error box says the database was left as it was; the
`BALANCE_FORCE_WIPE=1` override exists but **destroys your financial data** — don't use it
casually.

### Installer environment variables

| Variable | Meaning |
|---|---|
| `BALANCE_FRONTEND_HOST` | Hostname or IP written into the generated URLs (`CORS_ORIGINS`, the Enable Banking redirect URL). Required explicitly when the box has no resolvable non-localhost hostname — common in containers/LXC with several interfaces. The address printed at the end: reached directly with local TLS on (the default), the certificate's name — `BALANCE_TLS_NAME` ([expose.md](expose.md)), else this host when it is a name, else `<hostname>.local`, and an authority made earlier keeps its name; reached directly with local TLS off, this host; behind a proxy, the proxy's address (`WEBAUTHN_ORIGIN`). |
| `BALANCE_REPO_URL` | Alternative git URL to clone from (forks, mirrors). A run with it makes it the install's `origin`, so updates come from it too; a later run without it keeps the `origin` the install already has. |
| `BALANCE_FORCE_WIPE` | `1` bypasses the database wipe guard. Destroys data; see above. |
| `BALANCE_VERBOSE` | `1` shows what every command prints on screen as well as in the log, as `--verbose` does. |
| `BALANCE_UPDATE_CHANNEL` | `main` follows `main` and builds, as before #2085, instead of the newest release; recorded in `backend/.env`, where updates read it ([updating.md](updating.md#the-update-channel-main)). |
| `BALANCE_RELEASE_DOWNLOADS` | Where a release's bundles come from, `<base>/v<version>/<file>`, instead of GitHub's release page: a mirror, or a `file://` directory. For this run only. |

`BALANCE_FRONTEND_HOST` is install-time only. It is *not* the bind address — that is
`EXPOSE_HOST`, below.

## Where your data lives

Everything is under `/opt/balance`. The parts that are *yours* (and belong in backups):

- `backend/data/balance.db` — the SQLite database: all accounts, transactions, settings.
- `backend/.env` — secrets, including the `SECRET_KEY` that encrypts data at rest.
- `backend/data/certs/` — your Enable Banking certificate, once you set that up.
- `backend/data/backups/` — the app's own daily and pre-update database snapshots.

The rest (code, `frontend/.next`, virtualenvs) is reproducible from git. Set up real backups
right after installing — [backup-and-recovery.md](backup-and-recovery.md).

## Ports and network layout

Out of the box the dashboard serves **HTTPS** on your LAN, with a certificate from a certificate
authority the installer makes for this installation; install that authority once on each device
([expose.md](expose.md), "Trust the local CA"). Remote access goes through a VPN or a TLS proxy
(same page).

| Port | Bound to | What |
|---|---|---|
| 3000 | `EXPOSE_HOST` (default `0.0.0.0`) | The dashboard (Next.js), HTTPS. Plain HTTP on this port is redirected to HTTPS, except from the box itself (loopback) and from a trusted proxy, which are served plain HTTP. This is the only port a browser talks to; it proxies `/api/*` to the backend. |
| 8000 | `127.0.0.1`, hardcoded in the unit | The backend API (FastAPI). Never reachable off-host, by design. |

With a host firewall, allow the dashboard from your LAN only, for example with ufw:

```bash
sudo ufw allow from 192.0.2.0/24 to any port 3000 proto tcp  # your LAN subnet
```

Port 8000 needs no rule — it is loopback-only. To bind the dashboard itself to loopback
(e.g. when you put your own on-box reverse proxy in front), set `EXPOSE_HOST=127.0.0.1` in
`backend/.env` and restart both services — the backend copies that line into the frontend's own
settings file at its start, and a value there wins over the unit default. For remote access
options, see [expose.md](expose.md).

The installer's HTTPS step (#1764) makes `/etc/balance/tls/` — the authority (`ca.crt`, its key
root's alone), the dashboard's certificate for the box's name (397 days, renewed by the daily
`balance-tls-renew.timer`) — and writes `TLS_CERT_FILE`, `TLS_KEY_FILE` and `TLS_CA_FILE` into
`backend/.env` where they are missing. The certificate's name is automatic: the host the dashboard
is announced on when that is a name, which it seldom is, else the machine's mDNS name,
`<hostname>.local`. It needs `openssl`, which the installer's package step installs. For a name of
your own or a publicly trusted certificate, put a reverse proxy in front ([expose.md](expose.md)).

What the step does depends on the box, and it prints what it chose on every run (#1814):

1. **An update never changes the name existing passkeys work under.** The installer fills an empty
   `WEBAUTHN_RP_ID` with the certificate's name only while the database holds no passkeys. With
   one or more, or when it cannot count them, it leaves the line empty, and the app keeps taking
   the name from the address you come in on.
2. **Through a proxy, the proxy does HTTPS.** When `TRUSTED_PROXY_IPS` names an address off the box
   (anything but `127.*`, `::1` and `localhost`), the installer makes no certificate, empties
   `TLS_CERT_FILE`, `TLS_KEY_FILE` and `TLS_CA_FILE` together so every later run does the same, and
   leaves `WEBAUTHN_*` alone but for the `WEBAUTHN_RP_ID` it wrote itself for its certificate on an
   earlier run, which it empties while there are no passkeys (#2083): behind a proxy the name stays
   empty. A certificate a line already names stays, with its key and authority.
3. **Reached directly, with no passkeys yet,** the dashboard gets HTTPS on the automatic name, and
   passkeys that name.

A value you set yourself (`TLS_CERT_FILE`, `WEBAUTHN_RP_ID`, `WEBAUTHN_ORIGIN`) always stays, and
`TLS_CERT_FILE=` (empty, in any spelling the app reads, `export` or lower case included) keeps local
TLS off, on this run and every later one; the installer then
empties `TLS_KEY_FILE` and `TLS_CA_FILE` too, because the dashboard does not start on a key
without its certificate.

## How much memory each route needs

There are two ways to get the dashboard onto a machine, and they are an order of magnitude apart.
The figures below were measured on 16–17 September 2026, not estimated — peak memory of the whole
process tree under a real cgroup, sampled every 200 ms, with the build's cache directory removed
first so every run is a cold one.

| | Building from source | Deploying a prebuilt release |
|---|---|---|
| `npm ci` | **1,128 MB** peak, 342 MB of `node_modules` on disk | — |
| `next build` | **~1,609 MB** peak, ~25 s on 2 CPUs | — |
| download + unpack | — | 23 MB download, **8 MB** peak, under a second |
| the service afterwards | ~120 MB | ~120 MB |
| **what the machine must have** | **3 GB of RAM** | **~512 MB**, and most of that is the running service |

**2 GB is not enough, and it fails in the worst way — sometimes.** On a real 2 GB Debian VPS a
cold build passed 7 times in 10; without the two build-time settings this project now ships it
passed 0 in 3. A box that fails intermittently gives no reproduction and no pattern, so 3 GB is the
requirement rather than a recommendation on top of a smaller minimum. If your VPS has less, take
the prebuilt route.

Nothing about the two routes differs at runtime: the same bundle serves in both cases, because a
source build produces it too (`frontend/.next/standalone`).

### Deploying a prebuilt release

```bash
cd /opt/balance
sudo bash scripts/install_prebuilt_bundle.sh --version 0.3.9   # the release you want
sudo systemctl restart balance-frontend.service
```

The script downloads this machine's `balance-frontend-<version>-linux-x64.tar.gz` (or
`-linux-arm64`; another architecture is refused) from the GitHub release, **verifies its
SHA-256**, refuses to install on a mismatch — and on an artefact with no `.sha256` beside it at
all — and unpacks it into `frontend/.next/standalone`. It
never builds, never touches the backend and never restarts anything — you do that when you are
ready. `--file` takes an artefact you already downloaded; `--url` takes one from anywhere else
(v0.4.0 and older attached one x64 bundle, `balance-frontend-<version>.tar.gz`: name it with
`--url`). `--landing` does the same for the release's landing page, `balance-landing-<version>.tar.gz`,
into `landing/dist` (`balance.service` serves it after a restart); `--match-tree` refuses a bundle
not built from the code in `/opt/balance`; `--available --version <version>` only says whether
the release attaches the bundle.

A checksum published beside the artefact proves the download arrived whole, not who built it.
Every release also carries a Sigstore build-provenance attestation over the tarball: for a bundle
it downloads from a release, the script checks it with `gh attestation verify` when the GitHub CLI
is installed and logged in (`gh auth login`), and refuses one that does not verify. Without the
CLI, logged in, it refuses the bundle (#2221): the installer and the update then build the release
they move to from source and say why (`--available` answers 3), and a release's bundle named in
`BALANCE_PREBUILT_FRONTEND` by its version or URL stops the run. A `--file`, or a
`--url` outside the releases, is not asked for one: a bundle you packed yourself has none. To
check a downloaded file by hand:

```bash
gh attestation verify balance-frontend-0.3.9-linux-x64.tar.gz --repo meetbalance-app/balance
```

The installer takes this route by itself on a release that attaches a bundle for this machine
("Which version" above), with `--match-tree`, and records nothing: every release brings its own.
It also takes it when `BALANCE_PREBUILT_FRONTEND` names the artefact — a version, a URL or a
tarball — and then builds no frontend; since #2085 with `--match-tree` too, so an artefact not
built from the release being installed stops the run instead of serving one version's dashboard
over another's code:

```bash
export BALANCE_PREBUILT_FRONTEND=0.3.9   # the newest release: the installer installs that one and refuses another
wget -qO- https://meetbalance.app/install.sh | bash
```

It records the value in `backend/.env`, where every update reads it, so updates and rollbacks
build no frontend either; see [updating.md](updating.md). Deployed by hand with the script above,
add that line yourself with the release you deployed (`BALANCE_PREBUILT_FRONTEND=0.3.9`), or the
next update builds from source where the release it goes to brings no bundle of its own.

Every release attaches a dashboard tarball per architecture and the landing tarball, each with its
checksum (#2085). Each dashboard is built on a machine of its architecture and then **verified on
another one that did not build it**: a runner with no repository, no `node_modules` and nothing
but Node, which unpacks the artefact, loads its native image module, starts it, and requires that
it serve a page, the files that page names, and an `/api` request proxied to a backend. A bundle
that only works where it was built would fail that job rather than a stranger's install.

### Building from source on a small host

The build is the hungriest step, and its Node heap cap does not bound it: most of its memory is
allocated outside that heap by the bundler, which no Node flag can reach. Below the requirement the
installer shows a warning under its first step (it does not abort) and stops the running services
for the duration of the build; with too little memory the build is OOM-killed, and the error box
says the memory ran out and offers swap or a ready-made dashboard (`SIGKILL` is in the log). The fix
is a machine with 3 GB — see [troubleshooting](troubleshooting.md) if you are stuck on a smaller one.

## After the install

The closing box shows the dashboard's address (`https://<name>:3000`) and a QR code of it. Where
to download the local authority, and its fingerprint, are in the installer's log
(`/var/log/balance/install-….log`; `sudo balance-local-tls fingerprint --dir /etc/balance/tls`
prints the fingerprint again), and how to trust it is in [expose.md](expose.md). Open the address
and complete the setup wizard **immediately** — until you do, anyone who can reach port 3000 can
claim the instance; the browser warns about the certificate until you have trusted the authority,
which you can do afterwards. See [first-run.md](first-run.md).

If something fails, start with:

```bash
sudo journalctl -u balance.service -n 200 --no-pager
sudo journalctl -u balance-frontend.service -n 200 --no-pager
```

and see [troubleshooting.md](troubleshooting.md).

## Further reading

- [first-run.md](first-run.md) — the setup wizard, 2FA and recovery codes
- [expose.md](expose.md) — reverse proxy / TLS / VPN
- [enable-banking.md](enable-banking.md) — connecting your bank (PSD2 AIS, Europe and the UK)
- [simplefin.md](simplefin.md) — connecting your bank (SimpleFIN Bridge, US and Canada)
- [backup-and-recovery.md](backup-and-recovery.md) — what to back up, from day one
- [updating.md](updating.md), [troubleshooting.md](troubleshooting.md),
  [configuration.md](configuration.md) — updates, triage, and the full settings reference
