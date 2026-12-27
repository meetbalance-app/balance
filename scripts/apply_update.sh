#!/usr/bin/env bash
# apply_update.sh — Move Balance to the newest release (on the update channel `main`, to the latest
# main), migrate, deploy or build, restart, then smoke-check the result and automatically roll the
# CODE back if it's broken.
# Called by POST /api/v1/system/update/apply from the backend.
# `-E` (errtrace) gives the ERR trap below to every function and subshell (#1569). Without it a
# step that failed INSIDE a function (the restart, a status write, the legacy clean-up) ended the
# script under `-e` with no rollback: a new version whose unit refused to start stayed down on the
# new code, its status still `in-progress`.
set -Eeuo pipefail

# IT TAKES NO ARGUMENTS (#2170), and it said nothing of one: `--help` ran a whole update as root.
if [ "$#" -gt 0 ]; then
  case "$1" in
    -h | --help)
      echo "usage: $0"
      echo "  Moves Balance to the newest release (on the update channel main, to the latest main),"
      echo "  migrates, deploys or builds, restarts, and rolls the code back when the smoke check fails."
      echo "  Run it as the service user on a hardened install: sudo setsid -w runuser -u balance -- bash $0"
      echo "  More: docs/self-hosting/updating.md"
      exit 0
      ;;
  esac
  echo "apply_update.sh: unknown argument '$1'; it takes none (--help says what it does)" >&2
  exit 2
fi

# NOT AS ROOT ON A HARDENED INSTALL (#1523), decided before anything else in this file runs. Once
# the `balance` user exists, `balance.service` runs as that user and the tree is theirs, a root run
# does every step below as root (the pull, `uv sync`, `npm ci`, both builds) and leaves root-owned
# files in that tree; the next update, which the in-app button runs as `balance`, then stops on
# EACCES. The hardening step never noticed: it looks only at who owns backend/. "Hardened" here is
# three of the conditions scripts/migrate_to_hardened_service.sh checks: the user exists, the unit
# runs as that user, and backend/ is theirs. An install that is not hardened yet still
# runs as root, because its first hardening needs root. New unit files need root as well, so they
# come from re-running the installer, as the hardening step already says when they changed.
# The pull then runs as `balance` too, so a private repository needs a credential that user can
# read: a read-only deploy key (the owner's decision of 25 September 2026). READ_ACCESS names the
# section that sets one up; this refusal and a failed pull (on_error) both point there.
# `id -u` and not `$EUID`: bash keeps `$EUID` read-only, so a test could not stand in for root.
SERVICE_USER="balance"
SERVICE_UNIT="/etc/systemd/system/balance.service"
SCRIPT_TREE="$(cd "$(dirname "$0")/.." && pwd)"
# Root on a hardened install is refused here, before the first step (#1523).
AS_THE_BUTTON="sudo setsid -w runuser -u $SERVICE_USER -- bash $SCRIPT_TREE/scripts/apply_update.sh"
# Through the one-liner, not the tree's copy: that file is the service user's, and could be rewritten
# before root runs it (#2220).
REINSTALL_UNITS="wget -qO- https://meetbalance.app/install.sh | bash"
READ_ACCESS="\"Read access for the service user\" in $SCRIPT_TREE/docs/self-hosting/updating.md"
if [ "$(id -u)" -eq 0 ] && id -u "$SERVICE_USER" >/dev/null 2>&1 \
  && grep -q "^User=$SERVICE_USER" "$SERVICE_UNIT" 2>/dev/null \
  && [ "$(stat -c '%U' "$SCRIPT_TREE/backend" 2>/dev/null)" = "$SERVICE_USER" ]; then
  echo "[update] ✗ Refused: this install is hardened, and run as root this update would leave" >&2
  echo "[update]   root-owned files that '$SERVICE_USER' cannot write. Nothing was changed." >&2
  echo "[update]   Run it as the service user, the way the in-app button does:" >&2
  echo "[update]     $AS_THE_BUTTON" >&2
  echo "[update]   It then pulls as '$SERVICE_USER'. If the repository is private, that user needs a" >&2
  echo "[update]   read-only deploy key first; how to set one up: $READ_ACCESS" >&2
  echo "[update]   New systemd unit files need root and do not come in through an update; for" >&2
  echo "[update]   those, re-run the installer (root, or a user with sudo):" >&2
  echo "[update]     $REINSTALL_UNITS" >&2
  echo "[update]   On the prebuilt route, with the value recorded in backend/.env on that command line" >&2
  echo "[update]   (sudo drops an exported one): ${REINSTALL_UNITS%bash}BALANCE_PREBUILT_FRONTEND=<value> bash" >&2
  exit 1
fi

# NO SYSTEM-WIDE safe.directory (#2220). A root run, the first migration of a legacy install, added
# /opt/balance there, which switched git's ownership guard off for root against a repository the
# service user controls. That run finds the tree its own up to its hardening step (AS_TREE_OWNER
# below); the hardened runs are the service user's.
REPO_ROOT="$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"
cd "$REPO_ROOT"

PREV_COMMIT="$(git rev-parse HEAD)"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"

# Post-hardening this script runs as the non-root 'balance' service user, which has no home
# directory. Point the managed CPython, the uv/npm caches and HOME at writable, service-owned,
# git-ignored locations so `uv sync` / `uv run` / `npm ci` work without a usable $HOME. All
# harmless as root on the first migration too. (See scripts/migrate_to_hardened_service.sh.)
export UV_PYTHON_INSTALL_DIR="$REPO_ROOT/backend/.uv-python"
export UV_CACHE_DIR="${UV_CACHE_DIR:-$REPO_ROOT/backend/.uv-cache}"
# uv 0.13 downloads Python 3.15 by default, for which cffi, numpy, scipy and others have no wheels yet.
export UV_PYTHON='>=3.11,<3.15'
export npm_config_cache="${npm_config_cache:-$REPO_ROOT/frontend/.npm-cache}"
# 'balance' has no usable home (systemd sets it to a nonexistent path); repoint HOME to the
# service-owned repo so any tool that touches $HOME has somewhere writable. Root keeps its /root.
if [ ! -w "${HOME:-/nonexistent}" ]; then export HOME="$REPO_ROOT"; fi
# THE PINNED uv FIRST (#1366): where the deps step below puts it when /usr/local/bin/uv is on
# another version than install.sh pins. Harmless while that directory does not exist.
export PATH="$REPO_ROOT/backend/.uv-bin:$PATH"

# `env_value FILE NAME`: THE VALUE THE APP READS FOR NAME IN FILE (#2221, #2238), by its rule
# (python-dotenv without expansion, names in any case), read as one text as it reads it: a value in
# quotes may run over lines, and what it holds is no line of its own; in double quotes `\n`, `\t`,
# `\"`, `\'`, `\\` and the other C escapes are decoded, in single quotes only `\'` and `\\`; else the
# value ends at a ` #` comment. A line it cannot parse counts for nothing. Of the spellings of NAME,
# the one whose first line comes last wins, at its own last line (N=a, n=b, N=c reads b), and a bare
# NAME without `=` unsets it. Nothing where no line names it. A
# `^NAME=` match missed an `export BALANCE_UPDATE_CHANNEL=` or a `landing_page=` line, and read an
# earlier line than the app. database_path.sh, apply_update.sh, smoke_check.sh and install.sh carry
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

# THE ROUTE THE INSTALL TOOK (#1523). An install that deployed a prebuilt frontend, because this
# machine cannot build one, records the artefact as BALANCE_PREBUILT_FRONTEND in backend/.env
# (install.sh writes it), and every update reads it there. The in-app button starts this script
# through `systemd-run --user` with none of the installer's environment, so an update on such a host
# used to run `npm ci` and `next build` after all (~1.6 GB peak), and every rollback built from
# source whichever route the update had taken. A value in the environment wins, for this run only.
# PREBUILT_ROLLBACK_DIR holds the bundle that was serving, so a rollback on this route puts it back.
PREBUILT_FRONTEND="${BALANCE_PREBUILT_FRONTEND:-}"
PREBUILT_ROLLBACK_DIR="$REPO_ROOT/frontend/.next/standalone.before-update"
if [ -z "$PREBUILT_FRONTEND" ] && [ -f "$REPO_ROOT/backend/.env" ]; then
  PREBUILT_FRONTEND="$(env_value "$REPO_ROOT/backend/.env" BALANCE_PREBUILT_FRONTEND)"
fi

# THE LANDING ONLY WHERE IT IS SERVED (#2085). The app serves it only with LANDING_PAGE on in
# backend/.env (off by default), read as the app reads a yes; off, neither an update nor its
# rollback builds it. Every update used to run `npm ci` and a strict prerender for it.
LANDING_ON=""
case "$(env_value "$REPO_ROOT/backend/.env" LANDING_PAGE | tr '[:upper:]' '[:lower:]')" in
  1 | true | t | yes | y | on) LANDING_ON=1 ;;
esac

# THE UPDATE CHANNEL (#2085; the owner's decision of 5 October 2026: installations follow the
# release tags, each with bundles the release made, so nothing is built on the box; DEV follows
# main). By default an update moves `main` to the newest release that origin/main holds and deploys
# that release's own dashboard and landing (choose_routes, below). BALANCE_UPDATE_CHANNEL=main in
# backend/.env, recorded by install.sh as the route above, follows origin/main and builds, as every
# update did before; a value in the environment wins, for this run only. A repository without any
# release follows origin/main on either channel. RELEASE_TAG is the release the code moved to.
RELEASE_TAG=""
RELEASE_SLUG=""
FRONTEND_ROUTE=source
LANDING_ROUTE=off
LANDING_ROLLBACK_DIR="$REPO_ROOT/landing/dist.before-update"
UPDATE_CHANNEL="${BALANCE_UPDATE_CHANNEL:-}"
if [ -z "$UPDATE_CHANNEL" ] && [ -f "$REPO_ROOT/backend/.env" ]; then
  UPDATE_CHANNEL="$(env_value "$REPO_ROOT/backend/.env" BALANCE_UPDATE_CHANNEL)"
fi

# The release to go to: of the `vX.Y.Z` tags origin/main holds (a pre-release, `v0.5.0-rc.1`, is never
# one, as install.sh reads them and as the update check's releases/latest leaves pre-releases out),
# newest first down to the one HEAD holds, the first whose release attaches this machine's dashboard.
# A tag whose release is still being published, or failed to publish, attaches none and is not the
# release the update check offers; one whose bundle this box cannot check without a logged-in gh
# (`--available` answers 3, #2221) is published all the same, and is built. Only where none of
# them attaches one (v0.4.0 and older, a private repository, a fork) the newest tag, which is then
# built. Nothing without any tag.
# A TAG IS A RELEASE ONLY WITH ITS NOTES ON MAIN (#2221): release.yml publishes none without
# `docs/releases/<tag>.md` (#2161), and main takes them only through a pull request. A `v9.9.9`
# pushed by hand on an old commit of main was the newest release, and every box said it was past it,
# for good. Where main carries no notes at all (a fork, a repository from before #2161), every tag counts.
newest_release_tag() {
  local version newest="" RELEASE_TAG noted answer
  noted="$(git ls-tree --name-only origin/main docs/releases/ 2>/dev/null | grep -E '^docs/releases/v[0-9]+\.[0-9]+\.[0-9]+\.md$' || true)"
  for version in $( { git tag -l 'v[0-9]*' || true; } | sed 's/^v//' | { grep -E '^[0-9]+\.[0-9]+\.[0-9]+$' || true; } | sort -rV); do
    if git merge-base --is-ancestor "v$version" origin/main 2>/dev/null \
      && { [ -z "$noted" ] || grep -qxF "docs/releases/v$version.md" <<<"$noted"; }; then
      newest="${newest:-v$version}"
      RELEASE_TAG="v$version"
      answer=0
      release_attaches >&2 || answer=$?
      if [ "$answer" -eq 0 ] || [ "$answer" -eq 3 ]; then
        echo "$RELEASE_TAG"
        return 0
      fi
      if git merge-base --is-ancestor "$RELEASE_TAG" HEAD 2>/dev/null; then
        break
      fi
    fi
  done
  echo "$newest"
}

# The GitHub repository origin names, `owner/name`, whose releases attach the bundles (https or ssh,
# as a deploy key rewrites it); nothing for another host. A credential in an https URL is passed over
# (#2237): the host is what follows its last `@`, as in core/version.origin_slug.
release_slug() {
  local url authority
  url="$(git remote get-url origin 2>/dev/null || true)"
  url="${url%.git}"
  authority="${url#https://}"
  authority="${authority%%/*}"
  if [ "${url#https://}" != "$url" ] && [ "${authority##*@}" = github.com ]; then
    # An origin with no owner/name after its host names no repository (#2262).
    if [ "${url#https://"$authority"/}" != "$url" ]; then
      url="https://github.com/${url#https://"$authority"/}"
    else
      url=""
    fi
  fi
  case "$url" in
    https://github.com/*/*) echo "${url#https://github.com/}" ;;
    git@github.com:*/*) echo "${url#git@github.com:}" ;;
    ssh://git@github.com/*/*) echo "${url#ssh://git@github.com/}" ;;
  esac
  return 0
}

# A landing built with values of its own, as install.sh reads it: its analytics are opt-in at build
# time, from a VITE_ variable in this run's environment or an env file vite reads in landing/.
landing_build_values() {
  local file
  if grep -q '^VITE_' <<<"$(compgen -e)"; then
    return 0
  fi
  for file in .env .env.local .env.production .env.production.local; do
    if grep -qsE '^[[:space:]]*(export[[:space:]]+)?VITE_' "$REPO_ROOT/landing/$file"; then
      return 0
    fi
  done
  return 1
}

# Whether RELEASE_TAG attaches this machine's bundle (`--landing`: its landing), asked of the tree's
# own helper: one from before #2085 cannot say, and its release attaches none. BALANCE_RELEASE_DOWNLOADS
# names another place to fetch them from, a mirror or a test's directory.
release_attaches() {
  [ -n "$RELEASE_TAG" ] && [ -n "$RELEASE_SLUG${BALANCE_RELEASE_DOWNLOADS:-}" ] \
    && BALANCE_REPO_SLUG="$RELEASE_SLUG" bash "$REPO_ROOT/scripts/install_prebuilt_bundle.sh" --available "$@" --version "${RELEASE_TAG#v}"
}

# WHICH BUNDLES THIS RUN DEPLOYS (#2085), once the code stands where it goes. The dashboard: the
# artefact BALANCE_PREBUILT_FRONTEND names in this run's environment; else the release's own bundle
# for this machine; else the artefact recorded in backend/.env (#1523), which the release's own
# replaces because it pins one release and --match-tree refuses it on the next; else a build. A
# release whose bundle this box cannot check without a logged-in gh (answer 3, #2221) replaces the
# record all the same, and is built: the helper refuses a release's bundle there, so a recorded
# version failed every update. So is a recorded release bundle the helper says it would refuse for
# that reason (#2237): it rolled back every update whose release attaches none. The landing, only
# with LANDING_PAGE on: the release's, unless this box builds its own with values; on answer 3 it is built too.
choose_routes() {
  local answer=0
  RELEASE_SLUG="$(release_slug)"
  if [ -n "${BALANCE_PREBUILT_FRONTEND:-}" ]; then
    FRONTEND_ROUTE=named
  else
    release_attaches || answer=$?
    if [ "$answer" -eq 0 ]; then
      FRONTEND_ROUTE=release
    elif [ "$answer" -ne 3 ] && [ -n "$PREBUILT_FRONTEND" ]; then
      answer=0
      bash "$REPO_ROOT/scripts/install_prebuilt_bundle.sh" --verifiable --source "$PREBUILT_FRONTEND" || answer=$?
      if [ "$answer" -ne 3 ]; then
        FRONTEND_ROUTE=named
      else
        echo "[update] The BALANCE_PREBUILT_FRONTEND line in backend/.env is built from source instead: log the GitHub CLI in as '$(id -un)', or delete the line."
      fi
    fi
  fi
  if [ -n "$LANDING_ON" ]; then
    LANDING_ROUTE=source
    if ! landing_build_values && release_attaches --landing; then
      LANDING_ROUTE=release
    fi
  fi
}

# PROGRESS ON SCREEN (#2084). A line where each step begins, and one where it ends with the time it
# took. In between, a terminal shows the running step with install.sh's spinner and its time on the
# bottom line, which every line of output clears first; without one (the button's journal, a pipe)
# a line every half minute says the step still runs. The spinner and that heartbeat are install.sh's
# lines between `# >>> progress` and `# <<< progress`, read from the install.sh of this tree, so
# each exists once. A tree without them updates all the same with the plain lines: nothing here may
# stop an update. The stage's start goes into the status file, for the update card's clock.
STEP_LABEL=""
STEP_STARTED=0
STAGE_STAMP=""
PROGRESS=""
PROGRESS_OUT=""
PROGRESS_COLS=80

# Each line of output as the terminal gets it: the spinner's line cleared first. Ctrl-C does not
# end it, so the lines before it still reach the screen.
progress_lines() {
  local line
  trap - EXIT ERR
  trap '' INT
  set +e
  while IFS= read -r line || [ -n "$line" ]; do
    printf '\r\e[K%s\n' "$line"
  done
}

# A RUN THAT LIVES SAYS SO (#2170). The spinner and the heartbeat move the status file's time at
# every beat, and the file says it does (`"heartbeat":true`), so the reader can call a run whose
# file stopped moving for minutes dead (killed, out of memory, a reboot) instead of after an hour.
status_alive() {
  local now
  printf -v now '%(%s)T' -1
  if (( now - ${STATUS_TOUCHED:-0} >= ${PROGRESS_BEAT_EVERY:-30} )); then
    # `-h`: a link the tree's owner put there is touched, never the file it names (#2262).
    touch -ch "$UPDATE_STATUS_FILE" 2>/dev/null || true
    STATUS_TOUCHED="$now"
  fi
}

# The running step's line, cut to the terminal's width: a line that wraps scrolls on every frame.
update_spin_frame() {
  status_alive
  printf '\r\e[K  %s  %s  \e[2m%s\e[0m' "${SPIN[$(($1 % ${#SPIN[@]}))]}" "${STEP_LABEL:0:PROGRESS_COLS-20}" \
    "$(fmt_duration $(( $(date +%s) - STEP_STARTED )))"
}

update_beat() {
  status_alive
  echo "[update] ${STEP_LABEL}… $1"
}

# The running step ends: its name, `$1` (done, unless said otherwise) and the time it took.
step_done() {
  local took
  if [ -n "${PROGRESS:-}" ]; then
    progress_stop
  fi
  if [ -n "${STEP_LABEL:-}" ]; then
    took=$(( $(date +%s) - STEP_STARTED ))
    if [ -n "${PROGRESS:-}" ]; then took="$(fmt_duration "$took")"; else took="${took}s"; fi
    echo "[update] ${STEP_LABEL}: ${1:-done} (${took})"
    STEP_LABEL=""
  fi
  return 0
}

# A rollback's step (#2170) names no stage: the status file keeps the failure until the rollback
# writes its outcome.
update_step() { # label [stage]
  step_done
  STEP_LABEL="$1"
  STEP_STARTED="$(date +%s)"
  echo "[update] $1…"
  if [ -n "${2:-}" ]; then
    STAGE_STAMP="$(date -u -d "@$STEP_STARTED" +%Y%m%dT%H%M%SZ)"
    CURRENT_STAGE="$2"; write_status "in-progress"
  fi
  if [ -n "${PROGRESS_OUT:-}" ]; then
    progress_start progress_spin update_spin_frame >&3
  elif [ -n "${PROGRESS:-}" ]; then
    progress_start progress_beat update_beat "$STEP_STARTED"
  fi
}

# At the exit: the spinner or the heartbeat stops, and every line reaches the terminal before the
# prompt does (the filter is not waited for longer than 5 s).
progress_off() {
  local i
  if [ -n "${PROGRESS:-}" ]; then
    progress_stop
  fi
  if [ -n "${PROGRESS_OUT:-}" ]; then
    exec 1>&3 2>&4
    for i in $(seq 1 50); do
      kill -0 "$PROGRESS_OUT" 2>/dev/null || break
      sleep 0.1
    done
    printf '\r\e[K'
    PROGRESS_OUT=""
  fi
  return 0
}

# Run only when the block is whole: a range without its end marker runs to the end of install.sh,
# which is `main "$@"`.
PROGRESS_LIB="$(sed -n '/^# >>> progress$/,/^# <<< progress$/p' "$REPO_ROOT/install.sh" 2>/dev/null || true)"
if [ "${PROGRESS_LIB##*$'\n'}" = "# <<< progress" ] && eval "$PROGRESS_LIB" \
  && declare -F fmt_duration progress_frames progress_tty progress_spin progress_beat progress_start progress_stop >/dev/null; then
  PROGRESS=1
  if progress_tty; then
    progress_frames
    exec 3>&1 4>&2
    PROGRESS_COLS="$(stty size <&3 2>/dev/null || true)"
    PROGRESS_COLS="${PROGRESS_COLS##* }"
    [[ "$PROGRESS_COLS" =~ ^[0-9]+$ ]] && (( PROGRESS_COLS >= 30 )) || PROGRESS_COLS=80
    exec > >(progress_lines >&3) 2>&1
    PROGRESS_OUT=$!
  fi
fi

# Snapshot the currently-installed unit files so a failed update can restore them alongside the
# code rollback. Unit files are world-readable, so this works whether we run as root (first
# migration) or as the non-root 'balance' service user (subsequent updates).
PREV_UNIT_DIR="$(mktemp -d)"
trap 'progress_off; rm -rf "$PREV_UNIT_DIR"' EXIT
for _u in balance.service balance-frontend.service; do
  [ -f "/etc/systemd/system/$_u" ] && cp "/etc/systemd/system/$_u" "$PREV_UNIT_DIR/$_u" 2>/dev/null || true
done

# ── Status file: what the in-app "Update & restart" button polls after its 202
# ────────────────────────────────────────────────────────────────────────────────────────────
# Single-writer, atomic (write-then-rename in the SAME directory as the target, so `mv` is a
# rename not a cross-filesystem copy) so a concurrent GET (backend/app/api/v1/endpoints/system.py)
# never reads a torn file. World-readable regardless of which user wrote it: the very first run
# of this script (pre-hardening migration) executes as root, and the backend that later reads
# this back always runs as the non-root 'balance' user.
UPDATE_STATUS_FILE="$REPO_ROOT/backend/data/update_status.json"
CURRENT_STAGE="starting"
mkdir -p "$REPO_ROOT/backend/data"

# NO SYSTEM `python3` HERE, and that is the whole point of writing it out by hand.
# `install.sh` treats python3 as OPTIONAL — it probes for it and falls back to `openssl` for the
# one thing it needs it for. This function used to treat it as mandatory, and is called on every
# stage, the first before any work happens. (It said "thirteen times" and there are fifteen — a
# count in a comment is a claim with no gate, and this one had already moved twice.) So a host that installed fine through that fallback
# died on its FIRST update with a bare `python3: command not found`, months in. A working install
# that turns out to be a dead end is worse than an install that refuses.
#
# Five of the six fields are literals. The sixth is built by this script and never by a user —
# "failed during <stage> (line N, exit N)", or "smoke check failed" — but it is escaped anyway,
# so a stage name that later grows a quote or a backslash cannot write a file the reader chokes
# on. `printf %s` and parameter expansion are bash built-ins: nothing new is depended on.
json_escape() { # string -> JSON string body (no surrounding quotes)
  local s="$1"
  s="${s//\\/\\\\}"   # backslash first, or it doubles the escapes added below
  s="${s//\"/\\\"}"
  s="${s//$'\n'/\\n}"
  s="${s//$'\r'/\\r}"
  s="${s//$'\t'/\\t}"
  printf '%s' "$s"
}

write_status() { # status [detail]
  local status="$1" detail="${2:-}" detail_json stage_json="null" heartbeat=false
  [ -z "${PROGRESS:-}" ] || heartbeat=true
  # `null` rather than "" for an absent detail: the reader hands this straight to a Pydantic
  # `str | None`, and an empty string there would render as a blank line in the update card.
  if [ -n "$detail" ]; then
    detail_json="\"$(json_escape "$detail")\""
  else
    detail_json="null"
  fi
  if [ -n "${STAGE_STAMP:-}" ]; then
    stage_json="\"$(json_escape "$STAGE_STAMP")\""
  fi
  # AS THE TREE'S OWNER once a root run has given the tree away (#2262): root's file in that user's
  # data folder was one the user's next update could not touch, and root's chmod after the move
  # followed a link the user could put in the file's place. The mode is set before the move. Its
  # output through root (#2738), as the git calls': the status comes in on the pipe.
  # bash, not sh, here and for the record below: bash runs `-c` code with aliases off, while the
  # STOP guard reads a POSIX shell's `-c` code for the aliases it may define, which here it cannot.
  printf '{"stage":"%s","status":"%s","previous_commit":"%s","started_at":"%s","stage_started_at":%s,"detail":%s,"heartbeat":%s}\n' \
    "$(json_escape "$CURRENT_STAGE")" \
    "$(json_escape "$status")" \
    "$(json_escape "$PREV_COMMIT")" \
    "$(json_escape "$STAMP")" \
    "$stage_json" \
    "$detail_json" \
    "$heartbeat" \
    | ${AS_TREE_OWNER_VIA_ROOT[@]+"${AS_TREE_OWNER_VIA_ROOT[@]}"} bash -c \
      'tmp="$(mktemp "$1/.update_status.XXXXXX")" && cat >"$tmp" && chmod 644 "$tmp" && mv "$tmp" "$2"' \
      bash "$REPO_ROOT/backend/data" "$UPDATE_STATUS_FILE"
}

# Restart the services with whatever privilege we have: directly as root (first migration, while
# the backend still runs as root), else via the narrowly-scoped sudoers rule the migration
# installs for the 'balance' user.
#
# THE START LIMIT IS CLEARED FIRST (#1649). balance.service allows five starts in sixty seconds and
# restarts itself after a failure, so a new version that refuses to start spends that allowance
# while the recovery puts the old code back, and the recovery's own restart then came back "start
# request repeated too quickly": the previous version stayed down on the restored code. The clear
# can be refused, by a sudoers rule written before it granted `reset-failed` (re-running the
# installer as root writes the new one), and a refusal never stops the restart behind it.
restart_services() {
  if [ "${EUID:-$(id -u)}" -eq 0 ]; then
    systemctl reset-failed balance.service balance-frontend.service || true
    systemctl restart balance.service balance-frontend.service
  else
    sudo -n systemctl reset-failed balance.service balance-frontend.service 2>/dev/null \
      || echo "[update] ⚠ could not clear the units' start limit; if the sudoers rule predates reset-failed, re-run the installer as root. Restarting anyway." >&2
    sudo -n systemctl restart balance.service balance-frontend.service
  fi
}

# Best-effort restore of the pre-update unit files (only meaningful if this update changed them,
# which only happens with root). Non-fatal if we lack the privilege to write /etc/systemd.
restore_units() {
  [ -d "$PREV_UNIT_DIR" ] || return 0
  local changed=0 u
  for u in balance.service balance-frontend.service; do
    [ -f "$PREV_UNIT_DIR/$u" ] || continue
    if [ "${EUID:-$(id -u)}" -eq 0 ]; then
      cp "$PREV_UNIT_DIR/$u" "/etc/systemd/system/$u" && changed=1
    else
      sudo -n cp "$PREV_UNIT_DIR/$u" "/etc/systemd/system/$u" 2>/dev/null && changed=1 || true
    fi
  done
  if [ "$changed" -eq 1 ]; then
    if [ "${EUID:-$(id -u)}" -eq 0 ]; then systemctl daemon-reload; else sudo -n systemctl daemon-reload 2>/dev/null || true; fi
  fi
}

# Reconcile the headless-Chromium revision with the Playwright that the frontend `npm ci` just
# installed, BEFORE any strict landing prerender. A lockfile bump moves Playwright to a version
# wanting a newer browser revision; `frontend/.npmrc` sets ignore-scripts=true so npm never
# downloads it; and the prerender then dies with "Executable doesn't exist at
# .../chromium_headless_shell-<rev>/...", aborting the update under `set -e` — on every install,
# including the many that never enable the landing page. The frontend unit's ExecStartPre runs
# this same helper, but only at the restart further down: after the build that needs it.
#
# Called on BOTH the forward and the rollback path. `npx playwright install` PRUNES older
# revisions, so after a forward update the old revision is gone — a rollback reinstalls the old
# Playwright and would otherwise find no browser it can launch.
#
# Its arguments, when given, are the command that runs as the tree's owner (#2262): the rollback's,
# past a legacy run's hardening step, where root's helper put root's browsers in that user's tree
# and root ran a script that user could rewrite. As that user the helper's system libraries step
# (sudo -n) is refused and skipped; the rolled-back Playwright usually needs no other libraries than
# the ones the forward run left.
ensure_playwright_browser() {
  local as=("$@")
  export PLAYWRIGHT_BROWSERS_PATH="$REPO_ROOT/frontend/.playwright-browsers"
  # Best-effort by construction (the helper never exits non-zero); the assertion below is the gate.
  ${as[@]+"${as[@]}"} bash "$REPO_ROOT/scripts/install_pdf_renderer_deps.sh"

  # Fail fast and legibly if the wanted browser is still absent, instead of letting the strict
  # prerender fail with a cryptic launcher error minutes later. Detection is deliberately
  # defensive: if browsers.json cannot be read or parsed, skip the check rather than block a
  # deploy on an assumption about a future Playwright's manifest format.
  local missing_browsers
  # BOTH LAYOUTS, because "I could not read the manifest" and "the browsers are fine" must not look
  # the same. Built from source the manifest sits in the frontend's installed dependencies; on an
  # install deployed from a release artefact there are none and the deployment bundle carries its
  # own copy. Reading only the first meant this check silently did nothing on the prebuilt route —
  # it exited 0 having measured nothing, and the strict landing prerender then failed minutes later
  # with the cryptic launcher error this check exists to pre-empt.
  missing_browsers="$(cd "$REPO_ROOT/frontend" && ${as[@]+"${as[@]}"} node -e '
  const fs = require("fs"), path = require("path");
  let entries;
  try {
    const manifest = [
      "node_modules/playwright-core/browsers.json",
      ".next/standalone/node_modules/playwright-core/browsers.json",
    ].find((p) => fs.existsSync(p));
    if (!manifest) process.exit(0);
    entries = JSON.parse(fs.readFileSync(manifest, "utf8")).browsers;
  } catch { process.exit(0); }
  const dir = process.env.PLAYWRIGHT_BROWSERS_PATH || "";
  const wanted = { "chromium": "chromium", "chromium-headless-shell": "chromium_headless_shell" };
  const missing = [];
  for (const [name, prefix] of Object.entries(wanted)) {
    const entry = entries.find((e) => e.name === name);
    if (!entry) continue;
    if (!fs.existsSync(path.join(dir, `${prefix}-${entry.revision}`))) missing.push(`${prefix}-${entry.revision}`);
  }
  if (missing.length) console.log(missing.join(", "));
' 2>/dev/null || true)"
  if [ -n "$missing_browsers" ]; then
    echo "[update] ✗ Playwright browser(s) still missing after install: ${missing_browsers}"
    echo "[update]   expected under ${PLAYWRIGHT_BROWSERS_PATH}"
    echo "[update]   The landing prerender cannot run. Install them and re-run this update:"
    echo "[update]     cd ${REPO_ROOT}/frontend && npx playwright install chromium"
    return 1
  fi
}

# ── Shared recovery: reused for a smoke-check failure AND any earlier failure via the ERR trap
# below ─────────────────────────────────────────────────────────────────────────────────────
# FRONTEND_BUILT_FORWARD tracks whether the forward run reached the frontend build, so a failure
# before it (git pull, deps, SECRET_KEY heal, migrations) doesn't pay for a pointless rebuild of
# dist/ that was never touched — `git reset --hard` already restores the matching old SOURCE, and
# the old build artifacts on disk are still valid for it.
FRONTEND_BUILT_FORWARD=0

recover_to_previous() { # description [extra_note]
  local description="$1" extra_note="${2:-}" current recovery_failed=""
  # Recovery itself runs git/uv/npm commands that can fail; don't let a failure IN recovery
  # re-enter this function via the ERR trap below.
  trap - ERR
  # AND DON'T LET ONE END IT (#1361). `set -e` stayed on in here, so the first recovery step that
  # failed — the npm build, `ensure_playwright_browser` — ended the script before the services were
  # restarted and before the status was written: a failed update became an outage, with a status
  # file still saying `in-progress`. Every step below is tried, a failed one is named, and the
  # restart and the status always run. Each step shows the forward run's spinner or heartbeat
  # (#2170): a rebuild of minutes without either looked hung.
  set +e
  # ITS INSTALLS AND BUILDS RUN AS THE TREE'S OWNER TOO (#2238), with the HOME a run as that user
  # gives itself: after a legacy run's hardening step root's uv and npm left files in the venv,
  # node_modules and the build that the service user's next update could not replace.
  local as_owner=(${AS_TREE_OWNER[@]+"${AS_TREE_OWNER[@]}" env HOME="$REPO_ROOT"})
  current="$(${AS_TREE_OWNER_VIA_ROOT[@]+"${AS_TREE_OWNER_VIA_ROOT[@]}"} git rev-parse HEAD)"

  if [ "$current" = "$PREV_COMMIT" ]; then
    echo "[update] Nothing to roll back — still on ${PREV_COMMIT} (failure happened before the code moved)."
  else
    echo "[update] Rolling back code to ${PREV_COMMIT}…"
    ${AS_TREE_OWNER_VIA_ROOT[@]+"${AS_TREE_OWNER_VIA_ROOT[@]}"} git reset --hard "${PREV_COMMIT}" || recovery_failed+=" code-reset"
    restore_units || recovery_failed+=" units"
    update_step "Restoring the previous backend dependencies"
    ( cd backend && ${as_owner[@]+"${as_owner[@]}"} uv sync --frozen ) || { recovery_failed+=" backend-deps"; step_done failed; }
    if [ "$FRONTEND_BUILT_FORWARD" -eq 1 ]; then
      update_step "Putting the previous frontend back"
      if [ "$FRONTEND_ROUTE" != source ]; then
        # A BUNDLE ROUTE PUTS THE BUNDLE BACK AND BUILDS NOTHING (#1523, #2085): the previous
        # release's, which the forward run copied aside before it deployed the new one; without that
        # copy there is nothing to put back, and the step is named.
        if [ -d "$PREBUILT_ROLLBACK_DIR" ]; then
          { ${AS_TREE_OWNER_VIA_ROOT[@]+"${AS_TREE_OWNER_VIA_ROOT[@]}"} rm -rf "$REPO_ROOT/frontend/.next/standalone" \
              && ${AS_TREE_OWNER_VIA_ROOT[@]+"${AS_TREE_OWNER_VIA_ROOT[@]}"} mv "$PREBUILT_ROLLBACK_DIR" "$REPO_ROOT/frontend/.next/standalone"; } \
            || { recovery_failed+=" frontend-bundle"; step_done failed; }
        else
          recovery_failed+=" frontend-bundle"; step_done failed
        fi
      else
        ( cd frontend && ${as_owner[@]+"${as_owner[@]}"} npm ci --prefer-offline \
            && NEXT_TELEMETRY_DISABLED=1 NODE_OPTIONS=--max-old-space-size=1536 ${as_owner[@]+"${as_owner[@]}"} npm run build ) \
          || { recovery_failed+=" frontend-build"; step_done failed; }
      fi
      # The forward run's `npx playwright install` prunes older revisions; the reset above just
      # restored the OLD lockfile, so reconcile again or this rebuild dies exactly like the
      # forward one would have, taking the rollback down with it.
      update_step "Checking the PDF renderer's browser"
      ensure_playwright_browser ${as_owner[@]+"${as_owner[@]}"} || { recovery_failed+=" pdf-browser"; step_done failed; }
      if [ "$LANDING_ROUTE" != off ]; then
        update_step "Putting the previous landing page back"
      fi
      if [ "$LANDING_ROUTE" = release ]; then
        if [ -d "$LANDING_ROLLBACK_DIR" ]; then
          { ${AS_TREE_OWNER_VIA_ROOT[@]+"${AS_TREE_OWNER_VIA_ROOT[@]}"} rm -rf "$REPO_ROOT/landing/dist" \
              && ${AS_TREE_OWNER_VIA_ROOT[@]+"${AS_TREE_OWNER_VIA_ROOT[@]}"} mv "$LANDING_ROLLBACK_DIR" "$REPO_ROOT/landing/dist"; } \
            || { recovery_failed+=" landing-bundle"; step_done failed; }
        fi
      elif [ "$LANDING_ROUTE" = source ]; then
        # The commit its pages name, read by this script's git (#2284), not by the build's.
        ( cd landing && ${as_owner[@]+"${as_owner[@]}"} npm ci --prefer-offline \
            && PRERENDER_STRICT=1 NODE_OPTIONS=--max-old-space-size=1536 \
              BALANCE_LANDING_COMMIT="$(${AS_TREE_OWNER_VIA_ROOT[@]+"${AS_TREE_OWNER_VIA_ROOT[@]}"} git rev-parse -q --verify 'HEAD^{commit}' || true)" \
              ${as_owner[@]+"${as_owner[@]}"} npm run build ) \
          || { recovery_failed+=" landing-build"; step_done failed; }
      fi
    fi
  fi

  update_step "Restarting the services"
  restart_services || { recovery_failed+=" restart"; step_done failed; }
  step_done
  if [ -n "$recovery_failed" ]; then
    description="${description}; recovery steps that failed:${recovery_failed}"
  fi
  # THE COPY, NAMED WHERE THE OPERATOR LOOKS (#1930): in the status the app reports and in the
  # restore command, which without an argument restores what last-failed-update names. The record's
  # second line is the revision this failure left, which the next update's copy step checks. Written
  # as the tree's owner (#2262): root's redirect followed a link that user could put in its place. Its
  # output through root (#2738).
  if [ "$current" != "$PREV_COMMIT" ] && [ -n "${RESTORE_POINT:-}" ]; then
    local after
    after="$(cd "$REPO_ROOT/backend" && ${as_owner[@]+"${as_owner[@]}"} uv run python -c 'import sqlite3, sys; print("+".join(sorted(r for (r,) in sqlite3.connect(sys.argv[1]).execute("SELECT version_num FROM alembic_version"))) or "none")' "$DB_PATH" 2>/dev/null 3>&- 4>&-)" || after=""
    printf '%s\n%s\n' "$RESTORE_POINT" "$after" \
      | ${AS_TREE_OWNER_VIA_ROOT[@]+"${AS_TREE_OWNER_VIA_ROOT[@]}"} bash -c 'cat >"$1"' bash "$PRE_UPDATE_DIR/last-failed-update" \
      || echo "[update] ⚠ could not record the copy in $PRE_UPDATE_DIR/last-failed-update; name it to the restore command." >&2
    description="${description}; if a new migration caused it, restore the database copy from before the update: sudo bash ${REPO_ROOT}/scripts/restore_pre_update_snapshot.sh ${RESTORE_POINT}"
  fi
  CURRENT_STAGE="rolled-back"
  # NON-FATAL, and it is the last step for a reason: everything above has already put the machine
  # back. Under `set -e` a failure to RECORD that outcome used to abort this function right here,
  # leaving the status file saying `in-progress` and the explanation below unprinted — a rollback
  # that worked, reported as a rollback still running. Writing down what happened must never be
  # able to undo what happened.
  write_status "failed" "$description" || \
    echo "[update] ⚠ could not write the status file — the rollback itself completed." >&2

  echo "[update] ============================================================================"
  echo "[update] ❌ Update FAILED (${description})."
  if [ "$current" != "$PREV_COMMIT" ]; then
    echo "[update]    CODE rolled back to ${PREV_COMMIT}, but DATABASE MIGRATIONS were NOT reverted."
    echo "[update]    The older code starts on the newer schema (migrations are expand-only). Only if a"
    echo "[update]    new migration itself caused this failure, finish the rollback by restoring the"
    echo "[update]    pre-update snapshot with the one-command helper (it makes a safety copy first):"
    echo "[update]"
    if [ -n "${RESTORE_POINT:-}" ]; then
      echo "[update]        sudo bash ${REPO_ROOT}/scripts/restore_pre_update_snapshot.sh ${RESTORE_POINT}"
      echo "[update]"
      echo "[update]    That copy is the database from before this update, or from before the first of"
      echo "[update]    the failed updates since the last one that succeeded."
    else
      echo "[update]    There was no database file before this update, so there is no copy to restore."
    fi
  fi
  if [ -n "$extra_note" ]; then
    echo "[update]"
    echo "[update]    ${extra_note}"
  fi
  echo "[update]    See docs/self-hosting/backup-and-recovery.md → 'Finishing a rolled-back deploy'."
  echo "[update] ============================================================================"
}

on_error() {
  local line="$1" exit_code="$2" note=""
  # A SUBSHELL HANDS ITS FAILURE UP (#1569). Under `-E` a failing `( cd backend && … )` runs this
  # trap inside the subshell first; recovering there as well would run the rollback twice, the
  # first time from backend/. Leaving with the same code fails the subshell, and the script's own
  # trap then recovers once.
  [ "$BASH_SUBSHELL" -eq 0 ] || exit "$exit_code"
  step_done failed
  echo "[update] ✗ FAILED at line $line (exit $exit_code) during '${CURRENT_STAGE}' — attempting recovery…" >&2
  if [ "$CURRENT_STAGE" = "secret_heal" ]; then
    note="A SECRET_KEY heal was in progress when this failed. rotate_secret --auto is crash-safe by design (ADR-0012) — it backs up .env and stashes the new key before touching the DB, so a crash mid-heal leaves either the fully-old or fully-new state, never a torn one. Verify which one you're on before assuming anything is broken: docs/self-hosting/backup-and-recovery.md's rotation runbook."
  fi
  # THE BUTTON'S RUN IS THE ONE THAT MEETS A PRIVATE REPOSITORY (#1523): it pulls as `balance`, and
  # a credential kept for root is out of that user's reach. The rollback says where to fix that.
  local description="failed during ${CURRENT_STAGE} (line ${line}, exit ${exit_code})"
  if [ "$CURRENT_STAGE" = "pull" ]; then
    note="If the pull was refused for lack of access: it ran as '$(id -un)', and a private repository needs a read-only deploy key that user can read. How to set one up: ${READ_ACCESS}."
    # The card shows the status detail, not the journal, so the pointer goes into the detail too.
    description="${description}; if it was refused for lack of access, '$(id -un)' needs a read-only deploy key: ${READ_ACCESS}"
  fi
  # WHAT ALEMBIC REFUSED, IN ITS OWN WORDS (#1997). An upgrade floor stops the run before its first
  # migration and says what to do, and the status said only "failed during migrate". Alembic prints
  # a refusal last, after `FAILED: `; the migrate step keeps its output in MIGRATE_LOG.
  if [ "$CURRENT_STAGE" = "migrate" ] && [ -s "${MIGRATE_LOG:-}" ]; then
    local refused
    refused="$(sed -n '/^FAILED: /,$p' "$MIGRATE_LOG" | sed '1s/^FAILED: //' | tr '\n' ' ' | sed 's/[[:space:]]*$//')"
    [ -z "$refused" ] || description="${description}; Alembic refused: ${refused}"
    rm -f "$MIGRATE_LOG"
  fi
  recover_to_previous "$description" "$note"
  exit "$exit_code"
}
# THE BRANCH BRAKE, BEFORE ANYTHING MOVES (#1362). The backend unit refuses to start from a named
# branch other than main (`scripts.check_live_branch`, its ExecStartPre), and this script would
# first pull that branch, migrate the database to its schema and then restart into the refusal —
# a migration the rollback below cannot take back. So the same check runs here, before the
# snapshot, the pull and the migration, and a refusal leaves everything as it was. It sits before
# the ERR trap on purpose: there is nothing to recover. A tree without its venv is not braked
# here, the brake's own rule for a tree it cannot read. The brake refuses a detached HEAD, a
# dirty main and a main holding commits origin/main does not as well; a main merely behind
# origin/main is what an update is for, and passes.
if [ -x backend/.venv/bin/python ] && ! ( cd backend && .venv/bin/python -m scripts.check_live_branch ); then
  CURRENT_STAGE="branch_brake"
  write_status "failed" "refused by the live-branch brake: the tree is not a clean main that origin/main holds; nothing was pulled, migrated or restarted" || true
  echo "[update] ✗ Refused before anything moved, for the reason above: put the tree back on a clean main and run the update again." >&2
  exit 1
fi
# A BUNDLE NAMED FOR THIS RUN THAT THE HELPER WOULD REFUSE, before anything moves (#2237): its
# frontend step refused it after the pull and rolled the update back. A recorded one is built instead
# (choose_routes); this one the operator named for the run, so the run stops and says why.
if [ -n "${BALANCE_PREBUILT_FRONTEND:-}" ]; then
  NAMED_ANSWER=0
  bash "$REPO_ROOT/scripts/install_prebuilt_bundle.sh" --verifiable --source "$BALANCE_PREBUILT_FRONTEND" || NAMED_ANSWER=$?
  if [ "$NAMED_ANSWER" -eq 3 ]; then
    write_status "failed" "the release bundle BALANCE_PREBUILT_FRONTEND names is checked only with the GitHub CLI logged in; nothing was pulled, migrated or restarted" || true
    echo "[update] ✗ Refused before anything moved: log the GitHub CLI in as '$(id -un)' (gh auth login), or run without BALANCE_PREBUILT_FRONTEND." >&2
    exit 1
  fi
fi

trap 'on_error $LINENO $?' ERR

update_step "Starting" starting

# Consistent pre-update database snapshot (safe while the app keeps writing via
# WAL). Gives a rollback point if a new migration turns out to be the problem.
# PRIVATE FROM THE MOMENT IT EXISTS (#1596). The snapshot is the whole ledger, and VACUUM INTO
# creates it with the umask of whatever started this script: the in-app button starts it in a
# transient unit without the UMask=0077 of the service, so it came out 0644, with only the mode
# of backend/data between it and every other account. The umask is set in the snapshot process
# alone, below. backend/tests/test_files_with_data_are_private.py runs this block.
# THE COPY A RESTORE NEEDS (#1930). The database is the one the app reads, found as install.sh finds
# it; one elsewhere got no copy and was migrated all the same, and with no SQLite file to copy
# nothing moves. The copy's name carries the database's revision. RESTORE_POINT is the copy the
# failure message names: this run's, unless a failed update named one before (last-failed-update)
# and the database still holds that failure's mark: at the revision the failure left it at, and
# unlike that copy in revision or schema (a migration that failed halfway can leave a table behind
# and the revision where it was: SQLite's DDL is not transactional to Alembic). A record the
# database has moved past is dropped here, and a restore, an installer's migration and an update
# that succeeds clear it, so a later failure never names a copy older than the use since. Pruning
# keeps the five newest, that copy, and the newest taken at another revision than the database's now.
# ENCRYPTED (#2081), through the backend's own module and this installation's key as `.env` holds it
# (a placeholder the heal below replaces wraps the copies again): the plaintext step is a 0600 file
# beside the copy, gone once it is written, and the copy a failure named is read decrypted the same way.
PRE_UPDATE_DIR="$REPO_ROOT/backend/data/backups/pre-update"
RESTORE_POINT=""
if ! DB_PATH="$(bash "$REPO_ROOT/scripts/database_path.sh")"; then
  CURRENT_STAGE="backup"
  write_status "failed" "DATABASE_URL names no SQLite file, so there is no pre-update copy; nothing was pulled, migrated or restarted" || true
  echo "[update] ✗ DATABASE_URL names no SQLite file this update can copy, so nothing was pulled or migrated. Back the database up and migrate it yourself." >&2
  exit 1
elif [ -f "$DB_PATH" ]; then
  echo "[update] Pre-update database backup…"
  mkdir -p "$PRE_UPDATE_DIR"
  if RESTORE_POINT="$(cd backend && uv run python - "$DB_PATH" "$PRE_UPDATE_DIR" "$STAMP" <<'PY'
import os, sqlite3, sys
from pathlib import Path
from app.services import backup_cipher
from scripts.backup_copy import installation_secret_key
os.umask(0o077)
db, folder, stamp = sys.argv[1:4]
key = installation_secret_key()
def state(path):
    con = sqlite3.connect(path)
    try:
        try:
            revision = "+".join(sorted(r for (r,) in con.execute("SELECT version_num FROM alembic_version"))) or "none"
        except sqlite3.OperationalError:
            revision = "none"
        return revision, con.execute("SELECT type, name, sql FROM sqlite_master ORDER BY type, name").fetchall()
    finally:
        con.close()
def unlike_now(path):
    try:
        with backup_cipher.opened(Path(path), secret_key=key) as plain:
            return state(str(plain)) != now
    except (sqlite3.Error, ValueError):
        return False
now = state(db)
revision = "".join(c if c.isalnum() or c in "_+-" else "-" for c in now[0])
copy = os.path.join(folder, f"balance_{stamp}_{revision}.db")
backup_cipher.snapshot(Path(db), Path(copy), secret_key=key)
print(f"  saved {copy} (revision {revision})", file=sys.stderr)
record = os.path.join(folder, "last-failed-update")
try:
    with open(record, encoding="utf-8") as lines:
        named, after = (lines.read().splitlines() + ["", ""])[:2]
except OSError:
    named, after = "", ""
restore_point = named if os.path.isfile(named) and after == now[0] and unlike_now(named) else copy
if restore_point == copy and os.path.exists(record):
    os.remove(record)
copies = sorted((n for n in os.listdir(folder) if n.startswith("balance_") and n.endswith(".db")), reverse=True)
keep = {copy, restore_point}
keep.update([os.path.join(folder, n) for n in copies if n[len("balance_") + len(stamp) + 1 : -3] != revision][:1])
for name in copies[5:]:
    if os.path.join(folder, name) not in keep:
        os.remove(os.path.join(folder, name))
print(restore_point)
PY
  )"; then
    echo "  the copy a restore would put back: $RESTORE_POINT"
  else
    # NO SNAPSHOT, NO MIGRATION (#1847). The exact-money migration changes how every amount is
    # stored, and this snapshot is the way back from a migration that went wrong; the daily backup
    # can be a day old. So a failed snapshot stops the update here, before the pull and the
    # migration, with nothing moved — the way the branch brake above stops it.
    CURRENT_STAGE="backup"
    write_status "failed" "the pre-update database backup failed; nothing was pulled, migrated or restarted" || true
    echo "[update] ✗ The pre-update database backup failed, so nothing was pulled or migrated. Check the free space and permissions of backend/data/backups/pre-update, then run the update again." >&2
    exit 1
  fi
fi

update_step "Pulling latest code" pull
# A PULL THAT ASKS NOTHING (#2084). In a terminal the spinner redraws its line every tenth of a
# second, so a login or a host key that git or ssh asked for there was erased at once, and the step
# turned on while the run waited for an answer nobody saw. The button's run has no terminal to ask
# on; now no run asks: a missing credential fails here at once, and on_error points at the deploy
# key. The ssh command stays the one git would run, BatchMode after it: GIT_SSH_COMMAND, else the
# deploy key's core.sshCommand, else a GIT_SSH program (#2170; it was passed over for plain ssh).
PULL_SSH="${GIT_SSH_COMMAND:-$(git config --get core.sshCommand || true)}"
[ -n "$PULL_SSH" ] || PULL_SSH="$(printf '%q' "${GIT_SSH:-ssh}")"
PULL_SSH="$PULL_SSH -o BatchMode=yes"
if [ "${UPDATE_CHANNEL,,}" = main ]; then
  GIT_TERMINAL_PROMPT=0 GIT_SSH_COMMAND="$PULL_SSH" git pull --ff-only
else
  # THE NEWEST RELEASE, AND NEVER BACK (#2085). The fetch brings the tags of what it brings. `main`
  # is fast-forwarded to the release's commit, never left on a detached tag, which the backend unit
  # refuses (#1362). A main on the release runs every later step again, as after the no-op pull
  # this replaced, so a run killed after its move (#1569) finishes. A main past it, because it
  # followed main before #2085 (its database may carry a migration the release's code cannot start
  # on), stays where it is: nothing to update, and nothing restarted.
  GIT_TERMINAL_PROMPT=0 GIT_SSH_COMMAND="$PULL_SSH" git fetch origin
  RELEASE_SLUG="$(release_slug)"
  RELEASE_TAG="$(newest_release_tag)"
  if [ -z "$RELEASE_TAG" ]; then
    git merge --ff-only origin/main
  elif [ "$(git rev-parse HEAD)" = "$(git rev-parse "$RELEASE_TAG^{commit}")" ]; then
    echo "[update] Already on ${RELEASE_TAG}, the newest release: its steps run again, so an interrupted update finishes."
  elif git merge-base --is-ancestor "$RELEASE_TAG" HEAD; then
    step_done
    echo "[update] This install is past ${RELEASE_TAG}, the newest release, and stays where it is until a newer one: nothing to update."
    CURRENT_STAGE="done"; write_status "ok" || true
    exit 0
  else
    echo "[update] Moving to ${RELEASE_TAG}, the newest release"
    git merge --ff-only "$RELEASE_TAG^{commit}"
  fi
fi
choose_routes

update_step "Checking uv against the version install.sh pins" deps
# UV AT THE VERSION CI PINS (#1366), read from the install.sh this pull brought, so a release that
# moves the pin moves this box with it. install.sh puts that uv in /usr/local/bin as root; this
# script runs as the service user, who cannot write there. So a uv on another version is replaced
# by the pinned one, from Astral's release archive of exactly that version, into backend/.uv-bin:
# service-owned, git-ignored and first on the PATH (set above), so every later uv call in this run,
# the rollback's included, and every later update find it. The archive is unpacked only when its
# sha256 is the one install.sh pins for this machine (#1756); nothing downloaded is run as a script.
# A fetch or a hash that fails fails the update, which rolls back as at any other step. The
# `|| true`s keep a failing probe inside `$(...)` from firing the inherited ERR trap in a subshell
# (`set -E`); the comparison is what decides.
UV_VERSION="$(sed -n 's/^UV_VERSION=//p' install.sh 2>/dev/null | head -n 1 || true)"
if [ -n "$UV_VERSION" ] && [ "$(uv --version 2>/dev/null | awk '{print $2}' || true)" != "$UV_VERSION" ]; then
  echo "[update] Installing uv ${UV_VERSION}, the version install.sh pins…"
  case "$(uname -m)" in
    x86_64) UV_TRIPLE=x86_64-unknown-linux-gnu; UV_PIN_LINE=UV_SHA256_X86_64 ;;
    aarch64 | arm64) UV_TRIPLE=aarch64-unknown-linux-gnu; UV_PIN_LINE=UV_SHA256_AARCH64 ;;
    *) echo "[update] ✗ install.sh pins uv for x86_64 and aarch64 only; this box is $(uname -m)" >&2; false ;;
  esac
  UV_SHA256="$(sed -n "s/^${UV_PIN_LINE}=//p" install.sh 2>/dev/null | head -n 1 || true)"
  UV_TMP="$(mktemp -d)"
  curl -fLsS -o "$UV_TMP/uv.tar.gz" \
    "https://github.com/astral-sh/uv/releases/download/${UV_VERSION}/uv-${UV_TRIPLE}.tar.gz"
  if [ -z "$UV_SHA256" ] || ! echo "${UV_SHA256}  $UV_TMP/uv.tar.gz" | sha256sum --check --status; then
    echo "[update] ✗ the uv ${UV_VERSION} archive does not have the sha256 install.sh pins (${UV_PIN_LINE})" >&2
    rm -rf "$UV_TMP"
    false
  fi
  tar -xzf "$UV_TMP/uv.tar.gz" -C "$UV_TMP"
  mkdir -p "$REPO_ROOT/backend/.uv-bin"
  install -m 0755 "$UV_TMP/uv-${UV_TRIPLE}/uv" "$UV_TMP/uv-${UV_TRIPLE}/uvx" "$REPO_ROOT/backend/.uv-bin/"
  rm -rf "$UV_TMP"
  hash -r
  if [ "$(uv --version 2>/dev/null | awk '{print $2}' || true)" != "$UV_VERSION" ]; then
    echo "[update] ✗ uv ${UV_VERSION} is required; found '$(uv --version 2>&1 || true)' at $(command -v uv || true)" >&2
    false
  fi
fi

update_step "Syncing backend dependencies" deps
( cd backend && uv sync --frozen )

update_step "Healing a placeholder SECRET_KEY (if any)" secret_heal
# An install still carrying the repo placeholder key gets a real one minted here, re-encrypting
# the SECRET_KEY-derived secrets (2FA, notification targets) BEFORE the hardened startup validator
# runs on restart — so the update never bricks the boot. Idempotent: a no-op once the key is real.
( cd backend && uv run python -m scripts.rotate_secret --auto )

update_step "Removing any unevaluated defaults from .env" env_heal
# Lines holding source text rather than a path (`BASE_DIR / "data" / …`), written by an older
# .env.example generator. config.py substitutes the correct default and warns about them on every
# process start — several times per update. Dead lines; this deletes them, .env backed up first.
# `|| true`: the app boots either way, so a cosmetic repair may never stop an update.
( cd backend && uv run python -m scripts.heal_env_defaults --auto ) || true

update_step "Ensuring the self-hosted Scalar API-docs bundle is present" scalar_assets
bash backend/scripts/install_scalar_assets.sh || true

update_step "Running database migrations" migrate
# Kept for on_error, which puts a refusal into the status (#1997); `tee` still shows it as it comes,
# and pipefail hands Alembic's exit on.
MIGRATE_LOG="$(mktemp)"
( cd backend && uv run alembic upgrade head ) 2>&1 | tee "$MIGRATE_LOG"
rm -f "$MIGRATE_LOG"

update_step "Building frontend" frontend_build
FRONTEND_BUILT_FORWARD=1
rm -rf "$LANDING_ROLLBACK_DIR" # a copy a killed run left is not this run's way back
# An update takes the route choose_routes picked: the release's own bundle for this machine
# (#2085), or the artefact PREBUILT_FRONTEND names (a version, a URL or a tarball); the helper
# verifies its checksum and unpacks it, and nothing is built here. Else it builds from source.
#
# THE HEAP CAP BELOW DOES NOT DECIDE WHETHER THE BUILD FITS, whatever this comment used to claim.
# Measured under real cgroups at 2 CPUs with swap forbidden: the cap changes the peak by ~73 MB,
# because the memory is Turbopack's native allocation, not V8's heap. The build needs ~1.6 GB
# typical against a 3 GB requirement; the gap is run-to-run spread, not headroom to spend.
if [ "$FRONTEND_ROUTE" != source ]; then
  echo "[update] Deploying the ready-made frontend bundle (no build on this host)…"
  # The bundle serving now, copied aside for a rollback on this route (#1523): under a second name
  # until the copy is whole, so a copy cut short is never what a rollback puts back.
  rm -rf "$PREBUILT_ROLLBACK_DIR" "$PREBUILT_ROLLBACK_DIR.partial"
  if [ -d "$REPO_ROOT/frontend/.next/standalone" ]; then
    cp -a "$REPO_ROOT/frontend/.next/standalone" "$PREBUILT_ROLLBACK_DIR.partial"
    mv "$PREBUILT_ROLLBACK_DIR.partial" "$PREBUILT_ROLLBACK_DIR"
  fi
  # --match-tree: only a bundle built from the frontend this update moved to goes in (a recorded
  # artefact was recorded at install time). The helper refuses any other before it swaps anything,
  # and the ERR trap rolls the code back.
  if [ "$FRONTEND_ROUTE" = release ]; then
    BALANCE_REPO_SLUG="$RELEASE_SLUG" bash "$REPO_ROOT/scripts/install_prebuilt_bundle.sh" --version "${RELEASE_TAG#v}" --match-tree
  else
    bash "$REPO_ROOT/scripts/install_prebuilt_bundle.sh" --source "$PREBUILT_FRONTEND" --match-tree
  fi
  # The packages an earlier build left belong to no bundle that serves (#2085), and the PDF
  # renderer's browser below, and the landing prerender, take their Playwright from them first:
  # the browser would be the old one's, not the one this bundle looks for.
  rm -rf "$REPO_ROOT/frontend/node_modules"
else
  # No telemetry (#1961): `next build` reports usage to Vercel unless this is set.
  ( cd frontend && npm ci --prefer-offline && NEXT_TELEMETRY_DISABLED=1 NODE_OPTIONS=--max-old-space-size=1536 npm run build )
fi

if [ "$LANDING_ROUTE" != off ]; then
  update_step "Building landing page (with SEO prerender)" landing_build
fi
# The landing SEO prerender (landing/scripts/prerender.mjs) reuses the frontend's Playwright
# Chromium. Point at it and build strict, so an update can't silently ship a stale or
# client-only (no-SEO) landing. Runs after the frontend `npm ci` above, which installs the
# Playwright package the prerender imports. The browser is reconciled with the landing off too:
# PDF export runs on it.
export PLAYWRIGHT_BROWSERS_PATH="$REPO_ROOT/frontend/.playwright-browsers"

ensure_playwright_browser

if [ "$LANDING_ROUTE" = release ]; then
  # The release's landing (#2085), the one serving copied aside first, as the dashboard above.
  echo "[update] Deploying the ready-made landing page of ${RELEASE_TAG} (no build on this host)…"
  rm -rf "$LANDING_ROLLBACK_DIR" "$LANDING_ROLLBACK_DIR.partial"
  if [ -d "$REPO_ROOT/landing/dist" ]; then
    cp -a "$REPO_ROOT/landing/dist" "$LANDING_ROLLBACK_DIR.partial"
    mv "$LANDING_ROLLBACK_DIR.partial" "$LANDING_ROLLBACK_DIR"
  fi
  BALANCE_REPO_SLUG="$RELEASE_SLUG" bash "$REPO_ROOT/scripts/install_prebuilt_bundle.sh" --landing --version "${RELEASE_TAG#v}" --match-tree
elif [ "$LANDING_ROUTE" = source ]; then
  # The commit its pages name, read by this script's git (#2284), not by the build's. `|| true`: a
  # failed read is no error of the update; the build then asks git itself.
  ( cd landing && npm ci --prefer-offline && PRERENDER_STRICT=1 NODE_OPTIONS=--max-old-space-size=1536 \
      BALANCE_LANDING_COMMIT="$(git rev-parse -q --verify 'HEAD^{commit}' || true)" npm run build )
fi

# Auto-migrate a legacy root install to the hardened non-root sandboxed setup, and keep the
# installed unit files in step with the repo. Idempotent: once hardened, subsequent runs (now as
# the non-root 'balance' user) detect the state and no-op. On the FIRST migration the backend
# still runs as root, so this has the privilege to create the user, chown and install units.
update_step "Applying hardened service setup (idempotent)" harden
if ! bash "$REPO_ROOT/scripts/migrate_to_hardened_service.sh"; then
  echo "  ⚠ hardening migration reported an issue (continuing; the smoke check + rollback below"
  echo "    are the safety net — a legacy root install keeps running on its existing units)."
fi
# AFTER THAT STEP ROOT'S GIT RUNS AS THE TREE'S OWNER (#2220). On a legacy install's first migration
# it gave the tree, .git included, to the service user, and root's git refuses a repository it does
# not own: the rollback's rev-parse and reset failed and left the new code after a failed update, and
# no deploy tag was written. As the owner git needs no exception, on any git version.
# IN A SESSION OF ITS OWN, AND NOT ON ROOT'S TERMINAL (#2733): `runuser -u` keeps root's controlling
# terminal, and a hook or a build script of that user's tree could push keystrokes into root's shell
# with it (TIOCSTI). `setsid -w` starts it with no controlling terminal and waits for its exit
# status; from here on this run's input is /dev/null, so no command it starts has root's terminal
# as its input.
# ITS OUTPUT NOT ROOT'S TERMINAL EITHER, WHERE ROOT NEED NOT SEE IT LIVE (#2736): an interactive
# shell opens its terminal for reading and writing, so through a command's stdout or stderr a process
# of that user's could read what root types while it runs. AS_TREE_OWNER_VIA_ROOT runs the command
# as the owner with its stdout and its stderr in two files of root's, shown after it ends, each on
# its own stream: the git calls, the smoke check and the removals below, and since #2738 the status
# writes, the record of the database copy, the rollback's put-back of the bundle and the landing
# page and the database owner's count. Only the builds keep root's terminal, whose live output root
# wants (docs/rules/security.md). A file of root's it cannot make runs nothing and fails: no command
# of the owner's on root's terminal in its place.
owner_output_via_root() { # command…
  local out err status=0
  out="$(mktemp)" || return 1
  if ! err="$(mktemp)"; then
    rm -f "$out"
    return 1
  fi
  "$@" >"$out" 2>"$err" 3>&- 4>&- || status=$?
  cat "$out"
  cat "$err" >&2
  rm -f "$out" "$err"
  return "$status"
}
AS_TREE_OWNER=()
AS_TREE_OWNER_VIA_ROOT=()
if [ "$(id -u)" -eq 0 ] \
  && [ "$(stat -c %u "$REPO_ROOT/.git" 2>/dev/null || echo unknown)" = "$(id -u "$SERVICE_USER" 2>/dev/null || echo none)" ]; then
  AS_TREE_OWNER=(setsid -w runuser -u "$SERVICE_USER" --)
  AS_TREE_OWNER_VIA_ROOT=(owner_output_via_root "${AS_TREE_OWNER[@]}")
  exec </dev/null
fi

# Remove the directories the service was never allowed to write, once nothing points at them.
#
# Receipts used to live in `backend/storage/attachments/` and the Enable Banking key in
# `backend/certs/`. Both sit outside the sandbox — only `backend/.env` and `backend/data` are
# writable — so uploading either failed on every hardened install. The backend copies what is
# already on disk into `backend/data/` a couple of minutes after it starts; it cannot delete the
# originals, because deleting there is exactly what the sandbox forbids. This can: it runs outside
# the namespace, as the service user.
#
# IT DOES NOTHING UNTIL THE COPY IS PROVEN. On the update that ships the move the relocation has
# not run yet — it fires after the restart below — so the first pass says so and leaves everything
# in place. The second update finds no row pointing at the old tree and removes it.
#
# No `|| true` anywhere in here. A check that cannot be completed must leave the files alone: the
# failure mode of getting this wrong is deleting somebody's only copy of a receipt.
#
# EVERY FILE THE APP STILL USES, BY DEVICE AND INODE (data folder, database): what the data folder,
# the database, the .env itself and every file or folder the .env may point elsewhere (the key, the
# bank session, the report archive and share folder, the SMTP password file, the landing build, and
# the dashboard's TLS certificate, key and authority) reach, links followed, one `%D:%i` per line.
# A relative path is relative to the directory of the service that reads it: backend/ for the
# backend's; the three TLS files are walked from every folder that reads them — backend/ (Settings ->
# System reads the certificate and authority), frontend/ (`node server.mjs`) and the bundle the
# service runs, frontend/.next/standalone/ (its server.mjs moves there before it reads them).
# Fails on a .env it cannot read —
# `env_value` reads such a file as empty, which would leave every configured path out — and on a
# walk that fails.
used_file_inodes() {
  local env_file="$REPO_ROOT/backend/.env" used="" key="" paths=("$1" "$2" "$REPO_ROOT/backend/.env")
  [ -r "$env_file" ] || return 1
  for key in ENABLE_BANKING_CERT_PATH ENABLE_BANKING_SESSION_FILE REPORT_ARCHIVE_DIR \
    REPORT_SHARE_MOCK_DIR SMTP_PASS_FILE LANDING_DIST_PATH; do
    paths+=("$(env_value "$env_file" "$key")")
  done
  for key in TLS_CERT_FILE TLS_KEY_FILE TLS_CA_FILE; do
    used="$(env_value "$env_file" "$key")"
    paths+=("$used")
    if [ -n "$used" ] && [[ "$used" != /* ]]; then
      paths+=("$REPO_ROOT/frontend/$used" "$REPO_ROOT/frontend/.next/standalone/$used")
    fi
  done
  for used in "${paths[@]}"; do
    [ -n "$used" ] || continue
    [[ "$used" == /* ]] || used="$REPO_ROOT/backend/$used"
    if [ -e "$used" ]; then find -L "$used" -printf '%D:%i\n' || return 1; fi
  done
}

# The `%D:%i` lines two lists share, and a failure when sorting or comparing them fails: a sort
# that breaks (a full TMPDIR on a large walk) prints nothing, which would read as "nothing shared"
# and let the tree go. Each step is its own assignment, so its exit status is not lost.
shared_inodes() {
  local first="" second=""
  first="$(printf '%s\n' "$1" | sort -u)" && second="$(printf '%s\n' "$2" | sort -u)" \
    && comm -12 <(printf '%s\n' "$first") <(printf '%s\n' "$second")
}

# `1` when a mount point lies at or below one of the roots given, and a failure when the mount
# table cannot be read: a mount point is invisible to `find -type l` (a bind mount of the data
# folder on the same file system included), and `rm -rf` descends into what is mounted there.
# Each is read from the mount table, its octal escapes undone.
mounts_below() {
  local mount_point="" root="" found=""
  [ -r /proc/self/mountinfo ] || return 1
  while read -r _ _ _ _ mount_point _; do
    # `\0` before each escape: `%b` reads `\0nnn`, so a `\040` before a digit stays a blank.
    mount_point="$(printf '%b' "${mount_point//\\/\\0}")"
    for root in "$@"; do
      if [ -n "$root" ] && [[ "$mount_point/" == "$root/"* ]]; then
        found=1
      fi
    done
  done < /proc/self/mountinfo
  printf '%s' "$found"
}

cleanup_legacy_write_targets() {
  local legacy_attachments="$REPO_ROOT/backend/storage"
  local legacy_certs="$REPO_ROOT/backend/certs"
  # The file the app runs on, as resolved for the pre-update copy (#2234): a stale default
  # balance.db beside a DATABASE_URL elsewhere answered 0 and cost live receipts.
  local db="${DB_PATH:-}"
  # Where the app writes now, by scripts/database_path.sh's rule (#2262).
  local data="${BALANCE_DATA_DIR:-$REPO_ROOT/backend/data}"

  if [ ! -d "$data/attachments" ] && [ ! -d "$data/certs" ]; then
    echo "  · nothing has moved into backend/data/ yet — leaving the old directories alone."
    return 0
  fi

  if [ -d "$legacy_attachments" ]; then
    # THE APP'S OWN ANSWER (#2260): every row resolved as the app resolves it, inside the tree
    # this deletes or not. A `LIKE 'storage/attachments/%'` read the stored string and counted 0
    # for a row naming the tree by an absolute path. Run by its path under `-I`, so it imports
    # nothing of the app; it opens the database read-only, and any doubt is a non-zero exit.
    local python="$REPO_ROOT/backend/.venv/bin/python"
    local counter="$REPO_ROOT/backend/scripts/legacy_attachment_rows.py"
    # A database or data folder that lives inside the old tree goes with it: never remove that.
    # Each path both resolved and as spelled (`-s`, links not followed), as points_into() reads a
    # row: a database reached through a link inside the old tree is inside it too, and `rm -rf`
    # would take the link the service opens it by.
    local legacy_real="" data_real="" db_real="" legacy_spelled="" data_spelled="" db_spelled=""
    legacy_real="$(realpath -m -- "$legacy_attachments" 2>/dev/null)" || legacy_real=""
    legacy_spelled="$(realpath -m -s -- "$legacy_attachments" 2>/dev/null)" || legacy_spelled=""
    data_real="$(realpath -m -- "$data" 2>/dev/null)" || data_real=""
    data_spelled="$(realpath -m -s -- "$data" 2>/dev/null)" || data_spelled=""
    if [ -n "$db" ]; then
      db_real="$(realpath -m -- "$db" 2>/dev/null)" || db_real=""
      db_spelled="$(realpath -m -s -- "$db" 2>/dev/null)" || db_spelled=""
    fi
    # The data folder's own certs/ and attachments/ resolved too: either may be a link into the
    # old tree, and `rm -rf` would take the Enable Banking key or every new receipt with it.
    local certs_real="" attachments_real=""
    certs_real="$(realpath -m -- "$data/certs" 2>/dev/null)" || certs_real=""
    attachments_real="$(realpath -m -- "$data/attachments" 2>/dev/null)" || attachments_real=""
    local lives_inside="" lived="" root=""
    for lived in "$data_real" "$data_spelled" "$db_real" "$db_spelled" "$certs_real" "$attachments_real"; do
      for root in "$legacy_real" "$legacy_spelled"; do
        if [ -n "$lived" ] && [ -n "$root" ] && [[ "$lived/" == "$root/"* ]]; then
          lives_inside=1
        fi
      done
    done
    # A link below the old tree may be how a database or a data folder is reached from elsewhere
    # (`/x -> backend/storage/linked -> /disk`): neither its resolved nor its spelled path names the
    # tree, and `rm -rf` would take the link. So any link below it keeps the tree, and so does a
    # tree that is itself a link: a configured path spelled through it
    # (`REPORT_ARCHIVE_DIR=…/backend/storage/reports`) would dangle once the link is gone.
    local inner_link=""
    inner_link="$(find "$legacy_attachments" -mindepth 1 -type l -print -quit 2>/dev/null)" || inner_link="?"
    # A mount point at or below the old tree; an unreadable mount table is doubt.
    local inner_mount=""
    inner_mount="$(mounts_below "$legacy_real" "$legacy_spelled")" || inner_mount="?"
    # EVERY FILE THE APP STILL USES, BY DEVICE AND INODE: a path compare misses a bind mount whose
    # SOURCE lies in the old tree (the mount table names only where it is mounted), a link to a
    # single file in it (data/certs/balance.pem -> backend/storage/keys/…), a link from deeper in
    # the data folder (data/backups -> backend/storage/…) and a hard link. So every file the app
    # still uses (`used_file_inodes`) is set beside what the old tree holds; an unreadable .env, one
    # shared inode, or a walk that fails, keeps the tree.
    local shared="" used_inodes="" legacy_inodes="" both=""
    if used_inodes="$(used_file_inodes "$data" "$db")" \
      && legacy_inodes="$(find "$legacy_attachments" -printf '%D:%i\n')" \
      && both="$(shared_inodes "$used_inodes" "$legacy_inodes")"; then
      if [ -n "$both" ]; then
        shared=1
      fi
    else
      shared="?"
    fi
    if [ -z "$legacy_real" ] || [ -z "$legacy_spelled" ] || [ -z "$data_real" ] || [ -z "$data_spelled" ] \
      || [ -z "$certs_real" ] || [ -z "$attachments_real" ] \
      || { [ -n "$db" ] && { [ -z "$db_real" ] || [ -z "$db_spelled" ]; }; }; then
      echo "  · could not resolve where the old tree, the data folder or the database live — keeping backend/storage/."
    elif [ -n "$lives_inside" ]; then
      echo "  · the database, the data folder or its certs/ or attachments/ lives inside backend/storage/ — keeping it."
    elif [ -L "$legacy_attachments" ]; then
      echo "  · backend/storage/ is itself a link a configured path may be spelled through — keeping it."
    elif [ -n "$inner_link" ]; then
      echo "  · backend/storage/ holds a link something may be reached through — keeping it."
    elif [ -n "$inner_mount" ]; then
      echo "  · backend/storage/ holds a mount point, or the mount table could not be read — keeping it."
    elif [ -n "$shared" ]; then
      echo "  · a file the app uses is also reached through backend/storage/ (a bind mount, a link or a hard link), or that could not be checked — keeping it."
    elif [ ! -x "$python" ] || [ ! -f "$counter" ]; then
      echo "  · the backend's Python or its row counter is missing, so the old attachment tree cannot be proven unused — keeping it."
    elif [ -z "$db" ]; then
      echo "  · the update resolved no database — keeping the old attachment tree."
    elif [ ! -f "$db" ]; then
      echo "  · no database at the resolved path — keeping the old attachment tree."
    else
      # As the database file's owner when root runs this: even a read-only open of a WAL database
      # creates its -wal and -shm, and root-owned ones lock the service out of its own database.
      # An owner it cannot name is doubt, and doubt keeps the tree.
      local still_there db_owner="" as_db_owner=()
      if [ "$(id -u)" -eq 0 ]; then
        # `-L`: the owner of the file a link points at, the file the service opens.
        db_owner="$(stat -L -c '%U' "$db" 2>/dev/null)" || db_owner=""
        if [ -n "$db_owner" ] && [ "$db_owner" != "UNKNOWN" ] && [ "$db_owner" != "root" ]; then
          # Its stderr through root too (#2738); its count comes back on stdout.
          as_db_owner=(owner_output_via_root setsid -w runuser -u "$db_owner" --)
        fi
      fi
      if [ "$(id -u)" -eq 0 ] && { [ -z "$db_owner" ] || [ "$db_owner" = "UNKNOWN" ]; }; then
        still_there="no-owner"
      # The old tree's devices and inodes go in on stdin, the walk `shared` above already made:
      # a row outside the tree by every spelling still counts when its file is one the tree holds.
      elif ! still_there="$(${as_db_owner[@]+"${as_db_owner[@]}"} "$python" -I "$counter" "$db" --base-dir "$REPO_ROOT/backend" --root "$legacy_attachments" --tree-inodes - <<<"$legacy_inodes")"; then
        still_there="unknown"
      elif ! [[ "$still_there" =~ ^[0-9]+$ ]]; then
        still_there="unknown"
      fi
      if [ "$still_there" = "0" ]; then
        # Inside the `if`, so a removal that fails half way (a busy or read-only file) is reported
        # and the update goes on, instead of the ERR trap rolling back an update that succeeded.
        # As the tree's owner on root's run past the hardening step (#2735), the checks above
        # root's: a removal the owner cannot make keeps the tree, and root never makes it instead.
        if ${AS_TREE_OWNER_VIA_ROOT[@]+"${AS_TREE_OWNER_VIA_ROOT[@]}"} rm -rf "$legacy_attachments"; then
          echo "  · removed backend/storage/ — every receipt now lives under backend/data/."
        else
          echo "  · could not remove all of backend/storage/ — what is left stays until a later update."
        fi
      elif [ "$still_there" = "no-owner" ]; then
        echo "  · cannot name the database file's owner to count as — keeping backend/storage/."
      elif [ "$still_there" = "unknown" ]; then
        echo "  · could not judge every attachment row — keeping backend/storage/."
      else
        echo "  · $still_there receipt(s) still point at backend/storage/ — keeping it until they move."
      fi
    fi
  fi

  if [ -d "$legacy_certs" ] && [ -f "$data/certs/balance.pem" ]; then
    # Only when the key is demonstrably in its new home AND the configured path agrees, so a
    # half-finished relocation never costs somebody their bank link. The path is the one the app
    # reads (#2221): any line used to count, an earlier one than the app's included.
    # Every file the app still uses by device and inode, as for backend/storage/: a data/certs/ or
    # a balance.pem that is a link or a hard link into backend/certs/ is the old file, and so is a
    # configured path that only spells data/certs (`…/data/certs/../../certs/balance.pem`) or an
    # SMTP password file kept in backend/certs/; `rm -rf` would take it.
    # The inode walk sees only the file at the END of a path, so a link a configured path runs
    # through (data/certs/balance.pem -> backend/certs/balance.pem -> /secure/balance.pem, or
    # backend/certs itself a link) shares no inode with the tree, yet `rm -rf` takes the link and
    # the path dangles. So, as for backend/storage/: a backend/certs/ that is a link, holds one or
    # holds a mount point is kept.
    local certs_link="" certs_mount="" certs_real_old="" certs_spelled_old=""
    certs_link="$(find "$legacy_certs" -mindepth 1 -type l -print -quit 2>/dev/null)" || certs_link="?"
    certs_real_old="$(realpath -m -- "$legacy_certs" 2>/dev/null)" || certs_real_old=""
    certs_spelled_old="$(realpath -m -s -- "$legacy_certs" 2>/dev/null)" || certs_spelled_old=""
    if [ -z "$certs_real_old" ] || [ -z "$certs_spelled_old" ]; then
      certs_mount="?"
    else
      certs_mount="$(mounts_below "$certs_real_old" "$certs_spelled_old")" || certs_mount="?"
    fi
    local certs_used="" certs_legacy="" certs_both="" certs_shared=""
    if certs_used="$(used_file_inodes "$data" "$db")" \
      && certs_legacy="$(find "$legacy_certs" -printf '%D:%i\n')" \
      && certs_both="$(shared_inodes "$certs_used" "$certs_legacy")"; then
      if [ -n "$certs_both" ]; then
        certs_shared=1
      fi
    else
      certs_shared="?"
    fi
    if [ -L "$legacy_certs" ]; then
      echo "  · backend/certs/ is itself a link a configured path may be spelled through — keeping backend/certs/."
    elif [ -n "$certs_link" ]; then
      echo "  · backend/certs/ holds a link something may be reached through — keeping backend/certs/."
    elif [ -n "$certs_mount" ]; then
      echo "  · backend/certs/ holds a mount point, or the mount table could not be read — keeping backend/certs/."
    elif [ -n "$certs_shared" ]; then
      echo "  · a file the app uses, the key under backend/data/ included, is also reached through backend/certs/ (a link or a hard link), or that could not be checked — keeping backend/certs/."
    elif [[ "$(env_value "$REPO_ROOT/backend/.env" ENABLE_BANKING_CERT_PATH)" == */backend/data/certs/* ]]; then
      # Inside the `if`, as for backend/storage/: a removal that fails half way is reported and the
      # update goes on, instead of the ERR trap rolling back an update that succeeded. As the tree's
      # owner, as for backend/storage/ (#2735).
      if ${AS_TREE_OWNER_VIA_ROOT[@]+"${AS_TREE_OWNER_VIA_ROOT[@]}"} rm -rf "$legacy_certs"; then
        echo "  · removed backend/certs/ — the key now lives under backend/data/."
      else
        echo "  · could not remove all of backend/certs/ — what is left stays until a later update."
      fi
    else
      echo "  · the configured certificate path does not point at backend/data/ yet — keeping backend/certs/."
    fi
  fi
}

update_step "Clearing the directories the service may not write" cleanup_legacy
cleanup_legacy_write_targets

update_step "Restarting services" restart
restart_services

update_step "Smoke-checking the new build" smoke
# AS THE TREE'S OWNER ON ROOT'S RUN PAST THE HARDENING STEP (#2735): smoke_check.sh is a file of that
# user's tree, which it could rewrite between the hand-over and this step. A smoke check the owner's
# command cannot run counts as failed and rolls back; root never runs it instead.
if ${AS_TREE_OWNER_VIA_ROOT[@]+"${AS_TREE_OWNER_VIA_ROOT[@]}" env HOME="$REPO_ROOT"} bash "$REPO_ROOT/scripts/smoke_check.sh"; then
  step_done
  echo "[update] Done — healthy."
  # `|| true` (#1569): under `-E` a status write that fails inside write_status reaches the ERR
  # trap, and recording a healthy outcome must never roll it back.
  CURRENT_STAGE="done"; write_status "ok" || true
  # The copy a rollback would have put back has done its job. `|| true`, because tidying up must
  # never turn a healthy update into a rollback through the ERR trap. So has the record of the
  # database copy an earlier failed update named (#1930): the schema now matches the code. Removed
  # as the tree's owner on root's run (#2735): what the owner cannot remove stays, never root's `rm`.
  ${AS_TREE_OWNER_VIA_ROOT[@]+"${AS_TREE_OWNER_VIA_ROOT[@]}"} rm -rf "$PREBUILT_ROLLBACK_DIR" "$LANDING_ROLLBACK_DIR" || true
  ${AS_TREE_OWNER_VIA_ROOT[@]+"${AS_TREE_OWNER_VIA_ROOT[@]}"} rm -f "$REPO_ROOT/backend/data/backups/pre-update/last-failed-update" || true
  # A FIXED ANCHOR FOR THE DEPLOYED main (#1320, the owner's yes of 28 September 2026): a local
  # tag `deploy-<UTC>-<sha>`, once per commit, so a later contraction migration can ask whether
  # this install passed the release that carried what it drops. Local only: the service user
  # cannot push, and the tag is a record on this box. Through the venv's python, as the brake
  # above, never a system python3 (see write_status). Never fatal and never through the ERR
  # trap — every test sits in an `if` condition: a tag it cannot write leaves a healthy update
  # healthy. Without a venv or the script there is nothing to run and nothing to say.
  if [ -x "$REPO_ROOT/backend/.venv/bin/python" ] && [ -f "$REPO_ROOT/scripts/tag_deployed_main.py" ]; then
    if ! ${AS_TREE_OWNER_VIA_ROOT[@]+"${AS_TREE_OWNER_VIA_ROOT[@]}"} "$REPO_ROOT/backend/.venv/bin/python" "$REPO_ROOT/scripts/tag_deployed_main.py"; then
      echo "[update] ⚠ could not tag this deploy (#1320); the update itself is complete." >&2
    fi
  fi
else
  step_done failed
  echo "[update] Smoke check FAILED — rolling back to ${PREV_COMMIT}…"
  trap - ERR
  recover_to_previous "smoke check failed"
  exit 1
fi
