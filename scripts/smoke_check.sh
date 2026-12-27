#!/usr/bin/env bash
# Post-deploy smoke test — run AFTER restarting the services to confirm the new
# build actually serves traffic. Exits non-zero if the app is unhealthy, so an
# update/deploy script can roll back instead of leaving users on a broken build.
#
# Checks the backend + frontend always; the landing page (its own address) and the demo
# frontend (:3001) only when the backend's own settings say they are enabled — so a
# silently-skipped landing prerender or a landing that was never rebuilt fails the
# deploy (and triggers apply_update.sh's rollback) instead of shipping stale/broken copy.
#
# Usage: bash scripts/smoke_check.sh
# Env:   BALANCE_BACKEND_URL        (default http://127.0.0.1:8000)
#        BALANCE_FRONTEND_URL       (default http://127.0.0.1:3000)
#        BALANCE_LANDING_URL        (default http://<LANDING_HOST>:<LANDING_PORT>, loopback for 0.0.0.0)
#        BALANCE_DEMO_FRONTEND_URL  (default http://127.0.0.1:3001)
set -uo pipefail

REPO_ROOT="$(git -C "$(dirname "$0")" rev-parse --show-toplevel 2>/dev/null || (cd "$(dirname "$0")/.." && pwd))"
BACKEND="${BALANCE_BACKEND_URL:-http://127.0.0.1:8000}"
FRONTEND="${BALANCE_FRONTEND_URL:-http://127.0.0.1:3000}"
LANDING="${BALANCE_LANDING_URL:-}"  # unset: this instance's own, read below once the landing is on
DEMO="${BALANCE_DEMO_FRONTEND_URL:-http://127.0.0.1:3001}"
fail=0

# `--health`: the periodic form, for the systemd timer. Same checks, minus the PDF round-trip —
# that one launches a headless Chromium and renders a real report, which is right once after a
# deploy and wrong every fifteen minutes on a small box. Everything that decides whether the app
# is USABLE stays: the backend, the frontend, the assets the page names, and the API through the
# proxy. Not a second script and not a second alerting path — one flag on the check that already
# exists (#540).
HEALTH_MODE=0
[ "${1:-}" = "--health" ] && HEALTH_MODE=1

# `env_value FILE NAME`: THE VALUE THE APP READS FOR NAME IN FILE (#2221, #2238), by its rule
# (python-dotenv without expansion, names in any case), read as one text as it reads it: a value in
# quotes may run over lines, and what it holds is no line of its own; in double quotes `\n`, `\t`,
# `\"`, `\'`, `\\` and the other C escapes are decoded, in single quotes only `\'` and `\\`; else the
# value ends at a ` #` comment. A line it cannot parse counts for nothing. Of the spellings of NAME,
# the one whose first line comes last wins, at its own last line (N=a, n=b, N=c reads b), and a bare
# NAME without `=` unsets it. Nothing where no line names it. A
# `^NAME=` match missed an `export API_TOKEN=` line, and the PDF probe below was refused as a
# renderer that is broken. database_path.sh, apply_update.sh, smoke_check.sh and install.sh carry
# these lines alike, and backend/tests/test_env_readers_read_as_the_app.py holds each to the app's
# reading.
env_value() {
  awk -v want="$2" '
    function peek() { return col <= length(L[li]) ? substr(L[li], col, 1) : "\n" }
    function eat(re,   w) {
      w = substr(L[li], col) "\n"
      if (!match(w, re)) return 0
      tok = substr(w, 1, RLENGTH); col += RLENGTH
      if (col > length(L[li]) + 1) { li++; col = 1 }
      return 1
    }
    function quoted(q, escapes, least,   i, j, k, c) {
      i = li; j = col + 1
      while (i <= m) {
        c = j <= length(L[i]) ? substr(L[i], j, 1) : "\n"
        if (c == "\\" && escapes) j++
        else if (c == q) break
        if (++j > length(L[i]) + 1) { i++; j = 1 }
      }
      if (i > m || (i == li && j - col - 1 < least)) return 0
      if (i == li) tok = substr(L[li], col + 1, j - col - 1)
      else {
        tok = substr(L[li], col + 1) "\n"
        for (k = li + 1; k < i; k++) tok = tok L[k] "\n"
        tok = tok substr(L[i], 1, j - 1)
      }
      li = i; col = j + 1
      return 1
    }
    function unescape(v, escapes,   out, i, k) {
      out = ""
      for (i = 1; i <= length(v); i++) {
        k = (i < length(v) && substr(v, i, 1) == "\\") ? index(substr(keys, 1, escapes), substr(v, i + 1, 1)) : 0
        if (k > 0) { out = out substr(chars, k, 1); i++ } else out = out substr(v, i, 1)
      }
      return out
    }
    BEGIN { want = tolower(want); keys = "\\\047\"abfnrtv"; chars = "\\\047\"\a\b\f\n\r\t\v"; bom = "\357\273\277"; ws = "([ \t\f\v]|\302\240)" }
    {
      line = $0
      if (NR == 1 && index(line, bom) == 1) line = substr(line, length(bom) + 1)
      sub(/\r$/, "", line)
      k = split(line, part, "\r")
      if (k == 0) L[++m] = ""
      for (i = 1; i <= k; i++) L[++m] = part[i]
    }
    END {
      li = 1; col = 1
      while (li <= m) {
        while (li <= m && eat("^([ \t\f\v\n]|\302\240)+")) continue
        if (li > m) break
        eat("^(export" ws "+)?")
        key = ""; named = 0; err = 0; has = 0; value = ""
        c = peek()
        if (c == "\047") {
          if (quoted(c, 0, 1)) { key = tok; named = 1 } else err = 1
        } else if (c != "#") {
          if (eat("^[^=# \t\f\v\n]+")) {
            # The name ends at a non-breaking space too, as the app reads it: under mawk the bracket takes in its two bytes.
            cut = index(tok, "\302\240")
            if (cut) { col -= length(tok) - cut + 1; tok = substr(tok, 1, cut - 1) }
            key = tok; named = 1
          } else err = 1
        }
        if (!err) {
          eat("^" ws "*")
          if (peek() == "=") {
            eat("^=" ws "*"); has = 1; c = peek()
            if (c == "#" && length(tok) > 1) {
              # A space and then a hash after the sign: an empty value and a comment, as python-dotenv 1.2.4 reads it (#2365).
            } else if (c == "\"" || c == "\047") {
              if (quoted(c, 1, 0)) value = unescape(tok, c == "\"" ? 10 : 2); else err = 1
            } else if (c != "\n") {
              eat("^[^\n]*"); value = tok
              sub(ws "+#.*$", "", value); sub(ws "+$", "", value)
            }
          }
        }
        if (!err) eat("^(" ws "*#[^\n]*)?")
        if (err || !eat("^" ws "*\n")) { eat("^[^\n]*\n?"); continue }
        if (!named || tolower(key) != want) continue
        if (!(key in has_line)) last = key
        has_line[key] = has; got[key] = value
      }
      if (last != "" && has_line[last]) print got[last]
    }
  ' "$1" 2>/dev/null || true
}

# Wait for an HTTP endpoint to answer 200. A restart — especially the frontend, whose
# ExecStartPre can spend minutes refreshing the Playwright Chromium — can hold a port down for
# a while; a single-shot curl in that window would falsely fail (and roll back) a healthy deploy.
wait_up() { # url label [timeout-seconds=30]
  local url="$1" label="$2" t="${3:-30}" i code
  for ((i = 1; i <= t; i++)); do
    code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$url" 2>/dev/null)"
    [ "$code" = "200" ] && { echo "  ✓ $label reachable"; return 0; }
    sleep 1
  done
  echo "  ✗ $label never returned 200 (${t}s)"
  return 1
}

check() { # label url expected
  local code
  code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$2" 2>/dev/null)"
  if [ "$code" = "$3" ]; then echo "  ✓ $1 ($code)"; else echo "  ✗ $1 (got ${code:-none}, want $3)"; fail=1; fi
}

# THE PAGE ANSWERING IS NOT THE PAGE WORKING (#538). This box served HTML with no stylesheet and
# no JavaScript for two days: `/` answered 200 throughout while every `/_next/static/...` it names
# answered 400, because a `next dev` run had replaced the production build under the running
# service (#537). Every check here was green for those two days, and this is the one that would
# not have been: ask the page which files it needs, then ask for them.
#
# Two, not all of them: one stylesheet and one script is enough to catch a build that is gone, and
# a loop over forty chunks turns a smoke check into a crawl.
assets_load() { # base-url label
  local base="$1" label="$2" html assets a code n=0
  html="$(curl -s --max-time 10 "$base/" 2>/dev/null)"
  if [ -z "$html" ]; then echo "  ✗ $label served no HTML to read"; fail=1; return 1; fi
  # The first stylesheet and the first script the document itself names.
  assets="$(printf '%s' "$html" \
    | grep -oE '/_next/static/[^"]+\.(css|js)' \
    | awk '!seen[$0]++' \
    | awk '/\.css$/ && !c++ {print} /\.js$/ && !j++ {print}')"
  if [ -z "$assets" ]; then
    echo "  ✗ $label names no stylesheet or script — the page cannot be what it should be"
    fail=1
    return 1
  fi
  for a in $assets; do
    code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$base$a" 2>/dev/null)"
    if [ "$code" = "200" ]; then
      n=$((n + 1))
    else
      echo "  ✗ $label cannot serve $a (got ${code:-none}) — the page renders bare"
      fail=1
    fi
  done
  [ "$n" -gt 0 ] && echo "  ✓ $label serves the $n asset(s) its own HTML asks for"
  return 0
}

# Resolve an optional-server flag through the backend's OWN settings parser. Never regex .env:
# systemd (EnvironmentFile), Node (server.mjs) and pydantic each read truthiness differently, and
# the commented example line in .env.example would match a naive grep. Prints 1/0, or nothing if
# it cannot tell — in which case the caller skips the check rather than risk a false rollback.
setting() { # SETTING-NAME
  ( cd "$REPO_ROOT/backend" && uv run python -c \
      "from app.core.config import get_settings as g; print(1 if getattr(g(), '$1', False) else 0)" \
      2>/dev/null | tail -n1 ) || true
}

echo "[smoke] backend"
wait_up "$BACKEND/health" "backend /health" 30 || fail=1

echo "[smoke] frontend + API"
wait_up "$FRONTEND" "frontend app" 60 || fail=1
assets_load "$FRONTEND" "frontend app"
check "open auth status (via proxy)" "$FRONTEND/api/v1/auth/status" 200

# Landing page: assert each locale route serves its OWN prerendered HTML. Copy-independent on
# purpose (no marketing-string markers — those belong in the non-gating smoke_public.sh): a
# populated #root proves the prerender ran, and the per-route canonical proves the right localized
# page built and is served (a missing locale build would fall through to the root index.html).
check_landing_route() { # label path canonical-suffix
  local label="$1" path="$2" canon="$3" tmp code
  tmp="$(mktemp)"
  code="$(curl -s -o "$tmp" -w '%{http_code}' --max-time 10 "$LANDING$path" 2>/dev/null)"
  if [ "$code" != "200" ]; then echo "  ✗ $label (got ${code:-none}, want 200)"; fail=1
  elif grep -qi '<div id="root"></div>' "$tmp"; then echo "  ✗ $label — prerender did NOT run (empty #root)"; fail=1
  elif ! grep -qF "meetbalance.app$canon\"" "$tmp"; then echo "  ✗ $label — canonical not $canon (locale build missing / SPA fallback)"; fail=1
  else echo "  ✓ $label (200, prerendered, canonical $canon)"; fi
  rm -f "$tmp"
}

if [ "$(setting LANDING_PAGE)" = "1" ]; then
  # THIS INSTANCE'S ADDRESS (#1596). The landing listens on LANDING_HOST:LANDING_PORT, which a
  # second instance on the same host sets to its own; probing :3100 there measures the other
  # instance, or nothing, and rolls a healthy update back. A wildcard bind is probed on loopback.
  if [ -z "$LANDING" ]; then
    read -r landing_host landing_port <<<"$( ( cd "$REPO_ROOT/backend" && uv run python -c \
        "from app.core.config import get_settings as g; s = g(); print(s.LANDING_HOST, s.LANDING_PORT)" \
        2>/dev/null | tail -n1 ) || true)"
    case "${landing_host:-}" in
      "" | 0.0.0.0 | ::) landing_host=127.0.0.1 ;;
      *:*) landing_host="[$landing_host]" ;;
    esac
    LANDING="http://${landing_host}:${landing_port:-3100}"
  fi
  echo "[smoke] landing page ($LANDING)"
  if wait_up "$LANDING/" "landing server" 30; then
    check_landing_route "landing home  /"            "/"             "/"
    check_landing_route "landing nl    /nl/"         "/nl/"          "/nl/"
    check_landing_route "landing de    /de/"         "/de/"          "/de/"
    check_landing_route "landing fnd   /founding/"    "/founding/"    "/founding/"
    check_landing_route "landing fnd   /founding/nl/" "/founding/nl/" "/founding/nl/"
    check_landing_route "landing fnd   /founding/de/" "/founding/de/" "/founding/de/"
    # The two allowlisted public endpoints proxy to the loopback backend end-to-end.
    # An amount out of range fails validation before the handler: no row, no rate budget (#2604).
    # The 422 proves the route reaches the backend, not that the survey is on (FOUNDING_SURVEY).
    lc="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 -X POST -H 'Content-Type: application/json' \
      -d '{"amount":-1}' "$LANDING/api/v1/founding/survey" 2>/dev/null)"
    [ "$lc" = "422" ] && echo "  ✓ founding survey proxy rejects an invalid amount (422)" || { echo "  ✗ founding survey proxy (got ${lc:-none}, want 422)"; fail=1; }
    wc="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 -X POST -H 'Content-Type: application/json' \
      -d '{"email":"not-an-email"}' "$LANDING/api/v1/waitlist/signups" 2>/dev/null)"
    [ "$wc" = "422" ] && echo "  ✓ waitlist proxy rejects invalid email (422)" || { echo "  ✗ waitlist proxy (got ${wc:-none}, want 422)"; fail=1; }
  else
    fail=1
  fi
fi

if [ "$(setting DEMO_INSTANCE)" = "1" ]; then
  echo "[smoke] demo instance (:3001)"
  wait_up "$DEMO/" "demo frontend" 60 || fail=1
fi

# PDF report export renders through a headless Playwright Chromium; a tiny round-trip
# proves the browser prerequisite is installed. Non-fatal: a missing browser only
# disables PDF export, so it must NOT roll back an otherwise-healthy deploy. A real
# PDF (%PDF header) is a clean pass; the browser-missing failure happens at
# chromium.launch (before any rendering), so we grep specifically for that.
if [ "$HEALTH_MODE" -eq 1 ]; then
  if [ "$fail" -eq 0 ]; then
    echo "[smoke] PASS — the app answers and serves what its own page asks for"
  else
    echo "[smoke] FAIL — the app is not serving; see the lines above"
  fi
  exit "$fail"
fi

echo "[smoke] PDF renderer (Playwright Chromium)"
pdf_tmp="$(mktemp)"
# The render routes answer only the backend since #1351: the caller shows the machine API_TOKEN as
# a bearer. The smoke reads it from the file the services load it from (never printed); without it
# a production frontend answers 401 and this probe would report a renderer that is fine as broken.
render_auth=()
api_token="$(env_value "$REPO_ROOT/backend/.env" API_TOKEN)"
if [ -n "$api_token" ]; then render_auth=(-H "Authorization: Bearer ${api_token}"); fi
pdf_code="$(curl -s -o "$pdf_tmp" -w '%{http_code}' --max-time 45 -X POST \
  "${render_auth[@]}" \
  -H 'Content-Type: application/json' \
  -d '{"reportHtml":"<div id=\"report-builder-print-target\" style=\"width:640px;min-height:340px;padding:24px\">smoke</div>","fileName":"smoke"}' \
  "$FRONTEND/render/report-pdf" 2>/dev/null)"
if [ "$pdf_code" = "200" ] && head -c 5 "$pdf_tmp" | grep -q '%PDF'; then
  echo "  ✓ PDF renderer (rendered a PDF)"
elif grep -qiE "Executable doesn't exist|browserType.launch|Looks like Playwright" "$pdf_tmp" 2>/dev/null; then
  echo "  ⚠ PDF renderer NOT working — the Playwright Chromium browser is missing."
  echo "    Fix: bash scripts/install_pdf_renderer_deps.sh   (installs the Playwright Chromium browser)"
else
  echo "  ⚠ PDF renderer returned ${pdf_code:-none} (Chromium launched, but rendering failed)."
fi
rm -f "$pdf_tmp"

if [ "$fail" -eq 0 ]; then
  echo "[smoke] PASS — deploy looks healthy"
else
  echo "[smoke] FAIL — the new build is NOT healthy; roll back (restart the previous build / restore .next)"
fi
exit "$fail"
