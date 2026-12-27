#!/usr/bin/env bash
# Self-host the Scalar API-reference UI bundle so GET /api/scalar makes no external CDN call.
# Best-effort: on failure the /api/scalar route transparently falls back to the jsDelivr CDN.
# Kept only when it is npm's own file, by its SHA-256 (#2113): a download or a copy already here
# that differs is removed, never served. The package's bare URL is not that file: jsDelivr
# minifies it on the fly, so its bytes change with their minifier.
set -uo pipefail
VERSION="1.61.0"
SHA256="bf737ff1d28d2472e92c157997e4b327d583ca6e60575911df3d8102c700e51c"
DEST_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/app/static"
DEST="$DEST_DIR/scalar.standalone.js"
URL="https://cdn.jsdelivr.net/npm/@scalar/api-reference@${VERSION}/dist/browser/standalone.js"
pinned() { [ "$(sha256sum "$1" 2>/dev/null | cut -d' ' -f1)" = "$SHA256" ]; }
mkdir -p "$DEST_DIR"
if [ -s "$DEST" ]; then
  if pinned "$DEST"; then echo "[scalar] bundle already present — skipping"; exit 0; fi
  rm -f "$DEST"; echo "[scalar] the bundle present is not the pinned one (checksum) — removed"
fi
if command -v curl >/dev/null 2>&1; then
  echo "[scalar] downloading Scalar UI bundle v${VERSION}..."
  if ! curl -fsSL "$URL" -o "$DEST.tmp"; then
    rm -f "$DEST.tmp"; echo "[scalar] download failed — /api/scalar will use the CDN fallback"
  elif ! pinned "$DEST.tmp"; then
    rm -f "$DEST.tmp"; echo "[scalar] checksum failed — not the pinned bundle; /api/scalar will use the CDN fallback"
  else
    mv "$DEST.tmp" "$DEST"; echo "[scalar] saved $DEST"
  fi
else
  echo "[scalar] curl not found — skipping (CDN fallback will be used)"
fi
exit 0
