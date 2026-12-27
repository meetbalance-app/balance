#!/usr/bin/env bash
# smoke_public.sh — Post-deploy smoke test against the REAL public origin.
#
# Unlike smoke_check.sh (loopback health of the freshly-restarted services), this hits the
# public URL end-to-end — through DNS, TLS and the off-box reverse proxy — and asserts real
# behaviour, catching the class of breakage that lives between "code" and "running system":
# a prerender that silently skipped, a landing that was never rebuilt, a bind/route change
# that exposed the private API, a demo that stopped resolving.
#
# All probes are NON-DESTRUCTIVE: an invalid-email waitlist POST is rejected by validation
# BEFORE the handler (no DB row, no rate-limit budget), and every other request is a GET of
# public content. Safe to run repeatedly, from anywhere.
#
# Usage: bash scripts/smoke_public.sh
# Env:   BALANCE_PUBLIC_SMOKE_URL  public origin        (default https://meetbalance.app)
#        BALANCE_DEMO_URL          public demo origin   (default https://demo.meetbalance.app)
#        MARKER_HOME_{EN,NL,DE}    per-locale hero copy that MUST appear in view-source when
#        MARKER_FND_{EN,NL,DE}     the prerender ran. Pinned here so a probe from any box does
#                                  not depend on a checked-out tree; override if the copy
#                                  changes before this script does.
#
# Exit: 0 only if every check passes; non-zero (and a per-check ✗) otherwise.
#
# Needs: for the build check (#1282) only, the git checkout this script sits in, holding the
#        commit the served pages were built from (CI checks out with fetch-depth: 0). A copy run
#        without one prints NOT MEASURED for that check; every other check still runs.
#
# NOTE FOR CALLERS: never gate a deploy/rollback on this script — an off-box outage (proxy
# down, DNS/TLS, bot challenge) would fail it while the box itself is healthy. If you chain
# it after an update, make it advisory: `bash scripts/smoke_public.sh || echo "⚠ advisory"`.
set -uo pipefail

# Hard ceiling on the WHOLE run. Per-check timeouts bound each request, but a monitoring probe must
# never hang its caller (a CI job, a cron, a deploy log) no matter how pathological the network is.
# Self-wrapping, so every caller gets the bound without having to remember it. Exit 124 = the run
# blew its 120s budget, which is itself a finding (the origin is not merely down, it is black-holing).
if [ -z "${_SMOKE_TIMEOUT_WRAPPED:-}" ] && command -v timeout >/dev/null 2>&1; then
  export _SMOKE_TIMEOUT_WRAPPED=1
  exec timeout 120 "$0" "$@"
fi

BASE="${BALANCE_PUBLIC_SMOKE_URL:-https://meetbalance.app}"; BASE="${BASE%/}"
DEMO="${BALANCE_DEMO_URL:-https://demo.meetbalance.app}"; DEMO="${DEMO%/}"

# Per-locale prerender markers. Home = hero italic copy; Founding = the page <title> (which the
# root index.html served by the SPA 404-fallback does NOT contain, so a missing founding page
# cannot false-pass). Empty markers are refused below so `grep -F ""` can never match everything.
#
# THE HOME MARKER IS READ FROM THE COPY, NOT REMEMBERED HERE. It was three literals, and on
# 4 September 2026 the owner rewrote the hero — "Je geld, eindelijk helder." became "Al je
# rekeningen, één overzicht." — so this gate went red against a page that was perfectly fine, in
# all three locales at once, and the finding it printed named the marker rather than the copy. A
# gate that hardcodes a sentence somebody else owns goes stale every time they do their job.
#
# `landing/src/copy.ts` is the source of that sentence, and it sits in this repo beside this
# script — in CI and on the box alike. Reading `headItalic` out of each locale's block keeps the
# check honest about what it is really asserting: that the PRERENDER RAN, i.e. that the copy the
# build put in the file is in view-source. The literals stay as the fallback for a checkout-less
# run, and an env override still wins over both.
hero_italic() { # locale -> the hero's italic line, or empty when it cannot be read
  local loc="$1" copy="${BASH_SOURCE%/*}/../landing/src/copy.ts"
  [ -r "$copy" ] || return 0
  sed -n "/^const ${loc}: Copy = {/,/^};/p" "$copy" \
    | sed -n "s/.*headItalic: '\([^']*\)'.*/\1/p" | head -1
}
MARKER_HOME_EN="${MARKER_HOME_EN:-$(hero_italic en)}"; MARKER_HOME_EN="${MARKER_HOME_EN:-Know what you can spend.}"
MARKER_HOME_NL="${MARKER_HOME_NL:-$(hero_italic nl)}"; MARKER_HOME_NL="${MARKER_HOME_NL:-Weet wat je kunt uitgeven.}"
MARKER_HOME_DE="${MARKER_HOME_DE:-$(hero_italic de)}"; MARKER_HOME_DE="${MARKER_HOME_DE:-Wissen, was du ausgeben kannst.}"
MARKER_FND_EN="${MARKER_FND_EN:-Back Balance before Balance Cloud launches}"
MARKER_FND_NL="${MARKER_FND_NL:-Steun Balance vóór de lancering van Balance Cloud}"
MARKER_FND_DE="${MARKER_FND_DE:-Unterstütze Balance vor dem Start von Balance Cloud}"

fail=0
pass() { echo "  ✓ $1"; }
bad()  { echo "  ✗ $1"; fail=1; }
is_json() { [[ "$1" == *application/json* ]]; }

# http METHOD URL BODYFILE [extra curl args…]
#   Writes the decoded response body to BODYFILE and prints "CODE CONTENT_TYPE" on one line.
#   Deliberately does NOT set shell globals: callers invoke this inside $(…), a subshell whose
#   variable writes would be lost — so status comes back via stdout and the body via the file.
#   --compressed so a gzipping proxy (Traefik/Pangolin) can't defeat body greps.
#   TIGHT, NON-RETRYING timeouts on purpose: when an origin is unreachable its SYNs are dropped, so
#   every check hangs for its full budget. At the old `--max-time 20 --retry 1 --retry-delay 2` that
#   cost a MEASURED 42s per check — 11 checks ≈ 7.7 min, far too slow to be useful. A retry buys
#   nothing against a hard-down origin (it only doubles the wait), so it is gone; --connect-timeout
#   is what actually bounds the dropped-SYN case (~5s/check ⇒ ~55s worst case for the whole run).
http() {
  local method="$1" url="$2" bodyfile="$3"; shift 3
  curl -sS --compressed --connect-timeout 5 --max-time 10 \
    -X "$method" -o "$bodyfile" -w '%{http_code} %{content_type}' "$@" "$url" 2>/dev/null
}

# What each page that answered 200 says it was built from: the commit in its build stamp, or empty
# when it carries none. Read from the response check_route already holds and judged in the build
# section further down, so that check costs no request of its own (against an origin that drops
# SYNs, the requests here already spend most of the run's 120s).
SERVED_LABELS=(); SERVED_BUILDS=()
build_id() { # page-file -> the commit its <meta name="balance-build"> names (40 hex), or empty
  grep -oE '<meta name="balance-build" content="[0-9a-f]{40}"' "$1" | head -1 | cut -d'"' -f4
}

# ── Landing prerender: every locale route serves its own prerendered HTML ──────────────────
# Per route we assert: 200, the copy IS in view-source (prerender ran — the marker), the empty
# #root is gone (belt-and-suspenders on the same fact), and the canonical points at THIS route
# (so a missing page falling through to root index.html is caught structurally too).
check_route() { # label path marker canonical-suffix
  local label="$1" path="$2" marker="$3" canon="$4" tmp meta code
  if [ -z "$marker" ]; then bad "$label — empty marker (misconfigured MARKER_* env)"; return; fi
  tmp="$(mktemp)"
  meta="$(http GET "$BASE$path" "$tmp")"; code="${meta%% *}"
  if [ "$code" != "200" ]; then bad "$label — HTTP ${code:-none} (want 200)"
  elif grep -qi '<div id="root"></div>' "$tmp"; then bad "$label — prerender did NOT run (empty #root in view-source)"
  elif ! grep -qF "$marker" "$tmp"; then bad "$label — locale copy missing from view-source (marker: '$marker')"
  elif ! grep -qF "meetbalance.app$canon\"" "$tmp"; then bad "$label — canonical is not $canon (wrong page served?)"
  else pass "$label (200, prerendered, own copy + canonical)"; fi
  if [ "$code" = "200" ]; then SERVED_LABELS+=("$label"); SERVED_BUILDS+=("$(build_id "$tmp")"); fi
  rm -f "$tmp"
}

echo "[public] landing prerender ($BASE)"
check_route "home en     /"            "/"             "$MARKER_HOME_EN" "/"
check_route "home nl     /nl/"         "/nl/"          "$MARKER_HOME_NL" "/nl/"
check_route "home de     /de/"         "/de/"          "$MARKER_HOME_DE" "/de/"
check_route "founding en /founding/"    "/founding/"    "$MARKER_FND_EN"  "/founding/"
check_route "founding nl /founding/nl/" "/founding/nl/" "$MARKER_FND_NL"  "/founding/nl/"
check_route "founding de /founding/de/" "/founding/de/" "$MARKER_FND_DE"  "/founding/de/"

# ── The SERVED page keeps no promise the architecture does not keep (#735) ─────────────────
# `scripts/check_landing_claims.mjs` reads the repo — source and, since tonight, `landing/dist`.
# Neither is what a reader loads. On 5 August `1cf69843` removed the zero-knowledge copy because
# it was the inverse of the architecture; the box kept serving the build of 24 July, so for three
# weeks the gate was right about the repo and the reader was being told the server cannot read
# their budget. THIS is the half that would have caught it: the bytes the origin actually hands
# out, in every locale, including the JSON-LD a search engine indexes.
#
# The phrases are short forms of the claims the repo's own gate bans, kept deliberately short so a
# re-worded sentence built from the same words is still caught. One difference: that gate lets a
# negation through ("not end-to-end", which ADR-0023 allows) and this grep does not, so a served
# negation is reported here and needs a person to read it. Keep the phrases in step with the CLAIMS list in
# `check_landing_claims.mjs` — two lists, and the reason they are not one is that a shell probe
# cannot import a JS module and a copy is cheaper than a build step on a 2-hourly smoke.
check_claims() { # label path
  local label="$1" path="$2" tmp meta code hit
  tmp="$(mktemp)"
  meta="$(http GET "$BASE$path" "$tmp")"; code="${meta%% *}"
  if [ "$code" != "200" ]; then
    bad "$label claims — HTTP ${code:-none} (want 200)"
  else
    hit="$(grep -oiE 'zero-knowledge|key never leaves|your device encrypts|cannot decrypt|end-to-end|ciphertext|encrypted on your device|sealed data|can.t read your|ende-zu-ende|eind-tot-eind|cijfertekst|chiffrat' "$tmp" | sort -u | paste -sd', ' -)"
    if [ -n "$hit" ]; then
      bad "$label — the SERVED page claims what the code does not do: ${hit}. The claims gate bans these phrases: read the served page. If the repo is clean, this origin is serving an older build — redeploy the landing."
    else
      pass "$label — no promise the architecture does not keep"
    fi
  fi
  rm -f "$tmp"
}

echo "[public] the served page keeps its promises"
check_claims "home en"     "/"
check_claims "home nl"     "/nl/"
check_claims "home de"     "/de/"
check_claims "founding en" "/founding/"
check_claims "founding nl" "/founding/nl/"
check_claims "founding de" "/founding/de/"

# ── The served landing is the current build (#1282) ───────────────────────────────────────────
# Everything above passes an OLD build as long as it still has its copy and keeps its promises:
# An audit found the box serving the landing of an earlier commit with nothing to notice it. The
# build stamps the commit it was built from into each page (<meta name="balance-build">,
# landing/scripts/build-id.mjs); check_route kept what each page said, and this compares it with
# HEAD of the checkout this script sits in. Red only when landing/ DIFFERS between the two, so a
# merge that leaves the landing alone never makes a current box look stale; red too for a page
# with no stamp, which was built before the stamp existed. The served commit must be in this
# checkout's history (public-smoke.yml checks out with fetch-depth: 0). With no checkout git can
# read, the check prints NOT MEASURED rather than a pass, and a probe from any box keeps working.
REPO_DIR="$(dirname "${BASH_SOURCE[0]}")/.."
check_build() { # label served-commit
  local label="$1" id="$2"
  if [ -z "$id" ]; then
    bad "$label — the page carries no build id: built before the stamp existed, or where git could not name the commit. Redeploy the landing."
  elif ! git -C "$REPO_DIR" cat-file -e "${id}^{commit}" 2>/dev/null; then
    bad "$label — built from ${id:0:12}, which this checkout does not hold: fetch the full history (a shallow checkout cannot compare), or it was built from a branch that never merged."
  elif ! git -C "$REPO_DIR" diff --quiet "$id" HEAD -- landing/; then
    bad "$label — built from ${id:0:12}, and landing/ differs at HEAD: this origin is not serving the current landing. Redeploy it (what changed: git log --oneline ${id:0:12}..HEAD -- landing/)."
  else
    pass "$label — built from ${id:0:12}, landing/ unchanged at HEAD"
  fi
}

echo "[public] the served landing is the current build"
if ! git -C "$REPO_DIR" rev-parse -q --verify HEAD >/dev/null 2>&1; then
  echo "  – NOT MEASURED: no git checkout beside this script that git can read, so nothing to compare the served build with"
else
  for i in "${!SERVED_LABELS[@]}"; do check_build "${SERVED_LABELS[$i]}" "${SERVED_BUILDS[$i]}"; done
fi

# ── Public API surface: the two allowlisted endpoints answer with JSON ─────────────────────
echo "[public] public API (waitlist + founding)"
tmp="$(mktemp)"
# A 422 proves the route reaches the backend, not that the survey is on (FOUNDING_SURVEY, off by default).
meta="$(http POST "$BASE/api/v1/founding/survey" "$tmp" -H 'Content-Type: application/json' -d '{"amount":-1}')"
code="${meta%% *}"; ctype="${meta#* }"
if [ "$code" = "422" ] && is_json "$ctype"; then
  pass "founding survey rejects an invalid amount → 422 JSON (no DB write, no rate-limit budget)"
else
  bad "founding survey → code=${code:-none} ctype='${ctype}' (want 422 application/json)"
fi
rm -f "$tmp"

tmp="$(mktemp)"
meta="$(http POST "$BASE/api/v1/waitlist/signups" "$tmp" -H 'Content-Type: application/json' -d '{"email":"not-an-email"}')"
code="${meta%% *}"; ctype="${meta#* }"
if [ "$code" = "422" ] && is_json "$ctype"; then
  pass "waitlist rejects invalid email → 422 JSON (no DB write, no rate-limit budget)"
else
  bad "waitlist probe → code=${code:-none} ctype='${ctype}' (want 422 application/json — is the origin serving HTML instead of the API?)"
fi
rm -f "$tmp"

# ── Negative: the PRIVATE API must NOT be reachable through the public origin ───────────────
# The landing proxy forwards ONLY /api/v1/{waitlist,founding}/*; any other /api/ path is a plain-text
# 404 (#2080), and everything else falls through to the SPA (index.html, 200 HTML). A JSON body here
# means the reverse proxy is routing the whole /api to the backend — a real exposure of
# accounts/transactions/auth/system, and of the waitlist's own screen under /api/v1/system/waitlist.
echo "[public] private API is NOT exposed"
check_private() { # path [extra curl args…]
  local tmp meta code ctype
  tmp="$(mktemp)"
  meta="$(http GET "$BASE$1" "$tmp" "${@:2}")"; code="${meta%% *}"; ctype="${meta#* }"
  if is_json "$ctype"; then
    bad "$1 answered with JSON (code=$code) — the PRIVATE API is reachable via the public origin!"
  else
    pass "$1 not exposed (code=${code:-none}, ctype='${ctype:-none}')"
  fi
  rm -f "$tmp"
}
check_private "/api/v1/accounts"
check_private "/api/v1/system/waitlist"
check_private "/health"
# A `..` after one of the two prefixes, literal or percent-encoded, walked out of it to /health and
# the login routes (#1705). --path-as-is: without it curl folds the dots itself and asks for /health.
check_private "/api/v1/waitlist/../../../health" --path-as-is
check_private "/api/v1/waitlist/%2e%2e/%2e%2e/%2e%2e/health" --path-as-is

# ── Demo instance resolves ─────────────────────────────────────────────────────────────────
echo "[public] demo instance"
tmp="$(mktemp)"
meta="$(http GET "$DEMO/" "$tmp")"; code="${meta%% *}"
if [ "$code" = "200" ]; then pass "demo reachable ($DEMO)"; else bad "demo → HTTP ${code:-none} ($DEMO)"; fi
rm -f "$tmp"

echo
if [ "$fail" -eq 0 ]; then
  echo "[public] PASS — the public deployment looks healthy."
else
  echo "[public] FAIL — one or more public checks failed (see ✗ above)."
fi
exit "$fail"
