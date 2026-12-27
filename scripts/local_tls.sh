#!/usr/bin/env bash
# local_tls.sh — the installation's own certificate authority and the dashboard's certificate (#1764).
#
# The dashboard answers HTTPS on the LAN by default. A certificate alone is not enough for what
# HTTPS is for here — the service worker, the installable app and passkeys all need the browser to
# TRUST the connection, and it trusts a certificate only through an authority it knows. So this
# makes an authority of the installation's own, which the owner installs once on each device, and
# a certificate for the box signed by it:
#
#   ca.key      the authority's key, 0600, its owner's alone (root on a box); never leaves DIR
#   ca.crt      the authority, 0644: what a device installs. Long-lived (10 years) so a device
#               trusts it once. NameConstraints (critical) permit only the names and addresses it
#               was made for, so it cannot vouch for any other site a device visits. One made since
#               #1998 vouches for servers only (extendedKeyUsage serverAuth) and takes names of two
#               labels or more: `DNS:box` also permits every name under `box`, and `--name com` made
#               an authority for every site under .com. One made before keeps what it has.
#   names       those names and addresses, one per line (DNS:… / IP:…), 0644
#   server.key  the certificate's key, 0640, readable by the group --key-group names
#   server.crt  the certificate, 0644: exactly the names in `names`, valid 397 days at most, and
#               renewed by `renew` (the balance-tls-renew timer) 30 days before it runs out
#   server.names  the names server.crt was issued for, 0644
#
# Usage:
#   local_tls.sh ensure --dir DIR --name NAME [--name NAME…] [--ip ADDR…] [--key-group GROUP] [--new-ca]
#   local_tls.sh renew --dir DIR [--within DAYS] [--key-group GROUP] [--restart UNIT [--served HOST:PORT]]
#   local_tls.sh fingerprint --dir DIR
#
# `ensure` makes the authority when there is none (or when --new-ca asks for a new one) and a
# certificate when there is none, when it is due, or when it no longer matches the authority. A
# name the existing authority does not cover is reported and left off: a new authority means every
# device must trust it again, so that only happens when asked. Passkeys need a NAME — a browser
# refuses an address as the relying party — so at least one --name is required.
#
# `renew` with --served also reads the certificate the dashboard SERVES there (#1997). The frontend
# reads its certificate once, at its start: when the restart after a renewal failed, it went on
# serving the old one, and every later run found the file current and restarted nothing. Each run
# now restarts UNIT while that is one of this authority's certificates other than server.crt, and
# fails, so the unit's alert fires, when a restart does not bring the new one up. A certificate of
# another authority is the operator's own and left alone; a port where none answers is said.
#
# Run as root from a root-owned copy (install.sh installs it as /usr/local/sbin/balance-local-tls):
# the renewal runs as root, and a root job must never run a file the service user can rewrite.
# Only openssl is needed; install.sh installs it with its other OS packages.
set -euo pipefail

CA_DAYS=3650
LEAF_DAYS=397
RENEW_WITHIN_DAYS=30
# How long a restarted frontend has to serve the new certificate.
SERVED_WAIT="${BALANCE_TLS_SERVED_WAIT:-30}"

die() { echo "local_tls: $*" >&2; exit 2; }
say() { echo "[tls] $*"; }

is_ipv4() { [[ "$1" =~ ^([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})$ ]]; }
is_ipv6() { [[ "$1" == *:*:* && "$1" =~ ^[0-9A-Fa-f:.]+$ ]]; }
is_dns_name() {
  [[ "$1" =~ ^[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$ ]] \
    && ! is_ipv4 "$1" && [[ "$1" != "localhost" && "$1" != localhost.* ]]
}

cmd="${1:-}"
[[ -n "$cmd" ]] || die "usage: local_tls.sh ensure|renew|fingerprint --dir DIR …"
shift
DIR=""
NAMES=()
IPS=()
KEY_GROUP=""
NEW_CA=false
WITHIN="$RENEW_WITHIN_DAYS"
RESTART_UNIT=""
SERVED=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --dir) DIR="${2:-}"; shift 2 ;;
    --name) NAMES+=("${2:-}"); shift 2 ;;
    --ip) IPS+=("${2:-}"); shift 2 ;;
    --key-group) KEY_GROUP="${2:-}"; shift 2 ;;
    --new-ca) NEW_CA=true; shift ;;
    --within) WITHIN="${2:-}"; shift 2 ;;
    --restart) RESTART_UNIT="${2:-}"; shift 2 ;;
    --served) SERVED="${2:-}"; shift 2 ;;
    *) die "unknown argument: $1" ;;
  esac
done
[[ -n "$DIR" ]] || die "--dir is required"
[[ "$WITHIN" =~ ^[0-9]+$ ]] || die "--within takes a number of days"
[[ -z "$SERVED" || "$SERVED" =~ ^[^[:space:]]+:[0-9]+$ ]] || die "--served takes HOST:PORT"
[[ "$SERVED_WAIT" =~ ^[0-9]+$ ]] || die "BALANCE_TLS_SERVED_WAIT takes a number of seconds"
command -v openssl >/dev/null 2>&1 || die "openssl is required (apt-get install -y openssl)"

umask 077

# The recorded names as openssl spells them: `DNS:a,IP:b`.
recorded_names() { paste -sd, "$DIR/names"; }

ca_constraints() {
  local entry has_ip=false parts=()
  while IFS= read -r entry; do
    case "$entry" in
      DNS:*) parts+=("permitted;$entry") ;;
      IP:*)
        has_ip=true
        if is_ipv4 "${entry#IP:}"; then
          parts+=("permitted;$entry/255.255.255.255")
        else
          parts+=("permitted;$entry/ffff:ffff:ffff:ffff:ffff:ffff:ffff:ffff")
        fi
        ;;
    esac
  done < "$DIR/names"
  # With no address to permit, permit none: without an iPAddress subtree the constraint would
  # leave every address open.
  if [[ "$has_ip" == false ]]; then
    parts+=("excluded;IP:0.0.0.0/0.0.0.0" "excluded;IP:::/::")
  fi
  local IFS=,
  echo "critical,${parts[*]}"
}

make_ca() {
  local first="$1" tmp
  tmp="$(mktemp -d "$DIR/.ca.XXXXXX")"
  openssl ecparam -name prime256v1 -genkey -noout -out "$tmp/ca.key" 2>/dev/null
  openssl req -x509 -new -key "$tmp/ca.key" -sha256 -days "$CA_DAYS" \
    -subj "/O=Balance/CN=Balance local CA (${first})" \
    -set_serial "0x01$(openssl rand -hex 15)" \
    -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
    -addext "keyUsage=critical,keyCertSign,cRLSign" \
    -addext "extendedKeyUsage=serverAuth" \
    -addext "subjectKeyIdentifier=hash" \
    -addext "nameConstraints=$(ca_constraints)" \
    -out "$tmp/ca.crt"
  chmod 0600 "$tmp/ca.key"
  chmod 0644 "$tmp/ca.crt"
  mv -f "$tmp/ca.key" "$DIR/ca.key"
  mv -f "$tmp/ca.crt" "$DIR/ca.crt"
  rmdir "$tmp"
  say "made the local certificate authority for $(recorded_names)"
}

# 0 when server.crt must be (re)issued, with the reason on stdout.
leaf_due() {
  [[ -f "$DIR/server.crt" && -f "$DIR/server.key" ]] || { echo "there is none"; return 0; }
  openssl verify -CAfile "$DIR/ca.crt" "$DIR/server.crt" >/dev/null 2>&1 \
    || { echo "it is not signed by this authority"; return 0; }
  openssl x509 -in "$DIR/server.crt" -noout -checkend "$((WITHIN * 86400))" >/dev/null 2>&1 \
    || { echo "it expires within ${WITHIN} days"; return 0; }
  # The names it was issued for, recorded beside it: openssl prints an address in its own spelling
  # (an IPv6 one expanded and upper-cased), so reading them back out of the certificate would call
  # every certificate with such an address out of date.
  cmp -s "$DIR/names" "$DIR/server.names" || { echo "its names differ from the authority's"; return 0; }
  return 1
}

issue_leaf() {
  local first tmp
  first="$(sed -n 's/^DNS://p' "$DIR/names" | head -n 1)"
  tmp="$(mktemp -d "$DIR/.leaf.XXXXXX")"
  openssl ecparam -name prime256v1 -genkey -noout -out "$tmp/server.key" 2>/dev/null
  openssl req -new -key "$tmp/server.key" -subj "/O=Balance/CN=${first}" -out "$tmp/server.csr"
  printf '%s\n' \
    "basicConstraints=critical,CA:FALSE" \
    "keyUsage=critical,digitalSignature" \
    "extendedKeyUsage=serverAuth" \
    "subjectKeyIdentifier=hash" \
    "authorityKeyIdentifier=keyid" \
    "subjectAltName=$(recorded_names)" > "$tmp/ext.cnf"
  openssl x509 -req -in "$tmp/server.csr" -CA "$DIR/ca.crt" -CAkey "$DIR/ca.key" \
    -set_serial "0x01$(openssl rand -hex 15)" -days "$LEAF_DAYS" -sha256 \
    -extfile "$tmp/ext.cnf" -out "$tmp/server.crt" 2>/dev/null
  if [[ -n "$KEY_GROUP" ]]; then
    chgrp "$KEY_GROUP" "$tmp/server.key"
  fi
  chmod 0640 "$tmp/server.key"
  chmod 0644 "$tmp/server.crt"
  # Key first: a reader that opens both between the two renames gets a pair that does not match
  # only for that instant, and the unit reads them once, at start.
  mv -f "$tmp/server.key" "$DIR/server.key"
  mv -f "$tmp/server.crt" "$DIR/server.crt"
  cp "$DIR/names" "$DIR/server.names"
  chmod 0644 "$DIR/server.names"
  rm -rf "$tmp"
  say "issued the dashboard certificate for $(recorded_names), valid until $(openssl x509 -in "$DIR/server.crt" -noout -enddate | cut -d= -f2)"
}

# The certificate the listener on --served hands over, written to $1; fails when none is.
fetch_served() {
  local name
  name="$(sed -n '/^DNS:/{s///p;q}' "$DIR/names")"
  { timeout 10 openssl s_client -connect "$SERVED" -servername "$name" </dev/null 2>/dev/null || true; } \
    | openssl x509 -out "$1" 2>/dev/null
}

# 0 when $1 is one of this authority's certificates other than server.crt, run out or not.
stale_served() {
  [[ "$(openssl x509 -in "$1" -noout -fingerprint -sha256)" \
      != "$(openssl x509 -in "$DIR/server.crt" -noout -fingerprint -sha256)" ]] \
    && openssl verify -no_check_time -CAfile "$DIR/ca.crt" "$1" >/dev/null 2>&1
}

case "$cmd" in
  ensure)
    [[ ${#NAMES[@]} -gt 0 ]] || die "at least one --name is required (passkeys need a name, not an address)"
    for n in "${NAMES[@]}"; do is_dns_name "$n" || die "'$n' is not a host name"; done
    for a in "${IPS[@]}"; do is_ipv4 "$a" || is_ipv6 "$a" || die "'$a' is not an IP address"; done
    mkdir -p "$DIR"
    chmod 0755 "$DIR"
    if [[ "$NEW_CA" == true || ! -f "$DIR/ca.key" || ! -f "$DIR/ca.crt" || ! -f "$DIR/names" ]]; then
      for n in "${NAMES[@]}"; do
        [[ "$n" == *.* ]] || die "'$n' is a single label: a new authority takes names of two labels or more (e.g. $n.local), or it would vouch for every name under '$n'"
      done
      { printf 'DNS:%s\n' "${NAMES[@]}"; [[ ${#IPS[@]} -eq 0 ]] || printf 'IP:%s\n' "${IPS[@]}"; } \
        | awk '!seen[$0]++' > "$DIR/names.new"
      chmod 0644 "$DIR/names.new"
      mv -f "$DIR/names.new" "$DIR/names"
      make_ca "${NAMES[0]}"
    else
      for n in "${NAMES[@]}"; do
        grep -qx "DNS:$n" "$DIR/names" \
          || say "'$n' is not covered by this installation's authority and is left off the certificate. A device trusts the authority for its names only; to change them, run: $0 ensure --dir $DIR --new-ca --name <name> (every device must then trust the new authority)."
      done
      for a in "${IPS[@]}"; do
        grep -qx "IP:$a" "$DIR/names" || say "address $a is not covered by this installation's authority; use its name."
      done
    fi
    if reason="$(leaf_due)"; then
      say "issuing the dashboard certificate: $reason"
      issue_leaf
    else
      say "the dashboard certificate is current (until $(openssl x509 -in "$DIR/server.crt" -noout -enddate | cut -d= -f2))"
    fi
    ;;
  renew)
    [[ -f "$DIR/ca.key" && -f "$DIR/ca.crt" && -f "$DIR/names" ]] || die "no authority in $DIR — run ensure first"
    restart=false
    if reason="$(leaf_due)"; then
      issue_leaf
      say "renewed: $reason"
      restart=true
    else
      say "the dashboard certificate is still valid (until $(openssl x509 -in "$DIR/server.crt" -noout -enddate | cut -d= -f2))"
    fi
    served=""
    if [[ -n "$RESTART_UNIT" && -n "$SERVED" ]]; then
      served="$(mktemp "$DIR/.served.XXXXXX")"
      trap 'rm -f "$served"' EXIT
      if ! fetch_served "$served"; then
        say "could not read the certificate served on $SERVED; it is compared again at the next run"
      elif stale_served "$served"; then
        say "$RESTART_UNIT still serves a certificate this authority replaced: restarting it"
        restart=true
      fi
    fi
    if [[ "$restart" == true && -n "$RESTART_UNIT" ]]; then
      systemctl try-restart "$RESTART_UNIT"
      if [[ -n "$served" ]]; then
        for ((waited = 0; waited < SERVED_WAIT; waited++)); do
          if fetch_served "$served" && ! stale_served "$served"; then break; fi
          sleep 1
        done
        if fetch_served "$served" && stale_served "$served"; then
          echo "local_tls: $RESTART_UNIT still serves the certificate from before its restart; the next run restarts it again" >&2
          exit 1
        fi
      fi
    fi
    ;;
  fingerprint)
    [[ -f "$DIR/ca.crt" ]] || die "no authority in $DIR"
    openssl x509 -in "$DIR/ca.crt" -noout -fingerprint -sha256 | cut -d= -f2
    ;;
  *)
    die "unknown command: $cmd"
    ;;
esac
