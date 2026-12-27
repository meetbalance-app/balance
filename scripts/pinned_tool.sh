#!/usr/bin/env bash
# pinned_tool.sh <https-url> <sha256> <dest> — a pinned release file, from the cache or the release
# host, written to <dest> only when its sha256 is the pin.
#
# WHY THIS EXISTS (#2707). The secret scan and the dependency scan downloaded their pinned binary
# from GitHub's release host on every run. On 8 November 2026 that host answered 503/504 for over an
# hour, and every pull request went red on a required check with nothing at fault in the change. So
# the file is kept in a cache under the checkout's .git (`<git dir>/pinned-cache/<sha256>`), which
# the workflows restore and save with actions/cache under the key `pinned-<sha256>`; with a warm
# cache the release host is not asked at all.
#
# THE ENTRY'S BYTES ARE NEVER TRUSTED. Every use copies the entry and checks the copy's sha256
# against the pin before it is renamed to <dest>, so an entry with other bytes (truncated, or written
# by something other than this script) is refused, removed and fetched again. A download is checked
# the same way before it is written to the cache or to <dest>, and a download that fails or does not
# match fails closed: exit 1 and no <dest>. There is no fallback to another version or an unverified
# file. What the sha256 cannot guard is the restore itself: actions/cache unpacks its archive before
# this script runs, so the restore trusts every job that can save to the scope it reads (a pull
# request's own runs and main's; docs/rules/security.md says which).
#
# THE SAVE IS OFFERED, NOT ASSUMED (#2711). actions/cache turns a cache service that answers with an
# error into a warning and a plain miss, so "the restore finished and missed" does not say the
# service works, and a save after a failing restore spends a second bound on the same failure. In a
# workflow this script writes `save=true` to $GITHUB_OUTPUT, the one thing the save step runs on, only
# when this run wrote a new cache entry, the restore answered within 10 s and restore and fetch
# together took at most 60 s, both counted from PINNED_RESTORE_START (seconds since the epoch, set
# by the step just before the restore). A healthy miss answers in about a second; a service that
# fails with 5xx is retried by actions/cache for 24 s or more before it gives up. Without a readable
# start time no save is offered: a missed save costs the next run a download, nothing more.
#
# Exit: 0 with <dest> written; 1 when no verified file could be had; 2 on a wrong argument (curl is
# never run then). PINNED_TOOL_CACHE overrides the cache directory (the tests use it).
set -euo pipefail

started=$(date +%s)
RESTORE_QUICK_S=10
SAVE_BUDGET_S=60

say() { # <level> <message>: a GitHub annotation in a workflow, a plain line elsewhere
  if [ "${GITHUB_ACTIONS:-}" = "true" ]; then
    echo "::$1::pinned_tool: $2" >&2
  else
    echo "pinned_tool: $1: $2" >&2
  fi
}

if [ "$#" -ne 3 ]; then
  echo "usage: pinned_tool.sh <https-url> <sha256> <dest>" >&2
  exit 2
fi
url=$1
pin=$2
dest=$3
if [[ ! $url =~ ^https://[^[:space:]]+$ ]]; then
  say error "not an https URL: $url"
  exit 2
fi
if [[ ! $pin =~ ^[0-9a-f]{64}$ ]]; then
  say error "not a lowercase sha256: $pin"
  exit 2
fi
if [ -z "$dest" ] || [ -d "$dest" ]; then
  say error "<dest> must be a file path: '$dest'"
  exit 2
fi

if [ -n "${PINNED_TOOL_CACHE:-}" ]; then
  cache=$PINNED_TOOL_CACHE
else
  git_dir=$(git rev-parse --absolute-git-dir) || {
    say error "not in a git checkout, and PINNED_TOOL_CACHE is not set"
    exit 2
  }
  cache=$git_dir/pinned-cache
fi
entry=$cache/$pin

# Nothing is left at <dest> unless it was verified on this run.
rm -f -- "$dest"
tmp=$(mktemp "$dest.XXXXXX")
trap 'rm -f -- "$tmp"' EXIT

offer_save() { # after a new cache entry: say `save=true` to the workflow when the cache looks healthy
  [ -n "${GITHUB_OUTPUT:-}" ] || return 0
  local t0=${PINNED_RESTORE_START:-} now
  if [[ ! $t0 =~ ^[1-9][0-9]{0,11}$ ]]; then  # no leading zero: bash would read it as octal
    say notice "no restore start time (PINNED_RESTORE_START); the cache save is not offered"
    return 0
  fi
  now=$(date +%s)
  if [ $((started - t0)) -gt "$RESTORE_QUICK_S" ]; then
    say notice "the cache restore took $((started - t0)) s, more than a healthy miss; the cache save is not offered"
  elif [ $((now - t0)) -gt "$SAVE_BUDGET_S" ]; then
    say notice "restore and fetch took $((now - t0)) s; the cache save is not offered"
  elif ! echo "save=true" >> "$GITHUB_OUTPUT"; then
    say warning "could not offer the cache save"
  fi
  return 0
}

matches() { # <file>: its sha256 is the pin
  local got
  got=$(sha256sum < "$1") || return 1
  [ "${got%% *}" = "$pin" ]
}

if [ -e "$entry" ] || [ -L "$entry" ]; then
  if [ -f "$entry" ] && cp -- "$entry" "$tmp" && matches "$tmp"; then
    mv -f -- "$tmp" "$dest"
    echo "pinned_tool: cache hit, sha256 verified: $dest"
    exit 0
  fi
  # Only verified bytes are ever saved, so this is a damaged or poisoned entry, and a cache key is
  # never overwritten: until the key changes, every run downloads again.
  say error "the cache entry for $pin does not hold the pinned bytes; refused, fetching again"
  rm -rf -- "$entry"
fi

echo "pinned_tool: fetching $url"
if ! curl --proto '=https' --proto-redir '=https' -fsSL --connect-timeout 10 \
  --speed-limit 102400 --speed-time 30 --retry 5 --retry-delay 3 --retry-max-time 120 --retry-all-errors -o "$tmp" "$url"; then
  say error "could not fetch $url, and no verified copy is cached; failing closed"
  exit 1
fi
if ! matches "$tmp"; then
  say error "$url does not match its pinned sha256 $pin; failing closed"
  exit 1
fi

# Into the cache only once verified, through a temporary name so a half-written entry is never
# seen. A cache that cannot be written costs the next run a download, not this one its tool.
if mkdir -p -- "$cache" && cp -- "$tmp" "$entry.part.$$" && mv -f -- "$entry.part.$$" "$entry"; then
  echo "pinned_tool: cached $entry"
  offer_save
else
  rm -f -- "$entry.part.$$"
  say warning "could not write the cache entry $entry"
fi
mv -f -- "$tmp" "$dest"
echo "pinned_tool: fetched, sha256 verified: $dest"
