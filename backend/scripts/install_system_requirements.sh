#!/usr/bin/env bash
set -euo pipefail

REQ_FILE="${1:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/system-requirements.txt}"

if [[ ! -f "$REQ_FILE" ]]; then
  echo "Requirements file not found: $REQ_FILE" >&2
  exit 1
fi

if ! command -v apt-get >/dev/null 2>&1; then
  echo "This installer currently supports Debian/Ubuntu hosts with apt-get." >&2
  exit 1
fi

mapfile -t PACKAGES < <(grep -Ev '^\s*(#|$)' "$REQ_FILE")
if [[ ${#PACKAGES[@]} -eq 0 ]]; then
  echo "No system packages listed in $REQ_FILE"
  exit 0
fi

SUDO=""
if [[ ${EUID:-$(id -u)} -ne 0 ]]; then
  if command -v sudo >/dev/null 2>&1; then
    SUDO="sudo"
  else
    echo "Run as root or install sudo." >&2
    exit 1
  fi
fi

echo "Installing system dependencies from $REQ_FILE"
$SUDO apt-get update
$SUDO apt-get install -y --no-install-recommends "${PACKAGES[@]}"
