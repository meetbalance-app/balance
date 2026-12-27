#!/usr/bin/env bash
# Copy the latest local auto-backup to an OFF-HOST destination — so a dead disk or
# lost host does not take your only backup with it. Opt-in: does nothing unless a
# destination is configured. Intended to run on a schedule (see deploy/systemd).
#
# Configure:
#   BALANCE_BACKUP_RCLONE="remote:bucket/path"   # `remote` MUST be an rclone *crypt* remote
#   BALANCE_BACKUP_OFFSITE_RETAIN_DAYS=30        # days a copy stays there (the default); 0 keeps all
#
# THE COPY THAT LEAVES THE HOST IS ENCRYPTED, OR IT DOES NOT LEAVE (owner, 20 September 2026,
# #1124). The daily snapshot is the database as it sits on disk — every transaction, readable.
# On this box that is the database's own protection; on somebody else's disk it is none. So the
# destination's remote must be of type `crypt` (`rclone listremotes --long`), and anything else —
# a plain remote, a local path, `BALANCE_BACKUP_RSYNC` — is refused, recorded as `refused`, and
# exits 1, so the unit fails visibly and the dashboard keeps saying there is no off-site copy.
#
# THE COPIES THERE ARE KEPT THIRTY DAYS (owner, 2 October 2026, #1908). Every night adds one, and
# nothing used to remove one, so something deleted in Balance lived on in every older copy for as
# long as the destination kept them. After a copy lands, the copies named `balance_<YYYYMMDD>.db`
# dated the retention or more days before today are deleted from the same destination: the date in
# the name, as backup_health reads it, not a modification time. Never deleted: the newest copy and
# the one just sent, even when every copy is older (a snapshot that stopped must not empty the
# destination), and anything else there, which is not Balance's. A retention that is not a whole
# number of days, or a listing that fails, deletes nothing; a delete that fails leaves that copy,
# and the others past the retention still go, because each one left holds what should be gone by
# now. Either way the new copy stays and the run exits 1, so the unit's failure alert fires.
# "Today" is the host's date (the unit's TZ= when it sets one), and a delete is what the storage
# behind the crypt remote makes of it: one that keeps deleted files as versions, in a trash or in a
# recycle bin keeps them past the retention (docs/self-hosting/backup-and-recovery.md).
#
# ROOT, FROM ROOT'S OWN COPY (#1930). The timer runs this as root, for root's rclone.conf: the crypt
# password and the storage's credentials stay out of the service user's reach. A root job never runs
# a file that user can rewrite, so the unit runs the copy install.sh puts in /usr/local/sbin, as the
# TLS renewal does, with the install directory as its argument. The stamp lands in that user's tree,
# so as root it is written as the owner of backend/data: a link put in its place reaches no further.
#
# WHAT LEAVES OPENS ONLY WITH THE RECOVERY KEY (#2081). The daily copy is encrypted with two slots,
# the server's (its key is in .env) and the recovery key's. The file that leaves is that copy with
# the recovery slot only, so whoever holds it and .env still opens nothing. The backend's own script
# writes it into backups/offsite/, run as the owner of the data (root runs none of that user's code)
# with an empty environment: root's may hold the storage's credentials, which that user's code, or
# its /proc, would read. It is the one file sent, then removed. A copy without a recovery slot (no
# recovery key yet) is not sent: recorded as `no_recovery_key`, exit 1.
#
# Usage: bash scripts/backup_offsite.sh [install directory]
set -euo pipefail

ROOT_DIR="${1:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
AUTO_DIR="$ROOT_DIR/backend/data/backups/auto"
# The app reads this to decide whether an off-host copy actually happened. It cannot read
# the variables below: they live in this unit's environment, not the backend's — and even
# where they are visible they prove an intention, not a transfer. So record the outcome.
STAMP="$ROOT_DIR/backend/data/backups/.offsite_last_run.json"

stamp_run() {
  local line owner
  line="$(printf '{"at": "%s", "status": "%s", "detail": "%s"}' "$(date -u +%Y-%m-%dT%H:%M:%S+00:00)" "$1" "${2:-}")"
  owner="$(stat -c %U "$ROOT_DIR/backend/data" 2>/dev/null || true)"
  if [ "$(id -u)" -eq 0 ] && [ -n "$owner" ] && [ "$owner" != root ]; then
    # One the owner cannot write over, as root's script from the tree left it before the installer
    # put the copy in place, goes first: rm takes a link away, never what it points at.
    if [ -e "$STAMP" ] || [ -L "$STAMP" ]; then
      [ "$(stat -c %U "$STAMP" 2>/dev/null)" = "$owner" ] || rm -f "$STAMP"
    fi
    # Its stdout, which carries nothing, not root's terminal either (#2738).
    printf '%s\n' "$line" | setsid -w runuser -u "$owner" -- env -i PATH=/usr/bin:/bin LANG=C.UTF-8 sh -c 'mkdir -p "${1%/*}" && cat > "$1"' sh "$STAMP" >/dev/null 2>/dev/null 3>&- 4>&- \
      || echo "WARNING: could not write the off-site status to $STAMP as $owner, so the dashboard does not show this run." >&2
    return 0
  fi
  mkdir -p "$(dirname "$STAMP")" 2>/dev/null || return 0
  printf '%s\n' "$line" > "$STAMP" 2>/dev/null || true
}

refuse() {
  echo "REFUSED: $1"
  echo "The off-host copy must go to an rclone crypt remote — see docs/self-hosting/backup-and-recovery.md."
  stamp_run "refused" "$1"
  exit 1
}

rclone_dest="${BALANCE_BACKUP_RCLONE:-}"
rsync_dest="${BALANCE_BACKUP_RSYNC:-}"
retain_days="${BALANCE_BACKUP_OFFSITE_RETAIN_DAYS:-30}"

if [ -z "$rclone_dest" ] && [ -z "$rsync_dest" ]; then
  echo "Off-host backup is not configured."
  echo "Set BALANCE_BACKUP_RCLONE to an rclone crypt remote — see docs/self-hosting/backup-and-recovery.md."
  # Recorded, not silent: exiting 0 here is what let "no off-host backup" look identical to
  # "off-host backup fine" for as long as this script has existed.
  stamp_run "not_configured" "no BALANCE_BACKUP_RCLONE set"
  exit 0
fi
if [ -z "$rclone_dest" ]; then
  # rsync copies the file as it is: the whole database, readable, on another machine.
  refuse "BALANCE_BACKUP_RSYNC would send the database unencrypted"
fi
command -v rclone >/dev/null 2>&1 || { echo "ERROR: rclone not installed"; exit 1; }
remote="${rclone_dest%%:*}"
# `listremotes --long` prints one `name: type` per line. Matched as two fields rather than a
# pattern, so a remote whose name holds a dot or a dash cannot be misread as another.
if ! rclone listremotes --long 2>/dev/null | awk -v r="$remote:" '$1 == r && $2 == "crypt" { found = 1 } END { exit !found }'; then
  refuse "remote '$remote' is not an rclone crypt remote"
fi

latest="$(ls -1t "$AUTO_DIR"/balance_[0-9]*.db 2>/dev/null | head -1 || true)"
if [ -z "$latest" ]; then
  echo "ERROR: no local auto-backup found in $AUTO_DIR"
  exit 1
fi

copied="$(basename "$latest")"
outgoing="$ROOT_DIR/backend/data/backups/offsite/$copied"
as_owner() {
  local owner
  owner="$(stat -c %U "$ROOT_DIR/backend/data" 2>/dev/null || true)"
  if [ "$(id -u)" -eq 0 ] && [ -n "$owner" ] && [ "$owner" != root ]; then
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
    setsid -w runuser -u "$owner" -- env -i PATH=/usr/bin:/bin LANG=C.UTF-8 "$@" </dev/null >"$out" 2>"$err" 3>&- 4>&- || status=$?
    cat "$out"
    cat "$err" >&2
    rm -f "$out" "$err"
    return "$status"
  else
    "$@"
  fi
}
trap 'as_owner rm -f "$outgoing" || true' EXIT
made=0
( cd "$ROOT_DIR/backend" && as_owner mkdir -p "${outgoing%/*}" \
  && as_owner .venv/bin/python -m scripts.backup_copy offsite "$latest" "$outgoing" ) || made=$?
if [ "$made" -eq 3 ]; then
  echo "NOT SENT: $copied has no recovery slot, and the copy that leaves opens only with the recovery key."
  echo "Make a recovery key under Settings -> System; the next daily backup carries its slot."
  stamp_run "no_recovery_key" "$copied has no recovery slot"
  exit 1
elif [ "$made" -ne 0 ]; then
  echo "ERROR: could not make the off-host copy of $copied"
  exit 1
fi

echo "Off-host backup of $copied"
rclone copy "$outgoing" "$rclone_dest/" --immutable
# Only reached when the transfer command succeeded — `set -e` aborts above otherwise, and
# the stamp keeps its previous (older) timestamp so the dashboard reports the copy as stale.
stamp_run "ok" "$copied"
echo "Off-host backup complete."

# The stamp stays `ok`: the copy landed, and the dashboard and the integrations list count it.
prune_failed() {
  echo "ERROR: pruning the off-host copies failed: $1"
  echo "The new copy is in place; copies past the retention stay until a later run removes them."
  stamp_run "ok" "$copied; pruning failed"
  exit 1
}

# At most five digits: a longer number wraps in shell arithmetic, and a negative "days ago" is a
# date in the future, before which every copy but the newest would go.
case "$retain_days" in
  '' | *[!0-9]* | ??????*) prune_failed "BALANCE_BACKUP_OFFSITE_RETAIN_DAYS='$retain_days' is not a whole number of days from 0 to 99999" ;;
esac
retain_days=$((10#$retain_days))
if [ "$retain_days" -eq 0 ]; then
  echo "Off-host copies are kept without a limit (BALANCE_BACKUP_OFFSITE_RETAIN_DAYS=0)."
  exit 0
fi
cutoff="$(date -d "$retain_days days ago" +%Y%m%d 2>/dev/null)" || prune_failed "cannot tell the date $retain_days days ago"
[[ "$cutoff" =~ ^[0-9]{8}$ ]] || prune_failed "cannot tell the date $retain_days days ago"
# `deletefile` takes one file's path: no doubled slash, and none after a bare `remote:`.
case "$rclone_dest" in
  *: | */) dest_dir="$rclone_dest" ;;
  *) dest_dir="$rclone_dest/" ;;
esac
listing="$(rclone lsf --files-only "$dest_dir")" || prune_failed "cannot list $dest_dir"
newest="$(printf '%s\n' "$listing" | grep -E '^balance_[0-9]{8}\.db$' | sort | tail -1 || true)"
pruned=0
failed=0
while IFS= read -r name; do
  [[ "$name" =~ ^balance_([0-9]{8})\.db$ ]] || continue
  if [ "$name" = "$newest" ] || [ "$name" = "$copied" ] || [ "${BASH_REMATCH[1]}" -gt "$cutoff" ]; then
    continue
  fi
  if rclone deletefile "$dest_dir$name"; then pruned=$((pruned + 1)); else failed=$((failed + 1)); fi
done <<< "$listing"
[ "$failed" -eq 0 ] || prune_failed "$failed copies past the retention could not be deleted"
echo "Pruned $pruned off-host copies dated $retain_days or more days ago."
