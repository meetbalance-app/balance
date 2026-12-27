#!/usr/bin/env bash
# restore_pre_update_snapshot.sh — MANUAL recovery helper. Restore the database to the snapshot
# that scripts/apply_update.sh took just before the last update.
#
# Why this exists: a failed deploy auto-rolls the CODE back to the previous commit but leaves the
# SCHEMA at head (migrations are not auto-reverted — see docs/self-hosting/backup-and-recovery.md). If a new
# migration is what broke the deploy, the rolled-back old code can face a newer schema. This
# helper finishes that rollback by restoring the pre-update DB snapshot.
#
# It is deliberately MANUAL and never called automatically: restoring the live financial DB drops
# any writes made since the snapshot, so a human decides. It makes a safety copy of the current DB
# first, so the restore is itself reversible.
#
# WHICH COPY (#1930). Without an argument it restores the copy the last failed update named
# (backups/pre-update/last-failed-update, which apply_update.sh writes when it rolls the code back,
# and which this restore, an installer's migration and an update that succeeds remove): after two
# failed updates in a row the newest copy is of a database the first one had already migrated.
# Only when no update named one, the newest. The database it restores onto is the one the app
# reads, found as the installer finds it.
#
# Usage:
#   sudo bash scripts/restore_pre_update_snapshot.sh              # the copy the last failed update named
#   sudo bash scripts/restore_pre_update_snapshot.sh --yes        # skip the confirmation prompt
#   sudo bash scripts/restore_pre_update_snapshot.sh /path/to/balance_<stamp>_<revision>.db   # this copy
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PRE_UPDATE_DIR="$ROOT_DIR/backend/data/backups/pre-update"
SAFETY_DIR="$ROOT_DIR/backend/data/backups/pre-restore"

assume_yes=0
snapshot=""
for arg in "$@"; do
  case "$arg" in
    --yes|-y) assume_yes=1 ;;
    -*) echo "Unknown option: $arg" >&2; exit 2 ;;
    *) snapshot="$arg" ;;
  esac
done

# Root is required: we stop/start the services and rewrite the (balance-owned) DB file.
# `id -u` rather than `$EUID`: the same answer, and one a test can stand in for. The test runs
# this script as an ordinary user with a stub `id` and `systemctl` first on its PATH.
if [ "$(id -u)" -ne 0 ]; then
  echo "ERROR: run as root — 'sudo bash scripts/restore_pre_update_snapshot.sh'" >&2
  exit 1
fi

if ! DB="$(bash "$ROOT_DIR/scripts/database_path.sh")"; then
  echo "ERROR: the database is not a SQLite file this helper can restore (DATABASE_URL in backend/.env)." >&2
  exit 1
fi

# Pick the snapshot: an explicit path, else the one the last failed update named, else the newest.
# pre-update/ and the record lie in the service user's tree and this runs as root, so without an
# argument only a copy an update made is taken: a regular file, not a link, directly in pre-update/,
# named as an update names its copies (an update before #1930 left out the revision).
is_copy() {
  [[ "${1##*/}" =~ ^balance_[0-9]{8}T[0-9]{6}Z(_[[:alnum:]_+-]+)?\.db$ ]] \
    && [ "${1%/*}" -ef "$PRE_UPDATE_DIR" ] && [ ! -L "$1" ] && [ -f "$1" ]
}
if [ -z "$snapshot" ] && [ -f "$PRE_UPDATE_DIR/last-failed-update" ]; then
  named="$(head -n 1 "$PRE_UPDATE_DIR/last-failed-update")"
  snapshot="$PRE_UPDATE_DIR/${named##*/}"
  if [ ! "${named%/*}" -ef "$PRE_UPDATE_DIR" ] || ! is_copy "$snapshot"; then
    echo "ERROR: last-failed-update names $named, which is not a copy an update made in $PRE_UPDATE_DIR;" >&2
    echo "       nothing was restored. Name the copy to restore: sudo bash $0 <copy>" >&2
    exit 1
  fi
  echo "The last failed update named this copy."
fi
if [ -z "$snapshot" ]; then
  for copy in "$PRE_UPDATE_DIR"/balance_*.db; do
    if is_copy "$copy" && { [ -z "$snapshot" ] || [ "$copy" -nt "$snapshot" ]; }; then
      snapshot="$copy"
    fi
  done
fi
if [ -z "$snapshot" ] || [ ! -f "$snapshot" ]; then
  echo "ERROR: no pre-update snapshot found in $PRE_UPDATE_DIR" >&2
  echo "       (apply_update.sh writes one before each update; nothing to restore if none ran)." >&2
  exit 1
fi

echo "About to restore the database:"
echo "  from snapshot : $snapshot"
echo "  onto live DB  : $DB"
echo "  ⚠ any changes made since that snapshot will be LOST (a safety copy is taken first)."
if [ "$assume_yes" -ne 1 ]; then
  read -r -p "Type 'restore' to proceed: " reply
  [ "$reply" = "restore" ] || { echo "Aborted."; exit 1; }
fi

# Owner to restore the DB to (match the data dir, i.e. the non-root service user).
owner="$(stat -c '%U:%G' "$ROOT_DIR/backend/data" 2>/dev/null || echo balance:balance)"

# THE COPIES ARE ENCRYPTED (#2081), and this script does no crypto: the backend's own script opens
# the copy with the server's key (from backend/.env) and encrypts the safety copy, run as that owner
# with an empty environment (root's, from a shell rather than sudo, may hold what that user must not
# read), never root running a file the service user can rewrite. The opened copy is a 0600 file
# beside the database, made before the backend stops (a copy that does not open stops nothing) and
# moved onto it in step 3.
as_owner() {
  if [ "$(id -u)" -eq 0 ] && [ "${owner%%:*}" != root ]; then
    # Off root's terminal, in a session of its own with no input (#2733, docs/rules/security.md),
    # and its stdout and stderr in two files of root's, shown after it ends on their own streams
    # (#2738): through root's terminal a process of that user's could read what root types. A file
    # root cannot make runs nothing and fails.
    local out err status=0
    out="$(mktemp)" || return 1
    if ! err="$(mktemp)"; then
      rm -f "$out"
      return 1
    fi
    setsid -w runuser -u "${owner%%:*}" -- env -i PATH=/usr/bin:/bin LANG=C.UTF-8 "$@" </dev/null >"$out" 2>"$err" 3>&- 4>&- || status=$?
    cat "$out"
    cat "$err" >&2
    rm -f "$out" "$err"
    return "$status"
  else
    "$@"
  fi
}
backup_copy() {
  ( cd "$ROOT_DIR/backend" && as_owner .venv/bin/python -m scripts.backup_copy "$@" )
}
# A ROLLBACK THAT NAMES `backend-deps` LEAVES THAT PYTHON BROKEN (#2163). A copy still in plain SQLite
# (an updater before #2081 made it) is then copied as it is, and the safety copy is plain too, 0600,
# until the backend encrypts it at its next start; an encrypted copy needs that Python, and says so.
plain_copy() {
  ( umask 077 && as_owner cp -- "$1" "$2" && as_owner chmod 600 "$2" )
}
copy_tool=1
( cd "$ROOT_DIR/backend" && as_owner .venv/bin/python -c 'import scripts.backup_copy' ) >/dev/null 2>&1 || copy_tool=0
opened="$DB.restoring"
trap 'as_owner rm -f "$opened" || true' EXIT
as_owner rm -f "$opened"
if [ "$(as_owner head -c 15 -- "$snapshot")" = "SQLite format 3" ]; then
  if ! plain_copy "$snapshot" "$opened"; then
    echo "ERROR: $snapshot could not be copied — nothing was stopped or restored." >&2
    exit 1
  fi
elif [ "$copy_tool" -eq 0 ]; then
  echo "ERROR: the backend's Python could not start (backend/.venv is broken; a rollback names it 'backend-deps')," >&2
  echo "       so the encrypted $snapshot cannot be opened — nothing was stopped or restored." >&2
  exit 1
elif ! backup_copy decrypt "$snapshot" "$opened"; then
  echo "ERROR: $snapshot could not be opened with this server's key (the reason is above) — nothing was stopped or restored." >&2
  exit 1
fi

# 1) Stop the backend FIRST (#1380). The database runs in WAL mode: a committed write sits in
#    `balance.db-wal` until a checkpoint folds it into the main file, and the service checkpoints
#    when its last connection closes. A copy of the main file taken while the service runs can miss
#    the newest writes, and then the safety copy that makes this restore reversible does not hold
#    what the restore replaces.
echo "[restore] stopping balance.service…"
systemctl stop balance.service

# 2) Safety copy of the CURRENT db so this restore is reversible, encrypted, with its -wal/-shm
#    beside it when a stop that was not clean left them: under the same name SQLite reads the three
#    as one database. A copy that fails restores nothing and starts the backend again.
if [ -f "$DB" ]; then
  stamp="$(date -u +%Y%m%dT%H%M%SZ)"
  safety="$SAFETY_DIR/balance_${stamp}.db"
  keep() {
    if [ "$copy_tool" -eq 1 ]; then backup_copy encrypt "$1" "$2" --keys-of "$DB"; else plain_copy "$1" "$2"; fi
  }
  if ! { as_owner mkdir -p "$SAFETY_DIR" && keep "$DB" "$safety" \
      && { [ ! -f "$DB-wal" ] || keep "$DB-wal" "$safety-wal"; } \
      && { [ ! -f "$DB-shm" ] || keep "$DB-shm" "$safety-shm"; }; }; then
    echo "ERROR: the safety copy failed — nothing was restored; starting balance.service again." >&2
    systemctl start balance.service
    exit 1
  fi
  echo "[restore] safety copy of current DB → $safety"
  if [ "$copy_tool" -eq 0 ]; then
    echo "[restore] it is plain SQLite, 0600: the backend encrypts it at its next start."
  fi
fi

# 3) Swap the file, clear WAL/SHM, fix ownership. The record of the copy a failed update named goes
#    too (#1930), and so does that update's status, from which the update card offers the restore
#    command (a status that is not there reads as idle): the database is no longer the one that
#    failure left, and a later failure, after weeks of use, names its own copy rather than this one.
as_owner mv -f "$opened" "$DB"
rm -f "$DB-wal" "$DB-shm" "$PRE_UPDATE_DIR/last-failed-update" "$ROOT_DIR/backend/data/update_status.json"
chown "$owner" "$DB" 2>/dev/null || true
echo "[restore] restored $(basename "$snapshot")"

# 4) Bring it back and smoke-check.
echo "[restore] starting balance.service…"
systemctl start balance.service
if bash "$ROOT_DIR/scripts/smoke_check.sh"; then
  echo "[restore] done — the app is healthy on the restored database."
else
  echo "[restore] WARNING: smoke check did not pass. Check 'journalctl -u balance.service' and, if" >&2
  echo "          needed, restore the safety copy from $SAFETY_DIR." >&2
  exit 1
fi
