#!/usr/bin/env bash
# Settle the backend env once, before any preflight stage starts (#779) — as the user who owns it.
#
# NEVER AS ROOT IN ANOTHER USER'S VENV (#1853). The pre-push hook runs the preflight as whoever
# pushes, and on the live checkout that is root while the venv belongs to the service user. A sync
# there reinstalled the project package as root (measured 30 September 2026: "Uninstalled 1 package
# … Installed 1 package (balance-backend)"), and the service's venv then held root-owned files. So
# when root runs this over a venv — or, before there is one, a backend directory — that another user
# owns, the sync runs as that user, with the cache and Python locations `scripts/apply_update.sh`
# gives the service user. Without `runuser` it is skipped, and the run says so. In a session of its
# own, with no input (#2736), as every `runuser -u` of a root run since #2733: `runuser -u` keeps
# root's controlling terminal, and a build script of that user's could push keystrokes into root's
# shell with it. Without `setsid` it is skipped too, never run on root's terminal.
#
# Usage: sync_backend_env.sh <backend dir>
set -euo pipefail
cd "$1"
SYNC=(uv sync --frozen --extra dev)
owner_uid="$(stat -c %u .venv 2>/dev/null || stat -c %u .)"
if [[ "$(id -u)" -ne 0 || "$owner_uid" -eq 0 ]]; then
  "${SYNC[@]}" >/dev/null
  exit 0
fi
owner="$(id -nu "$owner_uid" 2>/dev/null || echo "$owner_uid")"
if ! command -v runuser >/dev/null 2>&1 || ! command -v setsid >/dev/null 2>&1; then
  echo "[preflight] backend env NOT synced: it belongs to '$owner', and root does not write into it."
  echo "            Sync it as that user: sudo -u $owner ${SYNC[*]}   (in $PWD)"
  exit 0
fi
echo "[preflight] Syncing as '$owner', who owns the backend env (#1853)"
setsid -w runuser -u "$owner" -- env PATH="$PWD/.uv-bin:$PATH" UV_CACHE_DIR="$PWD/.uv-cache" \
  UV_PYTHON_INSTALL_DIR="$PWD/.uv-python" "${SYNC[@]}" >/dev/null </dev/null
