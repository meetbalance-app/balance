#!/usr/bin/env bash
# database_path.sh — print the path of the SQLite database the backend uses, found the way
# install.sh finds it (`app_database`): DATABASE_URL from the environment, else from backend/.env
# as the app reads it (env_value, below), else balance.db in BALANCE_DATA_DIR or backend/data. A
# relative path is the service's, from backend/. Prints nothing and exits 1 when DATABASE_URL names
# no SQLite file.
#
# The copy scripts/apply_update.sh takes before an update and the restore
# scripts/restore_pre_update_snapshot.sh makes after one both reach the database through this
# (#1930): the update used to copy backend/data/balance.db alone, so a database elsewhere got no
# copy and was migrated all the same. backend/tests/test_database_path.py holds it equal to the
# installer's reading.
#
# Usage: bash scripts/database_path.sh
set -euo pipefail

# `env_value FILE NAME`: THE VALUE THE APP READS FOR NAME IN FILE (#2221, #2238), by its rule
# (python-dotenv without expansion, names in any case), read as one text as it reads it: a value in
# quotes may run over lines, and what it holds is no line of its own; in double quotes `\n`, `\t`,
# `\"`, `\'`, `\\` and the other C escapes are decoded, in single quotes only `\'` and `\\`; else the
# value ends at a ` #` comment. A line it cannot parse counts for nothing. Of the spellings of NAME,
# the one whose first line comes last wins, at its own last line (N=a, n=b, N=c reads b), and a bare
# NAME without `=` unsets it. Nothing where no line names it. A
# `^NAME=` match missed an `export DATABASE_URL=` or a `database_url=` line, and the update copied
# balance.db instead. database_path.sh, apply_update.sh, smoke_check.sh and install.sh carry these
# lines alike, and backend/tests/test_env_readers_read_as_the_app.py holds each to the app's reading.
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

backend="$(cd "$(dirname "${BASH_SOURCE[0]}")/../backend" && pwd)"
url="${DATABASE_URL:-}"
if [ -z "$url" ]; then
  url="$(env_value "$backend/.env" DATABASE_URL)"
fi
case "$url" in
  "") db="${BALANCE_DATA_DIR:-$backend/data}/balance.db" ;;
  sqlite*:///*)
    db="${url#*:///}"
    db="${db%%\?*}"
    ;;
  *)
    echo "DATABASE_URL does not name a SQLite file" >&2
    exit 1
    ;;
esac
[[ "$db" == /* ]] || db="$backend/$db"
printf '%s\n' "$db"
