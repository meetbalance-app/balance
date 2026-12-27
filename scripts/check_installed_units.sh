#!/usr/bin/env bash
# Do the systemd units this box RUNS still match the ones this repo SHIPS?
#
# NOT A PREFLIGHT STAGE, deliberately. A self-hoster who edits their own unit — a different port, a
# memory limit, an extra sandbox directive — is doing something legitimate, and a gate that turned
# their machine red on every push would be wrong about their install and would teach them to skip
# the gate. This asks a question about ONE box, on request.
#
# `identical` IS THE RIGHT TEST HERE, measured rather than assumed: `install_units()` in
# `scripts/migrate_to_hardened_service.sh` copies both units verbatim — `cp`, no
# `sed`, no `envsubst`, no heredoc — so a difference between the file on disk and the file in the
# repo is drift and never a filled-in template. That script's own "already hardened" check
# (`units_match_repo`) compares the same two with `cmp -s`; it uses the answer to decide whether to skip
# work, and never to report. This reports.
#
# WHY IT MATTERS. A unit that drifted keeps running until the next reboot or restart, and then the
# box runs something nobody wrote down. The class already bit once in this repo, one directory
# over: the pre-push hook installed into `.git/hooks/` ran the push tier for a day while the
# versioned copy every other machine gets still named the full gate (#467). Two copies of one
# authority, no comparison between them.
#
# Run on each box before a release:  bash scripts/check_installed_units.sh
set -uo pipefail

cd "$(dirname "$0")/.."
REPO="$(pwd)"
SYSTEMD_DIR="${SYSTEMD_DIR:-/etc/systemd/system}"

# repo path : installed name. The two the installer copies, then the four the backup timers add,
# the health check and the certificate renewal the installer switches on (#1764).
PAIRS=(
  "backend/balance.service:balance.service"
  "frontend/balance-frontend.service:balance-frontend.service"
  "deploy/systemd/balance-backup-offsite.service:balance-backup-offsite.service"
  "deploy/systemd/balance-backup-offsite.timer:balance-backup-offsite.timer"
  "deploy/systemd/balance-backup-verify.service:balance-backup-verify.service"
  "deploy/systemd/balance-backup-verify.timer:balance-backup-verify.timer"
  "deploy/systemd/balance-health.service:balance-health.service"
  "deploy/systemd/balance-health.timer:balance-health.timer"
  "deploy/systemd/balance-tls-renew.service:balance-tls-renew.service"
  "deploy/systemd/balance-tls-renew.timer:balance-tls-renew.timer"
)

same=0
drifted=0
absent=0
declined=0
missing_source=0

# The operator's recorded "no" to off-site backup. Presence is the whole of it: a file that exists
# means the question was asked and answered, and its absence means it was not.
DECLINED_OFFSITE="${DECLINED_OFFSITE:-/etc/balance/backup-offsite.declined}"

echo "[units] $(hostname) — comparing $SYSTEMD_DIR against this checkout"

for pair in "${PAIRS[@]}"; do
  src="$REPO/${pair%%:*}"
  installed="$SYSTEMD_DIR/${pair##*:}"
  name="${pair##*:}"

  if [[ ! -f "$src" ]]; then
    printf '  %-38s MISSING IN REPO — the installer copies a file that is not here\n' "$name"
    missing_source=$((missing_source + 1))
    continue
  fi

  if [[ ! -f "$installed" ]]; then
    # ONE RECORDED CHOICE, and only for the off-site backup. Every other unit here is absent for
    # one reason — nobody installed it — and saying so is enough. Off-site backup is the only one
    # a reasonable operator DECLINES: it sends copies of the database to another machine, so "not
    # installed" is a legitimate answer and reads identically to "never saw the paragraph". The
    # installer writes this marker when the operator says no; a hand-installing operator can touch
    # it themselves. Deliberately not a choice SYSTEM for four units — one file, one question.
    if [[ "$name" == balance-backup-offsite.* && -e "$DECLINED_OFFSITE" ]]; then
      printf '  %-38s declined by the operator (%s)\n' "$name" "$DECLINED_OFFSITE"
      declined=$((declined + 1))
    else
      printf '  %-38s not installed on this box\n' "$name"
      absent=$((absent + 1))
    fi
    continue
  fi

  if cmp -s "$src" "$installed"; then
    printf '  %-38s identical\n' "$name"
    same=$((same + 1))
  else
    printf '  %-38s DRIFTED — %s line(s) differ\n' "$name" "$(diff "$src" "$installed" | grep -c '^[<>]')"
    # The diff itself, never truncated: a unit holds paths and limits, and "3 lines differ" is not
    # something anybody can act on.
    diff -u "$src" "$installed" | sed 's/^/      /'
    drifted=$((drifted + 1))
  fi
done

echo
if (( drifted > 0 || missing_source > 0 )); then
  echo "[units] $drifted drifted, $missing_source missing in the repo, $same identical, $absent not installed here."
  echo "        The box is running something the repository does not describe. Reconcile before releasing:"
  echo "        either bring the repo up to what the box needs, or re-run scripts/migrate_to_hardened_service.sh."
  exit 1
fi

summary="[units] OK — $same identical, $absent not installed on this box, 0 drifted."
(( declined > 0 )) && summary="$summary $declined declined."
echo "$summary"
if (( absent > 0 )); then
  echo "        \"not installed\" is not the same as \"not wanted\": for everything except the"
  echo "        off-site backup this check cannot tell them apart, and the units that are absent"
  echo "        are the ones whose absence is silent — no restore drill, no health check."
fi
