#!/usr/bin/env bash
# Pack the frontend deployment bundle into the tarball a release ships, or the built landing.
#
# WHAT THIS IS FOR. Building the dashboard on the box costs 1.1 GB of RAM for `npm ci` and peaks at
# ~1.6 GB during `next build`, and the machine it runs on needs 3 GB — measured 16-17 September
# 2026, because the run-to-run spread is what decides, not the peak (a real 2 GB VPS passed 7 of
# 10). The
# bundle `next build` already produces (`frontend/<dist>/standalone`, finished by
# `frontend/scripts/pack-standalone.mjs`) is 79 MB and runs the product on its own: pages, assets,
# and the /api proxy. Shipping that instead means a self-hoster with a small VPS never runs the
# build at all.
#
# This script only PACKS. It never builds, never installs and never touches a running service, so it
# is safe to run anywhere the bundle already exists — in CI after the build step, or by hand to
# reproduce what CI attached to a release.
#
# Usage:  bash scripts/pack_release_artefact.sh [--version X.Y.Z] [--arch linux-x64] [--dist .next] [--out DIR]
#         bash scripts/pack_release_artefact.sh --landing [--version X.Y.Z] [--out DIR]
# A release names each frontend by its architecture (#2085): `--arch` (linux-x64 or linux-arm64)
# goes into the file name and the manifest, since the bundle carries the native packages of the
# machine that built it. `--landing` packs landing/dist, which fits every machine, with its
# manifest beside the pages rather than among the files the backend serves.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DIST=".next"
OUT_DIR="$REPO_ROOT/dist-artefacts"
VERSION=""
ARCH=""
LANDING=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --version) VERSION="$2"; shift 2 ;;
    --arch) ARCH="$2"; shift 2 ;;
    --landing) LANDING=1; shift ;;
    --dist) DIST="$2"; shift 2 ;;
    --out) OUT_DIR="$2"; shift 2 ;;
    -h|--help) sed -n '2,22p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) echo "pack_release_artefact: unknown argument '$1'" >&2; exit 2 ;;
  esac
done

case "$ARCH" in
  "" | linux-x64 | linux-arm64) ;;
  *) echo "pack_release_artefact: --arch is linux-x64 or linux-arm64, not '$ARCH'" >&2; exit 2 ;;
esac

BUNDLE="$REPO_ROOT/frontend/$DIST/standalone"
if [[ "$LANDING" -eq 1 ]]; then
  if [[ ! -f "$REPO_ROOT/landing/dist/index.html" ]]; then
    echo "pack_release_artefact: no built landing at landing/dist." >&2
    echo "  Run \`cd landing && PRERENDER_STRICT=1 npm run build\` first." >&2
    exit 1
  fi
elif [[ ! -f "$BUNDLE/server.mjs" || ! -f "$BUNDLE/balance-bundle.json" ]]; then
  echo "pack_release_artefact: no packed bundle at frontend/$DIST/standalone." >&2
  echo "  Run \`cd frontend && npm run build\` first — the build finishes the bundle." >&2
  exit 1
fi

if [[ -z "$VERSION" ]]; then
  VERSION="$(git -C "$REPO_ROOT" describe --tags --always 2>/dev/null || echo "0.0.0")"
  VERSION="${VERSION#v}"
fi

COMMIT="$(git -C "$REPO_ROOT" rev-parse HEAD 2>/dev/null || echo unknown)"
BUILD_ID="$(cat "$REPO_ROOT/frontend/$DIST/BUILD_ID" 2>/dev/null || echo unknown)"
NAME="balance-frontend-$VERSION${ARCH:+-$ARCH}.tar.gz"

mkdir -p "$OUT_DIR"

# --sort=name and a fixed mtime: two packs of the same bundle produce the same bytes, so a checksum
# says something about the content rather than about the minute it was packed.
TAR_FLAGS=(--sort=name "--mtime=@$(git -C "$REPO_ROOT" log -1 --format=%ct 2>/dev/null || echo 0)"
  --owner=0 --group=0 --numeric-owner)

if [[ "$LANDING" -eq 1 ]]; then
  NAME="balance-landing-$VERSION.tar.gz"
  STAGE="$(mktemp -d)"
  trap 'rm -rf "$STAGE"' EXIT
  cat > "$STAGE/balance-artefact.json" <<JSON
{
  "component": "landing",
  "version": "$VERSION",
  "commit": "$COMMIT",
  "packedAt": "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
}
JSON
  tar "${TAR_FLAGS[@]}" -czf "$OUT_DIR/$NAME" -C "$STAGE" balance-artefact.json -C "$REPO_ROOT/landing" dist
  BUILD_ID="(static)"
else
  # The manifest travels INSIDE the tarball, so an unpacked bundle on somebody's server can still say
  # which commit and which build id it came from. A bundle that cannot name its origin is the thing
  # that turns a deploy question into an archaeology question.
  cat > "$BUNDLE/balance-artefact.json" <<JSON
{
  "component": "frontend",
  "version": "$VERSION",
  "commit": "$COMMIT",
  "buildId": "$BUILD_ID",
  "arch": "${ARCH:-unknown}",
  "node": "$(node --version 2>/dev/null || echo unknown)",
  "packedAt": "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
}
JSON
  tar "${TAR_FLAGS[@]}" -czf "$OUT_DIR/$NAME" -C "$REPO_ROOT/frontend/$DIST" standalone
fi

( cd "$OUT_DIR" && sha256sum "$NAME" > "$NAME.sha256" )

SIZE="$(du -h "$OUT_DIR/$NAME" | cut -f1)"
echo "[pack-artefact] $NAME ($SIZE) — version $VERSION, commit ${COMMIT:0:8}, build $BUILD_ID"
echo "[pack-artefact] $(cat "$OUT_DIR/$NAME.sha256")"
