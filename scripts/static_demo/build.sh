#!/usr/bin/env bash
# Builds the demo that runs without a server, for https://meetbalance.app/demo/ (GitHub Pages).
#
#     bash scripts/static_demo/build.sh landing/dist/demo
#
# It builds the app to live under /demo, seeds the three invented households in a folder of its own,
# starts the backend for each, records what they answer (`record.mjs`), and stops them again. No
# secret is read or kept: the keys are made here and thrown away, and nothing listens beyond this
# machine. Needs `backend/.venv`, `frontend/node_modules` and Playwright's Chromium.
set -euo pipefail

OUT="${1:?name the folder to write the demo to, e.g. landing/dist/demo}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
export BALANCE_FRONTEND_DIR="${BALANCE_FRONTEND_DIR:-$ROOT/frontend}"
BACKEND_DIR="${BALANCE_BACKEND_DIR:-$ROOT/backend}"
APP_PORT="${STATIC_DEMO_PORT:-13010}"
US_PORT=$((APP_PORT + 1))
NL_PORT=$((APP_PORT + 2))
TIGHT_PORT=$((APP_PORT + 3))
mkdir -p "$OUT"
OUT="$(cd "$OUT" && pwd)"
WORK="$(mktemp -d)"
PIDS=()

finish() {
  local code=$?
  for pid in "${PIDS[@]:-}"; do
    if [ -n "$pid" ]; then kill "$pid" 2>/dev/null || true; fi
  done
  wait 2>/dev/null || true
  if [ "$code" -ne 0 ]; then tail -n 25 "$WORK"/*.log 2>/dev/null || true; fi
  rm -rf "$WORK"
  exit "$code"
}
trap finish EXIT

export NEXT_TELEMETRY_DISABLED=1 NEXT_DIST_DIR=.next-static-demo BALANCE_BASE_PATH=/demo

household() { # <us|nl|tight> <port>
  local dir="$WORK/$1"
  mkdir -m 700 "$dir"
  : > "$dir/demo.env"
  export BALANCE_DEMO_SUBPROCESS=true DEMO_INSTANCE=true ENVIRONMENT=development \
    BALANCE_ENV_FILE="$dir/demo.env" BALANCE_DATA_DIR="$dir" DATABASE_URL="sqlite+aiosqlite:///$dir/demo.db" \
    ENABLE_BANKING_APP_ID=demo-placeholder PUSH_NOTIFICATIONS_ENABLED=false SESSION_COOKIE_SECURE=false
  SECRET_KEY="$(openssl rand -hex 32)"
  API_TOKEN="$(openssl rand -hex 32)"
  export SECRET_KEY API_TOKEN
  cd "$BACKEND_DIR"
  .venv/bin/python -m scripts.seed_demo_db --household "$1"
  exec .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port "$2"
}
household us "$US_PORT" > "$WORK/us.log" 2>&1 &
PIDS+=($!)
household nl "$NL_PORT" > "$WORK/nl.log" 2>&1 &
PIDS+=($!)
household tight "$TIGHT_PORT" > "$WORK/tight.log" 2>&1 &
PIDS+=($!)

cd "$BALANCE_FRONTEND_DIR"
if [ "${STATIC_DEMO_REUSE_BUILD:-}" != 1 ]; then node_modules/.bin/next build > "$WORK/build.log" 2>&1; fi
node_modules/.bin/next start -H 127.0.0.1 -p "$APP_PORT" > "$WORK/app.log" 2>&1 &
PIDS+=($!)

up() { # <url>
  for _ in $(seq 1 120); do
    if curl -fsS -o /dev/null "$1" 2>/dev/null; then return 0; fi
    sleep 0.5
  done
  echo "[static-demo] FAIL — nothing answered at $1" >&2
  return 1
}
up "http://127.0.0.1:$US_PORT/health"
up "http://127.0.0.1:$NL_PORT/health"
up "http://127.0.0.1:$TIGHT_PORT/health"
up "http://127.0.0.1:$APP_PORT/demo"

node "$ROOT/scripts/static_demo/record.mjs" --app "http://127.0.0.1:$APP_PORT" \
  --us "http://127.0.0.1:$US_PORT" --nl "http://127.0.0.1:$NL_PORT" \
  --tight "http://127.0.0.1:$TIGHT_PORT" --out "$OUT"
