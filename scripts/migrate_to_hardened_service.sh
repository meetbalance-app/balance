#!/usr/bin/env bash
# migrate_to_hardened_service.sh — idempotently bring a Balance install to the hardened,
# non-root systemd setup: a dedicated `balance` system user for the backend and a
# `balance-frontend` user of its own for the frontend (#1765), a Python interpreter the
# non-root user can actually read, sandbox-writable data dirs, a narrowly-scoped sudoers
# entry, and the sandboxed unit files.
#
# Single source of truth for the migration, invoked by BOTH install.sh (fresh installs) and
# scripts/apply_update.sh (auto-migration of legacy root installs). Safe to run repeatedly.
#
# It does NOT restart the services — the caller owns restart + smoke-check + rollback so the
# existing deploy safety net (scripts/smoke_check.sh) still applies.
#
# See docs/rules/security.md.
set -euo pipefail

APP_DIR="/opt/balance"
SERVICE_USER="balance"
SERVICE_GROUP="balance"
# The frontend's own user (#1765): it serves the LAN and runs the PDF renderer, and may not open
# backend/.env or backend/data. What it reads of .env is the file below, which the backend writes.
FRONTEND_USER="balance-frontend"
FRONTEND_GROUP="balance-frontend"
FRONTEND_ENV_FILE="$APP_DIR/backend/.env.frontend"
UV_PYTHON_INSTALL_DIR="$APP_DIR/backend/.uv-python"
SYSTEMD_DIR="/etc/systemd/system"
SUDOERS_FILE="/etc/sudoers.d/balance"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/.." && pwd)"
# The failure-alert handler and root's copy of its script, retired: install_units removes them.
RETIRED_ALERT_FILES=("$SYSTEMD_DIR/balance-alert@.service" "/usr/local/sbin/balance-notify-failure")
# The uv ensure_readable_venv hands rebuild_venv when the venv is to be rebuilt (#2190).
VENV_UV=""
PROTECTED_HARDLINKS="/proc/sys/fs/protected_hardlinks"

log() { echo "[harden] $*"; }

# ── Privilege resolution ────────────────────────────────────────────────────
# Full-root privilege (EUID 0, or passwordless full sudo) is required to create the user,
# chown, install the sudoers file and unit files. The narrow sudoers we install later only
# grants `systemctl` verbs — never `true` — so a post-migration run as `balance` correctly
# resolves to HAVE_ROOT=0 and takes the idempotent no-op path.
if [[ ${EUID:-$(id -u)} -eq 0 ]]; then
  HAVE_ROOT=1
elif command -v sudo >/dev/null 2>&1 && sudo -n true 2>/dev/null; then
  HAVE_ROOT=1
else
  HAVE_ROOT=0
fi

runroot() {
  if [[ ${EUID:-$(id -u)} -eq 0 ]]; then "$@"; else sudo -n "$@"; fi
}

# As the service user, from `/`: find runs its commands from where it started, and an installer
# started in /root starts there. In a session of its own with no input (#2733): `runuser -u` keeps
# root's controlling terminal, which a program of that user could push keystrokes into (TIOCSTI).
# Its stdout and stderr go to two files of root's, shown after it ends, each on its own stream
# (#2744), as the installer's owner_output_via_root: an interactive shell opens its terminal for
# reading and writing, so through them a process of that user's could read what root types while it
# runs. A file root cannot make runs nothing and fails. as_service_live, for the venv's build alone,
# keeps root's terminal for its live output (docs/rules/security.md).
as_service() {
  local out err status=0
  out="$(mktemp)" || return 1
  if ! err="$(mktemp)"; then
    rm -f "$out"
    return 1
  fi
  (cd / && runroot setsid -w runuser -u "$SERVICE_USER" -- "$@" </dev/null) >"$out" 2>"$err" 3>&- 4>&- || status=$?
  cat "$out"
  cat "$err" >&2
  rm -f "$out" "$err"
  return "$status"
}

as_service_live() {
  (cd / && runroot setsid -w runuser -u "$SERVICE_USER" -- "$@" </dev/null)
}

# ── State detection ─────────────────────────────────────────────────────────
venv_readable() {
  # The service user must be able to read the interpreter. uv-managed CPython under /root (or
  # a user's ~/.local) is unreadable by a system user (DAC on the home dir), so only /opt and
  # system paths qualify.
  local cur
  cur="$(readlink -f "$APP_DIR/backend/.venv/bin/python" 2>/dev/null || true)"
  case "$cur" in
    /opt/balance/*|/usr/*) return 0 ;;
    *) return 1 ;;
  esac
}

units_match_repo() {
  cmp -s "$REPO_ROOT/backend/balance.service" "$SYSTEMD_DIR/balance.service" \
    && cmp -s "$REPO_ROOT/frontend/balance-frontend.service" "$SYSTEMD_DIR/balance-frontend.service" \
    && [[ ! -e "${RETIRED_ALERT_FILES[0]}" && ! -e "${RETIRED_ALERT_FILES[1]}" ]]
}

app_owned_by_service() {
  # install.sh chowns the whole tree to the install owner (root when run as root) on every run.
  # If a re-run of an already-hardened install left it root-owned, do_chown must run again or the
  # non-root service cannot read .env/data and fails to start — so a non-service-owned tree counts
  # as "not hardened yet" and re-triggers the chown in the main flow below.
  [[ "$(stat -c '%U' "$APP_DIR/backend" 2>/dev/null)" == "$SERVICE_USER" ]]
}

user_and_units_hardened() {
  id -u "$SERVICE_USER" >/dev/null 2>&1 || return 1
  [[ -f "$SYSTEMD_DIR/balance.service" ]] && grep -q '^User=balance' "$SYSTEMD_DIR/balance.service" || return 1
  [[ -f "$SUDOERS_FILE" ]] || return 1
  venv_readable || return 1
  app_owned_by_service || return 1
  return 0
}

frontend_separated() {
  # The frontend's own user exists, backend/.env is the backend's alone, and the frontend's
  # settings file is readable by the frontend's group (#1765). Not part of the check above: an
  # install hardened before this is still hardened for its backend, and an update run as
  # `balance` then says the new units need root rather than that nothing was ever hardened.
  id -u "$FRONTEND_USER" >/dev/null 2>&1 || return 1
  [[ "$(stat -c '%a' "$APP_DIR/backend/.env" 2>/dev/null)" == "600" ]] || return 1
  [[ "$(stat -c '%a %U:%G' "$FRONTEND_ENV_FILE" 2>/dev/null)" == "640 $SERVICE_USER:$FRONTEND_GROUP" ]]
}

fully_hardened() {
  user_and_units_hardened && frontend_separated && units_match_repo
}

# ── Migration steps (idempotent; only run with root) ────────────────────────
ensure_user() {
  if ! getent group "$SERVICE_GROUP" >/dev/null 2>&1; then
    log "Creating system group '$SERVICE_GROUP'"
    runroot groupadd --system "$SERVICE_GROUP"
  fi
  if ! id -u "$SERVICE_USER" >/dev/null 2>&1; then
    log "Creating system user '$SERVICE_USER' (no home, no shell)"
    runroot useradd --system --no-create-home --shell /usr/sbin/nologin \
      --gid "$SERVICE_GROUP" "$SERVICE_USER"
  fi
  if ! getent group "$FRONTEND_GROUP" >/dev/null 2>&1; then
    log "Creating system group '$FRONTEND_GROUP'"
    runroot groupadd --system "$FRONTEND_GROUP"
  fi
  if ! id -u "$FRONTEND_USER" >/dev/null 2>&1; then
    log "Creating system user '$FRONTEND_USER' for the frontend service (no home, no shell)"
    runroot useradd --system --no-create-home --shell /usr/sbin/nologin \
      --gid "$FRONTEND_GROUP" "$FRONTEND_USER"
  fi
}

ensure_linger() {
  # The in-app self-update launches its detached update process via
  # `systemd-run --user` (a transient unit in the service user's OWN session-manager
  # instance, not PID 1's system-wide one) so it survives balance.service's own
  # restart without needing any sudoers grant -- granting `systemd-run` against the
  # system-wide manager would let a compromised `balance` account (which already
  # owns and can edit every script under /opt/balance) trivially escalate to root by
  # rewriting apply_update.sh and having sudo run it. A user-session unit needs no
  # such grant because `balance` already has full, unprivileged control over its own
  # session.
  #
  # `loginctl enable-linger` makes systemd-logind start (and keep running) that
  # session manager at boot even though `balance` never logs in interactively
  # (--no-create-home, /usr/sbin/nologin) -- without it, `systemd-run --user` has no
  # running instance to talk to. Idempotent: enabling an already-lingering user is a
  # silent no-op.
  #
  # loginctl needs a running logind on a reachable D-Bus system bus, which minimal or
  # containerized environments (incl. this repo's own CI fresh-install check) may not
  # have. That's a self-update nicety, not an install prerequisite, so a failure here
  # logs a warning and lets the rest of the install proceed rather than aborting it --
  # _run_update() only needs a legacy root install OR a lingering user to work, so a
  # non-lingering hardened install just keeps the pre-#104 "update button does nothing
  # on hardened installs" gap open until this is re-run somewhere linger works.
  if ! command -v loginctl >/dev/null 2>&1; then
    log "loginctl not found -- skipping user-session lingering setup (self-update will not work on this hardened install until it's run somewhere loginctl is available)"
    return 0
  fi
  if loginctl show-user "$SERVICE_USER" -p Linger 2>/dev/null | grep -q "Linger=yes"; then
    return 0
  fi
  log "Enabling systemd user-session lingering for '$SERVICE_USER'"
  if ! runroot loginctl enable-linger "$SERVICE_USER" 2>/dev/null; then
    log "WARNING: could not enable lingering for '$SERVICE_USER' (no reachable logind/D-Bus session bus) -- self-update will not work on this hardened install until this is re-run somewhere loginctl can reach logind"
  fi
}

# A FOLDER ROOT MAKES IN THE TREE IS MADE AT ITS NAME (#2190). Parts of it were the service user's
# (step 4 of the installer lends it backend/data and the uv folders), and `mkdir -p` went through a
# link it left on the way, making root's folder wherever that pointed. `make_dir DIR`, DIR in APP_DIR.
make_dir() {
  local part="$APP_DIR" name names
  IFS=/ read -r -a names <<<"${1#"$APP_DIR"/}"
  for name in "${names[@]}"; do
    part+="/$name"
    if [[ -L "$part" ]]; then
      log "ERROR: $part is a symbolic link; nothing was made through it. Remove it and re-run the installer." >&2
      return 1
    fi
    [[ -d "$part" ]] || runroot mkdir "$part"
  done
}

ensure_dirs() {
  local dir
  for dir in "$APP_DIR/backend/data" "$APP_DIR/frontend/.next/cache" "$APP_DIR/frontend/.playwright-browsers" \
    "$UV_PYTHON_INSTALL_DIR"; do
    make_dir "$dir"
  done
}

ensure_readable_venv() {
  if venv_readable; then
    log "Python interpreter already readable by the service user"
    return 0
  fi
  log "Relocating the Python interpreter out of a home directory (non-root user cannot read it)…"

  local uv_bin=""
  for candidate in "$(command -v uv 2>/dev/null || true)" /usr/local/bin/uv /root/.local/bin/uv; do
    if [[ -n "$candidate" && -x "$candidate" ]]; then uv_bin="$candidate"; break; fi
  done
  if [[ -z "$uv_bin" ]]; then
    log "ERROR: uv not found — cannot rebuild the virtualenv"
    return 1
  fi
  # THE SERVICE USER BUILDS ITS OWN VENV (#2190), after do_chown (rebuild_venv): root's uv ran the
  # interpreter it found in backend/.uv-python, a folder that user may have filled, and `--clear`
  # emptied whatever a link at backend/.venv named. Root only copies the cached build in, never
  # through a link nor over a name already there; a uv in root's home goes where that user can run it.
  if [[ -L "$APP_DIR/backend/.venv" ]]; then
    log "ERROR: $APP_DIR/backend/.venv is a symbolic link; it was left as it is. Remove it and re-run the installer." >&2
    return 1
  fi
  if ! as_service test -x "$uv_bin"; then
    runroot install -m 0755 "$uv_bin" /usr/local/bin/uv
    uv_bin=/usr/local/bin/uv
  fi
  make_dir "$UV_PYTHON_INSTALL_DIR"
  # Reuse already-downloaded managed CPython 3.11 build(s) to avoid a network fetch when possible
  # (best-effort — uv downloads into UV_PYTHON_INSTALL_DIR as a fallback if none is usable).
  local cached
  for cached in /root/.local/share/uv/python/cpython-3.11* "${HOME:-/nonexistent}"/.local/share/uv/python/cpython-3.11*; do
    if [[ -d "$cached" && ! -e "$UV_PYTHON_INSTALL_DIR/${cached##*/}" && ! -L "$UV_PYTHON_INSTALL_DIR/${cached##*/}" ]]; then
      log "Reusing cached managed CPython from $cached"
      runroot cp -a "$cached" "$UV_PYTHON_INSTALL_DIR/" 2>/dev/null || true
    fi
  done
  VENV_UV="$uv_bin"
}

# The venv ensure_readable_venv found unreadable, built by the service user in its own tree. Pinned
# to a managed 3.11 (never the host's system Python, which may differ from the tested runtime), and
# --clear so an existing .venv (pointing at the old unreadable interpreter) is replaced.
rebuild_venv() {
  [[ -n "$VENV_UV" ]] || return 0
  local uv_env=(env HOME="$APP_DIR/backend/.uv-cache" UV_CACHE_DIR="$APP_DIR/backend/.uv-cache"
    UV_PYTHON_INSTALL_DIR="$UV_PYTHON_INSTALL_DIR")
  as_service_live "${uv_env[@]}" "$VENV_UV" venv --clear --python 3.11 --python-preference only-managed \
    --directory "$APP_DIR/backend"
  as_service_live "${uv_env[@]}" "$VENV_UV" sync --frozen --directory "$APP_DIR/backend"

  if ! venv_readable; then
    log "ERROR: interpreter still not readable after rebuild ($(readlink -f "$APP_DIR/backend/.venv/bin/python" 2>/dev/null))"
    return 1
  fi
  log "Interpreter now at $(readlink -f "$APP_DIR/backend/.venv/bin/python")"
}

do_chown() {
  # NO CHOWN WHERE A HARD LINK CAN NAME A ROOT FILE (#2190): it changes the file under every name it
  # has, and with fs.protected_hardlinks off the service user could give one a name in its tree.
  local hardlinks
  hardlinks="$(cat "$PROTECTED_HARDLINKS" 2>/dev/null || true)"
  if [[ "$hardlinks" != 1 ]]; then
    [[ -n "$hardlinks" ]] && hardlinks="is $hardlinks" || hardlinks="could not be read"
    log "ERROR: fs.protected_hardlinks $hardlinks: the chown of $APP_DIR would hand the service user any root" >&2
    log "       file it gave a second name there. Turn it on (sudo sysctl -w fs.protected_hardlinks=1) and re-run." >&2
    return 1
  fi
  log "Setting ownership of $APP_DIR to $SERVICE_USER:$SERVICE_GROUP"
  runroot chown -R "$SERVICE_USER":"$SERVICE_GROUP" "$APP_DIR"
  # EVERY MODE BELOW IS SET AS THE OWNER (#2162). After the chown every name here is the service
  # user's to replace with a link, and chmod follows one: as root it set the file a link named to
  # 0600 or 0700, whoever's it was. As the owner it can change only the owner's own files.
  # THE DATA IS THE SERVICE'S ALONE (#1352). The units now carry UMask=0077 for what they write from
  # here on; this closes what they wrote before: the ledger, backups, attachments and archives were
  # 0644 and their directories 0755, readable by any other account on the host.
  if [[ -d "$APP_DIR/backend/data" ]]; then
    as_service find "$APP_DIR/backend/data" -type d -exec chmod 0700 {} +
    as_service find "$APP_DIR/backend/data" -type f -exec chmod 0600 {} +
  fi
  # SO ARE THE KEYS (#1765). `.env` holds SECRET_KEY, API_TOKEN, the VAPID private key and the
  # assistant and mail keys, and the installer created it from the example at 0644; its ring of
  # copies was 0755/0644 when root made the first one. The frontend runs as a user of its own now,
  # and these modes are what keep that user out.
  if [[ -f "$APP_DIR/backend/.env" ]]; then
    as_service chmod 0600 "$APP_DIR/backend/.env"
  fi
  if [[ -d "$APP_DIR/backend/.env-backups" ]]; then
    as_service chmod 0700 "$APP_DIR/backend/.env-backups"
    as_service find "$APP_DIR/backend/.env-backups" -type f -exec chmod 0600 {} +
  fi
  # Keep the Enable Banking mTLS material private (owned by the service user, mode 0600).
  # BOTH LOCATIONS, and the loop is why: keys now live in `backend/data/certs/`, the only place the
  # hardened service may write, but an install that has not yet copied its key across still has it
  # in `backend/certs/`. Chmodding one of the two would leave a private key at whatever mode the
  # `chown -R` above left it — on exactly the installs this script exists to harden.
  for cert_dir in "$APP_DIR/backend/data/certs" "$APP_DIR/backend/certs"; do
    if compgen -G "$cert_dir/*.pem" >/dev/null 2>&1; then
      as_service chmod 0600 "$cert_dir"/*.pem || true
    fi
  done
}

ensure_frontend_env() {
  # THE FRONTEND'S SETTINGS FILE (#1765): the lines of backend/.env the frontend service reads, and
  # no others. Created here once, empty; the backend fills it at every start (its unit runs
  # `scripts.write_frontend_env` before the frontend starts) and after every save, always in place,
  # so the owner, group and mode set here are what the frontend reads it with: the backend's user
  # writes, the frontend's group reads, nobody else does.
  # ROOT CHANGES THE FILE IT OPENED (#2190). backend/ is the service user's by now, and chown and
  # chmod follow a link: one there to /etc/shadow handed that file to the user. So the name is opened
  # without following a link and must be a regular file with one name (a hard link is another
  # file's), and a new one is made where no name is; anything else stops the step.
  if [[ ! -e "$FRONTEND_ENV_FILE" && ! -L "$FRONTEND_ENV_FILE" ]]; then
    log "Creating $FRONTEND_ENV_FILE (the frontend's settings; the backend fills it at start)"
  fi
  runroot python3 -I - "$FRONTEND_ENV_FILE" "$SERVICE_USER" "$FRONTEND_GROUP" <<'PY'
import errno, grp, os, pwd, stat, sys
path, user, group = sys.argv[1:4]
flags = os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
try:
    try:
        fd = os.open(path, os.O_RDONLY | flags)
    except FileNotFoundError:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | flags, 0o640)
except OSError as err:
    why = "is a symbolic link" if err.errno == errno.ELOOP else f"cannot be opened ({err.strerror})"
    sys.exit(f"[harden] ERROR: {path} {why}; it was left as it is. Remove it and re-run the installer.")
held = os.fstat(fd)
if not stat.S_ISREG(held.st_mode) or held.st_nlink != 1:
    why = "is not a regular file" if not stat.S_ISREG(held.st_mode) else f"is one of {held.st_nlink} hard links to one file"
    sys.exit(f"[harden] ERROR: {path} {why}; it was left as it is. Remove it and re-run the installer.")
os.fchown(fd, pwd.getpwnam(user).pw_uid, grp.getgrnam(group).gr_gid)
os.fchmod(fd, 0o640)
PY
}

install_sudoers() {
  local sc tmp
  sc="$(command -v systemctl || echo /usr/bin/systemctl)"
  tmp="$(mktemp)"
  # reset-failed lets the update clear a start limit that a failed restart used up (#1649). sudo
  # matches the arguments exactly, so the line names the units as scripts/apply_update.sh does.
  cat > "$tmp" <<EOF
# Managed by Balance (scripts/migrate_to_hardened_service.sh). Lets the non-root '$SERVICE_USER'
# service account restart its own units, clear their start limit before that, and reload systemd
# after an in-app update. Scoped to fixed systemctl verbs on the Balance units only — no file
# writes, no arbitrary commands, so it does not grant a path back to root.
$SERVICE_USER ALL=(root) NOPASSWD: $sc daemon-reload
$SERVICE_USER ALL=(root) NOPASSWD: $sc restart balance.service balance-frontend.service
$SERVICE_USER ALL=(root) NOPASSWD: $sc reset-failed balance.service balance-frontend.service
$SERVICE_USER ALL=(root) NOPASSWD: $sc restart balance.service
$SERVICE_USER ALL=(root) NOPASSWD: $sc restart balance-frontend.service
$SERVICE_USER ALL=(root) NOPASSWD: $sc try-restart balance.service balance-frontend.service
EOF
  if ! command -v visudo >/dev/null 2>&1; then
    log "ERROR: 'visudo' not found — the 'sudo' package is not installed on this host."
    log "       Install it and re-run the installer:  apt-get install -y sudo"
    rm -f "$tmp"
    return 1
  fi
  if ! visudo -cf "$tmp" >/dev/null 2>&1; then
    log "ERROR: generated sudoers failed validation; not installing"
    rm -f "$tmp"
    return 1
  fi
  runroot install -m 0440 -o root -g root "$tmp" "$SUDOERS_FILE"
  rm -f "$tmp"
  log "Installed $SUDOERS_FILE (systemctl restart/reset-failed/daemon-reload for $SERVICE_USER only)"
}

install_units() {
  log "Installing hardened unit files"
  runroot cp "$REPO_ROOT/backend/balance.service" "$SYSTEMD_DIR/balance.service"
  runroot cp "$REPO_ROOT/frontend/balance-frontend.service" "$SYSTEMD_DIR/balance-frontend.service"
  # The failure-alert handler is retired: no unit names it any more, so an install from before
  # loses the unit and root's copy of its script here.
  runroot rm -f "${RETIRED_ALERT_FILES[@]}"
  runroot systemctl daemon-reload
}

# ── Main ────────────────────────────────────────────────────────────────────
# ONE FUNCTION, CALLED WITH `exit` ON THE LAST LINE (#2220). bash reads a script while it runs it,
# and install.sh runs this one as root from the tree, which do_chown hands to the service user: the
# steps after it were read from a file that user could rewrite by then. A function is read whole
# before it runs, and the `exit` beside its call leaves nothing after it to read.
main() {
  if fully_hardened; then
    log "Already hardened (non-root '$SERVICE_USER' + sandboxed units, in sync) — nothing to do."
    exit 0
  fi

  if [[ $HAVE_ROOT -ne 1 ]]; then
    # No root. If the install is already migrated and only the repo unit files changed, that is a
    # non-fatal condition the operator resolves by re-running the installer through its one-liner,
    # which runs as root (installing to /etc/systemd needs root); never from the tree, a file of the
    # service user's (#2220). Anything more fundamental cannot proceed.
    if user_and_units_hardened; then
      log "WARN: repo unit files changed but updating $SYSTEMD_DIR needs root."
      log "      Re-run the installer to apply the new unit files: wget -qO- https://meetbalance.app/install.sh | bash"
      log "      (from a private repository, its token as the first argument: ... | bash -s -- <token>)"
      exit 0
    fi
    log "ERROR: migrating to the hardened non-root service requires root."
    log "       Re-run the installer, which runs as root: wget -qO- https://meetbalance.app/install.sh | bash"
    log "       (from a private repository, its token as the first argument: ... | bash -s -- <token>)"
    exit 1
  fi

  log "Applying hardened service setup…"
  ensure_user
  ensure_linger
  ensure_dirs
  ensure_readable_venv
  # THE UNITS GO IN BEFORE THE TREE CHANGES HANDS (#2190). They are copied out of it as root,
  # and after do_chown the service user could rewrite one first: a unit's
  # `ExecStartPre=+…` runs as root.
  install_units
  do_chown
  rebuild_venv
  ensure_frontend_env
  install_sudoers
  log "Hardened service setup complete."
}

main "$@"; exit $?
