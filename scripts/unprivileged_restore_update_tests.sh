#!/usr/bin/env bash
# The restore and update tests as an ordinary user, the way CI runs them (#2189).
#
# Every stage of the local gate runs as root and a CI runner does not, so the branch these tests
# take for a user that is not root (data the test's own user owns, an update not refused as root,
# a restore helper that refuses) never ran here: a red one met CI first. Where the gate runs as
# root and the box allows a user namespace, this runs them again as uid 65534; not root, it has
# nothing to add, and without a namespace it says so. Both of those pass, and say why.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR/backend"

if [ "$(id -u)" -ne 0 ]; then
  echo "[unprivileged] running as $(id -un) already: the backend suite walks the non-root branch itself"
  exit 0
fi
if ! unshare --user --map-user=65534 true 2>/dev/null; then
  echo "[unprivileged] NOT RUN: this box allows no user namespace, so only CI walks the non-root branch"
  exit 0
fi
shopt -s nullglob
tests=(tests/test_restore_*.py tests/test_update_*.py)
echo "[unprivileged] ${#tests[@]} restore and update test file(s) as uid 65534"
exec unshare --user --map-user=65534 env -u VIRTUAL_ENV .venv/bin/python -m pytest -q -n 4 "${tests[@]}"
