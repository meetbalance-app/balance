#!/usr/bin/env bash
# Deploy the frontend from a prebuilt release artefact instead of building it on this machine, and
# since #2085 the landing page too.
#
# WHY THIS EXISTS, measured 16-17 September 2026:
#   building here      `npm ci` peaks at 1.1 GB and `next build` at ~1.6 GB, on a machine that
#                      needs 3 GB — the requirement is set by the run-to-run spread, not the peak:
#                      a real 2 GB Debian VPS passed 7 cold builds in 10
#   deploying this way  a 23 MB download, unpacked with an 8 MB peak, that serves on ~120 MB
# A self-hoster on a smaller VPS should not have to discover the difference during the build.
#
# What it does NOT do: it never builds, never touches the backend, never restarts a service. It
# puts a verified bundle in `frontend/.next/standalone` (`landing/dist` with --landing) and says
# what it installed. The caller (install.sh, apply_update.sh, or a person) decides when to restart.
#
# Usage:
#   bash scripts/install_prebuilt_bundle.sh --version 0.3.9   # that release's bundle for this machine
#   bash scripts/install_prebuilt_bundle.sh --file /path/to/balance-frontend-0.3.9-linux-x64.tar.gz
#   bash scripts/install_prebuilt_bundle.sh --url https://…/balance-frontend-0.3.9-linux-x64.tar.gz
#   add --match-tree to refuse a bundle not built from the frontend this tree holds (#1523)
#   add --landing for the landing page's bundle, `balance-landing-<version>.tar.gz` (#2085)
#   --available --version 0.3.9 [--landing]: exit 0 when that release attaches the bundle, 1 when
#   it does not, 3 when it does but this machine cannot check who built it (below); it downloads
#   only the checksum and installs nothing
#   --verifiable with any of the three: exit 0 when who built it would not stop the install, 3 when
#   it is a release's bundle this machine cannot check (no logged-in gh); it downloads nothing
#   --version fetches <base>/v<version>/<file>: the base is BALANCE_RELEASE_DOWNLOADS where set (a
#   mirror, or a file:// directory as install-test.yml uses), else the repository's GitHub releases
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FRONTEND_DIR="$REPO_ROOT/frontend"
REPO_SLUG="${BALANCE_REPO_SLUG:-meetbalance-app/balance}"
VERSION=""
FILE=""
URL=""
SERVICE_USER="${BALANCE_SERVICE_USER:-balance}"
MATCH_TREE=0
LANDING=0
AVAILABLE=0
VERIFIABLE=0
# NO CURL WITHOUT AN END (#2237). A GitHub that drops packets held a curl for as long as the
# connection stayed open, and install.sh asks once per release tag. A lookup reads a checksum of a
# few bytes: ten seconds to connect, twenty per try, no new try after forty, so it gives up within a
# minute (install.sh's release_published uses these numbers too). A bundle is about 23 MB: a total
# bound cut a slow line's download and rolled the update back (#2262), so a download ends when it
# stalls, below 1 KB/s for a minute, not after a fixed time, and no new try starts after 900 s.
LOOKUP_LIMITS=(--connect-timeout 10 --max-time 20 --retry 2 --retry-max-time 40)
DOWNLOAD_LIMITS=(--connect-timeout 10 --speed-limit 1024 --speed-time 60 --retry 3 --retry-max-time 900)

while [[ $# -gt 0 ]]; do
  case "$1" in
    --version) VERSION="${2#v}"; shift 2 ;;
    # One value from a caller that does not want to know which kind it is (install.sh passes
    # whatever the operator set): a URL, a path to a tarball, or a version.
    --source)
      case "$2" in
        http://*|https://*) URL="$2" ;;
        */*|*.tar.gz) FILE="$2" ;;
        *) VERSION="${2#v}" ;;
      esac
      shift 2 ;;
    --file) FILE="$2"; shift 2 ;;
    --url) URL="$2"; shift 2 ;;
    --match-tree) MATCH_TREE=1; shift ;;
    --landing) LANDING=1; shift ;;
    --available) AVAILABLE=1; shift ;;
    --verifiable) VERIFIABLE=1; shift ;;
    -h|--help) sed -n '2,28p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) echo "install_prebuilt_bundle: unknown argument '$1'" >&2; exit 2 ;;
  esac
done

if [[ -z "$FILE" && -z "$URL" && -z "$VERSION" ]]; then
  echo "install_prebuilt_bundle: give --version, --file or --url." >&2
  exit 2
fi
if [[ "$AVAILABLE" -eq 1 && ( -z "$VERSION" || -n "$FILE$URL" ) ]]; then
  echo "install_prebuilt_bundle: --available asks about a release: give --version." >&2
  exit 2
fi

# WHAT A RELEASE ATTACHES (#2085): a frontend per architecture, built on a machine of that
# architecture, because the bundle carries that machine's native packages (sharp's among them); and
# one landing, which is static files and fits every machine. A machine no release builds for is
# refused here, before any download, rather than handed another architecture's bundle.
if [[ "$LANDING" -eq 1 ]]; then
  COMPONENT=landing
  TARGET="$REPO_ROOT/landing/dist"
  TREE_PATHS=(landing install.sh)  # the landing serves the installer as /install.sh
else
  COMPONENT=frontend
  TARGET="$FRONTEND_DIR/.next/standalone"
  TREE_PATHS=(frontend)
fi
if [[ -z "$FILE" && -z "$URL" ]]; then
  if [[ "$LANDING" -eq 1 ]]; then
    NAME="balance-landing-$VERSION.tar.gz"
  else
    case "$(uname -m)" in
      x86_64 | amd64) NAME="balance-frontend-$VERSION-linux-x64.tar.gz" ;;
      aarch64 | arm64) NAME="balance-frontend-$VERSION-linux-arm64.tar.gz" ;;
      *)
        echo "[prebuilt] no release builds a dashboard for this machine ($(uname -m)): build it from source." >&2
        exit 1 ;;
    esac
  fi
  BASE="${BALANCE_RELEASE_DOWNLOADS:-https://github.com/$REPO_SLUG/releases/download}"
  URL="${BASE%/}/v$VERSION/$NAME"
fi

# WHO BUILT IT, WHERE THAT CAN BE READ (#1366, #2221). The checksum is published beside the bundle,
# so it proves the download arrived whole, not who made it: whoever can replace the one can replace
# the other. Every release attests its tarball (Sigstore, release.yml's publish job), and
# `gh attestation verify` checks that a workflow of this repository signed exactly these bytes. That
# needs the GitHub CLI, logged in, which a box seldom has: there the bundle went in on its checksum
# and a warning (#1997). Now it is refused, and the question below answers 3, so install.sh and
# apply_update.sh build from source, as for a release that attaches none. Only a bundle from this
# repository's releases has an attestation: a --file, or a --url elsewhere, may be a local pack.
FROM_RELEASES=0
if [[ -z "$FILE" && "$URL" == "https://github.com/$REPO_SLUG/releases/download/"* ]]; then
  FROM_RELEASES=1
fi
provenance_checkable() {
  command -v gh >/dev/null 2>&1 && gh attestation --help >/dev/null 2>&1 && gh auth status >/dev/null 2>&1
}
# The refusal below, asked first (#2237): apply_update.sh took a recorded release bundle, met it
# after the code had moved, and rolled every update back.
if [[ "$VERIFIABLE" -eq 1 ]]; then
  if [[ "$FROM_RELEASES" -eq 1 ]] && ! provenance_checkable; then
    echo "[prebuilt] who built ${URL##*/} is checked only with the GitHub CLI logged in (gh auth login)"
    exit 3
  fi
  exit 0
fi

# A QUESTION, NOT AN INSTALL (#2085): install.sh asks it before it picks a route, and a release made
# before #2085 attaches no bundle under these names, so it builds that one from source. The checksum
# answers it: the release publishes it beside every bundle, and it is a few bytes.
if [[ "$AVAILABLE" -eq 1 ]]; then
  if ! curl -fsSL "${LOOKUP_LIMITS[@]}" -o /dev/null "$URL.sha256" 2>/dev/null; then
    echo "[prebuilt] release v$VERSION attaches no ${URL##*/}"
    exit 1
  fi
  if [[ "$FROM_RELEASES" -eq 1 ]] && ! provenance_checkable; then
    echo "[prebuilt] release v$VERSION attaches ${URL##*/}, but who built it is checked only with the GitHub CLI logged in (gh auth login): built from source instead"
    exit 3
  fi
  echo "[prebuilt] release v$VERSION attaches ${URL##*/}"
  exit 0
fi
if [[ "$FROM_RELEASES" -eq 1 ]] && ! provenance_checkable; then
  echo "[prebuilt] refusing ${URL##*/}: a release's bundle goes in only once its attestation verifies," >&2
  echo "[prebuilt]   and that needs the GitHub CLI, logged in (gh auth login). Log it in, or build from source." >&2
  exit 1
fi

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

if [[ -n "$FILE" ]]; then
  cp "$FILE" "$WORK/bundle.tar.gz"
  [[ -f "$FILE.sha256" ]] && cp "$FILE.sha256" "$WORK/bundle.tar.gz.sha256"
else
  echo "[prebuilt] downloading $URL"
  if ! curl -fsSL "${DOWNLOAD_LIMITS[@]}" -o "$WORK/bundle.tar.gz" "$URL"; then
    echo "[prebuilt] could not download $URL. v0.4.0 and older attach no landing and one x64" >&2
    echo "[prebuilt]   dashboard, balance-frontend-<version>.tar.gz: name that file with --url." >&2
    exit 1
  fi
  curl -fsSL "${LOOKUP_LIMITS[@]}" -o "$WORK/bundle.tar.gz.sha256" "$URL.sha256" 2>/dev/null || true
fi

# NO CHECKSUM, NO INSTALL (#1366). A missing `.sha256` used to be a warning and the bundle went in
# unverified — for a file, the most likely way to hand it the wrong archive. The release publishes
# the checksum beside every artefact and `pack_release_artefact.sh` writes one beside every local
# pack, so an archive without one did not come from either.
if [[ ! -s "$WORK/bundle.tar.gz.sha256" ]]; then
  echo "[prebuilt] no .sha256 beside the artefact — refusing to install an unverified bundle." >&2
  exit 1
fi

if [[ -f "$WORK/bundle.tar.gz.sha256" ]]; then
  expected="$(awk '{print $1}' "$WORK/bundle.tar.gz.sha256")"
  actual="$(sha256sum "$WORK/bundle.tar.gz" | awk '{print $1}')"
  if [[ "$expected" != "$actual" ]]; then
    echo "[prebuilt] checksum mismatch — refusing to install." >&2
    echo "[prebuilt]   expected $expected" >&2
    echo "[prebuilt]   actual   $actual" >&2
    exit 1
  fi
  echo "[prebuilt] checksum verified (${actual:0:16}…)"
fi

# The attestation, before anything is unpacked: a bundle that fails it is refused, like the checksum.
if [[ "$FROM_RELEASES" -eq 1 ]]; then
  if ! gh attestation verify "$WORK/bundle.tar.gz" --repo "$REPO_SLUG" >"$WORK/attestation.log" 2>&1; then
    echo "[prebuilt] the release attestation does not verify — refusing to install." >&2
    sed 's/^/[prebuilt]   /' "$WORK/attestation.log" >&2
    exit 1
  fi
  echo "[prebuilt] attestation verified: signed by a workflow of $REPO_SLUG"
fi

mkdir "$WORK/unpacked"
tar -xzf "$WORK/bundle.tar.gz" -C "$WORK/unpacked"
if [[ "$LANDING" -eq 1 ]]; then
  # The landing's manifest travels beside its pages, never among them: the backend serves dist/.
  NEW="$WORK/unpacked/dist"
  MANIFEST="$WORK/unpacked/balance-artefact.json"
  if [[ ! -f "$NEW/index.html" ]] || ! grep -q '"component": *"landing"' "$MANIFEST" 2>/dev/null; then
    echo "[prebuilt] this archive is not a Balance landing bundle (no index.html / manifest)." >&2
    exit 1
  fi
else
  NEW="$WORK/unpacked/standalone"
  MANIFEST="$NEW/balance-artefact.json"
  if [[ ! -f "$NEW/server.mjs" || ! -f "$NEW/balance-bundle.json" ]]; then
    echo "[prebuilt] this archive is not a Balance frontend bundle (no server.mjs / marker)." >&2
    exit 1
  fi
fi

# ONLY THIS TREE'S FRONTEND, WHEN THE CALLER ASKS (#1523). apply_update.sh deploys the artefact the
# install recorded on every later update, while the code under it moves on; a bundle built from
# another frontend would then serve one version's dashboard over another's API, and nothing would
# say so. With --match-tree the bundle must name the commit it was built from (balance-artefact.json,
# which pack_release_artefact.sh writes), and this tree's frontend/ must be that commit's (for the
# landing: landing/ and install.sh). Checked before anything is swapped, like the checksum above: a
# refused bundle never reaches the directory the service starts from.
# NO GIT CONFIGURATION OF THE TREE'S RUNS (#2233). install.sh runs this as root in a tree whose .git
# the service user wrote, and git runs what a repository's configuration names: a commit missing
# from it was fetched from a promisor remote, through a transport that configuration named. So the
# diff runs from `/` in an empty repository of this run's own, with no system or global
# configuration, that borrows the tree's objects and copies its HEAD and refs, which git reads as data.
# BOUNDED (#2731): what repository_unreadable measured may have changed since, a FIFO made after it
# would hold the copy or the diff up, so each ends within READ_SECONDS, and the refusal says so.
READ_SECONDS=120
same_tree_as() {
  local bound=(timeout -k 10 "$READ_SECONDS")
  local git=(env GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null HOME="$WORK" GIT_TERMINAL_PROMPT=0
    GIT_DIR="$WORK/git" GIT_ALTERNATE_OBJECT_DIRECTORIES="$REPO_ROOT/.git/objects" git)
  (cd / && "${git[@]}" init -q --bare) \
    && "${bound[@]}" cp -RP "$REPO_ROOT/.git/HEAD" "$REPO_ROOT/.git/refs" "$WORK/git/" \
    && { [[ ! -f "$REPO_ROOT/.git/packed-refs" ]] || "${bound[@]}" cp -P "$REPO_ROOT/.git/packed-refs" "$WORK/git/"; } \
    && (cd / && "${bound[@]}" "${git[@]}" diff --quiet "$1" HEAD -- "${TREE_PATHS[@]}")
}
# WHY THE COPY ABOVE CANNOT READ THIS TREE'S REPOSITORY, or nothing (#2261), measured before it, so
# the refusal names that and not the bundle: a .git that is a file (a worktree's, a submodule's) or
# keeps its refs in a reftable has no HEAD and refs/ to copy; an entry that is neither a file nor a
# folder (a FIFO named HEAD, a link) held the diff up or sent it elsewhere, as an alternates file
# sends it to another object store. hooks/ is left out: the diff runs none.
repository_unreadable() {
  local dot="$REPO_ROOT/.git" odd
  if [[ -L "$dot" ]]; then
    echo "its .git is a symbolic link"
  elif [[ -f "$dot" ]]; then
    echo "its .git is a file that names a repository elsewhere (a worktree or a submodule)"
  elif [[ ! -d "$dot" ]]; then
    echo "it has no .git"
  elif [[ -e "$dot/reftable" ]]; then
    echo "its repository keeps its refs in a reftable"
  elif ! odd="$(find "$dot" -path "$dot/hooks" -prune -o ! -type f ! -type d -print -quit 2>/dev/null)"; then
    echo "its .git cannot be listed"
  elif [[ -n "$odd" ]]; then
    printf '%q is neither a file nor a folder\n' "${odd#"$REPO_ROOT/"}"
  elif [[ -e "$dot/objects/info/alternates" || -e "$dot/objects/info/http-alternates" ]]; then
    echo "its repository borrows objects from another store (objects/info/alternates)"
  fi
}
if [[ "$MATCH_TREE" -eq 1 ]]; then
  built_from="$(sed -n 's/.*"commit": *"\([0-9a-f]\{7,40\}\)".*/\1/p' "$MANIFEST" 2>/dev/null || true)"
  unreadable="$(repository_unreadable)"
  if [[ -n "$unreadable" ]]; then
    echo "[prebuilt] refusing: --match-tree cannot read which commit this tree is on: $unreadable." >&2
    echo "[prebuilt]   The bundle was not compared with it, so it is not served: run this from a" >&2
    echo "[prebuilt]   plain clone of the repository, or build from source." >&2
    exit 1
  fi
  matched=1
  [[ -z "$built_from" ]] || { same_tree_as "$built_from" 2>/dev/null && matched=0 || matched=$?; }
  if (( matched == 124 || matched == 137 )); then
    echo "[prebuilt] refusing: --match-tree did not finish reading this tree's repository within $READ_SECONDS seconds:" >&2
    echo "[prebuilt]   something in its .git holds the read up (a FIFO made after the check). The bundle was" >&2
    echo "[prebuilt]   not compared with it, so it is not served: run this from a plain clone, or build from source." >&2
    exit 1
  fi
  if (( matched != 0 )); then
    echo "[prebuilt] refusing: this tree's $COMPONENT is not the one this bundle was built from" >&2
    echo "[prebuilt]   (it names commit '${built_from:-none}'). Serving it would pair one version's" >&2
    echo "[prebuilt]   $COMPONENT with another's code: name the artefact built from this code, or" >&2
    echo "[prebuilt]   build from source." >&2
    exit 1
  fi
  echo "[prebuilt] built from ${built_from:0:12}, the $COMPONENT this tree holds"
fi

# Swap it in beside whatever is there, then move the old one aside — so a half-extracted archive
# can never be the thing the service starts.
manifest_text="$(cat "$MANIFEST" 2>/dev/null || true)"
mkdir -p "$(dirname "$TARGET")"
rm -rf "$TARGET.incoming" "$TARGET.previous"
mv "$NEW" "$TARGET.incoming"
if [[ -d "$TARGET" ]]; then
  mv "$TARGET" "$TARGET.previous"
fi
mv "$TARGET.incoming" "$TARGET"
rm -rf "$TARGET.previous"

# The service runs as a non-root user under sandboxing; it must be able to read every file it
# serves. Root-owned files in the tree the service user cannot read are a failure mode this
# project has paid for more than once.
if id -u "$SERVICE_USER" >/dev/null 2>&1; then
  chown -R "$SERVICE_USER:$SERVICE_USER" "$TARGET" 2>/dev/null || true
fi

if [[ -n "$manifest_text" ]]; then
  echo "[prebuilt] installed:"
  sed 's/^/[prebuilt]   /' <<<"$manifest_text"
fi
if [[ "$LANDING" -eq 1 ]]; then
  echo "[prebuilt] ✓ landing/dist is ready — restart balance.service to serve it."
else
  echo "[prebuilt] ✓ frontend/.next/standalone is ready — restart balance-frontend.service to serve it."
fi
