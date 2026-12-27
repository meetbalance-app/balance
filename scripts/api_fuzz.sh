#!/usr/bin/env bash
# Schemathesis over the whole API, against a THROWAWAY backend (#1752).
#
# WHAT. Schemathesis reads the OpenAPI the backend publishes and sends every operation generated
# requests: valid ones, invalid ones, boundary cases, and sequences that follow one answer into the
# next request. Every answer is checked. With no arguments this is the pull-request gate of
# .github/workflows/api-fuzz.yml: the `not_a_server_error` check, five examples per operation, a
# fixed seed, red on a 5xx that backend/tests/api_fuzz/baseline.json does not list. The gate leaves
# out Schemathesis's coverage phase (the boundary values of every parameter, drawn exhaustively):
# measured on 29 September 2026 it is 8,500 of 9,900 cases and two thirds of the time, and the
# weekly run has it. Arguments go through to `st run`, after the defaults, so a later flag wins:
#
#   bash scripts/api_fuzz.sh                                          # the PR gate
#   bash scripts/api_fuzz.sh --meter --checks all --max-examples 20   # the weekly run
#   bash scripts/api_fuzz.sh --include-path-regex '^/api/v1/budgets'  # one area, to re-run a find
#
# `--meter` is this script's own flag, not Schemathesis's: every phase, a fresh seed, every finding
# in the report (API_FUZZ_REPORT_DIR: a JSON and a JUnit file, and the backend's log), and only a
# NEW 5xx turns the run red. The other checks measure how far the answers follow the spec, which
# is a list to work through, not a gate. Which operations are left out, and which may answer
# 502/503 because they need a service outside the box, is in
# backend/tests/api_fuzz/schemathesis.toml, each with its reason.
#
# THE BACKEND STARTS THE WAY scripts/e2e_local.sh STARTS IT, FROM THE SAME LINES. Every `export`
# line of that script is evaluated here: the throwaway database, the .env copy, the data directory,
# the blanked outbound settings and the features switched off are the E2E stack's own, and a
# setting that script learns to blank, this one blanks too (scripts/check_e2e_isolation.py holds
# that list to config.py). On top of them:
#   * OPERATOR_ACTIONS=false, so the routes that reach the host (restart, update, vacuum, logs)
#     answer 404 before a handler runs;
#   * the host shim in front of the backend's PATH, proved from /proc, and read after the run: a
#     refusal it recorded turns the run red, as in the E2E job;
#   * the same refusal as e2e_local.sh when the backend reports setup_complete before this script
#     set it up: that is not our temp database;
#   * no frontend. REPORT_PDF_RENDER_URL names a free port nobody listens on, so the renderers
#     answer that the renderer is unreachable instead of driving the live :3000.
# One difference, and it is the data: the throwaway database is the demo instance's, built by
# scripts/seed_demo_db.py (the schema from the models, stamped at the migration head, the demo
# dataset and its user), so an id a request names can exist and a route runs past its 404. The
# account then gets its 2FA the way the E2E global setup gets it (setup with the account's
# password, then the first TOTP code, whose answer logs in).
#
# AND LOCALLY IN A NETWORK NAMESPACE OF ITS OWN. A fuzzer calls every route: the renderers, the FX
# refresh, a notification channel's test, a bank sync, with URLs it generated or read from the
# spec's examples. The namespace has a loopback and nothing else, so whatever a route tries to
# reach, it reaches nothing. In CI (`CI` set) the runner is thrown away after the job and the
# namespace is skipped. Without `unshare` and `ip` the script refuses to run rather than run open.
#
# At the end the session is asked for again: a run whose requests ended its own session tested
# every later operation as a stranger and passed, so that is a red run too.
#
# THEN THE EIGHT IT LEAVES OUT, LAST (#1995). The operations schemathesis.toml takes out of the run
# end its session or replace the database, and so were fuzzed by nothing, PUT /system/config (the
# .env writer) among them. After the run they get a pass of their own, one at a time, each after a
# login of its own with one of the account's recovery codes, and with the database replacement and
# the .env writer last. A filter on the command line (`--include…`, `--exclude…`) skips that pass and
# says so.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ -z "${CI:-}" && -z "${API_FUZZ_IN_NETNS:-}" ]]; then
  if ! command -v unshare >/dev/null 2>&1 || ! command -v ip >/dev/null 2>&1; then
    echo "ERROR: the local run needs \`unshare\` and \`ip\` for a network namespace of its own."
    echo "       Refusing to run a fuzzer against a backend that can reach the network."
    exit 1
  fi
  userns=()
  [[ "$(id -u)" -ne 0 ]] && userns=(--map-root-user)
  exec unshare --net "${userns[@]}" -- env API_FUZZ_IN_NETNS=1 \
    bash -c 'ip link set lo up && exec bash "$0" "$@"' "$ROOT_DIR/scripts/api_fuzz.sh" "$@"
fi
if [[ -n "${API_FUZZ_IN_NETNS:-}" ]]; then
  if [[ -n "$(ip route show default 2>/dev/null)" ]]; then
    echo "ERROR: this network namespace has a default route; refusing to run."
    exit 1
  fi
  echo "[api-fuzz] in a network namespace of its own: loopback only, no route out"
fi

METER=0
ST_ARGS=()
for arg in "$@"; do
  if [[ "$arg" == "--meter" ]]; then METER=1; else ST_ARGS+=("$arg"); fi
done

CONFIG="$ROOT_DIR/backend/tests/api_fuzz/schemathesis.toml"
BASELINE="$ROOT_DIR/backend/tests/api_fuzz/baseline.json"

free_port() {
  python3 -c 'import socket
s = socket.socket()
s.bind(("127.0.0.1", 0))
print(s.getsockname()[1])
s.close()'
}

# The names e2e_local.sh's export lines use: its temp tree and its frontend port. The frontend is
# never started, so FE_PORT is a port nobody listens on.
E2E_TMP="$(mktemp -d -t balance-api-fuzz-XXXXXX)"
BE_PORT="$(free_port)"
FE_PORT="$(free_port)"
BE_PID=""
# Absolute: Schemathesis writes it from the temp tree, the meter reads it and CI uploads it from here.
REPORT_DIR="$(realpath -m "${API_FUZZ_REPORT_DIR:-$E2E_TMP/report}")"

cleanup() {
  local rc=$?
  [[ -n "$BE_PID" ]] && kill "$BE_PID" 2>/dev/null || true
  [[ -n "$BE_PID" ]] && wait "$BE_PID" 2>/dev/null || true
  rm -rf "$E2E_TMP"
  return $rc
}
trap cleanup EXIT INT TERM

EXPORTS="$(grep -E '^export [A-Z][A-Z0-9_]*=' scripts/e2e_local.sh)"
[[ -n "$EXPORTS" ]] || { echo "ERROR: no export lines read from scripts/e2e_local.sh"; exit 1; }
eval "$EXPORTS"
# The .env copy, as e2e_local.sh makes it right after naming it.
if [[ -f backend/.env ]]; then
  # A UTF-8 BOM before the first line is not part of its name to python-dotenv: dropped first (#2264).
  LC_ALL=C sed '1s/^\xEF\xBB\xBF//' backend/.env |
    grep -viE "^[[:space:]]*(export[[:space:]]+)?'?TRUSTED_PROXY_IPS'?[[:space:]]*=" > "$BALANCE_ENV_FILE" || true
else
  : > "$BALANCE_ENV_FILE"
fi
chmod 600 "$BALANCE_ENV_FILE"
export OPERATOR_ACTIONS="false"
# The weekly run sends wrong passwords to /auth/login from loopback, and since #2124 the backend
# refuses an address that put wrong passwords on the account for LOGIN_LOCKOUT_MINUTES (15). The
# sessions of the left-out operations below log in afterwards from the same address and waited
# 130 s at most, so the run ended red with "no session" on 18 October. The throwaway backend's
# lockout is its minimum, one minute, which that wait outlasts; the brake itself is unchanged and
# is still fuzzed. The same minute is the ACCOUNT's lock: change-password counts a wrong current
# password toward it (#2114), so once its left-out pass has run, the next login answered 423 and
# the four operations after it had no session (1 November). That login waits out a 423 as it waits
# out a 429.
export LOGIN_LOCKOUT_MINUTES="1"
# The waitlist's public routes answer 404 with the landing off (#2111); its static server stays off,
# because it would take port 3100, which a running instance's landing may hold.
export LANDING_PAGE="true"
export LANDING_DIST_PATH="$E2E_TMP/no-landing-build"
case "$DATABASE_URL" in
  "sqlite+aiosqlite:///$E2E_TMP/"*) ;;
  *) echo "ERROR: DATABASE_URL does not point into $E2E_TMP; refusing to run."; exit 1 ;;
esac

echo "[api-fuzz] throwaway backend :$BE_PORT, db $E2E_TMP/e2e.db"
# The demo seed, into the database DATABASE_URL names, checked once more before it is written.
# The seed's account has the demo's short password, which /auth/setup refuses; it gets a random one.
(cd backend && uv run --no-sync python - "$E2E_TMP" >"$E2E_TMP/seed.log" 2>&1) <<'PY' \
  || { echo "ERROR: the demo seed failed:"; tail -30 "$E2E_TMP/seed.log"; exit 1; }
import asyncio
import secrets
import sys
from pathlib import Path

from sqlalchemy import update

from app.core import security
from app.core.config import get_settings
from app.core.database import AsyncSessionLocal
from app.models.auth import AuthUser
from scripts.seed_demo_db import seed_demo_db

url = get_settings().DATABASE_URL
if f"///{sys.argv[1]}/" not in url:
    raise SystemExit("DATABASE_URL is not the throwaway database; refusing to seed.")


async def main() -> None:
    await seed_demo_db(url)
    password = secrets.token_urlsafe(24)
    async with AsyncSessionLocal() as session:
        await session.execute(update(AuthUser).values(password_hash=security.hash_password(password)))
        await session.commit()
    secret = Path(sys.argv[1]) / "password"
    secret.write_text(password, encoding="utf-8")
    secret.chmod(0o600)


asyncio.run(main())
PY
# And what the service runs before every start (install.sh, the unit): migrations, the places
# fixture and the curated merchant list. Without it the backend loads both itself 30 and 45 s
# after starting, holds the write lock for most of a minute, and a request waiting on it answers
# 500 "database is locked" after the 15 s busy timeout: a finding about the first start, not about
# the operation that met it.
(cd backend && uv run --no-sync python -m scripts.init_db >>"$E2E_TMP/seed.log" 2>&1) \
  || { echo "ERROR: scripts.init_db failed:"; tail -30 "$E2E_TMP/seed.log"; exit 1; }

HOST_SHIM="$E2E_TMP/host-shim"
HOST_REFUSALS="$E2E_TMP/host-refusals.log"
bash scripts/e2e_host_shim.sh install "$HOST_SHIM" "$HOST_REFUSALS"
PATH="$HOST_SHIM:$PATH"

(cd backend && exec uv run --no-sync uvicorn app.main:app --host 127.0.0.1 --port "$BE_PORT") \
  >"$E2E_TMP/backend.log" 2>&1 &
BE_PID=$!
for _ in $(seq 1 60); do
  curl -sf "http://127.0.0.1:$BE_PORT/api/v1/auth/status" >/dev/null 2>&1 && break
  sleep 1
done
if ! curl -sf "http://127.0.0.1:$BE_PORT/api/v1/auth/status" >/dev/null 2>&1; then
  echo "ERROR: the throwaway backend never became healthy. Last 30 log lines:"
  tail -30 "$E2E_TMP/backend.log"
  exit 1
fi
if ! bash scripts/e2e_host_shim.sh in-front "$HOST_SHIM" "$BE_PORT"; then
  echo "ERROR: the host shim is not in front of every process of the backend (the line above)."
  exit 1
fi
echo "[api-fuzz] host shim in front of the backend's PATH ✓"

SETUP_STATE="$(curl -sf "http://127.0.0.1:$BE_PORT/api/v1/auth/status" \
  | python3 -c 'import json,sys; print(json.load(sys.stdin).get("setup_complete"))')"
if [[ "$SETUP_STATE" != "False" ]]; then
  echo "ERROR: the backend on :$BE_PORT reports setup_complete=$SETUP_STATE — expected False."
  echo "       A fresh throwaway DB is never set up, so this is NOT our temp database. Refusing to run."
  exit 1
fi
echo "[api-fuzz] backend healthy and un-provisioned ✓"

# 2FA for the seeded account, the way frontend/e2e/global-setup.ts sets up its own: setup (the
# account exists, so with its password), then the first TOTP code, whose answer carries the
# session cookie. The CSRF token the writes need comes from /auth/me.
AUTH_FILE="$E2E_TMP/auth"
(cd backend && uv run --no-sync python - "http://127.0.0.1:$BE_PORT/api/v1" "$E2E_TMP") <<'PY'
import sys
from pathlib import Path

import httpx
import pyotp

base, tmp = sys.argv[1], Path(sys.argv[2])
password = (tmp / "password").read_text(encoding="utf-8")
out = tmp / "auth"
with httpx.Client(base_url=base, timeout=30) as client:
    setup = client.post("/auth/setup", json={"username": "fuzz", "password": password})
    setup.raise_for_status()
    code = pyotp.TOTP(setup.json()["secret"]).now()
    confirm = client.post(
        "/auth/setup/confirm", json={"username": "fuzz", "password": password, "code": code}
    )
    confirm.raise_for_status()
    (tmp / "recovery").write_text("\n".join(confirm.json()["recovery_codes"]), encoding="utf-8")
    me = client.get("/auth/me")
    me.raise_for_status()
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(f"{client.cookies['balance_session']}\n{me.json()['csrf_token']}\n")
PY
{ read -r API_FUZZ_SESSION; read -r API_FUZZ_CSRF; } < "$AUTH_FILE"
export API_FUZZ_SESSION API_FUZZ_CSRF
echo "[api-fuzz] demo data seeded, account set up with 2FA ✓"

mkdir -p "$REPORT_DIR"
REPORT_JSON="$REPORT_DIR/api-fuzz.json"
rm -f "$REPORT_JSON"
MODE_ARGS=(--phases examples,fuzzing,stateful --seed 1752)
[[ "$METER" -eq 1 ]] && MODE_ARGS=()
ST_RC=0
# From the temp tree: Schemathesis and Hypothesis keep their caches in the working directory.
# Four workers, as on the CI runner. A 60 s request timeout: the health check and the online
# backup take ten seconds and more when four workers share the backend, and Schemathesis's
# default of ten turned a slow answer into an error.
(cd "$E2E_TMP" && "$ROOT_DIR/backend/.venv/bin/st" --config-file "$CONFIG" run \
  "http://127.0.0.1:$BE_PORT/api/openapi.json" \
  --checks not_a_server_error --max-examples 5 --workers 4 --request-timeout 60 \
  --baseline "$BASELINE" \
  --report json,junit --report-json-path "$REPORT_JSON" --report-dir "$REPORT_DIR" \
  --no-color "${MODE_ARGS[@]}" "${ST_ARGS[@]}") || ST_RC=$?

RC=$ST_RC
if [[ "$METER" -eq 1 ]]; then
  # A new 5xx is red; everything else is in the report.
  RC=0
  python3 - "$REPORT_JSON" <<'PY' || RC=1
import json
import sys

report = json.load(open(sys.argv[1], encoding="utf-8"))
if not report.get("complete"):
    raise SystemExit("[api-fuzz] the run did not complete")
new_5xx = [group for group in report["failures"] if group["type"] == "ServerError"]
for group in report["failures"]:
    print(f"[api-fuzz] {group['title']}: {group['count']} in {len(group['operations'])} operation(s)")
for group in report["errors"]:
    print(f"[api-fuzz] error: {group['title']}: {group['count']}")
if new_5xx:
    for group in new_5xx:
        print("[api-fuzz] NEW 5xx in: " + ", ".join(group["operations"]))
    raise SystemExit(1)
print("[api-fuzz] no new 5xx; the other findings are a list in the report, not a gate")
PY
fi

# The session the run was authenticated with must still be alive.
ME_STATUS="$(curl -s -o /dev/null -w '%{http_code}' -H "Cookie: balance_session=$API_FUZZ_SESSION" \
  "http://127.0.0.1:$BE_PORT/api/v1/auth/me" || true)"
if [[ "$ME_STATUS" != "200" ]]; then
  echo "ERROR: after the run /auth/me answers $ME_STATUS: an operation ended the run's own session,"
  echo "       and every operation after it was tested unauthenticated. Leave that operation out in"
  echo "       backend/tests/api_fuzz/schemathesis.toml, with its reason."
  RC=1
fi

# The left-out operations, last (the header says why). The configuration they run with is the one
# above without the lines that leave them out; the login is the account's own, with a recovery
# code, and waits out the login rate limit the run above may have used up and the account lock a
# left-out pass before it may have set. The check is the gate's
# own, in the meter too: a 5xx the baseline does not list is red, nothing else is.
if printf '%s\n' "${ST_ARGS[@]+"${ST_ARGS[@]}"}" | grep -qE '^--(include|exclude)'; then
  echo "[api-fuzz] the left-out operations: NOT RUN — a filter on the command line narrows this run"
else
  LEFT_OUT_CONFIG="$E2E_TMP/left-out.toml"
  mapfile -t LEFT_OUT < <(python3 - "$CONFIG" "$LEFT_OUT_CONFIG" <<'PY'
import re
import sys
import tomllib

text = open(sys.argv[1], encoding="utf-8").read()
left = [entry["include-name"] for entry in tomllib.loads(text)["operations"] if entry.get("enabled") is False]
block = re.compile(r'^\[\[operations\]\]\ninclude-name = "[^"]+"\nenabled = false\n', re.MULTILINE)
if len(block.findall(text)) != len(left):
    raise SystemExit("the left-out operations are not written the way this pass reads them")
open(sys.argv[2], "w", encoding="utf-8").write(block.sub("", text))
left.sort(key=lambda name: "/api/v1/system/" in name)  # the database and the .env, last
print("\n".join(left))
PY
  )
  [[ ${#LEFT_OUT[@]} -gt 0 ]] || { echo "ERROR: no left-out operation read from $CONFIG"; RC=1; }
  for op in "${LEFT_OUT[@]}"; do
    (cd backend && uv run --no-sync python - "http://127.0.0.1:$BE_PORT/api/v1" "$E2E_TMP") <<'PY' \
      || { echo "ERROR: no session for the left-out operation $op"; RC=1; continue; }
import sys
import time
from pathlib import Path

import httpx

base, tmp = sys.argv[1], Path(sys.argv[2])
codes = (tmp / "recovery").read_text(encoding="utf-8").split()
(tmp / "recovery").write_text("\n".join(codes[1:]), encoding="utf-8")
with httpx.Client(base_url=base, timeout=30) as client:

    def post(path: str, body: dict) -> httpx.Response:
        for _ in range(13):
            answer = client.post(path, json=body)
            if answer.status_code not in (423, 429):
                return answer
            time.sleep(10)
        return answer

    step = post("/auth/login", {"username": "fuzz", "password": (tmp / "password").read_text(encoding="utf-8")})
    step.raise_for_status()
    post("/auth/login/totp", {"challenge": step.json()["challenge"], "recovery_code": codes[0]}).raise_for_status()
    me = client.get("/auth/me")
    me.raise_for_status()
    (tmp / "auth").write_text(f"{client.cookies['balance_session']}\n{me.json()['csrf_token']}\n", encoding="utf-8")
PY
    { read -r API_FUZZ_SESSION; read -r API_FUZZ_CSRF; } < "$AUTH_FILE"
    export API_FUZZ_SESSION API_FUZZ_CSRF
    echo "[api-fuzz] left out of the run, fuzzed last in a session of its own: $op"
    (cd "$E2E_TMP" && "$ROOT_DIR/backend/.venv/bin/st" --config-file "$LEFT_OUT_CONFIG" run \
      "http://127.0.0.1:$BE_PORT/api/openapi.json" --include-name "$op" \
      --checks not_a_server_error --max-examples 5 --workers 1 --request-timeout 60 \
      --baseline "$BASELINE" --no-color "${MODE_ARGS[@]+"${MODE_ARGS[@]}"}") || RC=1
  done
fi
bash scripts/e2e_host_shim.sh check "$HOST_REFUSALS" || RC=1
# Beside the report: a 5xx is diagnosed from the backend's own traceback.
cp "$E2E_TMP/backend.log" "$REPORT_DIR/backend.log"
exit "$RC"
