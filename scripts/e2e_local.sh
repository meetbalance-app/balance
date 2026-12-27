#!/usr/bin/env bash
# Playwright E2E against an ISOLATED stack — the local mirror of ci.yml's
# "Playwright E2E (auth/2FA, consent, export)" job, which until now had no local stage at all
# (release_preflight.sh said so in its header: the suite ran only on GitHub).
#
# WHY THIS SCRIPT EXISTS INSTEAD OF A BARE `npx playwright test`
# ------------------------------------------------------------------
# playwright.config.ts defaults `baseURL` to http://localhost:3000 with
# `webServer.reuseExistingServer: true`, and e2e/global-setup.ts PROVISIONS the single account
# (with mandatory TOTP) on whatever backend it reaches. On this box :3000 is the LIVE frontend in
# front of the LIVE database, so a bare run would create an operator account and 2FA secret in the
# real installation. Every choice below exists to make that impossible:
#
#   * a throwaway DB in a temp dir, deleted on exit;
#   * two EPHEMERAL ports, so :3000/:8000 (live) and :3010/:8010 (design scratch) are never touched;
#   * DATABASE_URL/SECRET_KEY passed as ENV VARS — pydantic-settings ranks environment above the
#     dotenv file, so backend/.env is still read for everything else but its DB is overridden and
#     the file itself is never written BY THIS SCRIPT (CI writes a .env; here that would clobber
#     live config). Read that as the narrow claim it is: the BACKEND can still write `backend/.env`
#     on its own — `auto_generate_vapid_keys()` did exactly that once (see the push block below),
#     the certificate relocation does it 150s after start, and `PATCH /system/settings` does it for
#     any key the database does not manage. Blanking a secret here is therefore not free: an empty
#     value can read to the backend as "unconfigured", and an unconfigured install is one it tries
#     to CONFIGURE. Switch the feature off as well as the key;
#   * CI=1 so playwright's `webServer` block is inert (we start the stack ourselves) and can never
#     fall back to reusing the live server on :3000;
#   * a REFUSAL, before any provisioning, if the backend we reached is already set up — that means
#     we are pointed at a real database and must not continue.
#
# Serves the production build the gate already made (frontend/.next-preflight) rather than building
# again, so this costs a stack start, not a second Next build.
#
# Standalone use (outside the gate): build first, then point NEXT_DIST_DIR at that build —
#   cd frontend && npm run build && cd .. && NEXT_DIST_DIR=.next bash scripts/e2e_local.sh
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

DIST_DIR="${NEXT_DIST_DIR:-.next-preflight}"
if [[ ! -d "frontend/$DIST_DIR" ]]; then
  echo "ERROR: no frontend build at frontend/$DIST_DIR — nothing to serve."
  echo "       The gate builds it; standalone, build first:"
  echo "         cd frontend && npm run build && cd .. && NEXT_DIST_DIR=.next bash scripts/e2e_local.sh"
  exit 1
fi

free_port() {
  python3 -c 'import socket
s = socket.socket()
s.bind(("127.0.0.1", 0))
print(s.getsockname()[1])
s.close()'
}

E2E_TMP="$(mktemp -d -t balance-e2e-XXXXXX)"
BE_PORT="$(free_port)"
FE_PORT="$(free_port)"
MOCK_PORT="$(free_port)"
BE_PID=""
FE_PID=""
PROOF_PID=""
MOCK_PID=""

# Kill ONLY the children we started (never a stray `pkill uvicorn` — the live services run
# under the same user), then remove the temp tree.
#
# THE LOGS GO WITH IT UNLESS ASKED FOR (#2138): `E2E_KEEP_LOGS=<dir>` copies the stack's logs there
# first — the backend's, the frontend's, the proof instance's and the host shim's — so a failed
# attempt's trace can be read beside what the stack was doing at that second. Copied after the
# children are gone, so each log is complete, and readable by this user only, as the temp tree was:
# the backend reads a copy of `backend/.env` for every setting not exported here.
cleanup() {
  local rc=$?
  [[ -n "$FE_PID" ]] && kill "$FE_PID" 2>/dev/null || true
  [[ -n "$BE_PID" ]] && kill "$BE_PID" 2>/dev/null || true
  [[ -n "$PROOF_PID" ]] && kill "$PROOF_PID" 2>/dev/null || true
  [[ -n "$MOCK_PID" ]] && kill "$MOCK_PID" 2>/dev/null || true
  [[ -n "$FE_PID" ]] && wait "$FE_PID" 2>/dev/null || true
  [[ -n "$BE_PID" ]] && wait "$BE_PID" 2>/dev/null || true
  [[ -n "$PROOF_PID" ]] && wait "$PROOF_PID" 2>/dev/null || true
  [[ -n "$MOCK_PID" ]] && wait "$MOCK_PID" 2>/dev/null || true
  if [[ -n "${E2E_KEEP_LOGS:-}" ]]; then
    (umask 077 && mkdir -p "$E2E_KEEP_LOGS" && cp "$E2E_TMP"/*.log "$E2E_KEEP_LOGS"/) 2>/dev/null || true
  fi
  rm -rf "$E2E_TMP"
  return $rc
}
trap cleanup EXIT INT TERM

# scripts/api_fuzz.sh (#1752) evaluates every `export NAME=value` line below, with its own E2E_TMP
# and FE_PORT, so its throwaway backend is isolated the way this one is. Keep each on one line.

# THE .ENV FILE IS A COPY, AND BOTH PROCESSES READ THE COPY. Until 14 September 2026 the backend
# here read the real backend/.env for everything the exports below do not override — and would
# have WRITTEN it too: `PUT /system/config` rewrites the file `ENV_FILE` names, and as root would
# have left root-owned copies in the real data/env-backups/. So no spec ever wrote the config
# path, and the whole path went unmeasured. `BALANCE_ENV_FILE` (core/config.py::env_file_path)
# points every reader and writer — the settings model, the system endpoints, the frontend proxy's
# trust list — at this copy; its backup ring lands beside it, in the temp dir. The one line that
# is STRIPPED is TRUSTED_PROXY_IPS, in every spelling the app reads (`export`, any case, blanks
# around `=`, #2241): the proxy reads it from this file, and the suite models every
# request as a LAN visitor (see the frontend line below), which a box that has set the line would
# otherwise override. `proxy-trust.spec.ts` writes it during the run, on purpose.
export BALANCE_ENV_FILE="$E2E_TMP/.env"
if [[ -f backend/.env ]]; then
  # A UTF-8 BOM before the first line is not part of its name to python-dotenv: dropped first (#2264).
  LC_ALL=C sed '1s/^\xEF\xBB\xBF//' backend/.env |
    grep -viE "^[[:space:]]*(export[[:space:]]+)?'?TRUSTED_PROXY_IPS'?[[:space:]]*=" > "$BALANCE_ENV_FILE" || true
else
  : > "$BALANCE_ENV_FILE"
fi
chmod 600 "$BALANCE_ENV_FILE"
# AND THE TWO DIRECTORIES THE BACKEND WRITES FROM SETTINGS. Measured 14 September 2026: two PDFs from
# an E2E run, owned by the user who ran it, in the REAL backend/data/report_archives/ — the harness
# moved the database and not the archive. Both go into the temp tree with everything else.
export REPORT_ARCHIVE_DIR="$E2E_TMP/report_archives"
export REPORT_SHARE_MOCK_DIR="$E2E_TMP/report_share_mock"
# AND THE DATA DIRECTORY ITSELF, of which those two were a piece (#1380). What the backend writes
# without a setting naming it resolves through `core/config.py::data_dir()`: the log in
# `data/logs/balance.jsonl`, receipts under `data/attachments/`, the update status. Without this
# line the sandbox backend wrote its log into the LIVE data tree, and a receipt a spec uploaded
# would have landed there too. The two path settings not named above are named here, because the
# `.env` copy pins them: `.env.example` writes `./data/…`, which the backend resolves against its
# working directory, the live `backend/`, and a pinned value outranks the data directory. The
# session file is the sharpest of them: the startup bootstrap RENAMES the file it imports, and a
# throwaway database is always empty enough to import it. `scripts/check_e2e_isolation.py` derives
# the list from config.py.
export BALANCE_DATA_DIR="$E2E_TMP/data"
export ENABLE_BANKING_CERT_PATH="$E2E_TMP/data/certs/balance.pem"
export ENABLE_BANKING_SESSION_FILE="$E2E_TMP/data/eb_session.json"
# The isolated backend environment. DATABASE_URL points into the temp dir; SECRET_KEY is random
# per run and long enough to clear the placeholder/entropy validator in core/config.py.
export DATABASE_URL="sqlite+aiosqlite:///${E2E_TMP}/e2e.db"
export SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
# ONE MACHINE TOKEN FOR BOTH CHILDREN. The backend gates /reports/render-sessions/{id} on it
# (require_api_token) and the /render/report-template/[sessionId] page sends it as bearer. Without
# this the sandbox backend ran on the LIVE token from backend/.env and the sandbox frontend had
# none, so the template render page was refused with 401 — measured 13 September (#148 row 105).
export API_TOKEN="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
export ENABLE_BANKING_APP_ID="local-e2e-dummy"
export ENVIRONMENT="development"
# DEBUG OFF — and this one word is why the full gate could not go green on a 20-core box (#1003).
# It does two things at once: the root logger goes to DEBUG (core/logging.py) and the engine gets
# `echo=` (core/database.py). Measured 12 September 2026, six runs on 9c8f1fb6, same build, same 4
# workers, the two arms differing in this line and nothing else:
#
#                 suite       wall clock   every request p50   backend log
#   DEBUG=true    red 3/3     ~3.0 min     3.0-4.5 s           ~260,000 lines (60 MB)
#   DEBUG=false   green 3/3   ~20 s        0.2 s               ~900 lines
#
# 1,150 log lines a second, written on the event loop and each passing the redaction filter's
# regexes, pinned ONE core while nineteen sat idle — so every request queued behind it, including
# `/api/v1/system/version`, which is an lru_cached string and took 12.3 s. Every failure was a
# timeout waiting for content that never arrived, which is what a queue looks like from a browser,
# and the failing set moved between runs because a queue has no favourites. The remedies the issue
# first suggested — fewer workers, longer timeouts — both treat that symptom.
# E2E_DEBUG=1 puts it back for the run where a failure genuinely needs the SQL.
export DEBUG="${E2E_DEBUG:-false}"
# AND THE TWO HOST-WIDE SINGLETONS THIS STACK MUST NOT TOUCH. Both default to the values in
# backend/.env, which this script deliberately still reads for everything else — and on a box
# where the real service is running, `LANDING_PAGE=true` is enough to take it down: a backend
# that starts with it set runs `kill -9` on whatever holds :3100 (app/main.py, the kill-stale
# that exists so an unclean restart does not hit "address in use") and spawns its own landing
# server there. The throwaway stack then terminates that child on the way out, and the box is
# left with no landing page at all. Measured 30 Aug 2026: every full gate run killed the live
# :3100, and it looked like the landing build was at fault rather than the E2E backend.
# Since #1596 a start stops only the landing its own data directory recorded, but this stack's
# landing would still ask for the live one's port.
# `DEMO_INSTANCE` is the same shape one port down (:8100 and :8101, plus the demo frontend on :3001).
# No spec touches either, so switching them off costs the suite nothing.
export LANDING_PAGE="false"
export DEMO_INSTANCE="false"
# AND THE PAIR THAT MADE A WHOLE FEATURE UNTESTABLE. `WEBAUTHN_RP_ID` and `WEBAUTHN_ORIGIN` in
# backend/.env name the PRODUCTION domain, and this stack reads that file for everything it does
# not override. Measured on 7 September 2026 by reading the ceremony's own traffic:
#
#   * with RP_ID from the dotenv, `/webauthn/register/options` answered `rp.id = <production host>`
#     while the browser sat on the local stack, and `navigator.credentials.create()` refused —
#     correctly, and before any request reached the server;
#   * with RP_ID fixed but ORIGIN still from the dotenv, the browser DID create a credential and
#     `/webauthn/register/verify` returned 400: py_webauthn checks the assertion against the origin
#     recorded with the challenge, and that origin was the production one.
#
# BOTH EMPTIED, SINCE #1116 — and until then one had to be stated, which was measured rather than
# chosen: the frontend proxied /api with the Host rewritten to the backend's own
# (127.0.0.1:<backend port>), so `_request_rp_id` answered `127.0.0.1` — not a registrable domain,
# and the browser refused before a request was ever made. The proxy now forwards the Host it was
# GIVEN as `X-Forwarded-Host` (frontend/lib/proxy-headers.mjs), so the backend derives `localhost`
# from the address Playwright browses, and the suite exercises that derivation — `passkey.spec.ts`
# registers a real credential against it. The ORIGIN was never stated: emptied, `_request_origin`
# builds it from the RP ID's host and takes only the port, and on a loopback name the scheme, from
# the browser's `Origin` header (#2020), so the ephemeral port needs nothing here to know it. An
# empty env var still ranks above the dotenv, which is what lets a setting be un-set rather than
# merely re-set.
#
# `localhost` rather than 127.0.0.1 in PLAYWRIGHT_BASE_URL below belongs to the same fact: a WebAuthn
# RP ID must be a registrable domain or `localhost`, and an IP address is neither.
export WEBAUTHN_RP_ID=""
export WEBAUTHN_ORIGIN=""
# AND THE RENDERER, which is #503's own subject and the isolation hole with the longest reach.
# `_resolve_render_url()` falls back to `http://127.0.0.1:3000/render/report-pdf` — the LIVE
# frontend on this box — when `REPORT_PDF_RENDER_URL` is unset. So a sandbox backend asked for a
# PDF drives a browser against the live app; and `/render/report-template` resolves its OWN backend
# from that frontend's environment, which is the live backend, holding a session id that only
# exists in the throwaway database. The refusal at the top of this script — abort rather than
# provision a real installation — is careful about exactly this, and one unoverridden fallback
# reached around it.
# This export covers the backend→frontend hop of BOTH renderers: `_resolve_template_render_url()`
# derives its origin from this one. The template route then has a hop of its own — its Chromium
# opens the render page on the frontend it names in RENDER_SELF_ORIGIN, whose default is the live
# :3000 — and that one is closed inline on the frontend invocation below, with the shared
# API_TOKEN above. Stated inline rather than exported: it is not a backend setting.
export REPORT_PDF_RENDER_URL="http://127.0.0.1:$FE_PORT/render/report-pdf"

# AND EVERY OTHER WAY OUT OF THE BOX, blanked rather than pointed somewhere — #503's second half.
# The renderer above was the one that reached another SERVICE; these are the ones that reach the
# INTERNET, and the harness inherits them from backend/.env for the same reason it inherited that:
# this script overrides what it names and reads the rest. A suite that provisions accounts and
# fires endpoints should not be one bad assertion away from a real mail, a real push, a real
# payment or a real LLM call billed to the operator's key.
#
# THE WHOLE SET IS BLANKED, including the ones that happen to be empty on this box today. That is
# the point: isolation has to be a property of the harness, not of one machine's .env. A key added
# to .env tomorrow is covered without this file learning its name — which is the failure mode that
# left the renderer unguarded for a month.
#
# `TRUSTED_PROXY_IPS` is deliberately NOT here despite sitting in the issue's table: it is INBOUND
# (client_ip.py, and the login lockout reads it), so blanking it would change what the suite
# measures rather than what it can reach. The FRONTEND process gets it blank, on its own line
# below, for the opposite reason: there it names the upstream proxies, and this stack has none.
# THE BASE URL, not only the redirect. #503's own table listed seventeen outbound settings and
# sixteen were blanked — this one was missed, and `install.sh` copies it into every fresh install's
# .env from .env.example, so the harness inherited the real https://api.enablebanking.com. Blank,
# not a stub host: an empty base makes the client build an unusable URL and fail at the first call,
# which is louder than a request that leaves the box and times out. It carries no validator, so the
# backend still starts. Blank is what `api_fuzz.sh` reads from these lines; this stack points both
# at the mock bank further down, once it listens (#1949).
export ENABLE_BANKING_BASE_URL=""
export ENABLE_BANKING_REDIRECT_URL=""
export ASSISTANT_API_KEY=""
export ASSISTANT_API_KEY_ANTHROPIC=""
export ASSISTANT_API_KEY_OPENAI=""
export ASSISTANT_OLLAMA_URL=""
export SMTP_HOST=""
export SMTP_USER=""
export SMTP_PASS=""
export SMTP_FROM=""
# PUSH OFF, NOT MERELY KEY-LESS — and this line is the whole reason the four blanks below are
# safe. `PUSH_NOTIFICATIONS_ENABLED` defaults to TRUE and nothing here used to set it, so with the
# keys blanked the backend read "push is on, no key configured" and called
# `auto_generate_vapid_keys()`. That function does not generate into memory: it REWRITES
# `backend/.env` — the live one — replacing the operator's three VAPID values in place. Measured on
# 7 September 2026: one preflight run destroyed the real keypair, and the five rows in
# `push_subscriptions` were bound to the key it replaced. Blank a secret and you can hand its owner
# a fresh one; turn the feature off and there is nothing to generate.
export PUSH_NOTIFICATIONS_ENABLED="false"
# The other two features that default to ON. Same rule, different damage: auto-backup writes into
# the LIVE data tree (its directory is anchored on BASE_DIR, not on the throwaway DB's temp dir),
# and mail alerts would try to leave the box. `scripts/check_e2e_isolation.py` derives this list
# from config.py, so a fourth default-on feature cannot be added without this file being told.
export AUTO_BACKUP_ENABLED="false"
export ALERT_EMAIL_ENABLED="false"
export VAPID_PRIVATE_PEM_B64=""
export VAPID_PUBLIC_PEM_B64=""
export VAPID_APPLICATION_SERVER_KEY=""
export VAPID_SUBJECT=""
export ETHERSCAN_API_KEY=""
export FOUNDING_REDIRECT_BASE=""

echo "[e2e] isolated stack — backend :$BE_PORT, frontend :$FE_PORT, db $E2E_TMP/e2e.db"

# THE DATABASE AN INSTALLATION STARTS ON, NOT A BARE MIGRATION (#2138). `install.sh` and the unit run
# `scripts.init_db` before the backend: the migrations, then the places list (213,071 names for 31
# countries) and the curated list. A bare `alembic upgrade head` left both to the backend's own start
# jobs, at 30 and 45 s, so they ran INSIDE the suite: measured on 6 October 2026, 09:08:41-09:12:11,
# `/auth/me` answered in 10-20 s, `/system/version` in 19 s, and every one of the nine attempts that
# started in that window failed. Here they run first (about 100 s on this box), and the start jobs
# find nothing left to load.
echo "[e2e] migrating the throwaway database and loading the merchant lists (scripts.init_db)"
if ! (cd backend && uv run --frozen python -m scripts.init_db) >"$E2E_TMP/init-db.log" 2>&1; then
  echo "ERROR: scripts.init_db failed on the throwaway database. Last 30 log lines:"
  tail -30 "$E2E_TMP/init-db.log"
  exit 1
fi

# THE BANK IS A MOCK ON LOOPBACK (#1949). `scripts/e2e_mock_bank.py` answers the Enable Banking
# endpoints with fixed answers, and `enable-banking-roundtrip.spec.ts` links it, comes back on the
# callback and syncs it. Only the client's base URL moves: the client still signs every call with
# the key in ENABLE_BANKING_CERT_PATH, a throwaway one made here, and the mock checks each signature
# against it. The redirect address is this stack's own callback, under the name the browser uses,
# so the session cookie goes with it. Set here rather than on the export lines above, which
# `api_fuzz.sh` evaluates without a mock bank.
mkdir -p "$(dirname "$ENABLE_BANKING_CERT_PATH")"
(umask 077 && openssl genrsa -out "$ENABLE_BANKING_CERT_PATH" 2048 2>/dev/null)
(cd backend && uv run --frozen python ../scripts/e2e_mock_bank.py --port "$MOCK_PORT" \
  --key "$ENABLE_BANKING_CERT_PATH" --app-id "$ENABLE_BANKING_APP_ID") >"$E2E_TMP/mock-bank.log" 2>&1 &
MOCK_PID=$!
for _ in $(seq 1 30); do
  curl -sf "http://127.0.0.1:$MOCK_PORT/health" >/dev/null 2>&1 && break
  sleep 1
done
if ! curl -sf "http://127.0.0.1:$MOCK_PORT/health" >/dev/null 2>&1; then
  echo "ERROR: the mock bank on :$MOCK_PORT never answered. Last 30 log lines:"
  tail -30 "$E2E_TMP/mock-bank.log"
  exit 1
fi
ENABLE_BANKING_BASE_URL="http://127.0.0.1:$MOCK_PORT"
ENABLE_BANKING_REDIRECT_URL="http://localhost:$FE_PORT/api/v1/sync/callback"
echo "[e2e] mock bank on :$MOCK_PORT ✓"

# THE HOST SHIM, FIRST IN THE BACKEND'S PATH. This backend runs the real handlers with the
# default settings: `POST /system/restart` is `sudo -n /bin/systemctl restart balance.service` —
# the LIVE unit, by its fixed name — and `POST /system/update/apply` is `systemd-run …
# apply_update.sh`. A spec that clicks Restart backend in Settings would restart the live service,
# and nobody writing that spec would know (measured one layer down on 14 September 2026, when a
# pytest test did exactly that). scripts/e2e_host_shim.sh puts refusing executables named sudo,
# systemd-run, systemctl (readers pass through) and their kin in front of everything this backend
# can find; every refusal is one line in $HOST_REFUSALS, and `check` below turns those lines into
# a red run with the command in the banner. Proved in front of the backend on EVERY run, further
# down, before a single spec starts.
HOST_SHIM="$E2E_TMP/host-shim"
HOST_REFUSALS="$E2E_TMP/host-refusals.log"
bash scripts/e2e_host_shim.sh install "$HOST_SHIM" "$HOST_REFUSALS"
PATH="$HOST_SHIM:$PATH"  # already exported; the backend below inherits it (proved from /proc)

# One way to start a backend, used twice: once for the proof instance below, once for the real
# one. Same command, same environment, same PATH — that sameness is what the proof rests on.
start_backend() {  # $1 port, $2 log — sets STARTED_PID
  (cd backend && uv run --frozen uvicorn app.main:app --host 127.0.0.1 --port "$1") >"$2" 2>&1 &
  STARTED_PID=$!
  for _ in $(seq 1 45); do
    curl -sf "http://127.0.0.1:$1/api/v1/auth/status" >/dev/null 2>&1 && return 0
    sleep 1
  done
  echo "ERROR: the isolated backend on :$1 never became healthy. Last 30 log lines:"
  tail -30 "$2"
  return 1
}

# THE SHIM IS PROVED IN FRONT OF A BACKEND THIS HARNESS STARTS, NOT ASSUMED — on a proof instance
# of its own, on its own port, killed before the real one starts. Two steps, in this order,
# because the second is only safe once the first has held: (1) in the PATH each backend PROCESS
# carries, `uv run` and the python under it, no directory ahead of the shim holds a name the shim
# holds — read from /proc, not from this shell (`e2e_host_shim.sh in-front`, #2165); (2) the two
# routes that act on the host are called, with the machine token, and the shim must have recorded
# both refusals. Without (1), (2) would be the very restart this guards against. Its own instance
# because both routes are rate-limited (30 s, 5 min) and a spec pressing the same button seconds
# later would meet a 429 instead of the shim — measured on 14 September 2026, the first probe
# spec got exactly that. The log is emptied afterwards, so what `check` reads after the suite is
# what the SPECS asked for. What this catches that the shim alone cannot: a handler that stops
# resolving `sudo` or `systemd-run` through PATH, which would walk past the shim in silence.
PROOF_PORT="$(free_port)"
echo "[e2e] starting the shim proof instance on :$PROOF_PORT"
start_backend "$PROOF_PORT" "$E2E_TMP/backend-proof.log" || exit 1
PROOF_PID="$STARTED_PID"
if ! bash scripts/e2e_host_shim.sh in-front "$HOST_SHIM" "$PROOF_PORT"; then
  echo "ERROR: the host shim is not in front of every process of the backend (the line above)."
  echo "       Refusing to run: a spec that clicks Restart backend would restart the live service."
  exit 1
fi
for route in restart update/apply; do
  curl -s -o /dev/null -X POST -H "Authorization: Bearer $API_TOKEN" \
    "http://127.0.0.1:$PROOF_PORT/api/v1/system/$route" || true
done
for _ in $(seq 1 50); do
  grep -q '^REFUSED sudo ' "$HOST_REFUSALS" && grep -q '^REFUSED systemd-run ' "$HOST_REFUSALS" && break
  sleep 0.2
done
if ! grep -q '^REFUSED sudo -n /bin/systemctl restart balance.service' "$HOST_REFUSALS" \
   || ! grep -q '^REFUSED systemd-run .*apply_update.sh' "$HOST_REFUSALS"; then
  echo "ERROR: the host shim did not answer the backend's restart and update calls. Recorded:"
  sed 's/^/       /' "$HOST_REFUSALS"
  echo "       Refusing to run: the isolated stack could act on this machine."
  exit 1
fi
echo "[e2e] host shim in front of the backend ✓ — restart and update refused, nothing reached the host"
grep -h -o -E 'Restart command failed\.|Failed to launch detached update unit \(exit=[0-9]+\)' "$E2E_TMP/backend-proof.log" \
  | sort -u | sed 's/^/[e2e]   the handler logged: /' || true
kill "$PROOF_PID" 2>/dev/null || true
wait "$PROOF_PID" 2>/dev/null || true
PROOF_PID=""
: > "$HOST_REFUSALS"

echo "[e2e] starting backend"
start_backend "$BE_PORT" "$E2E_TMP/backend.log" || exit 1
BE_PID="$STARTED_PID"

# THE SAFETY ASSERTION. global-setup.ts calls /auth/setup on an un-provisioned backend; if the
# backend we reached is ALREADY set up, our DATABASE_URL override did not take effect and we are
# talking to a real database. Refuse rather than provision it.
# Fetched first, then read: a download piped straight into an interpreter is an unpinned download-and-run (#1756), even when the interpreter runs only this line's code.
AUTH_STATUS="$(curl -sf "http://127.0.0.1:$BE_PORT/api/v1/auth/status")"
SETUP_STATE="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1]).get("setup_complete"))' "$AUTH_STATUS")"
if [[ "$SETUP_STATE" != "False" ]]; then
  echo "ERROR: the backend on :$BE_PORT reports setup_complete=$SETUP_STATE — expected False."
  echo "       A fresh throwaway DB is never set up, so this is NOT our temp database."
  echo "       Refusing to run: global-setup would provision an account on a real installation."
  exit 1
fi
echo "[e2e] backend healthy and un-provisioned ✓"


# NODE_ENV STATED, not inherited. This serves the production build the gate already made, and until
# #563 flipped the default `node server.mjs` with nothing declared was a DEV server — so the suite
# had been exercising a dev build all along, and a dev server deletes the dist directory it is
# pointed at, which here is the gate's own. The default is now safe either way; this says it out
# loud because every other choice in this script is stated for the same reason.
echo "[e2e] starting frontend (serving $DIST_DIR)"
# TRUSTED_PROXY_IPS EMPTY ON THE FRONTEND ONLY (#1116): every request here comes from loopback, and
# the proxy's default would take that for an on-box reverse proxy and pass a forged
# X-Forwarded-Host through. Empty says nobody is upstream — every peer is a LAN visitor, which is
# what `proxy-trust.spec.ts` measures first. The backend keeps its default and trusts this proxy.
# The environment is the proxy's FALLBACK: the .env copy above carries no TRUSTED_PROXY_IPS line
# until that spec writes one through the dashboard, and from then on the proxy follows the file.
(cd frontend && NEXT_DIST_DIR="$DIST_DIR" NODE_ENV=production BACKEND_URL="http://127.0.0.1:$BE_PORT" \
  RENDER_SELF_ORIGIN="http://127.0.0.1:$FE_PORT" TRUSTED_PROXY_IPS="" \
  DASHBOARD_PORT="$FE_PORT" node server.mjs) >"$E2E_TMP/frontend.log" 2>&1 &
FE_PID=$!

for _ in $(seq 1 45); do
  curl -sf -o /dev/null "http://127.0.0.1:$FE_PORT/" && break
  sleep 1
done
if ! curl -sf -o /dev/null "http://127.0.0.1:$FE_PORT/"; then
  echo "ERROR: the isolated frontend never became healthy. Last 30 log lines:"
  tail -30 "$E2E_TMP/frontend.log"
  exit 1
fi

# A stored account from an earlier run would send global-setup down its "already set up" branch and
# make it log in against a database that no longer exists. The dir is gitignored (frontend/.gitignore).
rm -rf frontend/e2e/.auth

# ARGUMENTS GO THROUGH TO PLAYWRIGHT. With none, this is exactly what it was, which is what the
# preflight calls. With some, one spec can be re-run against the same isolated stack —
# `bash scripts/e2e_local.sh --workers=1 e2e/auth-2fa.spec.ts` — which is the difference between
# "a stage failed" and knowing whether it failed on its own or under nine parallel workers. The
# stage went red on 2 September with two failures and three flakies spread over four unrelated
# specs, all of them timeouts, and there was no way to ask the suite one question.
echo "[e2e] running the suite"
SUITE_RC=0
(cd frontend && CI=1 PLAYWRIGHT_BASE_URL="http://localhost:$FE_PORT" \
  npx playwright test --project=reconfirm --project=chromium --project=phone "$@") || SUITE_RC=$?

# A green suite that asked the stack to act on the host is a red run: the handlers swallow a
# refused restart into a log line, so this is the only place the person who wrote the spec sees it.
# The two seconds first are the handlers' own delay: the restart is dispatched 0.5 s after its 202
# from a background task, and the first probe spec's refusal landed AFTER this check had read an
# empty log — a green run over a spec that had just pressed Restart (measured 14 September 2026).
sleep 2
bash scripts/e2e_host_shim.sh check "$HOST_REFUSALS" || SUITE_RC=1
exit "$SUITE_RC"
