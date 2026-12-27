#!/usr/bin/env bash
# Verify that the newest automatic backup is actually restorable — a backup you
# have never restored is not a backup. Runs the restore drill (copy → restore →
# PRAGMA integrity_check → row-count comparison) against the latest auto-backup.
# Exits non-zero on any problem. Intended to run on a schedule (see deploy/systemd).
#
# Usage: bash scripts/verify_latest_backup.sh
set -uo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
AUTO_DIR="$ROOT_DIR/backend/data/backups/auto"

latest="$(ls -1t "$AUTO_DIR"/balance_[0-9]*.db 2>/dev/null | head -1 || true)"
if [ -z "$latest" ]; then
  echo "ERROR: no automatic backup found in $AUTO_DIR — is the daily auto-backup running?"
  exit 1
fi

echo "[backup-verify] drilling restore of $(basename "$latest")"
cd "$ROOT_DIR/backend"
# THE VENV'S PYTHON, NOT `uv run` (#1364): `uv run` syncs the environment first, and as `balance`
# it failed on a dist-info directory owned by root — every drill since 21 September. The service
# itself starts the same way (balance.service calls .venv/bin/python).
if .venv/bin/python -m scripts.restore_drill --db-path "$latest"; then
  echo "[backup-verify] OK — latest backup is restorable"
else
  echo "[backup-verify] FAILED — the latest backup could not be restored/verified"
  exit 1
fi
