#!/usr/bin/env bash
# Put the CURRENT commit on the review instance, and prove the instance is serving it.
#
# WHY THIS IS A SCRIPT AND NOT FOUR COMMANDS IN A README. The owner has twice opened :3010, seen
# the previous build, and had to ask which commit it was running. Both times the answer was
# reconstructed afterwards from file timestamps — "the build ran at 19:37, the commit landed at
# 19:33, the tree was clean" — which is inference, not measurement, and it is worthless in exactly
# the case that matters: when the restart silently did not take. `kill` then `node server.mjs` a
# second later is a race; if the old process still holds the port the new one exits with EADDRINUSE
# and the OLD build keeps answering, from a directory that now contains the new one.
#
# So this builds, restarts, and then ASKS THE RUNNING SERVER what it is serving: the build id in
# the page it hands back must equal the id just written to disk. A restart that did not take fails
# here rather than in the owner's browser.
#
# It records `<dist>/deployed-commit.txt` — sha, subject, build id, time — so "which commit is :3010
# on" has a file to answer it instead of a memory.
set -uo pipefail

cd "$(dirname "$0")/../.."          # frontend/
ROOT="$(cd .. && pwd)"
DIST=".next-shots"
PORT=3010
BACKEND="http://127.0.0.1:8010"
CONFIG="harness/design/local.config.json"

fail() { echo "ERROR: $*" >&2; exit 1; }

# NEVER FROM THE LIVE TREE (#1380). This builds and serves from whichever checkout holds it, and in
# /opt/balance, the tree both live services run from, that is a build into the tree being worked
# in, as whoever runs it, and a review instance that moves under every edit there. Review runs from
# its own clone (docs/rules/working-practice.md, "The review instance is where the owner looks").
# BALANCE_LIVE_TREE names one more tree to refuse, which is how the test reaches this line; it adds
# a refusal and cannot lift the one for /opt/balance.
for live in /opt/balance ${BALANCE_LIVE_TREE:+"$BALANCE_LIVE_TREE"}; do
  [[ "$(cd "$live" 2>/dev/null && pwd -P)" == "$(cd "$ROOT" && pwd -P)" ]] \
    && fail "$ROOT is the live tree — run this from the review clone, never from the checkout the services run from (docs/rules/working-practice.md)"
done

[[ -f "$CONFIG" ]] || fail "no $CONFIG — see harness/design/README.md"

# A DIRTY TREE MAKES THE RECORDED COMMIT A LIE. The file would name a sha whose content is not what
# was built, which is worse than having no file: it is a wrong answer that looks measured.
if [[ -n "$(git -C "$ROOT" status --porcelain)" ]]; then
  fail "the working tree is dirty — commit or stash first, or the recorded commit will not be what is served:
$(git -C "$ROOT" status --porcelain | head -5)"
fi

SHA="$(git -C "$ROOT" rev-parse HEAD)"
SUBJECT="$(git -C "$ROOT" log -1 --format=%s)"
echo "[review] building ${SHA:0:8} — ${SUBJECT}"

NEXT_DIST_DIR="$DIST" npm run build >/tmp/review-build.log 2>&1 \
  || { tail -25 /tmp/review-build.log; fail "build failed (full log: /tmp/review-build.log)"; }

BUILD_ID="$(cat "$DIST/BUILD_ID")"
echo "[review] built $BUILD_ID"

# Stop whatever holds the port and WAIT for it to let go, rather than sleeping a second and hoping.
OLD="$(ss -ltnp 2>/dev/null | grep ":$PORT " | grep -oP 'pid=\K[0-9]+' | head -1 || true)"
if [[ -n "$OLD" ]]; then
  kill "$OLD" 2>/dev/null || true
  for _ in $(seq 1 40); do
    ss -ltn 2>/dev/null | grep -q ":$PORT " || break
    sleep 0.25
  done
  ss -ltn 2>/dev/null | grep -q ":$PORT " && fail "pid $OLD still holds :$PORT"
fi

# `setsid … & disown`: started any other way the server is a child of this shell and dies with it,
# which reads as "the instance crashed" ten minutes later.
setsid env NEXT_DIST_DIR="$DIST" NODE_ENV=production \
  BACKEND_URL="$BACKEND" NEXT_PUBLIC_API_URL="$BACKEND" \
  DASHBOARD_PORT="$PORT" EXPOSE_HOST=0.0.0.0 \
  node server.mjs >/tmp/review-server.log 2>&1 </dev/null & disown

for _ in $(seq 1 60); do
  curl -sf -o /dev/null "http://127.0.0.1:$PORT/" 2>/dev/null && break
  sleep 0.5
done

# THE PROOF. Ask the server, not the filesystem. The session cookie is read from the gitignored
# harness config and never printed.
TOKEN="$(python3 -c "import json;print(json.load(open('$CONFIG')).get('sessionToken',''))")"
SERVED="$(curl -s -H "Cookie: balance_session=$TOKEN" "http://127.0.0.1:$PORT/help" \
  | grep -oE 'build-[0-9]+' | head -1)"

[[ -n "$SERVED" ]] || fail "the running instance served no build id — is the session in $CONFIG still valid? (README, trap 4)"
[[ "$SERVED" == "$BUILD_ID" ]] || fail ":$PORT is serving $SERVED, not the $BUILD_ID just built — the restart did not take"

printf 'commit   %s\nsubject  %s\nbuild id %s\ndeployed %s\n' \
  "$SHA" "$SUBJECT" "$BUILD_ID" "$(date -Is)" > "$DIST/deployed-commit.txt"

echo "[review] :$PORT is serving ${SHA:0:8} (build id verified against the running server)"
echo "[review] recorded in frontend/$DIST/deployed-commit.txt"
